"""One-shot bootstrap for the isolated Compose PostgreSQL service."""

import os

from psycopg import sql
from sqlalchemy.engine import URL, make_url

from .db import database, migrate


def main():
    dbname = os.environ["POSTGRES_DB"]
    url = URL.create(
        "postgresql+psycopg",
        username=os.environ["POSTGRES_USER"],
        password=os.environ["POSTGRES_PASSWORD"],
        host="postgres",
        database=dbname,
    )
    engine = database(url.render_as_string(hide_password=False))
    with engine.begin() as conn:
        with conn.connection.driver_connection.cursor() as cursor:
            for service, role in [("API", "medai_api"), ("WORKER", "medai_ingest")]:
                config = make_url(os.environ[f"MEDAI_{service}_URL"])
                if not config.password or "CHANGE_ME" in config.password.upper():
                    raise RuntimeError("Service password required")
                if (config.username, config.database, config.host) != (role, dbname, "postgres"):
                    raise RuntimeError("Compose database role or destination mismatch")
                cursor.execute(
                    "SELECT rolsuper, rolbypassrls, rolcanlogin FROM pg_roles WHERE rolname=%s",
                    [role],
                )
                flags = cursor.fetchone()
                if flags is None:
                    cursor.execute(
                        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                            sql.Identifier(role), sql.Literal(config.password)
                        )
                    )
                elif flags != (False, False, True):
                    raise RuntimeError(
                        "Existing service role requires restricted login provisioning"
                    )
        migrate(conn)
    engine.dispose()


if __name__ == "__main__":
    main()
