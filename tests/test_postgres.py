"""Use a dedicated test database, never the deployment database."""

import os
import secrets
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from backend.cohort import load
from backend.db import bind_session, database, migrate
from backend.main import create_app, digest

ADMIN = os.getenv("TEST_MEDAI_ADMIN_URL")
API = os.getenv("TEST_MEDAI_API_URL")
pytestmark = pytest.mark.skipif(not (ADMIN and API), reason="Dedicated Postgres URLs required")


def test_postgres():
    admin = database(ADMIN)
    runtime = database(API)
    with admin.connect() as c:
        before = c.scalar(text("SELECT to_regclass('clinical.records')"))
        migrate(c)
        c.rollback()
        assert c.scalar(text("SELECT to_regclass('clinical.records')")) == before
    with admin.begin() as c:
        migrate(c)
        migrate(c)
        load(c)
        assert load(c) == 0
        assert c.execute(
            text("""SELECT count(*), min(n), max(n), sum(n) FROM
            (SELECT patient_id,count(*) n FROM clinical.records JOIN clinical.synthetic_cases USING(patient_id)
            WHERE kind='Encounter' AND source_id LIKE 'Encounter/%%'
            GROUP BY patient_id) q""")
        ).one() == (50, 50, 50, 2500)
        assert (
            c.scalar(
                text(
                    "SELECT count(*) FROM clinical.records JOIN clinical.synthetic_cases USING(patient_id) WHERE kind='Purchase' AND source_id LIKE 'Purchase/%%'"
                )
            )
            == 198
        )
        ids = c.scalars(
            text("SELECT patient_id FROM clinical.synthetic_cases ORDER BY case_id LIMIT 2")
        ).all()
        token = secrets.token_urlsafe(32)
        c.execute(
            text("INSERT INTO clinical.sessions VALUES (:hash,:id,:expiry)"),
            {"hash": digest(token), "id": ids[0], "expiry": int(time.time()) + 60},
        )
    with runtime.connect() as c:
        bind_session(c, digest(token))
        assert c.scalars(text("SELECT DISTINCT patient_id FROM clinical.records")).all() == ids[:1]
        c.commit()
        assert c.scalar(text("SELECT count(*) FROM clinical.records")) == 0
        with pytest.raises(ProgrammingError):
            c.execute(text("UPDATE clinical.records SET kind='invalid'"))
        c.rollback()
        c.execute(
            text("SELECT clinical.new_profile('rollback',NULL,NULL,:h)"), {"h": digest("rollback")}
        )
        c.rollback()
        bind_session(c, digest("rollback"))
        assert c.scalar(text("SELECT count(*) FROM clinical.patients")) == 0
    with TestClient(create_app(API)) as client:
        reg = client.post("/v1/register", json={"name": "Test", "phone": "+12025550123"}).json()
        headers = {"Authorization": "Bearer " + reg["access_token"]}
        child = client.post("/v1/profiles", headers=headers, json={"name": "Dependent"}).json()
    with TestClient(create_app(API)) as client:
        assert client.get("/v1/profiles/" + child["id"], headers=headers).json() == child
        auth = {"Authorization": "Bearer " + token}

        def timeline(pid, user):
            return client.get(f"/v1/patients/{pid}/timeline", headers=user)

        assert timeline(ids[0], headers).status_code == 404
        assert timeline(ids[1], auth).status_code == 404
        events = timeline(ids[0], auth).json()
        assert sum(e["kind"] == "Encounter" for e in events) == 50
        days = [e["event_day"] for e in events]
        assert days == sorted(days)
    runtime.dispose()
    admin.dispose()
