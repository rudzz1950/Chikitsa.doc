"""Healthcare Coding Systems & Terminology Registry (SNOMED CT, ICD-10, LOINC, RxNorm, ATC, UCUM).

Demonstrates the distinction between:
- Clinical Terminology (SNOMED CT): fine-grained polyhierarchical ontology supporting IS-A subsumption.
- Classification (ICD-10): hierarchical statistical/billing groupings.
- Observation Identity (LOINC): 6-axis naming (Component:Property:Timing:Specimen:Scale).
- Drug Normalization (RxNorm + WHO ATC): brand -> generic ingredient -> pharmacological class.
"""

from __future__ import annotations

from dataclasses import dataclass

from fhir.resources.R4B.codeableconcept import CodeableConcept
from fhir.resources.R4B.coding import Coding

# Official HL7 FHIR R4 CodeSystem canonical URIs
SYSTEM_SNOMED = "http://snomed.info/sct"
SYSTEM_ICD10 = "http://hl7.org/fhir/sid/icd-10"
SYSTEM_LOINC = "http://loinc.org"
SYSTEM_RXNORM = "http://www.nlm.nih.gov/research/umls/rxnorm"
SYSTEM_ATC = "http://www.whocc.no/atc"
SYSTEM_UCUM = "http://unitsofmeasure.org"
SYSTEM_CONDITION_CLINICAL = "http://terminology.hl7.org/CodeSystem/condition-clinical"
SYSTEM_CONDITION_VERIFICATION = "http://terminology.hl7.org/CodeSystem/condition-ver-status"
SYSTEM_ALLERGY_CLINICAL = "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical"
SYSTEM_OBSERVATION_CATEGORY = "http://terminology.hl7.org/CodeSystem/observation-category"
SYSTEM_V3_ACT_CODE = "http://terminology.hl7.org/CodeSystem/v3-ActCode"

# Patient Identifier Systems
SYSTEM_MEDAI_UID = "https://medai.local/ids/universal-patient-id"
SYSTEM_ABHA_ID = "https://healthid.abdm.gov.in"


@dataclass(frozen=True)
class ConditionCodeEntry:
    key: str
    snomed_code: str
    snomed_display: str
    icd10_code: str
    icd10_display: str
    snomed_parents: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoincEntry:
    key: str
    loinc_code: str
    display: str
    six_axis: str
    ucum_unit: str
    ucum_code: str
    ref_low: float | None = None
    ref_high: float | None = None
    plausible_min: float | None = None
    plausible_max: float | None = None
    category: str = "laboratory"


@dataclass(frozen=True)
class DrugIngredientEntry:
    key: str
    inn: str
    rxcui: str
    atc_code: str
    atc_class_name: str
    known_adrs: tuple[str, ...] = ()


