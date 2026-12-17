"""Clinical trajectory deterioration analytics & evidence-cited pre-visit consultation prep."""

from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from medai.p07_medicine.clinical_calculators import (
    CalculationResult,
    calc_eag_from_hba1c,
    calc_egfr_ckd_epi_2021,
)
from medai.p07_medicine.resolver import VersionedProductCatalog
from medai.p11_memory.manager import ContextualMemoryManager


class TrajectoryAlert(BaseModel):
    alert_id: str
    category: Literal["renal_aki", "ckd_progression", "glycemic_worsening", "cardiovascular_trend", "medication_monitoring"]
    severity: Literal["high", "moderate", "informational"]
    title: str
    evidence_summary: str
    cited_dates: list[str] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


class ClinicalAnalyticsReport(BaseModel):
    patient_id: str
    trajectory_alerts: list[TrajectoryAlert] = Field(default_factory=list)
    derived_scores: list[CalculationResult] = Field(default_factory=list)
    missing_monitoring_checks: list[str] = Field(default_factory=list)


class PreVisitPrepReport(BaseModel):
    patient_id: str
    generated_for_discussion_only: bool = True
    summary_highlights: list[str] = Field(default_factory=list)
    active_medications_to_verify: list[dict[str, Any]] = Field(default_factory=list)
    unconfirmed_purchases_to_clarify: list[dict[str, Any]] = Field(default_factory=list)
    trajectory_alerts: list[TrajectoryAlert] = Field(default_factory=list)
    derived_scores: list[CalculationResult] = Field(default_factory=list)
    suggested_questions_for_doctor: list[str] = Field(default_factory=list)


def _compute_age_years(birth_date_str: str | None, reference_day: date | None = None) -> float | None:
    if not birth_date_str or len(birth_date_str) < 10:
        return None
    try:
        dob = date.fromisoformat(birth_date_str[:10])
    except ValueError:
        return None
    ref = reference_day or date.today()
    return round((ref - dob).days / 365.25, 1)


