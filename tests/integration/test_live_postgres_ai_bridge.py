"""Live PostgreSQL 16 Integration Test: backend/main.py + 008_ai_memory_rag.sql + AI Bridge + RLS + EXPLAIN."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.db import database, migrate
from backend.documents import vault
from backend.extract import extract
from backend.main import create_app
from medai.p14_security.crypto_audit import EnvelopeEncryptor


def test_p17_09_extended_ucum_units_and_optional_encrypted_backend_vault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Verify backend/extract.py parses extended UCUM units (uIU/mL, mEq/L, IU/L) via JSON & PDF-like lines
    from reportlab.pdfgen import canvas

    pdf_path = tmp_path / "thyroid_panel.pdf"
    c = canvas.Canvas(str(pdf_path))
    c.drawString(50, 750, "Collected: 12-03-2026")
    c.drawString(50, 720, "Test Name Result Unit Ref")
    c.drawString(50, 700, "Serum TSH 4.8 uIU/mL 0.4 - 4.2")
    c.drawString(50, 680, "Serum Potassium 4.3 mEq/L 3.5 - 5.1")
    c.drawString(50, 660, "ALT (SGPT) 34 IU/L 7 - 56")
    c.save()

    parsed = extract(pdf_path.read_bytes(), "application/pdf")
    units = [item["fields"]["unit"] for item in parsed]
    assert units == ["uIU/mL", "mEq/L", "IU/L"]

    # Verify backend/documents.py vault encrypts at rest when MEDAI_VAULT_ENCRYPTION_KEY is configured
    key = EnvelopeEncryptor().key_bytes.decode("ascii")
    monkeypatch.setenv("MEDAI_VAULT", str(tmp_path / "enc_vault"))
    monkeypatch.setenv("MEDAI_VAULT_ENCRYPTION_KEY", key)
    raw = b"%PDF-1.4 confidential-synthetic-prescription"
    digest = hashlib.sha256(raw).hexdigest()
    vault(digest, "PAT-ENC-1", raw)

    stored_files = list((tmp_path / "enc_vault").iterdir())
    assert len(stored_files) == 1
    assert b"confidential-synthetic-prescription" not in stored_files[0].read_bytes()
    assert vault(digest, "PAT-ENC-1") == raw


def test_live_postgres_008_migration_rls_ai_bridge_invalidation_and_explain_plan() -> None:
    admin_url = os.getenv("TEST_MEDAI_ADMIN_URL")
    api_url = os.getenv("TEST_MEDAI_API_URL")
    if not admin_url or not api_url:
        pytest.skip("Requires dedicated Postgres")

    admin_db = database(admin_url)
    with admin_db.begin() as conn:
        migrate(conn)
        rls_ok = conn.scalar(
            text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='clinical' AND c.relname='patient_chunks'"
            )
        )
        assert rls_ok is True

    with TestClient(create_app(api_url)) as client:
        # 1. Register two independent patients sharing the same family phone
        p1 = client.post(
            "/v1/register", json={"name": "Live Aarav", "phone": "+919876540001"}
        ).json()
        p2 = client.post(
            "/v1/register", json={"name": "Live Kavita", "phone": "+919876540001"}
        ).json()
        pid1, pid2 = p1["patient_id"], p2["patient_id"]
        h1 = {"Authorization": f"Bearer {p1['access_token']}"}
        h2 = {"Authorization": f"Bearer {p2['access_token']}"}

        # 2. Populate Patient 1 clinical records through backend/records.py
        r_med = client.post(
            f"/v1/patients/{pid1}/records",
            headers=h1,
            json={
                "kind": "MedicationStatement",
                "day": "2026-03-20",
                "value": "Envas 5 mg (Enalapril)",
                "status": "active",
                "evidence": "Apollo OPD Rx",
            },
        )
        assert r_med.status_code == 200
        med_source_id = r_med.json()["source_id"]

        assert (
            client.post(
                f"/v1/patients/{pid1}/records",
                headers=h1,
                json={
                    "kind": "Observation",
                    "day": "2026-02-12",
                    "value": "Persistent dry cough",
                    "status": "active",
                    "evidence": "Patient symptom log",
                },
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/v1/patients/{pid1}/records",
                headers=h1,
                json={
                    "kind": "Purchase",
                    "day": "2026-03-04",
                    "value": "Example Cough Syrup 100 mL",
                    "status": "unconfirmed",
                    "evidence": "MedPlus receipt",
                },
            ).status_code
            == 200
        )

        # Populate Patient 2 with distinct Asthma record
        assert (
            client.post(
                f"/v1/patients/{pid2}/records",
                headers=h2,
                json={
                    "kind": "Condition",
                    "day": "2015-01-01",
                    "value": "Bronchial Asthma",
                    "status": "active",
                    "evidence": "Pulmonology note",
                },
            ).status_code
            == 200
        )

        # 3. Call live unified AI Bridge endpoints on backend/main.py!
        ips1 = client.get(f"/v1/patients/{pid1}/ips", headers=h1)
        assert ips1.status_code == 200
        assert "Envas 5 mg" in ips1.json()["ips_markdown"]
        assert "Bronchial Asthma" not in ips1.json()["ips_markdown"]
        assert client.get(f"/v1/patients/{pid1}/ips", headers=h1).json()["version"] == 1

        hyb1 = client.post(
            f"/v1/patients/{pid1}/search/hybrid",
            headers=h1,
            json={"query": "Persistent dry cough Envas", "top_k": 5},
        )
        assert hyb1.status_code == 200
        assert len(hyb1.json()["patient_citations"]) >= 1
        assert hyb1.json()["diagnostics"]["index_source"] == "postgres_persisted_chunks"

        brief1 = client.post(
            f"/v1/patients/{pid1}/briefs",
            headers=h1,
            json={"query": "Persistent dry cough for 3 weeks"},
        )
        assert brief1.status_code == 200
        b1 = brief1.json()
        assert b1["verification_passed"] is True
        assert med_source_id in b1["cited_ids"]
        assert "Bronchial Asthma" not in b1["doctor_brief"]

        # 4. Strict Cross-Patient RLS Isolation on live Postgres!
        assert client.get(f"/v1/patients/{pid1}/ips", headers=h2).status_code == 404
        assert (
            client.post(
                f"/v1/patients/{pid1}/briefs", headers=h2, json={"query": "cough"}
            ).status_code
            == 404
        )

        # 5. Correct medication date via PUT /records -> fires Postgres trigger `refresh_ai_memory_on_record_change`!
        upd = client.put(
            f"/v1/patients/{pid1}/records",
            headers=h1,
            params={"source_id": med_source_id, "revision": 1},
            json={
                "kind": "MedicationStatement",
                "day": "2026-01-13",
                "value": "Envas 5 mg (Enalapril)",
                "status": "active",
                "evidence": "Corrected start date per original Apollo Rx",
            },
        )
        assert upd.status_code == 200

        with admin_db.connect() as conn:
            # Trigger deleted stale chunk and enqueued memory refresh!
            queued = conn.scalar(
                text("SELECT count(*) FROM clinical.memory_reindex_queue WHERE patient_id=:pid"),
                {"pid": pid1},
            )
            assert queued == 1

        # Refresh brief -> shows corrected date 2026-01-13 and clears reindex queue
        brief2 = client.post(
            f"/v1/patients/{pid1}/briefs",
            headers=h1,
            json={"query": "Persistent dry cough for 3 weeks"},
        )
        assert brief2.status_code == 200
        assert "2026-01-13" in brief2.json()["doctor_brief"]
        refreshed = client.get(f"/v1/patients/{pid1}/ips", headers=h1).json()
        assert refreshed["version"] == 2 and "IPS v2" in refreshed["ips_markdown"]
        with admin_db.connect() as conn:
            args = {"pid": pid1}
            if conn.scalar(text("SELECT EXISTS(SELECT FROM pg_extension WHERE extname='vector')")):
                assert (
                    conn.scalar(
                        text("""SELECT count(*) FROM clinical.patient_chunks WHERE patient_id=:pid
                    AND cardinality(embedding_arr)=768 AND embedding IS NOT NULL"""),
                        args,
                    )
                    >= 3
                )
            assert conn.execute(
                text(
                    "SELECT version, ips_json->>'version' FROM clinical.ips_snapshots WHERE patient_id=:pid"
                ),
                args,
            ).one() == (2, "2")
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM clinical.kg_nodes WHERE patient_id=:pid"), args
                )
                >= 3
            )
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM clinical.kg_edges WHERE patient_id=:pid"), args
                )
                >= 1
            )
            assert (
                conn.scalar(
                    text(
                        "SELECT source_version FROM clinical.patient_chunks WHERE patient_id=:pid AND source_id=:sid"
                    ),
                    dict(args, sid=med_source_id),
                )
                == "v2"
            )

        # 6. P09-09: Capture live PostgreSQL EXPLAIN (ANALYZE, BUFFERS) query plan on clinical.patient_chunks
        with admin_db.connect() as conn:
            plan_rows = (
                conn.execute(
                    text(
                        "EXPLAIN (ANALYZE, BUFFERS) "
                        "SELECT chunk_id, source_id, section FROM clinical.patient_chunks "
                        "WHERE patient_id = :pid ORDER BY visit_date DESC LIMIT 10"
                    ),
                    {"pid": pid1},
                )
                .scalars()
                .all()
            )
            plan_text = "\n".join(plan_rows)
            assert "Execution Time:" in plan_text
            assert "patient_chunks" in plan_text

    admin_db.dispose()
