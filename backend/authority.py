"""Local proof workflow. Only a separate reviewer can confirm an external assertion."""

import hashlib
import os
import re
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import EmailStr, Field, TypeAdapter
from sqlalchemy import text

from .auth import deliver, digest
from .db import database
from .extract import matches_patient
from .records import Strict, audit, one, query


class Secret(Strict):
    key: str = Field(min_length=32, max_length=128)


class Replacement(Secret):
    channel: Literal["email", "phone"]
    destination: str = Field(min_length=3, max_length=254)


class Confirmation(Secret):
    channel: Literal["email", "phone"]
    code: str = Field(min_length=32, max_length=128)


class Request(Strict):
    kind: Literal["guardian", "doctor", "abha"]
    issuer: str = Field(min_length=3, max_length=120)
    external_id: str = Field(min_length=1, max_length=128)
    evidence_ref: str = Field(min_length=3, max_length=256)


class Consent(Strict):
    issuer: str = Field(min_length=3, max_length=120)
    category: Literal["hospital", "lab"]
    active: bool


class Import(Strict):
    issuer: str = Field(min_length=3, max_length=120)
    nonce: UUID | None = None
    issued_at: int | None = None
    signature: str | None = Field(None, max_length=128)
    local_id: str | None = Field(None, min_length=1, max_length=128)
    category: Literal["hospital", "lab"]
    resources: list[dict] = Field(min_length=1, max_length=300)


class Consultation(Strict):
    doctor_id: str = Field(min_length=1, max_length=36)
    purpose: str = Field(min_length=3, max_length=150)
    minutes: int = Field(ge=1, le=1440)


def manage(c, op, body, fresh, dest=None):
    result = c.scalar(
        text("SELECT clinical.manage_secret(:op,:secret,:fresh,:ch,:dest)"),
        {
            "op": op,
            "secret": digest(body.key),
            "fresh": digest(fresh),
            "ch": getattr(body, "channel", None),
            "dest": dest,
        },
    )
    if not result:
        raise HTTPException(403, "Proof unavailable")
    return result


