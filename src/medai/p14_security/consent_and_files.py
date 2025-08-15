"""P14-01, P14-04, P14-05 & P14-09: Rate Limiting, Scoped Expiring Consent Grants & Signed File Downloads."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pydantic import BaseModel, Field

from medai.p14_security.crypto_audit import TamperEvidentAuditLog


class SlidingWindowRateLimiter:
    """P14-01: Per-actor / per-destination sliding-window rate limiter."""

    def __init__(self, max_requests: int = 20, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str, now: float | None = None) -> bool:
        t = now if now is not None else time.monotonic()
        dq = self._buckets[key]
        cutoff = t - self.window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= self.max_requests:
            return False
        dq.append(t)
        return True


class ScopedConsentGrant(BaseModel):
    grant_id: str = Field(default_factory=lambda: f"GRT-{uuid4().hex[:10]}")
    patient_id: str
    grantee_id: str
    grantee_role: str = "clinician"
    scopes: set[str]
    purpose: str
    granted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    revoked_at: datetime | None = None


class ConsentEnforcementEngine:
    """P14-04, P14-05 & P14-09: Real-time grant enforcement across reads, tools, workers, exports & downloads."""

    def __init__(
        self,
        audit_log: TamperEvidentAuditLog | None = None,
        signing_secret: bytes | None = None,
    ) -> None:
        self.audit = audit_log or TamperEvidentAuditLog()
        self._secret = signing_secret or secrets.token_bytes(32)
        self._grants: dict[str, ScopedConsentGrant] = {}

    def issue_grant(
        self,
        *,
        patient_id: str,
        grantee_id: str,
        scopes: set[str],
        purpose: str,
        ttl_minutes: int = 60,
        grantee_role: str = "clinician",
        now: datetime | None = None,
    ) -> ScopedConsentGrant:
        t = now or datetime.now(timezone.utc)
        grant = ScopedConsentGrant(
            patient_id=patient_id,
            grantee_id=grantee_id,
            grantee_role=grantee_role,
            scopes=set(scopes),
            purpose=purpose,
            granted_at=t,
            expires_at=t + timedelta(minutes=ttl_minutes),
        )
        self._grants[grant.grant_id] = grant
        self.audit.record(
            actor_id=patient_id,
            patient_id=patient_id,
            action="grant_create",
            outcome="ok",
            detail=f"grant={grant.grant_id} grantee={grantee_id} scopes={sorted(scopes)}",
        )
        return grant

    def revoke_grant(self, grant_id: str, *, revoked_by: str, now: datetime | None = None) -> ScopedConsentGrant:
        grant = self._grants.get(grant_id)
        if not grant:
            raise KeyError(f"Grant not found: {grant_id}")
        grant.revoked_at = now or datetime.now(timezone.utc)
        self.audit.record(
            actor_id=revoked_by,
            patient_id=grant.patient_id,
            action="grant_revoke",
            outcome="ok",
            detail=f"grant={grant_id} grantee={grant.grantee_id}",
        )
        return grant

    def revoke_all_for_patient(self, patient_id: str, *, revoked_by: str) -> int:
        count = 0
        now = datetime.now(timezone.utc)
        for g in self._grants.values():
            if g.patient_id == patient_id and g.revoked_at is None:
                g.revoked_at = now
                count += 1
        self.audit.record(
            actor_id=revoked_by,
            patient_id=patient_id,
            action="grant_revoke_all",
            outcome="ok",
            detail=f"revoked_count={count}",
        )
        return count

    def check_access(
        self,
        actor_id: str,
        patient_id: str,
        required_scope: str,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Check whether actor has an active, unexpired, unrevoked grant covering required_scope."""
        t = now or datetime.now(timezone.utc)
        if actor_id == patient_id or actor_id == "patient-self":
            self.audit.record(
                actor_id=actor_id, patient_id=patient_id, action=required_scope, outcome="allow", detail="self_owner"
            )
            return True

        for g in self._grants.values():
            if (
                g.patient_id == patient_id
                and g.grantee_id == actor_id
                and g.revoked_at is None
                and g.expires_at > t
                and required_scope in g.scopes
            ):
                self.audit.record(
                    actor_id=actor_id,
                    patient_id=patient_id,
                    action=required_scope,
                    outcome="allow",
                    detail=f"grant={g.grant_id}",
                )
                return True

        self.audit.record(
            actor_id=actor_id,
            patient_id=patient_id,
            action=required_scope,
            outcome="deny",
            detail="no_active_matching_grant",
        )
        return False

    def issue_signed_download_token(
        self,
        *,
        actor_id: str,
        patient_id: str,
        document_id: str,
        ttl_seconds: int = 120,
        now: datetime | None = None,
    ) -> str:
        """P14-09: Issue short-lived HMAC-signed download token only if actor has `files:download`."""
        t = now or datetime.now(timezone.utc)
        if not self.check_access(actor_id, patient_id, "files:download", now=t):
            raise PermissionError("Cannot issue file download token without active files:download grant.")
        payload = {
            "actor_id": actor_id,
            "patient_id": patient_id,
            "document_id": document_id,
            "exp": int((t + timedelta(seconds=ttl_seconds)).timestamp()),
        }
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        sig = hmac.new(self._secret, raw, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(raw).decode("ascii") + "." + base64.urlsafe_b64encode(sig).decode("ascii")

    def authorize_file_download(self, token: str, *, now: datetime | None = None) -> dict[str, str]:
        """P14-09 & P14-05: Verify HMAC signature, token expiry AND live recheck grant revocation."""
        t = now or datetime.now(timezone.utc)
        try:
            raw_b64, sig_b64 = token.split(".", 1)
            raw = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
            sig = base64.urlsafe_b64decode(sig_b64.encode("ascii"))
        except Exception as exc:
            raise PermissionError("Malformed download token.") from exc

        expected_sig = hmac.new(self._secret, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected_sig):
            raise PermissionError("Invalid download token signature.")

        payload = json.loads(raw.decode("utf-8"))
        if int(t.timestamp()) >= int(payload["exp"]):
            raise PermissionError("Download token expired.")

        # Critical P14-05 recheck: revoking the grant invalidates already-issued download links immediately!
        if not self.check_access(payload["actor_id"], payload["patient_id"], "files:download", now=t):
            raise PermissionError("Grant revoked or expired; file download denied.")

        return {
            "actor_id": str(payload["actor_id"]),
            "patient_id": str(payload["patient_id"]),
            "document_id": str(payload["document_id"]),
        }
