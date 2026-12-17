"""P07-14: Duplicate Active Ingredient Detection & Reviewed Clinical Interaction Reference Engine."""

from __future__ import annotations

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, Field

from medai.p07_medicine.resolver import VersionedProductCatalog
from medai.u1_data.medication_events import ProductFormulation, PurchaseRecord


class ActiveMedicationEntry(BaseModel):
    statement_id: str
    brand_or_name: str
    catalog_id: str | None = None
    catalog_version: int | None = None
    ingredient_inns: list[str] = Field(default_factory=list)
    atc_codes: list[str] = Field(default_factory=list)
    status: Literal["active", "stopped", "completed"] = "active"
    doses_per_day: float = Field(default=1.0, gt=0)


class DuplicateIngredientAlert(BaseModel):
    severity: Literal["critical_concurrent", "advisory_purchase_overlap"]
    ingredient_inn: str
    rxcui: str | None = None
    atc_code: str | None = None
    involved_sources: list[str]
    confirmed_concurrent_use: bool
    message: str


class ClinicalInteractionFinding(BaseModel):
    interaction_type: Literal["drug_drug", "drug_condition", "drug_allergy", "drug_symptom_adr"]
    severity: Literal["high", "moderate", "informational"]
    summary: str
    involved_items: list[str]
    reference_source: str


def _resolve_ingredients(
    catalog: VersionedProductCatalog,
    catalog_id: str | None,
    catalog_version: int | None,
    fallback_inns: list[str],
    fallback_atcs: list[str],
) -> tuple[list[tuple[str, str | None, str | None]], ProductFormulation | None]:
    if catalog_id:
        rec = catalog.get_version(catalog_id, catalog_version)
        if rec:
            return (
                [(ing.inn, ing.rxcui, ing.atc_code) for ing in rec.formulation.active_ingredients],
                rec.formulation,
            )
    return (
        [(inn, None, fallback_atcs[i] if i < len(fallback_atcs) else None) for i, inn in enumerate(fallback_inns)],
        None,
    )


def detect_duplicate_ingredients(
    catalog: VersionedProductCatalog,
    active_medications: list[ActiveMedicationEntry],
    unconfirmed_purchases: list[PurchaseRecord] | None = None,
) -> list[DuplicateIngredientAlert]:
    """Detect shared active ingredients while strictly separating confirmed concurrent use from purchases."""
    confirmed_by_inn: dict[str, list[tuple[str, str | None, str | None]]] = defaultdict(list)
    purchase_by_inn: dict[str, list[tuple[str, str | None, str | None]]] = defaultdict(list)

    for med in active_medications:
        if med.status != "active":
            continue
        ings, _ = _resolve_ingredients(
            catalog, med.catalog_id, med.catalog_version, med.ingredient_inns, med.atc_codes
        )
        for inn, rxcui, atc in ings:
            confirmed_by_inn[inn.lower()].append((f"ActiveMed:{med.brand_or_name} ({med.statement_id})", rxcui, atc))

    for pur in unconfirmed_purchases or []:
        if pur.use_confirmed:
            continue
        if not pur.catalog_id:
            continue
        rec = catalog.get_version(pur.catalog_id)
        if not rec:
            continue
        for ing in rec.formulation.active_ingredients:
            purchase_by_inn[ing.inn.lower()].append(
                (f"UnconfirmedPurchase:{pur.printed_product_name} ({pur.purchase_id})", ing.rxcui, ing.atc_code)
            )

    alerts: list[DuplicateIngredientAlert] = []
    all_inns = sorted(set(confirmed_by_inn.keys()) | set(purchase_by_inn.keys()))

    for inn_key in all_inns:
        conf_list = confirmed_by_inn.get(inn_key, [])
        pur_list = purchase_by_inn.get(inn_key, [])
        display_inn = inn_key.title()

        if len(conf_list) >= 2:
            alerts.append(
                DuplicateIngredientAlert(
                    severity="critical_concurrent",
                    ingredient_inn=display_inn,
                    rxcui=conf_list[0][1],
                    atc_code=conf_list[0][2],
                    involved_sources=[x[0] for x in conf_list],
                    confirmed_concurrent_use=True,
                    message=(
                        f"Duplicate active ingredient '{display_inn}' across confirmed active medications: "
                        + ", ".join(x[0] for x in conf_list)
                    ),
                )
            )
        if conf_list and pur_list:
            sources = [x[0] for x in conf_list] + [x[0] for x in pur_list]
            alerts.append(
                DuplicateIngredientAlert(
                    severity="advisory_purchase_overlap",
                    ingredient_inn=display_inn,
                    rxcui=conf_list[0][1] or pur_list[0][1],
                    atc_code=conf_list[0][2] or pur_list[0][2],
                    involved_sources=sources,
                    confirmed_concurrent_use=False,
                    message=(
                        f"Unconfirmed pharmacy purchase shares '{display_inn}' with an active prescription. "
                        "Confirm whether the patient is taking both before flagging concurrent overdose."
                    ),
                )
            )

    return alerts