def install(api, auth, engine):
    @api.post("/v1/auth/recovery-key")
    def backup(body: Secret, owner=auth):
        token = secrets.token_urlsafe(32)
        manage(owner[0], "backup", body, token)
        return {"recovery_key": token}

    @api.post("/v1/auth/recover")
    def recover(body: Secret):
        from fastapi.responses import JSONResponse

        token = secrets.token_urlsafe(32)
        with engine.begin() as c:
            manage(c, "recover", body, token)
        return JSONResponse({"login_key": token}, headers={"Cache-Control": "no-store"})

    @api.post("/v1/contacts/replace")
    def replace(body: Replacement, owner=auth):
        import re

        dest = body.destination
        if body.channel == "phone":
            if not re.fullmatch(r"\+[1-9]\d{7,14}", dest):
                raise HTTPException(422, "Invalid phone")
        else:
            try:
                dest = TypeAdapter(EmailStr).validate_python(dest)
            except ValueError:
                raise HTTPException(422, "Invalid email") from None
        cid = uuid4()
        code = secrets.token_urlsafe(32)
        manage(owner[0], "replace", body, code, dest)
        deliver(cid, "replace", body.channel, dest, code)
        return {"challenge_id": cid}

    @api.post("/v1/contacts/confirm")
    def confirm(body: Confirmation, owner=auth):
        old = manage(owner[0], "confirm", body, body.code)
        deliver(uuid4(), "contact-changed", body.channel, old, "Your verified contact has changed")
        return {"changed": True}

    @api.post("/v1/authority")
    def request(body: Request, owner=auth):
        c, me = owner
        if not query(c, "SELECT 1 FROM clinical.contact_info() WHERE verified").first():
            raise HTTPException(403, "Verify contact first")
        return one(
            c,
            """INSERT INTO clinical.authority(requester,kind,issuer,external_id,evidence_ref)
            VALUES(:p,:kind,:issuer,:external_id,:evidence_ref) RETURNING id,state""",
            p=me["id"],
            **body.model_dump(),
        )

    @api.get("/v1/authority")
    def authority(owner=auth):
        return list(query(owner[0], "SELECT * FROM clinical.authority ORDER BY stamp").mappings())

    @api.delete("/v1/grants/{pid}")
    def withdraw(pid: str, owner=auth):
        if not query(owner[0], "SELECT clinical.withdraw(:p)", p=pid).scalar():
            raise HTTPException(404, "No active grant")
        return {"revoked": True}

    @api.post("/v1/consultations")
    def consult(body: Consultation, owner=auth):
        from datetime import datetime, timedelta, timezone

        from medai.p14_security.consent_and_files import ScopedConsentGrant

        grant = ScopedConsentGrant(
            grant_id=str(uuid4()),
            patient_id=owner[1]["id"],
            grantee_id=body.doctor_id,
            scopes={"timeline:read"},
            purpose=body.purpose,
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=body.minutes),
        )
        if not query(
            owner[0],
            "SELECT clinical.consult_action(:g,:d,:purpose,:expires)",
            g=grant.grant_id,
            d=grant.grantee_id,
            purpose=grant.purpose,
            expires=grant.expires_at,
        ).scalar():
            raise HTTPException(403, "Unavailable clinician")
        return grant

    @api.get("/v1/consultations/{grant_id}")
    def read_consult(grant_id: str, owner=auth):
        result = query(owner[0], "SELECT clinical.consult_read(:g)", g=grant_id).scalar()
        if result is None:
            raise HTTPException(404, "Unavailable grant")
        audit(owner[0], owner[1]["id"], "read-consultation", grant_id=grant_id)
        return result

    @api.delete("/v1/consultations/{grant_id}")
    def end_consult(grant_id: str, owner=auth):
        if not query(
            owner[0], "SELECT clinical.consult_action(:g,NULL,NULL,NULL)", g=grant_id
        ).scalar():
            raise HTTPException(404, "Unavailable grant")
        return {"revoked": True}

    @api.get("/v1/consent")
    def history(owner=auth):
        return list(
            query(
                owner[0],
                """SELECT actor,event,stamp,jsonb_strip_nulls(jsonb_build_object(
                   'issuer',detail->'issuer','category',detail->'category','active',detail->'active',
                   'grant_id',detail->'grant_id','scope',detail->'scope','expires_at',detail->'expires_at',
                   'doctor',detail->'doctor','profile',detail->'profile')) AS detail
                   FROM clinical.decisions WHERE patient_id=clinical.viewer()
                   AND event IN ('consult-issued','consult-revoked','import-consent','revoked')
                   ORDER BY stamp""",
            ).mappings()
        )

    @api.post("/v1/imports/consent")
    def consent(body: Consent, owner=auth):
        c, me = owner
        query(
            c,
            """INSERT INTO clinical.import_grants VALUES(:p,:issuer,:category,:active)
          ON CONFLICT(patient_id,issuer,category) DO UPDATE SET active=excluded.active""",
            p=me["id"],
            **body.model_dump(),
        )
        audit(c, me["id"], "import-consent", **body.model_dump())
        return body

    @api.post("/v1/imports")
    def ingest(body: Import, owner=auth):
        import json

        from .cohort import event_day
        from .records import save

        c, me = owner
        grant = query(
            c,
            """SELECT 1 FROM clinical.import_grants WHERE patient_id=:p AND issuer=:i
            AND category=:category AND active FOR UPDATE""",
            p=me["id"],
            i=body.issuer,
            category=body.category,
        )
        if not grant.first():
            raise HTTPException(403, "Import consent required")
        if body.local_id:
            one(
                c,
                """SELECT 1 FROM clinical.review_sources WHERE patient_id=:p AND issuer=:i
               AND local_id=:l AND decision='link' FOR SHARE""",
                p=me["id"],
                i=body.issuer,
                l=body.local_id,
            )
        from .import_proof import verify_delivery

        verify_delivery(c, me["id"], body)
        allowed = {"Observation", "DiagnosticReport"}
        if body.category == "hospital":
            allowed.update(
                [
                    "Encounter",
                    "Condition",
                    "Procedure",
                    "MedicationStatement",
                    "MedicationRequest",
                    "MedicationDispense",
                    "Immunization",
                    "FamilyMemberHistory",
                    "AllergyIntolerance",
                ]
            )
        result = []
        conflicts = []
        for item in body.resources:
            kind = item.get("resourceType")
            if (
                not isinstance(kind, str)
                or kind not in allowed
                or not matches_patient(item, body.local_id or me["id"])
                or not isinstance(item.get("id"), str)
                or not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", item["id"])
                or ("status" in item and not isinstance(item["status"], str))
                or any(
                    not isinstance(item[key], dict)
                    for key in (
                        "valueQuantity",
                        "code",
                        "medicationCodeableConcept",
                        "clinicalStatus",
                        "verificationStatus",
                        "effectivePeriod",
                    )
                    if key in item
                )
            ):
                raise HTTPException(422, "Resource type or subject mismatch")
            try:
                day = event_day(item)
            except (TypeError, AttributeError, ValueError):
                day = None
            if not day:
                raise HTTPException(422, "Missing or invalid event date")
            source = hashlib.sha256(
                json.dumps([body.issuer, body.local_id, kind, item["id"]]).encode()
            ).hexdigest()
            try:
                saved = save(
                    c,
                    me["id"],
                    "import-" + source,
                    kind,
                    day,
                    item,
                    {"issuer": body.issuer, "local_id": body.local_id, "channel": body.category},
                )
            except HTTPException as exc:
                if exc.status_code != 409:
                    raise
                conflicts.append("import-" + source)
                audit(
                    c,
                    me["id"],
                    "import-conflict",
                    source_id="import-" + source,
                    issuer=body.issuer,
                    local_id=body.local_id,
                    submitted=item,
                )
            else:
                result.append(saved["source_id"])
        audit(c, me["id"], "import", issuer=body.issuer, records=result)
        return {"records": result, "quarantined": conflicts}


