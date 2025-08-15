"""P10-05: Separate Versioned External Clinical Knowledge Retriever (Layer 3 — Strictly Isolated from Patients)."""

from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
from pydantic import BaseModel
from rank_bm25 import BM25Okapi

from medai.p09_embeddings.embedder import Embedder, HashedMedicalEmbedder, cosine_similarity_matrix
from medai.p10_rag.bm25_retriever import bm25_tokenize


class ClinicalKnowledgeChunk(BaseModel):
    knowledge_id: str
    source_name: str
    source_url: str
    version: str
    retrieved_at: datetime
    topic: str
    drug_atc: str | None = None
    content: str


class KnowledgeHit(BaseModel):
    chunk: ClinicalKnowledgeChunk
    score: float
    rank: int


DEFAULT_CLINICAL_KNOWLEDGE: list[ClinicalKnowledgeChunk] = [
    ClinicalKnowledgeChunk(
        knowledge_id="KNOW-OPENFDA-ENALAPRIL-COUGH",
        source_name="openFDA Drug Label — Enalapril Maleate",
        source_url="https://api.fda.gov/drug/label.json?search=openfda.generic_name:enalapril",
        version="2025-10",
        retrieved_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
        topic="ACE inhibitor induced persistent dry cough",
        drug_atc="C09AA02",
        content=(
            "Presumably due to inhibition of degradation of endogenous bradykinin, persistent nonproductive dry cough "
            "has been reported with all ACE inhibitors including enalapril, always resolving after discontinuation. "
            "ACE inhibitor-induced cough should be considered in the differential diagnosis of persistent dry cough."
        ),
    ),
    ClinicalKnowledgeChunk(
        knowledge_id="KNOW-OPENFDA-NSAID-ACEI-RENAL",
        source_name="openFDA Drug Label — NSAID / ACE Inhibitor Interaction",
        source_url="https://api.fda.gov/drug/label.json?search=openfda.generic_name:ibuprofen",
        version="2025-09",
        retrieved_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
        topic="NSAID + ACE inhibitor renal impairment and hypertension",
        drug_atc="M01AE01",
        content=(
            "Co-administration of NSAIDs such as ibuprofen with ACE inhibitors may result in deterioration of renal "
            "function, including possible acute renal failure, particularly in patients with rising serum creatinine "
            "or compromised renal function, and may diminish antihypertensive efficacy."
        ),
    ),
    ClinicalKnowledgeChunk(
        knowledge_id="KNOW-OPENFDA-PARACETAMOL-DUP",
        source_name="openFDA / CDSCO Paracetamol Labeling",
        source_url="https://api.fda.gov/drug/label.json?search=openfda.generic_name:acetaminophen",
        version="2025-08",
        retrieved_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
        topic="Duplicate acetaminophen / paracetamol hepatotoxicity warning",
        drug_atc="N02BE01",
        content=(
            "Severe liver damage may occur if a patient takes multiple products containing acetaminophen (paracetamol) "
            "concurrently (for example Dolo-650 together with combination tablets like Combiflam) exceeding the "
            "recommended maximum daily dose."
        ),
    ),
    ClinicalKnowledgeChunk(
        knowledge_id="KNOW-ICMR-DM-MONITORING",
        source_name="ICMR Guidelines for Management of Type 2 Diabetes",
        source_url="https://main.icmr.nic.in",
        version="2024-01",
        retrieved_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
        topic="Type 2 Diabetes HbA1c and renal monitoring",
        content=(
            "Patients with Type 2 Diabetes Mellitus should undergo periodic HbA1c monitoring (every 3-6 months), "
            "annual serum creatinine and eGFR assessment for diabetic nephropathy, and annual retinal and foot screening."
        ),
    ),
]


class ClinicalKnowledgeRetriever:
    """Physically isolated Layer 3 retriever — zero patient rows can ever be inserted or returned."""

    def __init__(self, embedder: Embedder | None = None, seed_defaults: bool = True) -> None:
        self.embedder: Embedder = embedder or HashedMedicalEmbedder()
        self._items: list[ClinicalKnowledgeChunk] = []
        self._matrix: np.ndarray | None = None
        if seed_defaults:
            self.add_knowledge(DEFAULT_CLINICAL_KNOWLEDGE)

    def add_knowledge(self, items: list[ClinicalKnowledgeChunk]) -> int:
        # Replace by knowledge_id for clean versioning
        incoming_ids = {i.knowledge_id for i in items}
        self._items = [x for x in self._items if x.knowledge_id not in incoming_ids]
        self._items.extend(items)
        self._matrix = self.embedder.embed_documents([f"{i.topic} {i.content}" for i in self._items])
        return len(items)

    def search(self, query: str, top_k: int = 3) -> list[KnowledgeHit]:
        if not self._items or self._matrix is None:
            return []
        q_vec = self.embedder.embed_query(query)
        dense_scores = cosine_similarity_matrix(q_vec, self._matrix)

        bm25 = BM25Okapi([bm25_tokenize(f"{i.topic} {i.content}") for i in self._items])
        lex_scores = bm25.get_scores(bm25_tokenize(query))
        max_lex = float(max(lex_scores)) if len(lex_scores) else 0.0

        combined: list[tuple[float, ClinicalKnowledgeChunk]] = []
        for idx, item in enumerate(self._items):
            lex_norm = float(lex_scores[idx]) / max_lex if max_lex > 0 else 0.0
            score = 0.6 * float(dense_scores[idx]) + 0.4 * lex_norm
            combined.append((score, item))

        combined.sort(key=lambda x: x[0], reverse=True)
        return [
            KnowledgeHit(chunk=item, score=round(score, 5), rank=rank)
            for rank, (score, item) in enumerate(combined[:top_k], start=1)
        ]
