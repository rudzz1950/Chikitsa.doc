import json
import os
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from test_identity import challenge, db, register  # noqa: F401

from backend.authority import review
from backend.main import create_app

pytestmark = pytest.mark.skipif(
    not (os.getenv("TEST_MEDAI_ADMIN_URL") and os.getenv("TEST_MEDAI_API_URL")),
    reason="Dedicated Postgres URLs required",
)


def test_recovery_and_consent(db, tmp_path):  # noqa: F811 - imported pytest fixture
    with TestClient(create_app(os.environ["TEST_MEDAI_API_URL"])) as c:
        a, b = register(c, "A"), register(c, "B")
        target = c.get("/v1/me", headers=b).json()["id"]
        pid = c.get("/v1/me", headers=a).json()["id"]
        code = challenge(c, tmp_path, a)
        key = c.post("/v1/contacts/verify", headers=a, json=code).json()["login_key"]
        grant = {"issuer": "hospitalA", "category": "lab", "active": True}
        request = {
            "issuer": "hospitalA",
            "category": "lab",
            "resources": [
                {
                    "resourceType": "Observation",
                    "subject": {"reference": "Patient/" + pid},
                    "id": "lab-1",
                    "effectiveDateTime": "2026-01-01",
                    "valueString": "synthetic",
                }
            ],
        }
        assert c.post("/v1/imports", headers=a, json=request).status_code == 403
        assert c.post("/v1/imports/consent", headers=a, json=grant).status_code == 200
        assert c.post("/v1/imports", headers=a, json=request).status_code == 200
        changed = dict(request, resources=[dict(request["resources"][0], valueString="conflict")])
        assert len(c.post("/v1/imports", headers=a, json=changed).json()["quarantined"]) == 1
        timeline = c.get("/v1/patients/" + pid + "/timeline", headers=a).json()
        assert len(timeline) == 1 and timeline[0]["payload"]["valueString"] == "synthetic"
        assert (
            c.post("/v1/imports/consent", headers=a, json=dict(grant, active=False)).status_code
            == 200
        )
        assert c.post("/v1/imports", headers=a, json=request).status_code == 403
        history = c.get("/v1/consent", headers=a).json()
        assert [item["event"] for item in history] == ["import-consent"] * 2
        assert [item["detail"]["active"] for item in history] == [True, False]
        ticket = c.post(
            "/v1/authority",
            headers=a,
            json={
                "kind": "guardian",
                "issuer": "synthetic",
                "external_id": target,
                "evidence_ref": "demo",
            },
        ).json()
        assert c.get("/v1/profiles/" + target, headers=a).status_code == 404
        with db.begin() as conn:
            review(conn, UUID(ticket["id"]), "approved", "independent", "fixture")
        assert c.get("/v1/profiles/" + target, headers=a).status_code == 200
        assert c.delete("/v1/grants/" + target, headers=b).status_code == 200
        assert c.get("/v1/profiles/" + target, headers=a).status_code == 404
        res = c.post(
            "/v1/contacts/replace",
            headers=a,
            json={"key": key, "channel": "phone", "destination": "+12025550199"},
        )
        message = json.loads((tmp_path / (res.json()["challenge_id"] + ".json")).read_text())
        assert (
            c.post(
                "/v1/contacts/confirm",
                headers=a,
                json={"channel": "phone", "key": key, "code": message["code"]},
            ).status_code
            == 200
        )
        assert c.get("/v1/me", headers=a).json()["phone"] == "+12025550199"
        assert any(
            json.loads(x.read_text())["purpose"] == "contact-changed"
            for x in tmp_path.glob("*.json")
        )
        backup = c.post("/v1/auth/recovery-key", headers=a, json={"key": key}).json()[
            "recovery_key"
        ]
        assert c.post("/v1/auth/recover", json={"key": backup}).status_code == 200
        assert c.post("/v1/auth/recover", json={"key": backup}).status_code == 403
        assert c.get("/v1/me", headers=a).status_code == 401


def test_clinician_grant(db, tmp_path):  # noqa: F811
    with TestClient(create_app(os.environ["TEST_MEDAI_API_URL"])) as c:
        a, b = register(c, "Patient"), register(c, "Clinician")
        patient = c.get("/v1/me", headers=a).json()["id"]
        doctor = c.get("/v1/me", headers=b).json()["id"]
        body = {"doctor_id": doctor, "purpose": "Review synthetic history", "minutes": 15}
        url = "/v1/consultations"
        assert c.post(url, headers=a, json=body).status_code == 403
        proof = challenge(c, tmp_path, b)
        assert c.post("/v1/contacts/verify", headers=b, json=proof).status_code == 200
        req = {
            "kind": "doctor",
            "issuer": "synthetic",
            "external_id": doctor,
            "evidence_ref": "synthetic check",
        }
        ticket = c.post("/v1/authority", headers=b, json=req).json()
        with db.begin() as conn:
            review(conn, UUID(ticket["id"]), "approved", "reviewer", "demo")
        grant = c.post(url, headers=a, json=body)
        assert grant.status_code == 200, grant.text
        path = url + "/" + grant.json()["grant_id"]
        assert c.get(path, headers=b).json() == []
        assert c.get("/v1/patients/" + patient + "/timeline", headers=b).status_code == 404
        assert c.delete(path, headers=b).status_code == 404
        assert c.delete(path, headers=a).status_code == 200
        assert c.get(path, headers=b).status_code == 404
        assert len(c.get("/v1/consent", headers=a).json()) == 2
