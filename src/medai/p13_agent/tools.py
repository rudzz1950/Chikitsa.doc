"""P13-01 to P13-07: Server-Bound Clinical Tools, Evidence Ledger & LangChain StructuredTool Wrappers.

CRITICAL SECURITY BOUNDARY:
- Every tool binds `patient_id` from `ServerBoundScope` (never accepted from LLM tool arguments).
- If a `grant_checker` callback is attached (Phase 14 ConsentEngine), every single tool invocation
  re-verifies active consent before reading any patient data.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from medai.p07_medicine.resolver import ProductLookupQuery, VersionedProductCatalog
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ContextualMemoryManager
from medai.p12_wearables.aggregator import WearableMemoryService
from medai.p14_security.guards_and_erasure import sanitize_untrusted_document_text


class ServerBoundScope(BaseModel):
    """Trusted server-side authorization context — immutable and invisible to LLM arguments."""

    patient_id: str
    authorized_patient_ids: set[str]
    actor_id: str = "patient-self"
    required_scope: str = "tools:read"


class ClinicalToolkit:
    """Typed, independently testable server-bound clinical read tools with evidence tracking."""

    def __init__(
        self,
        scope: ServerBoundScope,
        *,
        memory: ContextualMemoryManager,
        rag: HybridMedicalRAG,
        catalog: VersionedProductCatalog | None = None,
        wearables: WearableMemoryService | None = None,
        grant_checker: Callable[[str, str, str], bool] | None = None,
    ) -> None:
        self.scope = scope
        self.memory = memory
        self.rag = rag
        self.catalog = catalog or VersionedProductCatalog()
        self.wearables = wearables or WearableMemoryService()
        self.grant_checker = grant_checker
        # Maps record_id -> {event_date, source, excerpt, verification_state}
        self.evidence_ledger: dict[str, dict[str, Any]] = {}

    def _authorize(self) -> str:
        pid = self.scope.patient_id
        if pid not in self.scope.authorized_patient_ids:
            raise PermissionError(f"Access denied: patient '{pid}' outside authorized account scope.")
        if self.grant_checker is not None and not self.grant_checker(
            self.scope.actor_id, pid, self.scope.required_scope
        ):
            raise PermissionError(
                f"Access denied: actor '{self.scope.actor_id}' lacks active '{self.scope.required_scope}' grant."
            )
        return pid

    def _record_evidence(
        self,
        record_id: str,
        event_date: str | None,
        source: str,
        excerpt: str,
        verification_state: str = "verified",
    ) -> None:
        self.evidence_ledger[record_id] = {
            "record_id": record_id,
            "event_date": event_date,
            "source": source,
            "excerpt": excerpt,
            "verification_state": verification_state,
        }

    # P13-02
    def get_patient_summary(self) -> dict[str, Any]:
        pid = self._authorize()
        ips = self.memory.get_ips(pid)
        self._record_evidence(f"IPS/{pid}@v{ips.version}", ips.updated_at.date().isoformat(), "Living IPS", ips.ips_markdown[:240])
        return ips.model_dump(mode="json")

    def get_patient_conditions(self) -> list[dict[str, Any]]:
        pid = self._authorize()
        items = [r for r in self.memory.get_timeline(pid) if r.record_type == "Condition"]
        out = []
        for r in items:
            self._record_evidence(r.record_id, r.event_start, "FHIR Condition", f"{r.label} ({r.status})")
            out.append(r.model_dump())
        return out

    def get_patient_allergies(self) -> list[dict[str, Any]]:
        pid = self._authorize()
        items = [r for r in self.memory.get_timeline(pid) if r.record_type == "Allergy"]
        out = []
        for r in items:
            self._record_evidence(r.record_id, r.event_start, "FHIR AllergyIntolerance", r.label)
            out.append(r.model_dump())
        return out

    # P13-03
    def get_patient_medications(self, include_stopped: bool = True) -> list[dict[str, Any]]:
        pid = self._authorize()
        items = [
            r
            for r in self.memory.get_timeline(pid)
            if r.record_type == "MedicationStatement" and (include_stopped or r.status == "active")
        ]
        out = []
        for r in items:
            self._record_evidence(
                r.record_id,
                r.event_start,
                "FHIR MedicationStatement",
                f"{r.label} ({r.status}, stop_reason={r.properties.get('stop_reason')})",
            )
            out.append(r.model_dump())
        return out

    def get_pharmacy_purchases(self) -> list[dict[str, Any]]:
        pid = self._authorize()
        items = [r for r in self.memory.get_timeline(pid) if r.record_type == "Purchase"]
        out = []
        for r in items:
            use_conf = bool(r.properties.get("use_confirmed", False))
            self._record_evidence(
                r.record_id,
                r.event_start,
                "Pharmacy Receipt",
                f"{r.label} ({'use confirmed' if use_conf else 'use unconfirmed'})",
                verification_state="patient_reported" if use_conf else "unconfirmed",
            )
            out.append({**r.model_dump(), "use_confirmed": use_conf})
        return out

    def get_medicine_formulation(self, brand_or_product: str) -> dict[str, Any]:
        # Public catalog lookup — still verify actor has session access, zero PHI sent out
        self._authorize()
        res = self.catalog.resolve(ProductLookupQuery(raw_name=brand_or_product))
        if res.matched_record:
            rec = res.matched_record
            self._record_evidence(
                f"{rec.catalog_id}@v{rec.version}",
                rec.formulation.provenance.retrieved_at.date().isoformat(),
                rec.formulation.provenance.source_name,
                rec.formulation.concise_label(),
                verification_state="external_reference",
            )
        return res.model_dump(mode="json")

    # P13-04
    def get_lab_trends(self, test_name: str = "") -> list[dict[str, Any]]:
        pid = self._authorize()
        items = [
            r
            for r in self.memory.get_timeline(pid)
            if r.record_type == "LabObservation" and (not test_name or test_name.lower() in r.label.lower())
        ]
        out = []
        for r in items:
            val = r.properties.get("value")
            unit = r.properties.get("unit", "")
            self._record_evidence(r.record_id, r.event_start, "FHIR Lab Observation", f"{r.label}: {val} {unit}")
            out.append(r.model_dump())
        return out

    def get_hospital_visits(self) -> list[dict[str, Any]]:
        pid = self._authorize()
        items = [r for r in self.memory.get_timeline(pid) if r.record_type in {"Encounter", "DiagnosticReport"}]
        out = []
        for r in items:
            self._record_evidence(r.record_id, r.event_start, "FHIR Encounter/Report", r.label)
            out.append(r.model_dump())
        return out

    def get_wearable_summary(
        self,
        start_date: str | None = None,
        end_date: str | None = None,
        days: int = 14,
    ) -> dict[str, Any]:
        pid = self._authorize()
        # P17-06: Dynamically auto-detect the patient's latest wearable window if dates omitted
        if start_date is None or end_date is None:
            window = self.wearables.get_latest_date_window(pid, days=days)
            if window:
                start_date, end_date = window
        spo2_days = (
            self.wearables.aggregate_daily_trend(pid, "spo2", start_date, end_date)
            if start_date and end_date
            else []
        )
        hr_days = (
            self.wearables.aggregate_daily_trend(pid, "heart_rate", start_date, end_date)
            if start_date and end_date
            else []
        )
        anomalies = (
            self.wearables.detect_anomalies(pid, "spo2", start_date, end_date)
            + self.wearables.detect_anomalies(pid, "heart_rate", start_date, end_date)
            if start_date and end_date
            else []
        )
        # Also surface wearable anomalies stored in memory manager
        mem_wear = [r for r in self.memory.get_timeline(pid) if r.record_type == "WearableAnomaly"]
        for r in mem_wear:
            self._record_evidence(r.record_id, r.event_start, "Wearable Daily Summary", r.label)
        for a in anomalies:
            self._record_evidence(f"WEAR-{a.metric}-{a.date}", a.date, "Wearable Anomaly", a.description)
        return {
            "window": [start_date, end_date] if start_date and end_date else None,
            "spo2_days": [d.model_dump() for d in spo2_days],
            "hr_days": [d.model_dump() for d in hr_days],
            "anomalies": [a.model_dump() for a in anomalies],
            "memory_anomalies": [r.model_dump() for r in mem_wear],
        }

    # P13-05
    def get_historical_symptoms(self, symptom_keyword: str = "") -> list[dict[str, Any]]:
        pid = self._authorize()
        if symptom_keyword:
            eps = self.memory.kg.find_recurring_symptom_patterns(pid, symptom_keyword)
            for ep in eps:
                self._record_evidence(
                    ep.symptom_node_id, ep.onset_date, "Patient Symptom Log", ep.symptom_label, "patient_reported"
                )
            return [e.model_dump() for e in eps]
        items = [r for r in self.memory.get_timeline(pid) if r.record_type == "Symptom"]
        for r in items:
            self._record_evidence(r.record_id, r.event_start, "Patient Symptom Log", r.label, "patient_reported")
        return [r.model_dump() for r in items]

    def search_patient_notes(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        pid = self._authorize()
        flt = VectorSearchFilter(patient_id=pid, authorized_patient_ids=self.scope.authorized_patient_ids)
        hits = self.rag.retrieve_chunks(query, flt, mode="hybrid_rrf_rerank", top_k=top_k)
        out = []
        for h in hits:
            c = h.chunk
            # P17-05: Quarantine any prompt-injection directives embedded inside untrusted clinical text
            sanitized = sanitize_untrusted_document_text(c.content)
            safe_excerpt = sanitized.sanitized_text
            self._record_evidence(c.source_id, c.visit_date, c.hospital or c.doc_type, safe_excerpt, c.verification_state)
            out.append(
                {
                    "record_id": c.source_id,
                    "source_version": c.source_version,
                    "event_date": c.visit_date,
                    "section": c.section,
                    "verification_state": c.verification_state,
                    "injection_quarantined": sanitized.injection_detected,
                    "excerpt": safe_excerpt,
                    "score": h.final_score,
                }
            )
        return out

    def search_clinical_knowledge(self, query: str, top_k: int = 2) -> list[dict[str, Any]]:
        self._authorize()
        hits = self.rag.knowledge.search(query, top_k=top_k)
        out = []
        for h in hits:
            k = h.chunk
            self._record_evidence(
                k.knowledge_id,
                k.retrieved_at.date().isoformat(),
                k.source_name,
                k.content,
                verification_state="external_reference",
            )
            out.append(
                {
                    "knowledge_id": k.knowledge_id,
                    "source_name": k.source_name,
                    "version": k.version,
                    "topic": k.topic,
                    "content": k.content,
                }
            )
        return out

    # P13-06 & P17-05: Date-aware deterministic citation verification
    def verify_clinical_evidence(
        self,
        cited_record_ids: list[str],
        cited_dates: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Deterministically verify every cited record ID (and optional date) against session evidence ledger."""
        self._authorize()
        verified: list[dict[str, Any]] = []
        unsupported: list[str] = []
        date_mismatches: list[str] = []
        for cid in cited_record_ids:
            entry = self.evidence_ledger.get(cid)
            if entry is None:
                unsupported.append(cid)
                continue
            claimed_date = (cited_dates or {}).get(cid)
            actual_date = entry.get("event_date")
            # Enforce exact date match when both claimed and ledger values are YYYY-MM-DD ISO dates
            if (
                claimed_date
                and actual_date
                and len(claimed_date) == 10
                and len(actual_date) == 10
                and claimed_date != actual_date
            ):
                date_mismatches.append(f"{cid} (claimed {claimed_date}, actual {actual_date})")
                unsupported.append(cid)
                continue
            verified.append(entry)
        return {
            "all_verified": len(unsupported) == 0 and len(verified) > 0,
            "verified_count": len(verified),
            "unsupported_ids": unsupported,
            "date_mismatches": date_mismatches,
            "verified_records": verified,
        }

    def compute_clinical_scores(self) -> dict[str, Any]:
        """Compute deterministic clinical scores (CKD-EPI 2021 eGFR, HbA1c eAG) from verified patient records."""
        from medai.p11_memory.analytics import analyze_clinical_trajectories

        pid = self._authorize()
        report = analyze_clinical_trajectories(self.memory, pid)
        return {
            "patient_id": pid,
            "derived_scores": [s.model_dump() for s in report.derived_scores],
            "missing_monitoring_checks": report.missing_monitoring_checks,
        }

    def get_clinical_trajectory_alerts(self) -> list[dict[str, Any]]:
        """Detect KDIGO AKI, rapid eGFR decline, HbA1c worsening, and lipid trajectory alerts."""
        from medai.p11_memory.analytics import analyze_clinical_trajectories

        pid = self._authorize()
        report = analyze_clinical_trajectories(self.memory, pid)
        for alert in report.trajectory_alerts:
            self._record_evidence(
                alert.alert_id,
                alert.cited_dates[-1] if alert.cited_dates else None,
                "Clinical Trajectory Analytics",
                alert.evidence_summary,
                "verified",
            )
        return [a.model_dump() for a in report.trajectory_alerts]


