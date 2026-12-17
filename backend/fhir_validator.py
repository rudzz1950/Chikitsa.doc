"""A16: Versioned FHIR R4 + ABDM 6.5.0 profile, reference, UCUM unit & terminology validator."""

from __future__ import annotations

import json
import math
import re
import tarfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from .extract import matches_patient

PROFILE_VERSION = "fhir-r4-abdm-6.5.0"

_ID_RE = re.compile(r"^[A-Za-z0-9.-]{1,64}$")
_REF_RE = re.compile(r"^(?:[A-Z][A-Za-z]+/[A-Za-z0-9.-]{1,64}|urn:uuid:[0-9a-fA-F-]{36})$")
_URI_RE = re.compile(r"^(?:https?://\S+|urn:\S+)$")
_ISO_DATE_RE = re.compile(
    r"^\d{4}(?:-\d{2}(?:-\d{2}(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?)?)?)?$"
)

# Authoritative FHIR R4 value sets per resource type
ALLOWED_STATUSES: dict[str, set[str]] = {
    "Observation": {
        "registered",
        "preliminary",
        "final",
        "amended",
        "corrected",
        "cancelled",
        "entered-in-error",
        "unknown",
    },
    "DiagnosticReport": {
        "registered",
        "partial",
        "preliminary",
        "final",
        "amended",
        "corrected",
        "appended",
        "cancelled",
        "entered-in-error",
        "unknown",
    },
    "Encounter": {
        "planned",
        "arrived",
        "triaged",
        "in-progress",
        "onleave",
        "finished",
        "cancelled",
        "entered-in-error",
        "unknown",
    },
    "Procedure": {
        "preparation",
        "in-progress",
        "not-done",
        "on-hold",
        "stopped",
        "completed",
        "entered-in-error",
        "unknown",
    },
    "MedicationRequest": {
        "active",
        "on-hold",
        "cancelled",
        "completed",
        "entered-in-error",
        "stopped",
        "draft",
        "unknown",
    },
    "MedicationStatement": {
        "active",
        "completed",
        "entered-in-error",
        "intended",
        "stopped",
        "on-hold",
        "unknown",
        "not-taken",
    },
    "MedicationDispense": {
        "preparation",
        "in-progress",
        "cancelled",
        "on-hold",
        "completed",
        "entered-in-error",
        "stopped",
        "declined",
        "unknown",
    },
    "Immunization": {"completed", "entered-in-error", "not-done"},
    "FamilyMemberHistory": {"partial", "completed", "entered-in-error", "health-unknown"},
}

CLINICAL_STATUS_CODES: dict[str, set[str]] = {
    "Condition": {"active", "recurrence", "relapse", "inactive", "remission", "resolved"},
    "AllergyIntolerance": {"active", "inactive", "resolved"},
}

VERIFICATION_STATUS_CODES: dict[str, set[str]] = {
    "Condition": {
        "unconfirmed",
        "provisional",
        "differential",
        "confirmed",
        "refuted",
        "entered-in-error",
    },
    "AllergyIntolerance": {"unconfirmed", "confirmed", "refuted", "entered-in-error"},
}

MED_REQUEST_INTENTS = {
    "proposal",
    "plan",
    "order",
    "original-order",
    "reflex-order",
    "filler-order",
    "instance-order",
    "option",
}

QUANTITY_COMPARATORS = {"<", "<=", ">=", ">"}

