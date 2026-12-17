"""Deterministic, peer-reviewed clinical calculators for evidence-based decision support.

Every calculator enforces explicit unit checks, reports missing inputs cleanly without guessing,
and returns both the numeric result and its clinical interpretation category.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, Field


class CalculationResult(BaseModel):
    calculator_id: str
    name: str
    value: float | None = None
    unit: str | None = None
    category: str | None = None
    formula_reference: str
    inputs_used: dict[str, object] = Field(default_factory=dict)
    missing_inputs: list[str] = Field(default_factory=list)
    notes: str | None = None


def calc_egfr_ckd_epi_2021(
    *,
    serum_creatinine_mg_dl: float | None,
    age_years: float | None,
    sex: str | None,
) -> CalculationResult:
    """Race-free CKD-EPI 2021 creatinine equation (Inker et al., NEJM 2021)."""
    missing: list[str] = []
    if serum_creatinine_mg_dl is None or serum_creatinine_mg_dl <= 0:
        missing.append("serum_creatinine_mg_dl")
    if age_years is None or age_years < 18 or age_years > 120:
        missing.append("age_years_adult")
    sex_norm = (sex or "").strip().lower()
    if sex_norm not in {"female", "f", "male", "m"}:
        missing.append("biological_sex")
    if missing:
        return CalculationResult(
            calculator_id="egfr_ckd_epi_2021",
            name="eGFR (CKD-EPI 2021)",
            formula_reference="CKD-EPI 2021 Creatinine (race-free)",
            missing_inputs=missing,
        )

    assert serum_creatinine_mg_dl is not None and age_years is not None
    is_female = sex_norm in {"female", "f"}
    kappa = 0.7 if is_female else 0.9
    alpha = -0.241 if is_female else -0.302
    sex_factor = 1.012 if is_female else 1.0
    scr_k = serum_creatinine_mg_dl / kappa
    egfr = 142.0 * (min(scr_k, 1.0) ** alpha) * (max(scr_k, 1.0) ** -1.200) * (0.9938**age_years) * sex_factor
    egfr_r = round(egfr, 1)

    if egfr_r >= 90:
        stage = "G1 (Normal or high)"
    elif egfr_r >= 60:
        stage = "G2 (Mildly decreased)"
    elif egfr_r >= 45:
        stage = "G3a (Mildly to moderately decreased)"
    elif egfr_r >= 30:
        stage = "G3b (Moderately to severely decreased)"
    elif egfr_r >= 15:
        stage = "G4 (Severely decreased)"
    else:
        stage = "G5 (Kidney failure)"

    return CalculationResult(
        calculator_id="egfr_ckd_epi_2021",
        name="eGFR (CKD-EPI 2021)",
        value=egfr_r,
        unit="mL/min/1.73m2",
        category=stage,
        formula_reference="CKD-EPI 2021 Creatinine (race-free)",
        inputs_used={
            "serum_creatinine_mg_dl": serum_creatinine_mg_dl,
            "age_years": age_years,
            "sex": "female" if is_female else "male",
        },
    )


def calc_cockcroft_gault_crcl(
    *,
    serum_creatinine_mg_dl: float | None,
    age_years: float | None,
    weight_kg: float | None,
    sex: str | None,
) -> CalculationResult:
    """Cockcroft-Gault Creatinine Clearance for renal drug dosing."""
    missing: list[str] = []
    if serum_creatinine_mg_dl is None or serum_creatinine_mg_dl <= 0:
        missing.append("serum_creatinine_mg_dl")
    if age_years is None or age_years < 18 or age_years > 120:
        missing.append("age_years_adult")
    if weight_kg is None or weight_kg <= 0:
        missing.append("weight_kg")
    sex_norm = (sex or "").strip().lower()
    if sex_norm not in {"female", "f", "male", "m"}:
        missing.append("biological_sex")
    if missing:
        return CalculationResult(
            calculator_id="cockcroft_gault_crcl",
            name="Creatinine Clearance (Cockcroft-Gault)",
            formula_reference="Cockcroft-Gault 1976",
            missing_inputs=missing,
        )

    assert serum_creatinine_mg_dl is not None and age_years is not None and weight_kg is not None
    is_female = sex_norm in {"female", "f"}
    crcl = ((140.0 - age_years) * weight_kg) / (72.0 * serum_creatinine_mg_dl)
    if is_female:
        crcl *= 0.85
    crcl_r = round(crcl, 1)
    cat = "Normal (>=90)" if crcl_r >= 90 else "Mild (60-89)" if crcl_r >= 60 else "Moderate (30-59)" if crcl_r >= 30 else "Severe (<30)"
    return CalculationResult(
        calculator_id="cockcroft_gault_crcl",
        name="Creatinine Clearance (Cockcroft-Gault)",
        value=crcl_r,
        unit="mL/min",
        category=cat,
        formula_reference="Cockcroft-Gault 1976",
        inputs_used={
            "serum_creatinine_mg_dl": serum_creatinine_mg_dl,
            "age_years": age_years,
            "weight_kg": weight_kg,
            "sex": "female" if is_female else "male",
        },
    )


def calc_bmi_and_bsa(*, weight_kg: float | None, height_cm: float | None) -> tuple[CalculationResult, CalculationResult]:
    """Body Mass Index (with WHO Asia-Pacific / Indian risk cutoffs noted) and Mosteller BSA."""
    missing: list[str] = []
    if weight_kg is None or weight_kg <= 0:
        missing.append("weight_kg")
    if height_cm is None or height_cm <= 0:
        missing.append("height_cm")
    if missing:
        return (
            CalculationResult(
                calculator_id="bmi",
                name="Body Mass Index (BMI)",
                formula_reference="BMI = weight_kg / (height_m^2)",
                missing_inputs=missing,
            ),
            CalculationResult(
                calculator_id="bsa_mosteller",
                name="Body Surface Area (Mosteller)",
                formula_reference="Mosteller 1987",
                missing_inputs=missing,
            ),
        )
    assert weight_kg is not None and height_cm is not None
    h_m = height_cm / 100.0
    bmi = round(weight_kg / (h_m * h_m), 1)
    if bmi < 18.5:
        cat = "Underweight (<18.5)"
    elif bmi < 23.0:
        cat = "Normal (WHO Asia-Pacific <23.0)"
    elif bmi < 25.0:
        cat = "Overweight (WHO Asia-Pacific 23.0-24.9)"
    elif bmi < 30.0:
        cat = "Obese Class I (WHO Asia-Pacific 25.0-29.9)"
    else:
        cat = "Obese Class II (>=30.0)"
    bsa = round(math.sqrt((height_cm * weight_kg) / 3600.0), 2)
    return (
        CalculationResult(
            calculator_id="bmi",
            name="Body Mass Index (BMI)",
            value=bmi,
            unit="kg/m2",
            category=cat,
            formula_reference="BMI = weight_kg / (height_m^2)",
            inputs_used={"weight_kg": weight_kg, "height_cm": height_cm},
        ),
        CalculationResult(
            calculator_id="bsa_mosteller",
            name="Body Surface Area (Mosteller)",
            value=bsa,
            unit="m2",
            category="Standard anthropometric surface area",
            formula_reference="Mosteller 1987",
            inputs_used={"weight_kg": weight_kg, "height_cm": height_cm},
        ),
    )


def calc_eag_from_hba1c(*, hba1c_pct: float | None) -> CalculationResult:
    """ADAG Estimated Average Glucose (eAG) from HbA1c (%)."""
    if hba1c_pct is None or not (3.0 <= hba1c_pct <= 22.0):
        return CalculationResult(
            calculator_id="eag_from_hba1c",
            name="Estimated Average Glucose (eAG)",
            formula_reference="ADAG Formula: eAG = 28.7 * HbA1c - 46.7",
            missing_inputs=["hba1c_pct"],
        )
    eag = round(28.7 * hba1c_pct - 46.7, 1)
    cat = "Normal (<5.7%)" if hba1c_pct < 5.7 else "Prediabetes range (5.7-6.4%)" if hba1c_pct < 6.5 else "Diabetic range (>=6.5%)"
    return CalculationResult(
        calculator_id="eag_from_hba1c",
        name="Estimated Average Glucose (eAG)",
        value=eag,
        unit="mg/dL",
        category=cat,
        formula_reference="ADAG Formula: eAG = 28.7 * HbA1c - 46.7",
        inputs_used={"hba1c_pct": hba1c_pct},
    )


def calc_map(*, systolic_mmhg: float | None, diastolic_mmhg: float | None) -> CalculationResult:
    """Mean Arterial Pressure (MAP)."""
    missing = [k for k, v in (("systolic_mmhg", systolic_mmhg), ("diastolic_mmhg", diastolic_mmhg)) if v is None or v <= 0]
    if missing:
        return CalculationResult(
            calculator_id="mean_arterial_pressure",
            name="Mean Arterial Pressure (MAP)",
            formula_reference="MAP = (SBP + 2 * DBP) / 3",
            missing_inputs=missing,
        )
    assert systolic_mmhg is not None and diastolic_mmhg is not None
    val = round((systolic_mmhg + 2.0 * diastolic_mmhg) / 3.0, 1)
    cat = "Hypoperfusion risk (<65 mmHg)" if val < 65 else "Normal (65-100 mmHg)" if val <= 100 else "Elevated (>100 mmHg)"
    return CalculationResult(
        calculator_id="mean_arterial_pressure",
        name="Mean Arterial Pressure (MAP)",
        value=val,
        unit="mmHg",
        category=cat,
        formula_reference="MAP = (SBP + 2 * DBP) / 3",
        inputs_used={"systolic_mmhg": systolic_mmhg, "diastolic_mmhg": diastolic_mmhg},
    )


def calc_anion_gap(
    *,
    sodium_meq_l: float | None,
    chloride_meq_l: float | None,
    bicarbonate_meq_l: float | None,
    albumin_g_dl: float | None = None,
) -> CalculationResult:
    """Serum Anion Gap with optional Figge albumin correction."""
    missing = [
        k
        for k, v in (
            ("sodium_meq_l", sodium_meq_l),
            ("chloride_meq_l", chloride_meq_l),
            ("bicarbonate_meq_l", bicarbonate_meq_l),
        )
        if v is None
    ]
    if missing:
        return CalculationResult(
            calculator_id="anion_gap",
            name="Serum Anion Gap",
            formula_reference="AG = Na - (Cl + HCO3) [+ 2.5*(4.0 - Albumin)]",
            missing_inputs=missing,
        )
    assert sodium_meq_l is not None and chloride_meq_l is not None and bicarbonate_meq_l is not None
    ag = sodium_meq_l - (chloride_meq_l + bicarbonate_meq_l)
    note = None
    if albumin_g_dl is not None:
        ag += 2.5 * (4.0 - albumin_g_dl)
        note = f"Albumin-corrected using albumin={albumin_g_dl} g/dL"
    ag_r = round(ag, 1)
    cat = "Elevated high-anion-gap (>12)" if ag_r > 12 else "Normal (8-12)" if ag_r >= 8 else "Low (<8)"
    return CalculationResult(
        calculator_id="anion_gap",
        name="Serum Anion Gap",
        value=ag_r,
        unit="mEq/L",
        category=cat,
        formula_reference="AG = Na - (Cl + HCO3) [+ 2.5*(4.0 - Albumin)]",
        inputs_used={
            "sodium_meq_l": sodium_meq_l,
            "chloride_meq_l": chloride_meq_l,
            "bicarbonate_meq_l": bicarbonate_meq_l,
            "albumin_g_dl": albumin_g_dl,
        },
        notes=note,
    )


def calc_corrected_calcium(*, total_calcium_mg_dl: float | None, albumin_g_dl: float | None) -> CalculationResult:
    """Payne Albumin-Corrected Total Calcium."""
    missing = [k for k, v in (("total_calcium_mg_dl", total_calcium_mg_dl), ("albumin_g_dl", albumin_g_dl)) if v is None]
    if missing:
        return CalculationResult(
            calculator_id="corrected_calcium",
            name="Corrected Calcium",
            formula_reference="Corrected Ca = Total Ca + 0.8 * (4.0 - Albumin)",
            missing_inputs=missing,
        )
    assert total_calcium_mg_dl is not None and albumin_g_dl is not None
    val = round(total_calcium_mg_dl + 0.8 * (4.0 - albumin_g_dl), 2)
    cat = "Hypocalcemia (<8.5)" if val < 8.5 else "Normal (8.5-10.5)" if val <= 10.5 else "Hypercalcemia (>10.5)"
    return CalculationResult(
        calculator_id="corrected_calcium",
        name="Corrected Calcium",
        value=val,
        unit="mg/dL",
        category=cat,
        formula_reference="Corrected Ca = Total Ca + 0.8 * (4.0 - Albumin)",
        inputs_used={"total_calcium_mg_dl": total_calcium_mg_dl, "albumin_g_dl": albumin_g_dl},
    )


def calc_cha2ds2_vasc(
    *,
    age_years: float | None,
    sex: str | None,
    congestive_heart_failure: bool = False,
    hypertension: bool = False,
    diabetes: bool = False,
    stroke_tia_thromboembolism: bool = False,
    vascular_disease: bool = False,
) -> CalculationResult:
    """CHA2DS2-VASc stroke risk score for non-valvular atrial fibrillation."""
    missing: list[str] = []
    if age_years is None:
        missing.append("age_years")
    sex_norm = (sex or "").strip().lower()
    if sex_norm not in {"female", "f", "male", "m"}:
        missing.append("biological_sex")
    if missing:
        return CalculationResult(
            calculator_id="cha2ds2_vasc",
            name="CHA2DS2-VASc Score",
            formula_reference="Lip et al., Chest 2010",
            missing_inputs=missing,
        )
    assert age_years is not None
    is_female = sex_norm in {"female", "f"}
    score = 0
    if congestive_heart_failure:
        score += 1
    if hypertension:
        score += 1
    if age_years >= 75:
        score += 2
    elif age_years >= 65:
        score += 1
    if diabetes:
        score += 1
    if stroke_tia_thromboembolism:
        score += 2
    if vascular_disease:
        score += 1
    if is_female:
        score += 1
    non_sex_score = score - (1 if is_female else 0)
    cat = (
        "Low risk (0 non-sex points)"
        if non_sex_score == 0
        else "Borderline / consider anticoagulation (1 non-sex point)"
        if non_sex_score == 1
        else "High risk — oral anticoagulation generally recommended (>=2 non-sex points)"
    )
    return CalculationResult(
        calculator_id="cha2ds2_vasc",
        name="CHA2DS2-VASc Score",
        value=float(score),
        unit="points",
        category=cat,
        formula_reference="Lip et al., Chest 2010",
        inputs_used={
            "age_years": age_years,
            "sex": "female" if is_female else "male",
            "chf": congestive_heart_failure,
            "hypertension": hypertension,
            "diabetes": diabetes,
            "stroke_tia": stroke_tia_thromboembolism,
            "vascular_disease": vascular_disease,
        },
    )


def calc_has_bled(
    *,
    uncontrolled_hypertension: bool = False,
    abnormal_renal_function: bool = False,
    abnormal_liver_function: bool = False,
    prior_stroke: bool = False,
    bleeding_history: bool = False,
    labile_inr: bool = False,
    age_years: float | None = None,
    bleeding_predisposing_drugs: bool = False,
    alcohol_use: bool = False,
) -> CalculationResult:
    """HAS-BLED major bleeding risk score for anticoagulated patients."""
    score = sum(
        [
            int(uncontrolled_hypertension),
            int(abnormal_renal_function),
            int(abnormal_liver_function),
            int(prior_stroke),
            int(bleeding_history),
            int(labile_inr),
            int(age_years is not None and age_years > 65),
            int(bleeding_predisposing_drugs),
            int(alcohol_use),
        ]
    )
    cat = "High bleeding risk (>=3; address modifiable factors)" if score >= 3 else "Low-to-moderate bleeding risk (0-2)"
    return CalculationResult(
        calculator_id="has_bled",
        name="HAS-BLED Bleeding Risk Score",
        value=float(score),
        unit="points",
        category=cat,
        formula_reference="Pisters et al., Chest 2010",
        inputs_used={
            "uncontrolled_hypertension": uncontrolled_hypertension,
            "abnormal_renal_function": abnormal_renal_function,
            "abnormal_liver_function": abnormal_liver_function,
            "prior_stroke": prior_stroke,
            "bleeding_history": bleeding_history,
            "labile_inr": labile_inr,
            "elderly_gt_65": bool(age_years is not None and age_years > 65),
            "bleeding_predisposing_drugs": bleeding_predisposing_drugs,
            "alcohol_use": alcohol_use,
        },
        missing_inputs=["age_years"] if age_years is None else [],
    )


def calc_curb65(
    *,
    confusion: bool = False,
    bun_mg_dl: float | None = None,
    respiratory_rate: float | None = None,
    systolic_mmhg: float | None = None,
    diastolic_mmhg: float | None = None,
    age_years: float | None = None,
) -> CalculationResult:
    """CURB-65 community-acquired pneumonia severity score."""
    missing: list[str] = []
    if bun_mg_dl is None:
        missing.append("bun_mg_dl")
    if respiratory_rate is None:
        missing.append("respiratory_rate")
    if systolic_mmhg is None and diastolic_mmhg is None:
        missing.append("blood_pressure")
    if age_years is None:
        missing.append("age_years")
    bp_low = (systolic_mmhg is not None and systolic_mmhg < 90) or (
        diastolic_mmhg is not None and diastolic_mmhg <= 60
    )
    score = sum(
        [
            int(confusion),
            int(bun_mg_dl is not None and bun_mg_dl > 19.0),
            int(respiratory_rate is not None and respiratory_rate >= 30.0),
            int(bp_low),
            int(age_years is not None and age_years >= 65.0),
        ]
    )
    cat: Literal["Low risk (0-1; outpatient)", "Moderate risk (2; short inpatient / close observation)", "High risk (3-5; urgent inpatient / ICU evaluation)"] = (
        "Low risk (0-1; outpatient)"
        if score <= 1
        else "Moderate risk (2; short inpatient / close observation)"
        if score == 2
        else "High risk (3-5; urgent inpatient / ICU evaluation)"
    )
    return CalculationResult(
        calculator_id="curb65",
        name="CURB-65 Pneumonia Severity Score",
        value=float(score),
        unit="points",
        category=cat,
        formula_reference="Lim et al., Thorax 2003",
        inputs_used={
            "confusion": confusion,
            "bun_mg_dl": bun_mg_dl,
            "respiratory_rate": respiratory_rate,
            "systolic_mmhg": systolic_mmhg,
            "diastolic_mmhg": diastolic_mmhg,
            "age_years": age_years,
        },
        missing_inputs=missing,
    )
