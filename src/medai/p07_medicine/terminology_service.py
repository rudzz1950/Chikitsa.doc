"""Live Cached Public Terminology Service (NLM Clinical Tables ICD-10-CM & LOINC).

A20 & A21: Enforces strict controlled-vocabulary allowlist validation (never relying solely on
regex blocklists) before calling any external public terminology API and caches results keyed
by (system, normalized_term, max_results) so smaller queries never truncate larger subsequent ones.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

import httpx
from pydantic import BaseModel

from medai.p07_medicine.sources import sanitize_public_drug_query

_CONTROLLED_TERM_RE = re.compile(r"^[A-Za-z][A-Za-z0-9\s\-/\(\)\.]{1,47}$")
_LONG_DIGIT_RE = re.compile(r"\d{5,}")
_DATE_LIKE_RE = re.compile(r"\b\d{4}[-/]\d{2}[-/]\d{2}\b|\b\d{2}[-/]\d{2}[-/]\d{4}\b")


def validate_controlled_clinical_term(term: str) -> str:
    """Strict allowlist validator for outbound public terminology queries (zero-PHI egress guard)."""
    safe = sanitize_public_drug_query(term)
    if _LONG_DIGIT_RE.search(safe) or _DATE_LIKE_RE.search(safe):
        raise ValueError(
            "Blocked outbound terminology lookup: numeric identifier or date-like token not permitted."
        )
    tokens = safe.split()
    if len(tokens) > 5 or not _CONTROLLED_TERM_RE.match(safe):
        raise ValueError(
            "Blocked outbound terminology lookup: query must be a short controlled clinical term (<=5 words)."
        )
    return safe


class TerminologyMatch(BaseModel):
    system: str  # icd10cm | loinc | rxnorm
    code: str
    display: str
    source_url: str
    retrieved_at: datetime


class PublicTerminologyService:
    """Cached zero-PHI lookup client for NLM ICD-10-CM and LOINC."""

    ICD10_API = "https://clinicaltables.nlm.nih.gov/api/icd10cm/v3/search"
    LOINC_API = "https://clinicaltables.nlm.nih.gov/api/loinc_items/v3/search"

    def __init__(self, timeout: float = 8.0) -> None:
        self.timeout = timeout
        self._cache: dict[tuple[str, str, int], list[TerminologyMatch]] = {}

    def search_icd10(self, term: str, max_results: int = 5) -> list[TerminologyMatch]:
        safe = validate_controlled_clinical_term(term)
        limit = max(1, min(max_results, 25))
        key = ("icd10cm", safe.lower(), limit)
        if key in self._cache:
            return list(self._cache[key])

        resp = httpx.get(
            self.ICD10_API,
            params={"sf": "code,name", "terms": safe, "maxList": str(limit)},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        # NLM Clinical Tables format: [total, [codes], extra, [[code, display], ...]]
        rows = payload[3] if isinstance(payload, list) and len(payload) >= 4 else []
        now = datetime.now(timezone.utc)
        matches = [
            TerminologyMatch(
                system="icd10cm",
                code=str(row[0]),
                display=str(row[1]),
                source_url=str(resp.request.url),
                retrieved_at=now,
            )
            for row in rows
            if isinstance(row, list) and len(row) >= 2
        ]
        self._cache[key] = matches
        return list(matches)

    def search_loinc(self, test_name: str, max_results: int = 5) -> list[TerminologyMatch]:
        safe = validate_controlled_clinical_term(test_name)
        limit = max(1, min(max_results, 25))
        key = ("loinc", safe.lower(), limit)
        if key in self._cache:
            return list(self._cache[key])

        resp = httpx.get(
            self.LOINC_API,
            params={"terms": safe, "maxList": str(limit)},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        codes = payload[1] if isinstance(payload, list) and len(payload) >= 2 else []
        rows = payload[3] if isinstance(payload, list) and len(payload) >= 4 else []
        now = datetime.now(timezone.utc)
        matches: list[TerminologyMatch] = []
        for idx, code in enumerate(codes):
            disp = str(rows[idx][0]) if idx < len(rows) and rows[idx] else str(code)
            matches.append(
                TerminologyMatch(
                    system="loinc",
                    code=str(code),
                    display=disp,
                    source_url=str(resp.request.url),
                    retrieved_at=now,
                )
            )
        self._cache[key] = matches
        return list(matches)
