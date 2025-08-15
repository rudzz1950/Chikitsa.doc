"""End-to-End Live Solution Verifier: exercises Registration, Dependents, ABDM HIU Consent & Bundle
Ingest, Consented Wearable Import, Indian 200+ SKU Safety Check, Hybrid RAG Search with Diagnostics,
Living IPS, Cited Clinical Brief, and Mid-Session Consent Revocation through FastAPI TestClient."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.main import create_app


def run_live_e2e_journey(api_url: str) -> dict[str, Any]:
    """Run the complete end-to-end patient + clinician workflow against a live PostgreSQL RLS app."""
    app = create_app(api_url)
    with TestClient(app) as client:
        # 1. Health check (Postgres + RLS + AI tables)
        h = client.get("/health")
        assert h.status_code == 200, f"Health failed: {h.text}"
        health_data = h.json()
        assert health_data["status"] == "ready"
        assert health_data.get("rls_active") is True

        # 2. Register patient account & create dependent profile (shared household safe)
        reg = client.post(
            "/v1/register",
            json={"name": "Aarav E2E Patient", "phone": "+919876501234", "email": "aarav.e2e@example.in"},
        )
        assert reg.status_code == 201, reg.text
        pid = reg.json()["patient_id"]
        headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

        dep = client.post("/v1/profiles", json={"name": "Meera Dependent"}, headers=headers)
        assert dep.status_code == 201, dep.text
        dep_id = dep.json()["id"]

        # 3. ABDM HIU Consent Request -> Grant -> Ingest NRCeS-style FHIR R4 Bundle (Envas 5 mg + Allergy + eGFR)
        creq = client.post(
            f"/v1/patients/{pid}/abdm/consent-requests",
            headers=headers,
            json={
                "abha_address": "aarav.e2e@sbx",
                "purpose": "CAREMGT",
                "hi_types": ["Prescription", "DiagnosticReport", "OPConsultation"],
                "date_range_from": "2024-01-01",
                "date_range_to": "2026-12-31",
            },
        )
        assert creq.status_code == 201, creq.text
        cid = creq.json()["consent_id"]

        cgrant = client.post(f"/v1/patients/{pid}/abdm/consents/{cid}/grant", headers=headers)
        assert cgrant.status_code == 200 and cgrant.json()["status"] == "GRANTED"

        abdm_bundle = {
            "resourceType": "Bundle",
            "type": "document",
            "entry": [
                {
                    "resource": {
                        "resourceType": "MedicationStatement",
                        "id": "ms-envas-e2e",
                        "status": "active",
                        "subject": {"reference": f"Patient/{pid}"},
                        "medicationCodeableConcept": {"text": "Envas 5"},
                        "effectivePeriod": {"start": "2026-01-13"},
                    }
                },
                {
                    "resource": {
                        "resourceType": "AllergyIntolerance",
                        "id": "alg-pen-e2e",
                        "clinicalStatus": {"coding": [{"code": "active"}]},
                        "subject": {"reference": f"Patient/{pid}"},
                        "patient": {"reference": f"Patient/{pid}"},
                        "code": {"text": "Penicillin"},
                        "recordedDate": "2024-05-10",
                    }
                },
                {
                    "resource": {
                        "resourceType": "Observation",
                        "id": "obs-egfr-e2e",
                        "status": "final",
                        "subject": {"reference": f"Patient/{pid}"},
                        "code": {"text": "eGFR"},
                        "effectiveDateTime": "2026-02-20",
                        "valueQuantity": {"value": 42, "unit": "mL/min/1.73m2"},
                    }
                },
            ],
        }
        ing = client.post(
            f"/v1/patients/{pid}/abdm/ingest-bundle",
            headers=headers,
            json={"consent_id": cid, "hip_id": "APOLLO-HIP-SBX", "bundle": abdm_bundle},
        )
        assert ing.status_code == 200, ing.text
        assert len(ing.json()["accepted_records"]) == 3

        # 4. Log patient symptom + unconfirmed pharmacy receipt
        r_sym = client.post(
            f"/v1/patients/{pid}/records",
            headers=headers,
            json={
                "kind": "Observation",
                "day": "2026-02-12",
                "value": "Persistent dry cough for 3 weeks",
                "status": "active",
                "evidence": "patient-symptom-log",
            },
        )
        assert r_sym.status_code == 200, r_sym.text

        r_pur = client.post(
            f"/v1/patients/{pid}/records",
            headers=headers,
            json={
                "kind": "Purchase",
                "day": "2026-03-04",
                "value": "Ascoril D Plus Syrup 100 mL",
                "status": "unconfirmed",
                "evidence": "medplus-receipt-771",
            },
        )
        assert r_pur.status_code == 200, r_pur.text

        # 5. Consented Wearable Import (Android Health Connect JSON with explicit SpO2 dip + gap)
        hc_payload = {
            "records": [
                {
                    "recordType": "OxygenSaturationRecord",
                    "time": "2026-03-01T02:00:00+05:30",
                    "value": 98.0,
                    "device": "Galaxy Watch 6",
                },
                {
                    "recordType": "OxygenSaturationRecord",
                    "time": "2026-03-02T02:00:00+05:30",
                    "value": 98.0,
                    "device": "Galaxy Watch 6",
                },
                {
                    "recordType": "OxygenSaturationRecord",
                    "time": "2026-03-04T02:00:00+05:30",
                    "value": 93.0,
                    "device": "Galaxy Watch 6",
                },
            ]
        }
        w_res = client.post(
            f"/v1/patients/{pid}/wearables/import",
            headers=headers,
            json={"source": "health_connect_json", "payload": hc_payload, "consented": True},
        )
        assert w_res.status_code == 200, w_res.text
        assert w_res.json()["fhir_observations_persisted"] >= 3

        # 6. Reviewed-record Safety Check (adds candidate Telmikind 40 + Augmentin 625 Duo -> catches Dual RAAS + Penicillin Allergy + ACEi Cough!)
        s_res = client.post(
            f"/v1/patients/{pid}/safety-check",
            headers=headers,
            json={
                "active_medications": [
                    {"statement_id": "CAND-ARB", "brand_or_name": "Telmikind 40", "status": "active"},
                    {"statement_id": "CAND-ABX", "brand_or_name": "Augmentin 625 Duo", "status": "active"},
                ],
                "include_patient_records": True,
            },
        )
        assert s_res.status_code == 200, s_res.text
        safety = s_res.json()
        assert safety["catalog_provenance"]["catalog_entries"] >= 200
        summaries = " | ".join(i["summary"] for i in safety["clinical_interactions"])
        assert "dual RAAS blockade" in summaries
        assert "Penicillin allergy" in summaries
        assert "ACE inhibitor" in summaries and "cough" in summaries.lower()

        # 7. Living IPS + Hybrid RAG Search with Diagnostics + Cited Clinical Brief
        ips1 = client.get(f"/v1/patients/{pid}/ips", headers=headers)
        ips2 = client.get(f"/v1/patients/{pid}/ips", headers=headers)
        assert ips1.status_code == 200 and ips2.status_code == 200
        assert ips1.json()["version"] == ips2.json()["version"]  # A12 version stability!

        hyb = client.post(
            f"/v1/patients/{pid}/search/hybrid",
            headers=headers,
            json={"query": "Envas Enalapril dry cough", "top_k": 5},
        )
        assert hyb.status_code == 200, hyb.text
        assert hyb.json()["diagnostics"]["index_source"] == "postgres_persisted_chunks"

        brief = client.post(
            f"/v1/patients/{pid}/briefs",
            headers=headers,
            json={"query": "Why might I have a persistent dry cough?"},
        )
        assert brief.status_code == 200, brief.text
        assert brief.json()["verification_passed"] is True
        assert len(brief.json()["cited_ids"]) >= 1

        # 8. Revoke ABDM consent -> subsequent bundle ingest MUST fail with 403
        rev = client.post(f"/v1/patients/{pid}/abdm/consents/{cid}/revoke", headers=headers)
        assert rev.status_code == 200 and rev.json()["status"] == "REVOKED"
        blocked = client.post(
            f"/v1/patients/{pid}/abdm/ingest-bundle",
            headers=headers,
            json={"consent_id": cid, "hip_id": "APOLLO-HIP-SBX", "bundle": abdm_bundle},
        )
        assert blocked.status_code == 403

        # 9. Verify dependent profile has zero cross-patient leakage from primary patient
        dep_ips = client.get(f"/v1/patients/{dep_id}/ips", headers=headers)
        assert dep_ips.status_code == 200
        assert "Envas" not in dep_ips.json()["ips_markdown"]
        assert "Penicillin" not in dep_ips.json()["ips_markdown"]

        return {
            "status": "passed",
            "patient_id": pid,
            "dependent_id": dep_id,
            "catalog_skus": safety["catalog_provenance"]["catalog_entries"],
            "safety_alerts_triggered": len(safety["clinical_interactions"]),
            "hybrid_index_source": hyb.json()["diagnostics"]["index_source"],
            "brief_citations": len(brief.json()["cited_ids"]),
            "abdm_revocation_blocked_403": blocked.status_code == 403,
        }


if __name__ == "__main__":
    local_api = Path(__file__).resolve().parents[1] / ".local" / "api"
    url = os.getenv("MEDAI_API_URL") or (local_api.read_text(encoding="utf-8").strip() if local_api.is_file() else "")
    if not url:
        raise SystemExit("Set MEDAI_API_URL or configure .local/api for live PostgreSQL E2E verification.")
    result = run_live_e2e_journey(url)
    print(json.dumps(result, indent=2))
