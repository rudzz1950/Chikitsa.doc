"""Read-only reconciliation of an isolated clinical vault. Never remove unclaimed objects."""

import hashlib
import json
import os
from pathlib import Path

from .db import database
from .documents import BUCKET, storage, vault


def reconcile(db):
    client = storage()
    with db.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        rows = conn.exec_driver_sql("SELECT patient_id, checksum FROM clinical.documents").all()
        expected = {
            hashlib.sha256((pid + digest).encode()).hexdigest(): (pid, digest)
            for pid, digest in rows
        }
        if client:
            stored = {obj.object_name for obj in client.list_objects(BUCKET, recursive=True)}
        else:
            folder = Path(os.getenv("MEDAI_VAULT", ".local/vault"))
            stored = (
                {file.name for file in folder.iterdir() if file.is_file()}
                if folder.exists()
                else set()
            )
        corrupt = []
        for name in sorted(stored.intersection(expected)):
            pid, digest = expected[name]
            try:
                vault(digest, pid)
            except ValueError:
                corrupt.append(name)
        return {
            "expected": len(expected),
            "missing": sorted(expected.keys() - stored),
            "unclaimed": sorted(stored - expected.keys()),
            "corrupt": corrupt,
        }


if __name__ == "__main__":
    report = reconcile(database(os.environ["MEDAI_ADMIN_URL"]))
    print(
        json.dumps(
            {key: len(value) if isinstance(value, list) else value for key, value in report.items()}
        )
    )
    raise SystemExit(int(any(report[key] for key in ("missing", "unclaimed", "corrupt"))))
