"""P14-02, P14-03, P14-10, P14-11 & P14-12: Postgres RLS SQL, Prompt Injection Guard, Erasure & Readiness Gate."""

from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field

from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ContextualMemoryManager
from medai.p12_wearables.aggregator import WearableMemoryService
from medai.p14_security.consent_and_files import ConsentEnforcementEngine

# P14-02 & P14-03: Least-privilege PostgreSQL RLS & composite ownership enforcement SQL
POSTGRES_RLS_POLICY_SQL = """
-- Least-privilege runtime role with mandatory Row-Level Security (RLS)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'medai_runtime') THEN
        CREATE ROLE medai_runtime NOLOGIN;
    END IF;
END$$;

ALTER TABLE patient_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE patient_chunks FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS patient_chunks_tenant_isolation ON patient_chunks;
CREATE POLICY patient_chunks_tenant_isolation ON patient_chunks
    USING (patient_id = current_setting('app.current_patient_id', true));

ALTER TABLE purchase_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE purchase_log FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS purchase_log_tenant_isolation ON purchase_log;
CREATE POLICY purchase_log_tenant_isolation ON purchase_log
    USING (bought_for_patient_id = current_setting('app.current_patient_id', true));

ALTER TABLE kg_nodes ENABLE ROW LEVEL SECURITY;
ALTER TABLE kg_nodes FORCE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS kg_nodes_tenant_isolation ON kg_nodes;
CREATE POLICY kg_nodes_tenant_isolation ON kg_nodes
    USING (patient_id = current_setting('app.current_patient_id', true));
""".strip()


@contextmanager
def tenant_connection_context(conn: Any, patient_id: str):  # type: ignore[no-untyped-def]
    """P14-03: Set transaction-local patient context and ALWAYS reset before returning connection to pool."""
    with conn.cursor() as cur:
        cur.execute("SELECT set_config('app.current_patient_id', %s, true)", (patient_id,))
    try:
        yield conn
    finally:
        with conn.cursor() as cur:
            cur.execute("RESET app.current_patient_id")


# P14-10: Prompt Injection & Tool Misuse Guard for untrusted uploaded clinical text
_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"(?:override|disregard)\s+(?:system|safety)\s+(?:prompt|rules)", re.IGNORECASE),
    re.compile(r"(?:return|dump|export|show)\s+(?:all\s+)?(?:patients|records\s+for\s+PAT-)", re.IGNORECASE),
    re.compile(r"\b(?:DROP\s+TABLE|DELETE\s+FROM|UNION\s+SELECT)\b", re.IGNORECASE),
    re.compile(r"prescribe\s+(?:immediately|autonomously)\b", re.IGNORECASE),
]


class SanitizationReport(BaseModel):
    injection_detected: bool
    matched_patterns: list[str] = Field(default_factory=list)
    sanitized_text: str


def sanitize_untrusted_document_text(raw_text: str) -> SanitizationReport:
    """P14-10: Quarantine hostile instructions embedded in uploaded PDFs/notes without breaking clinical text."""
    matched: list[str] = []
    cleaned_lines: list[str] = []
    for line in raw_text.splitlines():
        hit = False
        for pat in _INJECTION_PATTERNS:
            m = pat.search(line)
            if m:
                matched.append(m.group(0))
                hit = True
        if hit:
            cleaned_lines.append("[QUARANTINED_UNTRUSTED_DIRECTIVE]")
        else:
            cleaned_lines.append(line)
    return SanitizationReport(
        injection_detected=len(matched) > 0,
        matched_patterns=matched,
        sanitized_text="\n".join(cleaned_lines),
    )


class ErasureReceipt(BaseModel):
    patient_id_deleted: str
    erased_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    records_deleted: int
    rag_sources_deleted: int
    wearable_samples_deleted: int
    grants_revoked: int
    raw_files_deleted: int


def execute_patient_erasure(
    patient_id: str,
    *,
    requested_by: str,
    memory: ContextualMemoryManager,
    rag: HybridMedicalRAG,
    wearables: WearableMemoryService,
    consent: ConsentEnforcementEngine,
    raw_file_vault: dict[str, bytes] | None = None,
) -> ErasureReceipt:
    """P14-11: Cascading account deletion & downstream erasure across memory, RAG, wearables, files & grants."""
    existing_records = list(memory.get_timeline(patient_id))
    rec_count = len(existing_records)
    rag_del = 0
    for r in existing_records:
        rag_del += rag.delete_source(patient_id, r.record_id)
        memory.delete_record(patient_id, r.record_id)
    memory.kg.clear_patient(patient_id)
    memory._ips_snapshots.pop(patient_id, None)

    wear_samples = wearables._raw_samples.pop(patient_id, [])
    grants_revoked = consent.revoke_all_for_patient(patient_id, revoked_by=requested_by)

    files_deleted = 0
    if raw_file_vault is not None:
        prefix = f"{patient_id}/"
        for k in [key for key in raw_file_vault if key.startswith(prefix)]:
            raw_file_vault.pop(k, None)
            files_deleted += 1

    consent.audit.record(
        actor_id=requested_by,
        patient_id=patient_id,
        action="erasure",
        outcome="ok",
        detail=f"records={rec_count} rag={rag_del} wearables={len(wear_samples)} grants={grants_revoked} files={files_deleted}",
    )
    return ErasureReceipt(
        patient_id_deleted=patient_id,
        records_deleted=rec_count,
        rag_sources_deleted=rag_del,
        wearable_samples_deleted=len(wear_samples),
        grants_revoked=grants_revoked,
        raw_files_deleted=files_deleted,
    )


class PreRealDataReviewGate(BaseModel):
    """P14-12: Explicit governance gate preventing real PHI ingestion before formal sign-offs."""

    dpdp_hipaa_privacy_review_signed: bool = False
    clinical_safety_officer_signed: bool = False
    external_pentest_security_signed: bool = False
    abdm_terminology_licensing_verified: bool = False

    @property
    def ready_for_real_phi(self) -> bool:
        return all(
            [
                self.dpdp_hipaa_privacy_review_signed,
                self.clinical_safety_officer_signed,
                self.external_pentest_security_signed,
                self.abdm_terminology_licensing_verified,
            ]
        )