# Validated clinical UCUM units (both print units and formal UCUM codes)
KNOWN_UCUM_UNITS = {
    "%",
    "mg/dL",
    "g/dL",
    "g/L",
    "mg/L",
    "mmol/L",
    "umol/L",
    "uM",
    "mEq/L",
    "U/L",
    "IU/L",
    "ng/mL",
    "pg/mL",
    "ug/dL",
    "ug/L",
    "uIU/mL",
    "mIU/L",
    "mL/min/1.73m2",
    "mL/min/{1.73_m2}",
    "cells/uL",
    "10*3/uL",
    "10*6/uL",
    "10*9/L",
    "10*12/L",
    "mmHg",
    "mm[Hg]",
    "/min",
    "{beats}/min",
    "bpm",
    "kg",
    "g",
    "cm",
    "m",
    "kg/m2",
    "Cel",
    "degC",
    "degF",
    "[degF]",
    "mg",
    "mcg",
    "ug",
    "mL",
    "L",
    "h",
    "min",
    "s",
    "d",
    "steps",
    "{steps}/d",
    "kcal",
    "mm/h",
    "fL",
    "pg",
    "ratio",
    "{score}",
    "1",
}

# Terminology syntax rules for authoritative clinical code systems
_TERMINOLOGY_PATTERNS: dict[str, re.Pattern[str]] = {
    "http://loinc.org": re.compile(r"^\d{1,7}-\d$"),
    "http://www.nlm.nih.gov/research/umls/rxnorm": re.compile(r"^\d{1,10}$"),
    "http://hl7.org/fhir/sid/icd-10": re.compile(r"^[A-TV-Z]\d{2}(?:\.[A-Z0-9]{1,4})?$"),
    "http://hl7.org/fhir/sid/icd-10-cm": re.compile(r"^[A-TV-Z]\d{2}(?:\.[A-Z0-9]{1,4})?$"),
    "http://snomed.info/sct": re.compile(r"^\d{6,18}$"),
    "http://www.whocc.no/atc": re.compile(r"^[A-Z]\d{2}[A-Z]{2}\d{2}$"),
}

_ABDM_PROFILE_PREFIX = "https://nrces.in/ndhm/fhir/r4/StructureDefinition/"


def is_valid_ucum_unit(unit: str) -> bool:
    if not isinstance(unit, str):
        return False
    cleaned = unit.strip()
    if not cleaned or len(cleaned) > 48:
        return False
    return cleaned in KNOWN_UCUM_UNITS


def _validate_codeable_concept(
    value: Any,
    field_name: str,
    *,
    allowed_codes: set[str] | None = None,
) -> list[str]:
    errors: list[str] = []
    if not isinstance(value, dict):
        return [f"{field_name} must be a CodeableConcept object"]
    text_val = value.get("text")
    coding = value.get("coding")
    if text_val is not None and (not isinstance(text_val, str) or not text_val.strip()):
        errors.append(f"{field_name}.text must be a non-empty string")
    if coding is not None:
        if not isinstance(coding, list):
            errors.append(f"{field_name}.coding must be a list")
        else:
            for idx, entry in enumerate(coding):
                if not isinstance(entry, dict):
                    errors.append(f"{field_name}.coding[{idx}] must be an object")
                    continue
                code = entry.get("code")
                system = entry.get("system")
                if not isinstance(code, str) or not code.strip():
                    errors.append(f"{field_name}.coding[{idx}].code must be non-empty")
                    continue
                if system is not None:
                    if not isinstance(system, str) or not _URI_RE.match(system):
                        errors.append(f"{field_name}.coding[{idx}].system is not a valid URI")
                    elif system in _TERMINOLOGY_PATTERNS and not _TERMINOLOGY_PATTERNS[system].match(
                        code
                    ):
                        errors.append(
                            f"{field_name}.coding[{idx}] code '{code}' invalid for system '{system}'"
                        )
                if allowed_codes is not None and code not in allowed_codes:
                    errors.append(
                        f"{field_name}.coding[{idx}].code '{code}' not in allowed value set"
                    )
    if not text_val and not coding:
        errors.append(f"{field_name} must supply text or coding")
    return errors


