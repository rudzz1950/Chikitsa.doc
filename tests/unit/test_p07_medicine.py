"""Unit & safety tests for Phase 07 — Medicine Intelligence."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from medai.p07_medicine.interactions import (
    ActiveMedicationEntry,
    check_reviewed_interactions,
    detect_duplicate_ingredients,
)
from medai.p07_medicine.pharmacy_service import (
    MedicationUseLog,
    PharmacyIntelligenceService,
    ReceiptImportRequest,
    ReceiptItemCreate,
    create_pharmacy_router,
)
from medai.p07_medicine.resolver import (
    ProductLookupQuery,
    VersionedProductCatalog,
    parse_concentration_and_pack,
)
from medai.p07_medicine.sources import PhiLeakageError, sanitize_public_drug_query
from medai.u1_data.medication_events import (
    ActiveIngredientSpec,
    ProductFormulation,
    ProductProvenance,
    QuantityMeasure,
)


def test_zero_phi_outbound_sanitizer_blocks_patient_and_symptom_data() -> None:
    assert sanitize_public_drug_query("  Enalapril 5mg  ") == "Enalapril 5mg"

    for bad_query in [
        "Enalapril for PAT-IN-001",
        "Cough syrup patient +91-9876543210",
        "Metformin aarav@example.in",
        "Syrup for persistent dry cough",
        "ABHA 12-3456-7890-1234 Envas",
    ]:
        with pytest.raises(PhiLeakageError):
            sanitize_public_drug_query(bad_query)


def test_equivalent_brands_resolve_to_shared_ingredients_and_ambiguous_stays_unresolved() -> None:
    catalog = VersionedProductCatalog()

    # Two equivalent Indian Enalapril brands -> shared RxCUI 3827 & ATC C09AA02
    r1 = catalog.resolve(ProductLookupQuery(raw_name="Envas 5"))
    r2 = catalog.resolve(ProductLookupQuery(raw_name="Enam 5"))
    assert r1.status == "resolved" and r2.status == "resolved"
    assert r1.matched_record is not None and r2.matched_record is not None
    assert r1.matched_record.formulation.active_ingredients[0].rxcui == "3827"
    assert r2.matched_record.formulation.active_ingredients[0].rxcui == "3827"
    assert r1.matched_record.formulation.active_ingredients[0].atc_code == "C09AA02"

    # Barcode GTIN resolution separates concentration from bottle volume
    rb = catalog.resolve(ProductLookupQuery(raw_name="Unknown", barcode_gtin="8901234567890"))
    assert rb.status == "resolved" and rb.match_method == "barcode_gtin"
    assert rb.matched_record is not None
    assert rb.matched_record.formulation.pack_size == QuantityMeasure(value=100, unit="mL")
    assert rb.matched_record.formulation.active_ingredients[0].display_strength() == "10 mg/5 mL"

    # Ambiguous bare "Glycomet-GP" (matches GP 1 and GP 2) MUST stay unresolved for human review
    amb = catalog.resolve(ProductLookupQuery(raw_name="Glycomet-GP"))
    assert amb.status == "ambiguous"
    assert amb.matched_record is None
    assert amb.requires_human_review is True
    assert len(amb.candidates) == 2


def test_formulation_parser_and_immutable_historical_versioning() -> None:
    ings, pack = parse_concentration_and_pack(
        "Dextromethorphan 10 mg/5 mL + Chlorpheniramine 2 mg/5 mL",
        pack_text="100 mL bottle",
    )
    assert len(ings) == 2
    assert ings[0] == ("Dextromethorphan", 10.0, "mg", 5.0, "mL")
    assert pack == QuantityMeasure(value=100.0, unit="mL")

    catalog = VersionedProductCatalog()
    v1 = catalog.get_version("CAT-IN-EXAMPLE-SYRUP", version=1)
    assert v1 is not None and v1.formulation.provenance.label_revision == "2026-01"

    # Add reformulated v2 — historical v1 MUST remain untouched
    v2_form = ProductFormulation(
        catalog_id="CAT-IN-EXAMPLE-SYRUP",
        brand_name="Example Cough Syrup",
        manufacturer="Example Pharma India Pvt. Ltd.",
        dosage_form="oral_syrup",
        pack_size=QuantityMeasure(value=100, unit="mL"),
        active_ingredients=[
            ActiveIngredientSpec(
                inn="Dextromethorphan",
                rxcui="3289",
                atc_code="R05DA09",
                numerator=QuantityMeasure(value=15, unit="mg"),
                denominator=QuantityMeasure(value=5, unit="mL"),
            )
        ],
        provenance=ProductProvenance(
            source_name="Updated Label",
            label_revision="2026-12",
            retrieved_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        ),
    )
    v2 = catalog.add_product_version(v2_form)
    assert v2.version == 2
    assert catalog.get_version("CAT-IN-EXAMPLE-SYRUP", version=1).formulation.active_ingredients[0].numerator.value == 10.0  # type: ignore[union-attr]
    assert catalog.get_version("CAT-IN-EXAMPLE-SYRUP", version=2).formulation.active_ingredients[0].numerator.value == 15.0  # type: ignore[union-attr]


def test_pharmacy_receipt_api_idempotency_consent_revocation_and_duplicate_tiers() -> None:
    svc = PharmacyIntelligenceService()
    app = FastAPI()
    app.include_router(create_pharmacy_router(svc))
    client = TestClient(app)

    # 1. Pharmacy import requires active grant when require_pharmacy_grant=True
    receipt_payload = {
        "pharmacy_id": "PHARM-MEDPLUS-01",
        "pharmacy_name": "MedPlus Pharmacy",
        "receipt_ref": "MP-2026-991",
        "purchased_at": "2026-03-04T19:15:00+05:30",
        "require_pharmacy_grant": True,
        "items": [
            {
                "bought_for_patient_id": "PAT-IN-001",
                "printed_product_name": "Combiflam",
                "quantity": 1,
            },
            {
                "bought_for_patient_id": "PAT-IN-001",
                "printed_product_name": "Glycomet-GP",
                "quantity": 1,
            },
        ],
    }
    assert client.post("/v1/patients/PAT-IN-001/purchases", json=receipt_payload).status_code == 403

    # Grant pharmacy access -> succeeds with Idempotency-Key deduplication
    svc.grant_pharmacy_import("PAT-IN-001", "PHARM-MEDPLUS-01")
    r1 = client.post(
        "/v1/patients/PAT-IN-001/purchases",
        json=receipt_payload,
        headers={"Idempotency-Key": "idem-rcpt-001"},
    )
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["idempotency_replayed"] is False
    assert body1["items"][0]["purchase"]["use_confirmed"] is False
    assert "Use unconfirmed" in body1["items"][0]["timeline_summary"]
    assert body1["items"][1]["resolution"]["status"] == "ambiguous"
    assert body1["items"][1]["purchase"]["catalog_id"] is None

    # Replay same Idempotency-Key -> no duplicate purchase rows created
    r2 = client.post(
        "/v1/patients/PAT-IN-001/purchases",
        json=receipt_payload,
        headers={"Idempotency-Key": "idem-rcpt-001"},
    )
    assert r2.status_code == 200 and r2.json()["idempotency_replayed"] is True
    assert len(svc.purchases_by_patient["PAT-IN-001"]) == 2

    # Revoke pharmacy grant -> next import fails immediately with 403
    svc.revoke_pharmacy_import("PAT-IN-001", "PHARM-MEDPLUS-01")
    receipt_payload["receipt_ref"] = "MP-2026-992"
    r3 = client.post(
        "/v1/patients/PAT-IN-001/purchases",
        json=receipt_payload,
        headers={"Idempotency-Key": "idem-rcpt-002"},
    )
    assert r3.status_code == 403

    # 2. Record confirmed active Envas 5 + Dolo-650 -> Combiflam purchase triggers ADVISORY overlap (NOT confirmed concurrent)
    svc.record_medication_use(
        MedicationUseLog(
            patient_id="PAT-IN-001",
            source_type="prescription",
            source_id="MEDREQ-P1-ENVAS",
            medication_name="Envas 5",
            catalog_id="CAT-IN-ENVAS-5",
            status="active",
            started_at=datetime(2026, 1, 13, tzinfo=timezone.utc),
            adherence_pct=95,
            treatment_response="effective",
        )
    )
    svc.record_medication_use(
        MedicationUseLog(
            patient_id="PAT-IN-001",
            source_type="prescription",
            source_id="MEDREQ-P1-DOLO",
            medication_name="Dolo-650",
            catalog_id="CAT-IN-DOLO-650",
            status="active",
            started_at=datetime(2026, 1, 12, tzinfo=timezone.utc),
        )
    )
    dups, inter = svc.evaluate_patient_medication_safety(
        "PAT-IN-001",
        active_conditions_icd10=["I10", "E11.9"],
        allergies=["Penicillin"],
        reported_symptoms=["persistent dry cough"],
    )
    assert len(dups) == 1
    assert dups[0].severity == "advisory_purchase_overlap"
    assert dups[0].confirmed_concurrent_use is False
    assert dups[0].ingredient_inn == "Paracetamol"
    assert any(f.interaction_type == "drug_symptom_adr" for f in inter)

    # 3. Adding a second CONFIRMED active Paracetamol brand (Calpol 650) triggers CRITICAL concurrent duplicate
    alerts = detect_duplicate_ingredients(
        svc.catalog,
        [
            ActiveMedicationEntry(statement_id="S1", brand_or_name="Dolo-650", catalog_id="CAT-IN-DOLO-650"),
            ActiveMedicationEntry(statement_id="S2", brand_or_name="Calpol 650", catalog_id="CAT-IN-CALPOL-650"),
        ],
    )
    assert len(alerts) == 1
    assert alerts[0].severity == "critical_concurrent"
    assert alerts[0].confirmed_concurrent_use is True

    # 4. Reviewed interaction check: ACE-i + NSAID + CKD
    findings = check_reviewed_interactions(
        svc.catalog,
        [
            ActiveMedicationEntry(statement_id="S1", brand_or_name="Envas 5", catalog_id="CAT-IN-ENVAS-5"),
            ActiveMedicationEntry(statement_id="S2", brand_or_name="Combiflam", catalog_id="CAT-IN-COMBIFLAM"),
        ],
        active_conditions_icd10=["N18.3"],
    )
    types = {f.interaction_type for f in findings}
    assert {"drug_drug", "drug_condition"}.issubset(types)


def test_unauthorized_recipient_in_receipt_rejected() -> None:
    svc = PharmacyIntelligenceService()
    with pytest.raises(PermissionError, match="not authorized"):
        svc.ingest_receipt(
            patient_id="PAT-IN-001",
            authorized_recipient_ids={"PAT-IN-001"},
            req=ReceiptImportRequest(
                pharmacy_id="PHARM-1",
                pharmacy_name="Local Pharmacy",
                receipt_ref="R-001",
                purchased_at=datetime(2026, 3, 4, tzinfo=timezone.utc),
                items=[ReceiptItemCreate(bought_for_patient_id="PAT-IN-002", printed_product_name="Dolo-650")],
            ),
        )