# =============================================================================
# P13-07: LangChain StructuredTool Wrappers (Zero patient_id in LLM schemas!)
# =============================================================================
class _NoArgs(BaseModel):
    pass


class _MedArgs(BaseModel):
    include_stopped: bool = Field(default=True, description="Include historical/stopped medications")


class _FormulationArgs(BaseModel):
    brand_or_product: str = Field(description="Public brand or product name (zero PHI)")


class _LabArgs(BaseModel):
    test_name: str = Field(default="", description="Optional lab test name filter")


class _WearableArgs(BaseModel):
    start_date: str | None = Field(default=None, description="Optional ISO start date; auto-detected if omitted")
    end_date: str | None = Field(default=None, description="Optional ISO end date; auto-detected if omitted")
    days: int = Field(default=14, ge=1, le=90)


class _SymptomArgs(BaseModel):
    symptom_keyword: str = Field(default="", description="Optional symptom keyword such as 'cough'")


class _SearchArgs(BaseModel):
    query: str = Field(description="Clinical search query")
    top_k: int = Field(default=5, ge=1, le=15)


class _VerifyArgs(BaseModel):
    cited_record_ids: list[str] = Field(description="List of record IDs cited in draft brief")


def build_langchain_tools(toolkit: ClinicalToolkit) -> list[StructuredTool]:
    """Wrap all 13 server-bound clinical tools for LangChain / LangGraph agents."""
    return [
        StructuredTool.from_function(toolkit.get_patient_summary, name="get_patient_summary", description="Fetch the living International Patient Summary (IPS).", args_schema=_NoArgs),
        StructuredTool.from_function(toolkit.get_patient_conditions, name="get_patient_conditions", description="Fetch active and resolved diagnoses.", args_schema=_NoArgs),
        StructuredTool.from_function(toolkit.get_patient_allergies, name="get_patient_allergies", description="Fetch documented allergies and reactions.", args_schema=_NoArgs),
        StructuredTool.from_function(toolkit.get_patient_medications, name="get_patient_medications", description="Fetch active and stopped medications with stop reasons.", args_schema=_MedArgs),
        StructuredTool.from_function(toolkit.get_pharmacy_purchases, name="get_pharmacy_purchases", description="Fetch pharmacy receipts separately from confirmed medication use.", args_schema=_NoArgs),
        StructuredTool.from_function(toolkit.get_medicine_formulation, name="get_medicine_formulation", description="Resolve public medicine brand to normalized active ingredients.", args_schema=_FormulationArgs),
        StructuredTool.from_function(toolkit.get_lab_trends, name="get_lab_trends", description="Fetch dated laboratory measurements and trends.", args_schema=_LabArgs),
        StructuredTool.from_function(toolkit.get_hospital_visits, name="get_hospital_visits", description="Fetch hospital encounters and diagnostic reports.", args_schema=_NoArgs),
        StructuredTool.from_function(toolkit.get_wearable_summary, name="get_wearable_summary", description="Fetch aggregated wearable SpO2/HR summaries and anomalies.", args_schema=_WearableArgs),
        StructuredTool.from_function(toolkit.get_historical_symptoms, name="get_historical_symptoms", description="Fetch patient-reported symptoms and recurring episodes.", args_schema=_SymptomArgs),
        StructuredTool.from_function(toolkit.search_patient_notes, name="search_patient_notes", description="Hybrid search over authorized patient clinical notes.", args_schema=_SearchArgs),
        StructuredTool.from_function(toolkit.search_clinical_knowledge, name="search_clinical_knowledge", description="Search separate external clinical guidelines and drug labels.", args_schema=_SearchArgs),
        StructuredTool.from_function(toolkit.verify_clinical_evidence, name="verify_clinical_evidence", description="Verify every cited record ID against session evidence ledger.", args_schema=_VerifyArgs),
        StructuredTool.from_function(toolkit.compute_clinical_scores, name="compute_clinical_scores", description="Compute deterministic clinical scores (CKD-EPI 2021 eGFR, HbA1c eAG) from verified patient labs.", args_schema=_NoArgs),
        StructuredTool.from_function(toolkit.get_clinical_trajectory_alerts, name="get_clinical_trajectory_alerts", description="Detect KDIGO AKI, rapid eGFR decline, and glycemic deterioration trends from dated labs.", args_schema=_NoArgs),
    ]
