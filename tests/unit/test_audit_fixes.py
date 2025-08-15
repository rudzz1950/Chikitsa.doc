"""Regression & verification tests for Pipeline Audit items A04, A07, A08, A11, A12, A13, A19, A20, A22, A23, A24."""

from __future__ import annotations

import concurrent.futures
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from backend.runtime import validate_runtime
from medai.api.app import create_unified_ai_app
from medai.p07_medicine.terminology_service import (
    PublicTerminologyService,
    validate_controlled_clinical_term,
)
from medai.p09_embeddings.chunker import ClinicalChunk
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.ips import (
    IpsConditionSummary,
    IpsMedicationSummary,
    IpsUncertaintyFlag,
    IpsUnconfirmedPurchase,
    build_ips_snapshot,
)
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.checkpointer import AgentTurnCheckpoint, PersistentThreadStore
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope
from medai.p13_agent.workflow import ClinicalAgentRunner
from medai.p14_security.crypto_audit import EnvelopeEncryptor

ROOT = Path(__file__).resolve().parents[2]


def test_a12_a13_projection_version_stability_and_revision_aware_chunks() -> None:
    rag = HybridMedicalRAG()
    mem = ContextualMemoryManager(rag=rag)
    mem.set_demographics("PAT-A12", {"name": "Asha Rao", "birthDate": "1978-05-01"})
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="REC-A",
            patient_id="PAT-A12",
            record_type="MedicationStatement",
            label="Envas 5 mg",
            status="active",
            event_start="2026-01-13",
            properties={"source_revision": 1, "verification_state": "verified"},
        ),
        rebuild=False,
    )
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="REC-B",
            patient_id="PAT-A12",
            record_type="Purchase",
            label="Example Cough Syrup",
            status="unconfirmed",
            event_start="2026-03-04",
            properties={"source_revision": 1, "use_confirmed": False},
        ),
        rebuild=False,
    )

    s1 = mem.rebuild_patient_memory("PAT-A12")
    s2 = mem.rebuild_patient_memory("PAT-A12")
    # Unchanged rebuild MUST keep identical version and hash
    assert s1.version == 1
    assert s2.version == 1
    assert s1.content_hash == s2.content_hash
    assert "(FHIR IPS v1)" in s2.ips_markdown

    # Update REC-A to source_revision=2 -> IPS advances to v2, REC-A chunk is v2, REC-B stays v1
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="REC-A",
            patient_id="PAT-A12",
            record_type="MedicationStatement",
            label="Envas 5 mg",
            status="stopped",
            event_start="2026-01-13",
            event_end="2026-03-05",
            properties={"source_revision": 2, "stop_reason": "ACE-i dry cough"},
        ),
        rebuild=True,
    )
    s3 = mem.get_ips("PAT-A12")
    assert s3.version == 2
    assert "(FHIR IPS v2)" in s3.ips_markdown
    chunk_versions = {c.source_id: c.source_version for c in rag.vector_store._chunks.values()}
    assert chunk_versions["REC-A"] == "v2"
    assert chunk_versions["REC-B"] == "v1"


