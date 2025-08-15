"""Unit & exit-check tests for Phase 12 — Wearables & Physiological Memory."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from medai.p12_wearables.aggregator import WearableMemoryService, create_wearables_router

APPLE_HEALTH_XML = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData>
  <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Apple Watch Series 9" startDate="2026-03-01T02:00:00+05:30" value="0.98"/>
  <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Apple Watch Series 9" startDate="2026-03-02T02:30:00+05:30" value="0.97"/>
  <Record type="HKQuantityTypeIdentifierOxygenSaturation" sourceName="Apple Watch Series 9" startDate="2026-03-04T03:15:00+05:30" value="0.93"/>
  <Record type="HKQuantityTypeIdentifierHeartRate" sourceName="Apple Watch Series 9" startDate="2026-03-01T07:00:00+05:30" value="74"/>
  <Record type="HKQuantityTypeIdentifierHeartRate" sourceName="Apple Watch Series 9" startDate="2026-03-04T07:00:00+05:30" value="86"/>
</HealthData>
"""


def test_phase12_exit_check_consented_imports_gap_preservation_anomalies_and_fhir_export() -> None:
    svc = WearableMemoryService()
    pid = "PAT-IN-001"

    # Without consent, Apple Health & Health Connect imports MUST fail
    with pytest.raises(PermissionError):
        svc.import_apple_health(pid, APPLE_HEALTH_XML)
    with pytest.raises(PermissionError):
        svc.import_health_connect(pid, [{"recordType": "StepsRecord", "time": "2026-03-01T18:00:00+05:30", "value": 5200}])

    # Grant consent and import both Apple Health (with deliberate 2026-03-03 gap!) and Health Connect
    svc.set_consent(pid, "apple_health", True)
    svc.set_consent(pid, "health_connect", True)
    assert svc.import_apple_health(pid, APPLE_HEALTH_XML) == 5

    hc_records = [
        {"recordType": "BloodPressureRecord", "time": "2026-03-01T08:00:00+05:30", "systolic_mmhg": 146, "diastolic_mmhg": 92, "device": "Omron BLE"},
        {"recordType": "BloodGlucoseRecord", "time": "2026-03-01T07:30:00+05:30", "value": 188, "device": "Accu-Chek"},
        {"recordType": "WeightRecord", "time": "2026-03-01T07:00:00+05:30", "value": 79.2, "device": "Withings Scale"},
        {"recordType": "SleepSessionRecord", "time": "2026-03-01T06:30:00+05:30", "value": 390, "device": "Pixel Watch"},
        {"recordType": "StepsRecord", "time": "2026-03-01T21:00:00+05:30", "value": 4500, "device": "Pixel Watch"},
    ]
    assert svc.import_health_connect(pid, hc_records) == 6

    # Check SpO2 trend across 2026-03-01..2026-03-04: 2026-03-03 MUST be an explicit gap (mean=None)
    spo2_days = svc.aggregate_daily_trend(pid, "spo2", "2026-03-01", "2026-03-04")
    assert len(spo2_days) == 4
    gap_day = next(d for d in spo2_days if d.date == "2026-03-03")
    assert gap_day.is_gap is True
    assert gap_day.mean_value is None
    assert "missing_interval" in gap_day.quality_flags

    day4 = next(d for d in spo2_days if d.date == "2026-03-04")
    assert day4.min_value == 93.0
    assert "apple_health:Apple Watch Series 9" in day4.device_provenance

    # Anomaly detection catches nocturnal SpO2 dip (93%), HR elevation (+12 bpm), BP >= 140, Glucose >= 180
    assert len(svc.detect_anomalies(pid, "spo2", "2026-03-01", "2026-03-04")) == 1
    assert len(svc.detect_anomalies(pid, "heart_rate", "2026-03-01", "2026-03-04")) == 1
    assert len(svc.detect_anomalies(pid, "systolic_bp", "2026-03-01", "2026-03-01")) == 1
    assert len(svc.detect_anomalies(pid, "blood_glucose", "2026-03-01", "2026-03-01")) == 1

    # FHIR Observation export writes ONLY the 3 measured days (never the gap day!)
    fhir_obs = svc.export_daily_fhir_observations(pid, "spo2", "2026-03-01", "2026-03-04")
    assert len(fhir_obs) == 3
    assert all("20260303" not in (o.id or "") for o in fhir_obs)

    # Scoped FastAPI trends endpoint returns gap_days + anomalies
    app = FastAPI()
    app.include_router(create_wearables_router(svc))
    client = TestClient(app)
    r = client.get("/v1/patients/PAT-IN-001/wearables/trends", params={"metric": "spo2", "start_date": "2026-03-01", "end_date": "2026-03-04"})
    assert r.status_code == 200
    assert r.json()["gap_days"] == ["2026-03-03"]
    assert len(r.json()["anomalies"]) == 1
