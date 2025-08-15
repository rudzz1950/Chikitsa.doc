"""Unit & exit-check tests for Phase 13 — Clinical AI Agent (LangChain + LangGraph)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope, build_langchain_tools
from medai.p13_agent.workflow import ClinicalAgentRunner, create_agent_router


def _build_cough_memory() -> tuple[ContextualMemoryManager, HybridMedicalRAG]:
    rag = HybridMedicalRAG()
    mgr = ContextualMemoryManager(rag=rag)
    mgr.set_demographics("PAT-IN-001", {"name": "Aarav Mehta", "birthDate": "1972-04-18", "gender": "male"})
    for rec in [
        ClinicalRecordStoreItem(
            record_id="MEDSTMT-P1-ENVAS", patient_id="PAT-IN-001", record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)", status="active", event_start="2026-01-13",
            properties={"ingredients": ["Enalapril"]},
        ),
        ClinicalRecordStoreItem(
            record_id="COND-P1-GERD", patient_id="PAT-IN-001", record_type="Condition",
            label="GERD", status="resolved", event_start="2024-06-14", event_end="2024-09-01",
        ),
        ClinicalRecordStoreItem(
            record_id="SYM-P1-COUGH", patient_id="PAT-IN-001", record_type="Symptom",
            label="Persistent dry cough", status="active", event_start="2026-02-12",
        ),
        ClinicalRecordStoreItem(
            record_id="PUR-P1-SYRUP", patient_id="PAT-IN-001", record_type="Purchase",
            label="Example Cough Syrup 100 mL", status="unconfirmed", event_start="2026-03-04",
            properties={"use_confirmed": False},
        ),
        ClinicalRecordStoreItem(
            record_id="WEAR-P1-SPO2", patient_id="PAT-IN-001", record_type="WearableAnomaly",
            label="Nocturnal SpO2 dipped 98% -> 93% and resting HR +12 bpm", event_start="2026-03-04",
        ),
        ClinicalRecordStoreItem(
            record_id="COND-P2-ASTHMA", patient_id="PAT-IN-002", record_type="Condition",
            label="Bronchial Asthma & Pulmonary TB", status="active", event_start="2012-03-01",
        ),
    ]:
        mgr.upsert_record(rec, rebuild=False)
    mgr.rebuild_patient_memory("PAT-IN-001")
    mgr.rebuild_patient_memory("PAT-IN-002")
    return mgr, rag


def test_langchain_tools_enforce_server_bound_scope() -> None:
    mgr, rag = _build_cough_memory()
    tk = ClinicalToolkit(
        ServerBoundScope(patient_id="PAT-IN-001", authorized_patient_ids={"PAT-IN-001"}),
        memory=mgr,
        rag=rag,
    )
    lc_tools = build_langchain_tools(tk)
    assert len(lc_tools) == 13
    # Ensure NO tool exposes `patient_id` as an LLM-controllable argument!
    for tool in lc_tools:
        assert "patient_id" not in tool.args

    meds_tool = next(t for t in lc_tools if t.name == "get_patient_medications")
    res = meds_tool.invoke({"include_stopped": True})
    assert len(res) == 1 and res[0]["record_id"] == "MEDSTMT-P1-ENVAS"

    # Unauthorized scope fails immediately
    bad_tk = ClinicalToolkit(
        ServerBoundScope(patient_id="PAT-IN-002", authorized_patient_ids={"PAT-IN-001"}),
        memory=mgr,
        rag=rag,
    )
    with pytest.raises(PermissionError):
        bad_tk.get_patient_conditions()


def test_phase13_exit_check_cough_brief_abstention_escalation_timeout_and_fake_citation() -> None:
    mgr, rag = _build_cough_memory()
    scope = ServerBoundScope(patient_id="PAT-IN-001", authorized_patient_ids={"PAT-IN-001"})

    # 1. Standard cited cough brief (with zero leakage from PAT-IN-002)
    runner = ClinicalAgentRunner(ClinicalToolkit(scope, memory=mgr, rag=rag))
    brief = runner.run("Patient reports persistent dry cough for 3 weeks")
    assert brief.is_emergency is False
    assert brief.verification_passed is True
    assert brief.unsupported_citations == []
    assert "MEDSTMT-P1-ENVAS" in brief.cited_ids
    assert "PUR-P1-SYRUP" in brief.cited_ids
    assert "use unconfirmed" in brief.doctor_brief.lower()
    assert "Asthma" not in brief.doctor_brief

    # 2. Abstention on unconfirmed pharmacy purchase consumption
    abstain_res = runner.run("Did the patient actually take the Example Cough Syrup?")
    assert abstain_res.abstained is True
    assert "unknown" in abstain_res.doctor_brief.lower()
    assert abstain_res.verification_passed is True

    # 3. Urgent emergency red-flag escalation bypasses routine workup
    emg = runner.run("I am coughing blood and having severe chest pain with SpO2 89%")
    assert emg.is_emergency is True
    assert "URGENT CARE ESCALATION" in emg.doctor_brief
    assert emg.tool_calls_made == 1

    # 4. Timeout fallback returns partial verified facts without speculative completion
    timeout_runner = ClinicalAgentRunner(ClinicalToolkit(scope, memory=mgr, rag=rag), simulate_timeout=True)
    t_res = timeout_runner.run("Persistent dry cough")
    assert t_res.timed_out is True
    assert "PARTIAL VERIFIED SUMMARY" in t_res.doctor_brief
    assert t_res.verification_passed is True

    # 5. Deterministic citation verifier catches and strips fabricated citations
    fake_res = runner.run("Persistent dry cough", injected_fake_citation="FAKE-HALLUCINATED-999")
    assert fake_res.verification_passed is False
    assert "FAKE-HALLUCINATED-999" in fake_res.unsupported_citations
    assert "FAKE-HALLUCINATED-999" not in fake_res.doctor_brief

    # 6. Scoped FastAPI endpoint /v1/patients/{id}/briefs
    app = FastAPI()
    app.include_router(
        create_agent_router(
            lambda pid, actor: ClinicalAgentRunner(
                ClinicalToolkit(
                    ServerBoundScope(patient_id=pid, authorized_patient_ids={"PAT-IN-001"}, actor_id=actor),
                    memory=mgr,
                    rag=rag,
                )
            )
        )
    )
    client = TestClient(app)
    ok = client.post("/v1/patients/PAT-IN-001/briefs", json={"query": "Persistent dry cough"})
    assert ok.status_code == 200 and ok.json()["verification_passed"] is True
    denied = client.post("/v1/patients/PAT-IN-002/briefs", json={"query": "Asthma"})
    assert denied.status_code == 403
