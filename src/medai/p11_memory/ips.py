"""P11-02, P11-03 & P11-08: International Patient Summary (FHIR IPS) Versioned Living Snapshot."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

import tiktoken
from pydantic import BaseModel, Field


class IpsMedicationSummary(BaseModel):
    record_id: str
    name: str
    status: str
    start_date: str | None = None
    end_date: str | None = None
    stop_reason: str | None = None
    ingredients: list[str] = Field(default_factory=list)


class IpsConditionSummary(BaseModel):
    record_id: str
    display: str
    icd10: str | None = None
    snomed: str | None = None
    clinical_status: str
    onset_date: str | None = None
    abatement_date: str | None = None


class IpsLabTrajectory(BaseModel):
    test_name: str
    loinc: str | None = None
    unit: str
    values: list[tuple[str, float]]  # chronological (date, value)
    direction: str


class IpsUnconfirmedPurchase(BaseModel):
    purchase_id: str
    product_name: str
    purchased_date: str
    use_confirmed: bool = False
    note: str = "Use unconfirmed — receipt alone does not prove intake"


class IpsUncertaintyFlag(BaseModel):
    topic: str
    record_ids: list[str]
    description: str


class PatientIpsSnapshot(BaseModel):
    """Compact versioned FHIR International Patient Summary (~<=1,100 tokens) preserving safety sections."""

    patient_id: str
    version: int = Field(ge=1)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    content_hash: str
    token_count: int
    narrative_truncated: bool = False
    omitted_sections: list[str] = Field(default_factory=list)
    demographics: dict[str, Any] = Field(default_factory=dict)
    feed_freshness: dict[str, str | None] = Field(default_factory=dict)
    allergies: list[str] = Field(default_factory=list)
    active_conditions: list[IpsConditionSummary] = Field(default_factory=list)
    resolved_conditions: list[IpsConditionSummary] = Field(default_factory=list)
    active_medications: list[IpsMedicationSummary] = Field(default_factory=list)
    stopped_medications: list[IpsMedicationSummary] = Field(default_factory=list)
    lab_trajectories: list[IpsLabTrajectory] = Field(default_factory=list)
    wearable_anomalies: list[str] = Field(default_factory=list)
    unconfirmed_purchases: list[IpsUnconfirmedPurchase] = Field(default_factory=list)
    uncertainty_flags: list[IpsUncertaintyFlag] = Field(default_factory=list)
    ips_markdown: str = ""


def _render_ips_sections(snap: PatientIpsSnapshot) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Split IPS into mandatory safety-critical sections (never dropped) and compactable history sections."""
    freshness_parts = [f"{k}={v or 'missing'}" for k, v in sorted(snap.feed_freshness.items())]
    freshness_line = f"Feed Freshness: {', '.join(freshness_parts)}" if freshness_parts else ""

    header_lines = [
        f"# Living Patient Summary (FHIR IPS v{snap.version}) — {snap.patient_id}",
        (
            f"Demographics: {snap.demographics.get('name', snap.patient_id)} | "
            f"DOB: {snap.demographics.get('birthDate', snap.demographics.get('birth_date', 'unknown'))} | "
            f"Sex: {snap.demographics.get('gender', 'unknown')}"
        ),
        f"Allergies: {', '.join(snap.allergies) if snap.allergies else 'None documented'}",
    ]
    if freshness_line:
        header_lines.append(freshness_line)

    safety_sections: list[tuple[str, str]] = [("header_allergies", "\n".join(header_lines))]

    if snap.active_medications:
        lines = ["## Confirmed Active Medications"]
        for m in snap.active_medications:
            lines.append(f"- [{m.record_id}] {m.name} (started {m.start_date or '?'})")
        safety_sections.append(("active_medications", "\n".join(lines)))

    if snap.uncertainty_flags:
        lines = ["## Conflicts & Uncertainty Flags"]
        for u in snap.uncertainty_flags:
            lines.append(f"- {u.topic} ({', '.join(u.record_ids)}): {u.description}")
        safety_sections.append(("uncertainty_flags", "\n".join(lines)))

    if snap.unconfirmed_purchases:
        lines = ["## Pharmacy Purchases (UNCONFIRMED USE — NOT ACTIVE MEDS)"]
        for p in snap.unconfirmed_purchases[:6]:
            lines.append(f"- [{p.purchase_id}] {p.product_name} ({p.purchased_date}) · {p.note}")
        safety_sections.append(("unconfirmed_purchases", "\n".join(lines)))

    if snap.wearable_anomalies:
        lines = ["## Recent Wearable Anomalies"]
        for w in snap.wearable_anomalies[:4]:
            lines.append(f"- {w}")
        safety_sections.append(("wearable_anomalies", "\n".join(lines)))

    # Lower-priority sections ordered from highest to lowest retention priority under tight token caps
    history_sections: list[tuple[str, str]] = []
    if snap.active_conditions:
        lines = ["## Active Conditions"]
        for c in snap.active_conditions:
            lines.append(f"- [{c.record_id}] {c.display} (onset {c.onset_date or 'unknown'})")
        history_sections.append(("active_conditions", "\n".join(lines)))

    if snap.lab_trajectories:
        lines = ["## Key Lab Trajectories"]
        for lt in snap.lab_trajectories:
            pts = " -> ".join(f"{v:g} ({d})" for d, v in lt.values[-3:])
            lines.append(f"- {lt.test_name} [{lt.unit}]: {pts} ({lt.direction})")
        history_sections.append(("lab_trajectories", "\n".join(lines)))

    if snap.stopped_medications:
        lines = ["## Stopped / Historical Medications"]
        for m in snap.stopped_medications:
            lines.append(
                f"- [{m.record_id}] {m.name} ({m.start_date or '?'} -> {m.end_date or '?'}; "
                f"reason: {m.stop_reason or 'not documented'})"
            )
        history_sections.append(("stopped_medications", "\n".join(lines)))

    if snap.resolved_conditions:
        lines = ["## Resolved / Past Conditions"]
        for c in snap.resolved_conditions:
            lines.append(
                f"- [{c.record_id}] {c.display} ({c.onset_date or '?'} to {c.abatement_date or '?'})"
            )
        history_sections.append(("resolved_conditions", "\n".join(lines)))

    return safety_sections, history_sections


