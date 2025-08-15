"""Strict HL7 FHIR R4 Resource Builders (via fhir.resources.R4B).

All clinical resources adhere to HL7 FHIR R4 semantics and preserve provenance links back
to raw uploaded evidence stored in MinIO (DocumentReference + SHA-256 hash).
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from typing import Any, Literal

from fhir.resources.R4B.allergyintolerance import AllergyIntolerance, AllergyIntoleranceReaction
from fhir.resources.R4B.attachment import Attachment
from fhir.resources.R4B.bundle import Bundle, BundleEntry, BundleEntryRequest
from fhir.resources.R4B.codeableconcept import CodeableConcept
from fhir.resources.R4B.coding import Coding
from fhir.resources.R4B.condition import Condition
from fhir.resources.R4B.contactpoint import ContactPoint
from fhir.resources.R4B.diagnosticreport import DiagnosticReport
from fhir.resources.R4B.documentreference import DocumentReference, DocumentReferenceContent
from fhir.resources.R4B.dosage import Dosage
from fhir.resources.R4B.encounter import Encounter, EncounterParticipant
from fhir.resources.R4B.humanname import HumanName
from fhir.resources.R4B.identifier import Identifier
from fhir.resources.R4B.medicationdispense import MedicationDispense
from fhir.resources.R4B.medicationrequest import MedicationRequest
from fhir.resources.R4B.medicationstatement import MedicationStatement
from fhir.resources.R4B.observation import Observation, ObservationReferenceRange
from fhir.resources.R4B.organization import Organization
from fhir.resources.R4B.patient import Patient
from fhir.resources.R4B.period import Period
from fhir.resources.R4B.practitioner import Practitioner
from fhir.resources.R4B.provenance import Provenance, ProvenanceAgent, ProvenanceEntity
from fhir.resources.R4B.quantity import Quantity
from fhir.resources.R4B.reference import Reference

from medai.u1_data.terminology import (
    LOINC_REGISTRY,
    SYSTEM_ABHA_ID,
    SYSTEM_ALLERGY_CLINICAL,
    SYSTEM_CONDITION_CLINICAL,
    SYSTEM_CONDITION_VERIFICATION,
    SYSTEM_MEDAI_UID,
    SYSTEM_OBSERVATION_CATEGORY,
    SYSTEM_UCUM,
    SYSTEM_V3_ACT_CODE,
    build_codeable_concept,
    condition_codeable_concept,
    drug_codeable_concept,
    loinc_codeable_concept,
)


def build_patient(
    patient_id: str,
    given_name: str,
    family_name: str,
    gender: Literal["male", "female", "other", "unknown"],
    birth_date: str,
    phone: str | None = None,
    email: str | None = None,
    abha_id: str | None = None,
) -> Patient:
    """Create a FHIR R4 Patient with stable Universal Patient ID + optional ABHA ID."""
    identifiers = [Identifier(system=SYSTEM_MEDAI_UID, value=patient_id)]
    if abha_id:
        identifiers.append(Identifier(system=SYSTEM_ABHA_ID, value=abha_id))

    telecom: list[ContactPoint] = []
    if phone:
        telecom.append(ContactPoint(system="phone", value=phone, use="mobile"))
    if email:
        telecom.append(ContactPoint(system="email", value=email, use="home"))

    return Patient(
        id=patient_id,
        identifier=identifiers,
        active=True,
        name=[HumanName(use="official", family=family_name, given=[given_name])],
        gender=gender,
        birthDate=birth_date,
        telecom=telecom or None,
    )


def build_organization(org_id: str, name: str, city: str | None = None) -> Organization:
    """Create a FHIR R4 Organization (Hospital / Clinic / Lab / Pharmacy)."""
    return Organization(
        id=org_id,
        active=True,
        name=name,
        address=[{"city": city, "country": "IN"}] if city else None,
    )


def build_practitioner(
    practitioner_id: str,
    given_name: str,
    family_name: str,
    prefix: str = "Dr.",
) -> Practitioner:
    """Create a FHIR R4 Practitioner."""
    return Practitioner(
        id=practitioner_id,
        active=True,
        name=[HumanName(use="official", family=family_name, given=[given_name], prefix=[prefix])],
    )


def build_encounter(
    encounter_id: str,
    patient_id: str,
    organization_id: str,
    practitioner_id: str | None,
    start_iso: str,
    end_iso: str | None = None,
    reason_text: str | None = None,
    encounter_class: Literal["AMB", "IMP", "EMER"] = "AMB",
) -> Encounter:
    """Create a FHIR R4 Encounter linking Patient, Hospital, Doctor, and visit dates."""
    participants = (
        [EncounterParticipant(individual=Reference(reference=f"Practitioner/{practitioner_id}"))]
        if practitioner_id
        else None
    )
    reason = [CodeableConcept(text=reason_text)] if reason_text else None
    return Encounter(
        id=encounter_id,
        status="finished",
        class_fhir=Coding(system=SYSTEM_V3_ACT_CODE, code=encounter_class),
        subject=Reference(reference=f"Patient/{patient_id}"),
        serviceProvider=Reference(reference=f"Organization/{organization_id}"),
        participant=participants,
        period=Period(start=start_iso, end=end_iso or start_iso),
        reasonCode=reason,
    )


def build_condition(
    condition_id: str,
    patient_id: str,
    condition_key: str,
    clinical_status: Literal["active", "recurrence", "relapse", "inactive", "remission", "resolved"],
    onset_date: str,
    encounter_id: str | None = None,
    original_text: str | None = None,
    abatement_date: str | None = None,
) -> Condition:
    """Create a dual-coded (SNOMED CT + ICD-10) FHIR R4 Condition."""
    return Condition(
        id=condition_id,
        clinicalStatus=build_codeable_concept([(SYSTEM_CONDITION_CLINICAL, clinical_status, clinical_status.title())]),
        verificationStatus=build_codeable_concept([(SYSTEM_CONDITION_VERIFICATION, "confirmed", "Confirmed")]),
        code=condition_codeable_concept(condition_key, original_text=original_text),
        subject=Reference(reference=f"Patient/{patient_id}"),
        encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
        onsetDateTime=onset_date,
        abatementDateTime=abatement_date,
    )


def build_medication_request(
    request_id: str,
    patient_id: str,
    ingredient_keys: list[str],
    medication_text: str,
    dosage_text: str,
    authored_on: str,
    encounter_id: str | None = None,
    practitioner_id: str | None = None,
    reason_condition_id: str | None = None,
    status: Literal["active", "completed", "stopped", "cancelled"] = "active",
) -> MedicationRequest:
    """Create a FHIR R4 MedicationRequest (what the clinician prescribed)."""
    return MedicationRequest(
        id=request_id,
        status=status,
        intent="order",
        medicationCodeableConcept=drug_codeable_concept(ingredient_keys, original_text=medication_text),
        subject=Reference(reference=f"Patient/{patient_id}"),
        encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
        authoredOn=authored_on,
        requester=Reference(reference=f"Practitioner/{practitioner_id}") if practitioner_id else None,
        reasonReference=[Reference(reference=f"Condition/{reason_condition_id}")] if reason_condition_id else None,
        dosageInstruction=[Dosage(text=dosage_text)],
    )


def build_medication_dispense(
    dispense_id: str,
    patient_id: str,
    ingredient_keys: list[str],
    medication_text: str,
    when_handed_over: str,
    quantity_value: float,
    quantity_unit: str,
    authorizing_request_id: str | None = None,
) -> MedicationDispense:
    """Create a FHIR R4 MedicationDispense (documented pharmacy dispensing)."""
    return MedicationDispense(
        id=dispense_id,
        status="completed",
        medicationCodeableConcept=drug_codeable_concept(ingredient_keys, original_text=medication_text),
        subject=Reference(reference=f"Patient/{patient_id}"),
        authorizingPrescription=[Reference(reference=f"MedicationRequest/{authorizing_request_id}")]
        if authorizing_request_id
        else None,
        quantity=Quantity(value=quantity_value, unit=quantity_unit),
        whenHandedOver=when_handed_over,
    )


def build_medication_statement(
    statement_id: str,
    patient_id: str,
    ingredient_keys: list[str],
    medication_text: str,
    dosage_text: str,
    start_date: str,
    status: Literal["active", "completed", "stopped", "not-taken"] = "active",
    end_date: str | None = None,
    stop_reason: str | None = None,
    reason_condition_id: str | None = None,
    derived_from_request_id: str | None = None,
) -> MedicationStatement:
    """Create a FHIR R4 MedicationStatement (confirmed patient medication use).

    Captures `statusReason` when stopped — one of the highest-value clinical signals.
    """
    return MedicationStatement(
        id=statement_id,
        status=status,
        statusReason=[CodeableConcept(text=stop_reason)] if stop_reason else None,
        medicationCodeableConcept=drug_codeable_concept(ingredient_keys, original_text=medication_text),
        subject=Reference(reference=f"Patient/{patient_id}"),
        effectivePeriod=Period(start=start_date, end=end_date),
        reasonReference=[Reference(reference=f"Condition/{reason_condition_id}")] if reason_condition_id else None,
        derivedFrom=[Reference(reference=f"MedicationRequest/{derived_from_request_id}")]
        if derived_from_request_id
        else None,
        dosage=[Dosage(text=dosage_text)],
    )


def build_allergy_intolerance(
    allergy_id: str,
    patient_id: str,
    substance_text: str,
    reaction_text: str,
    severity: Literal["mild", "moderate", "severe"] = "moderate",
    criticality: Literal["low", "high", "unable-to-assess"] = "high",
    recorded_date: str | None = None,
) -> AllergyIntolerance:
    """Create a FHIR R4 AllergyIntolerance resource."""
    return AllergyIntolerance(
        id=allergy_id,
        clinicalStatus=build_codeable_concept([(SYSTEM_ALLERGY_CLINICAL, "active", "Active")]),
        type="allergy",
        criticality=criticality,
        code=CodeableConcept(text=substance_text),
        patient=Reference(reference=f"Patient/{patient_id}"),
        recordedDate=recorded_date,
        reaction=[
            AllergyIntoleranceReaction(
                manifestation=[CodeableConcept(text=reaction_text)],
                severity=severity,
            )
        ],
    )


def build_observation(
    obs_id: str,
    patient_id: str,
    loinc_key: str,
    value: float,
    effective_datetime: str,
    encounter_id: str | None = None,
    note_text: str | None = None,
    original_text: str | None = None,
) -> Observation:
    """Create a LOINC + UCUM coded FHIR R4 Observation (lab result or wearable summary)."""
    entry = LOINC_REGISTRY[loinc_key]
    ref_range = None
    if entry.ref_low is not None or entry.ref_high is not None:
        ref_range = [
            ObservationReferenceRange(
                low=Quantity(value=entry.ref_low, unit=entry.ucum_unit, system=SYSTEM_UCUM, code=entry.ucum_code)
                if entry.ref_low is not None
                else None,
                high=Quantity(value=entry.ref_high, unit=entry.ucum_unit, system=SYSTEM_UCUM, code=entry.ucum_code)
                if entry.ref_high is not None
                else None,
            )
        ]

    return Observation(
        id=obs_id,
        status="final",
        category=[build_codeable_concept([(SYSTEM_OBSERVATION_CATEGORY, entry.category, entry.category.title())])],
        code=loinc_codeable_concept(loinc_key, original_text=original_text),
        subject=Reference(reference=f"Patient/{patient_id}"),
        encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
        effectiveDateTime=effective_datetime,
        valueQuantity=Quantity(
            value=value,
            unit=entry.ucum_unit,
            system=SYSTEM_UCUM,
            code=entry.ucum_code,
        ),
        referenceRange=ref_range,
        note=[{"text": note_text}] if note_text else None,
    )


def build_diagnostic_report(
    report_id: str,
    patient_id: str,
    title: str,
    effective_datetime: str,
    conclusion: str,
    observation_ids: list[str] | None = None,
    encounter_id: str | None = None,
    performer_org_id: str | None = None,
) -> DiagnosticReport:
    """Create a FHIR R4 DiagnosticReport (lab panel or radiology report impression)."""
    return DiagnosticReport(
        id=report_id,
        status="final",
        code=CodeableConcept(text=title),
        subject=Reference(reference=f"Patient/{patient_id}"),
        encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
        effectiveDateTime=effective_datetime,
        performer=[Reference(reference=f"Organization/{performer_org_id}")] if performer_org_id else None,
        result=[Reference(reference=f"Observation/{oid}") for oid in (observation_ids or [])] or None,
        conclusion=conclusion,
    )


def build_document_reference(
    doc_ref_id: str,
    patient_id: str,
    doc_type_text: str,
    minio_uri: str,
    content_type: str,
    sha256_hex: str,
    created_iso: str,
    description: str | None = None,
) -> DocumentReference:
    """Create a FHIR R4 DocumentReference linking raw MinIO evidence with SHA-256 hash."""
    # FHIR Attachment.hash expects base64-encoded SHA-1, so we store full SHA-256 URI/tag in title/url
    # and keep a standards-valid Attachment object pointing to MinIO.
    sha_b64 = base64.b64encode(bytes.fromhex(sha256_hex[:40])).decode("ascii")
    return DocumentReference(
        id=doc_ref_id,
        status="current",
        type=CodeableConcept(text=doc_type_text),
        subject=Reference(reference=f"Patient/{patient_id}"),
        date=created_iso,
        description=description or f"{doc_type_text} (sha256:{sha256_hex})",
        content=[
            DocumentReferenceContent(
                attachment=Attachment(
                    contentType=content_type,
                    url=minio_uri,
                    hash=sha_b64,
                    title=f"sha256:{sha256_hex}",
                )
            )
        ],
    )


def build_provenance(
    provenance_id: str,
    target_references: list[str],
    source_doc_ref_id: str,
    agent_label: str = "MedAI Ingestion Service",
) -> Provenance:
    """Create a FHIR R4 Provenance linking extracted resources back to source DocumentReference."""
    return Provenance(
        id=provenance_id,
        target=[Reference(reference=ref) for ref in target_references],
        recorded=datetime.now(timezone.utc).isoformat(),
        agent=[ProvenanceAgent(who=Reference(display=agent_label))],
        entity=[
            ProvenanceEntity(
                role="source",
                what=Reference(reference=f"DocumentReference/{source_doc_ref_id}"),
            )
        ],
    )


def build_transaction_bundle(resources: list[Any], bundle_id: str | None = None) -> Bundle:
    """Wrap FHIR R4 resources into a deterministic PUT transaction Bundle for HAPI FHIR."""
    entries: list[BundleEntry] = []
    for res in resources:
        res_type = res.get_resource_type()
        res_id = res.id
        if not res_id:
            raise ValueError(f"Resource of type {res_type} must have an explicit id for PUT transaction")
        entries.append(
            BundleEntry(
                fullUrl=f"urn:medai:{res_type}/{res_id}",
                resource=res,
                request=BundleEntryRequest(method="PUT", url=f"{res_type}/{res_id}"),
            )
        )
    return Bundle(id=bundle_id, type="transaction", entry=entries)
