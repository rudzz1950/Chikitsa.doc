"""Patient-scoped timeline, versioning and staged external identities."""

import base64
import hashlib
import json
from datetime import date
from typing import Literal

from fastapi import HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .empi import score


def query(c, sql, **kw):
    return c.execute(text(sql), kw)


def one(c, sql, **kw):
    row = query(c, sql, **kw).mappings().first()
    if not row:
        raise HTTPException(404, "Unavailable")
    return dict(row)


def audit(c, pid, event, **data):
    query(
        c,
        "INSERT INTO clinical.decisions(patient_id,event,detail) VALUES (:pid,:event,cast(:detail as jsonb))",
        pid=pid,
        event=event,
        detail=json.dumps(data, default=str),
    )


def check(c, pid):
    one(c, "SELECT id FROM clinical.patients WHERE id=:pid", pid=pid)


def require_scope(c, pid, scope):
    """Volatile live access & scope verification against committed revocations and expiry (A06)."""
    allowed = query(
        c,
        "SELECT clinical.verify_active_access(:pid, :scope)",
        pid=pid,
        scope=scope,
    ).scalar()
    if not allowed:
        raise HTTPException(403, f"Access revoked or missing scope: {scope}")


def save(c, pid, source, kind, day, payload, evidence):
    args = {
        "pid": pid,
        "source": source,
        "kind": kind,
        "day": day,
        "body": json.dumps(payload),
        "ev": json.dumps(evidence),
    }
    query(
        c,
        """INSERT INTO clinical.records(patient_id,source_id,kind,event_day,payload,evidence)
        VALUES(:pid,:source,:kind,:day,cast(:body as jsonb),cast(:ev as jsonb))
        ON CONFLICT DO NOTHING""",
        **args,
    )
    row = one(
        c,
        "SELECT * FROM clinical.records WHERE patient_id=:pid AND source_id=:source",
        pid=pid,
        source=source,
    )
    if (
        row["removed"]
        or row["payload"] != payload
        or row["event_day"] != day
        or row["kind"] != kind
        or row["evidence"] != evidence
    ):
        raise HTTPException(409, "Conflicting source. Review the existing revision.")
    return row


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Fact(Strict):
    kind: Literal[
        "Encounter",
        "Condition",
        "AllergyIntolerance",
        "Procedure",
        "Immunization",
        "FamilyMemberHistory",
        "MedicationRequest",
        "MedicationStatement",
        "MedicationDispense",
        "Observation",
        "DiagnosticReport",
        "Purchase",
    ]
    day: date
    value: str = Field(min_length=1, max_length=2000)
    status: str = Field(min_length=1, max_length=64)
    unit: str | None = Field(None, max_length=48)
    evidence: str = Field(min_length=1, max_length=256)

    def payload(self):
        return self.model_dump(exclude={"day", "kind", "evidence"}, exclude_none=True)


class ResultCorrection(Strict):
    value: float = Field(strict=True, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=48)
    reason: str = Field(min_length=1, max_length=256)


class Details(Strict):
    birth_date: date
    emergency_contact: str = Field(min_length=1, max_length=180)
    address: str = Field(min_length=1, max_length=256)


class Identity(Strict):
    name: str = Field(min_length=1, max_length=100)
    dob: str = Field(max_length=10)
    addresses: list[str] = Field(max_length=6)
    phones: list[str] = Field(max_length=6)


class Source(Strict):
    issuer: str = Field(min_length=1, max_length=128)
    local_id: str = Field(min_length=1, max_length=128)
    original: Identity


class Decision(Strict):
    issuer: str
    local_id: str
    revision: int
    action: Literal["link", "reject", "unlink"]
    reason: str = Field(min_length=3, max_length=500)


