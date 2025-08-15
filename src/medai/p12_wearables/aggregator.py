"""P12-07 to P12-09: Gap-Preserving Daily Aggregator, Anomaly Detection, FHIR Export & API."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from statistics import median
from typing import Any

from fastapi import APIRouter
from fhir.resources.R4B.observation import Observation

from medai.p12_wearables.importers import parse_apple_health_xml, parse_health_connect_json
from medai.p12_wearables.models import (
    METRIC_TO_LOINC_KEY,
    METRIC_UCUM_UNIT,
    DailyAggregatedMetric,
    PhysiologicalAnomaly,
    PhysioMetric,
    RawPhysiologicalSample,
)
from medai.u1_data.fhir_builders import build_observation


class WearableMemoryService:
    """Private raw physiological store + gap-preserving aggregator + anomaly detector + FHIR writer."""

    def __init__(self) -> None:
        self._raw_samples: dict[str, list[RawPhysiologicalSample]] = defaultdict(list)
        self._consents: dict[tuple[str, str], bool] = {}

    def set_consent(self, patient_id: str, platform: str, active: bool) -> None:
        self._consents[(patient_id, platform)] = active

    def import_apple_health(self, patient_id: str, xml_content: str) -> int:
        active = self._consents.get((patient_id, "apple_health"), False)
        samples = parse_apple_health_xml(xml_content, patient_id=patient_id, consent_active=active)
        self._raw_samples[patient_id].extend(samples)
        return len(samples)

    def import_health_connect(self, patient_id: str, records: list[dict[str, Any]]) -> int:
        active = self._consents.get((patient_id, "health_connect"), False)
        samples = parse_health_connect_json(records, patient_id=patient_id, consent_active=active)
        self._raw_samples[patient_id].extend(samples)
        return len(samples)

    def add_raw_samples(self, samples: list[RawPhysiologicalSample]) -> int:
        for s in samples:
            self._raw_samples[s.patient_id].append(s)
        return len(samples)

    def get_latest_date_window(self, patient_id: str, days: int = 14) -> tuple[str, str] | None:
        """P17-06: Dynamically determine the patient's latest available wearable date window."""
        samples = self._raw_samples.get(patient_id, [])
        if not samples:
            return None
        latest_day = max(s.recorded_at.date() for s in samples)
        earliest_day = min(s.recorded_at.date() for s in samples)
        start_day = max(earliest_day, latest_day - timedelta(days=max(days - 1, 0)))
        return start_day.isoformat(), latest_day.isoformat()

    def aggregate_daily_trend(
        self,
        patient_id: str,
        metric: PhysioMetric,
        start_date: str,
        end_date: str,
        expected_samples_per_day: int = 4,
    ) -> list[DailyAggregatedMetric]:
        """P12-07: Produce daily aggregates across [start_date, end_date] with EXPLICIT missing gaps."""
        by_day: dict[str, list[RawPhysiologicalSample]] = defaultdict(list)
        for s in self._raw_samples.get(patient_id, []):
            if s.metric != metric:
                continue
            day_str = s.recorded_at.date().isoformat()
            by_day[day_str].append(s)

        cur = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
        unit = METRIC_UCUM_UNIT[metric]
        days: list[DailyAggregatedMetric] = []

        while cur <= end:
            d_str = cur.isoformat()
            day_samples = by_day.get(d_str, [])
            valid = [s for s in day_samples if s.quality_flag != "sensor_off_wrist"]

            if not valid:
                # Never treat missing intervals as zero or interpolated measurements!
                days.append(
                    DailyAggregatedMetric(
                        patient_id=patient_id,
                        date=d_str,
                        metric=metric,
                        unit=unit,
                        is_gap=True,
                        sample_count=0,
                        coverage_pct=0.0,
                        quality_flags=["missing_interval"],
                    )
                )
            else:
                vals = [s.value for s in valid]
                devices = sorted({f"{s.source_platform}:{s.device_name}" for s in valid})
                cov = min(100.0, round((len(valid) / max(expected_samples_per_day, 1)) * 100.0, 1))
                qflags: list[str] = []
                if cov < 50.0:
                    qflags.append("low_coverage")
                if any(s.quality_flag == "motion_artifact" for s in valid):
                    qflags.append("motion_artifact")
                days.append(
                    DailyAggregatedMetric(
                        patient_id=patient_id,
                        date=d_str,
                        metric=metric,
                        unit=unit,
                        is_gap=False,
                        sample_count=len(valid),
                        mean_value=round(sum(vals) / len(vals), 2),
                        min_value=round(min(vals), 2),
                        max_value=round(max(vals), 2),
                        sum_value=round(sum(vals), 2),
                        coverage_pct=cov,
                        device_provenance=devices,
                        quality_flags=qflags,
                    )
                )
            cur += timedelta(days=1)

        return days

    def detect_anomalies(
        self,
        patient_id: str,
        metric: PhysioMetric,
        start_date: str,
        end_date: str,
    ) -> list[PhysiologicalAnomaly]:
        """P12-08: Validate anomaly detection on daily aggregated traces (ignoring gap days)."""
        series = self.aggregate_daily_trend(patient_id, metric, start_date, end_date)
        measured = [d for d in series if not d.is_gap and d.mean_value is not None]
        if not measured:
            return []

        # P17-06: Robust median baseline over earliest preceding days (resistant to single-day outliers)
        baseline_count = 1 if len(measured) <= 2 else min(3, len(measured) - 1)
        baseline_vals = [d.mean_value for d in measured[:baseline_count] if d.mean_value is not None]
        baseline = float(median(baseline_vals))
        anomalies: list[PhysiologicalAnomaly] = []

        for d in measured:
            assert d.mean_value is not None and d.min_value is not None and d.max_value is not None
            if metric == "spo2":
                if d.min_value < 92.0:
                    anomalies.append(
                        PhysiologicalAnomaly(
                            patient_id=patient_id, date=d.date, metric=metric, severity="urgent_red_flag",
                            baseline_value=round(baseline, 1), observed_value=d.min_value, unit=d.unit,
                            description=f"Urgent nocturnal SpO2 below 92% ({d.min_value}% vs baseline {baseline:.1f}%).",
                            device_provenance=d.device_provenance,
                        )
                    )
                elif d.min_value < 94.0 or (baseline - d.min_value) >= 3.0:
                    anomalies.append(
                        PhysiologicalAnomaly(
                            patient_id=patient_id, date=d.date, metric=metric, severity="warning",
                            baseline_value=round(baseline, 1), observed_value=d.min_value, unit=d.unit,
                            description=f"Nocturnal SpO2 dip to {d.min_value}% (baseline {baseline:.1f}%).",
                            device_provenance=d.device_provenance,
                        )
                    )
            elif metric == "heart_rate" and (d.mean_value - baseline) >= 10.0:
                anomalies.append(
                    PhysiologicalAnomaly(
                        patient_id=patient_id, date=d.date, metric=metric, severity="warning",
                        baseline_value=round(baseline, 1), observed_value=d.mean_value, unit=d.unit,
                        description=f"Resting heart rate elevated +{d.mean_value - baseline:.1f} bpm above baseline ({baseline:.1f} bpm).",
                        device_provenance=d.device_provenance,
                    )
                )
            elif metric == "systolic_bp" and d.max_value >= 140.0:
                anomalies.append(
                    PhysiologicalAnomaly(
                        patient_id=patient_id, date=d.date, metric=metric, severity="warning",
                        baseline_value=round(baseline, 1), observed_value=d.max_value, unit=d.unit,
                        description=f"Elevated systolic blood pressure ({d.max_value} mmHg).",
                        device_provenance=d.device_provenance,
                    )
                )
            elif metric == "blood_glucose" and (d.max_value >= 180.0 or d.min_value < 70.0):
                anomalies.append(
                    PhysiologicalAnomaly(
                        patient_id=patient_id, date=d.date, metric=metric,
                        severity="urgent_red_flag" if d.min_value < 54.0 else "warning",
                        baseline_value=round(baseline, 1),
                        observed_value=d.min_value if d.min_value < 70.0 else d.max_value,
                        unit=d.unit,
                        description=f"Out-of-range blood glucose ({d.min_value}–{d.max_value} mg/dL).",
                        device_provenance=d.device_provenance,
                    )
                )
        return anomalies

    def export_daily_fhir_observations(
        self,
        patient_id: str,
        metric: PhysioMetric,
        start_date: str,
        end_date: str,
    ) -> list[Observation]:
        """P12-09: Write ONLY aggregated non-gap daily summaries into FHIR R4 Observations."""
        loinc_key = METRIC_TO_LOINC_KEY.get(metric)
        if not loinc_key:
            return []
        series = self.aggregate_daily_trend(patient_id, metric, start_date, end_date)
        observations: list[Observation] = []
        for d in series:
            if d.is_gap or d.mean_value is None:
                continue  # Never emit FHIR Observations for missing gap intervals!
            val = d.min_value if metric == "spo2" and d.min_value is not None else d.mean_value
            note = (
                f"Aggregated daily {metric} (n={d.sample_count}, coverage={d.coverage_pct}%, "
                f"devices={', '.join(d.device_provenance)}, flags={d.quality_flags or ['ok']})"
            )
            observations.append(
                build_observation(
                    obs_id=f"OBS-WEAR-{patient_id}-{metric.upper()}-{d.date.replace('-', '')}",
                    patient_id=patient_id,
                    loinc_key=loinc_key,
                    value=val,
                    effective_datetime=f"{d.date}T06:00:00+05:30",
                    note_text=note,
                )
            )
        return observations


def create_wearables_router(service: WearableMemoryService) -> APIRouter:
    """P12-09: Scoped FastAPI router exposing wearable trends and detected anomalies."""
    router = APIRouter(prefix="/v1", tags=["wearables"])

    @router.get("/patients/{patient_id}/wearables/trends")
    def get_wearable_trends(
        patient_id: str,
        metric: PhysioMetric,
        start_date: str,
        end_date: str,
    ) -> dict[str, Any]:
        days = service.aggregate_daily_trend(patient_id, metric, start_date, end_date)
        anomalies = service.detect_anomalies(patient_id, metric, start_date, end_date)
        return {
            "patient_id": patient_id,
            "metric": metric,
            "days": [d.model_dump() for d in days],
            "gap_days": [d.date for d in days if d.is_gap],
            "anomalies": [a.model_dump() for a in anomalies],
        }

    return router
