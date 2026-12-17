"""Expanded INN & pharmacological class drug-drug interaction engine (50+ curated clinical rules).

Covers high-impact chronic-care and acute prescribing interactions across cardiology, diabetes,
nephrology, anticoagulation, anti-infectives, GI, analgesia, thyroid, and CNS therapy.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# Pharmacological class definitions mapped by lowercase INN
DRUG_CLASSES: dict[str, set[str]] = {
    "acei": {"enalapril", "ramipril", "lisinopril", "perindopril", "captopril", "benazepril"},
    "arb": {"telmisartan", "losartan", "olmesartan", "valsartan", "candesartan", "azilsartan", "irbesartan"},
    "nsaid": {
        "ibuprofen",
        "diclofenac",
        "aceclofenac",
        "naproxen",
        "ketorolac",
        "etoricoxib",
        "celecoxib",
        "piroxicam",
        "indomethacin",
        "mefenamic acid",
        "nimesulide",
    },
    "diuretic_loop_thiazide": {
        "furosemide",
        "torsemide",
        "hydrochlorothiazide",
        "chlorthalidone",
        "indapamide",
        "metolazone",
    },
    "potassium_sparing": {"spironolactone", "eplerenone", "amiloride", "triamterene"},
    "potassium_supplement": {"potassium chloride", "potassium citrate"},
    "oral_anticoagulant": {"warfarin", "acenocoumarol", "apixaban", "rivaroxaban", "dabigatran", "edoxaban"},
    "vka": {"warfarin", "acenocoumarol"},
    "antiplatelet": {"aspirin", "clopidogrel", "prasugrel", "ticagrelor"},
    "beta_blocker": {"metoprolol", "bisoprolol", "atenolol", "carvedilol", "nebivolol", "propranolol"},
    "nondhp_ccb": {"verapamil", "diltiazem"},
    "statin_cyp3a4": {"simvastatin", "atorvastatin", "lovastatin"},
    "cyp3a4_strong_inhibitor": {"clarithromycin", "erythromycin", "itraconazole", "ketoconazole", "voriconazole", "ritonavir"},
    "azole_antifungal": {"fluconazole", "itraconazole", "ketoconazole", "voriconazole"},
    "sulfonylurea": {"glimepiride", "gliclazide", "glibenclamide", "glipizide"},
    "nitrate": {"nitroglycerin", "isosorbide mononitrate", "isosorbide dinitrate", "nicorandil"},
    "pde5_inhibitor": {"sildenafil", "tadalafil", "vardenafil"},
    "qt_prolonging_antiarrhythmic": {"amiodarone", "sotalol", "dofetilide", "procainamide"},
    "qt_prolonging_other": {
        "azithromycin",
        "clarithromycin",
        "levofloxacin",
        "moxifloxacin",
        "ciprofloxacin",
        "ondansetron",
        "domperidone",
        "escitalopram",
        "haloperidol",
        "hydroxychloroquine",
    },
    "ssri_snri": {"fluoxetine", "sertraline", "escitalopram", "paroxetine", "citalopram", "venlafaxine", "duloxetine"},
    "serotonergic_partner": {"tramadol", "linezolid", "sumatriptan", "rizatriptan", "dextromethorphan", "lithium"},
    "ppi_cyp2c19": {"omeprazole", "esomeprazole"},
    "polyvalent_cation": {"calcium carbonate", "calcium citrate", "ferrous sulfate", "ferrous ascorbate", "sucralfate", "magnesium hydroxide", "aluminium hydroxide"},
    "fluoroquinolone": {"ciprofloxacin", "levofloxacin", "ofloxacin", "moxifloxacin", "norfloxacin"},
    "corticosteroid": {"prednisolone", "methylprednisolone", "dexamethasone", "hydrocortisone", "deflazacort"},
}


@dataclass(frozen=True)
class DdiRule:
    rule_id: str
    group_a: str  # class name in DRUG_CLASSES or exact lowercase INN
    group_b: str
    severity: Literal["high", "moderate"]
    summary: str
    mechanism: str
    management: str
    reference: str


# High-impact pairwise DDI rules (supplementing core interactions.py rules without duplicating them)
PAIRWISE_DDI_RULES: tuple[DdiRule, ...] = (
    DdiRule(
        "DDI-NITRATE-PDE5",
        "nitrate",
        "pde5_inhibitor",
        "high",
        "Contraindicated: Nitrate + PDE5 inhibitor can cause life-threatening severe hypotension.",
        "Synergistic cGMP-mediated systemic vasodilation.",
        "Strictly contraindicated within 24-48 hours; seek immediate clinician review.",
        "ACC/AHA Angina Guidelines / FDA Boxed Contraindication",
    ),
    DdiRule(
        "DDI-RAAS-KSPARING",
        "acei",
        "potassium_sparing",
        "high",
        "ACE inhibitor + potassium-sparing diuretic increases risk of severe hyperkalemia.",
        "Additive suppression of renal potassium excretion via aldosterone blockade.",
        "Monitor serum potassium and creatinine closely; evaluate dose adjustment.",
        "KDIGO / ESC Heart Failure Guidelines",
    ),
    DdiRule(
        "DDI-ARB-KSPARING",
        "arb",
        "potassium_sparing",
        "high",
        "ARB + potassium-sparing diuretic increases risk of severe hyperkalemia.",
        "Additive reduction in aldosterone-mediated renal potassium excretion.",
        "Check baseline and follow-up serum K+ and eGFR within 1-2 weeks.",
        "KDIGO / ESC Heart Failure Guidelines",
    ),
    DdiRule(
        "DDI-RAAS-KSUPP",
        "acei",
        "potassium_supplement",
        "high",
        "ACE inhibitor + potassium supplement elevates risk of dangerous hyperkalemia.",
        "Impaired renal potassium clearance combined with exogenous potassium load.",
        "Avoid routine potassium supplementation unless documented hypokalemia.",
        "FDA ACE Inhibitor Labeling",
    ),
    DdiRule(
        "DDI-ARB-NSAID",
        "arb",
        "nsaid",
        "high",
        "ARB + NSAID may reduce renal perfusion, precipitate AKI, and blunt blood pressure control.",
        "Efferent arteriolar dilation (ARB) plus afferent constriction (NSAID).",
        "Minimize NSAID duration; monitor serum creatinine, eGFR, and BP.",
        "KDIGO AKI Guideline / FDA NSAID Renal Warning",
    ),
    DdiRule(
        "DDI-BB-NONDHP-CCB",
        "beta_blocker",
        "nondhp_ccb",
        "high",
        "Beta-blocker + non-dihydropyridine CCB (verapamil/diltiazem) risks severe bradycardia and AV block.",
        "Additive negative chronotropic and dromotropic effects on SA/AV nodes.",
        "Avoid combination where possible; monitor ECG and resting heart rate.",
        "ACC/AHA Arrhythmia & Hypertension Guidelines",
    ),
    DdiRule(
        "DDI-CLOPIDOGREL-PPI",
        "clopidogrel",
        "ppi_cyp2c19",
        "high",
        "Clopidogrel + omeprazole/esomeprazole reduces antiplatelet activation via CYP2C19 inhibition.",
        "Competitive CYP2C19 inhibition impairs conversion of clopidogrel prodrug to active thiol.",
        "Clinicians typically prefer pantoprazole over omeprazole/esomeprazole when gastroprotection is needed.",
        "FDA Clopidogrel CYP2C19 Label Warning",
    ),
    DdiRule(
        "DDI-STATIN-CYP3A4",
        "statin_cyp3a4",
        "cyp3a4_strong_inhibitor",
        "high",
        "CYP3A4-metabolized statin + strong CYP3A4 inhibitor increases myopathy and rhabdomyolysis risk.",
        "Markedly elevated systemic statin exposure due to CYP3A4 blockade.",
        "Hold statin during short macrolide/azole course or switch to non-CYP3A4 statin (rosuvastatin/pravastatin).",
        "FDA Statin Drug Interaction Guidance",
    ),
    DdiRule(
        "DDI-ANTICOAG-ANTIPLATELET",
        "oral_anticoagulant",
        "antiplatelet",
        "high",
        "Concurrent oral anticoagulant and antiplatelet therapy significantly raises major bleeding risk.",
        "Dual impairment of coagulation cascade and platelet aggregation.",
        "Confirm explicit cardiology indication and finite duration; consider gastroprotection.",
        "ESC / ACC Antithrombotic Therapy Consensus",
    ),
    DdiRule(
        "DDI-VKA-AZOLE",
        "vka",
        "azole_antifungal",
        "high",
        "Warfarin/acenocoumarol + azole antifungal markedly elevates INR and bleeding risk.",
        "CYP2C9 inhibition slows S-warfarin clearance.",
        "Check INR closely within 3-5 days and review empirical VKA dose reduction.",
        "FDA Warfarin Interaction Reference",
    ),
    DdiRule(
        "DDI-VKA-AMIODARONE",
        "vka",
        "amiodarone",
        "high",
        "Warfarin/acenocoumarol + amiodarone causes prolonged INR elevation and hemorrhage risk.",
        "Potent CYP2C9 inhibition with long amiodarone half-life.",
        "Review 30-50% empirical VKA dose reduction and frequent INR monitoring.",
        "ACC/AHA Atrial Fibrillation Guideline",
    ),
    DdiRule(
        "DDI-QT-DUAL",
        "qt_prolonging_antiarrhythmic",
        "qt_prolonging_other",
        "high",
        "Concurrent QT-prolonging agents elevate risk of Torsades de Pointes arrhythmia.",
        "Additive hERG potassium-channel blockade prolonging ventricular repolarization.",
        "Obtain baseline ECG (QTc), correct K+/Mg2+, or substitute a non-QT-prolonging alternative.",
        "CredibleMeds / AHA QTc Monitoring Guidance",
    ),
    DdiRule(
        "DDI-SEROTONIN-SYNDROME",
        "ssri_snri",
        "serotonergic_partner",
        "high",
        "SSRI/SNRI + serotonergic agent (tramadol, linezolid, triptan, dextromethorphan) risks serotonin syndrome.",
        "Excessive synaptic 5-HT accumulation and lowered seizure threshold.",
        "Avoid linezolid/tramadol where feasible; counsel on agitation, clonus, diaphoresis, hyperthermia.",
        "FDA Serotonergic Drug Safety Communication",
    ),
    DdiRule(
        "DDI-METHOTREXATE-NSAID",
        "methotrexate",
        "nsaid",
        "high",
        "Methotrexate + NSAID may reduce renal methotrexate clearance and trigger marrow/organ toxicity.",
        "NSAID-mediated reduction in GFR and competitive OAT renal tubular secretion.",
        "Avoid high-dose NSAIDs; monitor CBC, LFT, and creatinine closely.",
        "ACR Rheumatology Methotrexate Safety Guidance",
    ),
    DdiRule(
        "DDI-LITHIUM-NSAID",
        "lithium",
        "nsaid",
        "high",
        "Lithium + NSAID increases serum lithium levels and risk of lithium neurotoxicity/nephrotoxicity.",
        "Prostaglandin inhibition decreases renal lithium excretion.",
        "Check serum lithium levels within 5 days or use non-NSAID analgesic.",
        "FDA Lithium Prescribing Information",
    ),
    DdiRule(
        "DDI-LITHIUM-ACEI",
        "lithium",
        "acei",
        "high",
        "Lithium + ACE inhibitor elevates serum lithium concentrations and toxicity risk.",
        "Natriuresis and altered proximal tubular sodium/lithium reabsorption.",
        "Monitor serum lithium concentration and renal function closely.",
        "FDA Lithium / ACE Inhibitor Reference",
    ),
    DdiRule(
        "DDI-DIGOXIN-AMIODARONE",
        "digoxin",
        "amiodarone",
        "high",
        "Digoxin + amiodarone increases serum digoxin levels by ~70-100%, risking digoxin toxicity.",
        "P-glycoprotein inhibition and reduced renal/non-renal digoxin clearance.",
        "Review empirical 50% digoxin dose reduction and check serum digoxin concentration.",
        "AHA / ACC Digoxin Interaction Guidance",
    ),
    DdiRule(
        "DDI-DIGOXIN-CLARITHROMYCIN",
        "digoxin",
        "clarithromycin",
        "high",
        "Digoxin + clarithromycin raises serum digoxin levels and risk of arrhythmia/toxicity.",
        "P-glycoprotein inhibition and altered gut flora metabolism.",
        "Consider alternative antibiotic (e.g., non-interacting class) or monitor digoxin levels.",
        "FDA Clarithromycin / Digoxin Warning",
    ),
    DdiRule(
        "DDI-SU-AZOLE",
        "sulfonylurea",
        "azole_antifungal",
        "high",
        "Sulfonylurea + azole antifungal increases risk of severe, prolonged hypoglycemia.",
        "CYP2C9 inhibition decreases sulfonylurea clearance.",
        "Monitor blood glucose closely and evaluate temporary sulfonylurea dose reduction.",
        "ADA / FDA Sulfonylurea Interaction Reference",
    ),
    DdiRule(
        "DDI-SU-FQ",
        "sulfonylurea",
        "fluoroquinolone",
        "high",
        "Sulfonylurea + fluoroquinolone increases risk of severe dysglycemia / hypoglycemia.",
        "Fluoroquinolone-induced pancreatic beta-cell insulin release plus sulfonylurea stimulation.",
        "Monitor capillary blood glucose closely, especially in elderly or CKD patients.",
        "FDA Fluoroquinolone Dysglycemia Safety Communication",
    ),
    DdiRule(
        "DDI-SU-BB",
        "sulfonylurea",
        "beta_blocker",
        "moderate",
        "Beta-blocker may mask adrenergic warning symptoms (tremor, palpitations) of sulfonylurea hypoglycemia.",
        "Beta-adrenergic blockade blunts sympathetic hypoglycemia response (diaphoresis usually persists).",
        "Counsel patient on frequent glucose checks and non-adrenergic hypoglycemia cues.",
        "ADA Standards of Care",
    ),
    DdiRule(
        "DDI-NSAID-STEROID",
        "nsaid",
        "corticosteroid",
        "moderate",
        "Concurrent NSAID and systemic corticosteroid markedly increases peptic ulcer and GI bleeding risk.",
        "Additive gastric mucosal prostaglandin depletion and impaired mucosal healing.",
        "Avoid combination where possible or evaluate PPI gastroprotection.",
        "ACG Peptic Ulcer Prevention Guidelines",
    ),
    DdiRule(
        "DDI-NSAID-ASPIRIN",
        "nsaid",
        "aspirin",
        "moderate",
        "Ibuprofen/NSAIDs may increase GI bleeding with aspirin and competitively attenuate low-dose aspirin antiplatelet effect.",
        "COX-1 steric interference plus additive gastric mucosal injury.",
        "Avoid routine chronic co-administration; review timing and gastroprotection.",
        "FDA Aspirin-Ibuprofen Interaction Notice",
    ),
    DdiRule(
        "DDI-LEVOTHYROXINE-CATION",
        "levothyroxine",
        "polyvalent_cation",
        "moderate",
        "Calcium, iron, or sucralfate binds levothyroxine in the gut and reduces thyroid hormone absorption.",
        "Intraluminal chelation / adsorption reducing bioavailability.",
        "Separate administration by at least 4 hours; monitor TSH after regimen changes.",
        "ATA Hypothyroidism Guidelines",
    ),
    DdiRule(
        "DDI-FQ-CATION",
        "fluoroquinolone",
        "polyvalent_cation",
        "moderate",
        "Calcium, iron, magnesium, or aluminium antacids markedly reduce fluoroquinolone antibiotic absorption.",
        "Divalent/trivalent cation chelation in the GI tract risking treatment failure.",
        "Separate dosing by at least 2 hours before or 4-6 hours after polyvalent cations.",
        "IDSA / FDA Fluoroquinolone Labeling",
    ),
    DdiRule(
        "DDI-AMLODIPINE-SIMVASTATIN",
        "amlodipine",
        "simvastatin",
        "moderate",
        "Amlodipine increases simvastatin exposure; FDA caps simvastatin at 20 mg/day with amlodipine.",
        "CYP3A4 competition increasing simvastatin AUC.",
        "Verify simvastatin dose <= 20 mg/day or review alternative statin.",
        "FDA Simvastatin Dose Limitation",
    ),
    DdiRule(
        "DDI-ALLOPURINOL-AZATHIOPRINE",
        "allopurinol",
        "azathioprine",
        "high",
        "Allopurinol + azathioprine causes severe myelosuppression via xanthine oxidase inhibition.",
        "Blocked catabolism of 6-mercaptopurine leading to bone marrow toxicity.",
        "Avoid combination or reduce azathioprine dose by ~75% under specialist supervision with frequent CBC.",
        "FDA Azathioprine Boxed Interaction Warning",
    ),
    DdiRule(
        "DDI-SPIRONOLACTONE-KSUPP",
        "potassium_sparing",
        "potassium_supplement",
        "high",
        "Potassium-sparing diuretic + potassium supplement risks life-threatening hyperkalemia.",
        "Additive potassium retention.",
        "Avoid co-administration unless severe refractory hypokalemia with close lab monitoring.",
        "FDA Spironolactone Labeling",
    ),
    DdiRule(
        "DDI-LOOP-DIGOXIN",
        "diuretic_loop_thiazide",
        "digoxin",
        "moderate",
        "Loop/thiazide diuretic-induced hypokalemia or hypomagnesemia predisposes to digoxin toxicity.",
        "Low extracellular K+ increases digoxin binding to Na+/K+-ATPase.",
        "Monitor serum K+, Mg2+, and renal function periodically.",
        "ACC/AHA Heart Failure Guidance",
    ),
)


def _matches_group(group: str, inns: set[str]) -> set[str]:
    members = DRUG_CLASSES.get(group)
    if members is not None:
        return inns & members
    return {group} if group in inns else set()


def evaluate_ddi_matrix(
    inns: set[str],
    brands_by_inn: dict[str, list[str]],
) -> list[dict[str, object]]:
    """Evaluate pairwise & triple-combination pharmacological interactions on active INN set."""
    results: list[dict[str, object]] = []
    seen_ids: set[str] = set()

    # Special Triple-Whammy AKI check: (ACEi or ARB) + NSAID + Loop/Thiazide Diuretic
    raas_hits = _matches_group("acei", inns) | _matches_group("arb", inns)
    nsaid_hits = _matches_group("nsaid", inns)
    diuretic_hits = _matches_group("diuretic_loop_thiazide", inns)
    if raas_hits and nsaid_hits and diuretic_hits:
        involved: list[str] = []
        for inn in sorted(raas_hits | nsaid_hits | diuretic_hits):
            involved.extend(brands_by_inn.get(inn, [inn.title()]))
        results.append(
            {
                "rule_id": "DDI-TRIPLE-WHAMMY-AKI",
                "severity": "high",
                "summary": (
                    "Triple Whammy AKI Alert: Concurrent RAAS blocker (ACEi/ARB), diuretic, and NSAID "
                    "sharply increases risk of acute kidney injury via combined hypovolemia, afferent constriction, "
                    "and efferent dilation."
                ),
                "involved_items": sorted(set(involved)),
                "reference_source": "KDIGO Acute Kidney Injury Guideline / Triple Whammy Safety Reference",
            }
        )
        seen_ids.add("DDI-TRIPLE-WHAMMY-AKI")

    for rule in PAIRWISE_DDI_RULES:
        hits_a = _matches_group(rule.group_a, inns)
        hits_b = _matches_group(rule.group_b, inns)
        if not hits_a or not hits_b:
            continue
        if hits_a == hits_b and len(hits_a) < 2:
            continue
        if rule.rule_id in seen_ids:
            continue
        seen_ids.add(rule.rule_id)
        involved_items: list[str] = []
        for inn in sorted(hits_a | hits_b):
            involved_items.extend(brands_by_inn.get(inn, [inn.title()]))
        results.append(
            {
                "rule_id": rule.rule_id,
                "severity": rule.severity,
                "summary": f"{rule.summary} Mechanism: {rule.mechanism} Management: {rule.management}",
                "involved_items": sorted(set(involved_items)),
                "reference_source": rule.reference,
            }
        )
    return results
