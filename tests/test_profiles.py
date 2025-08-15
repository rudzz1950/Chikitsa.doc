import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path}/demo.db")) as c:
        yield c


def test_profiles(client, monkeypatch):
    assert client.get("/health").status_code == 200
    phone = "+12025550123"
    first, second = [
        client.post("/v1/register", json={"name": name, "phone": phone}).json()
        for name in ("One", "Two")
    ]
    assert first["patient_id"] != second["patient_id"]
    headers = {"Authorization": "Bearer " + first["access_token"]}
    me = client.get("/v1/me", headers=headers).json()
    assert me["id"] == first["patient_id"]
    assert me["name"] == "One" and not me["contacts_verified"]
    assert client.get("/v1/me").status_code == 401
    assert client.get("/v1/me", headers={"Authorization": "Bearer bad"}).status_code == 401
    monkeypatch.setattr("backend.main.time.time", lambda: first["expires_at"])
    assert client.get("/v1/me", headers=headers).status_code == 401


@pytest.mark.parametrize("contact", [{"email": "demo@example.org"},
                                     {"email": "demo@example.org", "phone": "+12025550123"}])
def test_email(client, contact):
    assert client.post("/v1/register", json={"name": "Demo", **contact}).status_code == 201


@pytest.mark.parametrize("payload", [
    {"name": "Demo"}, {"name": "   ", "phone": "+12025550123"},
    {"name": "Demo", "email": "broken"}, {"name": "Demo", "phone": "123"},
    {"name": "Demo", "email": "demo@example.org", "contacts_verified": True},
])
def test_invalid(client, payload):
    assert client.post("/v1/register", json=payload).status_code == 422


def test_family_access(client):
    def register(name):
        data = client.post("/v1/register", json={"name": name, "phone": "+12025550123"}).json()
        return {"Authorization": "Bearer " + data["access_token"]}

    first, other = register("One"), register("Two")
    url = "/v1/profiles"
    assert client.get(url).status_code == 401
    assert client.post(url, json={"name": "Child"}).status_code == 401
    for name in ("Child", "Sibling"):
        response = client.post(url, headers=first, json={"name": name})
        assert response.status_code == 201
        child = response.json()
        detail = url + "/" + child["id"]
        assert client.get(detail, headers=first).json() == child
        assert client.get(detail, headers=other).status_code == 404
        assert client.post(url, headers=other, json=child).status_code == 422
    assert [p["name"] for p in client.get(url, headers=first).json()] == ["Child", "One", "Sibling"]
    assert [p["name"] for p in client.get(url, headers=other).json()] == ["Two"]