def test_a22_ips_safety_priority_overflow_and_digest_sensitivity() -> None:
    many_resolved = [
        IpsConditionSummary(
            record_id=f"COND-OLD-{i}",
            display=f"Historical minor condition episode {i} with long clinical notes",
            clinical_status="resolved",
            onset_date=f"201{i % 9}-01-01",
            abatement_date=f"201{i % 9}-03-01",
        )
        for i in range(18)
    ]
    snap = build_ips_snapshot(
        "PAT-A22",
        version=1,
        demographics={"name": "Test Patient", "birthDate": "1972-04-18", "gender": "male"},
        feed_freshness={"latest_record_date": "2026-03-04", "wearable_feed_status": "missing"},
        allergies=["Penicillin (anaphylaxis)"],
        conditions=many_resolved,
        medications=[
            IpsMedicationSummary(
                record_id="MED-1", name="Envas 5 mg", status="active", start_date="2026-01-13"
            )
        ],
        lab_trajectories=[],
        wearable_anomalies=["2026-03-04: SpO2 min 93%"],
        unconfirmed_purchases=[
            IpsUnconfirmedPurchase(
                purchase_id="PUR-1", product_name="Example Cough Syrup", purchased_date="2026-03-04"
            )
        ],
        uncertainty_flags=[
            IpsUncertaintyFlag(
                topic="Conflicting status", record_ids=["MED-1"], description="Needs clinician review"
            )
        ],
        max_tokens=220,
    )
    assert snap.narrative_truncated is True
    assert "resolved_conditions" in snap.omitted_sections
    # Safety-critical sections MUST survive overflow intact!
    assert "Penicillin (anaphylaxis)" in snap.ips_markdown
    assert "Envas 5 mg" in snap.ips_markdown
    assert "Conflicting status" in snap.ips_markdown
    assert "Example Cough Syrup" in snap.ips_markdown
    assert "SpO2 min 93%" in snap.ips_markdown

    # Digest must reflect feed_freshness and demographics changes
    snap_updated_feed = build_ips_snapshot(
        "PAT-A22",
        version=1,
        demographics={"name": "Test Patient", "birthDate": "1972-04-18", "gender": "male"},
        feed_freshness={"latest_record_date": "2026-03-05", "wearable_feed_status": "synced"},
        allergies=["Penicillin (anaphylaxis)"],
        conditions=many_resolved,
        medications=[
            IpsMedicationSummary(
                record_id="MED-1", name="Envas 5 mg", status="active", start_date="2026-01-13"
            )
        ],
        lab_trajectories=[],
        wearable_anomalies=["2026-03-04: SpO2 min 93%"],
        unconfirmed_purchases=[
            IpsUnconfirmedPurchase(
                purchase_id="PUR-1", product_name="Example Cough Syrup", purchased_date="2026-03-04"
            )
        ],
        uncertainty_flags=[
            IpsUncertaintyFlag(
                topic="Conflicting status", record_ids=["MED-1"], description="Needs clinician review"
            )
        ],
        max_tokens=220,
    )
    assert snap_updated_feed.content_hash != snap.content_hash


def test_a19_claim_dose_negation_contradiction_real_deadline_and_encrypted_checkpointer(
    tmp_path: Path,
) -> None:
    rag = HybridMedicalRAG()
    mem = ContextualMemoryManager(rag=rag)
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="MED-ENVAS",
            patient_id="PAT-A19",
            record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)",
            status="active",
            event_start="2026-01-13",
        ),
        rebuild=False,
    )
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="PUR-SYRUP",
            patient_id="PAT-A19",
            record_type="Purchase",
            label="Example Cough Syrup 100 ml",
            status="unconfirmed",
            event_start="2026-03-04",
            properties={"use_confirmed": False},
        ),
        rebuild=True,
    )
    scope = ServerBoundScope(patient_id="PAT-A19", authorized_patient_ids={"PAT-A19"})

    # (1) Wrong numeric dose (50 mg instead of 5 mg) & contradicted unconfirmed purchase must be stripped
    def _contradicting_llm(query: str, ledger: dict[str, dict[str, object]]) -> str:
        return (
            "- Patient takes Envas 50 mg daily [cite: MED-ENVAS | 2026-01-13].\n"
            "- Patient took the Example Cough Syrup yesterday [cite: PUR-SYRUP | 2026-03-04].\n"
            "- Verified Envas 5 mg started on 2026-01-13 [cite: MED-ENVAS | 2026-01-13]."
        )

    tk1 = ClinicalToolkit(scope, memory=mem, rag=rag)
    resp1 = ClinicalAgentRunner(tk1, llm_synthesizer=_contradicting_llm).run(
        "Review my medications and cough history"
    )
    assert resp1.verification_passed is False
    assert any(x.startswith("unsupported_value:MED-ENVAS:50 mg") for x in resp1.unsupported_citations)
    assert any(x.startswith("contradicted_purchase_use:PUR-SYRUP") for x in resp1.unsupported_citations)
    assert "50 mg" not in resp1.doctor_brief
    assert "Patient took the Example Cough Syrup" not in resp1.doctor_brief
    assert "Verified Envas 5 mg" in resp1.doctor_brief

    # (2) Real wall-clock deadline cancels slow LLM and returns verified deterministic fallback
    def _slow_llm(query: str, ledger: dict[str, dict[str, object]]) -> str:
        time.sleep(0.8)
        return "Never returned in time"

    tk2 = ClinicalToolkit(scope, memory=mem, rag=rag)
    t0 = time.perf_counter()
    resp2 = ClinicalAgentRunner(
        tk2, llm_synthesizer=_slow_llm, llm_timeout_seconds=0.12
    ).run("Review my medications")
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.6
    assert resp2.timed_out is True
    assert resp2.verification_passed is True
    assert "PRE-VISIT CLINICAL BRIEF" in resp2.doctor_brief

    # (3) Encrypted, sharded, thread-safe PersistentThreadStore with zero plaintext on disk & purge
    enc = EnvelopeEncryptor(key=Fernet.generate_key(), key_id="audit-a19-key")
    store = PersistentThreadStore(tmp_path / "threads", encryptor=enc, retention_days=7)

    def _write_turn(idx: int) -> None:
        store.save_turn(
            AgentTurnCheckpoint(
                thread_id="t-1",
                patient_id="PAT-A19",
                turn_index=idx,
                query=f"Sensitive cough question #{idx}",
                intent="cough_workup",
                cited_ids=["MED-ENVAS"],
                doctor_brief="CONFIDENTIAL_ENALAPRIL_BRIEF",
                verification_passed=True,
            )
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(_write_turn, [1, 2, 3, 4]))

    # Raw files on disk MUST NOT contain plaintext PHI or brief text
    disk_files = list((tmp_path / "threads").rglob("*.enc.jsonl"))
    assert len(disk_files) == 1
    raw_disk = disk_files[0].read_text(encoding="utf-8")
    assert "CONFIDENTIAL_ENALAPRIL_BRIEF" not in raw_disk
    assert "Sensitive cough question" not in raw_disk
    assert "PAT-A19" not in raw_disk

    loaded = store.load_thread("t-1", "PAT-A19")
    assert [t.turn_index for t in loaded] == [1, 2, 3, 4]
    assert store.load_thread("t-1", "PAT-OTHER") == []
    assert store.purge_patient("PAT-A19") == 1
    assert store.load_thread("t-1", "PAT-A19") == []


