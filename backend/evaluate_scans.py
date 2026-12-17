"""A18: Held-out OCR & extraction evaluation across clean, degraded, multi-page, multilingual
(Hindi/Devanagari + English), and simulated handwritten scans.

Reports field accuracy, unit errors, abstentions, and review-flagging rates separately without
overstating clinical handwriting accuracy.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from .extract import extract


def _load_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _eval_rendered_lab_scans() -> list[dict]:
    results = []
    for idx, (name, value, unit) in enumerate(
        [
            ("Marker A", 32, "mg/dL"),
            ("Marker B", 4.5, "mmol/L"),
            ("Marker C", 8.2, "g/dL"),
            ("Panel D", 54, "U/L"),
        ]
    ):
        output = io.BytesIO()
        pdf = Canvas(output, pagesize=(380, 120))
        pdf.setFont("Helvetica", 15)
        pdf.drawString(20, 78, f"Collected: 0{idx + 1}-05-2025")
        pdf.drawString(20, 42, f"{name} {value} {unit}")
        pdf.save()
        with pymupdf.open(stream=output.getvalue(), filetype="pdf") as document:
            raster = document[0].get_pixmap(matrix=pymupdf.Matrix(2, 2))
            original = Image.open(io.BytesIO(raster.tobytes("png")))
        for mode, image in [
            ("clean", original),
            (
                "degraded",
                original.rotate(2, fillcolor="white").filter(ImageFilter.GaussianBlur(1.4)),
            ),
        ]:
            buf = io.BytesIO()
            image.save(buf, "JPEG", quality=40 if mode == "degraded" else 95)
            try:
                candidates = extract(buf.getvalue(), "image/jpeg")
            except ValueError:
                candidates = []
            labs = [item["fields"] for item in candidates if item["kind"] == "Observation"]
            fields = labs[0] if len(labs) == 1 else {}
            expected = {"name": name, "unit": unit, "value": value, "date": f"2025-05-0{idx + 1}"}
            unit_error = bool(labs) and fields.get("unit") != unit
            results.append(
                {
                    "category": f"rendered_scan_{mode}",
                    "case": idx,
                    "mode": mode,
                    "abstained": not labs,
                    "extracted_rows": len(labs),
                    "unit_error": unit_error,
                    "low_confidence": any(item["confidence"] < 0.8 for item in candidates),
                    "correct": {k: fields.get(k) == v for k, v in expected.items()},
                }
            )
    return results


def _eval_multipage_isolated_dates() -> list[dict]:
    """Multi-page PDF where each page carries a distinct collection date (no cross-page bleed)."""
    output = io.BytesIO()
    pdf = Canvas(output, pagesize=(460, 200))
    pages = [
        ("10-01-2025", "2025-01-10", "Serum Creatinine", 1.1, "mg/dL"),
        ("15-03-2025", "2025-03-15", "Hemoglobin", 13.4, "g/dL"),
        ("22-06-2025", "2025-06-22", "Serum Potassium", 4.4, "mEq/L"),
    ]
    for stamp, _, name, val, unit in pages:
        pdf.setFont("Helvetica", 12)
        pdf.drawString(30, 150, f"Collected: {stamp}")
        pdf.drawString(30, 120, "Test Name Result Unit")
        pdf.drawString(30, 90, f"{name} {val} {unit}")
        pdf.showPage()
    pdf.save()
    candidates = extract(output.getvalue(), "application/pdf")
    labs = [c for c in candidates if c["kind"] == "Observation"]
    out = []
    for idx, (_, iso_date, name, val, unit) in enumerate(pages):
        matched = [c for c in labs if c["page"] == idx + 1]
        fields = matched[0]["fields"] if len(matched) == 1 else {}
        expected = {"name": name, "value": val, "unit": unit, "date": iso_date}
        out.append(
            {
                "category": "multipage_date_isolation",
                "case": idx,
                "mode": f"page_{idx + 1}",
                "abstained": not matched,
                "extracted_rows": len(matched),
                "unit_error": bool(matched) and fields.get("unit") != unit,
                "low_confidence": any(c["confidence"] < 0.8 for c in matched),
                "correct": {k: fields.get(k) == v for k, v in expected.items()},
            }
        )
    return out


def _eval_multilingual_hindi_english() -> list[dict]:
    """Held-out bilingual Hindi (Devanagari) + English Indian clinical PDFs."""
    font_candidates = [
        r"C:\Windows\Fonts\Nirmala.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    font_name = None
    for fpath in font_candidates:
        if Path(fpath).is_file():
            try:
                pdfmetrics.registerFont(TTFont("HindiSans", fpath, subfontIndex=0))
                font_name = "HindiSans"
                break
            except (OSError, ValueError, RuntimeError):
                font_name = None

    cases = [
        ("दिनांक: १४-०५-२०२५", "हीमोग्लोबिन ११.४ g/dL", "Hemoglobin", 11.4, "g/dL", "2025-05-14"),
        ("तारीख: १८-०५-२०२५", "ग्लूकोज १४२ mg/dL", "Glucose", 142.0, "mg/dL", "2025-05-18"),
        ("दिनांक: २२-०५-२०२५", "क्रिएटिनिन १.३ mg/dL", "Creatinine", 1.3, "mg/dL", "2025-05-22"),
    ]
    out = []
    for idx, (date_line, lab_line, exp_name, exp_val, exp_unit, exp_date) in enumerate(cases):
        if font_name is None:
            out.append(
                {
                    "category": "multilingual_hindi_english",
                    "case": idx,
                    "mode": "font_unavailable",
                    "abstained": True,
                    "extracted_rows": 0,
                    "unit_error": False,
                    "low_confidence": True,
                    "correct": {"name": False, "value": False, "unit": False, "date": False},
                }
            )
            continue
        buf = io.BytesIO()
        pdf = Canvas(buf, pagesize=(420, 140))
        pdf.setFont(font_name, 13)
        pdf.drawString(24, 92, date_line)
        pdf.drawString(24, 52, lab_line)
        pdf.save()
        try:
            candidates = extract(buf.getvalue(), "application/pdf")
        except ValueError:
            candidates = []
        labs = [c for c in candidates if c["kind"] == "Observation"]
        fields = labs[0]["fields"] if len(labs) == 1 else {}
        expected = {"name": exp_name, "value": exp_val, "unit": exp_unit, "date": exp_date}
        out.append(
            {
                "category": "multilingual_hindi_english",
                "case": idx,
                "mode": "bilingual_devanagari_pdf",
                "abstained": not labs,
                "extracted_rows": len(labs),
                "unit_error": bool(labs) and fields.get("unit") != exp_unit,
                "low_confidence": all(c["confidence"] < 0.8 for c in candidates) if candidates else True,
                "correct": {k: fields.get(k) == v for k, v in expected.items()},
            }
        )
    return out


def _eval_simulated_handwritten_scans() -> list[dict]:
    """Held-out simulated cursive/handwritten scans rendered with script fonts + blur/tilt.
    Honest clinical safety rule: handwritten OCR must either abstain or flag low confidence
    for human review — never silently produce unreviewed high-confidence facts."""
    hw_font = _load_font(
        [
            r"C:\Windows\Fonts\segoesc.ttf",
            r"C:\Windows\Fonts\segoepr.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
        ],
        size=28,
    )
    cases = [
        ("Collected: 04-06-2025", "Glucose 136 mg/dL", "Glucose", 136.0, "mg/dL", "2025-06-04"),
        ("Collected: 09-06-2025", "Hemoglobin 12.1 g/dL", "Hemoglobin", 12.1, "g/dL", "2025-06-09"),
        ("Visit Date: 12-06-2025", "Tab. Envas 5 mg 1-0-0", "Envas", None, None, "2025-06-12"),
    ]
    out = []
    for idx, (line1, line2, exp_name, exp_val, exp_unit, exp_date) in enumerate(cases):
        img = Image.new("RGB", (640, 220), color=(248, 246, 240))
        draw = ImageDraw.Draw(img)
        draw.text((28, 36), line1, fill=(30, 35, 75), font=hw_font)
        draw.text((28, 108), line2, fill=(30, 35, 75), font=hw_font)
        img = img.rotate(-2.5, fillcolor=(248, 246, 240)).filter(ImageFilter.GaussianBlur(0.8))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=55)
        try:
            candidates = extract(buf.getvalue(), "image/jpeg")
        except ValueError:
            candidates = []
        structured = [c for c in candidates if c["kind"] in ("Observation", "MedicationRequest")]
        fields = structured[0]["fields"] if len(structured) == 1 else {}
        expected = {"name": exp_name, "value": exp_val, "unit": exp_unit, "date": exp_date}
        correct = {
            k: (fields.get(k) == v if v is not None else True)
            for k, v in expected.items()
        }
        unit_error = bool(structured) and exp_unit is not None and fields.get("unit") != exp_unit
        out.append(
            {
                "category": "simulated_handwritten_scan",
                "case": idx,
                "mode": "script_font_skewed",
                "abstained": not structured,
                "extracted_rows": len(structured),
                "unit_error": unit_error,
                "low_confidence": (
                    not structured
                    or any(c["confidence"] < 0.8 or bool(c.get("missing")) for c in candidates)
                ),
                "correct": correct,
            }
        )
    return out


def evaluate() -> dict:
    results = (
        _eval_rendered_lab_scans()
        + _eval_multipage_isolated_dates()
        + _eval_multilingual_hindi_english()
        + _eval_simulated_handwritten_scans()
    )
    by_category: dict[str, dict] = {}
    for row in results:
        cat = row["category"]
        agg = by_category.setdefault(
            cat,
            {
                "cases": 0,
                "abstentions": 0,
                "unit_errors": 0,
                "exact_fields": 0,
                "expected_fields": 0,
                "flagged_for_review": 0,
            },
        )
        agg["cases"] += 1
        agg["abstentions"] += int(row["abstained"])
        agg["unit_errors"] += int(row["unit_error"])
        agg["exact_fields"] += sum(row["correct"].values())
        agg["expected_fields"] += len(row["correct"])
        agg["flagged_for_review"] += int(row["low_confidence"] or row["abstained"])

    return {
        "scope": (
            "Synthetic held-out evaluation covering clean/degraded scans, multi-page date isolation, "
            "bilingual Hindi/Devanagari+English PDFs, and simulated script-font handwritten scans. "
            "Real clinical freehand handwriting remains human-reviewed only."
        ),
        "total_cases": len(results),
        "abstentions": sum(row["abstained"] for row in results),
        "unit_errors": sum(row["unit_error"] for row in results),
        "exact_fields": sum(sum(row["correct"].values()) for row in results),
        "expected_fields": sum(len(row["correct"]) for row in results),
        "by_category": by_category,
        "cases": results,
    }


if __name__ == "__main__":
    result = evaluate()
    Path("data/scan-evaluation.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print({k: v for k, v in result.items() if k != "cases"})
