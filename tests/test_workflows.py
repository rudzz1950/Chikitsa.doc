import os
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.db import database, migrate
from backend.empi import score
from backend.extract import extract
from backend.main import create_app
from backend.worker import run

FIX = Path("data/indian_fixtures/generated")
ADMIN = os.getenv("TEST_MEDAI_ADMIN_URL")
API = os.getenv("TEST_MEDAI_API_URL")


def test_pdf():
    labs = extract(next(FIX.glob("lab*.pdf")).read_bytes(), "application/pdf")
    assert [v["fields"]["value"] for v in labs] == [7.8, 148, 1.3, 61, 13.8, 118]
    meds = extract(next(FIX.glob("opd*.pdf")).read_bytes(), "application/pdf")
    assert [v["fields"]["name"] for v in meds] == ["Envas", "Glycomet-GP 1", "Dolo-650"]
    assert all(v["bbox"] for v in meds + labs)
    with pytest.raises(ValueError):
        extract(b"bad", "application/pdf")
    a = {"name": "Asha", "dob": "", "phones": ["shared"], "addresses": []}
    assert score(a, dict(a, name="Paul"))[0] < 0.51


@pytest.fixture
def user(tmp_path, monkeypatch):
    if not ADMIN or not API:
        pytest.skip("Requires dedicated Postgres")
    monkeypatch.setenv("MEDAI_VAULT", str(tmp_path))
    db = database(ADMIN)
    with db.begin() as c:
        migrate(c)
    with TestClient(create_app(API)) as client:
        reg = client.post("/v1/register", json={"name": "Meera", "phone": "+12025550123"}).json()
        client.headers["Authorization"] = "Bearer " + reg["access_token"]
        yield client, db, "/v1/patients/" + reg["patient_id"]
    db.dispose()


def test_versions(user):
    client, _db, p = user
    url = p + "/records"
    for kind in [
        "Procedure",
        "Encounter",
        "Condition",
        "AllergyIntolerance",
        "Immunization",
        "FamilyMemberHistory",
        "MedicationRequest",
        "MedicationStatement",
        "MedicationDispense",
        "Observation",
        "DiagnosticReport",
    ]:
        fact = {
            "kind": kind,
            "value": "demo",
            "status": "stopped",
            "day": "2025-01-01",
            "evidence": "sample",
        }
        r = client.post(url, json=fact)
        assert r.status_code == 200, r.text
        assert client.post(url, json=fact).json()["source_id"] == r.json()["source_id"]
    page = client.get(p + "/timeline?limit=5")
    assert len(page.json()) == 5
    assert (
        len(client.get(p + "/timeline", params={"cursor": page.headers["X-Next-Cursor"]}).json())
        == 6
    )
    args = {"source_id": r.json()["source_id"], "revision": 1}
    assert client.put(url, params=args, json=dict(fact, day="2019-01-01")).status_code == 200
    assert client.put(url, params=args, json=fact).status_code == 409
    assert client.get(url, params=args).json()["previous"][0]["event_day"] == "2025-01-01"
    assert client.delete(url, params=dict(args, revision=2)).status_code == 200
    history = client.get(url, params=args).json()
    assert history["current"]["removed"]
    assert len(history["previous"]) == 2
    assert len(client.get(p + "/timeline").json()) == 10


