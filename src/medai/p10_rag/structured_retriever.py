"""P10-01: Layer 1 Exact Structured FHIR R4 & SQL Retrieval for Facts and Dated Lab Trends."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class StructuredFact(BaseModel):
    record_id: str
    resource_type: str
    patient_id: str
    event_date: str | None = None
    summary: str
    status: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class LabTrendSeries(BaseModel):
    test_name: str
    loinc_code: str | None = None
    unit: str
    points: list[tuple[str, float, str]]  # (date, value, record_id)
    delta: float | None = None
    direction: str = "single_point"


def _date_prefix(val: str | None) -> str | None:
    if not val:
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})", val)
    return m.group(1) if m else None


class StructuredFhirRetriever:
    """Deterministic Layer 1 retriever over FHIR R4 Bundles (no vectors, exact dates/statuses/units)."""

    def __init__(self) -> None:
        self._resources_by_patient: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._purchases_by_patient: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def load_bundle_file(
        self,
        bundle_path: Path,
        *,
        patient_id_override: str | None = None,
        purchases_path: Path | None = None,
    ) -> str:
        bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
        resources = [e["resource"] for e in bundle.get("entry", []) if isinstance(e, dict) and "resource" in e]
        pid = patient_id_override
        if not pid:
            for r in resources:
                if r.get("resourceType") == "Patient" and r.get("id"):
                    pid = r["id"]
                    break
        if not pid:
            raise ValueError(f"No Patient resource found in {bundle_path}")

        self._resources_by_patient[pid].extend(resources)
        if purchases_path and purchases_path.exists():
            self._purchases_by_patient[pid].extend(json.loads(purchases_path.read_text(encoding="utf-8")))
        return pid

    def get_medications(self, patient_id: str, include_stopped: bool = True) -> list[StructuredFact]:
        out: list[StructuredFact] = []
        for r in self._resources_by_patient.get(patient_id, []):
            if r.get("resourceType") != "MedicationStatement":
                continue
            status = r.get("status", "unknown")
            if not include_stopped and status != "active":
                continue
            med = (r.get("medicationCodeableConcept") or {}).get("text", "Medication")
            period = r.get("effectivePeriod") or {}
            start = _date_prefix(period.get("start"))
            end = _date_prefix(period.get("end"))
            reasons = [sr.get("text", "") for sr in (r.get("statusReason") or []) if sr.get("text")]
            summary = f"{med} ({status}, start={start}" + (f", end={end}" if end else "") + ")"
            if reasons:
                summary += f" — stopped reason: {', '.join(reasons)}"
            out.append(
                StructuredFact(
                    record_id=f"MedicationStatement/{r.get('id')}",
                    resource_type="MedicationStatement",
                    patient_id=patient_id,
                    event_date=start,
                    summary=summary,
                    status=status,
                    details={"end_date": end, "stop_reason": reasons},
                )
            )
        return sorted(out, key=lambda f: f.event_date or "", reverse=True)

    def get_conditions(self, patient_id: str) -> list[StructuredFact]:
        out: list[StructuredFact] = []
        for r in self._resources_by_patient.get(patient_id, []):
            if r.get("resourceType") != "Condition":
                continue
            code = r.get("code") or {}
            text = code.get("text") or ((code.get("coding") or [{}])[0].get("display", "Condition"))
            status = ((r.get("clinicalStatus") or {}).get("coding") or [{}])[0].get("code", "unknown")
            onset = _date_prefix(r.get("onsetDateTime"))
            out.append(
                StructuredFact(
                    record_id=f"Condition/{r.get('id')}",
                    resource_type="Condition",
                    patient_id=patient_id,
                    event_date=onset,
                    summary=f"{text} ({status}, onset={onset})",
                    status=status,
                )
            )
        return sorted(out, key=lambda f: f.event_date or "")

    def get_allergies(self, patient_id: str) -> list[StructuredFact]:
        out: list[StructuredFact] = []
        for r in self._resources_by_patient.get(patient_id, []):
            if r.get("resourceType") != "AllergyIntolerance":
                continue
            sub = (r.get("code") or {}).get("text") or (
                ((r.get("code") or {}).get("coding") or [{}])[0].get("display", "Allergy")
            )
            rec_date = _date_prefix(r.get("recordedDate"))
            out.append(
                StructuredFact(
                    record_id=f"AllergyIntolerance/{r.get('id')}",
                    resource_type="AllergyIntolerance",
                    patient_id=patient_id,
                    event_date=rec_date,
                    summary=f"Allergy: {sub}",
                    status="active",
                )
            )
        return out

    def get_lab_trends(self, patient_id: str, test_filter: str | None = None) -> list[LabTrendSeries]:
        grouped: dict[tuple[str, str], list[tuple[str, float, str, str | None]]] = defaultdict(list)
        for r in self._resources_by_patient.get(patient_id, []):
            if r.get("resourceType") != "Observation":
                continue
            vq = r.get("valueQuantity")
            if not vq or vq.get("value") is None:
                continue
            code = r.get("code") or {}
            name = code.get("text") or ((code.get("coding") or [{}])[0].get("display", "Lab"))
            loinc = ((code.get("coding") or [{}])[0].get("code"))
            if test_filter and test_filter.lower() not in name.lower() and test_filter != loinc:
                continue
            unit = str(vq.get("unit", ""))
            eff = _date_prefix(r.get("effectiveDateTime")) or ""
            grouped[(name, unit)].append((eff, float(vq["value"]), f"Observation/{r.get('id')}", loinc))

        trends: list[LabTrendSeries] = []
        for (name, unit), pts in grouped.items():
            pts_sorted = sorted(pts, key=lambda x: x[0])
            loinc_code = pts_sorted[-1][3]
            clean_pts = [(d, v, rid) for d, v, rid, _ in pts_sorted]
            delta: float | None = None
            direction = "single_point"
            if len(clean_pts) >= 2:
                delta = round(clean_pts[-1][1] - clean_pts[0][1], 3)
                direction = "increasing" if delta > 0 else ("decreasing" if delta < 0 else "stable")
            trends.append(
                LabTrendSeries(
                    test_name=name,
                    loinc_code=loinc_code,
                    unit=unit,
                    points=clean_pts,
                    delta=delta,
                    direction=direction,
                )
            )
        return trends

    def get_purchases(self, patient_id: str) -> list[StructuredFact]:
        out: list[StructuredFact] = []
        for p in self._purchases_by_patient.get(patient_id, []):
            pid = p.get("id") or p.get("purchase_id", "buy")
            pdate = _date_prefix(p.get("purchased_at"))
            prod = p.get("product_as_printed") or p.get("printed_product_name", "Product")
            use_conf = bool(p.get("use_confirmed", False))
            out.append(
                StructuredFact(
                    record_id=pid,
                    resource_type="PurchaseRecord",
                    patient_id=patient_id,
                    event_date=pdate,
                    summary=f"{prod} purchased {pdate} ({'use confirmed' if use_conf else 'use unconfirmed'})",
                    status="confirmed" if use_conf else "unconfirmed",
                    details={"use_confirmed": use_conf, "reported_symptom": p.get("reported_symptom")},
                )
            )
        return sorted(out, key=lambda f: f.event_date or "", reverse=True)
