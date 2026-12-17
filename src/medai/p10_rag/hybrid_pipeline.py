"""P10-04 & P10-10: End-to-End 3-Layer Hybrid Medical RAG Pipeline & Quantitative Ablation Evaluator."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel

from medai.p09_embeddings.chunker import ClinicalChunk, chunk_fhir_bundle_file
from medai.p09_embeddings.embedder import Embedder, HashedMedicalEmbedder
from medai.p09_embeddings.vector_store import InMemoryVectorStore, VectorSearchFilter
from medai.p10_rag.assembler import AssembledContext, assemble_cited_context
from medai.p10_rag.bm25_retriever import DedicatedBm25Retriever
from medai.p10_rag.fusion_rerank import (
    ClinicalPairwiseCrossScorer,
    CrossEncoderReranker,
    RankedChunk,
    reciprocal_rank_fusion,
    rerank_with_temporal_weighting,
)
from medai.p10_rag.knowledge_retriever import ClinicalKnowledgeRetriever
from medai.p10_rag.query_processor import process_clinical_query
from medai.p10_rag.structured_retriever import StructuredFhirRetriever

RetrievalMode = Literal["dense_only", "bm25_only", "hybrid_rrf", "hybrid_rrf_rerank"]


class HybridMedicalRAG:
    """Production-oriented 3-layer Hybrid Medical RAG engine."""

    def __init__(
        self,
        embedder: Embedder | None = None,
        reranker: CrossEncoderReranker | None = None,
        kg: Any | None = None,
    ) -> None:
        self.embedder: Embedder = embedder or HashedMedicalEmbedder()
        self.reranker: CrossEncoderReranker = reranker or ClinicalPairwiseCrossScorer()
        self.structured = StructuredFhirRetriever()
        self.vector_store = InMemoryVectorStore(self.embedder)
        self.bm25 = DedicatedBm25Retriever()
        self.knowledge = ClinicalKnowledgeRetriever(self.embedder)
        self.kg = kg

    def index_chunks(self, chunks: list[ClinicalChunk]) -> int:
        self.vector_store.upsert_chunks(chunks)
        self.bm25.upsert_chunks(chunks)
        return len(chunks)

    def load_persisted_chunks(self, chunks: list[ClinicalChunk], vectors: dict[str, list[float]]) -> int:
        """Load precomputed chunks + vectors from PostgreSQL without re-embedding (A23)."""
        for ch in chunks:
            vec = vectors.get(ch.chunk_id)
            if vec is not None:
                arr = np.asarray(vec, dtype=np.float32)
                norm = float(np.linalg.norm(arr))
                if norm > 0.0:
                    arr = arr / norm
                self.vector_store._chunks[ch.chunk_id] = ch
                self.vector_store._vectors[ch.chunk_id] = arr
            else:
                self.vector_store.upsert_chunks([ch])
        self.bm25.upsert_chunks(chunks)
        return len(chunks)

    def diagnostics(self, *, index_source: str = "in_memory", ips_version: int | None = None) -> dict[str, Any]:
        """Non-sensitive retrieval model & index provenance diagnostics (zero PHI, A23)."""
        return {
            "embedder_model_id": getattr(self.embedder, "model_id", type(self.embedder).__name__),
            "embedder_dimensions": getattr(self.embedder, "dimensions", None),
            "reranker_model_id": getattr(self.reranker, "model_id", type(self.reranker).__name__),
            "indexed_chunk_count": len(self.vector_store._chunks),
            "index_source": index_source,
            "ips_version": ips_version,
        }

    def delete_source(self, patient_id: str, source_id: str) -> int:
        v_del = self.vector_store.delete_by_source(patient_id, source_id)
        b_del = self.bm25.delete_by_source(patient_id, source_id)
        return max(v_del, b_del)

    def index_fhir_case(
        self,
        bundle_path: Path,
        *,
        patient_id_override: str | None = None,
        purchases_path: Path | None = None,
    ) -> int:
        self.structured.load_bundle_file(
            bundle_path,
            patient_id_override=patient_id_override,
            purchases_path=purchases_path,
        )
        chunks = chunk_fhir_bundle_file(
            bundle_path,
            patient_id_override=patient_id_override,
            purchases_path=purchases_path,
        )
        return self.index_chunks(chunks)

    def retrieve_chunks(
        self,
        query: str,
        flt: VectorSearchFilter,
        *,
        mode: RetrievalMode = "hybrid_rrf_rerank",
        top_k: int = 5,
    ) -> list[RankedChunk]:
        pq = process_clinical_query(query)
        cand_k = max(top_k * 4, 20)

        if mode == "dense_only":
            hits = self.vector_store.search(pq.expanded_query, flt, top_k=top_k)
            return [
                RankedChunk(
                    chunk=h.chunk,
                    rrf_score=h.score,
                    rerank_score=h.score,
                    final_score=h.score,
                    dense_rank=h.rank,
                )
                for h in hits
            ]

        if mode == "bm25_only":
            hits = self.bm25.search(pq.expanded_query, flt, top_k=top_k)
            return [
                RankedChunk(
                    chunk=h.chunk,
                    rrf_score=h.score,
                    rerank_score=h.score,
                    final_score=h.score,
                    bm25_rank=h.rank,
                )
                for h in hits
            ]

        dense_hits = self.vector_store.search(pq.expanded_query, flt, top_k=cand_k)
        bm25_hits = self.bm25.search(pq.expanded_query, flt, top_k=cand_k)
        graph_source_ranks: dict[str, int] | None = None
        graph_chunks_by_source: dict[str, ClinicalChunk] | None = None
        if self.kg is not None and flt.patient_id in flt.authorized_patient_ids:
            ppr_hits = self.kg.personalized_pagerank_retrieve(
                flt.patient_id, pq.expanded_query, top_k=cand_k
            )
            if ppr_hits:
                graph_source_ranks = {
                    (h.fhir_ref or h.node_id): idx + 1 for idx, h in enumerate(ppr_hits)
                }
                graph_chunks_by_source = {
                    ch.source_id: ch
                    for ch in self.vector_store._chunks.values()
                    if ch.patient_id == flt.patient_id and ch.source_id in graph_source_ranks
                }
        fused = reciprocal_rank_fusion(
            dense_hits,
            bm25_hits,
            graph_source_ranks=graph_source_ranks,
            graph_chunks_by_source=graph_chunks_by_source,
            k=60,
        )

        if mode == "hybrid_rrf":
            return fused[:top_k]

        return rerank_with_temporal_weighting(pq, fused[: max(top_k * 3, 15)], self.reranker, top_k=top_k)

    def retrieve_and_assemble(
        self,
        query: str,
        flt: VectorSearchFilter,
        *,
        mode: RetrievalMode = "hybrid_rrf_rerank",
        top_k: int = 6,
        include_knowledge: bool = True,
        token_budget: int = 2400,
    ) -> AssembledContext:
        ranked = self.retrieve_chunks(query, flt, mode=mode, top_k=top_k)
        # P17-04: Clinically prioritized Layer 1 assembly — preserve ALL allergies, active meds,
        # and stopped-with-reason meds before capping routine conditions/purchases.
        all_meds = self.structured.get_medications(flt.patient_id, include_stopped=True)
        priority_meds = [
            m for m in all_meds if m.status == "active" or bool(m.details.get("stop_reason"))
        ]
        other_meds = [m for m in all_meds if m not in priority_meds][:2]
        structured_facts = (
            self.structured.get_allergies(flt.patient_id)
            + priority_meds
            + other_meds
            + self.structured.get_conditions(flt.patient_id)[:6]
            + self.structured.get_purchases(flt.patient_id)[:4]
        )
        know_hits = self.knowledge.search(query, top_k=2) if include_knowledge else []
        return assemble_cited_context(
            flt.patient_id,
            structured_facts=structured_facts,
            ranked_chunks=ranked,
            knowledge_hits=know_hits,
            token_budget=token_budget,
        )


class RetrievalAblationMetrics(BaseModel):
    mode: RetrievalMode
    queries_evaluated: int
    recall_at_1: float
    recall_at_3: float
    recall_at_5: float
    mrr: float
    ndcg_at_5: float
    avg_latency_ms: float
    cross_patient_leakage_rate: float


def evaluate_ablation_on_synthetic_cohort(
    synthetic_dir: Path,
    case_ids: list[str],
    *,
    embedder: Embedder | None = None,
) -> list[RetrievalAblationMetrics]:
    """P10-10: Benchmark Dense vs BM25 vs Hybrid RRF vs Hybrid RRF+Rerank on held-out synthetic cases.

    Strictly keeps `questions.json` outside the indexed corpus and verifies 0.0% cross-patient leakage.
    """
    rag = HybridMedicalRAG(embedder=embedder)
    case_to_patient: dict[str, str] = {}

    for cid in case_ids:
        cdir = synthetic_dir / cid
        pid = f"{cid}-p"
        rag.index_fhir_case(
            cdir / "history.json",
            patient_id_override=pid,
            purchases_path=cdir / "purchases.json",
        )
        case_to_patient[cid] = pid

    modes: list[RetrievalMode] = ["dense_only", "bm25_only", "hybrid_rrf", "hybrid_rrf_rerank"]
    results: list[RetrievalAblationMetrics] = []

    for mode in modes:
        r1 = r3 = r5 = 0.0
        mrr_sum = 0.0
        ndcg_sum = 0.0
        leaks = 0
        total_q = 0
        latencies: list[float] = []

        for cid in case_ids:
            pid = case_to_patient[cid]
            questions = json.loads((synthetic_dir / cid / "questions.json").read_text(encoding="utf-8"))
            flt = VectorSearchFilter(patient_id=pid, authorized_patient_ids={pid})

            for q_item in questions:
                total_q += 1
                expected_ids = set(q_item["evidence_ids"])
                t0 = time.perf_counter()
                hits = rag.retrieve_chunks(q_item["question"], flt, mode=mode, top_k=5)
                latencies.append((time.perf_counter() - t0) * 1000.0)

                if any(h.chunk.patient_id != pid for h in hits):
                    leaks += 1

                hit_ids = [h.chunk.source_id for h in hits]
                # Recall@k: fraction of expected evidence IDs retrieved in top-k
                r1 += len(expected_ids & set(hit_ids[:1])) / max(len(expected_ids), 1)
                r3 += len(expected_ids & set(hit_ids[:3])) / max(len(expected_ids), 1)
                r5 += len(expected_ids & set(hit_ids[:5])) / max(len(expected_ids), 1)

                # MRR
                rr = 0.0
                for rank_i, sid in enumerate(hit_ids, start=1):
                    if sid in expected_ids:
                        rr = 1.0 / rank_i
                        break
                mrr_sum += rr

                # nDCG@5
                dcg = sum(
                    1.0 / math.log2(rank_i + 1)
                    for rank_i, sid in enumerate(hit_ids[:5], start=1)
                    if sid in expected_ids
                )
                idcg = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(expected_ids), 5) + 1))
                ndcg_sum += dcg / max(idcg, 1e-6)

        n = max(total_q, 1)
        results.append(
            RetrievalAblationMetrics(
                mode=mode,
                queries_evaluated=total_q,
                recall_at_1=round(r1 / n, 4),
                recall_at_3=round(r3 / n, 4),
                recall_at_5=round(r5 / n, 4),
                mrr=round(mrr_sum / n, 4),
                ndcg_at_5=round(ndcg_sum / n, 4),
                avg_latency_ms=round(sum(latencies) / n, 3),
                cross_patient_leakage_rate=round(leaks / n, 4),
            )
        )

    return results
