"""Expected Structured Extraction Output Schemas (Module U1 Contract -> Module U2 Target).

Every clinical field is wrapped in `ExtractedField[T]` so multimodal LLMs explicitly report
`missing`, `uncertain`, or `illegible` instead of hallucinating values, and every document
calculates deterministic `requires_human_review` flags before staging for FHIR ingestion.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import Enum
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field, computed_field, model_validator

from medai.u1_data.terminology import LOINC_REGISTRY

T = TypeVar("T")

REVIEW_CONFIDENCE_THRESHOLD = 0.80


class FieldStatus(str, Enum):
    EXTRACTED = "extracted"
    UNCERTAIN = "uncertain"
    MISSING = "missing"
    ILLEGIBLE = "illegible"


class ExtractedField(BaseModel, Generic[T]):
    """Uncertainty-aware envelope for any single extracted clinical attribute."""

    value: T | None = None
    raw_text: str | None = None
    status: FieldStatus = FieldStatus.EXTRACTED
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    review_note: str | None = None

    @model_validator(mode="after")
    def validate_status_value_consistency(self) -> ExtractedField[T]:
        if self.status in {FieldStatus.MISSING, FieldStatus.ILLEGIBLE} and self.value is not None:
            raise ValueError(f"Field with status={self.status.value} must have value=None")
        if self.status == FieldStatus.EXTRACTED and self.value is None:
            raise ValueError("Field with status='extracted' must provide a non-null value")
        return self

    @property
    def needs_review(self) -> bool:
        return (
            self.status in {FieldStatus.UNCERTAIN, FieldStatus.ILLEGIBLE}
            or self.confidence < REVIEW_CONFIDENCE_THRESHOLD
        )


class DocumentProvenanceMeta(BaseModel):
    document_ref_id: str
    minio_object_uri: str
    source_sha256: str
    doc_type: Literal["opd_prescription", "lab_report", "pharmacy_receipt", "medicine_pack", "discharge_summary"]
    extracted_at: datetime
    model_name: str = "golden_fixture_v1"


# =============================================================================
# 1. Indian OPD Prescription Extraction Contract
# =============================================================================
class ExtractedMedicationItem(BaseModel):
    brand_or_drug_name: ExtractedField[str]
    strength: ExtractedField[str]
    dosage_form: ExtractedField[str]
    frequency_pattern: ExtractedField[str] = Field(
        description="Normalized or Indian shorthand such as '1-0-1', 'OD', 'BD', 'TDS', 'HS', 'SOS'"
    )
    meal_timing: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0),
        description="AC (before food), PC (after food), empty stomach, etc.",
    )
    duration_days: ExtractedField[int] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    route: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value="oral", raw_text=None, status=FieldStatus.EXTRACTED, confidence=0.9)
    )

    @property
    def needs_review(self) -> bool:
        return any(
            f.needs_review
            for f in (
                self.brand_or_drug_name,
                self.strength,
                self.dosage_form,
                self.frequency_pattern,
                self.duration_days,
            )
        )


class PrescriptionExtraction(BaseModel):
    provenance: DocumentProvenanceMeta
    patient_name: ExtractedField[str]
    visit_date: ExtractedField[date]
    hospital_or_clinic: ExtractedField[str]
    doctor_name: ExtractedField[str]
    doctor_specialty: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    chief_complaints: list[ExtractedField[str]] = Field(default_factory=list)
    diagnoses: list[ExtractedField[str]] = Field(default_factory=list)
    medications: list[ExtractedMedicationItem] = Field(default_factory=list)
    vitals_noted: dict[str, ExtractedField[str]] = Field(default_factory=dict)
    follow_up_advice: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def requires_human_review(self) -> bool:
        core_fields = [self.patient_name, self.visit_date, self.hospital_or_clinic, self.doctor_name]
        if any(f.needs_review for f in core_fields):
            return True
        if any(f.needs_review for f in self.diagnoses):
            return True
        return any(m.needs_review for m in self.medications)


# =============================================================================
# 2. Laboratory Report PDF Extraction Contract (with Physiological Sanity Checks)
# =============================================================================
class ExtractedLabAnalyte(BaseModel):
    test_name: ExtractedField[str]
    loinc_key: str | None = Field(default=None, description="Key in LOINC_REGISTRY if mapped")
    value_numeric: ExtractedField[float]
    unit: ExtractedField[str]
    reference_range_text: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    abnormal_flag: Literal["L", "H", "LL", "HH", "N"] | None = None
    sanity_warnings: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def run_clinical_sanity_checks(self) -> ExtractedLabAnalyte:
        if self.loinc_key and self.loinc_key in LOINC_REGISTRY and self.value_numeric.value is not None:
            spec = LOINC_REGISTRY[self.loinc_key]
            val = self.value_numeric.value
            if spec.plausible_min is not None and val < spec.plausible_min:
                self.sanity_warnings.append(
                    f"Implausibly low {spec.key}: {val} (expected >= {spec.plausible_min} {spec.ucum_unit})"
                )
            if spec.plausible_max is not None and val > spec.plausible_max:
                self.sanity_warnings.append(
                    f"Implausibly high {spec.key}: {val} (expected <= {spec.plausible_max} {spec.ucum_unit})"
                )
            if self.unit.value and self.unit.value.strip().lower() != spec.ucum_unit.lower():
                self.sanity_warnings.append(
                    f"Unit mismatch for {spec.key}: extracted '{self.unit.value}', expected UCUM '{spec.ucum_unit}'"
                )
        return self

    @property
    def needs_review(self) -> bool:
        return (
            bool(self.sanity_warnings)
            or self.test_name.needs_review
            or self.value_numeric.needs_review
            or self.unit.needs_review
        )


class LabReportExtraction(BaseModel):
    provenance: DocumentProvenanceMeta
    patient_name: ExtractedField[str]
    lab_name: ExtractedField[str]
    report_date: ExtractedField[date]
    sample_collected_date: ExtractedField[date] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    analytes: list[ExtractedLabAnalyte] = Field(default_factory=list)
    clinical_impression: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def requires_human_review(self) -> bool:
        if any(f.needs_review for f in (self.patient_name, self.lab_name, self.report_date)):
            return True
        return any(a.needs_review for a in self.analytes)


# =============================================================================
# 3. Pharmacy Receipt & Medicine Pack Extraction Contracts (§4.6 & §4.7)
# =============================================================================
class ExtractedReceiptLineItem(BaseModel):
    printed_product_name: ExtractedField[str]
    manufacturer: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    strength_text: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    dosage_form: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    pack_size_text: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    quantity: ExtractedField[float]


class PharmacyReceiptExtraction(BaseModel):
    """Structured pharmacy receipt — NEVER auto-populates active meds or diagnoses."""

    provenance: DocumentProvenanceMeta
    pharmacy_name: ExtractedField[str]
    receipt_ref: ExtractedField[str]
    purchased_at: ExtractedField[datetime]
    items: list[ExtractedReceiptLineItem] = Field(min_length=1)
    bought_for_patient_confirmed: bool = False
    use_confirmed: Literal[False] = False  # Receipts alone can never assert confirmed clinical intake

    @computed_field  # type: ignore[prop-decorator]
    @property
    def requires_human_review(self) -> bool:
        if not self.bought_for_patient_confirmed:
            return True
        if any(f.needs_review for f in (self.pharmacy_name, self.receipt_ref, self.purchased_at)):
            return True
        return any(item.printed_product_name.needs_review for item in self.items)


class MedicinePackExtraction(BaseModel):
    """Structured extraction from a medicine blister strip, box, or syrup bottle label."""

    provenance: DocumentProvenanceMeta
    barcode_gtin: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )
    brand_name: ExtractedField[str]
    manufacturer: ExtractedField[str]
    dosage_form: ExtractedField[str]
    pack_volume_or_count: ExtractedField[str]
    composition_lines: list[ExtractedField[str]] = Field(
        description="Raw active ingredient + concentration lines printed on pack (e.g. 'Each 5 mL contains ...')"
    )
    excipients_text: ExtractedField[str] = Field(
        default_factory=lambda: ExtractedField(value=None, status=FieldStatus.MISSING, confidence=1.0)
    )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def requires_human_review(self) -> bool:
        if any(f.needs_review for f in (self.brand_name, self.dosage_form)):
            return True
        return not self.composition_lines or any(c.needs_review for c in self.composition_lines)
