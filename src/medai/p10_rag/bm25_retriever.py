"""P10-02 & P10-04: Dedicated Okapi BM25 Retriever (Separate from PostgreSQL Full-Text Ranking)."""

from __future__ import annotations

import re

from pydantic import BaseModel
from rank_bm25 import BM25Okapi

from medai.p09_embeddings.chunker import ClinicalChunk
from medai.p09_embeddings.vector_store import VectorSearchFilter

# Preserves hyphenated drug names, dosages, ICD-10 and LOINC codes as intact tokens
_BM25_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-./][a-z0-9]+)*")


def bm25_tokenize(text: str) -> list[str]:
    return _BM25_TOKEN_RE.findall(text.lower())


class Bm25Hit(BaseModel):
    chunk: ClinicalChunk
    score: float
    rank: int


class DedicatedBm25Retriever:
    """Dedicated Okapi BM25 lexical index with per-patient caching and mandatory pre-filtering BEFORE ranking."""

    def __init__(self) -> None:
        self._chunks_by_id: dict[str, ClinicalChunk] = {}
        # Cache (chunks, bm25) per patient_id to avoid re-tokenizing on every query (P17-03)
        self._patient_cache: dict[str, tuple[list[ClinicalChunk], BM25Okapi]] = {}

    def _invalidate_patient(self, patient_id: str) -> None:
        self._patient_cache.pop(patient_id, None)

    def upsert_chunks(self, chunks: list[ClinicalChunk]) -> int:
        sources_updating = {(c.patient_id, c.source_id) for c in chunks}
        affected_patients = {c.patient_id for c in chunks}
        for cid in list(self._chunks_by_id.keys()):
            c = self._chunks_by_id[cid]
            if (c.patient_id, c.source_id) in sources_updating:
                self._chunks_by_id.pop(cid, None)
        for c in chunks:
            self._chunks_by_id[c.chunk_id] = c
        for pid in affected_patients:
            self._invalidate_patient(pid)
        return len(chunks)

    def delete_by_source(self, patient_id: str, source_id: str) -> int:
        removed = 0
        for cid in list(self._chunks_by_id.keys()):
            c = self._chunks_by_id[cid]
            if c.patient_id == patient_id and c.source_id == source_id:
                self._chunks_by_id.pop(cid, None)
                removed += 1
        if removed:
            self._invalidate_patient(patient_id)
        return removed

    def _matches_pre_filter(self, chunk: ClinicalChunk, flt: VectorSearchFilter) -> bool:
        if chunk.patient_id != flt.patient_id:
            return False
        if flt.authorized_patient_ids and chunk.patient_id not in flt.authorized_patient_ids:
            return False
        if chunk.verification_state not in flt.allowed_verification_states:
            return False
        if flt.doc_types and chunk.doc_type not in flt.doc_types:
            return False
        if flt.sections and chunk.section not in flt.sections:
            return False
        if flt.date_from and chunk.visit_date and chunk.visit_date < flt.date_from:
            return False
        return not (flt.date_to and chunk.visit_date and chunk.visit_date > flt.date_to)

    def _get_or_build_patient_index(self, patient_id: str) -> tuple[list[ClinicalChunk], BM25Okapi] | None:
        cached = self._patient_cache.get(patient_id)
        if cached is not None:
            return cached
        patient_chunks = [c for c in self._chunks_by_id.values() if c.patient_id == patient_id]
        if not patient_chunks:
            return None
        tokenized = [bm25_tokenize(c.contextual_text) for c in patient_chunks]
        index = BM25Okapi(tokenized)
        self._patient_cache[patient_id] = (patient_chunks, index)
        return patient_chunks, index

    def search(
        self,
        query: str,
        flt: VectorSearchFilter,
        top_k: int = 10,
    ) -> list[Bm25Hit]:
        if flt.authorized_patient_ids and flt.patient_id not in flt.authorized_patient_ids:
            raise PermissionError(f"Unauthorized patient scope: {flt.patient_id}")

        q_tokens = bm25_tokenize(query)
        if not q_tokens:
            return []

        has_narrow_filters = bool(
            flt.doc_types
            or flt.sections
            or flt.date_from
            or flt.date_to
            or flt.allowed_verification_states != {"verified", "patient_reported", "unconfirmed"}
        )

        if not has_narrow_filters:
            built = self._get_or_build_patient_index(flt.patient_id)
            if not built:
                return []
            eligible, bm25 = built
        else:
            eligible = [c for c in self._chunks_by_id.values() if self._matches_pre_filter(c, flt)]
            if not eligible:
                return []
            bm25 = BM25Okapi([bm25_tokenize(c.contextual_text) for c in eligible])

        scores = bm25.get_scores(q_tokens)
        ranked = sorted(
            [(float(scores[i]), eligible[i]) for i in range(len(eligible))],
            key=lambda x: x[0],
            reverse=True,
        )
        hits: list[Bm25Hit] = []
        for rank_idx, (score, chunk) in enumerate(ranked[:top_k], start=1):
            if score <= 0.0:
                continue
            hits.append(Bm25Hit(chunk=chunk, score=round(score, 5), rank=rank_idx))
        return hits


def build_postgres_fts_sql() -> str:
    """Reference PostgreSQL tsvector query (kept distinct from DedicatedBm25Retriever per P10-02)."""
    return """
    SELECT chunk_id, document_ref_id, section, visit_date, content,
           ts_rank_cd(content_tsv, websearch_to_tsquery('english', %(query)s)) AS fts_score
    FROM patient_chunks
    WHERE patient_id = %(patient_id)s
      AND (metadata->>'verification_state') = ANY(%(allowed_states)s)
      AND content_tsv @@ websearch_to_tsquery('english', %(query)s)
    ORDER BY fts_score DESC
    LIMIT %(top_k)s;
    """.strip()
