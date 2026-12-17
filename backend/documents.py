"""Private staging and review. No AI provider or public object URLs."""

import hashlib
import io
import os
from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, Response
from minio import Minio
from pydantic import BaseModel, Field

from .records import audit, check, one, query, require_scope, save

BUCKET = "clinical-originals"


def storage():
    if not os.getenv("MEDAI_MINIO"):
        return None
    import urllib3

    return Minio(
        os.environ["MEDAI_MINIO"],
        http_client=urllib3.PoolManager(timeout=urllib3.Timeout(connect=1, read=4), retries=False),
        access_key=os.environ["MEDAI_MINIO_USER"],
        secret_key=os.environ["MEDAI_MINIO_SECRET"],
        secure=os.getenv("MEDAI_MINIO_TLS", "true") == "true",
    )


def _vault_encryptor():
    key = os.getenv("MEDAI_VAULT_ENCRYPTION_KEY")
    if not key:
        return None
    from medai.p14_security.crypto_audit import EnvelopeEncryptor

    return EnvelopeEncryptor(key=key.encode("ascii"), key_id="backend-vault-v1")


def vault(digest, pid, data=None):
    name = hashlib.sha256((pid + digest).encode()).hexdigest()
    client = storage()
    enc = _vault_encryptor()
    if client:
        if data is not None:
            stored = enc.encrypt_bytes(data).model_dump_json().encode("utf-8") if enc else data
            client.put_object(BUCKET, name, io.BytesIO(stored), len(stored))
            return
        stream = client.get_object(BUCKET, name)
        try:
            raw_stored = stream.read()
        finally:
            stream.close()
            stream.release_conn()
    else:
        d = Path(os.getenv("MEDAI_VAULT", ".local/vault"))
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = d / name
        if data is not None:
            stored = enc.encrypt_bytes(data).model_dump_json().encode("utf-8") if enc else data
            tmp = d / str(uuid4())
            tmp.write_bytes(stored)
            tmp.replace(path)
            return
        raw_stored = path.read_bytes()

    if enc and raw_stored.startswith(b"{"):
        from medai.p14_security.crypto_audit import EncryptedBlob

        contents = enc.decrypt_bytes(EncryptedBlob.model_validate_json(raw_stored.decode("utf-8")))
    else:
        contents = raw_stored
    if hashlib.sha256(contents).hexdigest() != digest:
        raise ValueError("Checksum mismatch")
    return contents


class Choice(BaseModel):
    index: int = Field(ge=0)
    accept: bool
    day: date | None = None
    corrected_value: float | None = Field(None, strict=True, allow_inf_nan=False)
    corrected_text: str | None = Field(None, max_length=2000)


class Review(BaseModel):
    revision: int
    decisions: list[Choice]


