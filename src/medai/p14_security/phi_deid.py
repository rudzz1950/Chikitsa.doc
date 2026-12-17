"""Indian & clinical PHI de-identification engine for logs, traces, and safe analytics exports."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field


class DeidentificationResult(BaseModel):
    redacted_text: str
    entity_counts: dict[str, int] = Field(default_factory=dict)
    total_redactions: int = 0


_DEID_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("BEARER_TOKEN", re.compile(r"Bearer\s+[A-Za-z0-9._\-]{8,}", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    ("ABHA_ID", re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b"), "[REDACTED_ABHA]"),
    ("AADHAAR", re.compile(r"\b[2-9]\d{3}[\s-]\d{4}[\s-]\d{4}\b"), "[REDACTED_AADHAAR]"),
    ("INDIAN_PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[REDACTED_PAN]"),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("PHONE", re.compile(r"(?:\+91[\s-]?|\+[1-9]\d{0,2}[\s-]?)\d[\d\s-]{7,13}\d\b|\b(?<!\d)[6-9]\d{9}\b"), "[REDACTED_PHONE]"),
    ("PATIENT_ID", re.compile(r"\bPAT-[A-Z0-9\-]+\b"), "[REDACTED_PATIENT_ID]"),
    (
        "MRN_UID",
        re.compile(r"\b((?:MRN|UID|UHID|Reg\s*No|Lab\s*Ref)\s*[:#-]?\s*)[A-Za-z0-9/_-]{4,32}\b", re.IGNORECASE),
        r"\1[REDACTED_ID]",
    ),
    (
        "LABELED_NAME",
        re.compile(
            r"\b((?:Patient(?:\s+Name)?|Consultant|Doctor|Attending|Name)\s*:\s*)(?:Dr\.?\s+)?[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3}",
        ),
        r"\1[REDACTED_NAME]",
    ),
    (
        "DOCTOR_TITLE_NAME",
        re.compile(r"\bDr\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2}\b"),
        "[REDACTED_CLINICIAN]",
    ),
    (
        "DOB",
        re.compile(r"\b((?:DOB|Date\s+of\s+Birth|Birth\s+Date)\s*[:#-]?\s*)\d{2,4}[-/]\d{2}[-/]\d{2,4}\b", re.IGNORECASE),
        r"\1[REDACTED_DOB]",
    ),
    (
        "INDIAN_PIN_ADDRESS",
        re.compile(r"\b((?:PIN|Pincode|Postal)\s*[:#-]?\s*)[1-9]\d{5}\b", re.IGNORECASE),
        r"\1[REDACTED_PIN]",
    ),
)


def deidentify_clinical_text(text: str) -> DeidentificationResult:
    """Detect and redact Indian & clinical PHI identifiers deterministically."""
    out = text
    counts: dict[str, int] = {}
    total = 0
    for label, pattern, replacement in _DEID_RULES:
        out, n = pattern.subn(replacement, out)
        if n > 0:
            counts[label] = counts.get(label, 0) + n
            total += n
    return DeidentificationResult(
        redacted_text=out,
        entity_counts=counts,
        total_redactions=total,
    )
