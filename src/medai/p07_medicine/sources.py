"""P07-03 & P07-04: Authoritative Market-Specific Drug Sources & Zero-PHI Public Label Ingestion."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, Field


@dataclass(frozen=True)
class DrugSourcePolicy:
    source_id: str
    name: str
    market: str
    access_method: str
    base_url: str
    license_and_reuse: str
    phi_allowed: bool = False  # Always False — external calls send public product IDs only


AUTHORITATIVE_SOURCES: dict[str, DrugSourcePolicy] = {
    "rxnav_rxnorm": DrugSourcePolicy(
        source_id="rxnav_rxnorm",
        name="NIH NLM RxNav / RxNorm REST API",
        market="GLOBAL",
        access_method="Public REST API (no API key required)",
        base_url="https://rxnav.nlm.nih.gov/REST",
        license_and_reuse="US NLM public REST access for non-proprietary concept lookup (RxCUI, INN, RxClass/ATC).",
    ),
    "openfda_label": DrugSourcePolicy(
        source_id="openfda_label",
        name="US FDA openFDA Drug Labeling API",
        market="US/GLOBAL",
        access_method="Public REST API",
        base_url="https://api.fda.gov/drug/label.json",
        license_and_reuse="CC0 1.0 Public Domain dedication (openFDA terms).",
    ),
    "dailymed_spl": DrugSourcePolicy(
        source_id="dailymed_spl",
        name="NIH DailyMed Structured Product Labeling",
        market="US/GLOBAL",
        access_method="Public REST API / XML SPL",
        base_url="https://dailymed.nlm.nih.gov/dailymed/services/v2",
        license_and_reuse="Public government drug labeling repository.",
    ),
    "cdsco_nlem_in": DrugSourcePolicy(
        source_id="cdsco_nlem_in",
        name="India CDSCO Approved Drugs / NLEM / Jan Aushadhi Formulary",
        market="IN",
        access_method="Curated public regulator tables & approved package inserts",
        base_url="https://cdsco.gov.in",
        license_and_reuse="Public Indian regulatory reference data; verify label revision per brand.",
    ),
}

_PHI_PATTERNS = [
    re.compile(r"\+[1-9][0-9\-\s]{7,16}"),  # Phone numbers
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),  # Email
    re.compile(r"\bPAT-[A-Z0-9\-]+\b", re.IGNORECASE),  # Patient ID
    re.compile(r"\bcase-\d{3}\b", re.IGNORECASE),  # Case ID
    re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b"),  # ABHA ID
    re.compile(r"\b(patient|symptom|cough|fever|receipt|bill|dob|age)\b", re.IGNORECASE),
]


class PhiLeakageError(ValueError):
    """Raised when an outbound public drug lookup accidentally contains PHI or clinical context."""


def sanitize_public_drug_query(product_query: str) -> str:
    """Enforce zero-PHI outbound policy: allow ONLY clean public drug/ingredient identifiers."""
    cleaned = " ".join(product_query.strip().split())
    if not cleaned or len(cleaned) > 120:
        raise PhiLeakageError("Public drug lookup query must be a short product or ingredient name (<=120 chars).")
    for pat in _PHI_PATTERNS:
        if pat.search(cleaned):
            raise PhiLeakageError(
                "Blocked outbound drug lookup: query appears to contain patient, contact, receipt, or symptom data."
            )
    return cleaned


class PublicDrugLabelRecord(BaseModel):
    query: str
    source_id: str
    source_url: str
    retrieved_at: datetime
    rxcui: str | None = None
    generic_names: list[str] = Field(default_factory=list)
    brand_names: list[str] = Field(default_factory=list)
    pharmacologic_classes: list[str] = Field(default_factory=list)
    adverse_reactions_excerpt: str | None = None
    warnings_excerpt: str | None = None


def fetch_rxnorm_concepts(drug_name: str, timeout: float = 8.0) -> PublicDrugLabelRecord:
    """Query NIH NLM RxNav REST API using ONLY a sanitized public drug identifier."""
    safe_query = sanitize_public_drug_query(drug_name)
    url = f"{AUTHORITATIVE_SOURCES['rxnav_rxnorm'].base_url}/rxcui.json"
    resp = httpx.get(url, params={"name": safe_query}, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    ids = data.get("idGroup", {}).get("rxnormId", [])
    rxcui = ids[0] if ids else None
    return PublicDrugLabelRecord(
        query=safe_query,
        source_id="rxnav_rxnorm",
        source_url=str(resp.request.url),
        retrieved_at=datetime.now(timezone.utc),
        rxcui=rxcui,
        generic_names=[safe_query] if rxcui else [],
    )


def fetch_openfda_drug_label(generic_name: str, timeout: float = 8.0) -> PublicDrugLabelRecord | None:
    """Query openFDA Drug Label API for active ingredients, class, and adverse reactions (zero PHI)."""
    safe_query = sanitize_public_drug_query(generic_name)
    url = AUTHORITATIVE_SOURCES["openfda_label"].base_url
    resp = httpx.get(
        url,
        params={"search": f'openfda.generic_name:"{safe_query}"', "limit": "1"},
        timeout=timeout,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    results: list[dict[str, Any]] = resp.json().get("results", [])
    if not results:
        return None
    item = results[0]
    openfda = item.get("openfda", {})
    adverse = " ".join(item.get("adverse_reactions", []))[:600] or None
    warnings = " ".join(item.get("boxed_warning", item.get("warnings", [])))[:600] or None
    return PublicDrugLabelRecord(
        query=safe_query,
        source_id="openfda_label",
        source_url=str(resp.request.url),
        retrieved_at=datetime.now(timezone.utc),
        rxcui=(openfda.get("rxcui") or [None])[0],
        generic_names=list(openfda.get("generic_name", [])),
        brand_names=list(openfda.get("brand_name", []))[:5],
        pharmacologic_classes=list(openfda.get("pharm_class_epc", [])),
        adverse_reactions_excerpt=adverse,
        warnings_excerpt=warnings,
    )
