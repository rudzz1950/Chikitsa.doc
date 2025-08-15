"""ABDM HIU Consent Manager, ABHA Identifier Validator, HPR Verifier & FHIR R4 Bundle Ingester.

Implements NRCeS/ABDM-aligned consent artifacts, issuer-qualified ABHA binding, strict
subject-reference checking (A01), date-range & expiry enforcement, and explicit sandbox
provenance tagging (never claiming live production ABDM credentials when running in sandbox).
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, ClassVar, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

ABHA_SYSTEM = "https://healthid.abdm.gov.in"
HPR_SYSTEM = "https://hpr.abdm.gov.in"

_ABHA_NUM_RE = re.compile(r"^(\d{2})-?(\d{4})-?(\d{4})-?(\d{4})$")
_ABHA_ADDR_RE = re.compile(r"^[a-zA-Z0-9._-]{3,32}@(abdm|sbx)$")
_HPR_ID_RE = re.compile(r"^(\d{2}-\d{4}-\d{4}-\d{4}|[A-Z]{2,5}-\d{4,8})$")

AbdmHiType = Literal[
    "Prescription",
    "DiagnosticReport",
    "OPConsultation",
    "DischargeSummary",
    "ImmunizationRecord",
    "HealthDocumentRecord",
]

AbdmConsentStatus = Literal["REQUESTED", "GRANTED", "DENIED", "REVOKED", "EXPIRED"]

_RESOURCE_TO_HI_TYPE: dict[str, set[str]] = {
    "MedicationRequest": {"Prescription", "OPConsultation", "DischargeSummary"},
    "MedicationStatement": {"Prescription", "OPConsultation", "DischargeSummary"},
    "MedicationDispense": {"Prescription"},
    "DiagnosticReport": {"DiagnosticReport", "DischargeSummary"},
    "Observation": {"DiagnosticReport", "OPConsultation", "DischargeSummary"},
    "Condition": {"OPConsultation", "DischargeSummary"},
    "AllergyIntolerance": {"OPConsultation", "DischargeSummary"},
    "Encounter": {"OPConsultation", "DischargeSummary", "Prescription"},
    "Immunization": {"ImmunizationRecord"},
}


def normalize_abha_number(raw: str) -> str:
    """Validate and canonicalize a 14-digit ABHA number to XX-XXXX-XXXX-XXXX."""
    m = _ABHA_NUM_RE.match(raw.strip())
    if not m:
        raise ValueError("Invalid ABHA number format; expected 14 digits (XX-XXXX-XXXX-XXXX).")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}-{m.group(4)}"


def validate_abha_address(raw: str) -> str:
    """Validate an ABHA address (e.g. aarav.mehta@abdm or aarav.mehta@sbx)."""
    val = raw.strip().lower()
    if not _ABHA_ADDR_RE.match(val):
        raise ValueError("Invalid ABHA address; expected <handle>@abdm or <handle>@sbx.")
    return val


def build_abha_fhir_identifier(
    abha_number: str | None = None,
    abha_address: str | None = None,
    *,
    environment: Literal["sandbox", "production"] = "sandbox",
) -> list[dict[str, Any]]:
    """Build issuer-qualified FHIR R4 Patient.identifier entries for ABHA."""
    ids: list[dict[str, Any]] = []
    if abha_number:
        norm = normalize_abha_number(abha_number)
        ids.append(
            {
                "use": "official",
                "system": ABHA_SYSTEM,
                "value": norm,
                "type": {"text": f"ABHA Number ({environment})"},
            }
        )
    if abha_address:
        addr = validate_abha_address(abha_address)
        ids.append(
            {
                "use": "secondary",
                "system": f"{ABHA_SYSTEM}/address",
                "value": addr,
                "type": {"text": f"ABHA Address ({environment})"},
            }
        )
    if not ids:
        raise ValueError("Provide at least one of abha_number or abha_address.")
    return ids


class AbdmConsentRequestCreate(BaseModel):
    abha_address: str
    purpose: Literal["CAREMGT", "PATRQT"] = "CAREMGT"
    hi_types: list[AbdmHiType] = Field(
        default_factory=lambda: ["Prescription", "DiagnosticReport", "OPConsultation", "DischargeSummary"]
    )
    date_range_from: date
    date_range_to: date
    ttl_hours: int = Field(default=72, ge=1, le=720)
    requester_name: str = Field(default="MedAI HIU Sandbox", min_length=2, max_length=120)


class AbdmConsentArtifact(BaseModel):
    consent_id: str
    patient_id: str
    abha_address: str
    purpose: str
    hi_types: list[str]
    date_range_from: date
    date_range_to: date
    status: AbdmConsentStatus = "REQUESTED"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime
    revoked_at: datetime | None = None
    environment: Literal["sandbox", "production"] = "sandbox"


class AbdmIngestedRecord(BaseModel):
    source_id: str
    kind: str
    event_day: date
    payload: dict[str, Any]
    evidence: dict[str, Any]


class AbdmIngestResult(BaseModel):
    consent_id: str
    patient_id: str
    bundle_sha256: str
    accepted_records: list[AbdmIngestedRecord] = Field(default_factory=list)
    skipped_out_of_scope: list[str] = Field(default_factory=list)
    environment: str = "sandbox"


class HprVerificationResult(BaseModel):
    practitioner_id: str
    name: str
    verified: bool
    council: str
    verification_mode: Literal["sandbox_registry", "unverified"] = "sandbox_registry"
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HprPractitionerVerifier:
    """ABDM Healthcare Professionals Registry (HPR) verifier (sandbox mode until live ABDM keys)."""

    _SANDBOX_DOCTORS: ClassVar[dict[str, tuple[str, str]]] = {
        "KMC-48219": ("Dr. Rajesh Sharma", "Karnataka Medical Council (Sandbox)"),
        "KMC-51904": ("Dr. Meera Nair", "Karnataka Medical Council (Sandbox)"),
        "MMC-77210": ("Dr. Vikram Kulkarni", "Maharashtra Medical Council (Sandbox)"),
        "12-3456-7890-1234": ("Dr. Ananya Sen", "National Medical Commission HPR (Sandbox)"),
    }

    def verify(self, practitioner_id: str, claimed_name: str = "") -> HprVerificationResult:
        pid = practitioner_id.strip().upper()
        if not _HPR_ID_RE.match(pid):
            return HprVerificationResult(
                practitioner_id=pid,
                name=claimed_name or "Unknown",
                verified=False,
                council="Invalid registration ID format",
                verification_mode="unverified",
            )
        if pid in self._SANDBOX_DOCTORS:
            reg_name, council = self._SANDBOX_DOCTORS[pid]
            return HprVerificationResult(
                practitioner_id=pid,
                name=reg_name,
                verified=True,
                council=council,
                verification_mode="sandbox_registry",
            )
        return HprVerificationResult(
            practitioner_id=pid,
            name=claimed_name or "Unlisted Practitioner",
            verified=False,
            council="Not found in sandbox HPR registry",
            verification_mode="unverified",
        )


def _extract_subject_refs(resource: dict[str, Any]) -> set[str]:
    """Collect every top-level subject/patient reference string for strict A01 subject binding."""
    refs: set[str] = set()
    for field in ("subject", "patient"):
        val = resource.get(field)
        if isinstance(val, dict):
            ref = val.get("reference")
            if isinstance(ref, str) and ref.strip():
                refs.add(ref.strip())
    return refs


def _extract_event_date(resource: dict[str, Any]) -> date:
    """Extract canonical clinical event date from an ABDM FHIR R4 resource."""
    for field in (
        "effectiveDateTime",
        "authoredOn",
        "recordedDate",
        "onsetDateTime",
        "issued",
        "occurrenceDateTime",
    ):
        raw = resource.get(field)
        if isinstance(raw, str) and len(raw) >= 10:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                pass
    for period_field in ("effectivePeriod", "period"):
        per = resource.get(period_field)
        if isinstance(per, dict) and isinstance(per.get("start"), str) and len(per["start"]) >= 10:
            try:
                return date.fromisoformat(per["start"][:10])
            except ValueError:
                pass
    raise ValueError(f"Resource {resource.get('resourceType')}/{resource.get('id')} lacks a valid clinical date.")


class AbdmHiuConsentManager:
    """Manages ABDM consent artifacts and validates incoming NRCeS/ABDM FHIR R4 HI-Transfer bundles."""

    def __init__(self, environment: Literal["sandbox", "production"] = "sandbox") -> None:
        self.environment = environment
        self._consents: dict[str, AbdmConsentArtifact] = {}

    def create_consent_request(
        self, patient_id: str, req: AbdmConsentRequestCreate
    ) -> AbdmConsentArtifact:
        addr = validate_abha_address(req.abha_address)
        if req.date_range_to < req.date_range_from:
            raise ValueError("date_range_to must be on or after date_range_from.")
        now = datetime.now(timezone.utc)
        art = AbdmConsentArtifact(
            consent_id=f"ABDM-CONSENT-{uuid4().hex[:12].upper()}",
            patient_id=patient_id,
            abha_address=addr,
            purpose=req.purpose,
            hi_types=list(req.hi_types),
            date_range_from=req.date_range_from,
            date_range_to=req.date_range_to,
            status="REQUESTED",
            created_at=now,
            expires_at=now + timedelta(hours=req.ttl_hours),
            environment=self.environment,
        )
        self._consents[art.consent_id] = art
        return art

    def grant_consent(self, consent_id: str, patient_id: str) -> AbdmConsentArtifact:
        art = self._get_owned(consent_id, patient_id)
        if art.status == "REVOKED":
            raise PermissionError("Cannot re-grant a revoked ABDM consent artifact; issue a new request.")
        if datetime.now(timezone.utc) >= art.expires_at:
            art.status = "EXPIRED"
            raise PermissionError("ABDM consent artifact has expired.")
        art.status = "GRANTED"
        return art

    def revoke_consent(self, consent_id: str, patient_id: str) -> AbdmConsentArtifact:
        art = self._get_owned(consent_id, patient_id)
        art.status = "REVOKED"
        art.revoked_at = datetime.now(timezone.utc)
        return art

    def list_consents(self, patient_id: str) -> list[AbdmConsentArtifact]:
        now = datetime.now(timezone.utc)
        out: list[AbdmConsentArtifact] = []
        for art in self._consents.values():
            if art.patient_id != patient_id:
                continue
            if art.status == "GRANTED" and now >= art.expires_at:
                art.status = "EXPIRED"
            out.append(art)
        return sorted(out, key=lambda a: a.created_at, reverse=True)

    def _get_owned(self, consent_id: str, patient_id: str) -> AbdmConsentArtifact:
        art = self._consents.get(consent_id)
        if not art or art.patient_id != patient_id:
            raise KeyError("ABDM consent artifact not found for patient.")
        return art

    def ingest_hi_bundle(
        self,
        *,
        patient_id: str,
        consent_id: str,
        bundle: dict[str, Any],
        hip_id: str = "HIP-SANDBOX-01",
    ) -> AbdmIngestResult:
        """Validate consent status, subject binding, hiType & date range before returning records to persist."""
        art = self._get_owned(consent_id, patient_id)
        now = datetime.now(timezone.utc)
        if art.status != "GRANTED":
            raise PermissionError(f"ABDM consent {consent_id} is not active (status={art.status}).")
        if now >= art.expires_at:
            art.status = "EXPIRED"
            raise PermissionError(f"ABDM consent {consent_id} has expired.")

        if bundle.get("resourceType") != "Bundle" or not isinstance(bundle.get("entry"), list):
            raise ValueError("Expected a valid FHIR R4 Bundle with an 'entry' list.")

        allowed_refs = {f"Patient/{patient_id}", patient_id}
        for entry in bundle["entry"]:
            res = (entry or {}).get("resource") or {}
            if res.get("resourceType") == "Patient":
                for ident in res.get("identifier") or []:
                    if (
                        isinstance(ident, dict)
                        and str(ident.get("value", "")).lower() == art.abha_address
                        and res.get("id")
                    ):
                        allowed_refs.add(f"Patient/{res['id']}")

        bundle_bytes = repr(sorted(bundle.items())).encode("utf-8")
        bundle_sha = hashlib.sha256(bundle_bytes).hexdigest()

        accepted: list[AbdmIngestedRecord] = []
        skipped: list[str] = []

        for idx, entry in enumerate(bundle["entry"]):
            res = (entry or {}).get("resource")
            if not isinstance(res, dict):
                continue
            rtype = str(res.get("resourceType") or "")
            if rtype in {"Patient", "Composition", "Organization", "Practitioner"}:
                continue
            if rtype not in _RESOURCE_TO_HI_TYPE:
                skipped.append(f"{rtype}:unsupported_resource_type")
                continue

            # Strict A01 subject binding check: reject foreign or missing subject references
            refs = _extract_subject_refs(res)
            if not refs or not refs.issubset(allowed_refs):
                raise PermissionError(
                    f"Subject reference mismatch in ABDM bundle resource {rtype}/{res.get('id')}: {refs}"
                )

            # Enforce consented hiTypes
            if not (_RESOURCE_TO_HI_TYPE[rtype] & set(art.hi_types)):
                skipped.append(f"{rtype}/{res.get('id', idx)}:outside_consented_hi_types")
                continue

            ev_day = _extract_event_date(res)
            # Enforce consented date range
            if not (art.date_range_from <= ev_day <= art.date_range_to):
                skipped.append(f"{rtype}/{res.get('id', idx)}:outside_consented_date_range")
                continue

            rid = str(res.get("id") or f"entry-{idx}")
            source_id = f"abdm-{hip_id}-{rtype.lower()}-{rid}"
            accepted.append(
                AbdmIngestedRecord(
                    source_id=source_id,
                    kind=rtype,
                    event_day=ev_day,
                    payload=res,
                    evidence={
                        "channel": f"abdm_{self.environment}",
                        "issuer": hip_id,
                        "consent_id": consent_id,
                        "abha_address": art.abha_address,
                        "sha256": bundle_sha,
                    },
                )
            )

        return AbdmIngestResult(
            consent_id=consent_id,
            patient_id=patient_id,
            bundle_sha256=bundle_sha,
            accepted_records=accepted,
            skipped_out_of_scope=skipped,
            environment=self.environment,
        )
