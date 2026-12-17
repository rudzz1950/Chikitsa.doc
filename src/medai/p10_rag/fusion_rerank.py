"""P10-06 & P10-07: Reciprocal Rank Fusion (RRF), Cross-Encoder Reranking & Temporal Weighting."""

from __future__ import annotations

import math
from datetime import date
from typing import Protocol

from pydantic import BaseModel

from medai.p09_embeddings.chunker import ClinicalChunk
from medai.p09_embeddings.vector_store import VectorSearchHit
from medai.p10_rag.bm25_retriever import Bm25Hit, bm25_tokenize
from medai.p10_rag.query_processor import ProcessedQuery

# Chronic / historical sections that MUST NOT be penalized by recency decay
TIMELESS_CLINICAL_SECTIONS = {"allergies", "diagnoses", "medications", "past_medical_history", "impression"}


class RankedChunk(BaseModel):
    chunk: ClinicalChunk
    rrf_score: float
    rerank_score: float
    final_score: float
    dense_rank: int | None = None
    bm25_rank: int | None = None
    graph_rank: int | None = None


def reciprocal_rank_fusion(
    dense_hits: list[VectorSearchHit],
    bm25_hits: list[Bm25Hit],
    *,
    graph_source_ranks: dict[str, int] | None = None,
    graph_chunks_by_source: dict[str, ClinicalChunk] | None = None,
    k: int = 60,
    dense_weight: float = 1.0,
    bm25_weight: float = 1.0,
    graph_weight: float = 0.85,
) -> list[RankedChunk]:
    """Combine dense, BM25, and optional Personalized-PageRank KG ranked lists via RRF."""
    by_id: dict[str, ClinicalChunk] = {}
    scores: dict[str, float] = {}
    dense_ranks: dict[str, int] = {}
    bm25_ranks: dict[str, int] = {}
    graph_ranks: dict[str, int] = {}

    for h in dense_hits:
        cid = h.chunk.chunk_id
        by_id[cid] = h.chunk
        dense_ranks[cid] = h.rank
        scores[cid] = scores.get(cid, 0.0) + dense_weight / (k + h.rank)

    for h in bm25_hits:
        cid = h.chunk.chunk_id
        by_id[cid] = h.chunk
        bm25_ranks[cid] = h.rank
        scores[cid] = scores.get(cid, 0.0) + bm25_weight / (k + h.rank)

    if graph_source_ranks:
        # Boost chunks whose source_id was surfaced via multi-hop Personalized PageRank
        for cid, chunk in list(by_id.items()):
            grank = graph_source_ranks.get(chunk.source_id)
            if grank is not None:
                graph_ranks[cid] = grank
                scores[cid] = scores.get(cid, 0.0) + graph_weight / (k + grank)
        if graph_chunks_by_source:
            for sid, grank in graph_source_ranks.items():
                ch = graph_chunks_by_source.get(sid)
                if ch is not None and ch.chunk_id not in graph_ranks:
                    cid = ch.chunk_id
                    by_id[cid] = ch
                    graph_ranks[cid] = grank
                    scores[cid] = scores.get(cid, 0.0) + graph_weight / (k + grank)

    ordered = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return [
        RankedChunk(
            chunk=by_id[cid],
            rrf_score=round(sc, 6),
            rerank_score=round(sc, 6),
            final_score=round(sc, 6),
            dense_rank=dense_ranks.get(cid),
            bm25_rank=bm25_ranks.get(cid),
            graph_rank=graph_ranks.get(cid),
        )
        for cid, sc in ordered
    ]


class CrossEncoderReranker(Protocol):
    def score_pairs(self, query: str, documents: list[str]) -> list[float]: ...


