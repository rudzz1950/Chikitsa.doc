"""Live PostgreSQL + pgvector integration tests for P09-05 (background embedding worker)
and A06 (owner/guardian/clinician role separation & mid-operation revocation races)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.authority import review as review_authority
from backend.db import database, migrate
from backend.main import create_app
from backend.worker import run as run_worker_job
from backend.worker import run_pending_memory_reindexes

ADMIN = os.getenv("TEST_MEDAI_ADMIN_URL")
API = os.getenv("TEST_MEDAI_API_URL")
WORKER = os.getenv("TEST_MEDAI_WORKER_URL") or os.getenv("MEDAI_WORKER_URL") or ADMIN

pytestmark = pytest.mark.skipif(
    not (ADMIN and API),
    reason="Dedicated Postgres URLs required",
)


def _auth(resp) -> dict[str, str]:
    return {"Authorization": "Bearer " + resp.json()["access_token"]}


def _verify_contact(client: TestClient, headers: dict[str, str], outbox_dir) -> None:
    import json

    ch = client.post("/v1/contacts/challenges", headers=headers, json={"channel": "phone"})
    assert ch.status_code == 202
    cid = ch.json()["challenge_id"]
    msg = json.loads((outbox_dir / f"{cid}.json").read_text(encoding="utf-8"))
    ver = client.post(
        "/v1/contacts/verify",
        headers=headers,
        json={"challenge_id": cid, "code": msg["code"]},
    )
    assert ver.status_code == 200


@pytest.fixture
def pg_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDAI_MOCK_OUTBOX", str(tmp_path))
    monkeypatch.setenv("MEDAI_VAULT", str(tmp_path / "vault"))
    admin_db = database(ADMIN)
    with admin_db.begin() as c:
        migrate(c)
    worker_db = database(WORKER)
    yield admin_db, worker_db, tmp_path
    worker_db.dispose()
    admin_db.dispose()


def test_p09_05_background_embedding_worker_on_every_edit(pg_env):
    """P09-05: Record create, edit, demographics edit, and soft-delete trigger background
    versioned embedding & native pgvector population without any API read."""
    admin_db, worker_db, _ = pg_env
    with TestClient(create_app(API)) as client:
        reg = client.post("/v1/register", json={"name": "Embed Patient", "phone": "+919800001001"}).json()
        pid = reg["patient_id"]
        h = {"Authorization": f"Bearer {reg['access_token']}"}

        # 1. Insert clinical record -> trigger enqueues memory_reindex_queue
        rec = client.post(
            f"/v1/patients/{pid}/records",
            headers=h,
            json={
                "kind": "MedicationStatement",
                "day": "2026-03-01",
                "value": "Envas 5 mg (Enalapril)",
                "status": "active",
                "evidence": "Apollo OPD Rx",
            },
        )
        assert rec.status_code == 200
        sid = rec.json()["source_id"]

        with admin_db.connect() as c:
            assert (
                c.scalar(
                    text("SELECT count(*) FROM clinical.memory_reindex_queue WHERE patient_id=:p"),
                    {"p": pid},
                )
                == 1
            )

        # 2. Run restricted background embedding worker (no API read!)
        done = run_pending_memory_reindexes(worker_db)
        assert any(r["patient_id"] == pid and r["chunk_count"] >= 1 for r in done)

        with admin_db.connect() as c:
            assert (
                c.scalar(
                    text("SELECT count(*) FROM clinical.memory_reindex_queue WHERE patient_id=:p"),
                    {"p": pid},
                )
                == 0
            )
            chunk = c.execute(
                text(
                    "SELECT source_version, cardinality(embedding_arr) AS dims "
                    "FROM clinical.patient_chunks WHERE patient_id=:p AND source_id=:s"
                ),
                {"p": pid, "s": sid},
            ).mappings().first()
            assert chunk is not None
            assert chunk["source_version"] == "v1"
            assert chunk["dims"] == 768
            # Verify native pgvector column populated when extension is present
            has_vec = c.scalar(text("SELECT to_regtype('public.vector') IS NOT NULL OR to_regtype('vector') IS NOT NULL"))
            if has_vec:
                non_null = c.scalar(
                    text(
                        "SELECT count(*) FROM clinical.patient_chunks "
                        "WHERE patient_id=:p AND source_id=:s AND embedding IS NOT NULL"
                    ),
                    {"p": pid, "s": sid},
                )
                assert non_null == 1

        # Hybrid search immediately reuses background-persisted chunks!
        hyb = client.post(
            f"/v1/patients/{pid}/search/hybrid",
            headers=h,
            json={"query": "Envas Enalapril", "top_k": 5},
        )
        assert hyb.status_code == 200
        assert hyb.json()["diagnostics"]["index_source"] == "postgres_persisted_chunks"

        # 3. Edit record -> trigger invalidates v1 chunk & re-enqueues -> worker embeds v2
        upd = client.put(
            f"/v1/patients/{pid}/records",
            headers=h,
            params={"source_id": sid, "revision": 1},
            json={
                "kind": "MedicationStatement",
                "day": "2026-01-15",
                "value": "Envas 5 mg (Enalapril) - corrected date",
                "status": "active",
                "evidence": "Correction",
            },
        )
        assert upd.status_code == 200
        done2 = run_pending_memory_reindexes(worker_db)
        assert any(r["patient_id"] == pid and r["ips_version"] == 2 for r in done2)
        with admin_db.connect() as c:
            ver = c.scalar(
                text(
                    "SELECT source_version FROM clinical.patient_chunks "
                    "WHERE patient_id=:p AND source_id=:s"
                ),
                {"p": pid, "s": sid},
            )
            assert ver == "v2"

        # 4. Demographics edit also enqueues background refresh
        det = client.put(
            f"/v1/patients/{pid}/details",
            headers=h,
            json={
                "birth_date": "1985-05-10",
                "emergency_contact": "Spouse +919800001002",
                "address": "Indiranagar, Bengaluru",
            },
        )
        assert det.status_code == 200
        with admin_db.connect() as c:
            assert (
                c.scalar(
                    text("SELECT count(*) FROM clinical.memory_reindex_queue WHERE patient_id=:p"),
                    {"p": pid},
                )
                == 1
            )
        run_pending_memory_reindexes(worker_db)

        # 5. Soft-delete record -> worker purges deleted record from patient_chunks
        rem = client.delete(
            f"/v1/patients/{pid}/records",
            headers=h,
            params={"source_id": sid, "revision": 2},
        )
        assert rem.status_code == 200
        run_pending_memory_reindexes(worker_db)
        with admin_db.connect() as c:
            remaining = c.scalar(
                text("SELECT count(*) FROM clinical.patient_chunks WHERE patient_id=:p"),
                {"p": pid},
            )
            assert remaining == 0


def test_a06_scoped_roles_and_revocation_races(pg_env, monkeypatch):
    """A06: Separate owner, guardian_read, guardian_write, and clinician scopes, and verify
    mid-operation revocation races across OCR, download, search, and brief delivery."""
    admin_db, worker_db, outbox = pg_env
    monkeypatch.setattr("backend.documents.quarantine", lambda raw: None)

    with TestClient(create_app(API)) as client:
        owner_r = client.post("/v1/register", json={"name": "Adult Patient", "phone": "+919800002001"})
        guard_r = client.post("/v1/register", json={"name": "Guardian User", "phone": "+919800002002"})
        doc_r = client.post("/v1/register", json={"name": "Dr. Rao", "phone": "+919800002003"})

        owner_h, guard_h, doc_h = _auth(owner_r), _auth(guard_r), _auth(doc_r)
        owner_pid = owner_r.json()["patient_id"]
        doc_pid = doc_r.json()["patient_id"]

        _verify_contact(client, guard_h, outbox)
        _verify_contact(client, doc_h, outbox)

        # Seed owner clinical data & one reviewed document
        assert (
            client.post(
                f"/v1/patients/{owner_pid}/records",
                headers=owner_h,
                json={
                    "kind": "MedicationStatement",
                    "day": "2026-01-13",
                    "value": "Envas 5 mg (Enalapril)",
                    "status": "active",
                    "evidence": "OPD Rx",
                },
            ).status_code
            == 200
        )
        obs_doc = {
            "resourceType": "Observation",
            "subject": {"reference": f"Patient/{owner_pid}"},
            "code": {"text": "Serum Creatinine"},
            "status": "final",
            "valueQuantity": {"value": 1.2, "unit": "mg/dL"},
        }
        up = client.post(
            f"/v1/patients/{owner_pid}/documents?consent=true",
            headers=owner_h,
            json=obs_doc,
        )
        assert up.status_code == 202
        owner_jid = up.json()["id"]
        run_worker_job(worker_db, UUID(owner_jid), "extract")

        # 1. Approve guardian as READ-ONLY (default role='guardian_read')
        g_ticket = client.post(
            "/v1/authority",
            headers=guard_h,
            json={
                "kind": "guardian",
                "issuer": "synthetic-registry",
                "external_id": owner_pid,
                "evidence_ref": "guardian-doc-1",
            },
        ).json()
        with admin_db.begin() as c:
            review_authority(c, UUID(g_ticket["id"]), "approved", "indep-rev", "verified-read")

        # Read-only guardian CAN read timeline, IPS, search, and brief
        assert client.get(f"/v1/patients/{owner_pid}/timeline", headers=guard_h).status_code == 200
        assert client.get(f"/v1/patients/{owner_pid}/ips", headers=guard_h).status_code == 200
        assert (
            client.post(
                f"/v1/patients/{owner_pid}/search/hybrid",
                headers=guard_h,
                json={"query": "Envas", "top_k": 3},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/v1/patients/{owner_pid}/briefs",
                headers=guard_h,
                json={"query": "current medications"},
            ).status_code
            == 200
        )

        # Read-only guardian CANNOT write records, upload documents, download originals, or edit demographics
        assert (
            client.post(
                f"/v1/patients/{owner_pid}/records",
                headers=guard_h,
                json={
                    "kind": "Condition",
                    "day": "2026-02-01",
                    "value": "Unauthorized write",
                    "status": "active",
                    "evidence": "test",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/v1/patients/{owner_pid}/documents?consent=true",
                headers=guard_h,
                json=obs_doc,
            ).status_code
            == 403
        )
        assert client.get(f"/v1/jobs/{owner_jid}/original", headers=guard_h).status_code == 404
        assert (
            client.put(
                f"/v1/patients/{owner_pid}/details",
                headers=guard_h,
                json={
                    "birth_date": "1990-01-01",
                    "emergency_contact": "X",
                    "address": "Y",
                },
            ).status_code
            == 403
        )

        # 2. Race revocation DURING hybrid search and DURING brief delivery
        from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG

        orig_retrieve = HybridMedicalRAG.retrieve_and_assemble

        def revoke_during_search(self, *args, **kwargs):
            out = orig_retrieve(self, *args, **kwargs)
            with admin_db.begin() as rc:
                rc.execute(
                    text("UPDATE clinical.profile_grants SET revoked_at=clock_timestamp() WHERE patient_id=:p"),
                    {"p": owner_pid},
                )
            return out

        monkeypatch.setattr(HybridMedicalRAG, "retrieve_and_assemble", revoke_during_search)
        raced_search = client.post(
            f"/v1/patients/{owner_pid}/search/hybrid",
            headers=guard_h,
            json={"query": "Envas", "top_k": 3},
        )
        assert raced_search.status_code in (403, 404)
        monkeypatch.setattr(HybridMedicalRAG, "retrieve_and_assemble", orig_retrieve)

        # Re-grant guardian as guardian_write to test OCR & download races
        with admin_db.begin() as c:
            c.execute(
                text(
                    """UPDATE clinical.profile_grants
                       SET revoked_at=NULL, role='guardian_write',
                           scopes=ARRAY['timeline:read','records:write','documents:read','documents:write','brief:read','search:read','demographics:write']::text[]
                       WHERE patient_id=:p"""
                ),
                {"p": owner_pid},
            )

        # 3. Race revocation DURING OCR extraction -> worker must NOT publish candidates
        obs_doc2 = dict(obs_doc, valueQuantity={"value": 1.5, "unit": "mg/dL"})
        up2 = client.post(
            f"/v1/patients/{owner_pid}/documents?consent=true",
            headers=guard_h,
            json=obs_doc2,
        )
        assert up2.status_code == 202
        g_jid = up2.json()["id"]

        import backend.worker as worker_mod

        orig_extract = worker_mod.extract

        def revoke_during_ocr(*args, **kwargs):
            res = orig_extract(*args, **kwargs)
            with admin_db.begin() as rc:
                rc.execute(
                    text("UPDATE clinical.profile_grants SET revoked_at=clock_timestamp() WHERE patient_id=:p"),
                    {"p": owner_pid},
                )
            return res

        monkeypatch.setattr(worker_mod, "extract", revoke_during_ocr)
        run_worker_job(worker_db, UUID(g_jid), "extract")
        monkeypatch.setattr(worker_mod, "extract", orig_extract)

        with admin_db.connect() as c:
            doc_row = c.execute(
                text("SELECT state, revoked, candidates FROM clinical.documents WHERE id=:id"),
                {"id": g_jid},
            ).mappings().first()
            assert doc_row["revoked"] is True
            assert doc_row["state"] == "queued"
            assert doc_row["candidates"] is None

        # 4. Race revocation DURING original document download -> fails closed
        with admin_db.begin() as c:
            c.execute(
                text("UPDATE clinical.profile_grants SET revoked_at=NULL WHERE patient_id=:p"),
                {"p": owner_pid},
            )
        import backend.documents as docs_mod

        orig_vault = docs_mod.vault

        def revoke_during_download(*args, **kwargs):
            data = orig_vault(*args, **kwargs)
            with admin_db.begin() as rc:
                rc.execute(
                    text("UPDATE clinical.profile_grants SET revoked_at=clock_timestamp() WHERE patient_id=:p"),
                    {"p": owner_pid},
                )
            return data

        monkeypatch.setattr(docs_mod, "vault", revoke_during_download)
        raced_dl = client.get(f"/v1/jobs/{owner_jid}/original", headers=guard_h)
        assert raced_dl.status_code in (403, 404)
        monkeypatch.setattr(docs_mod, "vault", orig_vault)

        # 5. Expired guardian grant immediately denied
        with admin_db.begin() as c:
            c.execute(
                text(
                    "UPDATE clinical.profile_grants SET revoked_at=NULL, expires_at=:exp WHERE patient_id=:p"
                ),
                {"p": owner_pid, "exp": datetime.now(timezone.utc) - timedelta(seconds=5)},
            )
        assert client.get(f"/v1/patients/{owner_pid}/timeline", headers=guard_h).status_code == 404

        # 6. Clinician consultation scopes & revocation race during brief delivery
        d_ticket = client.post(
            "/v1/authority",
            headers=doc_h,
            json={
                "kind": "doctor",
                "issuer": "hpr-synthetic",
                "external_id": doc_pid,
                "evidence_ref": "hpr-check-1",
            },
        ).json()
        with admin_db.begin() as c:
            review_authority(c, UUID(d_ticket["id"]), "approved", "indep-rev", "verified-doc")

        # Timeline-only consultation CANNOT request clinical brief or download documents
        tl_grant = client.post(
            "/v1/consultations",
            headers=owner_h,
            json={
                "doctor_id": doc_pid,
                "purpose": "Timeline check only",
                "minutes": 15,
                "scopes": ["timeline:read"],
            },
        )
        assert tl_grant.status_code == 200
        tl_gid = tl_grant.json()["grant_id"]
        assert client.get(f"/v1/consultations/{tl_gid}", headers=doc_h).status_code == 200
        assert (
            client.post(
                f"/v1/consultations/{tl_gid}/brief",
                headers=doc_h,
                json={"query": "medications"},
            ).status_code
            == 404
        )
        assert client.get(f"/v1/jobs/{owner_jid}/original", headers=doc_h).status_code == 404

        # Full consultation CAN generate cited brief, unless revoked mid-generation
        full_grant = client.post(
            "/v1/consultations",
            headers=owner_h,
            json={
                "doctor_id": doc_pid,
                "purpose": "Clinical review",
                "minutes": 15,
                "scopes": ["timeline:read", "brief:read"],
            },
        )
        assert full_grant.status_code == 200
        full_gid = full_grant.json()["grant_id"]
        ok_brief = client.post(
            f"/v1/consultations/{full_gid}/brief",
            headers=doc_h,
            json={"query": "current medications"},
        )
        assert ok_brief.status_code == 200
        assert ok_brief.json()["verification_passed"] is True

        # Race consultation revocation during ClinicalAgentRunner.run -> delivery blocked!
        from medai.p13_agent.workflow import ClinicalAgentRunner

        orig_run = ClinicalAgentRunner.run

        def revoke_during_brief(self, *args, **kwargs):
            res = orig_run(self, *args, **kwargs)
            with admin_db.begin() as rc:
                rc.execute(
                    text("UPDATE clinical.consultations SET revoked_at=clock_timestamp() WHERE grant_id=:g"),
                    {"g": full_gid},
                )
            return res

        monkeypatch.setattr(ClinicalAgentRunner, "run", revoke_during_brief)
        raced_brief = client.post(
            f"/v1/consultations/{full_gid}/brief",
            headers=doc_h,
            json={"query": "current medications"},
        )
        assert raced_brief.status_code == 404
        monkeypatch.setattr(ClinicalAgentRunner, "run", orig_run)
