"""P10-03: Clinical Query Normalization, Medical Synonym Expansion & Exact Brand/Dose Preservation."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

# Exact token patterns to preserve verbatim (doses, brand-strength hyphens, LOINC/ICD-10 codes, labs)
_PRESERVED_TOKEN_RE = re.compile(
    r"\b(?:"
    r"\d+(?:\.\d+)?\s*(?:mg|mcg|mL|g|%|mmHg|mmol/L|mg/dL|IU)\b|"
    r"[A-Za-z]+-[A-Za-z0-9]+|"
    r"HbA1c|SpO2|eGFR|CBC|LFT|KFT|GERD|T2DM|CKD|ATT|ECG|"
    r"[A-Z]\d{2}(?:\.\d{1,2})?|"
    r"\d{4,5}-\d"
    r")",
    re.IGNORECASE,
)

CLINICAL_SYNONYMS: dict[str, list[str]] = {
    "shortness of breath": ["dyspnea", "breathlessness"],
    "dyspnea": ["shortness of breath", "breathlessness"],
    "sugar": ["type 2 diabetes mellitus", "diabetes", "hba1c", "glucose"],
    "bp": ["blood pressure", "hypertension", "systolic", "diastolic"],
    "high bp": ["hypertension", "essential hypertension"],
    "heart attack": ["myocardial infarction", "mi"],
    "kidney": ["renal", "creatinine", "egfr", "ckd"],
    "stopped": ["discontinued", "completed", "stop reason", "statusreason"],
    "discontinued": ["stopped", "stop reason"],
    "acid reflux": ["gerd", "gastroesophageal reflux"],
    "envas": ["enalapril", "ace inhibitor"],
    "enam": ["enalapril", "ace inhibitor"],
    "dolo": ["paracetamol", "acetaminophen"],
    "calpol": ["paracetamol", "acetaminophen"],
    "glycomet": ["metformin", "glimepiride"],
    "pan-d": ["pantoprazole", "domperidone"],
    "taken": ["used", "consumption", "use confirmed", "use unconfirmed"],
    "used": ["taken", "consumption", "use unconfirmed", "receipt"],
    "t2dm": ["type 2 diabetes mellitus", "diabetes", "hba1c", "glucose", "metformin"],
    "htn": ["hypertension", "blood pressure", "antihypertensive"],
    "ckd": ["chronic kidney disease", "creatinine", "egfr", "renal"],
    "acei": ["ace inhibitor", "enalapril", "ramipril", "lisinopril"],
    "arb": ["angiotensin receptor blocker", "telmisartan", "losartan", "olmesartan"],
    "gerd": ["acid reflux", "gastroesophageal reflux", "pantoprazole", "omeprazole"],
    "sob": ["shortness of breath", "dyspnea", "breathlessness"],
    "mi": ["myocardial infarction", "heart attack", "coronary"],
    "afib": ["atrial fibrillation", "anticoagulant", "apixaban", "warfarin"],
    "chf": ["congestive heart failure", "heart failure"],
    "aki": ["acute kidney injury", "creatinine", "egfr"],
    "lft": ["liver function", "alt", "ast", "sgpt", "sgot", "bilirubin"],
    "kft": ["kidney function", "creatinine", "urea", "bun", "egfr", "potassium"],
    "cbc": ["hemoglobin", "wbc", "platelet", "complete blood count"],
    "fbs": ["fasting blood glucose", "fasting glucose", "sugar"],
    "ppbs": ["postprandial glucose", "blood glucose"],
}


class ProcessedQuery(BaseModel):
    original_query: str
    normalized_query: str
    expanded_query: str
    preserved_tokens: list[str] = Field(default_factory=list)
    added_synonyms: list[str] = Field(default_factory=list)


def process_clinical_query(query: str) -> ProcessedQuery:
    """Normalize query, expand clinical synonyms, and preserve exact drug/dose/code tokens."""
    cleaned = " ".join(query.strip().split())
    lower = cleaned.lower()

    preserved: list[str] = []
    seen_p: set[str] = set()
    for m in _PRESERVED_TOKEN_RE.finditer(cleaned):
        tok = m.group(0).strip()
        if tok.lower() not in seen_p:
            seen_p.add(tok.lower())
            preserved.append(tok)

    added: list[str] = []
    seen_s: set[str] = set()
    for trigger, syns in CLINICAL_SYNONYMS.items():
        if re.search(rf"\b{re.escape(trigger)}\b", lower):
            for s in syns:
                if s not in lower and s not in seen_s:
                    seen_s.add(s)
                    added.append(s)

    expanded_parts = [cleaned]
    if added:
        expanded_parts.append(" ".join(added))
    if preserved:
        expanded_parts.append(" ".join(preserved))

    return ProcessedQuery(
        original_query=query,
        normalized_query=lower,
        expanded_query=" ".join(expanded_parts),
        preserved_tokens=preserved,
        added_synonyms=added,
    )
