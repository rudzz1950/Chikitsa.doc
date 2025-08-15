"""Verify one patient-bound, short-lived Ed25519 signature for each issuer delivery."""

import base64
import hashlib
import json
import os
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import HTTPException

from .records import query
from .runtime import production


def canonical_import(pid, batch):
    fields = batch.model_dump(mode="json", exclude={"signature"})
    return json.dumps(
        ["medai-import-v1", pid, fields], sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def verify_delivery(conn, pid, batch):
    if not (production() or batch.signature or batch.nonce or batch.issued_at is not None):
        return
    if not batch.signature or not batch.nonce or not batch.issued_at:
        raise HTTPException(403, "Signed delivery required")
    if not -30 <= time.time() - batch.issued_at <= 300:
        raise HTTPException(403, "Delivery outside acceptance window")
    try:
        keys = json.loads(os.getenv("MEDAI_ISSUER_PUBLIC_KEYS", "{}"))
        public = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(keys[batch.issuer], validate=True)
        )
        message = canonical_import(pid, batch)
        public.verify(base64.b64decode(batch.signature, validate=True), message)
    except (InvalidSignature, KeyError, ValueError, TypeError):
        raise HTTPException(403, "Issuer signature rejected") from None
    inserted = query(
        conn,
        """INSERT INTO clinical.import_receipts(patient_id, issuer, nonce, payload_hash)
        VALUES (:p,:issuer,:nonce,:digest) ON CONFLICT DO NOTHING RETURNING nonce""",
        p=pid,
        issuer=batch.issuer,
        nonce=batch.nonce,
        digest=hashlib.sha256(message).hexdigest(),
    ).scalar()
    if inserted is None:
        raise HTTPException(409, "Delivery already processed")
