"""Synthetic identity review. Candidate scores never authorize access."""

import json
import re
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from text_unidecode import unidecode

ROOT = Path(__file__).resolve().parents[1] / "data" / "identity"
NAMES = ["Aarav", "Meera", "Kavya", "Nisha", "Ravi", "Ishaan", "Fatima", "Diya", "Rohan", "Zoya"]
FAMILY = ["Sen", "Sharma", "Rao", "Khan", "Das"]


def normalize(value):
    words = re.findall(r"[a-z0-9]+", unidecode(value).lower())
    return " ".join(sorted(w for w in words if w not in {"mr", "ms", "mrs", "dr", "smt"}))


def score(a, b):
    def similar(x, y):
        x, y = normalize(x), normalize(y)
        return SequenceMatcher(None, x, y).ratio() if x and y else 0

    values = {
        "name": round(similar(a["name"], b["name"]), 3),
        "birth": int(bool(a["dob"]) and a["dob"] == b["dob"]),
        "phone": int(bool(set(a["phones"]) & set(b["phones"]))),
        "address": round(
            max((similar(x, y) for x in a["addresses"] for y in b["addresses"]), default=0), 3
        ),
    }
    total = sum(
        values[k] * w
        for k, w in zip(("name", "birth", "phone", "address"), (0.37, 0.35, 0.08, 0.2))
    )
    return round(total, 4), values


def fixtures():
    import random

    rng = random.Random(831)
    inputs = []
    truth = {}
    for i in range(50):
        raw = json.loads(
            (ROOT.parent / "synthetic" / f"case-{i + 1:03}" / "history.json").read_text()
        )
        p = raw["entry"][0]["resource"]
        town = p["address"][0]["city"]
        name = NAMES[i % 10]
        surname = FAMILY[i // 10]
        address = f"{i + 13} Garden Street {town}"
        phone = f"mock-family-{i // 2}"
        for j, alias in enumerate(
            [name + " " + surname, surname + ", " + name[0], "Dr. " + name[:-1] + " " + surname]
        ):
            key = f"hospital-{j}/MR-{rng.randrange(1000000):06}"
            assert key not in truth
            truth[key] = p["id"]
            inputs.append(
                {
                    "source": key,
                    "name": alias,
                    "dob": p["birthDate"] if j != 2 or i % 6 else "",
                    "phones": [phone]
                    if j != 2
                    else [f"changed-{i}", phone]
                    if i % 2
                    else [f"changed-{i}"],
                    "addresses": [address] if j == 0 else [town, address.replace("Street", "St")],
                    "reported_allergy": raw["entry"][4]["resource"]["code"]["text"]
                    if j < 2
                    else "unconfirmed",
                }
            )
    rng.shuffle(inputs)
    for sub, data in (("raw", inputs), ("ground_truth", truth)):
        path = ROOT / sub / "identities.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf8")
    return inputs, truth


def evaluate(inputs, labels):
    groups = {}
    for row in inputs:
        groups.setdefault(labels[row["source"]], []).append(row)

    def pairs(ids):
        rows = [r for i in ids for r in groups[i]]
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                if a["source"].split("/")[0] != b["source"].split("/")[0]:
                    yield score(a, b)[0], labels[a["source"]] == labels[b["source"]]

    def metrics(rows, t):
        c = Counter((s >= t, same) for s, same in rows)
        tp, fp, fn = c[True, True], c[True, False], c[False, True]
        return {
            "pairs": len(rows),
            "true_candidates": tp,
            "false_candidates": fp,
            "missed": fn,
            "review_rate": round((tp + fp) / len(rows), 4),
            "precision": round(tp / max(tp + fp, 1), 4),
            "recall": round(tp / (tp + fn), 4),
            "f1": round(2 * tp / (2 * tp + fp + fn), 4),
        }

    ids = sorted(groups)
    train = list(pairs(ids[:30]))
    t = max([i / 100 for i in range(40, 96)], key=lambda v: (metrics(train, v)["f1"], v))
    return {
        "threshold": t,
        "calibration": metrics(train, t),
        "holdout": metrics(list(pairs(ids[30:])), t),
        "automatic_merges": 0,
    }


if __name__ == "__main__":
    results = evaluate(*fixtures())
    (ROOT / "evaluation.json").write_text(json.dumps(results, indent=2))
    print(results)
