"""P13-08 to P13-11: LangGraph Stateful Clinical Agent with Triage, Checkpoints, Timeouts & Citation Checks."""

from __future__ import annotations

import concurrent.futures
import logging
import re
from collections.abc import Callable
from typing import Any, Literal, TypedDict

import httpx
from fastapi import APIRouter, HTTPException
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from medai.p13_agent.assertion_nlp import (
    detect_polarity_contradiction,
    has_affirmed_patient_mention,
)
from medai.p13_agent.checkpointer import AgentTurnCheckpoint, PersistentThreadStore
from medai.p13_agent.tools import ClinicalToolkit

_LOGGER = logging.getLogger(__name__)

_EMERGENCY_PATTERNS = [
    re.compile(r"\b(chest pain|crushing chest|coughing blood|hemoptysis|blood in sputum)\b", re.IGNORECASE),
    re.compile(r"\b(anaphylaxis|throat swelling|unable to breathe|severe shortness of breath|unconscious)\b", re.IGNORECASE),
    re.compile(r"\bspo2\s*(?:of|is|=|:)?\s*(?:8\d|90|91)\s*%?", re.IGNORECASE),
]

_CITE_TAG_RE = re.compile(r"\[cite:\s*([^\]|]+?)(?:\s*\|\s*([^\]]+?))?\]")
_DOSE_VALUE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|iu|%|bpm|mmhg|mg/dl)\b", re.IGNORECASE)
_CONFIRMED_USE_RE = re.compile(
    r"\b(confirmed intake|patient took|took the|consumed|actively taking|active medication)\b",
    re.IGNORECASE,
)
_NEGATION_UNCONFIRMED_RE = re.compile(
    r"\b(unconfirmed|not confirm|without documented|unknown|receipt only|never proves)\b",
    re.IGNORECASE,
)


class AgentState(TypedDict, total=False):
    query: str
    intent: str
    is_emergency: bool
    emergency_reason: str | None
    timed_out: bool
    tool_calls_made: int
    max_tool_calls: int
    gathered_facts: dict[str, Any]
    doctor_brief: str
    patient_explanation: str
    cited_ids: list[str]
    verification_passed: bool
    unsupported_citations: list[str]
    abstained: bool
    injected_fake_citation: str | None


class ClinicalBriefResponse(BaseModel):
    patient_id: str
    intent: str
    is_emergency: bool
    timed_out: bool
    abstained: bool
    verification_passed: bool
    unsupported_citations: list[str] = Field(default_factory=list)
    cited_ids: list[str] = Field(default_factory=list)
    doctor_brief: str
    patient_explanation: str
    tool_calls_made: int


_EMERGENCY_PHRASES: tuple[str, ...] = (
    "chest pain",
    "crushing chest",
    "coughing blood",
    "hemoptysis",
    "blood in sputum",
    "anaphylaxis",
    "throat swelling",
    "unable to breathe",
    "severe shortness of breath",
    "unconscious",
)

_POLARITY_CHECK_TERMS: tuple[str, ...] = (
    "chest pain",
    "dry cough",
    "cough",
    "shortness of breath",
    "dyspnea",
    "fever",
    "penicillin",
    "allergy",
    "asthma",
    "diabetes",
    "hypertension",
    "bleeding",
    "dizziness",
    "headache",
)


def classify_intent_and_emergency(query: str, wearable_spo2_min: float | None = None) -> tuple[str, bool, str | None]:
    """P13-09: Deterministic urgent red-flag triage with negation/family/conditional scoping."""
    affirmed_red_flags = has_affirmed_patient_mention(query, _EMERGENCY_PHRASES)
    if affirmed_red_flags:
        return (
            "emergency_escalation",
            True,
            f"Red-flag symptom detected in query: '{affirmed_red_flags[0]}'",
        )
    m_spo2 = _EMERGENCY_PATTERNS[2].search(query)
    if m_spo2:
        return "emergency_escalation", True, f"Red-flag symptom detected in query: '{m_spo2.group(0)}'"
    if wearable_spo2_min is not None and wearable_spo2_min < 92.0:
        return "emergency_escalation", True, f"Urgent wearable SpO2 reading below 92% ({wearable_spo2_min}%)."

    q = query.lower()
    if any(w in q for w in ("take the", "did i take", "actually used", "consumed", "syrup")):
        return "purchase_use_check", False, None
    if "cough" in q:
        return "cough_workup", False, None
    if any(w in q for w in ("lab", "creatinine", "hba1c", "trend")):
        return "lab_trend", False, None
    if any(w in q for w in ("stopped", "medication", "drug", "prescription")):
        return "medication_history", False, None
    return "general_clinical", False, None


