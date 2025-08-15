"""Owner-only import of the generated synthetic baseline. Never load questions."""

import hashlib
import json
import os
from datetime import date
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

from .db import database

ROOT = Path(__file__).resolve().parents[1] / "data" / "synthetic"


def event_day(r):
    value = (
        r.get("effectiveDateTime")
        or r.get("onsetDateTime")
        or r.get("recordedDate")
        or r.get("occurrenceDateTime")
        or r.get("performedDateTime")
        or r.get("whenHandedOver")
        or r.get("authoredOn")
        or r.get("issued")
        or r.get("date")
        or r.get("performedPeriod", {}).get("start")
        or r.get("purchased_at")
        or r.get("period", {}).get("start")
        or r.get("effectivePeriod", {}).get("start")
    )
    return date.fromisoformat(value[:10]) if value else None


def load(conn, root=ROOT):
    conn.exec_driver_sql("SELECT pg_advisory_xact_lock(43160002)")
    inserted = 0
    for n in range(1, 51):
        key = f"case-{n:03}"
        folder = root / key
        bundle, receipts = [
            json.loads((folder / name).read_text(encoding="utf8"))
            for name in ("history.json", "purchases.json")
        ]
        resources = [entry["resource"] for entry in bundle["entry"]]
        (patient,) = [r for r in resources if r["resourceType"] == "Patient"]
        subject = "Patient/" + patient["id"]
        ids = {r["resourceType"] + "/" + r["id"] for r in resources}
        if len(ids) != len(resources) or patient["id"] != key + "-p":
            raise ValueError(f"Unexpected identifiers in {key}")
        for r in resources:
            if not r["id"].startswith(key + "-"):
                raise ValueError(f"Wrong case in {key}")
            for field in ("patient", "subject"):
                if field in r and r[field]["reference"] != subject:
                    raise ValueError(f"Wrong patient in {key}")
        for r in receipts:
            if r["patient"] != subject or r.get("reported_symptom") not in ids:
                raise ValueError(f"Unlinked receipt in {key}")
        checksum = hashlib.sha256(
            json.dumps([resources, receipts], sort_keys=True).encode()
        ).hexdigest()
        previous = conn.scalar(
            text("SELECT checksum FROM clinical.synthetic_cases WHERE case_id=:key"), {"key": key}
        )
        if previous:
            if previous != checksum:
                raise ValueError(f"Source changed for {key}. Review before replacing.")
            continue
        pid = str(uuid5(NAMESPACE_URL, "https://synthetic.example.org/" + key))
        conn.execute(
            text("INSERT INTO clinical.patients(id,name) VALUES (:id,:name)"),
            {"id": pid, "name": patient["name"][0]["text"]},
        )
        conn.execute(text("INSERT INTO clinical.accounts(principal) VALUES (:pid)"), {"pid": pid})
        conn.execute(
            text("INSERT INTO clinical.synthetic_cases VALUES (:key,:id,:checksum)"),
            {"key": key, "id": pid, "checksum": checksum},
        )
        rows = []
        for item in resources + receipts:
            kind = item.get("resourceType", "Purchase")
            rows.append(
                {
                    "pid": pid,
                    "source": kind + "/" + item["id"],
                    "kind": kind,
                    "day": event_day(item),
                    "body": json.dumps(item),
                }
            )
        conn.execute(
            text("""INSERT INTO clinical.records(patient_id,source_id,kind,event_day,payload)
                         VALUES (:pid,:source,:kind,:day,CAST(:body AS jsonb))"""),
            rows,
        )
        inserted += 1
    return inserted


if __name__ == "__main__":
    with database(os.environ["MEDAI_ADMIN_URL"]).begin() as connection:
        added = load(connection)
    print(f"Imported {added} new synthetic profiles")