def install(api, auth):
    prefix = "/v1/patients/{pid}"

    @api.get(prefix + "/timeline")
    def timeline(
        pid: str,
        response: Response,
        limit: int = Query(200, ge=1, le=500),
        cursor: str | None = None,
        owner=auth,
    ):
        c = owner[0]
        check(c, pid)
        last = date.min
        sid = ""
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor).decode()
                last = date.fromisoformat(raw[:10])
                sid = raw[10:]
            except (ValueError, UnicodeError):
                raise HTTPException(422, "Invalid cursor") from None
        rows = list(
            query(
                c,
                """SELECT source_id,kind,event_day,payload,evidence,revision,recorded_at
             FROM clinical.records WHERE patient_id=:pid AND NOT removed AND
             (event_day,source_id)>(:last,:sid) ORDER BY event_day,source_id LIMIT :n""",
                pid=pid,
                last=last,
                sid=sid,
                n=limit + 1,
            ).mappings()
        )
        if len(rows) > limit:
            end = rows[limit - 1]
            response.headers["X-Next-Cursor"] = base64.urlsafe_b64encode(
                (str(end["event_day"]) + end["source_id"]).encode()
            ).decode()
        audit(c, pid, "read-timeline")
        return rows[:limit]

    @api.post(prefix + "/records")
    def create(pid: str, body: Fact, owner=auth):
        c = owner[0]
        check(c, pid)
        require_scope(c, pid, "records:write")
        key = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
        return save(
            c, pid, "manual-" + key, body.kind, body.day, body.payload(), {"source": body.evidence}
        )

    @api.get(prefix + "/records")
    def history(pid: str, source_id: str, owner=auth):
        c = owner[0]
        row = one(
            c,
            "SELECT * FROM clinical.records WHERE patient_id=:pid AND source_id=:s AND (NOT removed OR (patient_id=clinical.viewer() AND source_id LIKE 'manual-%'))",
            pid=pid,
            s=source_id,
        )
        versions = query(
            c,
            "SELECT * FROM clinical.versions WHERE patient_id=:pid AND source_id=:s ORDER BY revision",
            pid=pid,
            s=source_id,
        )
        audit(c, pid, "read-history")
        return {"current": row, "previous": list(versions.mappings())}

    @api.patch(prefix + "/records/observation")
    def correct_result(pid: str, source_id: str, revision: int, body: ResultCorrection, owner=auth):
        c = owner[0]
        check(c, pid)
        require_scope(c, pid, "records:write")
        row = one(
            c,
            """SELECT payload FROM clinical.records WHERE patient_id=:pid AND source_id=:s
            AND revision=:r AND NOT removed AND kind='Observation' FOR UPDATE""",
            pid=pid,
            s=source_id,
            r=revision,
        )
        payload = row["payload"]
        quantity = payload.get("valueQuantity", payload)
        if (
            not isinstance(quantity, dict)
            or not quantity.get("unit")
            or quantity.get("unit") != body.unit
            or quantity.get("comparator")
            or payload.get("status") in {"cancelled", "entered-in-error"}
        ):
            raise HTTPException(422, "A matching, measured quantity is required")
        quantity["value"] = body.value
        # Preserve original clinical status. Patient edits cannot finalize a preliminary lab.
        return one(
            c,
            """UPDATE clinical.records SET payload=cast(:payload AS jsonb),
            evidence=evidence || cast(:ev AS jsonb) WHERE patient_id=:pid AND source_id=:s
            AND revision=:r AND NOT removed RETURNING *""",
            pid=pid,
            s=source_id,
            r=revision,
            payload=json.dumps(payload),
            ev=json.dumps({"correction": body.reason, "patient_corrected": True}),
        )

    @api.put(prefix + "/records")
    def correct(pid: str, source_id: str, revision: int, body: Fact, owner=auth):
        check(owner[0], pid)
        require_scope(owner[0], pid, "records:write")
        result = query(
            owner[0],
            """UPDATE clinical.records SET event_day=:day,payload=cast(:body as jsonb),
          evidence=evidence || cast(:ev as jsonb) WHERE patient_id=:pid AND source_id=:s
          AND revision=:r AND kind=:kind AND NOT removed
          AND source_id LIKE 'manual-%' RETURNING *""",
            pid=pid,
            s=source_id,
            r=revision,
            day=body.day,
            body=json.dumps(body.payload()),
            ev=json.dumps({"correction": body.evidence}),
            kind=body.kind,
        )
        row = result.mappings().first()
        if not row:
            raise HTTPException(409, "Unavailable revision")
        return row

    @api.delete(prefix + "/records")
    def remove(pid: str, source_id: str, revision: int, owner=auth):
        check(owner[0], pid)
        require_scope(owner[0], pid, "records:write")
        result = query(
            owner[0],
            """UPDATE clinical.records SET removed=true WHERE patient_id=:pid
          AND source_id=:s AND revision=:r AND NOT removed""",
            pid=pid,
            s=source_id,
            r=revision,
        )
        if not result.rowcount:
            raise HTTPException(409, "Unavailable revision")
        return {"removed": True}

    @api.put(prefix + "/details")
    def details(pid: str, body: Details, owner=auth):
        c = owner[0]
        check(c, pid)
        require_scope(c, pid, "demographics:write")
        if body.birth_date > date.today():
            raise HTTPException(422, "Future birth date")
        query(
            c,
            """INSERT INTO clinical.demographics(patient_id,details) VALUES(:p,cast(:d as jsonb))
         ON CONFLICT(patient_id) DO UPDATE SET details=excluded.details,changed_at=now()""",
            p=pid,
            d=body.model_dump_json(),
        )
        audit(c, pid, "address", address=body.address)
        return body

    @api.get(prefix + "/details")
    def get_details(pid: str, owner=auth):
        c = owner[0]
        audit(c, pid, "read-details")
        return {
            "current": one(c, "SELECT * FROM clinical.demographics WHERE patient_id=:p", p=pid),
            "addresses": list(
                query(
                    c,
                    "SELECT stamp,detail FROM clinical.decisions WHERE patient_id=:p AND event='address' ORDER BY stamp",
                    p=pid,
                ).mappings()
            ),
        }

    @api.post(prefix + "/sources")
    def source(pid: str, body: Source, owner=auth):
        c, me = owner
        if me["id"] != pid:
            raise HTTPException(403, "Self only")
        details = one(c, "SELECT details FROM clinical.demographics WHERE patient_id=:p", p=pid)[
            "details"
        ]
        phones = list(
            query(
                c,
                "SELECT destination FROM clinical.contact_info() WHERE verified AND channel='phone'",
            ).scalars()
        )
        addresses = list(
            query(
                c,
                "SELECT detail->>'address' FROM clinical.decisions WHERE patient_id=:p AND event='address'",
                p=pid,
            ).scalars()
        )
        value, parts = score(
            {
                "name": me["name"],
                "dob": details["birth_date"],
                "phones": phones,
                "addresses": addresses,
            },
            body.original.model_dump(),
        )
        row = (
            query(
                c,
                """INSERT INTO clinical.review_sources(patient_id,issuer,local_id,original,score)
           VALUES(:p,:i,:l,cast(:o as jsonb),cast(:s as jsonb)) ON CONFLICT DO NOTHING RETURNING *""",
                p=pid,
                i=body.issuer,
                l=body.local_id,
                o=body.original.model_dump_json(),
                s=json.dumps({"value": value, "signals": parts}),
            )
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(409, "Review existing source")
        return row

    @api.get(prefix + "/sources")
    def sources(pid: str, owner=auth):
        if owner[1]["id"] != pid:
            raise HTTPException(403, "Self only")
        audit(owner[0], pid, "read-sources")
        return list(
            query(
                owner[0],
                """SELECT * FROM clinical.review_sources WHERE patient_id=:p
                ORDER BY (decision='quarantined') DESC, (score->>'value')::numeric DESC,
                issuer, local_id""",
                p=pid,
            ).mappings()
        )

    @api.post(prefix + "/sources/review")
    def decide(pid: str, body: Decision, owner=auth):
        c, me = owner
        if me["id"] != pid:
            raise HTTPException(403, "Self only")
        # Link the submitted evidence only. Never grant cross-patient access.
        row = (
            query(
                c,
                """UPDATE clinical.review_sources SET revision=revision+1,decision=:action
         WHERE patient_id=:p AND issuer=:i AND local_id=:l AND revision=:r
         AND decision=:prior RETURNING *""",
                p=pid,
                i=body.issuer,
                l=body.local_id,
                r=body.revision,
                action=body.action,
                prior="link" if body.action == "unlink" else "quarantined",
            )
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(409, "Unavailable revision")
        audit(c, pid, "identity", **body.model_dump(), score=row["score"])
        return row
