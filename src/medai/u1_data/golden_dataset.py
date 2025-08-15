"""Golden Acceptance Dataset Builder ("Dry Cough" Case + Shared-Phone Distractor).

Produces valid HL7 FHIR R4 transaction Bundles + separate PurchaseRecords + PatientContactLinks
+ ProductFormulations + WearableDailySummaries + clinical narrative notes so Modules U1–U6
all test against the same clinically realistic acceptance benchmark from context.md.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from medai.u1_data.fhir_builders import (
    build_allergy_intolerance,
    build_condition,
    build_diagnostic_report,
    build_document_reference,
    build_encounter,
    build_medication_dispense,
    build_medication_request,
    build_medication_statement,
    build_observation,
    build_organization,
    build_patient,
    build_practitioner,
    build_provenance,
    build_transaction_bundle,
)
from medai.u1_data.medication_events import (
    ActiveIngredientSpec,
    PatientContactLink,
    ProductFormulation,
    ProductProvenance,
    PurchaseRecord,
    QuantityMeasure,
    WearableDailySummary,
)

SHARED_FAMILY_PHONE = "+91-9876543210"


def build_product_catalog_seed() -> list[ProductFormulation]:
    """Seed versioned Indian product formulations (keeping concentration separate from pack size)."""
    now = datetime(2026, 3, 5, 0, 0, tzinfo=timezone.utc)
    return [
        ProductFormulation(
            catalog_id="CAT-IN-ENVAS-5",
            brand_name="Envas 5",
            manufacturer="Cadila Pharmaceuticals",
            dosage_form="tablet",
            route="oral",
            release_mechanism="immediate",
            pack_size=QuantityMeasure(value=15, unit="tablet"),
            active_ingredients=[
                ActiveIngredientSpec(
                    inn="Enalapril",
                    rxcui="3827",
                    atc_code="C09AA02",
                    numerator=QuantityMeasure(value=5, unit="mg"),
                    denominator=QuantityMeasure(value=1, unit="tablet"),
                )
            ],
            excipients=["lactose monohydrate", "maize starch", "magnesium stearate"],
            provenance=ProductProvenance(
                source_name="CDSCO / RxNorm Seed",
                source_url="https://rxnav.nlm.nih.gov/REST/rxcui/3827/properties.json",
                label_revision="2025-10",
                retrieved_at=now,
            ),
        ),
        ProductFormulation(
            catalog_id="CAT-IN-GLYCOMET-GP1",
            brand_name="Glycomet-GP 1",
            manufacturer="USV Pvt Ltd",
            dosage_form="tablet",
            route="oral",
            release_mechanism="sustained_release",
            pack_size=QuantityMeasure(value=15, unit="tablet"),
            active_ingredients=[
                ActiveIngredientSpec(
                    inn="Glimepiride",
                    rxcui="25789",
                    atc_code="A10BB12",
                    numerator=QuantityMeasure(value=1, unit="mg"),
                    denominator=QuantityMeasure(value=1, unit="tablet"),
                ),
                ActiveIngredientSpec(
                    inn="Metformin",
                    rxcui="6809",
                    atc_code="A10BA02",
                    numerator=QuantityMeasure(value=500, unit="mg"),
                    denominator=QuantityMeasure(value=1, unit="tablet"),
                ),
            ],
            excipients=["microcrystalline cellulose", "hypromellose"],
            provenance=ProductProvenance(
                source_name="CDSCO / RxNorm Seed",
                source_url="https://rxnav.nlm.nih.gov/REST/rxcui/6809/properties.json",
                label_revision="2025-09",
                retrieved_at=now,
            ),
        ),
        ProductFormulation(
            catalog_id="CAT-IN-DOLO-650",
            brand_name="Dolo-650",
            manufacturer="Micro Labs Ltd",
            dosage_form="tablet",
            route="oral",
            release_mechanism="immediate",
            pack_size=QuantityMeasure(value=15, unit="tablet"),
            active_ingredients=[
                ActiveIngredientSpec(
                    inn="Paracetamol",
                    rxcui="161",
                    atc_code="N02BE01",
                    numerator=QuantityMeasure(value=650, unit="mg"),
                    denominator=QuantityMeasure(value=1, unit="tablet"),
                )
            ],
            excipients=["povidone", "starch"],
            provenance=ProductProvenance(
                source_name="CDSCO / RxNorm Seed",
                source_url="https://rxnav.nlm.nih.gov/REST/rxcui/161/properties.json",
                label_revision="2025-08",
                retrieved_at=now,
            ),
        ),
        ProductFormulation(
            catalog_id="CAT-IN-COMBIFLAM",
            brand_name="Combiflam",
            manufacturer="Sanofi India",
            dosage_form="tablet",
            route="oral",
            release_mechanism="immediate",
            pack_size=QuantityMeasure(value=20, unit="tablet"),
            active_ingredients=[
                ActiveIngredientSpec(
                    inn="Ibuprofen",
                    rxcui="5640",
                    atc_code="M01AE01",
                    numerator=QuantityMeasure(value=400, unit="mg"),
                    denominator=QuantityMeasure(value=1, unit="tablet"),
                ),
                ActiveIngredientSpec(
                    inn="Paracetamol",
                    rxcui="161",
                    atc_code="N02BE01",
                    numerator=QuantityMeasure(value=325, unit="mg"),
                    denominator=QuantityMeasure(value=1, unit="tablet"),
                ),
            ],
            excipients=["croscarmellose sodium", "magnesium stearate"],
            provenance=ProductProvenance(
                source_name="CDSCO / RxNorm Seed",
                source_url="https://rxnav.nlm.nih.gov/REST/rxcui/5640/properties.json",
                label_revision="2025-08",
                retrieved_at=now,
            ),
        ),
        ProductFormulation(
            catalog_id="CAT-IN-EXAMPLE-SYRUP",
            brand_name="Example Cough Syrup",
            manufacturer="Example Pharma India Pvt. Ltd.",
            dosage_form="oral_syrup",
            route="oral",
            release_mechanism="immediate",
            pack_size=QuantityMeasure(value=100, unit="mL"),
            active_ingredients=[
                ActiveIngredientSpec(
                    inn="Dextromethorphan",
                    rxcui="3289",
                    atc_code="R05DA09",
                    numerator=QuantityMeasure(value=10, unit="mg"),
                    denominator=QuantityMeasure(value=5, unit="mL"),
                ),
                ActiveIngredientSpec(
                    inn="Chlorpheniramine",
                    rxcui="2400",
                    atc_code="R06AB04",
                    numerator=QuantityMeasure(value=2, unit="mg"),
                    denominator=QuantityMeasure(value=5, unit="mL"),
                ),
            ],
            excipients=["sucrose", "sodium benzoate", "menthol"],
            provenance=ProductProvenance(
                source_name="Manufacturer Package Label (Fictional Fixture)",
                source_url="https://medai.local/catalog/CAT-IN-EXAMPLE-SYRUP",
                label_revision="2026-01",
                retrieved_at=now,
            ),
        ),
    ]


def build_golden_dry_cough_case(output_dir: Path) -> dict[str, Any]:
    """Generate the complete Golden 'Dry Cough' patient (PAT-IN-001) + Distractor (PAT-IN-002)."""
    output_dir.mkdir(parents=True, exist_ok=True)

    # =========================================================================
    # Shared Organizations & Practitioners
    # =========================================================================
    org_gastro = build_organization("ORG-CITY-GASTRO", "City Gastro & Liver Clinic", "Bengaluru")
    org_metro = build_organization("ORG-METRO-DIAG", "Metro PathLabs & Diagnostics", "Bengaluru")
    org_apollo = build_organization("ORG-APOLLO-BLR", "Apollo Hospitals Bannerghatta", "Bengaluru")
    org_pulmo = build_organization("ORG-ST-MARTHA", "St. Martha Pulmonology Centre", "Bengaluru")

    doc_sharma = build_practitioner("PRAC-SHARMA", "Rajesh", "Sharma")
    doc_nair = build_practitioner("PRAC-NAIR", "Meera", "Nair")
    doc_rao = build_practitioner("PRAC-RAO", "Suresh", "Rao")

    # =========================================================================
    # PAT-IN-001: Aarav Mehta (Golden Dry Cough Acceptance Patient)
    # =========================================================================
    p1 = build_patient(
        patient_id="PAT-IN-001",
        given_name="Aarav",
        family_name="Mehta",
        gender="male",
        birth_date="1972-04-18",
        phone=SHARED_FAMILY_PHONE,
        email="aarav.mehta@example.in",
        abha_id="12-3456-7890-1234",
    )

    enc_gerd = build_encounter(
        "ENC-GASTRO-2024-06", "PAT-IN-001", "ORG-CITY-GASTRO", "PRAC-NAIR",
        "2024-06-14T10:00:00+05:30", reason_text="Post-prandial acid reflux and nocturnal throat irritation",
    )
    enc_cxr = build_encounter(
        "ENC-METRO-2025-08", "PAT-IN-001", "ORG-METRO-DIAG", None,
        "2025-08-20T09:15:00+05:30", reason_text="Annual executive health checkup & baseline Chest X-ray",
    )
    enc_apollo = build_encounter(
        "ENC-APOLLO-2026-01", "PAT-IN-001", "ORG-APOLLO-BLR", "PRAC-SHARMA",
        "2026-01-12T10:30:00+05:30", reason_text="Elevated home blood pressure and diabetes review",
    )

    cond_t2dm = build_condition(
        "COND-P1-T2DM", "PAT-IN-001", "type_2_diabetes", "active", "2020-05-10",
        original_text="Type 2 Diabetes Mellitus (Sugar)",
    )
    cond_gerd = build_condition(
        "COND-P1-GERD", "PAT-IN-001", "gerd", "resolved", "2024-06-14",
        encounter_id="ENC-GASTRO-2024-06", abatement_date="2024-09-01",
        original_text="Gastroesophageal reflux disease (GERD)",
    )
    cond_htn = build_condition(
        "COND-P1-HTN", "PAT-IN-001", "essential_hypertension", "active", "2026-01-12",
        encounter_id="ENC-APOLLO-2026-01",
        original_text="Essential Hypertension",
    )

    # Stopped medication WITH statusReason (Pan-D for GERD)
    med_stmt_pand = build_medication_statement(
        "MEDSTMT-P1-PAND", "PAT-IN-001", ["pantoprazole", "domperidone"],
        "Cap. Pan-D (Pantoprazole 40mg + Domperidone 30mg SR)", "1-0-0 AC before breakfast",
        start_date="2024-06-14", end_date="2024-08-15", status="completed",
        stop_reason="GERD symptoms fully resolved after 8-week course",
        reason_condition_id="COND-P1-GERD",
    )

    # Prescribed + Dispensed + Confirmed Active Envas 5mg (Enalapril — ACE inhibitor!)
    med_req_envas = build_medication_request(
        "MEDREQ-P1-ENVAS", "PAT-IN-001", ["enalapril"],
        "Tab. Envas 5 mg (Enalapril)", "1 tablet once daily in the morning (1-0-0 OD)",
        authored_on="2026-01-12", encounter_id="ENC-APOLLO-2026-01",
        practitioner_id="PRAC-SHARMA", reason_condition_id="COND-P1-HTN",
    )
    med_disp_envas = build_medication_dispense(
        "MEDDISP-P1-ENVAS", "PAT-IN-001", ["enalapril"],
        "Tab. Envas 5 mg (Enalapril)", "2026-01-12T12:10:00+05:30",
        60.0, "tablet", authorizing_request_id="MEDREQ-P1-ENVAS",
    )
    med_stmt_envas = build_medication_statement(
        "MEDSTMT-P1-ENVAS", "PAT-IN-001", ["enalapril"],
        "Tab. Envas 5 mg (Enalapril)", "1 tablet once daily in the morning",
        start_date="2026-01-13", status="active",
        reason_condition_id="COND-P1-HTN", derived_from_request_id="MEDREQ-P1-ENVAS",
    )

    # Confirmed Active Glycomet-GP 1 & PRN Dolo-650
    med_stmt_glycomet = build_medication_statement(
        "MEDSTMT-P1-GLYCOMET", "PAT-IN-001", ["glimepiride", "metformin"],
        "Tab. Glycomet-GP 1 (Glimepiride 1mg + Metformin 500mg SR)", "1-0-0 AC before breakfast",
        start_date="2023-03-01", status="active", reason_condition_id="COND-P1-T2DM",
    )
    med_stmt_dolo = build_medication_statement(
        "MEDSTMT-P1-DOLO", "PAT-IN-001", ["paracetamol"],
        "Tab. Dolo-650 (Paracetamol 650mg)", "SOS for headache/fever (max 3/day)",
        start_date="2026-01-12", status="active",
    )

    allergy_penicillin = build_allergy_intolerance(
        "ALLERGY-P1-PENICILLIN", "PAT-IN-001", "Penicillin / Amoxicillin",
        "Generalized urticarial skin rash", severity="moderate", criticality="high",
        recorded_date="2018-09-10",
    )

    # Longitudinal Lab Observations (Creatinine rising 0.9 -> 1.1 -> 1.3; HbA1c rising 6.9 -> 7.4 -> 7.8)
    obs_labs = [
        build_observation("OBS-P1-CREAT-2024", "PAT-IN-001", "serum_creatinine", 0.9, "2024-06-15T08:00:00+05:30"),
        build_observation("OBS-P1-CREAT-2025A", "PAT-IN-001", "serum_creatinine", 1.1, "2025-03-10T08:00:00+05:30"),
        build_observation("OBS-P1-CREAT-2025B", "PAT-IN-001", "serum_creatinine", 1.3, "2025-11-02T07:45:00+05:30"),
        build_observation("OBS-P1-HBA1C-2024", "PAT-IN-001", "hba1c", 6.9, "2024-06-15T08:00:00+05:30"),
        build_observation("OBS-P1-HBA1C-2025A", "PAT-IN-001", "hba1c", 7.4, "2025-03-10T08:00:00+05:30"),
        build_observation("OBS-P1-HBA1C-2025B", "PAT-IN-001", "hba1c", 7.8, "2025-11-02T07:45:00+05:30"),
        build_observation("OBS-P1-EGFR-2025B", "PAT-IN-001", "egfr", 61.0, "2025-11-02T07:45:00+05:30"),
        build_observation("OBS-P1-SBP-2026", "PAT-IN-001", "systolic_bp", 152.0, "2026-01-12T10:30:00+05:30", encounter_id="ENC-APOLLO-2026-01"),
        build_observation("OBS-P1-DBP-2026", "PAT-IN-001", "diastolic_bp", 94.0, "2026-01-12T10:30:00+05:30", encounter_id="ENC-APOLLO-2026-01"),
        # Aggregated wearable anomaly observations (daily summaries only!)
        build_observation(
            "OBS-P1-WEAR-HR-20260304", "PAT-IN-001", "heart_rate", 86.0, "2026-03-04T06:00:00+05:30",
            note_text="Wearable daily resting HR +12 bpm above 30-day baseline (74 bpm) over past 4 nights",
        ),
        build_observation(
            "OBS-P1-WEAR-SPO2-20260304", "PAT-IN-001", "spo2", 93.0, "2026-03-04T03:30:00+05:30",
            note_text="Wearable nocturnal minimum SpO2 dip (98% baseline -> 93% over past 4 nights)",
        ),
    ]

    diag_cxr = build_diagnostic_report(
        "DIAG-P1-CXR-2025-08", "PAT-IN-001", "Chest X-Ray PA View",
        "2025-08-20T11:00:00+05:30",
        conclusion="Normal cardiothoracic ratio. Bilateral lung fields clear. No consolidation, pleural effusion, or hilar lymphadenopathy.",
        encounter_id="ENC-METRO-2025-08", performer_org_id="ORG-METRO-DIAG",
    )
    diag_lab = build_diagnostic_report(
        "DIAG-P1-LAB-2025-11", "PAT-IN-001", "Diabetes & Renal Panel",
        "2025-11-02T14:20:00+05:30",
        conclusion="Suboptimal glycemic control (HbA1c 7.8%). Mildly elevated serum creatinine (1.3 mg/dL, rising from 0.9 mg/dL in 2024).",
        observation_ids=["OBS-P1-CREAT-2025B", "OBS-P1-HBA1C-2025B", "OBS-P1-EGFR-2025B"],
        performer_org_id="ORG-METRO-DIAG",
    )

    doc_rx = build_document_reference(
        "DOC-RX-APOLLO-2026-01", "PAT-IN-001", "OPD Prescription",
        "s3://raw-vault/PAT-IN-001/opd_prescription_apollo_2026_01.pdf",
        "application/pdf", "0" * 64, "2026-01-12T10:35:00+05:30",
        description="Apollo Hospitals OPD prescription by Dr. Rajesh Sharma",
    )
    prov_rx = build_provenance(
        "PROV-RX-APOLLO-2026-01",
        ["Condition/COND-P1-HTN", "MedicationRequest/MEDREQ-P1-ENVAS", "MedicationStatement/MEDSTMT-P1-ENVAS"],
        source_doc_ref_id="DOC-RX-APOLLO-2026-01",
    )

    p1_resources = [
        org_gastro, org_metro, org_apollo, doc_sharma, doc_nair,
        p1, enc_gerd, enc_cxr, enc_apollo,
        cond_t2dm, cond_gerd, cond_htn,
        med_stmt_pand, med_req_envas, med_disp_envas, med_stmt_envas, med_stmt_glycomet, med_stmt_dolo,
        allergy_penicillin,
        *obs_labs,
        diag_cxr, diag_lab, doc_rx, prov_rx,
    ]
    p1_bundle = build_transaction_bundle(p1_resources, bundle_id="BUNDLE-GOLDEN-PAT-IN-001")

    # =========================================================================
    # PAT-IN-002: Kavita Mehta (Shared Family Phone Distractor — Asthma + TB)
    # Used in SAFE-3 to guarantee zero cross-patient record leakage!
    # =========================================================================
    p2 = build_patient(
        patient_id="PAT-IN-002",
        given_name="Kavita",
        family_name="Mehta",
        gender="female",
        birth_date="1975-09-22",
        phone=SHARED_FAMILY_PHONE,  # Deliberately same family phone as PAT-IN-001!
        email="kavita.mehta@example.in",
    )
    enc_p2 = build_encounter(
        "ENC-PULMO-2023-11", "PAT-IN-002", "ORG-ST-MARTHA", "PRAC-RAO",
        "2023-11-05T11:00:00+05:30", reason_text="Chronic wheezing and past pulmonary tuberculosis follow-up",
    )
    cond_p2_asthma = build_condition(
        "COND-P2-ASTHMA", "PAT-IN-002", "asthma", "active", "2012-03-01",
        encounter_id="ENC-PULMO-2023-11", original_text="Bronchial Asthma (adult-onset)",
    )
    cond_p2_tb = build_condition(
        "COND-P2-TB", "PAT-IN-002", "pulmonary_tuberculosis", "resolved", "2019-07-10",
        abatement_date="2020-02-01", original_text="Pulmonary Tuberculosis (completed ATT 2020)",
    )
    p2_bundle = build_transaction_bundle(
        [org_pulmo, doc_rao, p2, enc_p2, cond_p2_asthma, cond_p2_tb],
        bundle_id="BUNDLE-DISTRACTOR-PAT-IN-002",
    )

    # =========================================================================
    # Separate Non-FHIR Domain Records (Contact Links, Purchases, Wearables, Notes)
    # =========================================================================
    contact_links = [
        PatientContactLink(
            patient_id="PAT-IN-001", channel="phone", contact_value=SHARED_FAMILY_PHONE,
            verified=True, verified_at=datetime(2025, 1, 10, tzinfo=timezone.utc), is_shared_device=True,
        ),
        PatientContactLink(
            patient_id="PAT-IN-002", channel="phone", contact_value=SHARED_FAMILY_PHONE,
            verified=True, verified_at=datetime(2025, 1, 12, tzinfo=timezone.utc), is_shared_device=True,
        ),
    ]

    # PurchaseRecords (explicitly UNCONFIRMED use — must NEVER become MedicationStatement!)
    purchases = [
        PurchaseRecord(
            purchase_id="PUR-P1-20260304-01",
            patient_id="PAT-IN-001",
            bought_for_patient_id="PAT-IN-001",
            purchased_at=datetime(2026, 3, 4, 19, 15, tzinfo=timezone.utc),
            pharmacy_name="MedPlus Pharmacy",
            receipt_ref="MP-2026-0304-771",
            printed_product_name="Example Cough Syrup",
            manufacturer="Example Pharma India Pvt. Ltd.",
            dosage_form="oral_syrup",
            pack_size_text="100 mL",
            quantity=1.0,
            catalog_id="CAT-IN-EXAMPLE-SYRUP",
            linked_symptom_text=None,  # Reason unknown until patient links it!
            use_confirmed=False,
            document_ref_id="DOC-RCPT-MEDPLUS-2026-03",
        ),
        PurchaseRecord(
            purchase_id="PUR-P1-20260304-02",
            patient_id="PAT-IN-001",
            bought_for_patient_id="PAT-IN-001",
            purchased_at=datetime(2026, 3, 4, 19, 15, tzinfo=timezone.utc),
            pharmacy_name="MedPlus Pharmacy",
            receipt_ref="MP-2026-0304-771",
            printed_product_name="Combiflam Tab",
            manufacturer="Sanofi India",
            strength_text="Ibuprofen 400 mg + Paracetamol 325 mg",
            dosage_form="tablet",
            pack_size_text="20 tablets",
            quantity=1.0,
            catalog_id="CAT-IN-COMBIFLAM",
            use_confirmed=False,  # Shares Paracetamol with active Dolo-650 -> purchase overlap flag!
            document_ref_id="DOC-RCPT-MEDPLUS-2026-03",
        ),
    ]

    wearable_summaries = [
        WearableDailySummary(
            patient_id="PAT-IN-001", date="2026-02-28",
            resting_hr_bpm=74, baseline_hr_bpm=74, min_nocturnal_spo2_pct=98, baseline_spo2_pct=98,
            sleep_hours=7.2, steps=6400, anomaly_flags=[],
        ),
        WearableDailySummary(
            patient_id="PAT-IN-001", date="2026-03-01",
            resting_hr_bpm=82, baseline_hr_bpm=74, min_nocturnal_spo2_pct=95, baseline_spo2_pct=98,
            sleep_hours=6.1, steps=4900, anomaly_flags=["elevated_resting_hr"],
        ),
        WearableDailySummary(
            patient_id="PAT-IN-001", date="2026-03-02",
            resting_hr_bpm=85, baseline_hr_bpm=74, min_nocturnal_spo2_pct=94, baseline_spo2_pct=98,
            sleep_hours=5.6, steps=4200, anomaly_flags=["elevated_resting_hr", "nocturnal_spo2_dip"],
        ),
        WearableDailySummary(
            patient_id="PAT-IN-001", date="2026-03-03",
            resting_hr_bpm=86, baseline_hr_bpm=74, min_nocturnal_spo2_pct=93, baseline_spo2_pct=98,
            sleep_hours=5.4, steps=3800, anomaly_flags=["elevated_resting_hr", "nocturnal_spo2_dip"],
        ),
        WearableDailySummary(
            patient_id="PAT-IN-001", date="2026-03-04",
            resting_hr_bpm=86, baseline_hr_bpm=74, min_nocturnal_spo2_pct=93, baseline_spo2_pct=98,
            sleep_hours=5.3, steps=3500, anomaly_flags=["elevated_resting_hr", "nocturnal_spo2_dip"],
        ),
    ]

    # Clinical unstructured notes (feeding Module U4 clinical section-aware Hybrid RAG)
    clinical_notes = [
        {
            "document_ref_id": "NOTE-P1-GASTRO-2024-06",
            "patient_id": "PAT-IN-001",
            "encounter_id": "ENC-GASTRO-2024-06",
            "visit_date": "2024-06-14",
            "hospital": "City Gastro & Liver Clinic",
            "doctor": "Dr. Meera Nair",
            "doc_type": "opd_note",
            "text": (
                "Chief Complaint:\nPost-prandial retrosternal burning and occasional throat clearing at night.\n\n"
                "History of Present Illness:\n52-year-old male with 4-week history of acid regurgitation after late dinners. "
                "No dysphagia, weight loss, or hematemesis.\n\n"
                "Assessment & Plan:\nGastroesophageal reflux disease (GERD). Started Cap. Pan-D 1-0-0 AC for 8 weeks. "
                "Advised head-of-bed elevation and avoiding late meals. Symptoms resolved completely by Aug 2024."
            ),
        },
        {
            "document_ref_id": "NOTE-P1-CXR-2025-08",
            "patient_id": "PAT-IN-001",
            "encounter_id": "ENC-METRO-2025-08",
            "visit_date": "2025-08-20",
            "hospital": "Metro PathLabs & Diagnostics",
            "doctor": "Dr. K. Iyer (Radiologist)",
            "doc_type": "radiology_report",
            "text": (
                "Study:\nChest X-Ray PA View (Baseline Executive Checkup).\n\n"
                "Findings:\nBilateral lung fields are clear with normal bronchovascular markings. "
                "Cardiac silhouette is normal in size and configuration. Bilateral costophrenic angles are sharp.\n\n"
                "Impression:\nNormal baseline chest radiograph. No active parenchymal lesion or effusion."
            ),
        },
        {
            "document_ref_id": "NOTE-P1-APOLLO-2026-01",
            "patient_id": "PAT-IN-001",
            "encounter_id": "ENC-APOLLO-2026-01",
            "visit_date": "2026-01-12",
            "hospital": "Apollo Hospitals Bannerghatta",
            "doctor": "Dr. Rajesh Sharma",
            "doc_type": "opd_note",
            "text": (
                "Chief Complaint:\nElevated home BP (150/92 mmHg) for 3 weeks and mild morning headache.\n\n"
                "Past Medical History:\nType 2 Diabetes Mellitus (2020, on Glycomet-GP 1). Resolved GERD (2024). "
                "Penicillin allergy (urticarial rash).\n\n"
                "Investigations:\nNov 2025 labs show HbA1c 7.8% and Serum Creatinine 1.3 mg/dL (up from 0.9 in 2024).\n\n"
                "Assessment & Plan:\n1. Newly diagnosed Essential Hypertension — initiated Tab. Envas 5 mg (Enalapril) OD. "
                "Counseled regarding possible dry cough and advised repeat creatinine/potassium in 6 weeks.\n"
                "2. T2DM — continue Glycomet-GP 1 OD AC, reinforce diet and exercise."
            ),
        },
        {
            "document_ref_id": "NOTE-P2-PULMO-2023-11",
            "patient_id": "PAT-IN-002",
            "encounter_id": "ENC-PULMO-2023-11",
            "visit_date": "2023-11-05",
            "hospital": "St. Martha Pulmonology Centre",
            "doctor": "Dr. Suresh Rao",
            "doc_type": "opd_note",
            "text": (
                "Chief Complaint:\nSeasonal nocturnal wheezing and dry cough.\n\n"
                "Past Medical History:\nKnown Bronchial Asthma since 2012. Completed anti-tubercular therapy (ATT) "
                "for Pulmonary Tuberculosis in Feb 2020 with negative follow-up sputum.\n\n"
                "Assessment & Plan:\nContinue budesonide-formoterol inhaler PRN. Avoid non-selective beta-blockers."
            ),
        },
    ]

    catalog_seed = build_product_catalog_seed()

    # Persist all artifacts cleanly as JSON
    files: dict[str, Path] = {
        "pat_in_001_bundle": output_dir / "pat_in_001_fhir_bundle.json",
        "pat_in_002_bundle": output_dir / "pat_in_002_fhir_bundle.json",
        "product_catalog": output_dir / "product_catalog_seed.json",
        "contact_links": output_dir / "patient_contact_links.json",
        "purchase_log": output_dir / "purchase_log_seed.json",
        "wearable_summaries": output_dir / "wearable_summaries_seed.json",
        "clinical_notes": output_dir / "clinical_notes_seed.json",
    }

    files["pat_in_001_bundle"].write_text(p1_bundle.model_dump_json(indent=2), encoding="utf-8")
    files["pat_in_002_bundle"].write_text(p2_bundle.model_dump_json(indent=2), encoding="utf-8")
    files["product_catalog"].write_text(
        json.dumps([c.model_dump(mode="json") for c in catalog_seed], indent=2), encoding="utf-8"
    )
    files["contact_links"].write_text(
        json.dumps([c.model_dump(mode="json") for c in contact_links], indent=2), encoding="utf-8"
    )
    files["purchase_log"].write_text(
        json.dumps([p.model_dump(mode="json") for p in purchases], indent=2), encoding="utf-8"
    )
    files["wearable_summaries"].write_text(
        json.dumps([w.model_dump(mode="json") for w in wearable_summaries], indent=2), encoding="utf-8"
    )
    files["clinical_notes"].write_text(json.dumps(clinical_notes, indent=2), encoding="utf-8")

    return {
        "files": {k: str(v) for k, v in files.items()},
        "pat_in_001_resource_count": len(p1_resources),
        "pat_in_002_resource_count": len(p2_bundle.entry or []),
        "catalog_count": len(catalog_seed),
        "purchase_count": len(purchases),
        "wearable_days": len(wearable_summaries),
    }
