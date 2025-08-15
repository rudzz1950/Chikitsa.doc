"""Synthetic holdout. No expected-value files are read by the extractor."""

import io
import json
import random
from collections import Counter
from pathlib import Path

from reportlab.pdfgen.canvas import Canvas

from .extract import extract


def evaluate():
    rng = random.Random(21157)
    matches = Counter()
    counts = Counter()
    for n in range(20):
        output = io.BytesIO()
        page = Canvas(output)
        page.setFont("Helvetica", rng.choice([10, 11, 12]))
        x = rng.randint(30, 90)
        page.drawString(x, 780, f"Visit Date: {n + 1:02}-07-2026")
        date = f"2026-07-{n + 1:02}"
        if n % 2:
            name = rng.choice(["Example A", "Demo Beta", "Mock C"])
            mg = rng.choice([2, 8, 15])
            duration = rng.randint(3, 14)
            page.drawString(x, 740, f"Tab. {name} {mg} mg (Example) 1 - 0 - 1 x {duration} days")
            expected = {
                "name": name,
                "strength": f"{mg} mg",
                "duration_days": duration,
                "frequency": "1-0-1",
                "date": date,
            }
        else:
            name = rng.choice(["Test A", "Marker B", "Marker C"])
            reading = rng.randint(50, 200) / 10
            unit = rng.choice(["mg/dL", "g/dL", "mmol/L"])
            page.drawString(x, 740, f"{name}    {reading}    {unit}    1 - 25")
            expected = {"name": name, "value": reading, "unit": unit, "date": date}
        page.save()
        results = extract(output.getvalue(), "application/pdf")
        for key, val in expected.items():
            counts[key] += 1
            matches[key] += int(len(results) == 1 and results[0]["fields"].get(key) == val)
    return {
        "documents": 20,
        "expected_fields": sum(counts.values()),
        "exact_fields": sum(matches.values()),
        "per_field": {k: {"correct": matches[k], "total": v} for k, v in counts.items()},
        "scope": "Generated single-row digital PDFs only. Excludes OCR, handwriting, clinical and multilingual accuracy.",
    }


if __name__ == "__main__":
    result = evaluate()
    Path("data/extraction-evaluation.json").write_text(json.dumps(result, indent=2))
    print(result)
