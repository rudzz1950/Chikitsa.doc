"""P17-01: Unified Authenticated Clinical AI Gateway (Phases 06–14).

Mounts Medicine Intelligence, 3-Layer Hybrid RAG, Living IPS & Temporal KG, Wearables,
LangGraph Clinical Agent, Consent Grants & Encrypted File Downloads behind a single
FastAPI service with bearer auth, ConsentEnforcementEngine, rate limiting, CORS & audit chain.
"""

from __future__ import annotations

import os
import secrets
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from medai.p07_medicine.interactions import (
    ActiveMedicationEntry,
    check_cumulative_dose_and_renal_safety,
    check_reviewed_interactions,
    detect_duplicate_ingredients,
)
from medai.p07_medicine.pharmacy_service import (
    PharmacyIntelligenceService,
    ReceiptImportRequest,
    ReceiptImportResponse,
)
from medai.p07_medicine.resolver import (
    ProductLookupQuery,
    ResolutionResult,
    VersionedProductCatalog,
)
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p12_wearables.aggregator import WearableMemoryService
from medai.p12_wearables.models import PhysioMetric, RawPhysiologicalSample
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope
from medai.p13_agent.workflow import BriefRequest, ClinicalAgentRunner, ClinicalBriefResponse
from medai.p14_security.consent_and_files import ConsentEnforcementEngine, SlidingWindowRateLimiter
from medai.p14_security.crypto_audit import TamperEvidentAuditLog
from medai.p14_security.encrypted_vault import EncryptedFileVault


class AuthSession(BaseModel):
    token: str
    actor_id: str
    role: str  # patient | clinician
    owned_patient_ids: set[str]


class DemoSessionRequest(BaseModel):
    actor_id: str
    role: str = "patient"
    owned_patient_ids: list[str] = Field(default_factory=list)


class GrantCreateRequest(BaseModel):
    patient_id: str
    grantee_id: str
    scopes: list[str]
    purpose: str
    ttl_minutes: int = Field(default=60, ge=1, le=10080)


class HybridSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)
    include_knowledge: bool = True


class DateCorrectionRequest(BaseModel):
    new_event_start: str | None = None
    new_event_end: str | None = None


class SafetyCheckRequest(BaseModel):
    active_medications: list[ActiveMedicationEntry]
    active_conditions_icd10: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    reported_symptoms: list[str] = Field(default_factory=list)
    latest_egfr: float | None = None


def _is_production_env() -> bool:
    return os.getenv("APP_ENV", "").strip().lower() in {"production", "prod"}