def check_reviewed_interactions(
    catalog: VersionedProductCatalog,
    active_medications: list[ActiveMedicationEntry],
    active_conditions_icd10: list[str] | None = None,
    allergies: list[str] | None = None,
    reported_symptoms: list[str] | None = None,
) -> list[ClinicalInteractionFinding]:
    """Deterministic clinical interaction & ADR reference checks (assistive review only)."""
    findings: list[ClinicalInteractionFinding] = []
    inns: set[str] = set()
    atcs: set[str] = set()
    med_by_atc_prefix: dict[str, list[str]] = defaultdict(list)
    brands_by_inn: dict[str, list[str]] = defaultdict(list)

    for med in active_medications:
        if med.status != "active":
            continue
        ings, _ = _resolve_ingredients(
            catalog, med.catalog_id, med.catalog_version, med.ingredient_inns, med.atc_codes
        )
        for inn, _, atc in ings:
            inn_low = inn.lower()
            inns.add(inn_low)
            brands_by_inn[inn_low].append(med.brand_or_name)
            if atc:
                atcs.add(atc.upper())
                med_by_atc_prefix[atc.upper()[:5]].append(med.brand_or_name)

    has_acei = any(a.startswith("C09AA") for a in atcs)
    has_arb = any(a.startswith("C09CA") for a in atcs)
    has_nsaid = any(a.startswith("M01A") for a in atcs) or "ibuprofen" in inns
    has_anticoag = any(a.startswith(("B01AA", "B01AF")) for a in atcs) or bool(
        {"warfarin", "apixaban", "rivaroxaban", "acenocoumarol"} & inns
    )

    # 1. Drug-Drug: ACE inhibitor + NSAID (renal function / hyperkalemia / blunted BP effect)
    if has_acei and has_nsaid:
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_drug",
                severity="high",
                summary="Concurrent ACE inhibitor and NSAID may impair renal perfusion and blunt antihypertensive effect.",
                involved_items=med_by_atc_prefix.get("C09AA", []) + med_by_atc_prefix.get("M01AE", ["NSAID"]),
                reference_source="openFDA ACE Inhibitor / NSAID Class Warning (Reviewed Reference)",
            )
        )

    # 1b. Drug-Drug: Dual RAAS Blockade (ACE inhibitor + ARB)
    if has_acei and has_arb:
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_drug",
                severity="high",
                summary=(
                    "Concurrent ACE inhibitor and ARB (dual RAAS blockade) increases risk of hyperkalemia, "
                    "hypotension, and acute kidney injury without added benefit."
                ),
                involved_items=med_by_atc_prefix.get("C09AA", ["ACE inhibitor"])
                + med_by_atc_prefix.get("C09CA", ["ARB"]),
                reference_source="openFDA Dual RAAS Blockade Warning / ESC-KDIGO Guidelines",
            )
        )

    # 1c. Drug-Drug: Oral Anticoagulant + NSAID bleeding risk
    if has_anticoag and has_nsaid:
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_drug",
                severity="high",
                summary=(
                    "Concurrent oral anticoagulant and NSAID markedly increases gastrointestinal and major bleeding risk."
                ),
                involved_items=med_by_atc_prefix.get("B01AA", [])
                + med_by_atc_prefix.get("B01AF", [])
                + med_by_atc_prefix.get("M01AE", ["NSAID"]),
                reference_source="openFDA Anticoagulant / NSAID Bleeding Warning",
            )
        )

    # 2. Drug-Condition: NSAID in CKD (N18.*)
    conds = [c.upper() for c in (active_conditions_icd10 or [])]
    if has_nsaid and any(c.startswith("N18") for c in conds):
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_condition",
                severity="high",
                summary="NSAID use in Chronic Kidney Disease (N18) carries elevated nephrotoxicity risk.",
                involved_items=["NSAID", "CKD (N18)"],
                reference_source="KDIGO CKD Guideline / openFDA NSAID Renal Warning",
            )
        )

    # 3. Drug-Allergy: Penicillin / Amoxicillin
    allergy_lower = " ".join(allergies or []).lower()
    if "penicillin" in allergy_lower and any(x in inns for x in ("amoxicillin", "ampicillin", "penicillin")):
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_allergy",
                severity="high",
                summary="Beta-lactam penicillin prescribed despite documented Penicillin allergy.",
                involved_items=["Penicillin Allergy", "Beta-lactam antibiotic"],
                reference_source="Clinical Allergy Cross-Reactivity Reference",
            )
        )

    # 4. Drug-Symptom ADR Reference: ACE inhibitor + persistent dry cough
    symptom_lower = " ".join(reported_symptoms or []).lower()
    if has_acei and "cough" in symptom_lower:
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_symptom_adr",
                severity="moderate",
                summary=(
                    "Active ACE inhibitor therapy is a well-documented cause of persistent dry cough "
                    "(bradykinin-mediated class effect). Surface for clinician review; do not auto-stop."
                ),
                involved_items=med_by_atc_prefix.get("C09AA", ["ACE inhibitor"]) + ["Reported cough"],
                reference_source="openFDA Enalapril Maleate Label — Adverse Reactions (Cough)",
            )
        )

    # 5. Expanded pharmacological class & INN DDI matrix (Triple Whammy, QT, CYP, Serotonin, etc.)
    from medai.p07_medicine.ddi_matrix import evaluate_ddi_matrix

    for ddi in evaluate_ddi_matrix(inns, brands_by_inn):
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_drug",
                severity="high" if ddi["severity"] == "high" else "moderate",
                summary=str(ddi["summary"]),
                involved_items=list(ddi["involved_items"]),  # type: ignore[arg-type]
                reference_source=str(ddi["reference_source"]),
            )
        )

    return findings


