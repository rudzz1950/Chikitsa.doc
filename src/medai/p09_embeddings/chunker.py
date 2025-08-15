"""P09-03: Clinical Section-Aware Chunking with Mandatory Metadata & Source Character Offsets.

Supports:
1. Free-text clinical notes / discharge summaries / radiology reports (section heading aware).
2. FHIR R4 collection & transaction Bundles (e.g., data/synthetic/case-XXX/history.json & golden cases).
3. Separate pharmacy purchase records (explicitly tagged unconfirmed, never asserted as active meds).

Strictly excludes evaluation files (`questions.json`) from indexing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

VerificationState = Literal["verified", "patient_reported", "unconfirmed", "rejected"]

CLINICAL_SECTION_PATTERN = re.compile(
    r"^(?P<header>"
    r"Chief Complaint|History of Present Illness|HPI|Past Medical History|PMH|"
    r"Medications|Current Medications|Allergies|Investigations|Laboratory Results|"
    r"Study|Findings|Impression|Assessment & Plan|Assessment and Plan|Diagnosis|"
    r"Discharge Advice|Follow-Up|Plan|Rx"
    r")\s*:\s*$",
    re.IGNORECASE | re.MULTILINE,
)


class ClinicalChunk(BaseModel):
    """Canonical clinical chunk with strict tenant, provenance, offset, and verification metadata."""

    chunk_id: str
    patient_id: str
    encounter_id: str | None = None
    visit_date: str | None = None  # ISO YYYY-MM-DD
    hospital: str | None = None
    doctor: str | None = None
    doc_type: str
    section: str
    source_id: str
    source_version: str = "v1"
    chunk_index: int = 0
    char_start: int = 0
    char_end: int = 0
    verification_state: VerificationState = "verified"
    content: str
    contextual_text: str
    content_sha256: str
    metadata: dict[str, Any] = Field(default_factory=dict)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalize_section_slug(header: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", header.lower()).strip("_")


def _format_contextual_header(
    visit_date: str | None,
    hospital: str | None,
    doc_type: str,
    section: str,
    content: str,
) -> str:
    prefix = f"[{visit_date or 'undated'} | {hospital or 'unknown_facility'} | {doc_type} | {section}]"
    return f"{prefix} {content.strip()}"


def chunk_clinical_note(
    text: str,
    *,
    patient_id: str,
    source_id: str,
    doc_type: str = "opd_note",
    encounter_id: str | None = None,
    visit_date: str | None = None,
    hospital: str | None = None,
    doctor: str | None = None,
    source_version: str = "v1",
    verification_state: VerificationState = "verified",
    max_chars: int = 1200,
    overlap_chars: int = 160,
) -> list[ClinicalChunk]:
    """Split a free-text clinical document on clinical section headers while preserving exact source offsets."""
    matches = list(CLINICAL_SECTION_PATTERN.finditer(text))
    sections: list[tuple[str, int, int]] = []

    if not matches:
        sections.append(("clinical_narrative", 0, len(text)))
    else:
        if matches[0].start() > 0 and text[: matches[0].start()].strip():
            sections.append(("header", 0, matches[0].start()))
        for i, m in enumerate(matches):
            sec_name = _normalize_section_slug(m.group("header"))
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            sections.append((sec_name, start, end))

    chunks: list[ClinicalChunk] = []
    chunk_idx = 0
    for sec_name, sec_start, sec_end in sections:
        sec_text = text[sec_start:sec_end].strip()
        if not sec_text:
            continue
        # Bounded sub-chunking only if section exceeds max_chars
        if len(sec_text) <= max_chars:
            sub_spans = [(sec_start, sec_end, sec_text)]
        else:
            sub_spans = []
            cursor = 0
            while cursor < len(sec_text):
                sub_end = min(cursor + max_chars, len(sec_text))
                if sub_end < len(sec_text):
                    # Try breaking on sentence boundary
                    period_pos = sec_text.rfind(". ", cursor + max_chars // 2, sub_end)
                    if period_pos != -1:
                        sub_end = period_pos + 1
                piece = sec_text[cursor:sub_end].strip()
                if piece:
                    sub_spans.append((sec_start + cursor, sec_start + sub_end, piece))
                if sub_end >= len(sec_text):
                    break
                cursor = max(sub_end - overlap_chars, cursor + 1)

        for c_start, c_end, piece in sub_spans:
            ctx = _format_contextual_header(visit_date, hospital, doc_type, sec_name, piece)
            chunks.append(
                ClinicalChunk(
                    chunk_id=f"{patient_id}:{source_id}:{source_version}:{chunk_idx}",
                    patient_id=patient_id,
                    encounter_id=encounter_id,
                    visit_date=visit_date,
                    hospital=hospital,
                    doctor=doctor,
                    doc_type=doc_type,
                    section=sec_name,
                    source_id=source_id,
                    source_version=source_version,
                    chunk_index=chunk_idx,
                    char_start=c_start,
                    char_end=c_end,
                    verification_state=verification_state,
                    content=piece,
                    contextual_text=ctx,
                    content_sha256=_sha256_text(piece),
                )
            )
            chunk_idx += 1

    return chunks


def _extract_date_prefix(val: str | None) -> str | None:
    if not val:
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})", val)
    return m.group(1) if m else None


def chunk_fhir_bundle_file(
    bundle_path: Path,
    *,
    patient_id_override: str | None = None,
    purchases_path: Path | None = None,
) -> list[ClinicalChunk]:
    """Convert a FHIR R4 Bundle (`history.json` or golden bundle) + optional `purchases.json` into chunks.

    Never reads `questions.json`.
    """
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    entries = bundle.get("entry", [])
    resources = [e["resource"] for e in entries if isinstance(e, dict) and "resource" in e]

    # Map Organizations and Patient ID
    org_names: dict[str, str] = {}
    patient_id = patient_id_override
    for r in resources:
        rt = r.get("resourceType")
        if rt == "Patient" and not patient_id:
            patient_id = r.get("id")
        elif rt == "Organization" and r.get("id"):
            org_names[f"Organization/{r['id']}"] = r.get("name", r["id"])
    if not patient_id:
        raise ValueError(f"Could not determine patient_id in {bundle_path}")

    # Map Encounter -> (date, hospital)
    enc_meta: dict[str, tuple[str | None, str | None]] = {}
    for r in resources:
        if r.get("resourceType") == "Encounter" and r.get("id"):
            d = _extract_date_prefix((r.get("period") or {}).get("start"))
            org_ref = (r.get("serviceProvider") or {}).get("reference", "")
            enc_meta[f"Encounter/{r['id']}"] = (d, org_names.get(org_ref))

    chunks: list[ClinicalChunk] = []

    def _add(
        source_id: str,
        doc_type: str,
        section: str,
        content: str,
        visit_date: str | None = None,
        encounter_id: str | None = None,
        hospital: str | None = None,
        verification_state: VerificationState = "verified",
        extra_meta: dict[str, Any] | None = None,
    ) -> None:
        ctx = _format_contextual_header(visit_date, hospital, doc_type, section, content)
        chunks.append(
            ClinicalChunk(
                chunk_id=f"{patient_id}:{source_id}:v1:0",
                patient_id=patient_id,  # type: ignore[arg-type]
                encounter_id=encounter_id,
                visit_date=visit_date,
                hospital=hospital,
                doc_type=doc_type,
                section=section,
                source_id=source_id,
                source_version="v1",
                chunk_index=0,
                char_start=0,
                char_end=len(content),
                verification_state=verification_state,
                content=content,
                contextual_text=ctx,
                content_sha256=_sha256_text(content),
                metadata=extra_meta or {},
            )
        )

    for r in resources:
        rt = r.get("resourceType")
        rid = r.get("id", "unknown")
        source_ref = f"{rt}/{rid}"
        enc_ref = (r.get("encounter") or {}).get("reference")
        enc_date, enc_hosp = enc_meta.get(enc_ref or "", (None, None))

        if rt == "Condition":
            code = r.get("code") or {}
            codings = code.get("coding") or []
            code_str = ", ".join(f"{c.get('code')} ({c.get('display', '')})" for c in codings if c.get("code"))
            label = code.get("text") or code_str or "Condition"
            status = ((r.get("clinicalStatus") or {}).get("coding") or [{}])[0].get("code", "unknown")
            onset = _extract_date_prefix(r.get("onsetDateTime")) or enc_date
            abate = _extract_date_prefix(r.get("abatementDateTime"))
            text = f"Diagnosis: {label}. Codes: {code_str}. Clinical status: {status}. Onset: {onset}."
            if abate:
                text += f" Resolved/Abatement: {abate}."
            _add(source_ref, "fhir_condition", "diagnoses", text, visit_date=onset, encounter_id=enc_ref, hospital=enc_hosp)

        elif rt == "MedicationStatement":
            med = r.get("medicationCodeableConcept") or {}
            med_text = med.get("text") or ((med.get("coding") or [{}])[0].get("display") or "Medication")
            status = r.get("status", "unknown")
            period = r.get("effectivePeriod") or {}
            start = _extract_date_prefix(period.get("start")) or enc_date
            end = _extract_date_prefix(period.get("end"))
            reasons = [sr.get("text", "") for sr in (r.get("statusReason") or []) if sr.get("text")]
            dosage = "; ".join(d.get("text", "") for d in (r.get("dosage") or []) if d.get("text"))
            text = f"Medication: {med_text}. Status: {status}. Start: {start}."
            if end:
                text += f" End: {end}."
            if reasons:
                text += f" Stop reason: {', '.join(reasons)}."
            if dosage:
                text += f" Dosage: {dosage}."
            _add(
                source_ref,
                "fhir_medication_statement",
                "medications",
                text,
                visit_date=start,
                encounter_id=enc_ref,
                hospital=enc_hosp,
                extra_meta={"status": status, "stop_reason": reasons},
            )

        elif rt == "AllergyIntolerance":
            substance = (r.get("code") or {}).get("text") or (
                ((r.get("code") or {}).get("coding") or [{}])[0].get("display", "Unknown substance")
            )
            reactions = []
            for rxn in r.get("reaction") or []:
                for m in rxn.get("manifestation") or []:
                    reactions.append(m.get("text") or ((m.get("coding") or [{}])[0].get("display", "")))
            rec_date = _extract_date_prefix(r.get("recordedDate"))
            text = f"Allergy: {substance}. Reaction: {', '.join(x for x in reactions if x) or 'documented'}."
            _add(source_ref, "fhir_allergy", "allergies", text, visit_date=rec_date)

        elif rt == "Observation":
            code = r.get("code") or {}
            label = code.get("text") or ((code.get("coding") or [{}])[0].get("display", "Observation"))
            loinc = ((code.get("coding") or [{}])[0].get("code"))
            eff = _extract_date_prefix(r.get("effectiveDateTime")) or enc_date
            vq = r.get("valueQuantity")
            vs = r.get("valueString")
            notes = " ".join(n.get("text", "") for n in (r.get("note") or []))
            cats = [
                c.get("code", "")
                for cat in (r.get("category") or [])
                for c in (cat.get("coding") or [])
            ]
            if vq and vq.get("value") is not None:
                val_str = f"{vq['value']} {vq.get('unit', '')}".strip()
                section = "vitals_and_wearables" if "vital-signs" in cats else "investigations"
                text = f"Lab/Observation: {label} (LOINC {loinc or 'N/A'}) = {val_str} on {eff}. {notes}".strip()
                vstate: VerificationState = "verified"
            else:
                val_str = vs or notes or label
                section = "symptoms"
                text = f"Reported symptom/observation: {label} — {val_str} on {eff}."
                vstate = "patient_reported"
            _add(
                source_ref,
                "fhir_observation",
                section,
                text,
                visit_date=eff,
                encounter_id=enc_ref,
                hospital=enc_hosp,
                verification_state=vstate,
                extra_meta={"loinc": loinc},
            )

        elif rt == "DiagnosticReport":
            title = (r.get("code") or {}).get("text", "Diagnostic Report")
            eff = _extract_date_prefix(r.get("effectiveDateTime")) or enc_date
            conclusion = r.get("conclusion", "")
            text = f"Diagnostic Report: {title} ({eff}). Impression: {conclusion}"
            _add(source_ref, "fhir_diagnostic_report", "impression", text, visit_date=eff, encounter_id=enc_ref, hospital=enc_hosp)

    if purchases_path and purchases_path.exists():
        purchases = json.loads(purchases_path.read_text(encoding="utf-8"))
        for p in purchases:
            pid = p.get("id") or p.get("purchase_id", "buy")
            pdate = _extract_date_prefix(p.get("purchased_at"))
            prod = p.get("product_as_printed") or p.get("printed_product_name", "Unknown product")
            sym = p.get("reported_symptom") or p.get("linked_symptom_text")
            use_conf = bool(p.get("use_confirmed", False))
            text = (
                f"Pharmacy purchase ({pid}): {prod} purchased on {pdate}. "
                f"Linked symptom: {sym or 'unknown'}. "
                f"Consumption status: {'confirmed' if use_conf else 'use unconfirmed — receipt alone does not prove use'}."
            )
            _add(
                pid,
                "pharmacy_purchase",
                "purchases",
                text,
                visit_date=pdate,
                verification_state="unconfirmed" if not use_conf else "patient_reported",
                extra_meta={"use_confirmed": use_conf, "reported_symptom": sym},
            )

    return chunks