def quarantine(raw):
    import subprocess
    import tempfile

    with tempfile.TemporaryDirectory(prefix="medai-quarantine-") as temp:
        file = Path(temp) / "untrusted.bin"
        file.write_bytes(raw)
        if os.name == "nt":
            cmd = [
                str(Path(os.environ["ProgramFiles"]) / "Windows Defender" / "MpCmdRun.exe"),
                "-Scan",
                "-ScanType",
                "3",
                "-File",
                str(file),
                "-DisableRemediation",
            ]
        else:
            cmd = ["clamscan", "--no-summary", str(file)]
        try:
            result = subprocess.run(cmd, timeout=60, capture_output=True, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise HTTPException(503, "Scanner unavailable") from None
        if result.returncode != 0 or not file.is_file():
            raise HTTPException(422, "Document did not pass quarantine")


def install(api, auth):
    from fastapi.responses import FileResponse

    @api.get("/review", include_in_schema=False)
    def review_page():
        return FileResponse(
            Path(__file__).with_name("review.html"),
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-src blob:; img-src blob:; frame-ancestors 'none'; form-action 'none'",
            },
        )

    def job(c, jid):
        return one(c, "SELECT * FROM clinical.documents WHERE id=:id AND NOT revoked", id=jid)

    @api.post("/v1/patients/{pid}/documents", status_code=202)
    async def upload(pid: str, request: Request, consent: bool, owner=auth):
        c = owner[0]
        check(c, pid)
        require_scope(c, pid, "documents:write")
        if not consent:
            raise HTTPException(403, "Explicit processing consent required")
        media = request.headers.get("content-type", "").split(";")[0]
        if media not in ("application/pdf", "image/png", "image/jpeg", "application/json"):
            raise HTTPException(415, "Unsupported upload")
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > 8_000_000:
                raise HTTPException(413, "Document exceeds size limit")
            data.extend(part)
        raw = bytes(data)
        from starlette.concurrency import run_in_threadpool

        from .extract import scan, validate_observation

        await run_in_threadpool(quarantine, raw)
        try:
            await run_in_threadpool(scan, raw, media)
            if media == "application/json":
                await run_in_threadpool(validate_observation, raw, pid)
        except (ValueError, OSError, RuntimeError, TypeError, OverflowError):
            raise HTTPException(422, "Invalid or unsafe document") from None
        checksum = hashlib.sha256(raw).hexdigest()
        inserted = query(
            c,
            """INSERT INTO clinical.documents(id,patient_id,checksum,media)
          VALUES(:id,:p,:s,:m) ON CONFLICT DO NOTHING RETURNING id""",
            id=uuid4(),
            p=pid,
            s=checksum,
            m=media,
        ).scalar()
        if inserted:
            require_scope(c, pid, "documents:write")
            await run_in_threadpool(vault, checksum, pid, raw)
        return one(
            c,
            "SELECT id,state,revision FROM clinical.documents WHERE patient_id=:p AND checksum=:s",
            p=pid,
            s=checksum,
        )

    @api.get("/v1/jobs/{jid}")
    def status(jid: UUID, owner=auth):
        row = job(owner[0], jid)
        audit(owner[0], row["patient_id"], "read-job", job=jid)
        return row

    @api.post("/v1/jobs/{jid}/retry")
    def retry(jid: UUID, revision: int, owner=auth):
        c = owner[0]
        existing = job(c, jid)
        require_scope(c, existing["patient_id"], "documents:write")
        row = (
            query(
                c,
                """UPDATE clinical.documents SET state='queued',revision=revision+1
            WHERE id=:id AND NOT revoked AND state='failed' AND revision=:revision
            RETURNING id,state,revision""",
                id=jid,
                revision=revision,
            )
            .mappings()
            .first()
        )
        if not row:
            raise HTTPException(409, "No failed job at this revision")
        return row

    @api.get("/v1/jobs/{jid}/original")
    def original(jid: UUID, owner=auth):
        row = job(owner[0], jid)
        require_scope(owner[0], row["patient_id"], "documents:read")
        if row["state"] not in ("review", "accepted", "rejected"):
            raise HTTPException(409, "Quarantined")
        raw = vault(row["checksum"], row["patient_id"])
        # Re-verify unrevoked document & active scope AFTER vault IO before streaming bytes (A06)
        job(owner[0], jid)
        require_scope(owner[0], row["patient_id"], "documents:read")
        audit(owner[0], row["patient_id"], "read-original", job=jid)
        return Response(
            raw,
            media_type=row["media"],
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "sandbox",
            },
        )

    @api.delete("/v1/jobs/{jid}")
    def revoke(jid: UUID, owner=auth):
        c = owner[0]
        row = job(c, jid)
        require_scope(c, row["patient_id"], "documents:write")
        query(
            c, "UPDATE clinical.documents SET revoked=true,revision=revision+1 WHERE id=:id", id=jid
        )
        audit(c, row["patient_id"], "stop-processing", job=jid)
        return {"revoked": True}

    @api.post("/v1/jobs/{jid}/review")
    def review(jid: UUID, body: Review, owner=auth):
        c = owner[0]
        row = one(
            c, "SELECT * FROM clinical.documents WHERE id=:id AND NOT revoked FOR UPDATE", id=jid
        )
        require_scope(c, row["patient_id"], "documents:write")
        if row["revision"] != body.revision or row["state"] != "review":
            raise HTTPException(409, "Stale revision")
        candidates = row["candidates"]
        if sorted(v.index for v in body.decisions) != list(range(len(candidates))):
            raise HTTPException(422, "Decide every candidate once")
        pid = row["patient_id"]
        accepted = []
        for v in body.decisions:
            if not v.accept:
                continue
            candidate = candidates[v.index]
            if not v.day:
                raise HTTPException(422, "Confirm the event date")
            if (
                not v.corrected_text
                and v.corrected_value is None
                and (
                    candidate["confidence"] < 0.8
                    or (
                        candidate["kind"] == "MedicationRequest"
                        and "strength" in candidate["missing"]
                    )
                )
            ):
                raise HTTPException(
                    422, "Low confidence or missing strength. Correct or reject this item."
                )
            if candidate["kind"] not in (
                "MedicationRequest",
                "MedicationStatement",
                "MedicationDispense",
                "Observation",
                "Condition",
                "AllergyIntolerance",
                "DiagnosticReport",
                "Purchase",
            ):
                raise HTTPException(
                    422, "Unsupported interpretation. Reject and enter a manual record."
                )
            key = f"document-{jid}-{v.index}"
            fields = dict(candidate["fields"])
            if v.corrected_text is not None:
                corrected = v.corrected_text.strip()
                if not corrected:
                    raise HTTPException(422, "Empty correction")
                if candidate["kind"] == "Observation" and fields.get("unit"):
                    raise HTTPException(
                        422, "Use a numeric result correction for a measured observation"
                    )
                fields["reviewed_text"] = corrected
            if v.corrected_value is not None:
                if (
                    candidate["kind"] != "Observation"
                    or not fields.get("unit")
                    or v.corrected_text is not None
                ):
                    raise HTTPException(422, "Numeric corrections require a measured observation")
                fields["value"] = v.corrected_value
            fields.pop("date", None)
            save(
                c,
                pid,
                key,
                candidate["kind"],
                v.day,
                fields,
                {
                    "job": str(jid),
                    "sha256": row["checksum"],
                    "candidate": v.index,
                    "page": candidate["page"],
                    "bbox": candidate["bbox"],
                },
            )
            accepted.append(key)
        query(
            c,
            """UPDATE clinical.documents SET revision=revision+1,state=:state,
         decisions=cast(:d as jsonb) WHERE id=:id""",
            state="accepted" if accepted else "rejected",
            d=body.model_dump_json(),
            id=jid,
        )
        audit(c, pid, "document-review", job=jid, accepted=accepted)
        return {"accepted": accepted}