class FastEmbedCrossEncoder:
    """CPU ONNX Cross-Encoder reranker (Xenova/ms-marco-MiniLM-L-6-v2 or BAAI/bge-reranker-base)."""

    def __init__(self, model_name: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(model_name=model_name)

    def score_pairs(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        return [float(s) for s in self._model.rerank(query, documents)]


class ClinicalPairwiseCrossScorer:
    """Fast deterministic cross-scorer rewarding exact preserved medical tokens, bigrams & section intent."""

    def score_pairs(self, query: str, documents: list[str]) -> list[float]:
        q_toks = bm25_tokenize(query)
        q_set = set(q_toks)
        q_bigrams = {(q_toks[i], q_toks[i + 1]) for i in range(len(q_toks) - 1)}
        if not q_set:
            return [0.0] * len(documents)

        scores: list[float] = []
        for doc in documents:
            d_toks = bm25_tokenize(doc)
            d_set = set(d_toks)
            d_bigrams = {(d_toks[i], d_toks[i + 1]) for i in range(len(d_toks) - 1)}
            overlap = len(q_set & d_set) / len(q_set)
            bigram_overlap = (len(q_bigrams & d_bigrams) / len(q_bigrams)) if q_bigrams else 0.0
            # Reward rare/long clinical tokens (drugs, conditions, units)
            long_q = {t for t in q_set if len(t) >= 6 or any(ch.isdigit() for ch in t)}
            long_overlap = (len(long_q & d_set) / len(long_q)) if long_q else 0.0
            scores.append(round(0.45 * overlap + 0.30 * long_overlap + 0.25 * bigram_overlap, 6))
        return scores


def _temporal_boost(
    chunk: ClinicalChunk,
    reference_date: date,
    prefers_latest: bool,
) -> float:
    """Gentle bounded recency boost (+0% to +8%) that NEVER penalizes timeless/historical clinical sections."""
    if not chunk.visit_date:
        return 0.0
    try:
        ev_date = date.fromisoformat(chunk.visit_date[:10])
    except ValueError:
        return 0.0

    age_days = max(0, (reference_date - ev_date).days)
    # Only boost recent events; never subtract score from older allergies/diagnoses/stopped meds!
    decay = math.exp(-age_days / 730.0)  # 2-year half-scale
    if prefers_latest:
        return 0.12 * decay
    if chunk.section in TIMELESS_CLINICAL_SECTIONS:
        return 0.01 * decay  # Almost flat so older allergies & stopped meds stay top-ranked
    return 0.06 * decay


def rerank_with_temporal_weighting(
    processed_query: ProcessedQuery,
    candidates: list[RankedChunk],
    reranker: CrossEncoderReranker,
    *,
    reference_date: date | None = None,
    top_k: int = 8,
) -> list[RankedChunk]:
    """Apply cross-encoder reranking + clinical temporal weighting while preserving older relevant events."""
    if not candidates:
        return []

    ref = reference_date or date(2026, 12, 17)
    q_lower = processed_query.normalized_query
    prefers_latest = any(w in q_lower for w in ("latest", "most recent", "last recorded", "recent"))
    prefers_earliest = any(w in q_lower for w in ("first", "earliest", "initial", "oldest"))

    docs = [c.chunk.contextual_text for c in candidates]
    raw_ce = reranker.score_pairs(processed_query.expanded_query, docs)

    # Min-max normalize RRF and CE scores cleanly into [0, 1] before gentle temporal weighting
    max_rrf = max((c.rrf_score for c in candidates), default=1.0) or 1.0
    min_ce = min(raw_ce) if raw_ce else 0.0
    max_ce = max(raw_ce) if raw_ce else 1.0
    ce_span = max(max_ce - min_ce, 1e-6)

    reranked: list[RankedChunk] = []
    for cand, ce_val in zip(candidates, raw_ce):
        rrf_norm = cand.rrf_score / max_rrf
        ce_norm = (ce_val - min_ce) / ce_span if max_ce > min_ce else 0.5
        # Extra boost when exact preserved tokens (drug brands, doses, codes) appear verbatim
        token_hit = 0.0
        if processed_query.preserved_tokens:
            doc_lower = cand.chunk.contextual_text.lower()
            hits = sum(1 for t in processed_query.preserved_tokens if t.lower() in doc_lower)
            token_hit = 0.10 * (hits / len(processed_query.preserved_tokens))

        temp_adj = 0.0 if prefers_earliest else _temporal_boost(cand.chunk, ref, prefers_latest)
        final = 0.35 * rrf_norm + 0.65 * ce_norm + token_hit + temp_adj
        reranked.append(
            cand.model_copy(
                update={
                    "rerank_score": round(float(ce_val), 6),
                    "final_score": round(float(final), 6),
                }
            )
        )

    reranked.sort(key=lambda x: x.final_score, reverse=True)
    return reranked[:top_k]