class UnifiedPlatformState:
    """Shared in-process platform state for the Unified AI Gateway (swappable to Postgres/HAPI)."""

    def __init__(self, vault_dir: Path | None = None, seed_synthetic: bool | None = None) -> None:
        self.audit = TamperEvidentAuditLog()
        self.consent = ConsentEnforcementEngine(audit_log=self.audit)
        self.rate_limiter = SlidingWindowRateLimiter(max_requests=120, window_seconds=60.0)
        self.catalog = VersionedProductCatalog()
        self.pharmacy = PharmacyIntelligenceService(self.catalog)
        self.rag = HybridMedicalRAG()
        self.memory = ContextualMemoryManager(rag=self.rag)
        self.wearables = WearableMemoryService()
        self.vault = EncryptedFileVault(vault_dir or (Path(tempfile.gettempdir()) / "medai_enc_vault"))
        self.sessions: dict[str, AuthSession] = {}

        should_seed = (not _is_production_env()) if seed_synthetic is None else seed_synthetic
        if should_seed and not _is_production_env():
            self._seed_golden_synthetic_patients()

    def _seed_golden_synthetic_patients(self) -> None:
        self.memory.set_demographics(
            "PAT-IN-001", {"name": "Aarav Mehta", "birthDate": "1972-04-18", "gender": "male"}
        )
        for rec in [
            ClinicalRecordStoreItem(
                record_id="ALLERGY-P1-PENICILLIN", patient_id="PAT-IN-001", record_type="Allergy",
                label="Penicillin / Amoxicillin (urticarial rash)", event_start="2018-09-10",
            ),
            ClinicalRecordStoreItem(
                record_id="COND-P1-GERD", patient_id="PAT-IN-001", record_type="Condition",
                label="Gastroesophageal reflux disease (GERD)", status="resolved",
                event_start="2024-06-14", event_end="2024-09-01",
            ),
            ClinicalRecordStoreItem(
                record_id="MEDSTMT-P1-PAND", patient_id="PAT-IN-001", record_type="MedicationStatement",
                label="Pan-D (Pantoprazole 40mg + Domperidone 30mg SR)", status="completed",
                event_start="2024-06-14", event_end="2024-08-15",
                properties={"ingredients": ["Pantoprazole", "Domperidone"], "stop_reason": "GERD resolved"},
            ),
            ClinicalRecordStoreItem(
                record_id="MEDSTMT-P1-ENVAS", patient_id="PAT-IN-001", record_type="MedicationStatement",
                label="Envas 5 mg (Enalapril)", status="active", event_start="2026-01-13",
                properties={"ingredients": ["Enalapril"]},
            ),
            ClinicalRecordStoreItem(
                record_id="SYM-P1-COUGH", patient_id="PAT-IN-001", record_type="Symptom",
                label="Persistent dry cough", status="active", event_start="2026-02-12",
            ),
            ClinicalRecordStoreItem(
                record_id="PUR-P1-SYRUP", patient_id="PAT-IN-001", record_type="Purchase",
                label="Example Cough Syrup 100 mL", status="unconfirmed", event_start="2026-03-04",
                properties={"use_confirmed": False},
            ),
        ]:
            self.memory.upsert_record(rec, rebuild=False)
        self.memory.rebuild_patient_memory("PAT-IN-001")

        # Seed wearable samples (including gap on 2026-03-03)
        self.wearables.add_raw_samples(
            [
                RawPhysiologicalSample(
                    patient_id="PAT-IN-001", metric="spo2", value=98.0, unit="%",
                    recorded_at=datetime(2026, 3, 1, 2, 0, tzinfo=timezone.utc),
                    device_name="Apple Watch", source_platform="apple_health",
                ),
                RawPhysiologicalSample(
                    patient_id="PAT-IN-001", metric="spo2", value=93.0, unit="%",
                    recorded_at=datetime(2026, 3, 4, 3, 0, tzinfo=timezone.utc),
                    device_name="Apple Watch", source_platform="apple_health",
                ),
                RawPhysiologicalSample(
                    patient_id="PAT-IN-001", metric="heart_rate", value=74.0, unit="/min",
                    recorded_at=datetime(2026, 3, 1, 7, 0, tzinfo=timezone.utc),
                    device_name="Apple Watch", source_platform="apple_health",
                ),
                RawPhysiologicalSample(
                    patient_id="PAT-IN-001", metric="heart_rate", value=86.0, unit="/min",
                    recorded_at=datetime(2026, 3, 4, 7, 0, tzinfo=timezone.utc),
                    device_name="Apple Watch", source_platform="apple_health",
                ),
            ]
        )
        self.vault.put_document("PAT-IN-001", "DOC-RX-APOLLO-2026-01", b"%PDF-1.4 synthetic apollo prescription")

        # Distractor patient PAT-IN-002 (strictly isolated)
        self.memory.set_demographics(
            "PAT-IN-002", {"name": "Kavita Mehta", "birthDate": "1975-09-22", "gender": "female"}
        )
        self.memory.upsert_record(
            ClinicalRecordStoreItem(
                record_id="COND-P2-ASTHMA", patient_id="PAT-IN-002", record_type="Condition",
                label="Bronchial Asthma & Pulmonary Tuberculosis", status="active", event_start="2012-03-01",
            )
        )


