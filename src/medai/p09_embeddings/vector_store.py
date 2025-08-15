"""P09-05 to P09-09: Scoped Versioned Vector Store (In-Memory + PostgreSQL/pgvector), API & Reindexing."""

from __future__ import annotations

import json
import time
from typing import Any

import numpy as np
import psycopg
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from medai.p09_embeddings.chunker import ClinicalChunk, VerificationState
from medai.p09_embeddings.embedder import Embedder, cosine_similarity_matrix


class VectorSearchFilter(BaseModel):
    """Mandatory pre-filter applied BEFORE similarity ranking (P09-06)."""

    patient_id: str
    authorized_patient_ids: set[str] = Field(default_factory=set)
    allowed_verification_states: set[VerificationState] = Field(
        default_factory=lambda: {"verified", "patient_reported", "unconfirmed"}
    )
    doc_types: set[str] | None = None
    sections: set[str] | None = None
    date_from: str | None = None
    date_to: str | None = None


class VectorSearchHit(BaseModel):
    chunk: ClinicalChunk
    score: float
    rank: int
    embedding_model_id: str


class InMemoryVectorStore:
    """Fast, exact-semantics versioned vector store with strict pre-filtering & delete/reindex support."""

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self._chunks: dict[str, ClinicalChunk] = {}
        self._vectors: dict[str, np.ndarray] = {}
        self._model_by_chunk: dict[str, str] = {}

    @property
    def count(self) -> int:
        return len(self._chunks)

    def upsert_chunks(self, chunks: list[ClinicalChunk]) -> int:
        if not chunks:
            return 0
        # Idempotent upsert: if source_id already exists with a different version, remove stale chunks first
        sources_updating = {(c.patient_id, c.source_id) for c in chunks}
        for cid in list(self._chunks.keys()):
            existing = self._chunks[cid]
            if (existing.patient_id, existing.source_id) in sources_updating:
                self._chunks.pop(cid, None)
                self._vectors.pop(cid, None)
                self._model_by_chunk.pop(cid, None)

        vecs = self.embedder.embed_documents([c.contextual_text for c in chunks])
        for chunk, vec in zip(chunks, vecs):
            self._chunks[chunk.chunk_id] = chunk
            self._vectors[chunk.chunk_id] = vec
            self._model_by_chunk[chunk.chunk_id] = self.embedder.model_id
        return len(chunks)

    def delete_by_source(self, patient_id: str, source_id: str) -> int:
        """Remove all chunks for a deleted/revoked source so removed evidence disappears immediately."""
        removed = 0
        for cid in list(self._chunks.keys()):
            c = self._chunks[cid]
            if c.patient_id == patient_id and c.source_id == source_id:
                self._chunks.pop(cid, None)
                self._vectors.pop(cid, None)
                self._model_by_chunk.pop(cid, None)
                removed += 1
        return removed

    def reindex_with_embedder(self, new_embedder: Embedder) -> int:
        """P09-08: Recompute embeddings across all active chunks after an embedding model upgrade."""
        self.embedder = new_embedder
        all_chunks = list(self._chunks.values())
        if not all_chunks:
            return 0
        vecs = self.embedder.embed_documents([c.contextual_text for c in all_chunks])
        for chunk, vec in zip(all_chunks, vecs):
            self._vectors[chunk.chunk_id] = vec
            self._model_by_chunk[chunk.chunk_id] = self.embedder.model_id
        return len(all_chunks)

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

    def search(
        self,
        query: str,
        flt: VectorSearchFilter,
        top_k: int = 10,
    ) -> list[VectorSearchHit]:
        # Authorization check BEFORE touching vectors
        if flt.authorized_patient_ids and flt.patient_id not in flt.authorized_patient_ids:
            raise PermissionError(f"Unauthorized patient scope: {flt.patient_id}")

        eligible = [c for c in self._chunks.values() if self._matches_pre_filter(c, flt)]
        if not eligible:
            return []

        q_vec = self.embedder.embed_query(query)
        mat = np.vstack([self._vectors[c.chunk_id] for c in eligible])
        scores = cosine_similarity_matrix(q_vec, mat)

        order = np.argsort(-scores)[:top_k]
        hits: list[VectorSearchHit] = []
        for rank_idx, idx in enumerate(order, start=1):
            c = eligible[int(idx)]
            hits.append(
                VectorSearchHit(
                    chunk=c,
                    score=round(float(scores[int(idx)]), 5),
                    rank=rank_idx,
                    embedding_model_id=self._model_by_chunk.get(c.chunk_id, self.embedder.model_id),
                )
            )
        return hits