def _validate_quantity(value: Any, field_name: str = "valueQuantity") -> list[str]:
    errors: list[str] = []
    if not isinstance(value, dict):
        return [f"{field_name} must be a Quantity object"]
    raw_val = value.get("value")
    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)) or not math.isfinite(float(raw_val)):
        errors.append(f"{field_name}.value must be a finite number")
    unit = value.get("unit") or value.get("code")
    if not isinstance(unit, str) or not is_valid_ucum_unit(unit):
        errors.append(f"{field_name} unit '{unit}' is missing or not a recognized UCUM unit")
    system = value.get("system")
    if system is not None and system != "http://unitsofmeasure.org":
        errors.append(f"{field_name}.system must be http://unitsofmeasure.org when supplied")
    code = value.get("code")
    if code is not None and not is_valid_ucum_unit(str(code)):
        errors.append(f"{field_name}.code '{code}' is not a recognized UCUM code")
    comparator = value.get("comparator")
    if comparator is not None and comparator not in QUANTITY_COMPARATORS:
        errors.append(f"{field_name}.comparator '{comparator}' is invalid")
    return errors


def _validate_reference(value: Any, field_name: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{field_name} must be a Reference object"]
    ref = value.get("reference")
    if ref is not None and (not isinstance(ref, str) or not _REF_RE.match(ref)):
        return [f"{field_name}.reference '{ref}' is not a valid FHIR reference"]
    return []


def _validate_period(value: Any, field_name: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(value, dict):
        return [f"{field_name} must be a Period object"]
    start = value.get("start")
    end = value.get("end")
    for sub, val in (("start", start), ("end", end)):
        if val is not None and (not isinstance(val, str) or not _ISO_DATE_RE.match(val)):
            errors.append(f"{field_name}.{sub} must be a valid ISO-8601 date/datetime")
    if isinstance(start, str) and isinstance(end, str) and start[:10] > end[:10]:
        errors.append(f"{field_name}.end precedes {field_name}.start")
    return errors


@lru_cache(maxsize=32)
def _load_abdm_required_paths(profile_name: str) -> tuple[str, ...]:
    """Load required top-level / populated-branch paths from local ABDM 6.5.0 package if present."""
    pkg_path = Path(".local/abdm.tgz")
    if not pkg_path.is_file():
        return ()
    member = f"package/StructureDefinition-{profile_name}.json"
    try:
        with tarfile.open(pkg_path) as archive:
            if member not in archive.getnames():
                return ()
            profile = json.load(archive.extractfile(member))  # type: ignore[arg-type]
    except (OSError, tarfile.TarError, json.JSONDecodeError):
        return ()
    paths: list[str] = []
    for elem in profile.get("snapshot", {}).get("element", []):
        if elem.get("min", 0) >= 1 and "." in elem.get("path", ""):
            path = elem["path"]
            if "[x]" not in path and not path.endswith(".id") and not path.endswith(".extension"):
                paths.append(path)
    return tuple(paths)


def _check_abdm_profile(resource: dict[str, Any], profile_url: str) -> list[str]:
    errors: list[str] = []
    profile_name = profile_url.removeprefix(_ABDM_PROFILE_PREFIX)
    req_paths = _load_abdm_required_paths(profile_name)
    for path in req_paths:
        parts = path.split(".")[1:]
        nodes: list[Any] = [resource]
        for key in parts[:-1]:
            if not nodes or not all(isinstance(n, dict) and key in n for n in nodes):
                nodes = []
                break
            next_nodes: list[Any] = []
            for n in nodes:
                val = n[key]
                next_nodes.extend(val if isinstance(val, list) else [val])
            nodes = [item for item in next_nodes if item]
        for node in nodes:
            if isinstance(node, dict) and not node.get(parts[-1]):
                errors.append(f"ABDM profile {profile_name} requires {path}")
    return errors


def validate_fhir_resource(
    resource: dict[str, Any],
    *,
    expected_patient_id: str,
    allowed_types: set[str] | None = None,
    require_id: bool = True,
    strict_abdm: bool = False,
) -> list[str]:
    """Return a list of FHIR R4 + ABDM 6.5.0 validation errors (empty list == valid)."""
    if not isinstance(resource, dict):
        return ["Resource must be a JSON object"]

    errors: list[str] = []
    kind = resource.get("resourceType")
    if not isinstance(kind, str) or (allowed_types is not None and kind not in allowed_types):
        return [f"Unsupported or missing resourceType: {kind!r}"]

    if require_id:
        rid = resource.get("id")
        if not isinstance(rid, str) or not _ID_RE.match(rid):
            errors.append("Resource id must match [A-Za-z0-9.-]{1,64}")

    if not matches_patient(resource, expected_patient_id):
        errors.append(f"Subject/patient reference must match Patient/{expected_patient_id}")

    # Validate optional FHIR references (encounter, requester, performer)
    for ref_key in ("subject", "patient", "encounter", "requester"):
        if ref_key in resource:
            errors.extend(_validate_reference(resource[ref_key], ref_key))

    # Validate status value set when present
    if "status" in resource:
        st = resource["status"]
        if not isinstance(st, str):
            errors.append("status must be a string")
        elif kind in ALLOWED_STATUSES and st not in ALLOWED_STATUSES[kind]:
            errors.append(f"Invalid FHIR R4 {kind}.status '{st}'")

    if (
        kind == "MedicationRequest"
        and "intent" in resource
        and resource["intent"] not in MED_REQUEST_INTENTS
    ):
        errors.append(f"Invalid MedicationRequest.intent '{resource['intent']}'")

    # Validate CodeableConcept fields when present
    for cc_key in ("code", "medicationCodeableConcept", "vaccineCode", "relationship"):
        if cc_key in resource:
            errors.extend(_validate_codeable_concept(resource[cc_key], cc_key))

    if "clinicalStatus" in resource:
        errors.extend(
            _validate_codeable_concept(
                resource["clinicalStatus"],
                "clinicalStatus",
                allowed_codes=CLINICAL_STATUS_CODES.get(kind),
            )
        )
    if "verificationStatus" in resource:
        errors.extend(
            _validate_codeable_concept(
                resource["verificationStatus"],
                "verificationStatus",
                allowed_codes=VERIFICATION_STATUS_CODES.get(kind),
            )
        )

    # Validate quantities & periods
    if "valueQuantity" in resource:
        errors.extend(_validate_quantity(resource["valueQuantity"], "valueQuantity"))
    if "effectivePeriod" in resource:
        errors.extend(_validate_period(resource["effectivePeriod"], "effectivePeriod"))
    if "period" in resource:
        errors.extend(_validate_period(resource["period"], "period"))

    # Validate date/datetime scalar fields when present
    for date_key in (
        "effectiveDateTime",
        "authoredOn",
        "onsetDateTime",
        "abatementDateTime",
        "recordedDate",
        "occurrenceDateTime",
        "performedDateTime",
        "issued",
        "date",
        "whenHandedOver",
    ):
        if date_key in resource:
            val = resource[date_key]
            if not isinstance(val, str) or not _ISO_DATE_RE.match(val):
                errors.append(f"{date_key} must be a valid ISO-8601 date/datetime")

    # Resource-specific semantic requirements
    if kind in {"MedicationRequest", "MedicationStatement", "MedicationDispense"}:
        if "medicationCodeableConcept" not in resource and "medicationReference" not in resource:
            errors.append(f"{kind} requires medicationCodeableConcept or medicationReference")
    elif kind == "Immunization" and "vaccineCode" not in resource:
        errors.append("Immunization requires vaccineCode")

    # Check declared ABDM StructureDefinition profiles (or strict_abdm)
    profiles = resource.get("meta", {}).get("profile", []) if isinstance(resource.get("meta"), dict) else []
    abdm_profiles = [p for p in profiles if isinstance(p, str) and p.startswith(_ABDM_PROFILE_PREFIX)]
    if strict_abdm and not abdm_profiles:
        abdm_profiles = [f"{_ABDM_PROFILE_PREFIX}{kind}"]
    for prof_url in abdm_profiles:
        errors.extend(_check_abdm_profile(resource, prof_url))

    return errors