def test_empi(user):
    client, _db, p = user
    for address in ["First", "Second"]:
        assert (
            client.put(
                p + "/details",
                json={"birth_date": "1990-01-01", "address": address, "emergency_contact": "Test"},
            ).status_code
            == 200
        )
    assert len(client.get(p + "/details").json()["addresses"]) == 2
    ref = {"issuer": "clinic-A", "local_id": "P1"}
    identity = {"name": "Meera", "dob": "1990-01-01", "addresses": ["First"], "phones": []}
    assert (
        client.post(p + "/sources", json=dict(ref, original=identity)).json()["decision"]
        == "quarantined"
    )
    unrelated = dict(identity, name="Other", dob="1980-02-01", addresses=["Different"])
    assert (
        client.post(p + "/sources", json=dict(ref, local_id="P0", original=unrelated)).status_code
        == 200
    )
    candidates = client.get(p + "/sources").json()
    assert [item["local_id"] for item in candidates] == ["P1", "P0"]
    assert all(item["decision"] == "quarantined" for item in candidates)
    for i, action in enumerate(["link", "unlink"], 1):
        result = client.post(
            p + "/sources/review",
            json=dict(ref, revision=i, action=action, reason="verified fixture"),
        )
        assert result.json()["decision"] == action
        if action == "link":
            client.post(
                "/v1/imports/consent",
                json={"issuer": "clinic-A", "category": "lab", "active": True},
            )
            batch = dict(
                ref,
                category="lab",
                resources=[
                    {
                        "resourceType": "Observation",
                        "id": "r1",
                        "subject": {"reference": "Patient/P1"},
                        "effectiveDateTime": "2020-01-01",
                        "valueString": "example",
                    }
                ],
            )
            batch["resources"][0]["patient"] = {"reference": "Patient/P2"}
            assert client.post("/v1/imports", json=batch).status_code == 422
            assert not client.get(p + "/timeline").json()
            del batch["resources"][0]["patient"]
            assert client.post("/v1/imports", json=batch).status_code == 200
            imported, = client.get(p + "/timeline").json()
            assert client.get(p + "/ips").status_code == 200
            with _db.connect() as c:
                assert (
                    c.scalar(
                        text("SELECT count(*) FROM clinical.patient_chunks WHERE patient_id=:p"),
                        {"p": p.split("/")[-1]},
                    )
                    == 1
                )
    assert not client.get(p + "/timeline").json()
    assert client.get(p + "/records", params={"source_id": imported["source_id"]}).status_code == 404
    with _db.connect() as c:
        assert (
            c.scalar(
                text("SELECT count(*) FROM clinical.patient_chunks WHERE patient_id=:p"),
                {"p": p.split("/")[-1]},
            )
            == 0
        )
    assert client.post("/v1/imports", json=batch).status_code == 403


def test_structured_document_binding(user, monkeypatch):
    client, db, p = user
    monkeypatch.setattr("backend.documents.quarantine", lambda raw: None)
    pid = p.rsplit("/", 1)[1]
    resource = {
        "resourceType": "Observation",
        "code": {"text": "Example"},
        "status": "preliminary",
        "valueQuantity": {"value": 42, "unit": "mg/dL"},
    }
    path = p + "/documents?consent=true"
    for subject in (None, [], {}, {"reference": "Patient/other"}):
        assert client.post(path, json=dict(resource, subject=subject)).status_code == 422
    assert client.post(path, json=resource).status_code == 422
    resource["subject"] = {"reference": "Patient/" + pid}
    result = client.post(path, json=resource)
    assert result.status_code == 202
    jid = result.json()["id"]
    run(db, UUID(jid), "extract")
    job = client.get("/v1/jobs/" + jid).json()
    assert job["candidates"][0]["fields"]["status"] == "preliminary"
    decision = {"index": 0, "accept": True, "day": "2025-05-10"}
    review = {"revision": job["revision"], "decisions": [decision]}
    assert client.post("/v1/jobs/" + jid + "/review", json=review).status_code == 200
    assert not client.get(p + "/ips").json()["lab_trajectories"]
    assert client.post(p + "/briefs", json={"query": "lab trend"}).json()["abstained"]
    resource["status"] = "corrected"
    jid = client.post(path, json=resource).json()["id"]
    run(db, UUID(jid), "extract")
    job = client.get("/v1/jobs/" + jid).json()
    decision["corrected_value"] = 38
    review["revision"] = job["revision"]
    assert client.post("/v1/jobs/" + jid + "/review", json=review).status_code == 200
    trajectories = client.get(p + "/ips").json()["lab_trajectories"]
    assert trajectories[0]["values"] == [["2025-05-10", 38]]
    search = client.post(p + "/search/hybrid", json={"query": "Example lab"}).json()
    assert "38.0 mg/dL" in str(search)
    brief = client.post(p + "/briefs", json={"query": "lab trend"}).json()
    assert brief["verification_passed"] and "38 mg/dL" in brief["doctor_brief"]
    assert "42 mg/dL" not in brief["doctor_brief"]


