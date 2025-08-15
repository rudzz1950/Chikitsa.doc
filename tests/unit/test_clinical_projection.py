import json

import pytest

from backend.ai_bridge import _row_to_memory_item
from backend.extract import extract
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ContextualMemoryManager
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope


def project(kind, **payload):
    return _row_to_memory_item(
        "p",
        {
            "kind": kind,
            "payload": payload,
            "source_id": payload.get("name", kind),
            "event_day": "2025-01-04",
            "revision": 2,
        },
    )


def test_order_and_uncertain_use_do_not_become_active_or_stopped():
    memory = ContextualMemoryManager()
    for kind, name, status in [
        ("MedicationRequest", "Ordered", "active"),
        ("MedicationDispense", "Filled", "completed"),
        ("MedicationStatement", "Uncertain", None),
        ("MedicationStatement", "Current", "active"),
        ("MedicationStatement", "Previous", "stopped"),
        ("Purchase", "Receipt", "active"),
    ]:
        memory.upsert_record(project(kind, name=name, status=status), rebuild=False)
    ips = memory.rebuild_patient_memory("p")
    assert [m.name for m in ips.active_medications] == ["Current"]
    assert [m.name for m in ips.stopped_medications] == ["Previous"]
    assert ips.unconfirmed_purchases[0].product_name == "Receipt"
    assert ips.uncertainty_flags[0].record_ids == ["Uncertain"]
    toolkit = ClinicalToolkit(
        ServerBoundScope(patient_id="p", authorized_patient_ids={"p"}, actor_id="p"),
        memory=memory,
        rag=HybridMedicalRAG(),
    )
    assert {m["label"] for m in toolkit.get_patient_medications()} == {"Current", "Previous"}


@pytest.mark.parametrize("raw", [None, True, "NaN", "inf", [], "bad"])
def test_bad_quantities_never_create_trends(raw):
    item = project(
        "Observation", name="Test", status="final", valueQuantity={"value": raw, "unit": "mg"}
    )
    assert item.record_type == "Observation"
    assert "uncertainty" in item.properties


def test_review_and_status_semantics():
    note = project("Observation", reviewed_text="Repeat panel")
    assert (note.record_type, note.label) == ("Observation", "Repeat panel")
    assert project("Observation", status="cancelled") is None
    assert project("Condition", verificationStatus={"coding": [{"code": "refuted"}]}) is None
    allergy = project(
        "AllergyIntolerance", value="Example", clinicalStatus={"coding": [{"code": "resolved"}]}
    )
    assert allergy.status == "resolved" and "resolved" in allergy.label
    assert (
        project("Observation", name="Test", unit="mg", value=5, status="preliminary").record_type
        == "Observation"
    )
    assert (
        project("Observation", name="Test", unit="mg", value=5, status="corrected").record_type
        == "LabObservation"
    )


def test_worker_rechecks_subject_before_extracting_staged_json():
    raw = json.dumps(
        {"resourceType": "Observation", "subject": {"reference": "Patient/other"}}
    ).encode()
    with pytest.raises(ValueError, match="mismatch"):
        extract(raw, "application/json", patient_id="p")
