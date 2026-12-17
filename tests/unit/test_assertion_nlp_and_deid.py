"""Unit tests for clinical assertion scoping, triage negation guards, citation polarity verification,
and Indian/clinical PHI de-identification."""

from __future__ import annotations

from medai.p06_llm.gateway import redact_for_logs
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.assertion_nlp import (
    analyze_clinical_assertion,
    detect_polarity_contradiction,
    has_affirmed_patient_mention,
)
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope
from medai.p13_agent.workflow import ClinicalAgentRunner, classify_intent_and_emergency
from medai.p14_security.phi_deid import deidentify_clinical_text


def test_clinical_assertion_negation_uncertainty_family_and_pseudo_negation() -> None:
    # Negation
    s1 = analyze_clinical_assertion("Patient denies chest pain and fever.", "chest pain")
    assert s1 is not None and s1.polarity == "negated" and not s1.is_active_patient_assertion

    # Post-negation
    s2 = analyze_clinical_assertion("Shortness of breath is absent on examination.", "shortness of breath")
    assert s2 is not None and s2.polarity == "negated"

    # Pseudo-negation ("no change in chest pain" -> still affirmed!)
    s3 = analyze_clinical_assertion("No change in chest pain since morning.", "chest pain")
    assert s3 is not None and s3.polarity == "affirmed"

    # Family history experiencer
    s4 = analyze_clinical_assertion("Father had crushing chest pain at age 58.", "crushing chest")
    assert s4 is not None and s4.experiencer == "family" and not s4.is_active_patient_assertion

    # Conditional discharge instruction
    s5 = analyze_clinical_assertion("Return immediately if chest pain occurs.", "chest pain")
    assert s5 is not None and s5.certainty == "conditional"

    # Clause boundary: negated first clause, affirmed second clause after "but"
    aff = has_affirmed_patient_mention("Denies fever, but reports severe chest pain today.", ("fever", "chest pain"))
    assert aff == ["chest pain"]


def test_emergency_triage_respects_negation_and_family_history() -> None:
    # Negated / family / conditional statements MUST NOT false-escalate
    _, emg1, _ = classify_intent_and_emergency("Patient denies chest pain and has mild dry cough")
    assert emg1 is False
    _, emg2, _ = classify_intent_and_emergency("Mother had anaphylaxis years ago, what are my current meds?")
    assert emg2 is False
    _, emg3, _ = classify_intent_and_emergency("Doctor said return if chest pain occurs; check my HbA1c trend")
    assert emg3 is False

    # Affirmed patient red-flag STILL escalates immediately
    intent, emg4, reason = classify_intent_and_emergency("Sudden crushing chest pain radiating to left arm")
    assert emg4 is True and intent == "emergency_escalation" and reason is not None


def test_citation_verifier_catches_semantic_polarity_contradiction() -> None:
    issues = detect_polarity_contradiction(
        "Patient has active dry cough today.",
        "Patient denies dry cough at follow-up visit.",
        ["dry cough"],
    )
    assert len(issues) == 1
    assert "Polarity contradiction" in issues[0]

    # End-to-end through ClinicalAgentRunner._node_verify_citations
    rag = HybridMedicalRAG()
    mem = ContextualMemoryManager(rag=rag)
    mem.upsert_record(
        ClinicalRecordStoreItem(
            record_id="obs-neg-1",
            patient_id="P-POL-1",
            record_type="Symptom",
            label="Patient denies dry cough",
            status="resolved",
            event_start="2026-03-01",
        )
    )
    tk = ClinicalToolkit(
        ServerBoundScope(patient_id="P-POL-1", authorized_patient_ids={"P-POL-1"}),
        memory=mem,
        rag=rag,
    )

    def contradicting_llm(query: str, ledger: dict) -> str:
        return "- Patient has severe dry cough [cite: obs-neg-1 | 2026-03-01]."

    runner = ClinicalAgentRunner(tk, llm_synthesizer=contradicting_llm)
    resp = runner.run("Check my cough history")
    assert resp.verification_passed is False
    assert any(u.startswith("polarity_contradiction:") for u in resp.unsupported_citations)
    assert "severe dry cough" not in resp.doctor_brief


def test_indian_and_clinical_phi_deidentification() -> None:
    raw = (
        "Authorization: Bearer tok_supersecret999 | Patient Name: Aarav Mehta | "
        "Consultant: Dr. Rajesh Sharma | DOB: 1972-04-18 | MRN: MPL-2026-8812 | "
        "ABHA 12-3456-7890-1234 | Aadhaar 4567 8912 3456 | PAN ABCDE1234F | "
        "Phone +91-9876543210 | Email aarav.mehta@example.in | PIN: 560038 | "
        "HbA1c 7.8% on Envas 5 mg"
    )
    res = deidentify_clinical_text(raw)
    for secret in (
        "tok_supersecret999",
        "Aarav Mehta",
        "Rajesh Sharma",
        "1972-04-18",
        "MPL-2026-8812",
        "12-3456-7890-1234",
        "4567 8912 3456",
        "ABCDE1234F",
        "9876543210",
        "aarav.mehta@example.in",
        "560038",
    ):
        assert secret not in res.redacted_text
    # Clinical signal remains intact after de-identification
    assert "HbA1c 7.8%" in res.redacted_text
    assert "Envas 5 mg" in res.redacted_text
    assert res.total_redactions >= 10
    assert "4567 8912 3456" not in redact_for_logs(raw)
