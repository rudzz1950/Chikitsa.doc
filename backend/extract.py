"""Deterministic extraction for synthetic documents. All output requires human review."""

import io
import json
import re
from datetime import datetime
from functools import lru_cache

import pymupdf
from PIL import Image
from pydantic import BaseModel, Field


class Candidate(BaseModel):
    kind: str
    raw_text: str
    page: int
    bbox: list[float]
    confidence: float = Field(ge=0, le=1)
    fields: dict
    missing: list[str]


@lru_cache(maxsize=1)
def recognizer():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def scan(data, media):
    if not data or len(data) > 8_000_000 or b"EICAR-STANDARD-ANTIVIRUS-TEST-FILE" in data:
        raise ValueError("Invalid document")
    if media == "application/pdf" and data.startswith(b"%PDF-"):
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or not 1 <= len(doc) <= 20 or doc.embfile_count() or doc.is_repaired:
                raise ValueError("Unsupported PDF")
            for i in range(1, doc.xref_length()):
                if re.search(
                    r"/(JS|JavaScript|Launch|OpenAction|AA|RichMedia|EmbeddedFile|SubmitForm)\b",
                    doc.xref_object(i),
                ):
                    raise ValueError("Active content")
            if any(p.rect.get_area() > 3_000_000 for p in doc):
                raise ValueError("Page too large")
    elif media in ("image/png", "image/jpeg"):
        with Image.open(io.BytesIO(data)) as im:
            if Image.MIME.get(im.format) != media or im.width * im.height > 12_000_000:
                raise ValueError("Invalid image")
            im.verify()
    elif media == "application/json":
        if not isinstance(json.loads(data), dict):
            raise ValueError("Expected object")
    else:
        raise ValueError("Unsupported media")


def lines(data, media):
    def ocr(raw, page):
        results, _ = recognizer()(raw)
        for box, value, confidence in results or []:
            xs, ys = zip(*box)
            yield page, [min(xs), min(ys), max(xs), max(ys)], value, float(confidence)

    if media.startswith("image/"):
        yield from ocr(data, 1)
    else:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            for page in doc:
                words = page.get_text("words")
                if not words:
                    yield from ocr(
                        page.get_pixmap(matrix=pymupdf.Matrix(1.7, 1.7)).tobytes(), page.number + 1
                    )
                    continue
                def _group_rows(word_list):
                    grouped = []
                    for word in sorted(word_list, key=lambda item: (item[1], item[0])):
                        if not grouped or abs(word[1] - grouped[-1][0][1]) > 3:
                            grouped.append([])
                        grouped[-1].append(word)
                    return grouped

                # Detect 2-column pathology/biochemistry layouts with a wide horizontal gutter
                page_w = float(page.rect.width or 600.0)
                mid_x = page_w * 0.5
                left_words = [w for w in words if w[2] <= mid_x - page_w * 0.04]
                right_words = [w for w in words if w[0] >= mid_x + page_w * 0.04]
                spanning_words = [w for w in words if w not in left_words and w not in right_words]
                # Activate 2-column split only when both halves have substantial lines and very few span the gutter
                is_two_col = (
                    len(left_words) >= 6
                    and len(right_words) >= 6
                    and len(spanning_words) <= max(2, int(0.08 * len(words)))
                )
                row_groups = (
                    _group_rows(spanning_words) + _group_rows(left_words) + _group_rows(right_words)
                    if is_two_col
                    else _group_rows(words)
                )
                for row in row_groups:
                    row.sort(key=lambda w: w[0])
                    yield (
                        page.number + 1,
                        [
                            min(w[0] for w in row),
                            min(w[1] for w in row),
                            max(w[2] for w in row),
                            max(w[3] for w in row),
                        ],
                        " ".join(w[4] for w in row),
                        1.0,
                    )


def matches_patient(resource, patient_id):
    """Require every supplied patient-binding field to agree with the selected profile."""
    bindings = [resource[key] for key in ("subject", "patient") if key in resource]
    return bool(bindings) and all(
        isinstance(ref, dict) and ref.get("reference") == f"Patient/{patient_id}"
        for ref in bindings
    )


