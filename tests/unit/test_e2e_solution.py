"""End-to-End Solution Tests covering ABDM HIU/HPR, 200+ Indian Drug Catalog & Dual-Class Safety,
Tiered Partial-Document + Handwriting Eval, Mobile PWA Manifest & Compliance Evidence Pack."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from medai.p04_abdm.abdm_adapter import (
    AbdmConsentRequestCreate,
    AbdmHiuConsentManager,
    HprPractitionerVerifier,
    build_abha_fhir_identifier,
    normalize_abha_number,
)
from medai.p06_llm.handwriting_eval import evaluate_extraction_suite
from medai.p07_medicine.interactions import (
    ActiveMedicationEntry,
    check_reviewed_interactions,
)
from medai.p07_medicine.resolver import ProductLookupQuery, VersionedProductCatalog
from medai.p14_security.compliance_pack import generate_compliance_evidence_pack

ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = ROOT / "data" / "indian_fixtures" / "generated"


def test_abdm_hiu_consent_subject_binding_date_filtering_and_revocation() -> None:
    assert normalize_abha_number("91123456789012") == "91-1234-5678-9012"
    ids = build_abha_fhir_identifier("91-1234-5678-9012", "aarav.mehta@sbx")
    assert len(ids) == 2

    hpr = HprPractitionerVerifier()
    assert hpr.verify("KMC-48219").verified is True
    assert hpr.verify("KMC-48219").verification_mode == "sandbox_registry"
    assert hpr.verify("INVALID").verified is False

    mgr = AbdmHiuConsentManager(environment="sandbox")
    art = mgr.create_consent_request(
        "PAT-ABDM-1",
        AbdmConsentRequestCreate(
            abha_address="aarav.mehta@sbx",
            hi_types=["Prescription", "DiagnosticReport"],
            date_range_from=date(2025, 1, 1),
            date_range_to=date(2026, 12, 31),
        ),
    )
    # Ungranted consent must block ingestion
    bundle = {
        "resourceType": "Bundle",
        "entry": [
            {
                "resource": {
                    "resourceType": "MedicationRequest",
                    "id": "mr-1",
                    "subject": {"reference": "Patient/PAT-ABDM-1"},
                    "authoredOn": "2026-01-13",
                    "medicationCodeableConcept": {"text": "Envas 5"},
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-old",
                    "subject": {"reference": "Patient/PAT-ABDM-1"},
                    "effectiveDateTime": "2020-05-01",
                }
            },
        ],
    }
    with pytest.raises(PermissionError, match="not active"):
        mgr.ingest_hi_bundle(patient_id="PAT-ABDM-1", consent_id=art.consent_id, bundle=bundle)

    mgr.grant_consent(art.consent_id, "PAT-ABDM-1")
    res = mgr.ingest_hi_bundle(patient_id="PAT-ABDM-1", consent_id=art.consent_id, bundle=bundle)
    assert len(res.accepted_records) == 1
    assert res.accepted_records[0].kind == "MedicationRequest"
    assert any("outside_consented_date_range" in s for s in res.skipped_out_of_scope)

    # Foreign patient subject reference MUST fail closed (A01)
    foreign_bundle = {
        "resourceType": "Bundle",
        "entry": [
            {
                "resource": {
                    "resourceType": "MedicationRequest",
                    "id": "mr-foreign",
                    "subject": {"reference": "Patient/PAT-OTHER-999"},
                    "authoredOn": "2026-01-13",
                }
            }
        ],
    }
    with pytest.raises(PermissionError, match="Subject reference mismatch"):
        mgr.ingest_hi_bundle(patient_id="PAT-ABDM-1", consent_id=art.consent_id, bundle=foreign_bundle)

    # Revoking consent immediately blocks further ingestion
    mgr.revoke_consent(art.consent_id, "PAT-ABDM-1")
    with pytest.raises(PermissionError, match="REVOKED"):
        mgr.ingest_hi_bundle(patient_id="PAT-ABDM-1", consent_id=art.consent_id, bundle=bundle)


def test_national_indian_catalog_200_plus_skus_and_cross_class_safety() -> None:
    cat = VersionedProductCatalog()
    records = cat.latest_records()
    assert len(records) >= 200

    # Barcode GTIN lookup (Telmikind 40)
    by_gtin = cat.resolve(ProductLookupQuery(raw_name="Unknown", barcode_gtin="8901234000028"))
    assert by_gtin.status == "resolved"
    assert by_gtin.matched_record is not None
    assert by_gtin.matched_record.formulation.brand_name == "Telmikind 40"

    # Jan Aushadhi generic resolution
    ja = cat.resolve(ProductLookupQuery(raw_name="Jan Aushadhi Telmisartan 40"))
    assert ja.status == "resolved"

    # Dual RAAS Blockade (Envas 5 + Telmikind 40) + Anticoagulant/NSAID Bleeding Risk (Eliquis 5 + Brufen 400)
    def _entry(name: str) -> ActiveMedicationEntry:
        rec = cat.resolve(ProductLookupQuery(raw_name=name)).matched_record
        assert rec is not None, f"Failed to resolve {name}"
        return ActiveMedicationEntry(
            statement_id=rec.catalog_id,
            brand_or_name=name,
            catalog_id=rec.catalog_id,
            catalog_version=rec.version,
        )

    findings = check_reviewed_interactions(
        cat,
        [_entry("Envas 5"), _entry("Telmikind 40"), _entry("Eliquis 5"), _entry("Brufen 400")],
    )
    summaries = " | ".join(f.summary for f in findings)
    assert "dual RAAS blockade" in summaries
    assert "bleeding risk" in summaries


def test_handwriting_and_multi_document_extraction_eval_suite() -> None:
    summary = evaluate_extraction_suite(FIXTURES_DIR)
    assert summary.total_documents == 5
    assert summary.receipt_safety_preserved is True
    assert summary.safe_review_routing_rate == 1.0
    assert summary.handwriting_claim_honest is True


def test_compliance_evidence_pack_and_pwa_manifest(tmp_path: Path) -> None:
    dossier = generate_compliance_evidence_pack(output_dir=tmp_path)
    assert dossier.ready_for_real_phi is False
    assert dossier.automated_controls["indian_medicine_catalog_skus"] >= 200
    assert dossier.automated_controls["audit_hash_chain_intact"] is True
    assert (tmp_path / "compliance_readiness_report.json").is_file()
    assert (tmp_path / "compliance_readiness_report.md").is_file()

    manifest = json.loads((ROOT / "frontend" / "public" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert manifest["share_target"]["action"] == "/uploads"