def review(c, ticket, decision, reviewer, evidence):
    """Offline synthetic reviewer only. Never accepts an approval from an API client."""
    item = one(
        c,
        "SELECT * FROM clinical.authority WHERE id=:id AND state=:state FOR UPDATE",
        id=ticket,
        state="approved" if decision == "revoked" else "pending",
    )
    if not reviewer or not evidence or reviewer == item["requester"]:
        raise ValueError("Independent evidence required")
    if decision not in ("approved", "rejected", "revoked"):
        raise ValueError("Unknown decision")
    if decision == "approved" and item["kind"] == "guardian":
        if item["requester"] == item["external_id"]:
            raise ValueError("Self grant")
        query(
            c,
            """INSERT INTO clinical.profile_grants(account_id,patient_id)
             SELECT id,:target FROM clinical.accounts WHERE principal=:p
             ON CONFLICT(account_id,patient_id) DO UPDATE SET revoked_at=NULL""",
            target=item["external_id"],
            p=item["requester"],
        )
    query(
        c,
        "UPDATE clinical.authority SET state=:s,reviewer=:r,stamp=now() WHERE id=:id",
        s=decision,
        r=reviewer,
        id=ticket,
    )
    for pid in {
        item["requester"],
        item["external_id"] if item["kind"] == "guardian" else item["requester"],
    }:
        query(
            c,
            """INSERT INTO clinical.decisions(patient_id,actor,event,detail) VALUES(:p,:a,'authority',
              jsonb_build_object('ticket',cast(:t as text),'decision',cast(:d as text),'evidence',cast(:e as text)))""",
            p=pid,
            a=reviewer,
            t=str(ticket),
            d=decision,
            e=evidence,
        )


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser()
    cli.add_argument("ticket")
    cli.add_argument("decision", choices=["approved", "rejected", "revoked"])
    cli.add_argument("reviewer")
    cli.add_argument("evidence")
    with database(os.environ["MEDAI_ADMIN_URL"]).begin() as conn:
        review(conn, **vars(cli.parse_args()))
