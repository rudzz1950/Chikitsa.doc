"""Daily snapshots of a synthetic PostgreSQL application database. Run as the owner."""

import argparse
import base64
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from psycopg import sql
from sqlalchemy import text

from .archive import input_stream, output
from .db import database, migrate
from .documents import vault


def tables(conn):
    return list(
        conn.scalars(
            text("""SELECT tablename FROM pg_tables WHERE schemaname='clinical'
      AND tablename NOT IN ('migrations','sessions','challenges','replacements') ORDER BY tablename""")
        )
    )


def backup(db, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_suffix(f".{uuid4().hex}.part")
    with db.begin() as c, output(temp) as stream:
        c.exec_driver_sql("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        with c.connection.driver_connection.cursor() as cur:
            versions = dict(c.exec_driver_sql("SELECT * FROM clinical.migrations").all())
            stream.write(json.dumps(versions).encode() + b"\n")
            order = [
                "patients",
                "accounts",
                "contacts",
                "documents",
                "records",
                "authority",
                "kg_nodes",
            ]
            for name in sorted(
                tables(c), key=lambda t: order.index(t) if t in order else len(order)
            ):
                cur.execute(
                    sql.SQL("SELECT row_to_json(t) FROM clinical.{} t").format(sql.Identifier(name))
                )
                for (item,) in cur:
                    if name == "documents":
                        data = vault(item["checksum"], item["patient_id"])
                        item["_original"] = base64.b64encode(data).decode("ascii")
                    if name == "outbox":
                        item.update(lease_id=None, lease_until=None)
                    stream.write(json.dumps([name, item]).encode() + b"\n")
    temp.replace(path)


def restore(db, path):
    # Only empty, newly migrated targets. Do not restore bearer credentials or challenges.
    with db.begin() as c, input_stream(Path(path)) as stream:
        migrate(c)
        if json.loads(next(stream)) != dict(
            c.exec_driver_sql("SELECT * FROM clinical.migrations").all()
        ):
            raise ValueError("Schema mismatch")
        names = tables(c)
        with c.connection.driver_connection.cursor() as cur:
            for name in names:
                cur.execute(
                    sql.SQL("SELECT 1 FROM clinical.{} LIMIT 1").format(sql.Identifier(name))
                )
                if cur.fetchone():
                    raise ValueError("Target must be empty")
            # Keep foreign keys active. Preserve original timestamps and outbox state.
            c.exec_driver_sql("ALTER TABLE clinical.records DISABLE TRIGGER version_record")
            c.exec_driver_sql("ALTER TABLE clinical.documents DISABLE TRIGGER outbox_write")
            c.exec_driver_sql(
                "ALTER TABLE clinical.records DISABLE TRIGGER refresh_ai_memory_on_record_change"
            )
            columns = {}
            for name in names:
                cur.execute(
                    """SELECT column_name FROM information_schema.columns
                    WHERE table_schema='clinical' AND table_name=%s AND is_generated='NEVER'
                    ORDER BY ordinal_position""",
                    [name],
                )
                columns[name] = sql.SQL(",").join(sql.Identifier(x[0]) for x in cur.fetchall())
            for line in stream:
                table, row = json.loads(line)
                if table == "documents":
                    original = base64.b64decode(row.pop("_original"), validate=True)
                    if hashlib.sha256(original).hexdigest() != row["checksum"]:
                        raise ValueError("Original checksum mismatch")
                    vault(row["checksum"], row["patient_id"], original)
                if table not in names:
                    raise ValueError("Unknown table")
                cur.execute(
                    sql.SQL(
                        "INSERT INTO clinical.{0} ({1}) SELECT {1} FROM jsonb_populate_record(NULL::clinical.{0},%s::jsonb)"
                    ).format(sql.Identifier(table), columns[table]),
                    [json.dumps(row)],
                )
            c.exec_driver_sql("ALTER TABLE clinical.records ENABLE TRIGGER version_record")
            c.exec_driver_sql("ALTER TABLE clinical.documents ENABLE TRIGGER outbox_write")
            c.exec_driver_sql(
                "ALTER TABLE clinical.records ENABLE TRIGGER refresh_ai_memory_on_record_change"
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["once", "daily", "restore"])
    parser.add_argument("--file", type=Path)
    args = parser.parse_args()
    db = database(os.environ["MEDAI_ADMIN_URL"])
    if args.command == "restore":
        if not args.file:
            parser.error("--file required")
        restore(db, args.file)
    else:
        while True:
            target = Path(".local/backups") / datetime.now(timezone.utc).strftime(
                "clinical-%Y%m%d-%H%M%S.medai"
            )
            backup(db, target)
            if args.command == "once":
                break
            time.sleep(86400)
