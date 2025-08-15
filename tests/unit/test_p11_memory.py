"""Unit & exit-check tests for Phase 11 — Contextual Memory & Temporal Knowledge Graph."""

from __future__ import annotations

from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager


def test_phase11_exit_check_two_cough_episodes_and_date_correction_invalidation() -> None:
    """Exit check (tasks.md P11 & context.md §10.4):
    - Cough in 2022 + syrup purchase (unconfirmed) + Enalapril stopped -> resolved.
    - Enalapril restarted in 2026 -> cough recurs.
    - Correct a medication date and verify updated timeline, refreshed IPS version, and both cough episodes.
    """
    rag = HybridMedicalRAG()
    mgr = ContextualMemoryManager(rag=rag)
    pid = "PAT-COUGH-2EP"
    mgr.set_demographics(pid, {"name": "Aarav Mehta", "birthDate": "1972-04-18", "gender": "male"})

    records = [
        ClinicalRecordStoreItem(
            record_id="ALLERGY-1", patient_id=pid, record_type="Allergy",
            label="Penicillin (urticarial rash)", event_start="2018-09-10",
        ),
        ClinicalRecordStoreItem(
            record_id="MED-2022", patient_id=pid, record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)", status="stopped",
            event_start="2022-03-01", event_end="2022-05-15",
            properties={"ingredients": ["Enalapril"], "stop_reason": "Persistent dry cough; resolved after stopping"},
        ),
        ClinicalRecordStoreItem(
            record_id="SYM-2022", patient_id=pid, record_type="Symptom",
            label="Persistent dry cough (Episode 1)", status="resolved",
            event_start="2022-04-10", event_end="2022-05-30",
        ),
        ClinicalRecordStoreItem(
            record_id="PUR-2022", patient_id=pid, record_type="Purchase",
            label="Example Cough Syrup 100 mL", status="unconfirmed",
            event_start="2022-04-14", properties={"use_confirmed": False},
        ),
        # Initially entered with an erroneous start date (2026-03-20 AFTER symptom onset 2026-02-12!)
        ClinicalRecordStoreItem(
            record_id="MED-2026", patient_id=pid, record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)", status="active",
            event_start="2026-03-20",
            properties={"ingredients": ["Enalapril"]},
        ),
        ClinicalRecordStoreItem(
            record_id="SYM-2026", patient_id=pid, record_type="Symptom",
            label="Persistent dry cough (Episode 2)", status="active",
            event_start="2026-02-12",
        ),
        ClinicalRecordStoreItem(
            record_id="LAB-1", patient_id=pid, record_type="LabObservation",
            label="Serum Creatinine", event_start="2024-06-15", properties={"value": 0.9, "unit": "mg/dL"},
        ),
        ClinicalRecordStoreItem(
            record_id="LAB-2", patient_id=pid, record_type="LabObservation",
            label="Serum Creatinine", event_start="2025-11-02", properties={"value": 1.3, "unit": "mg/dL"},
        ),
    ]
    for r in records:
        mgr.upsert_record(r, rebuild=False)
    snap_v1 = mgr.rebuild_patient_memory(pid)

    assert snap_v1.version == 1
    assert snap_v1.token_count <= 1100
    assert "UNCONFIRMED USE" in snap_v1.ips_markdown
    assert snap_v1.lab_trajectories[0].direction == "increasing"

    # Before date correction, MED-2026 (2026-03-20) is NOT active on 2026-02-12
    eps_before = mgr.kg.find_recurring_symptom_patterns(pid, "cough")
    assert len(eps_before) == 2
    assert len(eps_before[0].concurrent_medications) == 1  # 2022 episode has MED-2022
    assert len(eps_before[1].concurrent_medications) == 0  # 2026 episode misses MED-2026 due to wrong date!
    assert eps_before[0].causation_asserted is False
    assert eps_before[0].nearby_purchases[0]["use_confirmed"] is False

    # Correct MED-2026 start date to 2026-01-13 -> invalidates & rebuilds IPS, Timeline, KG & RAG!
    inv = mgr.correct_record_date(pid, "MED-2026", new_event_start="2026-01-13")
    assert inv.new_ips_version == inv.previous_ips_version + 1

    # Verify updated chronological timeline order: MED-2026 now precedes SYM-2026
    timeline_ids = [r.record_id for r in mgr.get_timeline(pid)]
    assert timeline_ids.index("MED-2026") < timeline_ids.index("SYM-2026")

    # Verify IPS refreshed with new date and both cough episodes now show concurrent Enalapril
    snap_v2 = mgr.get_ips(pid)
    assert snap_v2.content_hash != snap_v1.content_hash
    assert "2026-01-13" in snap_v2.ips_markdown
    eps_after = mgr.kg.find_recurring_symptom_patterns(pid, "cough")
    assert len(eps_after) == 2
    assert eps_after[0].concurrent_medications[0]["medication_id"] == "MED-2022"
    assert eps_after[1].concurrent_medications[0]["medication_id"] == "MED-2026"

    # Point-in-time query on 2022-04-20 shows MED-2022 active; on 2024-01-01 shows 0 active meds
    assert len(mgr.kg.query_state_at_date(pid, "2022-04-20").active_medications) == 1
    assert len(mgr.kg.query_state_at_date(pid, "2024-01-01").active_medications) == 0

    # Multi-hop traversal from MED-2026 reaches ActiveIngredient Enalapril AND SYM-2026
    hops = mgr.kg.multi_hop_neighborhood(pid, "MED-2026", max_hops=2)
    hop_ids = {h["node_id"] for h in hops}
    assert "ING:enalapril" in hop_ids
    assert "SYM-2026" in hop_ids


def test_relink_owner_and_delete_invalidation() -> None:
    mgr = ContextualMemoryManager(rag=HybridMedicalRAG())
    mgr.upsert_record(
        ClinicalRecordStoreItem(
            record_id="COND-WRONG", patient_id="P1", record_type="Condition",
            label="Asthma", event_start="2015-01-01",
        )
    )
    inv_from, inv_to = mgr.relink_record_owner("P1", "P2", "COND-WRONG")
    assert inv_from.new_ips_version > inv_from.previous_ips_version
    assert inv_to.new_ips_version > inv_to.previous_ips_version
    assert "Asthma" not in mgr.get_ips("P1").ips_markdown
    assert "Asthma" in mgr.get_ips("P2").ips_markdown

    mgr.delete_record("P2", "COND-WRONG")
    assert "Asthma" not in mgr.get_ips("P2").ips_markdown
