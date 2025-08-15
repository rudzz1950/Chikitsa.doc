"""Unit & exit-check tests for Phase 09 — Embeddings & Vector Retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from medai.p09_embeddings.chunker import chunk_clinical_note, chunk_fhir_bundle_file
from medai.p09_embeddings.embedder import HashedMedicalEmbedder, benchmark_embedder
from medai.p09_embeddings.vector_store import (
    InMemoryVectorStore,
    VectorSearchFilter,
    create_vector_search_router,
)


def test_clinical_section_aware_chunker_preserves_headers_metadata_and_offsets() -> None:
    note = (
        "Chief Complaint:\nPersistent dry cough for 3 weeks.\n\n"
        "Past Medical History:\nGERD in 2024, resolved after Pan-D.\n\n"
        "Assessment & Plan:\nReview Envas 5mg (Enalapril) ACE inhibitor induced dry cough."
    )
    chunks = chunk_clinical_note(
        note,
        patient_id="PAT-IN-001",
        source_id="NOTE-APOLLO-01",
        encounter_id="ENC-01",
        visit_date="2026-03-04",
        hospital="Apollo Hospitals",
        doctor="Dr. Rajesh Sharma",
    )
    assert [c.section for c in chunks] == ["chief_complaint", "past_medical_history", "assessment_plan"]
    for c in chunks:
        assert c.patient_id == "PAT-IN-001"
        assert c.char_end > c.char_start
        assert note[c.char_start : c.char_end].strip() == c.content


def test_embedder_cosine_separation_and_vector_store_isolation_deletion_and_reindex() -> None:
    emb_v1 = HashedMedicalEmbedder(dimensions=768)
    bench = benchmark_embedder(
        emb_v1,
        ["Patient presents with dyspnea on exertion", "Allergy to Penicillin rash"],
    )
    assert bench.separation_margin > 0.15

    store = InMemoryVectorStore(emb_v1)
    p1_chunks = chunk_clinical_note(
        "Assessment & Plan:\nStarted Envas 5mg (Enalapril) for Essential Hypertension.",
        patient_id="PAT-IN-001",
        source_id="NOTE-P1-01",
        visit_date="2026-01-12",
    )
    p2_chunks = chunk_clinical_note(
        "Past Medical History:\nBronchial Asthma and prior Pulmonary Tuberculosis (ATT 2020).",
        patient_id="PAT-IN-002",
        source_id="NOTE-P2-01",
        visit_date="2023-11-05",
    )
    store.upsert_chunks(p1_chunks + p2_chunks)

    # Strict patient isolation: PAT-IN-001 query for asthma/TB MUST return 0 hits from PAT-IN-002
    hits_p1 = store.search(
        "asthma pulmonary tuberculosis",
        VectorSearchFilter(patient_id="PAT-IN-001", authorized_patient_ids={"PAT-IN-001"}),
    )
    assert all(h.chunk.patient_id == "PAT-IN-001" for h in hits_p1)

    # Unauthorized patient scope raises PermissionError BEFORE retrieval
    with pytest.raises(PermissionError):
        store.search(
            "asthma",
            VectorSearchFilter(patient_id="PAT-IN-002", authorized_patient_ids={"PAT-IN-001"}),
        )

    # Phase 09 exit check: removed evidence disappears immediately from search
    removed = store.delete_by_source("PAT-IN-001", "NOTE-P1-01")
    assert removed == 1
    assert (
        store.search(
            "Envas Enalapril",
            VectorSearchFilter(patient_id="PAT-IN-001", authorized_patient_ids={"PAT-IN-001"}),
        )
        == []
    )

    # P09-08: Reindexing with a new embedding model updates stored model version
    emb_v2 = HashedMedicalEmbedder(dimensions=512)
    emb_v2.model_id = "medai/hashed-clinical-512-v2"
    reindexed = store.reindex_with_embedder(emb_v2)
    assert reindexed == 1
    p2_hits = store.search(
        "asthma",
        VectorSearchFilter(patient_id="PAT-IN-002", authorized_patient_ids={"PAT-IN-002"}),
    )
    assert p2_hits[0].embedding_model_id == "medai/hashed-clinical-512-v2"


def test_scoped_vector_search_api_and_synthetic_case_chunking() -> None:
    case_dir = Path("data/synthetic/case-001")
    if not case_dir.exists():
        pytest.skip("Synthetic cohort case-001 not present")

    chunks = chunk_fhir_bundle_file(
        case_dir / "history.json",
        patient_id_override="case-001-p",
        purchases_path=case_dir / "purchases.json",
    )
    assert len(chunks) > 20
    assert any(c.section == "allergies" for c in chunks)
    assert any(c.section == "purchases" and c.verification_state == "unconfirmed" for c in chunks)

    store = InMemoryVectorStore(HashedMedicalEmbedder())
    store.upsert_chunks(chunks)

    app = FastAPI()
    app.include_router(create_vector_search_router(store))
    client = TestClient(app)

    resp = client.post(
        "/v1/patients/case-001-p/search/vector",
        json={"query": "Which allergy was recorded?", "top_k": 3},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["hits"][0]["source_id"] == "AllergyIntolerance/case-001-allergy"
    assert body["hits"][0]["char_end"] > 0
