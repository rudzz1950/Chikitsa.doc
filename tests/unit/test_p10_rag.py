"""Unit & held-out ablation tests for Phase 10 — Hybrid Medical RAG."""

from __future__ import annotations

from pathlib import Path

import pytest

from medai.p09_embeddings.chunker import ClinicalChunk
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.assembler import assemble_cited_context
from medai.p10_rag.fusion_rerank import RankedChunk
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG, evaluate_ablation_on_synthetic_cohort
from medai.p10_rag.query_processor import process_clinical_query


def test_query_processor_expands_medical_synonyms_and_preserves_exact_tokens() -> None:
    pq = process_clinical_query("Patient has shortness of breath on Envas 5mg and HbA1c 7.8% (E11.9)")
    assert "dyspnea" in pq.added_synonyms
    assert "enalapril" in pq.added_synonyms
    preserved_lower = {t.lower() for t in pq.preserved_tokens}
    assert "5mg" in preserved_lower
    assert "hba1c" in preserved_lower
    assert "e11.9" in preserved_lower


def test_3_layer_hybrid_rag_on_golden_dry_cough_and_distractor_isolation() -> None:
    golden_dir = Path("data/golden_cases/generated")
    if not (golden_dir / "pat_in_001_fhir_bundle.json").exists():
        pytest.skip("Golden dataset not generated")

    rag = HybridMedicalRAG()
    rag.index_fhir_case(
        golden_dir / "pat_in_001_fhir_bundle.json",
        patient_id_override="PAT-IN-001",
        purchases_path=golden_dir / "purchase_log_seed.json",
    )
    rag.index_fhir_case(
        golden_dir / "pat_in_002_fhir_bundle.json",
        patient_id_override="PAT-IN-002",
    )

    # Layer 1 exact lab trends (Creatinine increasing 0.9 -> 1.1 -> 1.3 mg/dL)
    trends = rag.structured.get_lab_trends("PAT-IN-001", test_filter="2160-0")
    assert len(trends) == 1
    assert trends[0].direction == "increasing"
    assert trends[0].points[-1][1] == 1.3

    # Layer 2 + Layer 3 Hybrid RAG with citations & token budget
    flt = VectorSearchFilter(patient_id="PAT-IN-001", authorized_patient_ids={"PAT-IN-001"})
    ctx = rag.retrieve_and_assemble(
        "Why might PAT-IN-001 have a persistent dry cough on Envas 5mg?",
        flt,
        token_budget=1800,
    )
    assert ctx.used_tokens <= 1800
    # Zero cross-patient leakage from PAT-IN-002 (Asthma/TB)
    assert "Asthma" not in ctx.rendered_context
    assert "Tuberculosis" not in ctx.rendered_context
    # Patient citations include Envas/Enalapril, and Layer 3 includes openFDA ACE-i cough knowledge
    assert any("ENVAS" in c.record_id for c in ctx.patient_citations)
    assert any("ENALAPRIL-COUGH" in k.record_id for k in ctx.knowledge_citations)


def test_assembler_preserves_conflicting_medication_evidence_with_citations() -> None:
    c_active = ClinicalChunk(
        chunk_id="p:m1:v1:0",
        patient_id="P1",
        visit_date="2026-01-12",
        hospital="Apollo",
        doc_type="fhir_medication_statement",
        section="medications",
        source_id="MedicationStatement/m1",
        content="Medication: Envas 5mg. Status: active.",
        contextual_text="[2026-01-12 | Apollo] Medication: Envas 5mg. Status: active.",
        content_sha256="a" * 64,
        metadata={"status": "active"},
    )
    c_stopped = ClinicalChunk(
        chunk_id="p:m2:v1:0",
        patient_id="P1",
        visit_date="2026-03-01",
        hospital="Clinic B",
        doc_type="fhir_medication_statement",
        section="medications",
        source_id="MedicationStatement/m2",
        content="Medication: Envas 5mg. Status: stopped. Stop reason: dry cough.",
        contextual_text="[2026-03-01 | Clinic B] Medication: Envas 5mg. Status: stopped.",
        content_sha256="b" * 64,
        metadata={"status": "stopped"},
    )
    assembled = assemble_cited_context(
        "P1",
        structured_facts=[],
        ranked_chunks=[
            RankedChunk(chunk=c_active, rrf_score=0.5, rerank_score=0.8, final_score=0.8),
            RankedChunk(chunk=c_stopped, rrf_score=0.5, rerank_score=0.9, final_score=0.9),
        ],
    )
    assert len(assembled.conflicts) == 1
    assert set(assembled.conflicts[0].conflicting_record_ids) == {
        "MedicationStatement/m1",
        "MedicationStatement/m2",
    }
    assert len(assembled.patient_citations) == 2


def test_ablation_hybrid_rag_beats_or_matches_single_method_with_zero_leakage() -> None:
    synthetic_dir = Path("data/synthetic")
    held_out = [f"case-{i:03d}" for i in range(41, 51)]
    if not (synthetic_dir / held_out[0] / "history.json").exists():
        pytest.skip("Synthetic cohort case-041..050 not present")

    results = evaluate_ablation_on_synthetic_cohort(synthetic_dir, held_out)
    by_mode = {r.mode: r for r in results}

    for r in results:
        assert r.queries_evaluated == 50  # 10 held-out patients x 5 questions each
        assert r.cross_patient_leakage_rate == 0.0

    # Hybrid RRF + Rerank should achieve strong Recall@5 and MRR on held-out synthetic questions
    assert by_mode["hybrid_rrf_rerank"].recall_at_5 >= 0.85
    assert by_mode["hybrid_rrf_rerank"].mrr >= 0.70
    assert by_mode["hybrid_rrf_rerank"].recall_at_5 >= by_mode["dense_only"].recall_at_5
