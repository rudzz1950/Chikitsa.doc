"""A16 tests: Unified schema bootstrap & versioned FHIR R4 + ABDM 6.5.0 import validation."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.db import database, migrate
from backend.fhir_validator import PROFILE_VERSION, is_valid_ucum_unit, validate_fhir_resource
from backend.main import create_app


def test_unified_schema_bootstrap_has_single_authoritative_migration_history() -> None:
    """docker/postgres/init.sql and deploy/postgres-base.sql bootstrap extensions only;
    all clinical.* tables live solely in backend/migrations/."""
    init_sql = Path("docker/postgres/init.sql").read_text(encoding="utf-8")
    base_sql = Path("deploy/postgres-base.sql").read_text(encoding="utf-8")
    legacy_ai_sql = Path("docker/postgres/005_ai_memory_rag.sql").read_text(encoding="utf-8")

    assert "CREATE TABLE" not in init_sql
    assert "CREATE TABLE" not in base_sql
    assert "CREATE TABLE" not in legacy_ai_sql
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC" in init_sql
    assert "CREATE EXTENSION IF NOT EXISTS vector" in init_sql


def test_fhir_r4_abdm_profile_and_terminology_validation() -> None:
    pid = "PAT-TEST-001"
    valid_obs = {
        "resourceType": "Observation",
        "id": "obs-hba1c-1",
        "meta": {"profile": ["https://nrces.in/ndhm/fhir/r4/StructureDefinition/Observation"]},
        "status": "final",
        "code": {
            "coding": [{"system": "http://loinc.org", "code": "4548-4", "display": "HbA1c"}],
            "text": "HbA1c",
        },
        "subject": {"reference": f"Patient/{pid}"},
        "effectiveDateTime": "2026-01-15",
        "valueQuantity": {
            "value": 7.8,
            "unit": "%",
            "system": "http://unitsofmeasure.org",
            "code": "%",
        },
    }
    assert validate_fhir_resource(valid_obs, expected_patient_id=pid) == []

    # Invalid LOINC code syntax rejected
    bad_loinc = json.loads(json.dumps(valid_obs))
    bad_loinc["code"]["coding"][0]["code"] = "NOT-A-LOINC"
    assert any("loinc" in e.lower() for e in validate_fhir_resource(bad_loinc, expected_patient_id=pid))

    # Invalid UCUM unit rejected
    bad_unit = json.loads(json.dumps(valid_obs))
    bad_unit["valueQuantity"]["unit"] = "bananas/gallon"
    bad_unit["valueQuantity"]["code"] = "bananas/gallon"
    assert any("ucum" in e.lower() for e in validate_fhir_resource(bad_unit, expected_patient_id=pid))

    # Invalid FHIR status value set rejected
    bad_status = dict(valid_obs, status="definitely-not-a-fhir-status")
    assert any("status" in e.lower() for e in validate_fhir_resource(bad_status, expected_patient_id=pid))

    # Invalid RxNorm code rejected on MedicationStatement
    bad_med = {
        "resourceType": "MedicationStatement",
        "id": "med-1",
        "status": "active",
        "subject": {"reference": f"Patient/{pid}"},
        "effectivePeriod": {"start": "2026-03-01", "end": "2026-01-01"},  # end < start
        "medicationCodeableConcept": {
            "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "ABC"}],
            "text": "Envas 5",
        },
    }
    med_errs = validate_fhir_resource(bad_med, expected_patient_id=pid)
    assert any("rxnorm" in e.lower() for e in med_errs)
    assert any("precedes" in e.lower() for e in med_errs)

    # Invalid ICD-10 and clinicalStatus rejected on Condition
    bad_cond = {
        "resourceType": "Condition",
        "id": "cond-1",
        "subject": {"reference": f"Patient/{pid}"},
        "clinicalStatus": {"coding": [{"code": "bogus-status"}]},
        "code": {
            "coding": [{"system": "http://hl7.org/fhir/sid/icd-10-cm", "code": "99999"}],
            "text": "Diabetes",
        },
    }
    cond_errs = validate_fhir_resource(bad_cond, expected_patient_id=pid)
    assert any("allowed value set" in e.lower() for e in cond_errs)
    assert any("icd-10" in e.lower() for e in cond_errs)

    # Validate UCUM helper
    assert is_valid_ucum_unit("mg/dL")
    assert is_valid_ucum_unit("mL/min/1.73m2")
    assert not is_valid_ucum_unit("invalid_unit_xyz")


def test_all_synthetic_cohort_fhir_bundles_validate_under_fhir_validator() -> None:
    """Every generated golden/synthetic FHIR R4 bundle passes the versioned FHIR validator."""
    supported = {
        "Observation",
        "DiagnosticReport",
        "Encounter",
        "Condition",
        "Procedure",
        "MedicationStatement",
        "MedicationRequest",
        "MedicationDispense",
        "Immunization",
        "FamilyMemberHistory",
        "AllergyIntolerance",
    }
    candidates = [
        Path("data/golden_cases/generated/pat_in_001_fhir_bundle.json"),
        Path("data/golden_cases/generated/pat_in_002_fhir_bundle.json"),
        Path("data/synthetic/case-001/history.json"),
    ]
    existing = [p for p in candidates if p.is_file()]
    if not existing:
        pytest.skip("Generated golden/synthetic FHIR bundles not present")

    checked = 0
    for bundle_path in existing:
        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
        patient_entry = next(
            e["resource"] for e in bundle["entry"] if e["resource"].get("resourceType") == "Patient"
        )
        patient_id = patient_entry["id"]
        for entry in bundle["entry"]:
            res = entry["resource"]
            if res.get("resourceType") in supported:
                errs = validate_fhir_resource(res, expected_patient_id=patient_id)
                assert errs == [], f"{bundle_path.name} {res.get('resourceType')}/{res.get('id')} failed: {errs}"
                checked += 1
    assert checked >= 15


@pytest.mark.skipif(
    not (os.getenv("TEST_MEDAI_ADMIN_URL") and os.getenv("TEST_MEDAI_API_URL")),
    reason="Dedicated Postgres URLs required",
)
def test_a16_live_import_validation_and_retry_reconciliation() -> None:
    admin_db = database(os.environ["TEST_MEDAI_ADMIN_URL"])
    with admin_db.begin() as c:
        migrate(c)
    try:
        with TestClient(create_app(os.environ["TEST_MEDAI_API_URL"])) as client:
            reg = client.post(
                "/v1/register", json={"name": "A16 Patient", "phone": "+919800003001"}
            ).json()
            pid = reg["patient_id"]
            h = {"Authorization": f"Bearer {reg['access_token']}"}
            assert (
                client.post(
                    "/v1/imports/consent",
                    headers=h,
                    json={"issuer": "apollo-hosp", "category": "hospital", "active": True},
                ).status_code
                == 200
            )
            # Reject invalid UCUM unit & invalid status at API boundary
            bad_batch = {
                "issuer": "apollo-hosp",
                "category": "hospital",
                "resources": [
                    {
                        "resourceType": "Observation",
                        "id": "bad-obs-1",
                        "status": "final",
                        "code": {"text": "HbA1c"},
                        "subject": {"reference": f"Patient/{pid}"},
                        "effectiveDateTime": "2026-02-01",
                        "valueQuantity": {"value": 7.1, "unit": "bogus_unit"},
                    }
                ],
            }
            assert client.post("/v1/imports", headers=h, json=bad_batch).status_code == 422

            # Valid FHIR R4 + ABDM batch succeeds, returns profile version & receipt hash
            good_batch = {
                "issuer": "apollo-hosp",
                "category": "hospital",
                "resources": [
                    {
                        "resourceType": "Observation",
                        "id": "good-obs-1",
                        "status": "final",
                        "code": {
                            "coding": [{"system": "http://loinc.org", "code": "4548-4"}],
                            "text": "HbA1c",
                        },
                        "subject": {"reference": f"Patient/{pid}"},
                        "effectiveDateTime": "2026-02-01",
                        "valueQuantity": {
                            "value": 7.1,
                            "unit": "%",
                            "system": "http://unitsofmeasure.org",
                            "code": "%",
                        },
                    }
                ],
            }
            r1 = client.post("/v1/imports", headers=h, json=good_batch)
            assert r1.status_code == 200, r1.text
            b1 = r1.json()
            assert b1["validation_profile"] == PROFILE_VERSION
            assert len(b1["receipt_hash"]) == 64
            assert len(b1["records"]) == 1
            assert b1["reconciled"] == []

            # Identical retry reconciles cleanly with zero duplicates!
            r2 = client.post("/v1/imports", headers=h, json=good_batch)
            assert r2.status_code == 200
            b2 = r2.json()
            assert b2["reconciled"] == b1["records"]
            assert b2["quarantined"] == []
            assert b2["receipt_hash"] == b1["receipt_hash"]
    finally:
        admin_db.dispose()