# Curated Condition Concepts (SNOMED CT <-> ICD-10 crosswalk + simple IS-A hierarchy)
CONDITION_REGISTRY: dict[str, ConditionCodeEntry] = {
    "type_2_diabetes": ConditionCodeEntry(
        key="type_2_diabetes",
        snomed_code="44054006",
        snomed_display="Type 2 diabetes mellitus",
        icd10_code="E11.9",
        icd10_display="Type 2 diabetes mellitus without complications",
        snomed_parents=("73211009",),  # Diabetes mellitus
    ),
    "essential_hypertension": ConditionCodeEntry(
        key="essential_hypertension",
        snomed_code="59621000",
        snomed_display="Essential hypertension",
        icd10_code="I10",
        icd10_display="Essential (primary) hypertension",
        snomed_parents=("38341003", "49601007"),  # Hypertensive disorder, Disorder of cardiovascular system
    ),
    "gerd": ConditionCodeEntry(
        key="gerd",
        snomed_code="235595009",
        snomed_display="Gastroesophageal reflux disease",
        icd10_code="K21.9",
        icd10_display="Gastro-esophageal reflux disease without esophagitis",
        snomed_parents=("53619000",),  # Disorder of digestive system
    ),
    "dry_cough": ConditionCodeEntry(
        key="dry_cough",
        snomed_code="11833005",
        snomed_display="Dry cough",
        icd10_code="R05",
        icd10_display="Cough",
        snomed_parents=("49727002",),  # Cough
    ),
    "asthma": ConditionCodeEntry(
        key="asthma",
        snomed_code="195967001",
        snomed_display="Asthma",
        icd10_code="J45.9",
        icd10_display="Asthma, unspecified",
        snomed_parents=("50043002",),  # Disorder of respiratory system
    ),
    "pulmonary_tuberculosis": ConditionCodeEntry(
        key="pulmonary_tuberculosis",
        snomed_code="154283005",
        snomed_display="Pulmonary tuberculosis",
        icd10_code="A15.0",
        icd10_display="Tuberculosis of lung",
        snomed_parents=("56717001", "50043002"),  # Tuberculosis, Disorder of respiratory system
    ),
    "ckd_stage_3": ConditionCodeEntry(
        key="ckd_stage_3",
        snomed_code="433144002",
        snomed_display="Chronic kidney disease stage 3",
        icd10_code="N18.3",
        icd10_display="Chronic kidney disease, stage 3",
        snomed_parents=("709044004",),  # Chronic kidney disease
    ),
    "myocardial_infarction": ConditionCodeEntry(
        key="myocardial_infarction",
        snomed_code="22298006",
        snomed_display="Myocardial infarction",
        icd10_code="I21.9",
        icd10_display="Acute myocardial infarction, unspecified",
        snomed_parents=("414545008", "49601007"),  # Ischemic heart disease, Cardiovascular disorder
    ),
}

# Curated LOINC Lab & Vital Sign Codes with UCUM units and clinical sanity bounds
LOINC_REGISTRY: dict[str, LoincEntry] = {
    "hba1c": LoincEntry(
        key="hba1c",
        loinc_code="4548-4",
        display="Hemoglobin A1c/Hemoglobin.total in Blood",
        six_axis="Hemoglobin A1c/Hemoglobin.total:MFr:Pt:Bld:Qn",
        ucum_unit="%",
        ucum_code="%",
        ref_low=4.0,
        ref_high=5.6,
        plausible_min=3.0,
        plausible_max=20.0,
    ),
    "fasting_glucose": LoincEntry(
        key="fasting_glucose",
        loinc_code="1558-6",
        display="Fasting glucose [Mass/volume] in Serum or Plasma",
        six_axis="Glucose^post CFst:MCnc:Pt:Ser/Plas:Qn",
        ucum_unit="mg/dL",
        ucum_code="mg/dL",
        ref_low=70.0,
        ref_high=99.0,
        plausible_min=20.0,
        plausible_max=900.0,
    ),
    "serum_creatinine": LoincEntry(
        key="serum_creatinine",
        loinc_code="2160-0",
        display="Creatinine [Mass/volume] in Serum or Plasma",
        six_axis="Creatinine:MCnc:Pt:Ser/Plas:Qn",
        ucum_unit="mg/dL",
        ucum_code="mg/dL",
        ref_low=0.7,
        ref_high=1.2,
        plausible_min=0.1,
        plausible_max=25.0,
    ),
    "egfr": LoincEntry(
        key="egfr",
        loinc_code="62238-1",
        display="Glomerular filtration rate/1.73 sq M.predicted [Volume Rate/Area] in Serum, Plasma or Blood",
        six_axis="Glomerular filtration rate/1.73 sq M.predicted:ArVRat:Pt:Ser/Plas/Bld:Qn",
        ucum_unit="mL/min/1.73m2",
        ucum_code="mL/min/{1.73_m2}",
        ref_low=60.0,
        ref_high=120.0,
        plausible_min=2.0,
        plausible_max=200.0,
    ),
    "hemoglobin": LoincEntry(
        key="hemoglobin",
        loinc_code="718-7",
        display="Hemoglobin [Mass/volume] in Blood",
        six_axis="Hemoglobin:MCnc:Pt:Bld:Qn",
        ucum_unit="g/dL",
        ucum_code="g/dL",
        ref_low=13.0,
        ref_high=17.0,
        plausible_min=3.0,
        plausible_max=25.0,
    ),
    "ldl_cholesterol": LoincEntry(
        key="ldl_cholesterol",
        loinc_code="13457-7",
        display="Cholesterol in LDL [Mass/volume] in Serum or Plasma by calculation",
        six_axis="Cholesterol.in LDL:MCnc:Pt:Ser/Plas:Qn:Calculated",
        ucum_unit="mg/dL",
        ucum_code="mg/dL",
        ref_low=0.0,
        ref_high=100.0,
        plausible_min=10.0,
        plausible_max=600.0,
    ),
    "spo2": LoincEntry(
        key="spo2",
        loinc_code="59408-5",
        display="Oxygen saturation in Arterial blood by Pulse oximetry",
        six_axis="Oxygen saturation:MFr:Pt:BldA:Qn:Pulse oximetry",
        ucum_unit="%",
        ucum_code="%",
        ref_low=95.0,
        ref_high=100.0,
        plausible_min=50.0,
        plausible_max=100.0,
        category="vital-signs",
    ),
    "heart_rate": LoincEntry(
        key="heart_rate",
        loinc_code="8867-4",
        display="Heart rate",
        six_axis="Heart rate:NRat:Pt:XXX:Qn",
        ucum_unit="/min",
        ucum_code="/min",
        ref_low=60.0,
        ref_high=100.0,
        plausible_min=25.0,
        plausible_max=250.0,
        category="vital-signs",
    ),
    "systolic_bp": LoincEntry(
        key="systolic_bp",
        loinc_code="8480-6",
        display="Systolic blood pressure",
        six_axis="Intravascular systolic:Pres:Pt:Arterial system:Qn",
        ucum_unit="mmHg",
        ucum_code="mm[Hg]",
        ref_low=90.0,
        ref_high=120.0,
        plausible_min=40.0,
        plausible_max=300.0,
        category="vital-signs",
    ),
    "diastolic_bp": LoincEntry(
        key="diastolic_bp",
        loinc_code="8462-4",
        display="Diastolic blood pressure",
        six_axis="Intravascular diastolic:Pres:Pt:Arterial system:Qn",
        ucum_unit="mmHg",
        ucum_code="mm[Hg]",
        ref_low=60.0,
        ref_high=80.0,
        plausible_min=20.0,
        plausible_max=200.0,
        category="vital-signs",
    ),
}

