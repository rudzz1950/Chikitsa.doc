"""Domain Models for Patient Contact Links, Versioned Products & 4-Tier Medication Events.

Implements the strict clinical safety invariants from context.md §4.5, §4.6, and §4.7:
1. Shared family phones NEVER auto-merge or disclose another patient's records.
2. Purchase, prescription (MedicationRequest), dispensing (MedicationDispense), and
   confirmed use (MedicationStatement) are strictly separate events.
3. A pharmacy purchase alone NEVER populates active medications or establishes a diagnosis.
4. Concentration (e.g., 10 mg / 5 mL) is always modeled separately from pack/bottle volume (100 mL).
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class PatientContactLink(BaseModel):
    """Verified contact channel metadata stored outside FHIR clinical records."""

    patient_id: str
    channel: Literal["phone", "email"]
    contact_value: str
    verified: bool = False
    verified_at: datetime | None = None
    is_shared_device: bool = False


class QuantityMeasure(BaseModel):
    value: float = Field(gt=0)
    unit: str


class ActiveIngredientSpec(BaseModel):
    """Active ingredient with explicit numerator/denominator concentration."""

    inn: str = Field(description="International Nonproprietary Name (generic ingredient)")
    rxcui: str | None = None
    atc_code: str | None = None
    numerator: QuantityMeasure
    denominator: QuantityMeasure = Field(
        default_factory=lambda: QuantityMeasure(value=1.0, unit="tablet"),
        description="Per unit dose (e.g., 1 tablet, 5 mL syrup)",
    )

    def display_strength(self) -> str:
        if self.denominator.value == 1.0 and self.denominator.unit in {"tablet", "capsule", "sachet"}:
            return f"{self.numerator.value:g} {self.numerator.unit}"
        return f"{self.numerator.value:g} {self.numerator.unit}/{self.denominator.value:g} {self.denominator.unit}"


class ProductProvenance(BaseModel):
    source_name: str
    source_url: str | None = None
    label_revision: str | None = None
    retrieved_at: datetime
    match_status: Literal["verified", "ambiguous", "needs_review", "deprecated"] = "verified"


class ProductFormulation(BaseModel):
    """Versioned medicine product record keeping concentration separate from pack size."""

    catalog_id: str
    country: str = "IN"
    brand_name: str
    manufacturer: str | None = None
    dosage_form: str  # e.g., tablet, oral_syrup, suspension, inhaler
    route: str = "oral"
    release_mechanism: str = "immediate"  # immediate, sustained_release, enteric_coated
    pack_size: QuantityMeasure | None = None  # e.g., 100 mL bottle or 15 tablets
    active_ingredients: list[ActiveIngredientSpec] = Field(min_length=1)
    excipients: list[str] = Field(default_factory=list)
    provenance: ProductProvenance

    def concise_label(self) -> str:
        ing_str = " + ".join(f"{ing.inn} {ing.display_strength()}" for ing in self.active_ingredients)
        pack_str = f" · {self.pack_size.value:g} {self.pack_size.unit}" if self.pack_size else ""
        return f"{self.brand_name} · {ing_str} · {self.dosage_form}{pack_str}"


class PurchaseRecord(BaseModel):
    """Pharmacy purchase log entry — strictly distinct from confirmed MedicationStatement."""

    purchase_id: str
    patient_id: str
    bought_for_patient_id: str
    purchased_at: datetime
    pharmacy_name: str | None = None
    receipt_ref: str | None = None
    printed_product_name: str
    manufacturer: str | None = None
    strength_text: str | None = None
    dosage_form: str | None = None
    pack_size_text: str | None = None
    quantity: float = Field(default=1.0, gt=0)
    catalog_id: str | None = None
    linked_symptom_text: str | None = None
    linked_encounter_id: str | None = None
    use_confirmed: bool = False
    first_dose_at: datetime | None = None
    stopped_at: datetime | None = None
    reported_response: str | None = None
    adverse_effects: str | None = None
    fhir_statement_id: str | None = None
    document_ref_id: str | None = None
    source_sha256: str | None = None

    @model_validator(mode="after")
    def enforce_unconfirmed_purchase_invariant(self) -> PurchaseRecord:
        if not self.use_confirmed and self.fhir_statement_id is not None:
            raise ValueError(
                "Safety violation: An unconfirmed PurchaseRecord cannot be linked to a FHIR MedicationStatement."
            )
        if not self.use_confirmed and self.first_dose_at is not None:
            raise ValueError(
                "Safety violation: first_dose_at requires use_confirmed=True."
            )
        return self

    def clinician_timeline_summary(self) -> str:
        """Render exact clinician-safe summary per context.md §4.6."""
        date_label = self.purchased_at.strftime("%d %b %Y")
        reason = f"Linked by patient to {self.linked_symptom_text}" if self.linked_symptom_text else "Reason unknown"
        if self.use_confirmed and self.first_dose_at:
            use_status = f"Use confirmed (first dose {self.first_dose_at.strftime('%d %b %Y')})"
        else:
            use_status = "Use unconfirmed"
        return f"Purchased {date_label} · {self.printed_product_name} · {reason} · {use_status}"


class WearableDailySummary(BaseModel):
    """Aggregated daily wearable summary (raw per-second streams are never stored in FHIR)."""

    patient_id: str
    date: str  # YYYY-MM-DD
    resting_hr_bpm: float
    baseline_hr_bpm: float
    min_nocturnal_spo2_pct: float
    baseline_spo2_pct: float
    sleep_hours: float
    steps: int
    anomaly_flags: list[str] = Field(default_factory=list)
