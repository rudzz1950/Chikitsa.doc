"""Verification tests for core clinical AI upgrades (Indian catalog, NLM terminology, multimodal escalation, live LLM + persistent checkpointer, neural ONNX)."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from backend.extract import extract_with_llm_fallback
from medai.p06_llm.gateway import FixtureReplayGateway, ModelTimeoutError
from medai.p07_medicine.interactions import (
    ActiveMedicationEntry,
    check_cumulative_dose_and_renal_safety,
    check_reviewed_interactions,
    detect_duplicate_ingredients,
)
from medai.p07_medicine.resolver import ProductLookupQuery, VersionedProductCatalog
from medai.p07_medicine.terminology_service import PublicTerminologyService
from medai.p09_embeddings.embedder import FastEmbedOnnxEmbedder
from medai.p10_rag.fusion_rerank import FastEmbedCrossEncoder
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.checkpointer import PersistentThreadStore
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope
from medai.p13_agent.workflow import ClinicalAgentRunner

ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = ROOT / "data" / "indian_fixtures" / "generated"


def test_expanded_indian_medicine_catalog_and_safety_rules() -> None:
    cat = VersionedProductCatalog()
    records = cat.latest_records()
    assert len(records) >= 45

    # FDC resolution: Telma-AM
    telma_am = cat.resolve(ProductLookupQuery(raw_name="Telma-AM"))
    assert telma_am.status == "resolved"
    assert telma_am.matched_record is not None
    inns = {ing.inn.lower() for ing in telma_am.matched_record.formulation.active_ingredients}
    assert inns == {"telmisartan", "amlodipine"}

    # Inhaler dose vs pack-count distinction
    asthalin = cat.resolve(ProductLookupQuery(raw_name="Asthalin Inhaler"))
    assert asthalin.status == "resolved"
    assert asthalin.matched_record is not None
    ing0 = asthalin.matched_record.formulation.active_ingredients[0]
    assert ing0.numerator.value == 100.0
    assert ing0.numerator.unit == "mcg"
    assert ing0.denominator.unit == "puff"
    assert asthalin.matched_record.formulation.pack_size is not None
    assert asthalin.matched_record.formulation.pack_size.value == 200.0

    # Cumulative Acetaminophen alert across Zerodol-P + Dolo-650
    def entry(name, count):
        record = cat.resolve(ProductLookupQuery(raw_name=name)).matched_record
        assert record is not None
        return ActiveMedicationEntry(
            statement_id=record.catalog_id,
            brand_or_name=name,
            catalog_id=record.catalog_id,
            catalog_version=record.version,
            doses_per_day=count,
        )

    meds = [entry("Zerodol-P", 3), entry("Dolo-650", 5)]
    dups = detect_duplicate_ingredients(cat, meds)
    assert any("paracetamol" in d.ingredient_inn.lower() or "acetaminophen" in d.ingredient_inn.lower() for d in dups)

    renal_dose = check_cumulative_dose_and_renal_safety(cat, meds, latest_egfr=55.0)
    assert any("Cumulative confirmed Paracetamol" in f.summary for f in renal_dose)

    # Penicillin allergy check on Augmentin 625 Duo
    aug = [entry("Augmentin 625 Duo", 1)]
    allergy_findings = check_reviewed_interactions(cat, aug, allergies=["Penicillin"])
    assert any(f.interaction_type == "drug_allergy" for f in allergy_findings)


def test_public_terminology_service_zero_phi_and_live_nlm() -> None:
    svc = PublicTerminologyService(timeout=8.0)

    # Zero-PHI guard must block outbound queries containing PHI
    with pytest.raises(ValueError, match="Blocked outbound"):
        svc.search_icd10("hypertension patient_id PAT-IN-001")
    with pytest.raises(ValueError, match="Blocked outbound"):
        svc.search_loinc("HbA1c aarav@example.com")

    # Live NLM Clinical Tables lookup (gracefully skips only if network unreachable)
    try:
        icd_hits = svc.search_icd10("essential hypertension", max_results=3)
        loinc_hits = svc.search_loinc("hemoglobin A1c", max_results=3)
    except httpx.HTTPError as exc:
        pytest.skip(f"NLM Clinical Tables unreachable in offline test environment: {exc}")

    assert len(icd_hits) >= 1
    assert any(m.code.startswith("I10") for m in icd_hits)
    assert len(loinc_hits) >= 1
    assert all(m.system == "loinc" and "-" in m.code for m in loinc_hits)
    # Cache hit returns identical result without error
    assert svc.search_icd10("essential hypertension", max_results=3) == icd_hits


def test_tiered_multimodal_llm_escalation_and_timeout_fallback() -> None:
    receipt_png = FIXTURES_DIR / "pharmacy_receipt_medplus_2026_03.png"
    assert receipt_png.is_file()
    raw = receipt_png.read_bytes()

    # Escalate unstructured pharmacy receipt OCR via FixtureReplayGateway
    gw = FixtureReplayGateway(FIXTURES_DIR)
    candidates = extract_with_llm_fallback(
        raw,
        "image/png",
        gateway=gw,
        fixture_key="pharmacy_receipt_medplus_2026_03",
    )
    assert any(c["kind"] == "Purchase" for c in candidates)
    purchase = next(c for c in candidates if c["kind"] == "Purchase")
    assert purchase["fields"]["use_confirmed"] is False
    assert "multimodal_llm:" in purchase["fields"]["extraction_source"]

    # Graceful fallback when gateway times out
    class _TimeoutGateway:
        def extract_structured(self, req: object) -> object:
            raise ModelTimeoutError("simulated local Ollama timeout")

    fallback = extract_with_llm_fallback(
        raw,
        "image/png",
        gateway=_TimeoutGateway(),
        fixture_key="pharmacy_receipt_medplus_2026_03",
    )
    assert len(fallback) >= 1
    assert all("structured interpretation" in c["missing"] for c in fallback)


def test_live_llm_synthesizer_citation_gate_fallback_and_persistent_checkpoints(
    tmp_path: Path,
) -> None:
    rag = HybridMedicalRAG()
    mem = ContextualMemoryManager(rag=rag)
    mem.set_demographics("PAT-LIVE-1", {"name": "Synthetic Patient"})
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="MED-ENVAS-1",
            patient_id="PAT-LIVE-1",
            record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)",
            status="active",
            event_start="2026-01-13",
        ),
        rebuild=False,
    )
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="SYM-COUGH-1",
            patient_id="PAT-LIVE-1",
            record_type="Symptom",
            label="Persistent dry cough",
            status="active",
            event_start="2026-02-12",
        ),
        rebuild=True,
    )
    scope = ServerBoundScope(patient_id="PAT-LIVE-1", authorized_patient_ids={"PAT-LIVE-1"})
    from medai.p14_security.crypto_audit import EnvelopeEncryptor

    key = EnvelopeEncryptor().key_bytes
    store = PersistentThreadStore(tmp_path / "agent_threads.jsonl", encryptor=EnvelopeEncryptor(key=key))

    # (a) Valid LLM synthesizer citing exact verified evidence ledger records
    def _valid_llm(query: str, ledger: dict[str, dict[str, object]]) -> str:
        assert "MED-ENVAS-1" in ledger
        return (
            "LIVE LLM BRIEF:\n"
            "- Active ACE inhibitor Envas 5 mg started 2026-01-13 [cite: MED-ENVAS-1 | 2026-01-13].\n"
            "- Persistent dry cough began 2026-02-12 [cite: SYM-COUGH-1 | 2026-02-12]."
        )

    tk1 = ClinicalToolkit(scope, memory=mem, rag=rag)
    runner1 = ClinicalAgentRunner(tk1, llm_synthesizer=_valid_llm, thread_store=store)
    resp1 = runner1.run("Why do I have a persistent dry cough?", thread_id="thread-42")
    assert resp1.verification_passed is True
    assert "LIVE LLM BRIEF:" in resp1.doctor_brief
    assert "MED-ENVAS-1" in resp1.cited_ids

    # (b) Hallucinating LLM synthesizer caught & stripped deterministically
    def _hallucinating_llm(query: str, ledger: dict[str, dict[str, object]]) -> str:
        return (
            "- Verified med [cite: MED-ENVAS-1 | 2026-01-13].\n"
            "- Fabricated diagnosis [cite: FAKE-NOTE-999 | 2026-02-01]."
        )

    tk2 = ClinicalToolkit(scope, memory=mem, rag=rag)
    runner2 = ClinicalAgentRunner(tk2, llm_synthesizer=_hallucinating_llm, thread_store=store)
    resp2 = runner2.run("Summarize my cough medications", thread_id="thread-42")
    assert resp2.verification_passed is False
    assert "FAKE-NOTE-999" in resp2.unsupported_citations
    assert "FAKE-NOTE-999" not in resp2.doctor_brief

    # (c) Crashing LLM synthesizer falls back cleanly to verified deterministic brief
    def _broken_llm(query: str, ledger: dict[str, dict[str, object]]) -> str:
        raise RuntimeError("Ollama offline")

    tk3 = ClinicalToolkit(scope, memory=mem, rag=rag)
    runner3 = ClinicalAgentRunner(tk3, llm_synthesizer=_broken_llm, thread_store=store)
    resp3 = runner3.run("Review my cough history", thread_id="thread-42")
    assert resp3.verification_passed is True
    assert "PRE-VISIT CLINICAL BRIEF" in resp3.doctor_brief

    # (d) Durable checkpointer survives across separate store instances & isolates patients
    with pytest.raises(ValueError, match="Decryption failed"):
        PersistentThreadStore(tmp_path / "agent_threads.jsonl").load_thread("thread-42", "PAT-LIVE-1")
    reloaded = PersistentThreadStore(tmp_path / "agent_threads.jsonl", encryptor=EnvelopeEncryptor(key=key))
    turns = reloaded.load_thread("thread-42", "PAT-LIVE-1")
    assert [t.turn_index for t in turns] == [1, 2, 3]
    assert reloaded.load_thread("thread-42", "PAT-OTHER-999") == []


def test_live_neural_onnx_embedder_and_cross_encoder_smoke() -> None:
    embedder = FastEmbedOnnxEmbedder(model_name="BAAI/bge-small-en-v1.5")
    vecs = embedder.embed_documents(
        [
            "Enalapril ACE inhibitor induced persistent dry cough",
            "ACEi adverse reaction causing chronic nonproductive cough",
            "Annual dental cleaning with normal enamel",
        ]
    )
    assert vecs.shape == (3, 384)
    # Related clinical pair cosine must exceed unrelated pair cosine
    assert float(vecs[0] @ vecs[1]) > float(vecs[0] @ vecs[2])

    ce = FastEmbedCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2")
    scores = ce.score_pairs(
        "Which blood pressure medicine caused dry cough?",
        [
            "Started Tab. Envas 5 mg (Enalapril, ACE inhibitor) on 2026-01-13; dry cough developed.",
            "Normal bilateral knee radiograph with no fracture.",
        ],
    )
    assert len(scores) == 2
    assert scores[0] > scores[1] + 2.0
