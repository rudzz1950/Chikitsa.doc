"""P14-06 to P14-08: Authenticated Storage/Backup Encryption & Tamper-Evident Redacted Audit Log."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, Field

from medai.p06_llm.gateway import redact_for_logs


class EncryptedBlob(BaseModel):
    key_id: str
    algorithm: str = "Fernet-AES128-CBC-HMAC-SHA256"
    ciphertext_b64: str
    plaintext_sha256: str
    encrypted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class EnvelopeEncryptor:
    """P14-06: Authenticated encryption for private clinical files & database backups."""

    def __init__(self, key: bytes | None = None, key_id: str = "dev-key-v1") -> None:
        self._key = key or Fernet.generate_key()
        self.key_id = key_id
        self._fernet = Fernet(self._key)

    @property
    def key_bytes(self) -> bytes:
        return self._key

    def encrypt_bytes(self, plaintext: bytes) -> EncryptedBlob:
        ct = self._fernet.encrypt(plaintext).decode("ascii")
        digest = hashlib.sha256(plaintext).hexdigest()
        return EncryptedBlob(key_id=self.key_id, ciphertext_b64=ct, plaintext_sha256=digest)

    def decrypt_bytes(self, blob: EncryptedBlob) -> bytes:
        try:
            pt = self._fernet.decrypt(blob.ciphertext_b64.encode("ascii"))
        except InvalidToken as exc:
            raise ValueError("Decryption failed: invalid key or tampered ciphertext.") from exc
        if hashlib.sha256(pt).hexdigest() != blob.plaintext_sha256:
            raise ValueError("Integrity check failed: decrypted SHA-256 mismatch.")
        return pt


class AuditEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: f"AUD-{uuid4().hex[:12]}")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    actor_id: str
    patient_id_hash: str  # Never store raw patient names/contacts in logs
    action: str  # read, deny, grant_create, grant_revoke, download, export, correction, erasure
    outcome: str  # allow, deny, ok
    detail_redacted: str
    prev_hash: str
    event_hash: str


class TamperEvidentAuditLog:
    """P14-07 & P14-08: Append-only SHA-256 hash-chained audit trail with automatic PHI redaction."""

    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    def record(
        self,
        *,
        actor_id: str,
        patient_id: str,
        action: str,
        outcome: str,
        detail: str = "",
    ) -> AuditEvent:
        prev = self._events[-1].event_hash if self._events else "0" * 64
        pid_hash = hashlib.sha256(patient_id.encode("utf-8")).hexdigest()[:16]
        safe_detail = redact_for_logs(detail)
        ts = datetime.now(timezone.utc)
        ev_id = f"AUD-{uuid4().hex[:12]}"
        body = json.dumps(
            {
                "event_id": ev_id,
                "ts": ts.isoformat(),
                "actor": actor_id,
                "pid_hash": pid_hash,
                "action": action,
                "outcome": outcome,
                "detail": safe_detail,
                "prev": prev,
            },
            sort_keys=True,
        )
        ev_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        ev = AuditEvent(
            event_id=ev_id,
            timestamp=ts,
            actor_id=actor_id,
            patient_id_hash=pid_hash,
            action=action,
            outcome=outcome,
            detail_redacted=safe_detail,
            prev_hash=prev,
            event_hash=ev_hash,
        )
        self._events.append(ev)
        return ev

    @property
    def events(self) -> list[AuditEvent]:
        return list(self._events)

    def verify_chain(self) -> bool:
        """Verify no historical audit record was altered or deleted."""
        prev = "0" * 64
        for ev in self._events:
            if ev.prev_hash != prev:
                return False
            body = json.dumps(
                {
                    "event_id": ev.event_id,
                    "ts": ev.timestamp.isoformat(),
                    "actor": ev.actor_id,
                    "pid_hash": ev.patient_id_hash,
                    "action": ev.action,
                    "outcome": ev.outcome,
                    "detail": ev.detail_redacted,
                    "prev": ev.prev_hash,
                },
                sort_keys=True,
            )
            if hashlib.sha256(body.encode("utf-8")).hexdigest() != ev.event_hash:
                return False
            prev = ev.event_hash
        return True

    def export_redacted_json(self) -> list[dict[str, Any]]:
        return [e.model_dump(mode="json") for e in self._events]
