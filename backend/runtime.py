"""Production-only validation. Synthetic test and developer processes stay self-contained."""

import os
from urllib.parse import urlsplit

from sqlalchemy.engine import make_url


def production():
    return os.getenv("APP_ENV", "").strip().lower() in {"production", "prod"}


def validate_runtime(role):
    if not production():
        return
    db_key = "MEDAI_API_URL" if role == "api" else "MEDAI_WORKER_URL"
    required = [
        db_key,
        "MEDAI_REDIS",
        "MEDAI_MINIO",
        "MEDAI_MINIO_USER",
        "MEDAI_MINIO_SECRET",
        "MEDAI_VAULT_ENCRYPTION_KEY",
    ]
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError("Missing production settings " + ", ".join(missing))
    placeholders = [name for name in required if "CHANGE_ME" in os.environ[name].upper()]
    if placeholders:
        raise RuntimeError("Placeholder production secrets rejected: " + ", ".join(placeholders))
    db = make_url(os.environ[db_key])
    if (
        db.get_backend_name() != "postgresql"
        or not db.host
        or not db.database
        or not db.username
        or db.username.lower() in {"postgres", "root"}
        or not db.password
    ):
        raise RuntimeError("Restricted PostgreSQL credentials required")
    broker = urlsplit(os.environ["MEDAI_REDIS"])
    if broker.scheme not in {"redis", "rediss"} or not broker.hostname or not broker.password:
        raise RuntimeError("Authenticated Redis required")
    if os.getenv("MEDAI_MINIO_TLS", "true") != "true":
        raise RuntimeError("Private vault requires TLS")
    from cryptography.fernet import Fernet

    Fernet(os.environ["MEDAI_VAULT_ENCRYPTION_KEY"].encode("ascii"))


def dependency_health():
    """Production readiness uses live dependency checks without exposing service addresses."""
    import shutil
    import time
    from pathlib import Path

    from redis import Redis

    from .documents import BUCKET, storage

    if not shutil.which("clamscan"):
        raise RuntimeError("Scanner unavailable")
    signatures = [
        f.stat().st_mtime
        for f in Path("/var/lib/clamav").glob("daily.*")
        if f.suffix in {".cvd", ".cld"}
    ]
    if not signatures or time.time() - max(signatures) > 3 * 86400:
        raise RuntimeError("Scanner signatures missing or stale")
    with Redis.from_url(
        os.environ["MEDAI_REDIS"], socket_connect_timeout=1, socket_timeout=1
    ) as redis:
        if not redis.get("medai:relay:alive"):
            raise RuntimeError("Relay unavailable")
    client = storage()
    if not client or not client.bucket_exists(BUCKET):
        raise RuntimeError("Vault unavailable")
