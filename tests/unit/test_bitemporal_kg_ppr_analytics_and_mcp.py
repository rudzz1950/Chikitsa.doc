"""Tests for bi-temporal KG, Personalized PageRank multi-hop retrieval, clinical deterioration
analytics, pre-visit prep, 2-column lab PDF parsing, and authenticated Clinical MCP server."""

from __future__ import annotations

import io
import os

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from backend.db import database, migrate
from backend.extract import extract
from backend.main import create_app
from medai.mcp_server import ClinicalMcpServer, McpJsonRpcRequest
from medai.p07_medicine.resolver import VersionedProductCatalog
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.analytics import analyze_clinical_trajectories, build_pre_visit_prep
from medai.p11_memory.graph import GraphEdge
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope


def _build_rich_patient_memory() -> tuple[ContextualMemoryManager, HybridMedicalRAG]:
    rag = HybridMedicalRAG()
    mem = ContextualMemoryManager(rag=rag)
    pid = "PAT-INTEL-1"
    mem.set_demographics(pid, {"name": "Aarav Mehta", "birthDate": "1972-04-10", "gender": "male"})
    items = [
        ClinicalRecordStoreItem(
            record_id="cond-t2dm",
            patient_id=pid,
            record_type="Condition",
            label="Type 2 Diabetes Mellitus",
            status="active",
            event_start="2020-01-10",
            properties={"icd10": "E11.9", "recorded_at": "2020-01-12"},
        ),
        ClinicalRecordStoreItem(
            record_id="med-envas-2022",
            patient_id=pid,
            record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)",
            status="stopped",
            event_start="2022-01-10",
            event_end="2022-04-05",
            properties={
                "stop_reason": "Persistent ACE-inhibitor dry cough",
                "ingredients": ["Enalapril"],
                "recorded_at": "2022-04-06",
            },
        ),
        ClinicalRecordStoreItem(
            record_id="sym-cough-2022",
            patient_id=pid,
            record_type="Symptom",
            label="Persistent dry cough",
            status="resolved",
            event_start="2022-03-15",
            event_end="2022-04-12",
            properties={"recorded_at": "2022-03-16"},
        ),
        ClinicalRecordStoreItem(
            record_id="med-envas-2026",
            patient_id=pid,
            record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)",
            status="active",
            event_start="2026-01-12",
            properties={"ingredients": ["Enalapril"], "recorded_at": "2026-01-13"},
        ),
        ClinicalRecordStoreItem(
            record_id="pur-syrup-2026",
            patient_id=pid,
            record_type="Purchase",
            label="Example Cough Syrup 100 mL",
            status="unconfirmed",
            event_start="2026-03-04",
            properties={"use_confirmed": False, "recorded_at": "2026-03-05"},
        ),
        ClinicalRecordStoreItem(
            record_id="lab-creat-1",
            patient_id=pid,
            record_type="LabObservation",
            label="Serum Creatinine",
            status="final",
            event_start="2026-03-10",
            properties={"value": 1.0, "unit": "mg/dL"},
        ),
        ClinicalRecordStoreItem(
            record_id="lab-creat-2",
            patient_id=pid,
            record_type="LabObservation",
            label="Serum Creatinine",
            status="final",
            event_start="2026-03-11",
            properties={"value": 1.6, "unit": "mg/dL"},
        ),
        ClinicalRecordStoreItem(
            record_id="lab-egfr-1",
            patient_id=pid,
            record_type="LabObservation",
            label="eGFR",
            status="final",
            event_start="2025-03-01",
            properties={"value": 72.0, "unit": "mL/min/1.73m2"},
        ),
        ClinicalRecordStoreItem(
            record_id="lab-egfr-2",
            patient_id=pid,
            record_type="LabObservation",
            label="eGFR",
            status="final",
            event_start="2026-03-01",
            properties={"value": 58.0, "unit": "mL/min/1.73m2"},
        ),
        ClinicalRecordStoreItem(
            record_id="lab-hba1c-1",
            patient_id=pid,
            record_type="LabObservation",
            label="HbA1c",
            status="final",
            event_start="2025-09-01",
            properties={"value": 7.1, "unit": "%"},
        ),
        ClinicalRecordStoreItem(
            record_id="lab-hba1c-2",
            patient_id=pid,
            record_type="LabObservation",
            label="HbA1c",
            status="final",
            event_start="2026-03-01",
            properties={"value": 8.2, "unit": "%"},
        ),
    ]
    for it in items:
        mem.upsert_record(it, rebuild=False)
    mem.rebuild_patient_memory(pid)
    return mem, rag