def analyze_clinical_trajectories(
    mem: ContextualMemoryManager,
    patient_id: str,
) -> ClinicalAnalyticsReport:
    """Compute deterministic KDIGO renal, glycemic, cardiovascular, and monitoring trajectory alerts."""
    ips = mem.get_ips(patient_id)
    demo = mem._demographics.get(patient_id, {})
    age_years = _compute_age_years(demo.get("birthDate") or demo.get("birth_date"))
    sex = demo.get("gender") or demo.get("sex")

    alerts: list[TrajectoryAlert] = []
    derived_scores: list[CalculationResult] = []
    missing_checks: list[str] = []

    latest_creat: float | None = None
    latest_hba1c: float | None = None
    has_egfr = False

    for traj in ips.lab_trajectories:
        t_low = traj.test_name.lower()
        pts = sorted(traj.values, key=lambda x: x[0])
        if not pts:
            continue

        # 1. Serum Creatinine -> KDIGO AKI (>=0.3 mg/dL in <=48h or >=1.5x baseline)
        if "creatinine" in t_low and "egfr" not in t_low:
            latest_creat = float(pts[-1][1])
            if len(pts) >= 2:
                prev_d_s, prev_v = pts[-2]
                curr_d_s, curr_v = pts[-1]
                delta = round(curr_v - prev_v, 3)
                ratio = round(curr_v / max(prev_v, 0.01), 2)
                try:
                    gap_days = (date.fromisoformat(curr_d_s[:10]) - date.fromisoformat(prev_d_s[:10])).days
                except ValueError:
                    gap_days = 999
                if (gap_days <= 2 and delta >= 0.3) or ratio >= 1.5:
                    alerts.append(
                        TrajectoryAlert(
                            alert_id=f"KDIGO-AKI-{curr_d_s}",
                            category="renal_aki",
                            severity="high",
                            title="Potential KDIGO Acute Kidney Injury Creatinine Rise",
                            evidence_summary=(
                                f"{traj.test_name} rose from {prev_v:g} ({prev_d_s}) to {curr_v:g} {traj.unit} "
                                f"({curr_d_s}; +{delta:g}, {ratio}x baseline). Review nephrotoxic drugs & hydration."
                            ),
                            cited_dates=[prev_d_s, curr_d_s],
                            metrics={"prev_value": prev_v, "curr_value": curr_v, "delta": delta, "ratio": ratio},
                        )
                    )
                elif delta >= 0.25:
                    alerts.append(
                        TrajectoryAlert(
                            alert_id=f"CREAT-UPWARD-{curr_d_s}",
                            category="ckd_progression",
                            severity="moderate",
                            title="Upward Serum Creatinine Trend",
                            evidence_summary=(
                                f"{traj.test_name} increased from {prev_v:g} ({prev_d_s}) to {curr_v:g} {traj.unit} ({curr_d_s})."
                            ),
                            cited_dates=[prev_d_s, curr_d_s],
                            metrics={"prev_value": prev_v, "curr_value": curr_v, "delta": delta},
                        )
                    )

        # 2. eGFR annualized decline (>5 mL/min/1.73m2/year per KDIGO rapid progression)
        if "egfr" in t_low:
            has_egfr = True
            if len(pts) >= 2:
                first_d_s, first_v = pts[0]
                last_d_s, last_v = pts[-1]
                try:
                    days = (date.fromisoformat(last_d_s[:10]) - date.fromisoformat(first_d_s[:10])).days
                except ValueError:
                    days = 0
                if days >= 30:
                    annual_slope = round(((last_v - first_v) / days) * 365.25, 2)
                    if annual_slope <= -5.0:
                        alerts.append(
                            TrajectoryAlert(
                                alert_id=f"CKD-RAPID-DECLINE-{last_d_s}",
                                category="ckd_progression",
                                severity="high",
                                title="Rapid eGFR Decline (>5 mL/min/1.73m2/yr)",
                                evidence_summary=(
                                    f"eGFR declined from {first_v:g} ({first_d_s}) to {last_v:g} ({last_d_s}), "
                                    f"annualized slope {annual_slope:g} mL/min/1.73m2/yr."
                                ),
                                cited_dates=[first_d_s, last_d_s],
                                metrics={"annual_slope": annual_slope, "latest_egfr": last_v},
                            )
                        )

        # 3. HbA1c glycemic trend
        if "hba1c" in t_low:
            latest_hba1c = float(pts[-1][1])
            if len(pts) >= 2:
                prev_d_s, prev_v = pts[-2]
                curr_d_s, curr_v = pts[-1]
                if curr_v - prev_v >= 0.5 or curr_v >= 8.0:
                    alerts.append(
                        TrajectoryAlert(
                            alert_id=f"HBA1C-TREND-{curr_d_s}",
                            category="glycemic_worsening",
                            severity="moderate" if curr_v < 9.0 else "high",
                            title="Suboptimal or Worsening Glycemic Control (HbA1c)",
                            evidence_summary=(
                                f"HbA1c moved from {prev_v:g}% ({prev_d_s}) to {curr_v:g}% ({curr_d_s})."
                            ),
                            cited_dates=[prev_d_s, curr_d_s],
                            metrics={"prev_hba1c": prev_v, "curr_hba1c": curr_v},
                        )
                    )
            elif latest_hba1c >= 7.5:
                alerts.append(
                    TrajectoryAlert(
                        alert_id=f"HBA1C-ELEVATED-{pts[-1][0]}",
                        category="glycemic_worsening",
                        severity="moderate",
                        title="Elevated HbA1c Reading",
                        evidence_summary=f"Latest HbA1c is {latest_hba1c:g}% on {pts[-1][0]}.",
                        cited_dates=[pts[-1][0]],
                        metrics={"curr_hba1c": latest_hba1c},
                    )
                )

        # 4. LDL cholesterol elevation
        if "ldl" in t_low and float(pts[-1][1]) >= 130.0:
            alerts.append(
                TrajectoryAlert(
                    alert_id=f"LDL-ELEVATED-{pts[-1][0]}",
                    category="cardiovascular_trend",
                    severity="informational",
                    title="Elevated LDL Cholesterol",
                    evidence_summary=f"Latest LDL cholesterol is {pts[-1][1]:g} {traj.unit} on {pts[-1][0]}.",
                    cited_dates=[pts[-1][0]],
                    metrics={"latest_ldl": pts[-1][1]},
                )
            )

    # Derived deterministic scores from verified labs + demographics
    if latest_creat is not None:
        egfr_calc = calc_egfr_ckd_epi_2021(
            serum_creatinine_mg_dl=latest_creat,
            age_years=age_years,
            sex=sex,
        )
        derived_scores.append(egfr_calc)
    if latest_hba1c is not None:
        derived_scores.append(calc_eag_from_hba1c(hba1c_pct=latest_hba1c))

    # Medication-driven missing monitoring checks
    active_med_names = " ".join(m.name.lower() for m in ips.active_medications)
    active_cond_names = " ".join(c.display.lower() for c in ips.active_conditions)
    if (
        any(k in active_med_names for k in ("metformin", "glycomet", "enalapril", "envas", "ramipril", "telmisartan"))
        and latest_creat is None
        and not has_egfr
    ):
        missing_checks.append("No recent Serum Creatinine or eGFR on record for renal-cleared/RAAS medication.")
    if "diabetes" in active_cond_names and latest_hba1c is None:
        missing_checks.append("No recent HbA1c measurement on record for documented diabetes.")

    return ClinicalAnalyticsReport(
        patient_id=patient_id,
        trajectory_alerts=alerts,
        derived_scores=derived_scores,
        missing_monitoring_checks=missing_checks,
    )