def validate_observation(data, patient_id):
    from .fhir_validator import validate_fhir_resource

    obj = json.loads(data)
    errors = validate_fhir_resource(
        obj,
        expected_patient_id=patient_id,
        allowed_types={"Observation"},
        require_id=False,
    )
    if errors:
        raise ValueError("Invalid structured observation or patient mismatch: " + "; ".join(errors[:2]))


def extract(data, media, *, patient_id=None):
    scan(data, media)
    if media == "application/json":
        if patient_id is not None:
            validate_observation(data, patient_id)
        obj = json.loads(data)
        if obj.get("resourceType") != "Observation":
            raise ValueError("Only structured observations")
        value = obj.get("valueQuantity", {})
        fields = {
            "name": obj.get("code", {}).get("text"),
            "value": value.get("value"),
            "unit": value.get("unit"),
            "date": obj.get("effectiveDateTime"),
            "status": obj.get("status") or "unknown",
        }
        return [
            Candidate(
                kind="Observation",
                raw_text=data.decode(),
                page=1,
                bbox=[],
                confidence=1,
                fields=fields,
                missing=[k for k, v in fields.items() if v is None],
            ).model_dump()
        ]
    rows = list(lines(data, media))
    result = []
    full = " ".join(r[2] for r in rows)
    devanagari_digits = str.maketrans("०१२३४५६७८९", "0123456789")
    hindi_terms = [
        (re.compile(r"हीमोग्लोबिन"), "Hemoglobin"),
        (re.compile(r"रक्त\s*शर्करा|ग्लूकोज"), "Glucose"),
        (re.compile(r"क्रिएटिनिन"), "Creatinine"),
        (re.compile(r"गोली\.?\s*"), "Tab. "),
        (re.compile(r"कैप्सूल\.?\s*"), "Cap. "),
        (re.compile(r"सिरप\.?\s*"), "Syp. "),
    ]

    def _normalize_line(raw_line: str) -> tuple[str, bool]:
        has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in raw_line)
        norm = raw_line.translate(devanagari_digits)
        for pat, repl in hindi_terms:
            norm = pat.sub(repl, norm)
        return norm, has_devanagari

    page_dates = {}
    for page, _, line, _ in rows:
        norm_line, _ = _normalize_line(line)
        for stamp in re.findall(
            r"(?:Visit Date|Collected|दिनांक|तारीख)\s*:\s*(\d{2}-\d{2}-\d{4})",
            norm_line,
            re.IGNORECASE,
        ):
            try:
                parsed = datetime.strptime(stamp, "%d-%m-%Y").date().isoformat()
            except ValueError:
                parsed = None
            page_dates.setdefault(page, set()).add(parsed)
    current_page = None
    in_notes = False
    in_rx_or_lab_table = False
    for page, box, line, conf in rows:
        if current_page != page:
            current_page = page
            in_notes = False
            in_rx_or_lab_table = False
        norm_line, is_multilingual = _normalize_line(line)
        stamps = page_dates.get(page, set())
        event = next(iter(stamps)) if len(stamps) == 1 else None
        if re.search(r"impression|clinical notes|advice\s*&\s*follow-?up|^sd/-", norm_line, re.IGNORECASE):
            in_notes = True
            in_rx_or_lab_table = False
        if re.match(r"^(?:Rx:|Test Name|जांच\s*नाम)", norm_line, re.IGNORECASE):
            in_notes = False
            in_rx_or_lab_table = True
            continue
        if in_notes:
            continue
        rx = re.search(r"\b(Tab|Cap|Syp)\.\s*(.+)", norm_line, re.IGNORECASE)
        lab = re.match(
            r"^(.+?)\s+([0-9]+(?:\.\d+)?)\s+"
            r"(%|mg/dL|g/dL|mL/min/1\.73m2|mmol/L|U/L|IU/L|mEq/L|ng/mL|pg/mL|uIU/mL|mIU/L|ug/dL|umol/L|cells/uL|mmHg|/min)"
            r"(?:\s+(.*))?$",
            norm_line,
            re.IGNORECASE,
        )
        compact = False
        if not lab and not rx:
            # OCR can collapse spaces. Recover camel-case boundaries while keeping explicit uncertainty.
            lab = re.fullmatch(
                r"([A-Za-z][A-Za-z .-]*[A-Za-z])([0-9]+(?:\.[0-9]+)?)"
                r"(mg/dL|g/dL|mmol/L|U/L|IU/L|mEq/L|ng/mL|pg/mL|mmHg)()",
                norm_line.strip(),
            )
            if lab:
                compact = True
                conf = min(conf, 0.65)
        if lab:
            kind = "Observation"
            lab_name = lab[1].strip()
            if compact:
                lab_name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", lab_name)
                lab_name = re.sub(r"\s{2,}", " ", lab_name).strip()
            fields = {"name": lab_name, "value": float(lab[2]), "unit": lab[3], "reference": lab[4]}
        elif rx:
            kind = "MedicationRequest"
            body = rx[2]
            name = re.split(
                r"\s*\(|\[|\s+\d+(?:\.\d+)?\s*(?:mg|mcg|ml)\b|\s+\d\s*-\s*\d",
                body,
                flags=re.IGNORECASE,
            )[0].strip()
            strength = re.findall(r"(\d+(?:\.\d+)?)\s*(mcg|mg|ml)\b", body, re.IGNORECASE)
            freq = re.search(r"\d\s*-\s*\d\s*-\s*\d|SOS|BD|OD|TDS", body)
            duration = re.search(r"x\s*(\d+)\s*days", body, re.IGNORECASE)
            fields = {
                "name": name,
                "form": {"tab": "tablet", "cap": "capsule", "syp": "syrup"}[rx[1].lower()],
                "strength": " + ".join(" ".join(s) for s in strength) or None,
                "frequency": freq[0].replace(" ", "") if freq else None,
                "duration_days": int(duration[1]) if duration else None,
            }
        else:
            # Preserve unrecognized / illegible rows inside clinical sections (A18 partial documents)
            stripped = norm_line.strip()
            looks_missed_clinical = (
                bool(stripped)
                and not re.match(
                    r"^(?:Patient|Consultant|Visit Date|Collected|Vitals|Diagnosis|Reg No|UID|Page\b|Hospital|Clinic)",
                    stripped,
                    re.IGNORECASE,
                )
                and (
                    "?" in stripped
                    or re.search(r"\b(?:illegible|unclear)\b", stripped, re.IGNORECASE)
                    or (
                        in_rx_or_lab_table
                        and bool(
                            re.search(
                                r"^\d+\.|mg\b|mcg\b|ml\b|g/dL|mg/dL|mmol/L|TDS|BD|OD|SOS",
                                stripped,
                                re.IGNORECASE,
                            )
                        )
                    )
                )
            )
            if looks_missed_clinical:
                result.append(
                    Candidate(
                        kind="Unclassified",
                        raw_text=line,
                        page=page,
                        bbox=box,
                        confidence=min(conf, 0.45),
                        fields={"text": line, "date": event},
                        missing=["structured interpretation", "unrecognized clinical row"],
                    ).model_dump()
                )
            continue
        fields["date"] = event
        extra_missing: list[str] = []
        if compact:
            extra_missing.append("confirm test name and numeric boundary")
        if is_multilingual:
            conf = min(conf, 0.78)
            extra_missing.append("verify multilingual extraction")
        result.append(
            Candidate(
                kind=kind,
                raw_text=line,
                page=page,
                bbox=box,
                confidence=conf,
                fields=fields,
                missing=[k for k, v in fields.items() if v is None] + extra_missing,
            ).model_dump()
        )
    if not result:
        kind = (
            "MedicinePack"
            if re.search("bottle|composition|manufactured", full, re.IGNORECASE)
            else "Receipt"
            if re.search("invoice|receipt|bill|pharmacy", full, re.IGNORECASE)
            else "Unclassified"
        )
        for page, box, line, conf in rows:
            result.append(
                Candidate(
                    kind=kind,
                    raw_text=line,
                    page=page,
                    bbox=box,
                    confidence=conf,
                    fields={"text": line},
                    missing=["structured interpretation"],
                ).model_dump()
            )
    if not result:
        raise ValueError("No legible text")
    return result