# Curated Active Ingredients (RxNorm + WHO ATC)
INGREDIENT_REGISTRY: dict[str, DrugIngredientEntry] = {
    "enalapril": DrugIngredientEntry(
        key="enalapril",
        inn="Enalapril",
        rxcui="3827",
        atc_code="C09AA02",
        atc_class_name="ACE inhibitors, plain",
        known_adrs=("persistent dry cough", "hyperkalemia", "angioedema", "dizziness"),
    ),
    "metformin": DrugIngredientEntry(
        key="metformin",
        inn="Metformin",
        rxcui="6809",
        atc_code="A10BA02",
        atc_class_name="Biguanides",
        known_adrs=("gastrointestinal upset", "vitamin B12 deficiency", "lactic acidosis (rare)"),
    ),
    "glimepiride": DrugIngredientEntry(
        key="glimepiride",
        inn="Glimepiride",
        rxcui="25789",
        atc_code="A10BB12",
        atc_class_name="Sulfonylureas",
        known_adrs=("hypoglycemia", "weight gain"),
    ),
    "pantoprazole": DrugIngredientEntry(
        key="pantoprazole",
        inn="Pantoprazole",
        rxcui="40790",
        atc_code="A02BC02",
        atc_class_name="Proton pump inhibitors",
        known_adrs=("headache", "hypomagnesemia (long-term)"),
    ),
    "domperidone": DrugIngredientEntry(
        key="domperidone",
        inn="Domperidone",
        rxcui="3626",
        atc_code="A03FA03",
        atc_class_name="Propulsives",
        known_adrs=("QT prolongation", "dry mouth"),
    ),
    "paracetamol": DrugIngredientEntry(
        key="paracetamol",
        inn="Paracetamol",
        rxcui="161",
        atc_code="N02BE01",
        atc_class_name="Anilides (Analgesics/Antipyretics)",
        known_adrs=("hepatotoxicity in overdose",),
    ),
    "ibuprofen": DrugIngredientEntry(
        key="ibuprofen",
        inn="Ibuprofen",
        rxcui="5640",
        atc_code="M01AE01",
        atc_class_name="NSAIDs (Propionic acid derivatives)",
        known_adrs=("GI bleeding", "acute kidney injury", "worsening hypertension"),
    ),
    "dextromethorphan": DrugIngredientEntry(
        key="dextromethorphan",
        inn="Dextromethorphan",
        rxcui="3289",
        atc_code="R05DA09",
        atc_class_name="Opium alkaloids and derivatives (Cough suppressants)",
        known_adrs=("drowsiness", "dizziness"),
    ),
    "chlorpheniramine": DrugIngredientEntry(
        key="chlorpheniramine",
        inn="Chlorpheniramine",
        rxcui="2400",
        atc_code="R06AB04",
        atc_class_name="Substituted alkylamines (Antihistamines)",
        known_adrs=("sedation", "dry mouth"),
    ),
    "telmisartan": DrugIngredientEntry(
        key="telmisartan",
        inn="Telmisartan",
        rxcui="73494",
        atc_code="C09CA07",
        atc_class_name="Angiotensin II receptor blockers (ARBs)",
        known_adrs=("hyperkalemia", "dizziness"),
    ),
    "amlodipine": DrugIngredientEntry(
        key="amlodipine",
        inn="Amlodipine",
        rxcui="17767",
        atc_code="C08CA01",
        atc_class_name="Dihydropyridine calcium channel blockers",
        known_adrs=("peripheral ankle edema", "flushing"),
    ),
}


