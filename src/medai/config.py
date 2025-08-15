"""Centralized application settings loaded from environment / .env files."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "docker/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Paths
    project_root: Path = Path(__file__).resolve().parents[2]
    data_dir: Path = project_root / "data"

    # PostgreSQL + pgvector
    postgres_user: str = "medai"
    postgres_password: str = "medai_dev_password"
    postgres_db: str = "medai"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    @property
    def postgres_dsn(self) -> str:
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # HAPI FHIR R4
    hapi_fhir_base_url: str = "http://localhost:8080/fhir"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # MinIO (S3 raw evidence vault)
    minio_endpoint: str = "localhost:9000"
    minio_root_user: str = "medaiadmin"
    minio_root_password: str = "medaiadmin123"
    minio_bucket: str = "raw-vault"
    minio_secure: bool = False

    # Local Quantized LLM (Host Ollama CUDA)
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "medgemma-4b-it:q4_k_m"
    ollama_num_ctx: int = 6144


settings = Settings()