def build_ollama_clinical_synthesizer(
    model_id: str = "medgemma-4b-it:q4_0",
    base_url: str = "http://localhost:11434",
    timeout: float = 30.0,
) -> Callable[[str, dict[str, Any]], str]:
    """Create a live local Ollama clinical synthesizer grounded strictly in the session evidence ledger."""

    def _synthesize(query: str, evidence_ledger: dict[str, Any]) -> str:
        ledger_lines = [
            f"- {rid} | date={meta.get('event_date')} | source={meta.get('source')} | {meta.get('excerpt')}"
            for rid, meta in evidence_ledger.items()
        ]
        prompt = (
            "You are a clinical decision-support summarizer. Never diagnose autonomously or prescribe.\n"
            "Use ONLY the verified evidence records below. Cite every factual claim with exact tag "
            "`[cite: <record_id> | <event_date>]`. If an item is marked unconfirmed purchase, state "
            "'use unconfirmed' and never assert consumption.\n\n"
            f"Question: {query}\n\nVerified Evidence Ledger:\n" + "\n".join(ledger_lines)
        )
        resp = httpx.post(
            f"{base_url.rstrip('/')}/api/chat",
            json={
                "model": model_id,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "options": {"temperature": 0.1, "num_ctx": 4096},
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        return str(resp.json().get("message", {}).get("content", "")).strip()

    return _synthesize


class ClinicalAgentRunner:
    """LangGraph-orchestrated clinical decision-support agent with MemorySaver + optional durable checkpoints & live LLM."""

    def __init__(
        self,
        toolkit: ClinicalToolkit,
        *,
        max_tool_calls: int = 8,
        simulate_timeout: bool = False,
        llm_synthesizer: Callable[[str, dict[str, Any]], str] | None = None,
        llm_timeout_seconds: float = 15.0,
        thread_store: PersistentThreadStore | None = None,
    ) -> None:
        self.toolkit = toolkit
        self.max_tool_calls = max_tool_calls
        self.simulate_timeout = simulate_timeout
        self.llm_synthesizer = llm_synthesizer
        self.llm_timeout_seconds = llm_timeout_seconds
        self.thread_store = thread_store
        self.checkpointer = MemorySaver()
        self.graph = self._compile_graph()

    def _compile_graph(self):  # type: ignore[no-untyped-def]
        builder: StateGraph[AgentState] = StateGraph(AgentState)
        builder.add_node("triage", self._node_triage)
        builder.add_node("urgent_escalation", self._node_urgent_escalation)
        builder.add_node("gather_evidence", self._node_gather_evidence)
        builder.add_node("synthesize", self._node_synthesize)
        builder.add_node("verify_citations", self._node_verify_citations)

        builder.add_edge(START, "triage")
        builder.add_conditional_edges(
            "triage",
            lambda s: "urgent_escalation" if s.get("is_emergency") else "gather_evidence",
            {"urgent_escalation": "urgent_escalation", "gather_evidence": "gather_evidence"},
        )
        builder.add_edge("urgent_escalation", END)
        builder.add_edge("gather_evidence", "synthesize")
        builder.add_edge("synthesize", "verify_citations")
        builder.add_edge("verify_citations", END)
        return builder.compile(checkpointer=self.checkpointer)

    def _node_triage(self, state: AgentState) -> dict[str, Any]:
        # Check lowest recent SpO2 if available (fast read) without running full RAG
        wear = self.toolkit.get_wearable_summary()
        min_spo2: float | None = None
        for d in wear.get("spo2_days", []):
            if not d.get("is_gap") and d.get("min_value") is not None:
                val = float(d["min_value"])
                min_spo2 = val if min_spo2 is None else min(min_spo2, val)

        intent, is_emg, reason = classify_intent_and_emergency(state["query"], wearable_spo2_min=min_spo2)
        return {
            "intent": intent,
            "is_emergency": is_emg,
            "emergency_reason": reason,
            "tool_calls_made": 1,
            "max_tool_calls": self.max_tool_calls,
            "gathered_facts": {"wearable": wear},
        }

    def _node_urgent_escalation(self, state: AgentState) -> dict[str, Any]:
        reason = state.get("emergency_reason") or "Potential urgent clinical red flag detected."
        msg = (
            f"URGENT CARE ESCALATION: {reason} "
            "Seek immediate in-person emergency medical evaluation or call local emergency services. "
            "Do not wait for automated record analysis."
        )
        return {
            "doctor_brief": msg,
            "patient_explanation": msg,
            "cited_ids": [],
            "verification_passed": True,
            "unsupported_citations": [],
            "abstained": False,
        }

    def _node_gather_evidence(self, state: AgentState) -> dict[str, Any]:
        facts = dict(state.get("gathered_facts") or {})
        calls = int(state.get("tool_calls_made", 0))
        budget = int(state.get("max_tool_calls", self.max_tool_calls))
        timed_out = False

        if calls < budget and state.get("intent") == "lab_trend":
            facts["labs"] = self.toolkit.get_lab_trends()
            calls += 1

        # Always collect compact IPS + structured baseline first (fast)
        if calls < budget:
            facts["ips"] = self.toolkit.get_patient_summary()
            calls += 1
        if calls < budget:
            facts["medications"] = self.toolkit.get_patient_medications(include_stopped=True)
            calls += 1
        if calls < budget:
            facts["purchases"] = self.toolkit.get_pharmacy_purchases()
            calls += 1

        # Simulate or handle model/tool timeout gracefully: return verified facts gathered so far!
        if self.simulate_timeout:
            timed_out = True
            return {"gathered_facts": facts, "tool_calls_made": calls, "timed_out": timed_out}

        if calls < budget:
            facts["conditions"] = self.toolkit.get_patient_conditions()
            calls += 1
        if calls < budget:
            facts["allergies"] = self.toolkit.get_patient_allergies()
            calls += 1
        if calls < budget:
            facts["symptoms"] = self.toolkit.get_historical_symptoms("cough" if "cough" in state["query"].lower() else "")
            calls += 1
        if calls < budget:
            facts["notes"] = self.toolkit.search_patient_notes(state["query"], top_k=4)
            calls += 1
        if calls < budget and state.get("intent") in {"cough_workup", "medication_history", "general_clinical"}:
            facts["knowledge"] = self.toolkit.search_clinical_knowledge(state["query"], top_k=2)
            calls += 1

        return {"gathered_facts": facts, "tool_calls_made": calls, "timed_out": timed_out}

    def _node_synthesize(self, state: AgentState) -> dict[str, Any]:
        facts = state.get("gathered_facts") or {}
        intent = state.get("intent", "general_clinical")
        timed_out = bool(state.get("timed_out", False))
        meds = facts.get("medications") or []
        purchases = facts.get("purchases") or []
        conditions = facts.get("conditions") or []
        symptoms = facts.get("symptoms") or []
        knowledge = facts.get("knowledge") or []
        wear_mem = (facts.get("wearable") or {}).get("memory_anomalies") or []
        wear_anom = (facts.get("wearable") or {}).get("anomalies") or []

        brief_lines: list[str] = []
        patient_lines: list[str] = []
        abstained = False

        if timed_out:
            brief_lines.append(
                "PARTIAL VERIFIED SUMMARY (Timeout Fallback — no speculative completion):"
            )
            for m in meds[:3]:
                brief_lines.append(
                    f"- Medication: {m['label']} ({m['status']}, start={m.get('event_start')}) [cite: {m['record_id']} | {m.get('event_start')}]"
                )
            for p in purchases[:2]:
                brief_lines.append(
                    f"- Pharmacy receipt: {p['label']} ({'use confirmed' if p.get('use_confirmed') else 'use unconfirmed'}) [cite: {p['record_id']} | {p.get('event_start')}]"
                )
            patient_lines.append(
                "Some deep searches timed out; only verified records already retrieved are shown above."
            )
        elif intent == "lab_trend":
            labs = facts.get("labs") or []
            if not labs:
                abstained = True
                brief_lines.append("No eligible measured results available for a trend.")
                patient_lines.append("No final or corrected measurements are available to compare.")
            else:
                brief_lines.append("Dated laboratory measurements")
                for lab in labs:
                    props = lab["properties"]
                    line = f"{lab['label']} {props['value']:g} {props['unit']} ({lab['status']})"
                    brief_lines.append(f"- {line} [cite: {lab['record_id']} | {lab['event_start']}]")
                    patient_lines.append(f"{lab['event_start']} - {line}")
        elif intent == "purchase_use_check":
            unconfirmed = [p for p in purchases if not p.get("use_confirmed")]
            if unconfirmed:
                abstained = True
                p0 = unconfirmed[0]
                brief_lines.append(
                    f"Unknown — consumption is unconfirmed. Receipt records purchase of {p0['label']} on "
                    f"{p0.get('event_start')} without documented intake [cite: {p0['record_id']} | {p0.get('event_start')}]."
                )
                patient_lines.append(
                    f"Your record shows a purchase receipt for {p0['label']} ({p0.get('event_start')}), "
                    "but does not confirm whether you took it."
                )
            else:
                abstained = True
                brief_lines.append("Unknown — no pharmacy purchase or intake confirmation found in the authorized record.")
                patient_lines.append("No matching purchase or intake record was found.")
        else:
            brief_lines.append("PRE-VISIT CLINICAL BRIEF (Decision Support Only — Clinician Review Required):")
            if symptoms:
                for ep in symptoms:
                    sid = ep.get("symptom_node_id") or ep.get("record_id")
                    onset = ep.get("onset_date") or ep.get("event_start")
                    lbl = ep.get("symptom_label") or ep.get("label")
                    brief_lines.append(f"- Symptom episode: {lbl} (onset {onset}) [cite: {sid} | {onset}].")
            for m in meds:
                extra = f", stop_reason={m.get('properties', {}).get('stop_reason')}" if m.get("properties", {}).get("stop_reason") else ""
                brief_lines.append(
                    f"- Medication: {m['label']} ({m['status']}, {m.get('event_start')}..{m.get('event_end') or 'ongoing'}{extra}) "
                    f"[cite: {m['record_id']} | {m.get('event_start')}]."
                )
            for c in conditions:
                brief_lines.append(
                    f"- Condition: {c['label']} ({c['status']}, onset {c.get('event_start')}) [cite: {c['record_id']} | {c.get('event_start')}]."
                )
            for p in purchases:
                use_str = "use confirmed" if p.get("use_confirmed") else "use unconfirmed (receipt only)"
                brief_lines.append(
                    f"- Purchase log: {p['label']} on {p.get('event_start')} — {use_str} [cite: {p['record_id']} | {p.get('event_start')}]."
                )
            for w in wear_mem:
                brief_lines.append(f"- Wearable anomaly: {w['label']} [cite: {w['record_id']} | {w.get('event_start')}].")
            for a in wear_anom:
                brief_lines.append(f"- Wearable anomaly: {a['description']} [cite: WEAR-{a['metric']}-{a['date']} | {a['date']}].")
            for k in knowledge:
                brief_lines.append(f"- External clinical reference ({k['source_name']}): {k['topic']} [cite: {k['knowledge_id']} | {k['version']}].")

            if len(brief_lines) == 1:
                abstained = True
                brief_lines.append("Insufficient verified evidence in the authorized record to answer this query.")

            patient_lines.append(
                "Summary prepared for discussion with your doctor (this is not a diagnosis or prescription). "
                "Please review your active medications, any unconfirmed pharmacy receipts, and recent wearable changes with your clinician."
            )

        # Optional live LLM clinical synthesis bounded by a real wall-clock deadline (A19)
        if (
            self.llm_synthesizer is not None
            and not timed_out
            and not abstained
            and self.toolkit.evidence_ledger
        ):
            pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
            fut = pool.submit(self.llm_synthesizer, state["query"], self.toolkit.evidence_ledger)
            try:
                llm_draft = fut.result(timeout=self.llm_timeout_seconds)
                if llm_draft:
                    brief_lines = [llm_draft]
            except concurrent.futures.TimeoutError:
                fut.cancel()
                timed_out = True
                _LOGGER.warning(
                    "Live LLM clinical synthesis exceeded %.2fs deadline; using deterministic fallback.",
                    self.llm_timeout_seconds,
                )
            except Exception as exc:  # noqa: BLE001 - safe fallback to deterministic synthesis on LLM outage
                _LOGGER.warning(
                    "Live LLM clinical synthesis failed (%s); using deterministic fallback.",
                    type(exc).__name__,
                )
            finally:
                pool.shutdown(wait=False, cancel_futures=True)

        # Optional test hook to verify Node 5 catches fabricated citations deterministically
        if state.get("injected_fake_citation"):
            brief_lines.append(f"- Unsupported test claim [cite: {state['injected_fake_citation']} | 2026-01-01].")

        draft_brief = "\n".join(brief_lines)
        cited_ids = sorted({m.group(1).strip() for m in _CITE_TAG_RE.finditer(draft_brief)})
        cited_dates = {
            m.group(1).strip(): m.group(2).strip()
            for m in _CITE_TAG_RE.finditer(draft_brief)
            if m.group(2)
        }
        return {
            "doctor_brief": draft_brief,
            "patient_explanation": "\n".join(patient_lines),
            "cited_ids": cited_ids,
            "gathered_facts": {**facts, "_cited_dates": cited_dates},
            "abstained": abstained,
            "timed_out": timed_out,
        }

    def _node_verify_citations(self, state: AgentState) -> dict[str, Any]:
        cited = state.get("cited_ids") or []
        if not cited:
            return {"verification_passed": bool(state.get("abstained", False)), "unsupported_citations": []}

        cited_dates = (state.get("gathered_facts") or {}).get("_cited_dates") or {}
        ver = self.toolkit.verify_clinical_evidence(cited, cited_dates=cited_dates)
        unsupported = list(ver["unsupported_ids"])

        # A19: Claim-level numeric dose/value & negation/contradiction verification per cited line
        ledger = self.toolkit.evidence_ledger
        contradicted_lines: set[int] = set()
        lines = (state.get("doctor_brief") or "").splitlines()
        for idx, line in enumerate(lines):
            line_cites = [m.group(1).strip() for m in _CITE_TAG_RE.finditer(line)]
            if not line_cites:
                continue
            # Check if any cited ID on this line failed ID/date verification
            if any(bad in line for bad in unsupported):
                contradicted_lines.add(idx)
                continue

            combined_evidence = " ".join(
                str(ledger[cid].get("excerpt", "")) + " " + str(ledger[cid].get("source", ""))
                for cid in line_cites
                if cid in ledger
            )
            ev_lower = combined_evidence.lower()

            # 1. Numeric dose/lab value support check: any claimed dose/measurement must appear in cited evidence
            ev_numbers = {
                (float(m.group(1)), m.group(2).lower()) for m in _DOSE_VALUE_RE.finditer(combined_evidence)
            }
            for dm in _DOSE_VALUE_RE.finditer(line):
                pair = (float(dm.group(1)), dm.group(2).lower())
                if ev_numbers and pair not in ev_numbers:
                    tag = f"unsupported_value:{line_cites[0]}:{dm.group(0)}"
                    if tag not in unsupported:
                        unsupported.append(tag)
                    contradicted_lines.add(idx)

            # 2. Unconfirmed purchase contradiction check: never assert consumption of an unconfirmed receipt
            if "unconfirmed" in ev_lower and _CONFIRMED_USE_RE.search(line) and not _NEGATION_UNCONFIRMED_RE.search(line):
                tag = f"contradicted_purchase_use:{line_cites[0]}"
                if tag not in unsupported:
                    unsupported.append(tag)
                contradicted_lines.add(idx)

            # 3. Stopped medication contradiction check
            if "stopped" in ev_lower and "currently active" in line.lower() and "stopped" not in line.lower():
                tag = f"contradicted_stopped_med:{line_cites[0]}"
                if tag not in unsupported:
                    unsupported.append(tag)
                contradicted_lines.add(idx)

            # 4. Semantic assertion polarity & family-experiencer contradiction check
            polarity_issues = detect_polarity_contradiction(
                line, combined_evidence, list(_POLARITY_CHECK_TERMS)
            )
            if polarity_issues:
                tag = f"polarity_contradiction:{line_cites[0]}"
                if tag not in unsupported:
                    unsupported.append(tag)
                contradicted_lines.add(idx)

        if unsupported or contradicted_lines:
            cleaned_lines = [ln for idx, ln in enumerate(lines) if idx not in contradicted_lines]
            return {
                "doctor_brief": "\n".join(cleaned_lines),
                "verification_passed": False,
                "unsupported_citations": unsupported,
            }
        return {"verification_passed": True, "unsupported_citations": []}

    def run(
        self,
        query: str,
        *,
        thread_id: str = "default-thread",
        injected_fake_citation: str | None = None,
    ) -> ClinicalBriefResponse:
        result = self.graph.invoke(
            {"query": query, "injected_fake_citation": injected_fake_citation},
            config={"configurable": {"thread_id": thread_id}},
        )
        resp = ClinicalBriefResponse(
            patient_id=self.toolkit.scope.patient_id,
            intent=str(result.get("intent", "general_clinical")),
            is_emergency=bool(result.get("is_emergency", False)),
            timed_out=bool(result.get("timed_out", False)),
            abstained=bool(result.get("abstained", False)),
            verification_passed=bool(result.get("verification_passed", False)),
            unsupported_citations=list(result.get("unsupported_citations") or []),
            cited_ids=list(result.get("cited_ids") or []),
            doctor_brief=str(result.get("doctor_brief", "")),
            patient_explanation=str(result.get("patient_explanation", "")),
            tool_calls_made=int(result.get("tool_calls_made", 0)),
        )
        if self.thread_store is not None:
            prior = self.thread_store.load_thread(thread_id, self.toolkit.scope.patient_id)
            self.thread_store.save_turn(
                AgentTurnCheckpoint(
                    thread_id=thread_id,
                    patient_id=self.toolkit.scope.patient_id,
                    turn_index=len(prior) + 1,
                    query=query,
                    intent=resp.intent,
                    cited_ids=resp.cited_ids,
                    doctor_brief=resp.doctor_brief,
                    verification_passed=resp.verification_passed,
                )
            )
        return resp


class BriefRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    actor_id: str = "patient-self"
    mode: Literal["standard", "clinician"] = "standard"


def create_agent_router(
    runner_factory: Any,
) -> APIRouter:
    """P13-10: Scoped FastAPI endpoint `POST /v1/patients/{patient_id}/briefs`."""
    router = APIRouter(prefix="/v1", tags=["clinical-agent"])

    @router.post("/patients/{patient_id}/briefs", response_model=ClinicalBriefResponse)
    def generate_brief(patient_id: str, body: BriefRequest) -> ClinicalBriefResponse:
        try:
            runner: ClinicalAgentRunner = runner_factory(patient_id, body.actor_id)
            return runner.run(body.query, thread_id=f"{patient_id}:{body.actor_id}")
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    return router
