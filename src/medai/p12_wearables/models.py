"""P12-04 to P12-06: Private Raw Wearable Sample & Daily Gap-Preserving Aggregate Models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

PhysioMetric = Literal[
    "heart_rate",
    "spo2",
    "sleep_minutes",
    "steps",
    "systolic_bp",
    "diastolic_bp",
    "blood_glucose",
    "weight_kg",
]

METRIC_UCUM_UNIT: dict[PhysioMetric, str] = {
    "heart_rate": "/min",
    "spo2": "%",
    "sleep_minutes": "min",
    "steps": "{steps}",
    "systolic_bp": "mmHg",
    "diastolic_bp": "mmHg",
    "blood_glucose": "mg/dL",
    "weight_kg": "kg",
}

METRIC_TO_LOINC_KEY: dict[PhysioMetric, str] = {
    "heart_rate": "heart_rate",
    "spo2": "spo2",
    "systolic_bp": "systolic_bp",
    "diastolic_bp": "diastolic_bp",
    "blood_glucose": "fasting_glucose",
}


class RawPhysiologicalSample(BaseModel):
    """Private raw wearable sample stored OUTSIDE FHIR with full device/timezone provenance."""

    sample_id: str = Field(default_factory=lambda: f"RAW-{uuid4().hex[:10]}")
    patient_id: str
    metric: PhysioMetric
    value: float
    unit: str
    recorded_at: datetime
    timezone_name: str = "Asia/Kolkata"
    device_name: str
    source_platform: Literal["apple_health", "health_connect", "manual_device"]
    quality_flag: Literal["ok", "motion_artifact", "sensor_off_wrist"] = "ok"
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class DailyAggregatedMetric(BaseModel):
    """Daily aggregated metric with explicit gap representation (never zero-filled or interpolated)."""

    patient_id: str
    date: str  # YYYY-MM-DD
    metric: PhysioMetric
    unit: str
    is_gap: bool = False
    sample_count: int = 0
    mean_value: float | None = None
    min_value: float | None = None
    max_value: float | None = None
    sum_value: float | None = None
    coverage_pct: float = 0.0
    device_provenance: list[str] = Field(default_factory=list)
    quality_flags: list[str] = Field(default_factory=list)


class PhysiologicalAnomaly(BaseModel):
    patient_id: str
    date: str
    metric: PhysioMetric
    severity: Literal["warning", "urgent_red_flag"]
    baseline_value: float | None = None
    observed_value: float
    unit: str
    description: str
    device_provenance: list[str] = Field(default_factory=list)
