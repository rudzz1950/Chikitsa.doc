"""Local synthetic loopback drill. Creates and drops only its own temporary database, logins and bucket."""

import os
import secrets
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from cryptography.fernet import Fernet
from sqlalchemy.engine import URL


def main():
    cfg = dict(
        l.split("=", 1) for l in Path(".local/stack.env").read_text().splitlines() if "=" in l
    )
    name = "drill_" + uuid.uuid4().hex

    def url(role, password):
        return URL.create(
            "postgresql+psycopg",
            username=role,
            password=password,
            host="127.0.0.1",
            port=15432,
            database=name,
        ).render_as_string(hide_password=False)

    with psycopg.connect(
        host="127.0.0.1",
        port=15432,
        dbname="medai",
        user="medai",
        password=cfg["POSTGRES_PASSWORD"],
        autocommit=True,
        connect_timeout=3,
    ) as admin:
        admin.execute("CREATE DATABASE " + name)
        created = []
        try:
            os.environ["TEST_MEDAI_ADMIN_URL"] = url("medai", cfg["POSTGRES_PASSWORD"])
            for role, setting in [
                ("medai_api", "TEST_MEDAI_API_URL"),
                ("medai_ingest", "MEDAI_WORKER_URL"),
            ]:
                login = name + role
                password = secrets.token_hex(20)
                admin.execute(
                    "CREATE ROLE " + login + " LOGIN PASSWORD '" + password + "' IN ROLE " + role
                )
                created.append(login)
                os.environ[setting] = url(login, password)
            with psycopg.connect(
                host="127.0.0.1",
                port=15432,
                dbname=name,
                user="medai",
                password=cfg["POSTGRES_PASSWORD"],
            ) as c:
                c.execute("CREATE EXTENSION vector")
                c.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "-q",
                    "--tb=short",
                    "--disable-warnings",
                    "tests/integration/test_live_postgres_ai_bridge.py",
                    "tests/test_workflows.py",
                    "tests/test_import_proof.py",
                ], check=False
            )
            if result.returncode:
                sys.exit(result.returncode)
            os.environ.update(
                MEDAI_MINIO="127.0.0.1:19000",
                MEDAI_MINIO_TLS="false",
                MEDAI_MINIO_USER=cfg["MINIO_ROOT_USER"],
                MEDAI_MINIO_SECRET=cfg["MINIO_ROOT_PASSWORD"],
                MEDAI_REDIS="redis://127.0.0.1:16380/13",
                MEDAI_VAULT_ENCRYPTION_KEY=Fernet.generate_key().decode(),
            )
            # The unit suite runs on an isolated database. Its pending test jobs are not part of this drill.
            import time

            from celery.contrib.testing.worker import start_worker
            from fastapi.testclient import TestClient

            from backend import documents, worker
            from backend.main import create_app

            documents.BUCKET = name.replace("_", "-")
            vault = documents.storage()
            vault.make_bucket(documents.BUCKET)
            worker.app.conf.update(
                task_default_queue=name, broker_transport_options={"global_keyprefix": name + ":"}
            )

            def wait_for(condition):
                for _ in range(100):
                    if condition():
                        return
                    time.sleep(0.2)
                raise RuntimeError("stage timeout")

            try:
                with TestClient(create_app(os.environ["TEST_MEDAI_API_URL"])) as client:
                    reg = client.post(
                        "/v1/register", json={"name": "Synthetic drill", "phone": "+12025550123"}
                    ).json()
                    client.headers["Authorization"] = "Bearer " + reg["access_token"]
                    p = "/v1/patients/" + reg["patient_id"]
                    raw = next(Path("data/indian_fixtures/generated").glob("lab*.pdf")).read_bytes()
                    result = client.post(
                        p + "/documents?consent=true",
                        content=raw,
                        headers={"content-type": "application/pdf"},
                    )
                    assert result.status_code == 202, result.status_code
                    job = "/v1/jobs/" + result.json()["id"]
                    with start_worker(
                        worker.app, pool="solo", queues=[name], perform_ping_check=False
                    ):
                        assert worker.dispatch(worker.engine()) >= 1
                        wait_for(lambda: client.get(job).json()["state"] == "review")
                    assert client.get(job + "/original").content == raw
                    row = client.get(job).json()
                    decision = {
                        "revision": row["revision"],
                        "decisions": [
                            {"index": n, "accept": n == 0, "day": "2025-01-01"}
                            for n in range(len(row["candidates"]))
                        ],
                    }
                    assert client.post(job + "/review", json=decision).status_code == 200
                    with start_worker(
                        worker.app, pool="solo", queues=[name], perform_ping_check=False
                    ):
                        assert worker.dispatch(worker.engine()) >= 1
                        with psycopg.connect(
                            host="127.0.0.1",
                            port=15432,
                            dbname=name,
                            user="medai",
                            password=cfg["POSTGRES_PASSWORD"],
                            autocommit=True,
                        ) as c:
                            wait_for(
                                lambda: (
                                    c.execute(
                                        "select count(*) from clinical.search_evidence where patient_id=%s",
                                        [reg["patient_id"]],
                                    ).fetchone()[0]
                                    == 1
                                )
                            )
                    assert len(client.get(p + "/timeline").json()) == 1
                    assert client.get(p + "/ips").status_code == 200
                    with psycopg.connect(
                        host="127.0.0.1",
                        port=15432,
                        dbname=name,
                        user="medai",
                        password=cfg["POSTGRES_PASSWORD"],
                    ) as c:
                        assert (
                            c.execute(
                                "SELECT count(*) FROM clinical.patient_chunks WHERE patient_id=%s AND embedding IS NOT NULL",
                                [reg["patient_id"]],
                            ).fetchone()[0]
                            == 1
                        )
                        assert (
                            c.execute(
                                "SELECT count(*) FROM clinical.patient_chunks WHERE patient_id=%s AND embedding <=> embedding < .001",
                                [reg["patient_id"]],
                            ).fetchone()[0]
                            == 1
                        )
                    print(
                        "PASS HTTP, encrypted MinIO, Redis relay, restricted Celery restart, review and index"
                    )
            finally:
                worker.engine().dispose()
                for item in vault.list_objects(documents.BUCKET, recursive=True):
                    vault.remove_object(documents.BUCKET, item.object_name)
                vault.remove_bucket(documents.BUCKET)
        finally:
            admin.execute("DROP DATABASE " + name + " WITH (FORCE)")
            for login in created:
                admin.execute("DROP ROLE " + login)


if __name__ == "__main__":
    main()
