"""P12-02 & P12-03: Consented Apple Health & Android Health Connect Importers."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any

from medai.p12_wearables.models import METRIC_UCUM_UNIT, PhysioMetric, RawPhysiologicalSample

_APPLE_TYPE_MAP: dict[str, PhysioMetric] = {
    "HKQuantityTypeIdentifierHeartRate": "heart_rate",
    "HKQuantityTypeIdentifierOxygenSaturation": "spo2",
    "HKQuantityTypeIdentifierStepCount": "steps",
    "HKQuantityTypeIdentifierBloodPressureSystolic": "systolic_bp",
    "HKQuantityTypeIdentifierBloodPressureDiastolic": "diastolic_bp",
    "HKQuantityTypeIdentifierBloodGlucose": "blood_glucose",
    "HKQuantityTypeIdentifierBodyMass": "weight_kg",
    "HKCategoryTypeIdentifierSleepAnalysis": "sleep_minutes",
}

_HEALTH_CONNECT_MAP: dict[str, PhysioMetric] = {
    "HeartRateRecord": "heart_rate",
    "OxygenSaturationRecord": "spo2",
    "StepsRecord": "steps",
    "SleepSessionRecord": "sleep_minutes",
    "BloodPressureRecord": "systolic_bp",  # Handled specially to emit systolic + diastolic
    "BloodGlucoseRecord": "blood_glucose",
    "WeightRecord": "weight_kg",
}


def parse_apple_health_xml(
    xml_content: str,
    *,
    patient_id: str,
    consent_active: bool,
    timezone_name: str = "Asia/Kolkata",
) -> list[RawPhysiologicalSample]:
    """P12-02: Parse consented Apple Health export XML into provenance-tagged raw samples."""
    if not consent_active:
        raise PermissionError("Apple Health import blocked: active patient wearable consent required.")

    root = ET.fromstring(xml_content)
    samples: list[RawPhysiologicalSample] = []
    for rec in root.findall(".//Record"):
        hk_type = rec.attrib.get("type", "")
        metric = _APPLE_TYPE_MAP.get(hk_type)
        if not metric:
            continue
        raw_val = rec.attrib.get("value")
        start_str = rec.attrib.get("startDate")
        if raw_val is None or not start_str:
            continue
        val = float(raw_val)
        # Apple Health stores SpO2 as fraction 0.93 -> normalize to percentage 93.0
        if metric == "spo2" and val <= 1.0:
            val = round(val * 100.0, 2)
        dt = datetime.fromisoformat(start_str)
        device = rec.attrib.get("sourceName") or rec.attrib.get("device") or "Apple Watch"
        samples.append(
            RawPhysiologicalSample(
                patient_id=patient_id,
                metric=metric,
                value=val,
                unit=METRIC_UCUM_UNIT[metric],
                recorded_at=dt,
                timezone_name=timezone_name,
                device_name=device,
                source_platform="apple_health",
            )
        )
    return samples


def parse_health_connect_json(
    records: list[dict[str, Any]],
    *,
    patient_id: str,
    consent_active: bool,
    default_timezone: str = "Asia/Kolkata",
) -> list[RawPhysiologicalSample]:
    """P12-03: Parse consented Android Health Connect JSON records into provenance-tagged raw samples."""
    if not consent_active:
        raise PermissionError("Health Connect import blocked: active patient wearable consent required.")

    samples: list[RawPhysiologicalSample] = []
    for item in records:
        rec_type = str(item.get("recordType", ""))
        if rec_type not in _HEALTH_CONNECT_MAP:
            continue
        ts_raw = item.get("time") or item.get("startTime")
        if not ts_raw:
            continue
        dt = datetime.fromisoformat(str(ts_raw))
        tz = str(item.get("zoneOffset") or item.get("timezone") or default_timezone)
        device = str(item.get("device") or item.get("dataOrigin") or "Android Health Connect")
        quality = str(item.get("quality_flag") or "ok")

        if rec_type == "BloodPressureRecord":
            if item.get("systolic_mmhg") is not None:
                samples.append(
                    RawPhysiologicalSample(
                        patient_id=patient_id,
                        metric="systolic_bp",
                        value=float(item["systolic_mmhg"]),
                        unit="mmHg",
                        recorded_at=dt,
                        timezone_name=tz,
                        device_name=device,
                        source_platform="health_connect",
                        quality_flag=quality,  # type: ignore[arg-type]
                    )
                )
            if item.get("diastolic_mmhg") is not None:
                samples.append(
                    RawPhysiologicalSample(
                        patient_id=patient_id,
                        metric="diastolic_bp",
                        value=float(item["diastolic_mmhg"]),
                        unit="mmHg",
                        recorded_at=dt,
                        timezone_name=tz,
                        device_name=device,
                        source_platform="health_connect",
                        quality_flag=quality,  # type: ignore[arg-type]
                    )
                )
            continue

        metric = _HEALTH_CONNECT_MAP[rec_type]
        if item.get("value") is None:
            continue
        val = float(item["value"])
        if metric == "spo2" and val <= 1.0:
            val = round(val * 100.0, 2)
        samples.append(
            RawPhysiologicalSample(
                patient_id=patient_id,
                metric=metric,
                value=val,
                unit=METRIC_UCUM_UNIT[metric],
                recorded_at=dt,
                timezone_name=tz,
                device_name=device,
                source_platform="health_connect",
                quality_flag=quality,  # type: ignore[arg-type]
            )
        )
    return samples
