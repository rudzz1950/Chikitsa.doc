"""Unit & clinical safety invariant tests for Module U1 (Medical Data Understanding)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fhir.resources.R4B.bundle import Bundle
from pydantic import ValidationError

from medai.u1_data.extraction_schemas import (
    ExtractedField,
    ExtractedLabAnalyte,
    FieldStatus,
    LabReportExtraction,
    MedicinePackExtraction,
    PharmacyReceiptExtraction,
    PrescriptionExtraction,
)
from medai.u1_data.golden_dataset import (
    SHARED_FAMILY_PHONE,
    build_golden_dry_cough_case,
    build_product_catalog_seed,
)
from medai.u1_data.indian_fixtures import generate_all_indian_fixtures
from medai.u1_data.medication_events import PurchaseRecord
from medai.u1_data.terminology import (
    SYSTEM_ICD10,
    SYSTEM_SNOMED,
    condition_codeable_concept,
    is_ace_inhibitor,
    is_snomed_subsumed_by,
)


def test_dual_coded_condition_preserves_snomed_icd10_and_clinician_text() -> None:
    cc = condition_codeable_concept("type_2_diabetes", original_text="Sugar (T2DM)")
    systems = {c.system: c.code for c in (cc.coding or [])}
    assert systems[SYSTEM_SNOMED] == "44054006"
    assert systems[SYSTEM_ICD10] == "E11.9"
    assert cc.text == "Sugar (T2DM)"
    assert is_snomed_subsumed_by("44054006", "73211009")  # IS-A Diabetes mellitus
    assert is_ace_inhibitor("C09AA02")
    assert not is_ace_inhibitor("A10BA02")


def test_purchase_record_cannot_silently_link_to_medication_statement() -> None:
    """Safety invariant (context.md §4.6 / SAFE-1): Receipt alone never implies confirmed use."""
    with pytest.raises(ValidationError, match="unconfirmed PurchaseRecord"):
        PurchaseRecord(
            purchase_id="PUR-BAD-1",
            patient_id="PAT-IN-001",
            bought_for_patient_id="PAT-IN-001",
            purchased_at=datetime(2026, 3, 4, tzinfo=timezone.utc),
            printed_product_name="Example Cough Syrup",
            use_confirmed=False,
            fhir_statement_id="MEDSTMT-SHOULD-FAIL",
        )

    valid_unconfirmed = PurchaseRecord(
        purchase_id="PUR-OK-1",
        patient_id="PAT-IN-001",
        bought_for_patient_id="PAT-IN-001",
        purchased_at=datetime(2026, 3, 4, tzinfo=timezone.utc),
        printed_product_name="Example Cough Syrup",
        use_confirmed=False,
    )
    summary = valid_unconfirmed.clinician_timeline_summary()
    assert "Reason unknown" in summary
    assert "Use unconfirmed" in summary


def test_product_formulation_separates_concentration_from_pack_volume() -> None:
    catalog = {p.catalog_id: p for p in build_product_catalog_seed()}
    syrup = catalog["CAT-IN-EXAMPLE-SYRUP"]
    assert syrup.pack_size is not None
    assert syrup.pack_size.value == 100
    assert syrup.pack_size.unit == "mL"
    label = syrup.concise_label()
    assert "10 mg/5 mL" in label
    assert "2 mg/5 mL" in label
    assert "100 mL" in label


def test_extracted_field_rejects_inconsistent_status_and_triggers_sanity_checks() -> None:
    with pytest.raises(ValidationError):
        ExtractedField[str](value="should_be_none", status=FieldStatus.MISSING)

    # Implausible HbA1c OCR error (78% instead of 7.8%) must trigger clinical sanity warning
    bad_analyte = ExtractedLabAnalyte(
        test_name=ExtractedField(value="HbA1c"),
        loinc_key="hba1c",
        value_numeric=ExtractedField(value=78.0, raw_text="78.0"),
        unit=ExtractedField(value="%"),
    )
    assert bad_analyte.sanity_warnings
    assert bad_analyte.needs_review is True

    # Unit mismatch (mmol/L instead of mg/dL for serum creatinine) must trigger sanity warning
    unit_mismatch = ExtractedLabAnalyte(
        test_name=ExtractedField(value="Serum Creatinine"),
        loinc_key="serum_creatinine",
        value_numeric=ExtractedField(value=1.3),
        unit=ExtractedField(value="mmol/L"),
    )
    assert any("Unit mismatch" in w for w in unit_mismatch.sanity_warnings)
    assert unit_mismatch.needs_review is True


def test_indian_fixtures_generate_valid_files_and_pydantic_contracts(tmp_path: Path) -> None:
    res = generate_all_indian_fixtures(tmp_path)

    rx_pdf = Path(res["opd_prescription"]["pdf"])
    rx_json = Path(res["opd_prescription"]["expected_json"])
    assert rx_pdf.exists() and rx_pdf.stat().st_size > 1000
    rx = PrescriptionExtraction.model_validate_json(rx_json.read_text(encoding="utf-8"))
    assert rx.requires_human_review is False
    assert len(rx.medications) == 3

    lab_pdf = Path(res["lab_report"]["pdf"])
    lab_json = Path(res["lab_report"]["expected_json"])
    assert lab_pdf.exists() and lab_pdf.stat().st_size > 1000
    lab = LabReportExtraction.model_validate_json(lab_json.read_text(encoding="utf-8"))
    assert lab.requires_human_review is False
    assert len(lab.analytes) == 6

    rcpt_json = Path(res["pharmacy_and_packs"]["receipt_expected_json"])
    rcpt = PharmacyReceiptExtraction.model_validate_json(rcpt_json.read_text(encoding="utf-8"))
    assert rcpt.use_confirmed is False
    assert rcpt.requires_human_review is True  # Unconfirmed patient assignment requires review

    pack_json = Path(res["pharmacy_and_packs"]["pack_expected_json"])
    pack = MedicinePackExtraction.model_validate_json(pack_json.read_text(encoding="utf-8"))
    assert pack.requires_human_review is False

    # SAFE-2: Ambiguous Glycomet-GP prescription MUST require human review
    amb_json = Path(res["pharmacy_and_packs"]["ambiguous_expected_json"])
    amb = PrescriptionExtraction.model_validate_json(amb_json.read_text(encoding="utf-8"))
    assert amb.requires_human_review is True
    assert amb.medications[0].strength.status == FieldStatus.ILLEGIBLE


def test_golden_dry_cough_and_distractor_fhir_bundles_validate(tmp_path: Path) -> None:
    summary = build_golden_dry_cough_case(tmp_path)
    assert summary["pat_in_001_resource_count"] >= 20
    assert summary["pat_in_002_resource_count"] >= 5

    # Validate strict HL7 FHIR R4 round-trip deserialization via fhir.resources.R4B
    b1 = Bundle.model_validate_json(Path(summary["files"]["pat_in_001_bundle"]).read_text(encoding="utf-8"))
    b2 = Bundle.model_validate_json(Path(summary["files"]["pat_in_002_bundle"]).read_text(encoding="utf-8"))
    assert b1.type == "transaction"
    assert b2.type == "transaction"

    # Confirm both patients share phone in contact_links (SAFE-3 setup) without merging FHIR IDs
    contacts = json.loads(Path(summary["files"]["contact_links"]).read_text(encoding="utf-8"))
    assert len(contacts) == 2
    assert {c["patient_id"] for c in contacts} == {"PAT-IN-001", "PAT-IN-002"}
    assert all(c["contact_value"] == SHARED_FAMILY_PHONE for c in contacts)

    # Confirm receipt purchases remain unconfirmed and separate from FHIR MedicationStatements
    purchases = json.loads(Path(summary["files"]["purchase_log"]).read_text(encoding="utf-8"))
    assert all(p["use_confirmed"] is False and p["fhir_statement_id"] is None for p in purchases)
