"""Synthetic holdout for rendered scans. Report failures and abstentions separately."""

import io
import json
from pathlib import Path

import pymupdf
from PIL import Image, ImageFilter
from reportlab.pdfgen.canvas import Canvas

from .extract import extract


def evaluate():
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
            results.append(
                {
                    "case": idx,
                    "mode": mode,
                    "abstained": not labs,
                    "extracted_rows": len(labs),
                    "low_confidence": any(item["confidence"] < 0.8 for item in candidates),
                    "correct": {k: fields.get(k) == v for k, v in expected.items()},
                }
            )
    return {
        "scope": "Synthetic rendered JPEG scans only. No handwritten or multilingual validation.",
        "abstentions": sum(row["abstained"] for row in results),
        "exact_fields": sum(sum(row["correct"].values()) for row in results),
        "expected_fields": len(results) * 4,
        "cases": results,
    }


if __name__ == "__main__":
    result = evaluate()
    Path("data/scan-evaluation.json").write_text(json.dumps(result, indent=2))
    print({k: v for k, v in result.items() if k != "cases"})