def create_unified_ai_app(state: UnifiedPlatformState | None = None) -> FastAPI:
    """Create the Unified Authenticated AI Gateway FastAPI app."""
    st = state or UnifiedPlatformState()
    api = FastAPI(title="MedAI Unified Clinical AI Gateway", version="2.0.0")

    api.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

    bearer = HTTPBearer(auto_error=False)

    def get_session(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> AuthSession:  # noqa: B008
        if not creds or creds.credentials not in st.sessions:
            raise HTTPException(status_code=401, detail="Authentication required")
        sess = st.sessions[creds.credentials]
        if not st.rate_limiter.allow(sess.actor_id):
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        return sess

    def authorize_patient(sess: AuthSession, patient_id: str, required_scope: str) -> None:
        if patient_id in sess.owned_patient_ids:
            st.audit.record(
                actor_id=sess.actor_id, patient_id=patient_id, action=required_scope, outcome="allow", detail="owner"
            )
            return
        if st.consent.check_access(sess.actor_id, patient_id, required_scope):
            return
        raise HTTPException(status_code=403, detail="Access denied for requested patient scope")

    @api.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ready",
            "version": "2.0.0",
            "subsystems": {
                "memory_kg": "ok",
                "hybrid_rag": "ok",
                "medicine_catalog": f"ok ({len(st.catalog.latest_records())} products)",
                "wearables": "ok",
                "audit_chain_intact": st.audit.verify_chain(),
            },
        }

    @api.post("/v1/auth/demo-session", status_code=201)
    def create_demo_session(body: DemoSessionRequest) -> dict[str, Any]:
        if _is_production_env():
            raise HTTPException(
                status_code=403,
                detail="Demo sessions are disabled in production; authenticate via the primary identity API.",
            )
        token = secrets.token_urlsafe(24)
        sess = AuthSession(
            token=token,
            actor_id=body.actor_id,
            role=body.role,
            owned_patient_ids=set(body.owned_patient_ids),
        )
        st.sessions[token] = sess
        return {"access_token": token, "actor_id": sess.actor_id, "role": sess.role}

    @api.post("/v1/grants", status_code=201)
    def issue_grant(body: GrantCreateRequest, sess: AuthSession = Depends(get_session)) -> dict[str, Any]:  # noqa: B008
        if body.patient_id not in sess.owned_patient_ids:
            raise HTTPException(status_code=403, detail="Only patient owner can issue grants")
        g = st.consent.issue_grant(
            patient_id=body.patient_id,
            grantee_id=body.grantee_id,
            scopes=set(body.scopes),
            purpose=body.purpose,
            ttl_minutes=body.ttl_minutes,
        )
        return g.model_dump(mode="json")

    @api.delete("/v1/grants/{grant_id}")
    def revoke_grant(grant_id: str, sess: AuthSession = Depends(get_session)) -> dict[str, Any]:  # noqa: B008
        try:
            g = st.consent.revoke_grant(grant_id, revoked_by=sess.actor_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Grant not found") from exc
        return {"grant_id": g.grant_id, "revoked": True}

    @api.get("/v1/patients/{patient_id}/ips")
    def get_ips(patient_id: str, sess: AuthSession = Depends(get_session)) -> dict[str, Any]:  # noqa: B008
        authorize_patient(sess, patient_id, "timeline:read")
        return st.memory.get_ips(patient_id).model_dump(mode="json")

    @api.post("/v1/patients/{patient_id}/records/{record_id}/correct-date")
    def correct_date(
        patient_id: str,
        record_id: str,
        body: DateCorrectionRequest,
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> dict[str, Any]:
        authorize_patient(sess, patient_id, "records:write")
        try:
            res = st.memory.correct_record_date(
                patient_id,
                record_id,
                new_event_start=body.new_event_start,
                new_event_end=body.new_event_end,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Record not found") from exc
        return res.model_dump(mode="json")

    @api.post("/v1/patients/{patient_id}/search/hybrid")
    def search_hybrid(
        patient_id: str,
        body: HybridSearchRequest,
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> dict[str, Any]:
        authorize_patient(sess, patient_id, "tools:read")
        flt = VectorSearchFilter(patient_id=patient_id, authorized_patient_ids={patient_id})
        assembled = st.rag.retrieve_and_assemble(
            body.query, flt, top_k=body.top_k, include_knowledge=body.include_knowledge
        )
        return assembled.model_dump(mode="json")

    @api.post("/v1/patients/{patient_id}/briefs", response_model=ClinicalBriefResponse)
    def generate_brief(
        patient_id: str,
        body: BriefRequest,
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> ClinicalBriefResponse:
        authorize_patient(sess, patient_id, "tools:read")
        checker = None if patient_id in sess.owned_patient_ids else st.consent.check_access
        tk = ClinicalToolkit(
            ServerBoundScope(
                patient_id=patient_id,
                authorized_patient_ids={patient_id},
                actor_id=sess.actor_id,
                required_scope="tools:read",
            ),
            memory=st.memory,
            rag=st.rag,
            catalog=st.catalog,
            wearables=st.wearables,
            grant_checker=checker,
        )
        runner = ClinicalAgentRunner(tk)
        try:
            return runner.run(body.query, thread_id=f"{patient_id}:{sess.actor_id}")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @api.post("/v1/patients/{patient_id}/purchases", response_model=ReceiptImportResponse)
    def ingest_purchase(
        patient_id: str,
        body: ReceiptImportRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> ReceiptImportResponse:
        authorize_patient(sess, patient_id, "records:write")
        try:
            return st.pharmacy.ingest_receipt(
                patient_id=patient_id,
                authorized_recipient_ids={patient_id} | sess.owned_patient_ids,
                req=body,
                idempotency_key=idempotency_key,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @api.post("/v1/medicine/resolve", response_model=ResolutionResult)
    def resolve_medicine(body: ProductLookupQuery, sess: AuthSession = Depends(get_session)) -> ResolutionResult:  # noqa: B008
        _ = sess
        return st.catalog.resolve(body)

    @api.post("/v1/patients/{patient_id}/safety-check")
    def safety_check(
        patient_id: str,
        body: SafetyCheckRequest,
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> dict[str, Any]:
        authorize_patient(sess, patient_id, "tools:read")
        purchases = st.pharmacy.purchases_by_patient.get(patient_id, [])
        dups = detect_duplicate_ingredients(st.catalog, body.active_medications, purchases)
        inter = check_reviewed_interactions(
            st.catalog,
            body.active_medications,
            active_conditions_icd10=body.active_conditions_icd10,
            allergies=body.allergies,
            reported_symptoms=body.reported_symptoms,
        )
        dose_renal = check_cumulative_dose_and_renal_safety(
            st.catalog, body.active_medications, latest_egfr=body.latest_egfr
        )
        return {
            "duplicate_alerts": [d.model_dump() for d in dups],
            "clinical_interactions": [f.model_dump() for f in inter + dose_renal],
        }

    @api.get("/v1/patients/{patient_id}/wearables/trends")
    def wearable_trends(
        patient_id: str,
        metric: PhysioMetric,
        start_date: str | None = None,
        end_date: str | None = None,
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> dict[str, Any]:
        authorize_patient(sess, patient_id, "timeline:read")
        if not start_date or not end_date:
            win = st.wearables.get_latest_date_window(patient_id)
            if not win:
                return {"patient_id": patient_id, "metric": metric, "days": [], "gap_days": [], "anomalies": []}
            start_date, end_date = win
        days = st.wearables.aggregate_daily_trend(patient_id, metric, start_date, end_date)
        anomalies = st.wearables.detect_anomalies(patient_id, metric, start_date, end_date)
        return {
            "patient_id": patient_id,
            "metric": metric,
            "window": [start_date, end_date],
            "days": [d.model_dump() for d in days],
            "gap_days": [d.date for d in days if d.is_gap],
            "anomalies": [a.model_dump() for a in anomalies],
        }

    @api.post("/v1/patients/{patient_id}/files/{doc_id}/download-token")
    def create_download_token(
        patient_id: str,
        doc_id: str,
        sess: AuthSession = Depends(get_session),  # noqa: B008
    ) -> dict[str, str]:
        actor = "patient-self" if patient_id in sess.owned_patient_ids else sess.actor_id
        try:
            tok = st.consent.issue_signed_download_token(
                actor_id=actor, patient_id=patient_id, document_id=doc_id, ttl_seconds=120
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return {"download_token": tok}

    @api.get("/v1/files/download")
    def download_file(token: str = Header(..., alias="X-Download-Token")) -> Response:
        try:
            meta = st.consent.authorize_file_download(token)
            raw = st.vault.get_document(meta["patient_id"], meta["document_id"])
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=raw,
            media_type="application/octet-stream",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @api.get("/v1/audit/verify")
    def verify_audit(sess: AuthSession = Depends(get_session)) -> dict[str, Any]:  # noqa: B008
        _ = sess
        return {"chain_intact": st.audit.verify_chain(), "event_count": len(st.audit.events)}

    return api


app = create_unified_ai_app()
