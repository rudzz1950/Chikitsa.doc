"""Authenticated, read-only Clinical Model Context Protocol (MCP) JSON-RPC 2.0 server.

Every tool call executes strictly inside a server-bound `ClinicalToolkit` scoped to the
authenticated patient session (`FORCE RLS` + live scope verification); `patient_id` is never
accepted as a tool argument from external clients.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from medai.p07_medicine.resolver import VersionedProductCatalog
from medai.p11_memory.analytics import build_pre_visit_prep
from medai.p13_agent.tools import ClinicalToolkit

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "chikitsa-doc-clinical-mcp", "version": "0.2.0"}


class McpJsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: str | int | None = None
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


class ClinicalMcpServer:
    """Stateless per-request MCP dispatcher bound to an already-authorized ClinicalToolkit."""

    def __init__(self, toolkit: ClinicalToolkit, catalog: VersionedProductCatalog | None = None) -> None:
        self.toolkit = toolkit
        self.catalog = catalog or toolkit.catalog

    def list_tools(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "get_patient_summary",
                "description": "Retrieve the patient's versioned International Patient Summary (IPS).",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "get_patient_medications",
                "description": "Retrieve confirmed active and stopped medications with stop reasons.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"include_stopped": {"type": "boolean", "default": True}},
                    "additionalProperties": False,
                },
            },
            {
                "name": "get_pharmacy_purchases",
                "description": "Retrieve unconfirmed pharmacy receipts separately from confirmed intake.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "get_lab_trends",
                "description": "Retrieve dated numeric lab observations (excluding preliminary/error results).",
                "inputSchema": {
                    "type": "object",
                    "properties": {"test_name": {"type": "string", "default": ""}},
                    "additionalProperties": False,
                },
            },
            {
                "name": "compute_clinical_scores",
                "description": "Compute deterministic clinical scores (CKD-EPI 2021 eGFR, HbA1c eAG) from verified records.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "get_clinical_trajectory_alerts",
                "description": "Detect KDIGO AKI, rapid CKD progression, and glycemic deterioration trends.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "get_pre_visit_prep",
                "description": "Generate an evidence-cited pre-visit consultation preparation brief.",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "search_patient_notes",
                "description": "Run Hybrid Medical RAG + Personalized PageRank KG search over authorized patient records.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "top_k": {"type": "integer", "minimum": 1, "maximum": 15, "default": 5},
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
            },
            {
                "name": "get_medicine_formulation",
                "description": "Resolve an Indian brand or generic product name to INN/RxCUI/ATC ingredients.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"brand_or_product": {"type": "string"}},
                    "required": ["brand_or_product"],
                    "additionalProperties": False,
                },
            },
        ]

    def _dispatch_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if "patient_id" in arguments:
            raise PermissionError("patient_id cannot be supplied by MCP clients; scope is server-bound")
        if name == "get_patient_summary":
            return self.toolkit.get_patient_summary()
        if name == "get_patient_medications":
            return self.toolkit.get_patient_medications(
                include_stopped=bool(arguments.get("include_stopped", True))
            )
        if name == "get_pharmacy_purchases":
            return self.toolkit.get_pharmacy_purchases()
        if name == "get_lab_trends":
            return self.toolkit.get_lab_trends(test_name=str(arguments.get("test_name", "")))
        if name == "compute_clinical_scores":
            return self.toolkit.compute_clinical_scores()
        if name == "get_clinical_trajectory_alerts":
            return self.toolkit.get_clinical_trajectory_alerts()
        if name == "get_pre_visit_prep":
            pid = self.toolkit._authorize()
            return build_pre_visit_prep(self.toolkit.memory, self.catalog, pid).model_dump(mode="json")
        if name == "search_patient_notes":
            query_str = str(arguments.get("query") or "").strip()
            if not query_str:
                raise ValueError("query is required")
            top_k = max(1, min(15, int(arguments.get("top_k", 5))))
            return self.toolkit.search_patient_notes(query_str, top_k=top_k)
        if name == "get_medicine_formulation":
            brand = str(arguments.get("brand_or_product") or "").strip()
            if not brand:
                raise ValueError("brand_or_product is required")
            return self.toolkit.get_medicine_formulation(brand)
        raise KeyError(f"Unknown MCP tool: {name}")

    def handle_request(self, req: McpJsonRpcRequest) -> dict[str, Any]:
        if req.method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            }
        if req.method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req.id,
                "result": {"tools": self.list_tools()},
            }
        if req.method == "tools/call":
            tool_name = str(req.params.get("name") or "")
            args = req.params.get("arguments") or {}
            if not isinstance(args, dict):
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "error": {"code": -32602, "message": "arguments must be an object"},
                }
            try:
                data = self._dispatch_tool(tool_name, args)
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, default=str)}],
                        "structuredContent": data,
                        "isError": False,
                    },
                }
            except KeyError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "error": {"code": -32601, "message": str(exc)},
                }
            except PermissionError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "error": {"code": -32003, "message": str(exc)},
                }
            except ValueError as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req.id,
                    "error": {"code": -32602, "message": str(exc)},
                }
        return {
            "jsonrpc": "2.0",
            "id": req.id,
            "error": {"code": -32601, "message": f"Method not found: {req.method}"},
        }
