"""P10-08 & P10-09: Token-Budgeted Evidence Assembler, Conflict Detection & Citation Generation."""

from __future__ import annotations

from collections import defaultdict

import tiktoken
from pydantic import BaseModel, Field

from medai.p10_rag.fusion_rerank import RankedChunk
from medai.p10_rag.knowledge_retriever import KnowledgeHit
from medai.p10_rag.structured_retriever import StructuredFact


class EvidenceCitation(BaseModel):
    record_id: str
    source_version: str
    event_date: str | None = None
    source_name: str
    section: str
    char_start: int = 0
    char_end: int = 0
    verification_state: str
    excerpt: str

    def format_tag(self) -> str:
        return f"[cite: {self.record_id}@{self.source_version} | {self.event_date or 'undated'} | {self.source_name}]"


class ConflictNotice(BaseModel):
    topic: str
    conflicting_record_ids: list[str]
    description: str


class AssembledContext(BaseModel):
    patient_id: str
    token_budget: int
    used_tokens: int
    truncated_count: int
    patient_citations: list[EvidenceCitation] = Field(default_factory=list)
    knowledge_citations: list[EvidenceCitation] = Field(default_factory=list)
    conflicts: list[ConflictNotice] = Field(default_factory=list)
    rendered_context: str


def _detect_conflicts(ranked_chunks: list[RankedChunk]) -> list[ConflictNotice]:
    """Detect potentially conflicting evidence across chunks (never silently dropping contradictions)."""
    med_statuses: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for rc in ranked_chunks:
        c = rc.chunk
        if c.doc_type == "fhir_medication_statement" and c.metadata.get("status"):
            # Extract first word/phrase after "Medication: "
            first_part = c.content.split(".")[0].replace("Medication:", "").strip().lower()
            med_statuses[first_part].add((str(c.metadata["status"]), c.source_id))

    conflicts: list[ConflictNotice] = []
    for med_name, pairs in med_statuses.items():
        statuses = {s for s, _ in pairs}
        if "active" in statuses and ("stopped" in statuses or "completed" in statuses):
            ids = sorted({sid for _, sid in pairs})
            conflicts.append(
                ConflictNotice(
                    topic=f"Medication status history: {med_name}",
                    conflicting_record_ids=ids,
                    description=(
                        f"Both active and stopped/completed records exist for '{med_name}' ({', '.join(ids)}). "
                        "Verify effective dates before treating as currently active."
                    ),
                )
            )
    return conflicts


def assemble_cited_context(
    patient_id: str,
    *,
    structured_facts: list[StructuredFact],
    ranked_chunks: list[RankedChunk],
    knowledge_hits: list[KnowledgeHit] | None = None,
    token_budget: int = 2400,
) -> AssembledContext:
    """Assemble deduplicated, cited clinical evidence strictly within token budget while preserving conflicts."""
    enc = tiktoken.get_encoding("cl100k_base")
    used = 0
    truncated = 0
    seen_sources: set[str] = set()
    patient_cites: list[EvidenceCitation] = []
    knowledge_cites: list[EvidenceCitation] = []
    lines: list[str] = []

    conflicts = _detect_conflicts(ranked_chunks)
    if conflicts:
        header = "=== DETECTED EVIDENCE CONFLICTS / STATUS CHANGES (PRESERVED FOR REVIEW) ==="
        lines.append(header)
        used += len(enc.encode(header))
        for cf in conflicts:
            line = f"- {cf.topic}: {cf.description}"
            lines.append(line)
            used += len(enc.encode(line))

    # 1. Layer 1 Structured Facts (compact, highest precision)
    if structured_facts:
        hdr = "\n=== LAYER 1: VERIFIED STRUCTURED CLINICAL FACTS ==="
        lines.append(hdr)
        used += len(enc.encode(hdr))
        for fact in structured_facts:
            cite = EvidenceCitation(
                record_id=fact.record_id,
                source_version="v1",
                event_date=fact.event_date,
                source_name="FHIR R4 Structured Store",
                section=fact.resource_type,
                verification_state="unconfirmed" if fact.status == "unconfirmed" else "verified",
                excerpt=fact.summary,
            )
            line = f"- {cite.format_tag()} {fact.summary}"
            toks = len(enc.encode(line))
            if used + toks > int(token_budget * 0.40):
                truncated += 1
                continue
            used += toks
            lines.append(line)
            seen_sources.add(fact.record_id)
            patient_cites.append(cite)

    # 2. Layer 2 Patient Hybrid RAG Chunks
    if ranked_chunks:
        hdr = "\n=== LAYER 2: PATIENT CLINICAL EVIDENCE (HYBRID RAG) ==="
        lines.append(hdr)
        used += len(enc.encode(hdr))
        for rc in ranked_chunks:
            c = rc.chunk
            if c.source_id in seen_sources and c.chunk_index == 0:
                continue
            cite = EvidenceCitation(
                record_id=c.source_id,
                source_version=c.source_version,
                event_date=c.visit_date,
                source_name=c.hospital or c.doc_type,
                section=c.section,
                char_start=c.char_start,
                char_end=c.char_end,
                verification_state=c.verification_state,
                excerpt=c.content,
            )
            line = f"- {cite.format_tag()} [{c.verification_state}] {c.content}"
            toks = len(enc.encode(line))
            if used + toks > int(token_budget * 0.85):
                truncated += 1
                continue
            used += toks
            lines.append(line)
            seen_sources.add(c.source_id)
            patient_cites.append(cite)

    # 3. Layer 3 External Clinical Knowledge (strictly separated section)
    if knowledge_hits:
        hdr = "\n=== LAYER 3: EXTERNAL CLINICAL KNOWLEDGE (NOT PATIENT DATA) ==="
        lines.append(hdr)
        used += len(enc.encode(hdr))
        for kh in knowledge_hits:
            k = kh.chunk
            cite = EvidenceCitation(
                record_id=k.knowledge_id,
                source_version=k.version,
                event_date=k.retrieved_at.strftime("%Y-%m-%d"),
                source_name=k.source_name,
                section=k.topic,
                verification_state="external_reference",
                excerpt=k.content,
            )
            line = f"- {cite.format_tag()} {k.content}"
            toks = len(enc.encode(line))
            if used + toks > token_budget:
                truncated += 1
                continue
            used += toks
            lines.append(line)
            knowledge_cites.append(cite)

    return AssembledContext(
        patient_id=patient_id,
        token_budget=token_budget,
        used_tokens=used,
        truncated_count=truncated,
        patient_citations=patient_cites,
        knowledge_citations=knowledge_cites,
        conflicts=conflicts,
        rendered_context="\n".join(lines),
    )
