"""Loopback synthetic demo with PostgreSQL mock authentication."""

import os
import secrets
import time
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator
from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, select, text
from sqlalchemy.exc import SQLAlchemyError

from .auth import digest, install
from .db import bind_session, database

metadata = MetaData()
patients = Table(
    "patients",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("name", String(100), nullable=False),
    Column("email", String(254)),
    Column("phone", String(16)),
)
dependents = Table(
    "demo_dependents",
    metadata,
    Column("patient_id", ForeignKey("patients.id"), primary_key=True),
    Column("owner_id", ForeignKey("patients.id"), nullable=False, index=True),
)
sessions = Table(
    "sessions",
    metadata,
    Column("digest", String(64), primary_key=True),
    Column("patient_id", ForeignKey("patients.id"), nullable=False, index=True),
    Column("expires", Integer, nullable=False),
)


class ProfileName(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)


class Registration(ProfileName):
    phone: str | None = Field(default=None, pattern=r"^\+[1-9][0-9]{7,14}$")
    email: EmailStr | None = None

    @model_validator(mode="after")
    def contact_required(self):
        if not (self.phone or self.email):
            raise ValueError("Provide a phone number or email address")
        return self


def create_app(url: str):
    engine = database(url)
    postgres = engine.dialect.name == "postgresql"

    @asynccontextmanager
    async def lifespan(app):
        if postgres:
            with engine.connect() as conn:
                if not conn.scalar(
                    text(
                        "SELECT row_security_active('clinical.records') AND "
                        "row_security_active('clinical.patients')"
                    )
                ):
                    raise RuntimeError("API requires a restricted role with active row security")
                conn.execute(text("SELECT 1 FROM clinical.records LIMIT 0"))
                conn.execute(text("SELECT 1 FROM clinical.memory_reindex_queue LIMIT 0"))
        else:
            metadata.create_all(engine)
        try:
            yield
        finally:
            engine.dispose()

    api = FastAPI(title="Synthetic patient demo", lifespan=lifespan)
    api.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )

    @api.get("/health")
    def health():
        from .runtime import production

        checks: dict[str, object] = {"production_mode": production(), "postgres": postgres}
        try:
            with engine.connect() as conn:
                conn.execute(select(1))
                if postgres:
                    rls_ok = bool(
                        conn.scalar(
                            text(
                                "SELECT row_security_active('clinical.records') AND "
                                "row_security_active('clinical.patients')"
                            )
                        )
                    )
                    if not rls_ok:
                        raise HTTPException(503, "Row-level security inactive")
                    ai_ready = bool(
                        conn.scalar(
                            text(
                                "SELECT to_regclass('clinical.ips_snapshots') IS NOT NULL "
                                "AND to_regclass('clinical.patient_chunks') IS NOT NULL "
                                "AND to_regclass('clinical.memory_reindex_queue') IS NOT NULL"
                            )
                        )
                    )
                    if not ai_ready:
                        raise HTTPException(503, "AI projection tables unavailable")
                    checks["rls_active"] = True
                    checks["ai_tables_ready"] = True
                    checks["vault_configured"] = bool(
                        os.getenv("MEDAI_MINIO") or os.getenv("MEDAI_VAULT")
                    )
                    checks["broker_configured"] = bool(os.getenv("MEDAI_REDIS"))
        except HTTPException:
            raise
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable") from None
        if production():
            from .runtime import dependency_health
            try:
                dependency_health()
            except Exception:  # noqa: BLE001 - dependency details must stay private
                raise HTTPException(503, "Required clinical dependencies unavailable") from None
        return {"status": "ready", **checks}

    @api.post("/v1/register", status_code=201)
    def register(body: Registration, response: Response):
        patient_id = str(uuid4())
        token = secrets.token_urlsafe(32)
        expires = int(time.time()) + 3600
        with engine.begin() as conn:
            if postgres:
                patient_id = conn.scalar(
                    text("SELECT clinical.new_profile(:name,:email,:phone,:hash)"),
                    {**body.model_dump(), "hash": digest(token)},
                )
                bind_session(conn, digest(token))
                expires = conn.scalar(select(sessions.c.expires))
            else:
                conn.execute(patients.insert().values(id=patient_id, **body.model_dump()))
                conn.execute(
                    sessions.insert().values(
                        digest=digest(token), patient_id=patient_id, expires=expires
                    )
                )
        response.headers["Cache-Control"] = "no-store"
        return {"patient_id": patient_id, "access_token": token, "expires_at": expires}

    bearer = Depends(HTTPBearer())

    def current_owner(response: Response, auth: HTTPAuthorizationCredentials = bearer):
        query = (
            select(patients)
            .join(sessions)
            .where(
                sessions.c.digest == digest(auth.credentials),
                sessions.c.expires > int(time.time()),
            )
        )
        with engine.begin() as conn:
            bind_session(conn, digest(auth.credentials))
            row = conn.execute(query).mappings().first()
            if not row:
                raise HTTPException(401, "Invalid or expired session")
            response.headers["Cache-Control"] = "no-store"
            yield conn, dict(row)

    authenticated = Depends(current_owner)
    if postgres:
        install(api, engine, authenticated)

    @api.get("/v1/me")
    def profile(owner=authenticated):
        conn, data = owner
        if postgres:
            contacts = conn.execute(text("SELECT * FROM clinical.contact_info()")).mappings().all()
            data.update({row["channel"]: row["destination"] for row in contacts})
            data["verified_channels"] = [r["channel"] for r in contacts if r["verified"]]
            return {
                **data,
                "contacts_verified": bool(contacts) and all(r["verified"] for r in contacts),
            }
        return {**data, "contacts_verified": False}

    @api.post("/v1/profiles", status_code=201)
    def create_dependent(body: ProfileName, owner=authenticated):
        """Create a fresh synthetic profile. Existing patient IDs are never accepted."""
        child = {"id": str(uuid4()), "name": body.name}
        conn, profile = owner
        if postgres:
            child["id"] = conn.scalar(
                text("SELECT clinical.new_profile(:name,NULL,NULL,NULL)"), {"name": body.name}
            )
        else:
            conn.execute(patients.insert().values(**child))
            conn.execute(dependents.insert().values(patient_id=child["id"], owner_id=profile["id"]))
        return child

    def authorized_profiles(owner_id):
        if postgres:
            # PostgreSQL applies the principal and active grant policies.
            return select(patients.c.id, patients.c.name)
        children = select(dependents.c.patient_id).where(dependents.c.owner_id == owner_id)
        return select(patients.c.id, patients.c.name).where(
            (patients.c.id == owner_id) | patients.c.id.in_(children)
        )

    @api.get("/v1/profiles")
    def list_profiles(owner=authenticated):
        conn, profile = owner
        query = authorized_profiles(profile["id"]).order_by(patients.c.name, patients.c.id)
        return [dict(row) for row in conn.execute(query).mappings()]

    @api.get("/v1/profiles/{patient_id}")
    def read_profile(patient_id: str, owner=authenticated):
        conn, profile = owner
        query = authorized_profiles(profile["id"]).where(patients.c.id == patient_id)
        result = conn.execute(query).mappings().first()
        if result is None:
            raise HTTPException(404, "Profile unavailable")
        return dict(result)

    if postgres:
        from . import ai_bridge, authority, documents, records

        authority.install(api, authenticated, engine)
        records.install(api, authenticated)
        documents.install(api, authenticated)
        ai_bridge.install(api, authenticated)

    return api


def configured_app():
    from pathlib import Path

    from .runtime import validate_runtime

    validate_runtime("api")
    url = os.getenv("MEDAI_API_URL") or os.getenv("DEMO_DATABASE_URL")
    local = Path(__file__).resolve().parents[1] / ".local" / "api"
    if not url and local.is_file():
        url = local.read_text(encoding="utf8").strip()
    return create_app(url or "sqlite:///./synthetic.db")


app = configured_app()
