import pytest
from cryptography.fernet import Fernet

from backend.runtime import validate_runtime


def test_production_no_demo_fallback(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEMO_DATABASE_URL", "sqlite:///demo")
    monkeypatch.delenv("MEDAI_API_URL", raising=False)
    with pytest.raises(RuntimeError, match="MEDAI_API_URL"):
        validate_runtime("api")
    for key, value in {
        "MEDAI_API_URL": "postgresql+psycopg://medai_api:example@postgres/db",
        "MEDAI_REDIS": "redis://:example@redis:6379/4",
        "MEDAI_MINIO": "vault:9000",
        "MEDAI_MINIO_USER": "fixture",
        "MEDAI_MINIO_SECRET": "example",
        "MEDAI_VAULT_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    }.items():
        monkeypatch.setenv(key, value)
    validate_runtime("api")
    monkeypatch.delenv("MEDAI_WORKER_URL", raising=False)
    with pytest.raises(RuntimeError, match="MEDAI_WORKER_URL"):
        validate_runtime("worker")
    monkeypatch.setenv("MEDAI_MINIO_TLS", "false")
    with pytest.raises(RuntimeError, match="TLS"):
        validate_runtime("api")