def test_revoke_while_extraction_runs(user, monkeypatch):
    client, db, p = user
    monkeypatch.setattr("backend.documents.quarantine", lambda raw: None)
    result = client.post(
        p + "/documents?consent=true",
        json={
            "resourceType": "Observation",
            "subject": {"reference": "Patient/" + p.split("/")[-1]},
        },
    )
    jid = UUID(result.json()["id"])

    def revoke(*args, **kwargs):
        run(db, jid, "extract")  # duplicate delivery cannot steal a live lease
        assert client.delete("/v1/jobs/" + str(jid)).status_code == 200
        return [{"raw_text": "discard me"}]

    monkeypatch.setattr("backend.worker.extract", revoke)
    run(db, jid, "extract")
    with db.connect() as conn:
        assert conn.execute(
            text("SELECT revoked,candidates FROM clinical.documents WHERE id=:id"), {"id": jid}
        ).one() == (True, None)
        assert not conn.scalar(
            text("SELECT count(*) FROM clinical.outbox WHERE id=:id"), {"id": jid}
        )


def test_documents(user):
    client, db, p = user
    file = next(FIX.glob("lab*.pdf")).read_bytes()

    def upload(data):
        return client.post(
            p + "/documents?consent=true", content=data, headers={"content-type": "application/pdf"}
        )

    assert upload(b"bad").status_code == 422
    first = upload(file)
    assert first.status_code == 202, first.text
    key = first.json()["id"]
    assert upload(file).json()["id"] == key
    path = "/v1/jobs/" + key
    assert client.get(path + "/original").status_code == 409
    run(db, UUID(key), "extract")
    assert client.get(path + "/original").content == file
    row = client.get(path).json()
    assert len(row["candidates"]) == 6
    assert not client.get(p + "/timeline").json()
    body = {
        "revision": row["revision"],
        "decisions": [{"index": i, "accept": i == 1, "day": "2025-11-02"} for i in range(6)],
    }
    assert client.post(path + "/review", json=body).status_code == 200
    assert client.post(path + "/review", json=body).status_code == 409
    run(db, UUID(key), "index")
    (event,) = client.get(p + "/timeline").json()
    assert event["payload"]["value"] == 148 and event["evidence"]["page"] == 1
    correction = {"value": 142, "unit": event["payload"]["unit"], "reason": "Reviewed original"}
    params = {"source_id": event["source_id"], "revision": 1}
    url = p + "/records/observation"
    assert client.patch(url, params=params, json=dict(correction, unit="wrong")).status_code == 422
    changed = client.patch(url, params=params, json=correction)
    assert changed.status_code == 200
    assert changed.json()["payload"] == dict(event["payload"], value=142)
    assert changed.json()["evidence"]["sha256"] == event["evidence"]["sha256"]
    assert client.patch(url, params=params, json=correction).status_code != 200
    assert (
        client.get(p + "/records", params=params).json()["previous"][0]["payload"]["value"] == 148
    )
    # Rebuild the search projection after an edit invalidates the original cache.
    run(db, UUID(key), "index")
    with db.connect() as c:
        assert (
            c.scalar(
                text("SELECT count(*) FROM clinical.search_evidence WHERE source_id=:s"),
                {"s": event["source_id"]},
            )
            == 1
        )
    assert client.delete(path).status_code == 200
    assert client.get(path + "/original").status_code == 404