def build_pre_visit_prep(
    mem: ContextualMemoryManager,
    catalog: VersionedProductCatalog,
    patient_id: str,
) -> PreVisitPrepReport:
    """Generate a structured, evidence-cited pre-visit consultation preparation brief."""
    ips = mem.get_ips(patient_id)
    analytics = analyze_clinical_trajectories(mem, patient_id)
    questions: list[str] = []
    highlights: list[str] = []

    highlights.append(
        f"Active conditions: {len(ips.active_conditions)} | Active medications: {len(ips.active_medications)} | "
        f"Documented allergies: {len(ips.allergies)} | Unconfirmed receipts: {len(ips.unconfirmed_purchases)}"
    )

    active_meds_view = [
        {
            "record_id": m.record_id,
            "name": m.name,
            "start_date": m.start_date,
            "ingredients": m.ingredients,
        }
        for m in ips.active_medications
    ]
    unconfirmed_view = [
        {
            "purchase_id": p.purchase_id,
            "product_name": p.product_name,
            "purchased_date": p.purchased_date,
            "use_confirmed": False,
        }
        for p in ips.unconfirmed_purchases
    ]

    for alert in analytics.trajectory_alerts:
        questions.append(
            f"Regarding '{alert.title}' ({alert.evidence_summary}): does my current treatment or monitoring plan need adjustment?"
        )

    for pur in ips.unconfirmed_purchases[:2]:
        questions.append(
            f"I have a pharmacy receipt for {pur.product_name} ({pur.purchased_date}) marked unconfirmed — should I clarify whether it is safe with my current prescriptions?"
        )

    for stopped in ips.stopped_medications[:2]:
        questions.append(
            f"My record shows {stopped.name} was previously stopped ({stopped.stop_reason or 'reason documented'}) — should we avoid restarting medications in the same class?"
        )

    for miss in analytics.missing_monitoring_checks[:2]:
        questions.append(f"Should we order updated baseline labs? ({miss})")

    if not questions:
        questions.append(
            "Are my current medications, doses, and routine monitoring labs up to date for my next follow-up interval?"
        )

    _ = catalog
    return PreVisitPrepReport(
        patient_id=patient_id,
        summary_highlights=highlights,
        active_medications_to_verify=active_meds_view,
        unconfirmed_purchases_to_clarify=unconfirmed_view,
        trajectory_alerts=analytics.trajectory_alerts,
        derived_scores=analytics.derived_scores,
        suggested_questions_for_doctor=questions[:6],
    )