def test_a20_controlled_terminology_egress_and_limit_aware_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert validate_controlled_clinical_term("essential hypertension") == "essential hypertension"
    assert validate_controlled_clinical_term("hemoglobin A1c") == "hemoglobin A1c"

    with pytest.raises(ValueError, match="Blocked outbound"):
        validate_controlled_clinical_term("hypertension 9876543210")
    with pytest.raises(ValueError, match="Blocked outbound"):
        validate_controlled_clinical_term("hypertension 2026-01-13")
    with pytest.raises(ValueError, match="Blocked outbound"):
        validate_controlled_clinical_term("this is a long free text clinical note sentence")

    calls: list[int] = []

    def _fake_get(url: str, params: dict[str, str], timeout: float) -> SimpleNamespace:
        lim = int(params["maxList"])
        calls.append(lim)
        rows = [["I10", "Essential hypertension"], ["I11.0", "Hypertensive heart disease"], ["I12.9", "Hypertensive CKD"]][:lim]
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: [len(rows), [r[0] for r in rows], None, rows],
            request=SimpleNamespace(url=f"{url}?maxList={lim}"),
        )

    monkeypatch.setattr("medai.p07_medicine.terminology_service.httpx.get", _fake_get)
    svc = PublicTerminologyService()
    r1 = svc.search_icd10("hypertension", max_results=1)
    r3 = svc.search_icd10("hypertension", max_results=3)
    assert len(r1) == 1
    assert len(r3) == 3
    assert calls == [1, 3]


