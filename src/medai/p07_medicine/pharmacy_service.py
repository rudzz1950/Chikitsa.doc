"""P07-10 to P07-13: Pharmacy Receipt API, Consent-Scoped Imports, 4-Tier Event Separation & Use Logs."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from medai.p07_medicine.interactions import (
    ActiveMedicationEntry,
    ClinicalInteractionFinding,
    DuplicateIngredientAlert,
    check_reviewed_interactions,
    detect_duplicate_ingredients,
)
from medai.p07_medicine.resolver import (
    ProductLookupQuery,
    ResolutionResult,
    VersionedProductCatalog,
)
from medai.u1_data.medication_events import PurchaseRecord


class PharmacyConsentGrant(BaseModel):
    grant_id: str
    patient_id: str
    pharmacy_id: str
    active: bool = True
    granted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    revoked_at: datetime | None = None


class ReceiptItemCreate(BaseModel):
    bought_for_patient_id: str
    printed_product_name: str
    barcode_gtin: str | None = None
    manufacturer: str | None = None
    strength_text: str | None = None
    dosage_form: str | None = None
    pack_size_text: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    linked_symptom_text: str | None = None


class ReceiptImportRequest(BaseModel):
    pharmacy_id: str
    pharmacy_name: str
    receipt_ref: str
    purchased_at: datetime
    items: list[ReceiptItemCreate] = Field(min_length=1)
    require_pharmacy_grant: bool = False


class ReceiptItemResponse(BaseModel):
    purchase: PurchaseRecord
    resolution: ResolutionResult
    timeline_summary: str


class ReceiptImportResponse(BaseModel):
    idempotency_replayed: bool
    receipt_ref: str
    items: list[ReceiptItemResponse]


class MedicationUseLog(BaseModel):
    """P07-13: Tracks patient-reported consumption, adherence, response, ADRs & discontinuation reason."""

    use_log_id: str = Field(default_factory=lambda: f"USE-{uuid4().hex[:10]}")
    patient_id: str
    source_type: Literal["prescription", "purchase", "self_reported"]
    source_id: str
    medication_name: str
    catalog_id: str | None = None
    catalog_version: int | None = None
    status: Literal["active", "stopped", "completed"] = "active"
    started_at: datetime
    stopped_at: datetime | None = None
    adherence_pct: int | None = Field(default=None, ge=0, le=100)
    treatment_response: Literal["effective", "partially_effective", "ineffective", "unknown"] = "unknown"
    adverse_effects: list[str] = Field(default_factory=list)
    discontinuation_reason: str | None = None


class PharmacyIntelligenceService:
    """Manages pharmacy receipts, consent grants, 4-tier medication events, and interaction checks."""

    def __init__(self, catalog: VersionedProductCatalog | None = None) -> None:
        self.catalog = catalog or VersionedProductCatalog()
        self.grants: dict[tuple[str, str], PharmacyConsentGrant] = {}
        self.purchases_by_patient: dict[str, list[PurchaseRecord]] = {}
        self.idempotency_cache: dict[tuple[str, str], ReceiptImportResponse] = {}
        self.use_logs_by_patient: dict[str, list[MedicationUseLog]] = {}
        # Separate ledgers proving P07-12 distinctness
        self.prescriptions_by_patient: dict[str, list[dict[str, str]]] = {}
        self.dispenses_by_patient: dict[str, list[dict[str, str]]] = {}

    def grant_pharmacy_import(self, patient_id: str, pharmacy_id: str) -> PharmacyConsentGrant:
        grant = PharmacyConsentGrant(
            grant_id=f"PGR-{uuid4().hex[:8]}",
            patient_id=patient_id,
            pharmacy_id=pharmacy_id,
            active=True,
        )
        self.grants[(patient_id, pharmacy_id)] = grant
        return grant

    def revoke_pharmacy_import(self, patient_id: str, pharmacy_id: str) -> PharmacyConsentGrant:
        grant = self.grants.get((patient_id, pharmacy_id))
        if not grant:
            raise KeyError("Pharmacy grant not found")
        grant.active = False
        grant.revoked_at = datetime.now(timezone.utc)
        return grant

    def has_active_pharmacy_grant(self, patient_id: str, pharmacy_id: str) -> bool:
        grant = self.grants.get((patient_id, pharmacy_id))
        return bool(grant and grant.active and grant.revoked_at is None)

    def ingest_receipt(
        self,
        patient_id: str,
        authorized_recipient_ids: set[str],
        req: ReceiptImportRequest,
        idempotency_key: str | None = None,
    ) -> ReceiptImportResponse:
        # P07-11: Check authorized pharmacy consent before importing
        if req.require_pharmacy_grant and not self.has_active_pharmacy_grant(patient_id, req.pharmacy_id):
            raise PermissionError(f"Pharmacy '{req.pharmacy_id}' lacks active consent grant for patient.")

        # P07-10: Idempotency / duplicate receipt protection
        idem = idempotency_key or f"{req.pharmacy_id}:{req.receipt_ref}"
        cache_key = (patient_id, idem)
        if cache_key in self.idempotency_cache:
            cached = self.idempotency_cache[cache_key]
            return cached.model_copy(update={"idempotency_replayed": True})

        responses: list[ReceiptItemResponse] = []
        for item in req.items:
            if item.bought_for_patient_id not in authorized_recipient_ids:
                raise PermissionError(
                    f"Recipient '{item.bought_for_patient_id}' is not authorized under current account scope."
                )

            resolution = self.catalog.resolve(
                ProductLookupQuery(
                    raw_name=item.printed_product_name,
                    barcode_gtin=item.barcode_gtin,
                    manufacturer=item.manufacturer,
                    strength_text=item.strength_text,
                    dosage_form=item.dosage_form,
                )
            )
            purchase = PurchaseRecord(
                purchase_id=f"PUR-{uuid4().hex[:10]}",
                patient_id=patient_id,
                bought_for_patient_id=item.bought_for_patient_id,
                purchased_at=req.purchased_at,
                pharmacy_name=req.pharmacy_name,
                receipt_ref=req.receipt_ref,
                printed_product_name=item.printed_product_name,
                manufacturer=item.manufacturer,
                strength_text=item.strength_text,
                dosage_form=item.dosage_form,
                pack_size_text=item.pack_size_text,
                quantity=item.quantity,
                # Only attach catalog_id if unambiguously resolved!
                catalog_id=resolution.matched_record.catalog_id if resolution.matched_record else None,
                linked_symptom_text=item.linked_symptom_text,
                use_confirmed=False,  # Receipt NEVER asserts use!
            )
            self.purchases_by_patient.setdefault(item.bought_for_patient_id, []).append(purchase)
            responses.append(
                ReceiptItemResponse(
                    purchase=purchase,
                    resolution=resolution,
                    timeline_summary=purchase.clinician_timeline_summary(),
                )
            )

        out = ReceiptImportResponse(
            idempotency_replayed=False,
            receipt_ref=req.receipt_ref,
            items=responses,
        )
        self.idempotency_cache[cache_key] = out
        return out

    def record_medication_use(self, log: MedicationUseLog) -> MedicationUseLog:
        """Explicitly log patient-reported intake, response, ADRs, or discontinuation reason."""
        self.use_logs_by_patient.setdefault(log.patient_id, []).append(log)
        # If linked to a purchase, update purchase confirmation status explicitly
        if log.source_type == "purchase":
            for pur in self.purchases_by_patient.get(log.patient_id, []):
                if pur.purchase_id == log.source_id:
                    pur.use_confirmed = True
                    pur.first_dose_at = log.started_at
                    pur.stopped_at = log.stopped_at
                    pur.reported_response = log.treatment_response
                    if log.adverse_effects:
                        pur.adverse_effects = ", ".join(log.adverse_effects)
        return log

    def evaluate_patient_medication_safety(
        self,
        patient_id: str,
        active_conditions_icd10: list[str] | None = None,
        allergies: list[str] | None = None,
        reported_symptoms: list[str] | None = None,
    ) -> tuple[list[DuplicateIngredientAlert], list[ClinicalInteractionFinding]]:
        active_entries = [
            ActiveMedicationEntry(
                statement_id=u.use_log_id,
                brand_or_name=u.medication_name,
                catalog_id=u.catalog_id,
                catalog_version=u.catalog_version,
                status=u.status,
            )
            for u in self.use_logs_by_patient.get(patient_id, [])
        ]
        purchases = self.purchases_by_patient.get(patient_id, [])
        dups = detect_duplicate_ingredients(self.catalog, active_entries, purchases)
        inter = check_reviewed_interactions(
            self.catalog,
            active_entries,
            active_conditions_icd10=active_conditions_icd10,
            allergies=allergies,
            reported_symptoms=reported_symptoms,
        )
        return dups, inter


def create_pharmacy_router(service: PharmacyIntelligenceService) -> APIRouter:
    """Mountable FastAPI router for Phase 07 pharmacy receipt, resolution & safety endpoints."""
    router = APIRouter(prefix="/v1", tags=["medicine-intelligence"])

    @router.post("/patients/{patient_id}/purchases", response_model=ReceiptImportResponse)
    def post_purchase(
        patient_id: str,
        body: ReceiptImportRequest,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> ReceiptImportResponse:
        try:
            return service.ingest_receipt(
                patient_id=patient_id,
                authorized_recipient_ids={patient_id},
                req=body,
                idempotency_key=idempotency_key,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/patients/{patient_id}/medication-use", response_model=MedicationUseLog)
    def post_medication_use(patient_id: str, body: MedicationUseLog) -> MedicationUseLog:
        if body.patient_id != patient_id:
            raise HTTPException(status_code=403, detail="Cross-patient medication log rejected")
        return service.record_medication_use(body)

    @router.post("/medicine/resolve", response_model=ResolutionResult)
    def post_resolve_medicine(body: ProductLookupQuery) -> ResolutionResult:
        return service.catalog.resolve(body)

    return router