def check_cumulative_dose_and_renal_safety(
    catalog: VersionedProductCatalog,
    active_medications: list[ActiveMedicationEntry],
    *,
    latest_egfr: float | None = None,
) -> list[ClinicalInteractionFinding]:
    """P17-07: Cumulative daily Paracetamol dose safety (>3,000 mg/day) & eGFR renal dose alerts."""
    findings: list[ClinicalInteractionFinding] = []
    daily_paracetamol_mg = 0.0
    paracetamol_sources: list[str] = []
    has_metformin = False
    has_nsaid = False

    for med in active_medications:
        if med.status != "active":
            continue
        if med.catalog_id:
            rec = catalog.get_version(med.catalog_id, med.catalog_version)
            if rec:
                for ing in rec.formulation.active_ingredients:
                    inn_low = ing.inn.lower()
                    if inn_low in {"paracetamol", "acetaminophen"} and ing.numerator.unit.lower() == "mg":
                        daily_paracetamol_mg += ing.numerator.value * med.doses_per_day
                        paracetamol_sources.append(f"{med.brand_or_name} ({ing.numerator.value:g} mg x {med.doses_per_day:g}/day)")
                    if inn_low == "metformin":
                        has_metformin = True
                    if (ing.atc_code or "").upper().startswith("M01A") or inn_low == "ibuprofen":
                        has_nsaid = True

    if daily_paracetamol_mg > 3000.0:
        findings.append(
            ClinicalInteractionFinding(
                interaction_type="drug_drug",
                severity="high",
                summary=(
                    f"Cumulative confirmed Paracetamol intake is {daily_paracetamol_mg:g} mg/day "
                    "(exceeds conservative 3,000 mg/day adult ceiling; hepatotoxicity risk)."
                ),
                involved_items=paracetamol_sources,
                reference_source="CDSCO / openFDA Acetaminophen Daily Maximum Dose Warning",
            )
        )

    if latest_egfr is not None:
        if has_metformin and latest_egfr < 30.0:
            findings.append(
                ClinicalInteractionFinding(
                    interaction_type="drug_condition",
                    severity="high",
                    summary=f"Metformin is contraindicated at eGFR {latest_egfr:g} mL/min/1.73m2 (<30; lactic acidosis risk).",
                    involved_items=["Metformin", f"eGFR {latest_egfr:g}"],
                    reference_source="KDIGO / FDA Metformin Renal Contraindication Label",
                )
            )
        elif has_metformin and latest_egfr < 45.0:
            findings.append(
                ClinicalInteractionFinding(
                    interaction_type="drug_condition",
                    severity="moderate",
                    summary=f"Metformin requires renal dose review at eGFR {latest_egfr:g} mL/min/1.73m2 (30–44 range).",
                    involved_items=["Metformin", f"eGFR {latest_egfr:g}"],
                    reference_source="KDIGO / FDA Metformin Renal Dosing Guidance",
                )
            )
        if has_nsaid and latest_egfr < 60.0:
            findings.append(
                ClinicalInteractionFinding(
                    interaction_type="drug_condition",
                    severity="high",
                    summary=f"NSAID use at reduced renal function (eGFR {latest_egfr:g} mL/min/1.73m2 <60) risks acute kidney injury.",
                    involved_items=["NSAID", f"eGFR {latest_egfr:g}"],
                    reference_source="KDIGO CKD / openFDA NSAID Renal Safety Warning",
                )
            )

    return findings
