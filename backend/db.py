"""Run as a migration owner with MEDAI_ADMIN_URL. API uses an independent login."""

import hashlib
import os
from pathlib import Path

from sqlalchemy import create_engine, text


def database(url):
    settings = {}
    if url.startswith("postgresql"):
        settings = {
            "pool_size": 4,
            "max_overflow": 2,
            "pool_timeout": 5,
            "connect_args": {"options": "-csearch_path=clinical,pg_catalog"},
        }
    return create_engine(url, hide_parameters=True, pool_pre_ping=True, **settings)


def bind_session(conn, token_hash):
    if conn.dialect.name == "postgresql":
        conn.execute(
            text("SELECT set_config('app.session_hash', :hash, true)"), {"hash": token_hash}
        )


def migrate(conn):
    conn.exec_driver_sql("SELECT pg_advisory_xact_lock(43160001)")
    conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS clinical")
    if conn.scalar(text("SELECT to_regtype('public.vector') IS NOT NULL")):
        if conn.scalar(text("SELECT has_schema_privilege('medai_api','public','CREATE')")):
            raise RuntimeError("Restrict CREATE on public before using its extension types")
        conn.exec_driver_sql("SET LOCAL search_path=clinical,pg_catalog,public")
    conn.exec_driver_sql("GRANT USAGE ON SCHEMA clinical TO medai_api")
    conn.exec_driver_sql("""CREATE TABLE IF NOT EXISTS clinical.migrations
        (version text PRIMARY KEY, checksum text NOT NULL)""")
    applied = dict(conn.exec_driver_sql("SELECT version, checksum FROM clinical.migrations").all())
    for path in sorted(Path(__file__).with_name("migrations").glob("*.sql")):
        sql = path.read_text(encoding="utf8")
        checksum = hashlib.sha256(sql.encode()).hexdigest()
        if path.name in applied:
            if applied[path.name] != checksum:
                raise ValueError(f"Applied migration changed: {path.name}")
            continue
        # SQL files can contain PostgreSQL format() tokens such as %I.
        with conn.connection.driver_connection.cursor() as cursor:
            cursor.execute(sql)
        conn.execute(
            text("INSERT INTO clinical.migrations VALUES (:v,:c)"), {"v": path.name, "c": checksum}
        )


if __name__ == "__main__":
    with database(os.environ["MEDAI_ADMIN_URL"]).begin() as connection:
        migrate(connection)