def extract_with_llm_fallback(
    data: bytes,
    media: str,
    *,
    patient_id: str | None = None,
    gateway: object | None = None,
    fixture_key: str | None = None,
) -> list[dict]:
    """Tiered clinical document extraction: deterministic PyMuPDF/OCR first, escalating BOTH fully
    unstructured documents AND partial documents with missed/low-confidence rows to ModelGateway."""
    base_candidates = extract(data, media, patient_id=patient_id)
    unstructured = [
        c
        for c in base_candidates
        if "structured interpretation" in (c.get("missing") or [])
        or float(c.get("confidence", 1.0)) < 0.70
    ]
    structured_keep = [c for c in base_candidates if c not in unstructured]
    if not unstructured or gateway is None:
        return base_candidates

    from medai.p06_llm.gateway import GatewayError, InferenceRequest

    inferred_kind = unstructured[0].get("kind", "Unclassified")
    doc_type_map = {
        "Receipt": "pharmacy_receipt",
        "MedicinePack": "medicine_pack",
        "Unclassified": "opd_prescription",
    }
    doc_type = doc_type_map.get(inferred_kind, "opd_prescription")
    ocr_text = "\n".join(str(c.get("raw_text", "")) for c in unstructured)

    try:
        resp = gateway.extract_structured(  # type: ignore[attr-defined]
            InferenceRequest(
                doc_type=doc_type,  # type: ignore[arg-type]
                document_text=ocr_text,
                fixture_key=fixture_key,
            )
        )
    except GatewayError:
        # Graceful degradation: return deterministic OCR candidates for human review
        return base_candidates

    parsed = resp.parsed
    llm_candidates: list[dict] = []
    if doc_type == "pharmacy_receipt":
        for item in parsed.get("items", []):
            name_f = item.get("printed_product_name", {})
            llm_candidates.append(
                Candidate(
                    kind="Purchase",
                    raw_text=str(name_f.get("raw_text") or name_f.get("value") or ""),
                    page=1,
                    bbox=[],
                    confidence=float(name_f.get("confidence", 0.8)),
                    fields={
                        "product_as_printed": name_f.get("value"),
                        "pack_size": (item.get("pack_size_text") or {}).get("value"),
                        "quantity": (item.get("quantity") or {}).get("value"),
                        "use_confirmed": False,
                        "extraction_source": f"multimodal_llm:{resp.metrics.model_id}",
                    },
                    missing=["use_confirmed (receipt alone never proves use)"],
                ).model_dump()
            )
    elif doc_type == "opd_prescription":
        for med in parsed.get("medications", []):
            name_f = med.get("brand_or_drug_name", {})
            str_f = med.get("strength", {})
            freq_f = med.get("frequency_pattern", {})
            missing = [
                k
                for k, f in (("name", name_f), ("strength", str_f), ("frequency", freq_f))
                if f.get("value") is None
                or f.get("status") in {"missing", "illegible", "uncertain"}
            ]
            llm_candidates.append(
                Candidate(
                    kind="MedicationRequest",
                    raw_text=str(name_f.get("raw_text") or name_f.get("value") or ""),
                    page=1,
                    bbox=[],
                    confidence=min(
                        float(name_f.get("confidence", 0.5)),
                        float(str_f.get("confidence", 0.5)),
                    ),
                    fields={
                        "name": name_f.get("value"),
                        "strength": str_f.get("value"),
                        "frequency": freq_f.get("value"),
                        "extraction_source": f"multimodal_llm:{resp.metrics.model_id}",
                    },
                    missing=missing,
                ).model_dump()
            )
    elif doc_type == "medicine_pack":
        brand_f = parsed.get("brand_name", {})
        llm_candidates.append(
            Candidate(
                kind="Purchase",
                raw_text=str(brand_f.get("raw_text") or brand_f.get("value") or ""),
                page=1,
                bbox=[],
                confidence=float(brand_f.get("confidence", 0.8)),
                fields={
                    "product_as_printed": brand_f.get("value"),
                    "pack_volume": (parsed.get("pack_volume_or_count") or {}).get("value"),
                    "composition": [
                        c.get("value")
                        for c in parsed.get("composition_lines", [])
                        if c.get("value")
                    ],
                    "use_confirmed": False,
                    "extraction_source": f"multimodal_llm:{resp.metrics.model_id}",
                },
                missing=[],
            ).model_dump()
        )

    return structured_keep + (llm_candidates or unstructured)