def test_job_recovery_and_isolation(user, monkeypatch):
    client, db, p = user
    assert client.get("/review").status_code == 200
    file = next(FIX.glob("opd*.pdf")).read_bytes()
    job = client.post(
        p + "/documents?consent=true", content=file, headers={"content-type": "application/pdf"}
    ).json()
    jid = UUID(job["id"])
    path = "/v1/jobs/" + str(jid)

    def broken(*args, **kwargs):
        raise ValueError("simulated parse failure")

    with monkeypatch.context() as patch:
        patch.setattr("backend.worker.extract", broken)
        run(db, jid, "extract")
    assert client.get(path).json()["state"] == "failed"
    assert client.post(path + "/retry?revision=1").status_code == 200
    run(db, jid, "extract")
    row = client.get(path).json()
    assert row["state"] == "review"
    other = client.post("/v1/register", json={"name": "Other", "phone": "+12025550123"}).json()
    assert (
        client.get(
            path + "/original", headers={"Authorization": "Bearer " + other["access_token"]}
        ).status_code
        == 404
    )
    assert client.delete(path).status_code == 200
    assert client.get(path).status_code == 404


def test_projection_fence_preserves_later_edit(user):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    client, db, p = user
    pid = p.split("/")[-1]
    fact = {
        "kind": "Condition",
        "status": "active",
        "day": "2025-01-01",
        "value": "First",
        "evidence": "Synthetic",
    }
    sid = client.post(p + "/records", json=fact).json()["source_id"]
    assert client.get(p + "/ips").json()["version"] == 1
    entered = Event()

    def edit():
        entered.set()
        return client.put(
            p + "/records",
            params={"source_id": sid, "revision": 1},
            json=dict(fact, value="Second"),
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        with db.begin() as conn:
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:pid,912))"), {"pid": pid}
            )
            future = pool.submit(edit)
            assert entered.wait(timeout=3)
            # Wait until the other transaction reaches the invalidation fence.
            import time

            for _ in range(100):
                if conn.scalar(
                    text("""SELECT EXISTS(SELECT 1 FROM pg_locks waiting JOIN pg_locks own_lock
                    USING (locktype,database,classid,objid,objsubid)
                    WHERE own_lock.pid=pg_backend_pid() AND waiting.locktype='advisory' AND NOT waiting.granted)""")
                ):
                    break
                time.sleep(0.02)
            else:
                raise AssertionError("Edit did not wait for the projection lock")
        assert future.result(timeout=10).status_code == 200
    with db.connect() as conn:
        assert (
            conn.scalar(
                text("SELECT count(*) FROM clinical.memory_reindex_queue WHERE patient_id=:p"),
                {"p": pid},
            )
            == 1
        )
    latest = client.get(p + "/ips").json()
    assert latest["version"] == 2 and "Second" in latest["ips_markdown"]


def test_historical_allergy_does_not_become_active(user):
    client, _, p = user
    r = client.post(
        p + "/records",
        json={
            "kind": "AllergyIntolerance",
            "status": "resolved",
            "value": "Example allergy",
            "day": "2021-01-01",
            "evidence": "Historical note",
        },
    )
    assert r.status_code == 200
    ips = client.get(p + "/ips").json()
    assert "resolved" in ips["allergies"][0]
    check = client.post(p + "/safety-check", json={}).json()
    assert "historical_or_uncertain_allergy_requires_review" in check["missing_inputs"]
    assert "documented_allergies_absent_or_unrecorded" in check["missing_inputs"]


def test_expired_worker_cannot_overwrite_new_claim(user, monkeypatch):
    client, db, p = user
    monkeypatch.setattr("backend.documents.quarantine", lambda raw: None)
    data = {"resourceType": "Observation", "subject": {"reference": "Patient/" + p.split("/")[-1]}}
    jid = UUID(client.post(p + "/documents?consent=true", json=data).json()["id"])

    def expire(*args, **kwargs):
        with db.begin() as c:
            c.execute(
                text(
                    "UPDATE clinical.outbox SET lease_until=now()-interval '1 second' WHERE id=:id"
                ),
                {"id": jid},
            )
        monkeypatch.setattr("backend.worker.extract", lambda *a, **kw: [{"raw_text": "new worker"}])
        run(db, jid, "extract")
        return [{"raw_text": "expired worker"}]

    monkeypatch.setattr("backend.worker.extract", expire)
    run(db, jid, "extract")
    assert client.get("/v1/jobs/" + str(jid)).json()["candidates"] == [{"raw_text": "new worker"}]
