"""Owner-only local synthetic profile selection. Never expose this as an HTTP route."""

import argparse
import os
import secrets
from pathlib import Path

from sqlalchemy import text

from .db import database
from .main import digest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "case", choices=[f"case-{i:03}" for i in range(1, 51)], metavar="case-001..case-050"
    )
    args = cli.parse_args()
    url = os.getenv("MEDAI_ADMIN_URL") or Path(".local/admin").read_text().strip()
    token = secrets.token_urlsafe(32)
    with database(url).begin() as conn:
        pid = conn.scalar(
            text("""INSERT INTO clinical.sessions(digest,patient_id,expires)
            SELECT :digest,patient_id,floor(extract(epoch FROM statement_timestamp()))+3600
            FROM clinical.synthetic_cases WHERE case_id=:case RETURNING patient_id"""),
            {"digest": digest(token), "case": args.case},
        )
        if not pid:
            cli.error("Case has not been imported")
    print(f"Patient ID: {pid}\nBearer token (one hour, keep private): {token}")


if __name__ == "__main__":
    main()