def test_bitemporal_kg_and_personalized_pagerank_hybrid_rag() -> None:
    mem, rag = _build_rich_patient_memory()
    pid = "PAT-INTEL-1"

    # Add a bi-temporal edge valid in 2022 only
    mem.kg.add_edge(
        GraphEdge(
            patient_id=pid,
            source_node_id="med-envas-2022",
            target_node_id="sym-cough-2022",
            relation="STOPPED_DUE_TO",
            event_time="2022-04-05",
            valid_from="2022-03-15",
            valid_until="2022-04-12",
            recorded_at="2022-04-06",
            source_ref_id="med-envas-2022",
        )
    )

    # Bi-temporal query as of 2022-03-20 (before 2026 records existed)
    snap_2022 = mem.kg.query_bitemporal(pid, "2022-03-20", knowledge_date="2022-05-01")
    node_ids_2022 = {n["node_id"] for n in snap_2022["active_nodes"]}
    assert "med-envas-2022" in node_ids_2022
    assert "med-envas-2026" not in node_ids_2022
    assert any(e["relation"] == "STOPPED_DUE_TO" for e in snap_2022["valid_edges"])

    # Personalized PageRank associative multi-hop retrieval:
    # Querying "Enalapril" reaches both 2022 & 2026 Envas nodes AND multi-hop symptom "sym-cough-2022"!
    ppr_hits = mem.kg.personalized_pagerank_retrieve(pid, "Enalapril", top_k=6)
    ppr_ids = [h.node_id for h in ppr_hits]
    assert "med-envas-2022" in ppr_ids
    assert "sym-cough-2022" in ppr_ids

    # HybridMedicalRAG fuses PPR as 3rd RRF channel (graph_rank populated)
    flt = VectorSearchFilter(patient_id=pid, authorized_patient_ids={pid})
    ranked = rag.retrieve_chunks("Enalapril", flt, mode="hybrid_rrf", top_k=6)
    assert any(r.graph_rank is not None for r in ranked)


def test_deterioration_analytics_and_pre_visit_prep() -> None:
    mem, _ = _build_rich_patient_memory()
    pid = "PAT-INTEL-1"

    analytics = analyze_clinical_trajectories(mem, pid)
    categories = {a.category for a in analytics.trajectory_alerts}
    assert "renal_aki" in categories
    assert "ckd_progression" in categories
    assert "glycemic_worsening" in categories
    calc_ids = {s.calculator_id for s in analytics.derived_scores if s.value is not None}
    assert {"egfr_ckd_epi_2021", "eag_from_hba1c"}.issubset(calc_ids)

    prep = build_pre_visit_prep(mem, VersionedProductCatalog(), pid)
    assert prep.generated_for_discussion_only is True
    assert len(prep.suggested_questions_for_doctor) >= 3
    assert len(prep.unconfirmed_purchases_to_clarify) == 1


def test_two_column_lab_pdf_extracts_without_cross_column_scrambling() -> None:
    buf = io.BytesIO()
    pdf = Canvas(buf, pagesize=(612, 300))
    pdf.setFont("Helvetica", 11)
    pdf.drawString(30, 260, "Collected: 16-03-2026")
    # Left column (x=30..250)
    pdf.drawString(30, 220, "Hemoglobin 13.5 g/dL")
    pdf.drawString(30, 195, "Serum Creatinine 1.2 mg/dL")
    pdf.drawString(30, 170, "Fasting Glucose 132 mg/dL")
    # Right column (x=340..560) at IDENTICAL y coordinates!
    pdf.drawString(340, 220, "Serum Potassium 4.5 mEq/L")
    pdf.drawString(340, 195, "Serum TSH 3.2 uIU/mL")
    pdf.drawString(340, 170, "LDL Cholesterol 112 mg/dL")
    pdf.save()

    cands = extract(buf.getvalue(), "application/pdf")
    obs = {c["fields"]["name"]: (c["fields"]["value"], c["fields"]["unit"]) for c in cands if c["kind"] == "Observation"}
    assert obs["Hemoglobin"] == (13.5, "g/dL")
    assert obs["Serum Creatinine"] == (1.2, "mg/dL")
    assert obs["Serum Potassium"] == (4.5, "mEq/L")
    assert obs["Serum TSH"] == (3.2, "uIU/mL")
    assert obs["LDL Cholesterol"] == (112.0, "mg/dL")


def test_authenticated_clinical_mcp_server_protocol_and_scope_guard() -> None:
    mem, rag = _build_rich_patient_memory()
    pid = "PAT-INTEL-1"
    tk = ClinicalToolkit(
        ServerBoundScope(patient_id=pid, authorized_patient_ids={pid}),
        memory=mem,
        rag=rag,
    )
    server = ClinicalMcpServer(tk)

    init_resp = server.handle_request(McpJsonRpcRequest(id=1, method="initialize"))
    assert init_resp["result"]["serverInfo"]["name"] == "chikitsa-doc-clinical-mcp"

    list_resp = server.handle_request(McpJsonRpcRequest(id=2, method="tools/list"))
    tools = list_resp["result"]["tools"]
    assert len(tools) >= 8
    # Zero patient_id allowed in any MCP tool schema!
    for t in tools:
        assert "patient_id" not in t["inputSchema"].get("properties", {})

    # Client attempting to smuggle patient_id is rejected (-32003)
    bad = server.handle_request(
        McpJsonRpcRequest(
            id=3,
            method="tools/call",
            params={"name": "get_patient_summary", "arguments": {"patient_id": "OTHER"}},
        )
    )
    assert bad["error"]["code"] == -32003

    # Valid tool calls return structured JSON content
    scores = server.handle_request(
        McpJsonRpcRequest(id=4, method="tools/call", params={"name": "compute_clinical_scores", "arguments": {}})
    )
    assert scores["result"]["isError"] is False
    assert len(scores["result"]["structuredContent"]["derived_scores"]) >= 2

    alerts = server.handle_request(
        McpJsonRpcRequest(id=5, method="tools/call", params={"name": "get_clinical_trajectory_alerts", "arguments": {}})
    )
    assert any(a["category"] == "renal_aki" for a in alerts["result"]["structuredContent"])


