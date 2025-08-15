"""P09-02 & P09-04: Medical Embedding Backends (BGE-M3 / MedCPT / BGE-small ONNX + Deterministic Fallback)."""

from __future__ import annotations

import hashlib
import math
import re
import time
from dataclasses import dataclass
from typing import Protocol

import numpy as np
from pydantic import BaseModel

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-./][a-z0-9]+)?")


@dataclass(frozen=True)
class EmbeddingModelProfile:
    model_id: str
    family: str
    dimensions: int
    max_tokens: int
    multilingual: bool
    approx_ram_mb_cpu: int
    notes: str


# P09-02: Structured evaluation matrix comparing BGE-M3, MedCPT, and CPU-lean BGE-small
EMBEDDING_MODEL_CATALOG: dict[str, EmbeddingModelProfile] = {
    "BAAI/bge-m3": EmbeddingModelProfile(
        model_id="BAAI/bge-m3",
        family="BGE-M3",
        dimensions=1024,
        max_tokens=8192,
        multilingual=True,
        approx_ram_mb_cpu=1800,
        notes="Multilingual (English + Indian scripts), dense+sparse capable; heavier on 16GB CPU host.",
    ),
    "ncbi/MedCPT-Query-Encoder": EmbeddingModelProfile(
        model_id="ncbi/MedCPT-Query-Encoder",
        family="MedCPT",
        dimensions=768,
        max_tokens=512,
        multilingual=False,
        approx_ram_mb_cpu=480,
        notes="PubMed-trained bi-encoder (Query + Article encoders); strong clinical synonym alignment.",
    ),
    "BAAI/bge-small-en-v1.5": EmbeddingModelProfile(
        model_id="BAAI/bge-small-en-v1.5",
        family="BGE-Small ONNX",
        dimensions=384,
        max_tokens=512,
        multilingual=False,
        approx_ram_mb_cpu=180,
        notes="Fast CPU ONNX model via fastembed (~180 MB RAM, zero GPU VRAM contention with MedGemma).",
    ),
    "medai/hashed-clinical-768": EmbeddingModelProfile(
        model_id="medai/hashed-clinical-768",
        family="Hashed Clinical BoW+CharNgram",
        dimensions=768,
        max_tokens=4096,
        multilingual=True,
        approx_ram_mb_cpu=8,
        notes="Zero-download deterministic 768-dim feature-hashing embedder for fast CI & offline tests.",
    ),
}


class Embedder(Protocol):
    model_id: str
    dimensions: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class HashedMedicalEmbedder:
    """Zero-network deterministic 768-dim L2-normalized clinical embedder (word + char 3/4-gram + clinical synonyms)."""

    model_id = "medai/hashed-clinical-768"
    dimensions = 768

    # Lightweight semantic synonym anchors so cosine similarity links clinical equivalents offline
    _SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
        ("shortness", "breath", "dyspnea", "breathlessness"),
        ("sugar", "diabetes", "t2dm", "hba1c", "glucose", "hyperglycemia"),
        ("hypertension", "bp", "blood", "pressure", "htn"),
        ("enalapril", "envas", "enam", "ace", "inhibitor", "c09aa02"),
        ("paracetamol", "acetaminophen", "dolo", "calpol", "pcm"),
        ("cough", "tussive", "syrup", "dry"),
        ("kidney", "renal", "creatinine", "egfr", "ckd"),
        ("stopped", "discontinued", "completed", "reason", "statusreason"),
        ("allergy", "allergic", "rash", "urticarial", "hypersensitivity", "latex", "penicillin"),
    )

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions
        self._syn_map: dict[str, str] = {}
        for idx, grp in enumerate(self._SYNONYM_GROUPS):
            concept = f"__concept_{idx}__"
            for w in grp:
                self._syn_map[w] = concept

    def _vec(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimensions, dtype=np.float32)
        tokens = _TOKEN_RE.findall(text.lower())
        for tok in tokens:
            self._add_feature(vec, f"w:{tok}", 1.5)
            if tok in self._syn_map:
                self._add_feature(vec, self._syn_map[tok], 2.0)
            if len(tok) >= 4:
                for i in range(len(tok) - 3):
                    self._add_feature(vec, f"c4:{tok[i : i + 4]}", 0.35)
        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return vec

    def _add_feature(self, vec: np.ndarray, feat: str, weight: float) -> None:
        h = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        val = int.from_bytes(h, "little")
        idx = val % self.dimensions
        sign = 1.0 if ((val >> 63) & 1) == 0 else -1.0
        vec[idx] += sign * weight

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        return np.vstack([self._vec(t) for t in texts])

    def embed_query(self, text: str) -> np.ndarray:
        return self._vec(text)


class FastEmbedOnnxEmbedder:
    """CPU ONNX neural embedder powered by `fastembed` (supports BAAI/bge-small-en-v1.5, BAAI/bge-base-en-v1.5, BAAI/bge-m3)."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        from fastembed import TextEmbedding

        self.model_id = model_name
        self._model = TextEmbedding(model_name=model_name)
        sample = next(iter(self._model.embed(["probe"])))
        self.dimensions = len(sample)

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimensions), dtype=np.float32)
        arr = np.asarray(list(self._model.embed(texts)), dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return arr / norms

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([text])[0]


def cosine_similarity_matrix(query_vec: np.ndarray, doc_matrix: np.ndarray) -> np.ndarray:
    """Compute cosine similarity between a unit query vector and a matrix of unit document vectors."""
    if doc_matrix.shape[0] == 0:
        return np.zeros((0,), dtype=np.float32)
    q_norm = float(np.linalg.norm(query_vec))
    q = query_vec / q_norm if q_norm > 0 else query_vec
    return doc_matrix @ q


class EmbeddingBenchmarkResult(BaseModel):
    model_id: str
    dimensions: int
    doc_count: int
    embed_docs_ms: float
    avg_query_ms: float
    synonym_pair_cosine: float
    unrelated_pair_cosine: float
    separation_margin: float


def benchmark_embedder(embedder: Embedder, sample_docs: list[str]) -> EmbeddingBenchmarkResult:
    """Benchmark embedding latency, dimensionality, and clinical cosine separation margin."""
    t0 = time.perf_counter()
    _ = embedder.embed_documents(sample_docs)
    docs_ms = (time.perf_counter() - t0) * 1000.0

    t1 = time.perf_counter()
    v_sob = embedder.embed_query("shortness of breath on exertion")
    v_dyspnea = embedder.embed_query("dyspnea during walking")
    v_unrel = embedder.embed_query("latex allergy skin reaction")
    q_ms = ((time.perf_counter() - t1) * 1000.0) / 3.0

    syn_cos = float(np.dot(v_sob, v_dyspnea))
    unrel_cos = float(np.dot(v_sob, v_unrel))
    if math.isnan(syn_cos):
        syn_cos = 0.0
    if math.isnan(unrel_cos):
        unrel_cos = 0.0

    return EmbeddingBenchmarkResult(
        model_id=embedder.model_id,
        dimensions=embedder.dimensions,
        doc_count=len(sample_docs),
        embed_docs_ms=round(docs_ms, 2),
        avg_query_ms=round(q_ms, 3),
        synonym_pair_cosine=round(syn_cos, 4),
        unrelated_pair_cosine=round(unrel_cos, 4),
        separation_margin=round(syn_cos - unrel_cos, 4),
    )
