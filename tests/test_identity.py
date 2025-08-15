"""Synthetic contact challenges and household isolation on a dedicated database."""

import json
import os
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.db import database, migrate
from backend.main import create_app

ADMIN = os.getenv("TEST_MEDAI_ADMIN_URL")
API = os.getenv("TEST_MEDAI_API_URL")
pytestmark = pytest.mark.skipif(not (ADMIN and API), reason="Dedicated Postgres URLs required")


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDAI_MOCK_OUTBOX", str(tmp_path))
    engine = database(ADMIN)
    with engine.begin() as conn:
        migrate(conn)
    yield engine
    engine.dispose()


def auth(result):
    return {"Authorization": "Bearer " + result.json()["access_token"]}


def register(client, name):
    return auth(
        client.post(
            "/v1/register",
            json={"name": name, "phone": "+12025550123", "email": "demo@example.org"},
        )
    )


def challenge(client, folder, headers=None, channel="phone", key=None):
    body = {"channel": channel}
    if key:
        body["login_key"] = key
    response = client.post(
        "/v1/auth/challenges" if key else "/v1/contacts/challenges", headers=headers, json=body
    )
    assert response.status_code == 202
    cid = response.json()["challenge_id"]
    msg = json.loads((folder / (cid + ".json")).read_text())
    assert "code" not in response.json()
    if channel == "email":
        assert msg["link"].endswith("/" + cid + "/" + msg["code"])
    return {"challenge_id": cid, "code": msg["code"], **({"login_key": key} if key else {})}


def test_households(db, tmp_path):
    verify = "/v1/contacts/verify"
    with TestClient(create_app(API)) as client:
        a, b = register(client, "A"), register(client, "B")
        child = client.post("/v1/profiles", headers=a, json={"name": "Child"}).json()["id"]
        code = challenge(client, tmp_path, a)
        assert client.post(verify, headers=b, json=code).status_code == 401
        key = client.post(verify, headers=a, json=code).json()["login_key"]
        assert client.post(verify, headers=a, json=code).status_code == 401
        assert not client.get("/v1/me", headers=b).json()["verified_channels"]
        key_b = client.post(verify, headers=b, json=challenge(client, tmp_path, b)).json()[
            "login_key"
        ]
        assert key_b != key
        email = challenge(client, tmp_path, a, "email")
        assert client.post(verify, headers=a, json=email).json()["login_key"] is None
        assert client.get("/v1/me", headers=a).json()["contacts_verified"]
        for headers in (a, b):
            assert client.post("/v1/auth/logout", headers=headers).status_code == 200
            assert client.get("/v1/me", headers=headers).status_code == 401
    with TestClient(create_app(API)) as client:
        login = "/v1/auth/login"
        proof = challenge(client, tmp_path, channel="email", key=key)
        assert client.post(login, json={**proof, "login_key": key_b}).status_code == 401
        first = auth(client.post(login, json=proof))
        assert client.post(login, json=proof).status_code == 401
        second = auth(client.post(login, json=challenge(client, tmp_path, key=key_b)))
        rotated = auth(client.post("/v1/auth/refresh", headers=first))
        assert client.get("/v1/me", headers=first).status_code == 401
        detail = "/v1/profiles/" + child
        assert client.get(detail, headers=rotated).status_code == 200
        assert client.get(detail, headers=second).status_code == 404
        with db.begin() as c:
            c.execute(
                text("UPDATE clinical.profile_grants SET revoked_at=now() WHERE patient_id=:p"),
                {"p": child},
            )
        assert client.get(detail, headers=rotated).status_code == 404
        assert [p["name"] for p in client.get("/v1/profiles", headers=rotated).json()] == ["A"]


def test_controls(db, tmp_path):
    with TestClient(create_app(API)) as client:
        a = register(client, "Demo")

        def attempt(proof):
            return client.post("/v1/contacts/verify", headers=a, json=proof).status_code

        proof = challenge(client, tmp_path, a)
        for _ in range(5):
            assert attempt({**proof, "code": "incorrect"}) == 401
        assert attempt(proof) == 401
        expired = challenge(client, tmp_path, a)
        with db.begin() as c:
            c.execute(
                text("UPDATE clinical.challenges SET expires=now() WHERE id=:id"),
                {"id": expired["challenge_id"]},
            )
        assert attempt(expired) == 401
        stale = challenge(client, tmp_path, a)
        challenge(client, tmp_path, a)
        assert attempt(stale) == 401
        challenge(client, tmp_path, a)
        assert (
            client.post("/v1/contacts/challenges", headers=a, json={"channel": "phone"}).status_code
            == 429
        )
        unknown = client.post(
            "/v1/auth/challenges", json={"channel": "phone", "login_key": secrets.token_urlsafe(32)}
        )
        assert unknown.status_code == 202
        assert not (tmp_path / (unknown.json()["challenge_id"] + ".json")).exists()