@pytest.mark.skipif(
    not (os.getenv("TEST_MEDAI_ADMIN_URL") and os.getenv("TEST_MEDAI_API_URL")),
    reason="Dedicated Postgres URLs required",
)
def test_live_postgres_calculators_analytics_previsit_mcp_and_auto_egfr() -> None:
    admin_db = database(os.environ["TEST_MEDAI_ADMIN_URL"])
    with admin_db.begin() as c:
        migrate(c)
    try:
        with TestClient(create_app(os.environ["TEST_MEDAI_API_URL"])) as client:
            reg = client.post("/v1/register", json={"name": "Live Intel Patient", "phone": "+919800009001"}).json()
            other = client.post("/v1/register", json={"name": "Other User", "phone": "+919800009002"}).json()
            pid = reg["patient_id"]
            h = {"Authorization": f"Bearer {reg['access_token']}"}
            h_other = {"Authorization": f"Bearer {other['access_token']}"}

            # Store demographics (66yo male -> CKD-EPI 2021 auto-computes eGFR < 30 for Cr=2.6!)
            assert (
                client.put(
                    f"/v1/patients/{pid}/details",
                    headers=h,
                    json={
                        "birth_date": "1960-01-10",
                        "emergency_contact": "Family +919800009009",
                        "address": "Bengaluru",
                    },
                ).status_code
                == 200
            )
            # Import Creatinine=2.6 mg/dL (NO explicit eGFR record) + Metformin active med
            assert (
                client.post(
                    "/v1/imports/consent",
                    headers=h,
                    json={"issuer": "lab-ckd", "category": "hospital", "active": True},
                ).status_code
                == 200
            )
            assert (
                client.post(
                    "/v1/imports",
                    headers=h,
                    json={
                        "issuer": "lab-ckd",
                        "category": "hospital",
                        "resources": [
                            {
                                "resourceType": "Observation",
                                "id": "cr-1",
                                "status": "final",
                                "code": {"text": "Serum Creatinine"},
                                "subject": {"reference": f"Patient/{pid}"},
                                "effectiveDateTime": "2026-03-01",
                                "valueQuantity": {"value": 1.1, "unit": "mg/dL"},
                            },
                            {
                                "resourceType": "Observation",
                                "id": "cr-2",
                                "status": "final",
                                "code": {"text": "Serum Creatinine"},
                                "subject": {"reference": f"Patient/{pid}"},
                                "effectiveDateTime": "2026-03-02",
                                "valueQuantity": {"value": 2.6, "unit": "mg/dL"},
                            },
                        ],
                    },
                ).status_code
                == 200
            )

            # 1. /analytics detects KDIGO AKI rise
            ana = client.get(f"/v1/patients/{pid}/analytics", headers=h)
            assert ana.status_code == 200
            assert any(a["category"] == "renal_aki" for a in ana.json()["trajectory_alerts"])

            # 2. /calculators computes CKD-EPI 2021 eGFR < 30 when sex provided
            calc = client.post(f"/v1/patients/{pid}/calculators", headers=h, json={"sex": "male"})
            assert calc.status_code == 200
            egfr_res = next(c for c in calc.json()["calculators"] if c["calculator_id"] == "egfr_ckd_epi_2021")
            assert egfr_res["value"] is not None and egfr_res["value"] < 30.0

            # 3. /pre-visit-prep generates evidence-cited doctor questions
            prep = client.get(f"/v1/patients/{pid}/pre-visit-prep", headers=h)
            assert prep.status_code == 200
            assert len(prep.json()["suggested_questions_for_doctor"]) >= 1

            # 4. /mcp serves authenticated JSON-RPC 2.0 & enforces cross-patient RLS isolation
            mcp_ok = client.post(
                f"/v1/patients/{pid}/mcp",
                headers=h,
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_clinical_trajectory_alerts", "arguments": {}}},
            )
            assert mcp_ok.status_code == 200
            assert any(a["category"] == "renal_aki" for a in mcp_ok.json()["result"]["structuredContent"])
            assert client.post(f"/v1/patients/{pid}/mcp", headers=h_other, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}).status_code == 404
    finally:
        admin_db.dispose()