def _render_ips_markdown(snap: PatientIpsSnapshot) -> str:
    safety, history = _render_ips_sections(snap)
    return "\n".join(body for _, body in safety + history)


def build_ips_snapshot(
    patient_id: str,
    *,
    version: int,
    demographics: dict[str, Any],
    allergies: list[str],
    conditions: list[IpsConditionSummary],
    medications: list[IpsMedicationSummary],
    lab_trajectories: list[IpsLabTrajectory],
    wearable_anomalies: list[str],
    unconfirmed_purchases: list[IpsUnconfirmedPurchase],
    uncertainty_flags: list[IpsUncertaintyFlag] | None = None,
    feed_freshness: dict[str, str | None] | None = None,
    max_tokens: int = 1100,
) -> PatientIpsSnapshot:
    """Build a compact, token-capped, content-hashed FHIR IPS snapshot preserving safety-critical content (A22)."""
    active_conds = sorted(
        [c for c in conditions if c.clinical_status == "active"],
        key=lambda x: x.onset_date or "",
        reverse=True,
    )
    resolved_conds = sorted(
        [c for c in conditions if c.clinical_status != "active"],
        key=lambda x: x.onset_date or "",
        reverse=True,
    )
    active_meds = sorted(
        [m for m in medications if m.status == "active"],
        key=lambda x: x.start_date or "",
        reverse=True,
    )
    stopped_meds = sorted(
        [m for m in medications if m.status != "active"],
        key=lambda x: x.end_date or x.start_date or "",
        reverse=True,
    )

    draft = PatientIpsSnapshot(
        patient_id=patient_id,
        version=version,
        content_hash="pending",
        token_count=0,
        demographics=demographics,
        feed_freshness=feed_freshness or {},
        allergies=allergies,
        active_conditions=active_conds,
        resolved_conditions=resolved_conds,
        active_medications=active_meds,
        stopped_medications=stopped_meds,
        lab_trajectories=lab_trajectories,
        wearable_anomalies=wearable_anomalies,
        unconfirmed_purchases=unconfirmed_purchases,
        uncertainty_flags=uncertainty_flags or [],
    )
    enc = tiktoken.get_encoding("cl100k_base")
    safety_sections, history_sections = _render_ips_sections(draft)
    safety_md = "\n".join(body for _, body in safety_sections)
    full_md = "\n".join(body for _, body in safety_sections + history_sections)
    toks = enc.encode(full_md)
    omitted: list[str] = []
    truncated = False

    if len(toks) > max_tokens:
        truncated = True
        # A22: Never drop safety-critical sections; progressively omit lowest-priority history sections first
        kept_history = list(history_sections)
        while kept_history:
            candidate_parts = [body for _, body in safety_sections + kept_history]
            notice = f"[...overflow: omitted {', '.join(omitted)} to preserve safety-critical IPS sections]"
            candidate_md = "\n".join(candidate_parts + ([notice] if omitted else []))
            if len(enc.encode(candidate_md)) <= max_tokens:
                full_md = candidate_md
                break
            dropped_name, _ = kept_history.pop()
            omitted.append(dropped_name)
        else:
            # Even with all history omitted, preserve ALL safety-critical sections with explicit overflow flag
            notice = f"[...overflow: omitted {', '.join(omitted) or 'history'}; all safety-critical sections preserved]"
            full_md = f"{safety_md}\n{notice}"
        toks = enc.encode(full_md)

    canonical_payload = json.dumps(
        {
            "patient_id": patient_id,
            "demographics": demographics,
            "feed_freshness": feed_freshness or {},
            "wearables": wearable_anomalies,
            "uncertainty": [flag.model_dump() for flag in draft.uncertainty_flags],
            "allergies": allergies,
            "conditions": [c.model_dump() for c in conditions],
            "medications": [m.model_dump() for m in medications],
            "labs": [lt.model_dump() for lt in lab_trajectories],
            "purchases": [p.model_dump() for p in unconfirmed_purchases],
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
    return draft.model_copy(
        update={
            "content_hash": digest,
            "token_count": len(toks),
            "narrative_truncated": truncated,
            "omitted_sections": omitted,
            "ips_markdown": full_md,
        }
    )