def build_codeable_concept(
    codings: list[tuple[str, str, str]],
    original_text: str | None = None,
) -> CodeableConcept:
    """Create a FHIR R4 CodeableConcept preserving both standard codes and verbatim clinician text.

    Args:
        codings: Sequence of (system_uri, code, display) tuples.
        original_text: Raw clinician or label wording (e.g., "Sugar (T2DM)", "Envas 5mg OD").
    """
    coding_objs = [
        Coding(system=system, code=code, display=display)
        for system, code, display in codings
    ]
    return CodeableConcept(coding=coding_objs, text=original_text)


def condition_codeable_concept(key: str, original_text: str | None = None) -> CodeableConcept:
    """Build a dual-coded (SNOMED CT + ICD-10) Condition CodeableConcept from the registry."""
    entry = CONDITION_REGISTRY[key]
    return build_codeable_concept(
        codings=[
            (SYSTEM_SNOMED, entry.snomed_code, entry.snomed_display),
            (SYSTEM_ICD10, entry.icd10_code, entry.icd10_display),
        ],
        original_text=original_text or entry.snomed_display,
    )


def loinc_codeable_concept(key: str, original_text: str | None = None) -> CodeableConcept:
    """Build a LOINC-coded Observation CodeableConcept from the registry."""
    entry = LOINC_REGISTRY[key]
    return build_codeable_concept(
        codings=[(SYSTEM_LOINC, entry.loinc_code, entry.display)],
        original_text=original_text or entry.display,
    )


def drug_codeable_concept(
    ingredient_keys: list[str],
    original_text: str,
) -> CodeableConcept:
    """Build an RxNorm + ATC coded Medication CodeableConcept preserving brand text."""
    codings: list[tuple[str, str, str]] = []
    for k in ingredient_keys:
        entry = INGREDIENT_REGISTRY[k]
        codings.append((SYSTEM_RXNORM, entry.rxcui, entry.inn))
        codings.append((SYSTEM_ATC, entry.atc_code, entry.atc_class_name))
    return build_codeable_concept(codings=codings, original_text=original_text)


def is_snomed_subsumed_by(snomed_code: str, ancestor_code: str) -> bool:
    """Check simple SNOMED CT IS-A subsumption within our curated ontology registry."""
    if snomed_code == ancestor_code:
        return True
    for entry in CONDITION_REGISTRY.values():
        if entry.snomed_code == snomed_code:
            return ancestor_code in entry.snomed_parents
    return False


def is_ace_inhibitor(atc_code: str) -> bool:
    """WHO ATC prefix C09AA identifies plain ACE inhibitors (classic dry-cough class)."""
    return atc_code.upper().startswith("C09AA")