class PgVectorStore:
    """P09-05 & P09-09: PostgreSQL + pgvector production adapter with pre-filtering & EXPLAIN plan inspector."""

    def __init__(self, dsn: str, embedder: Embedder) -> None:
        self.dsn = dsn
        self.embedder = embedder

    def upsert_chunks(self, chunks: list[ClinicalChunk]) -> int:
        if not chunks:
            return 0
        vecs = self.embedder.embed_documents([c.contextual_text for c in chunks])
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            for c, v in zip(chunks, vecs):
                cur.execute(
                    "DELETE FROM patient_chunks WHERE patient_id = %s AND document_ref_id = %s AND chunk_index = %s",
                    (c.patient_id, c.source_id, c.chunk_index),
                )
                meta = {
                    **c.metadata,
                    "source_version": c.source_version,
                    "char_start": c.char_start,
                    "char_end": c.char_end,
                    "verification_state": c.verification_state,
                    "embedding_model_id": self.embedder.model_id,
                }
                cur.execute(
                    """
                    INSERT INTO patient_chunks (
                        patient_id, encounter_id, visit_date, hospital, doctor,
                        doc_type, section, document_ref_id, chunk_index,
                        content, contextual_text, embedding, metadata
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s::jsonb)
                    """,
                    (
                        c.patient_id,
                        c.encounter_id,
                        c.visit_date,
                        c.hospital,
                        c.doctor,
                        c.doc_type,
                        c.section,
                        c.source_id,
                        c.chunk_index,
                        c.content,
                        c.contextual_text,
                        "[" + ",".join(f"{x:.6f}" for x in v.tolist()) + "]",
                        json.dumps(meta),
                    ),
                )
            conn.commit()
        return len(chunks)

    def delete_by_source(self, patient_id: str, source_id: str) -> int:
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM patient_chunks WHERE patient_id = %s AND document_ref_id = %s",
                (patient_id, source_id),
            )
            deleted = cur.rowcount
            conn.commit()
        return deleted

    def explain_vector_query_plan(self, patient_id: str, query: str, top_k: int = 10) -> list[str]:
        """P09-09: Inspect PostgreSQL EXPLAIN ANALYZE plan to verify patient_id pre-filter + HNSW index."""
        q_vec = self.embedder.embed_query(query)
        vec_literal = "[" + ",".join(f"{x:.6f}" for x in q_vec.tolist()) + "]"
        with psycopg.connect(self.dsn) as conn, conn.cursor() as cur:
            cur.execute(
                """
                EXPLAIN (ANALYZE, BUFFERS)
                SELECT chunk_id, document_ref_id, section, 1 - (embedding <=> %s::vector) AS score
                FROM patient_chunks
                WHERE patient_id = %s
                ORDER BY embedding <=> %s::vector
                LIMIT %s
                """,
                (vec_literal, patient_id, vec_literal, top_k),
            )
            return [row[0] for row in cur.fetchall()]


class ScopedVectorSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=50)
    date_from: str | None = None
    date_to: str | None = None
    include_unconfirmed: bool = True


def create_vector_search_router(store: InMemoryVectorStore) -> APIRouter:
    """P09-07: Scoped FastAPI vector search router returning hits with source offsets."""
    router = APIRouter(prefix="/v1", tags=["vector-search"])

    @router.post("/patients/{patient_id}/search/vector")
    def search_patient_vectors(patient_id: str, body: ScopedVectorSearchRequest) -> dict[str, Any]:
        t0 = time.perf_counter()
        states: set[VerificationState] = {"verified", "patient_reported"}
        if body.include_unconfirmed:
            states.add("unconfirmed")
        try:
            hits = store.search(
                query=body.query,
                flt=VectorSearchFilter(
                    patient_id=patient_id,
                    authorized_patient_ids={patient_id},
                    allowed_verification_states=states,
                    date_from=body.date_from,
                    date_to=body.date_to,
                ),
                top_k=body.top_k,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {
            "patient_id": patient_id,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "hits": [
                {
                    "chunk_id": h.chunk.chunk_id,
                    "source_id": h.chunk.source_id,
                    "source_version": h.chunk.source_version,
                    "event_date": h.chunk.visit_date,
                    "section": h.chunk.section,
                    "char_start": h.chunk.char_start,
                    "char_end": h.chunk.char_end,
                    "verification_state": h.chunk.verification_state,
                    "score": h.score,
                    "excerpt": h.chunk.content,
                }
                for h in hits
            ],
        }

    return router