def test_a04_a24_production_fail_closed_demo_disabled_and_config_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")

    # A04: Unified AI gateway disables demo-session & synthetic seeding in production
    prod_ai = create_unified_ai_app()
    client = TestClient(prod_ai)
    r = client.post("/v1/auth/demo-session", json={"actor_id": "u1", "owned_patient_ids": ["PAT-IN-001"]})
    assert r.status_code == 403

    # A24: validate_runtime rejects missing, placeholder, SQLite, superuser, unauthenticated Redis & insecure MinIO
    for k in ("MEDAI_API_URL", "MEDAI_REDIS", "MEDAI_MINIO", "MEDAI_MINIO_USER", "MEDAI_MINIO_SECRET", "MEDAI_VAULT_ENCRYPTION_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError, match="Missing production settings"):
        validate_runtime("api")

    monkeypatch.setenv("MEDAI_API_URL", "postgresql+psycopg://medai_api:CHANGE_ME_SECRET@postgres:5432/medai")
    monkeypatch.setenv("MEDAI_REDIS", "redis://:secret@redis:6379/0")
    monkeypatch.setenv("MEDAI_MINIO", "minio:9000")
    monkeypatch.setenv("MEDAI_MINIO_USER", "vaultuser")
    monkeypatch.setenv("MEDAI_MINIO_SECRET", "vaultsecret")
    monkeypatch.setenv("MEDAI_MINIO_TLS", "true")
    monkeypatch.setenv("MEDAI_VAULT_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    with pytest.raises(RuntimeError, match="Placeholder production secrets"):
        validate_runtime("api")

    # Valid production config passes cleanly
    monkeypatch.setenv("MEDAI_API_URL", "postgresql+psycopg://medai_api:strong_prod_pw@postgres:5432/medai")
    validate_runtime("api")


def test_a23_filtered_persisted_retrieval_scale_and_diagnostics() -> None:
    rag = HybridMedicalRAG()
    chunks: list[ClinicalChunk] = []
    vectors: dict[str, list[float]] = {}
    for p_idx in range(10):
        pid = f"PAT-SCALE-{p_idx:02d}"
        for r_idx in range(40):
            txt = (
                f"Patient {pid} visit {r_idx}: started Envas 5 mg Enalapril ACE inhibitor"
                if r_idx == 7 and p_idx == 3
                else f"Patient {pid} routine visit {r_idx}: blood pressure stable follow-up"
            )
            ch = ClinicalChunk(
                chunk_id=f"{pid}:SRC-{r_idx}:v1:0",
                patient_id=pid,
                visit_date=f"2025-{(r_idx % 12) + 1:02d}-15",
                doc_type="encounter",
                section="assessment",
                source_id=f"SRC-{r_idx}",
                source_version="v1",
                content=txt,
                contextual_text=txt,
                content_sha256="scale-hash",
            )
            chunks.append(ch)
            vectors[ch.chunk_id] = rag.embedder.embed_query(txt).tolist()

    loaded = rag.load_persisted_chunks(chunks, vectors)
    assert loaded == 400

    flt = VectorSearchFilter(patient_id="PAT-SCALE-03", authorized_patient_ids={"PAT-SCALE-03"})
    t0 = time.perf_counter()
    hits = rag.retrieve_chunks("Enalapril ACE inhibitor Envas", flt, top_k=5)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert hits
    assert all(h.chunk.patient_id == "PAT-SCALE-03" for h in hits)
    assert hits[0].chunk.source_id == "SRC-7"
    assert elapsed_ms < 250.0

    diag = rag.diagnostics(index_source="postgres_persisted_chunks", ips_version=2)
    assert diag["embedder_model_id"] == "medai/hashed-clinical-768"
    assert diag["indexed_chunk_count"] == 400
    assert diag["index_source"] == "postgres_persisted_chunks"
    assert diag["ips_version"] == 2


def test_a07_a08_a11_deploy_and_ci_contracts() -> None:
    dockerfile = (ROOT / "deploy" / "Dockerfile.backend").read_text(encoding="utf-8")
    assert "clamav" in dockerfile
    assert "clamscan --version" in dockerfile
    assert "--extra u4-rag" in dockerfile
    assert "backend.ai_bridge" in dockerfile

    compose = (ROOT / "deploy" / "docker-compose.prod.yml").read_text(encoding="utf-8")
    assert "outbox-relay:" in compose
    assert "MEDAI_API_URL:" in compose
    assert "MEDAI_WORKER_URL:" in compose
    assert "MEDAI_REDIS:" in compose
    assert "MEDAI_MINIO:" in compose
    assert "MEDAI_VAULT_ENCRYPTION_KEY:" in compose
    assert "celery -A backend.worker inspect ping" in compose
    assert 'NEXT_PUBLIC_SYNTHETIC_DEMO: "false"' in compose

    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "postgres-rls-and-bridge-integration:" in ci
    assert "pgvector/pgvector:pg16" in ci
    assert "tests/test_workflows.py" in ci
    assert "tests/integration/test_live_postgres_ai_bridge.py" in ci
    assert 'NEXT_PUBLIC_SYNTHETIC_DEMO: "false"' in ci
