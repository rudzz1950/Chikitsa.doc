"""P11-04 to P11-08: Dated Temporal Knowledge Graph (NetworkX), Point-in-Time & Recurring Pattern Queries."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Literal

import networkx as nx
from pydantic import BaseModel, Field

NodeType = Literal[
    "Encounter",
    "Condition",
    "Medication",
    "ActiveIngredient",
    "Symptom",
    "LabObservation",
    "WearableAnomaly",
    "Purchase",
]


class GraphNode(BaseModel):
    node_id: str
    patient_id: str
    node_type: NodeType
    label: str
    fhir_ref: str | None = None
    event_start: str | None = None  # YYYY-MM-DD
    event_end: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphEdge(BaseModel):
    patient_id: str
    source_node_id: str
    target_node_id: str
    relation: str
    event_time: str | None = None
    valid_from: str | None = None
    valid_until: str | None = None
    recorded_at: str | None = None
    superseded_by: str | None = None
    source_ref_id: str | None = None
    is_hypothesis: bool = False
    properties: dict[str, Any] = Field(default_factory=dict)


class GraphRetrievalHit(BaseModel):
    node_id: str
    fhir_ref: str | None = None
    node_type: NodeType
    label: str
    ppr_score: float
    hop_from_seed: int | None = None


class RecurringPatternEpisode(BaseModel):
    symptom_node_id: str
    symptom_label: str
    onset_date: str
    concurrent_medications: list[dict[str, Any]] = Field(default_factory=list)
    nearby_purchases: list[dict[str, Any]] = Field(default_factory=list)
    causation_asserted: Literal[False] = False  # Temporal association NEVER establishes undocumented causation
    hypothesis_note: str


class PointInTimeSnapshot(BaseModel):
    patient_id: str
    as_of_date: str
    active_conditions: list[GraphNode] = Field(default_factory=list)
    active_medications: list[GraphNode] = Field(default_factory=list)
    active_symptoms: list[GraphNode] = Field(default_factory=list)


class TemporalKnowledgeGraph:
    """Per-patient isolated temporal property graph backed by NetworkX MultiDiGraph."""

    def __init__(self) -> None:
        self._graphs: dict[str, nx.MultiDiGraph] = {}
        self._nodes: dict[tuple[str, str], GraphNode] = {}
        self._edges: dict[str, list[GraphEdge]] = defaultdict(list)

    def _g(self, patient_id: str) -> nx.MultiDiGraph:
        if patient_id not in self._graphs:
            self._graphs[patient_id] = nx.MultiDiGraph()
        return self._graphs[patient_id]

    def clear_patient(self, patient_id: str) -> None:
        self._graphs.pop(patient_id, None)
        for key in [k for k in self._nodes if k[0] == patient_id]:
            self._nodes.pop(key, None)
        self._edges.pop(patient_id, None)

    def add_node(self, node: GraphNode) -> None:
        g = self._g(node.patient_id)
        self._nodes[(node.patient_id, node.node_id)] = node
        g.add_node(node.node_id, **node.model_dump())

    def add_edge(self, edge: GraphEdge) -> None:
        g = self._g(edge.patient_id)
        if edge.source_node_id not in g or edge.target_node_id not in g:
            raise ValueError(
                f"Both endpoints ({edge.source_node_id}, {edge.target_node_id}) must exist for patient {edge.patient_id}"
            )
        self._edges[edge.patient_id].append(edge)
        g.add_edge(edge.source_node_id, edge.target_node_id, key=edge.relation, **edge.model_dump())

    def get_edges(self, patient_id: str) -> list[GraphEdge]:
        return list(self._edges.get(patient_id, []))

    def get_nodes(self, patient_id: str, node_type: NodeType | None = None) -> list[GraphNode]:
        out = [n for (pid, _), n in self._nodes.items() if pid == patient_id]
        if node_type:
            out = [n for n in out if n.node_type == node_type]
        return sorted(out, key=lambda n: n.event_start or "")

    def build_temporal_hypothesis_links(self, patient_id: str) -> list[GraphEdge]:
        """Link medications active before/during a symptom onset via explicit hypothesis edges (never causation)."""
        meds = self.get_nodes(patient_id, "Medication")
        symptoms = self.get_nodes(patient_id, "Symptom")
        purchases = self.get_nodes(patient_id, "Purchase")
        added: list[GraphEdge] = []

        for sym in symptoms:
            if not sym.event_start:
                continue
            sym_d = date.fromisoformat(sym.event_start[:10])
            for med in meds:
                if not med.event_start:
                    continue
                m_start = date.fromisoformat(med.event_start[:10])
                m_end = date.fromisoformat(med.event_end[:10]) if med.event_end else None
                # Active at symptom onset or stopped within 30 days after onset
                if m_start <= sym_d and (m_end is None or m_end >= sym_d):
                    edge = GraphEdge(
                        patient_id=patient_id,
                        source_node_id=med.node_id,
                        target_node_id=sym.node_id,
                        relation="TEMPORAL_ASSOCIATION_HYPOTHESIS",
                        event_time=sym.event_start,
                        source_ref_id=med.fhir_ref,
                        is_hypothesis=True,
                        properties={
                            "days_from_med_start_to_symptom": (sym_d - m_start).days,
                            "causation_asserted": False,
                        },
                    )
                    self.add_edge(edge)
                    added.append(edge)

            for pur in purchases:
                if not pur.event_start:
                    continue
                p_d = date.fromisoformat(pur.event_start[:10])
                if abs((p_d - sym_d).days) <= 45:
                    edge = GraphEdge(
                        patient_id=patient_id,
                        source_node_id=pur.node_id,
                        target_node_id=sym.node_id,
                        relation="PURCHASED_NEAR_SYMPTOM",
                        event_time=pur.event_start,
                        source_ref_id=pur.fhir_ref,
                        is_hypothesis=True,
                        properties={"use_confirmed": bool(pur.properties.get("use_confirmed", False))},
                    )
                    self.add_edge(edge)
                    added.append(edge)
        return added

    def query_state_at_date(self, patient_id: str, as_of_date: str) -> PointInTimeSnapshot:
        """P11-06: Point-in-time clinical state query (what was active on a specific historical date)."""
        target = date.fromisoformat(as_of_date[:10])

        def _active_on(n: GraphNode) -> bool:
            if not n.event_start:
                return False
            st = date.fromisoformat(n.event_start[:10])
            en = date.fromisoformat(n.event_end[:10]) if n.event_end else None
            return st <= target and (en is None or target <= en)

        return PointInTimeSnapshot(
            patient_id=patient_id,
            as_of_date=as_of_date,
            active_conditions=[n for n in self.get_nodes(patient_id, "Condition") if _active_on(n)],
            active_medications=[n for n in self.get_nodes(patient_id, "Medication") if _active_on(n)],
            active_symptoms=[n for n in self.get_nodes(patient_id, "Symptom") if _active_on(n)],
        )

    def find_recurring_symptom_patterns(
        self,
        patient_id: str,
        symptom_keyword: str,
    ) -> list[RecurringPatternEpisode]:
        """P11-07: Find recurring episodes (e.g. cough in 2022 & 2026) without asserting undocumented causation."""
        kw = symptom_keyword.lower()
        matching_syms = [
            n for n in self.get_nodes(patient_id, "Symptom") if kw in n.label.lower() and n.event_start
        ]
        episodes: list[RecurringPatternEpisode] = []

        for sym in sorted(matching_syms, key=lambda n: n.event_start or ""):
            assert sym.event_start is not None
            pit = self.query_state_at_date(patient_id, sym.event_start)
            sym_d = date.fromisoformat(sym.event_start[:10])

            nearby_purchases = []
            for pur in self.get_nodes(patient_id, "Purchase"):
                if pur.event_start and abs((date.fromisoformat(pur.event_start[:10]) - sym_d).days) <= 45:
                    nearby_purchases.append(
                        {
                            "purchase_id": pur.node_id,
                            "label": pur.label,
                            "purchased_date": pur.event_start,
                            "use_confirmed": bool(pur.properties.get("use_confirmed", False)),
                        }
                    )

            concurrent_meds = [
                {
                    "medication_id": m.node_id,
                    "label": m.label,
                    "start_date": m.event_start,
                    "end_date": m.event_end,
                    "stop_reason": m.properties.get("stop_reason"),
                }
                for m in pit.active_medications
            ]
            episodes.append(
                RecurringPatternEpisode(
                    symptom_node_id=sym.node_id,
                    symptom_label=sym.label,
                    onset_date=sym.event_start,
                    concurrent_medications=concurrent_meds,
                    nearby_purchases=nearby_purchases,
                    hypothesis_note=(
                        "Temporal overlap recorded for clinician review only; "
                        "association does not establish causation and unconfirmed receipts do not prove intake."
                    ),
                )
            )
        return episodes

    def multi_hop_neighborhood(self, patient_id: str, start_node_id: str, max_hops: int = 2) -> list[dict[str, Any]]:
        """P11-06: Multi-hop provenance-preserving traversal around a clinical event."""
        g = self._g(patient_id)
        if start_node_id not in g:
            return []
        undir = g.to_undirected()
        lengths = nx.single_source_shortest_path_length(undir, start_node_id, cutoff=max_hops)
        results: list[dict[str, Any]] = []
        for nid, dist in sorted(lengths.items(), key=lambda x: (x[1], x[0])):
            if nid == start_node_id:
                continue
            node = self._nodes.get((patient_id, nid))
            if node:
                results.append(
                    {
                        "hop_distance": dist,
                        "node_id": node.node_id,
                        "node_type": node.node_type,
                        "label": node.label,
                        "event_start": node.event_start,
                        "fhir_ref": node.fhir_ref,
                    }
                )
        return results

    def query_bitemporal(
        self,
        patient_id: str,
        event_date: str,
        *,
        knowledge_date: str | None = None,
    ) -> dict[str, Any]:
        """Bi-temporal clinical query: clinical state active on `event_date` as known by `knowledge_date`."""
        ev_d = date.fromisoformat(event_date[:10])
        kn_d = date.fromisoformat(knowledge_date[:10]) if knowledge_date else None

        active_nodes: list[GraphNode] = []
        for node in self.get_nodes(patient_id):
            rec_at = node.properties.get("recorded_at")
            if (
                kn_d is not None
                and isinstance(rec_at, str)
                and len(rec_at) >= 10
                and date.fromisoformat(rec_at[:10]) > kn_d
            ):
                continue
            if node.event_start:
                st = date.fromisoformat(node.event_start[:10])
                en = date.fromisoformat(node.event_end[:10]) if node.event_end else None
                if st <= ev_d and (en is None or ev_d <= en):
                    active_nodes.append(node)

        active_ids = {n.node_id for n in active_nodes}
        valid_edges: list[GraphEdge] = []
        for edge in self.get_edges(patient_id):
            if (
                kn_d is not None
                and edge.recorded_at
                and len(edge.recorded_at) >= 10
                and date.fromisoformat(edge.recorded_at[:10]) > kn_d
            ):
                continue
            if edge.valid_from and date.fromisoformat(edge.valid_from[:10]) > ev_d:
                continue
            if edge.valid_until and date.fromisoformat(edge.valid_until[:10]) < ev_d:
                continue
            if edge.source_node_id in active_ids or edge.target_node_id in active_ids:
                valid_edges.append(edge)

        return {
            "patient_id": patient_id,
            "event_date": event_date[:10],
            "knowledge_date": knowledge_date[:10] if knowledge_date else None,
            "active_nodes": [n.model_dump() for n in active_nodes],
            "valid_edges": [e.model_dump() for e in valid_edges],
        }

    def personalized_pagerank_retrieve(
        self,
        patient_id: str,
        query: str,
        *,
        top_k: int = 8,
        alpha: float = 0.85,
    ) -> list[GraphRetrievalHit]:
        """Associative multi-hop clinical retrieval using Personalized PageRank over the patient KG."""
        import re

        g = self._g(patient_id)
        if g.number_of_nodes() == 0:
            return []
        q_tokens = {tok for tok in re.findall(r"[a-z0-9][a-z0-9._-]{1,}", query.lower()) if len(tok) >= 2}
        if not q_tokens:
            return []

        seed_weights: dict[str, float] = {}
        for nid in g.nodes:
            node = self._nodes.get((patient_id, nid))
            if node is None:
                continue
            haystack = " ".join(
                [
                    node.label,
                    node.node_type,
                    str(node.properties.get("stop_reason") or ""),
                    " ".join(str(x) for x in (node.properties.get("ingredients") or [])),
                ]
            ).lower()
            node_tokens = set(re.findall(r"[a-z0-9][a-z0-9._-]{1,}", haystack))
            overlap = len(q_tokens & node_tokens)
            # Also match substring hits for compound Indian brand names (e.g. "glycomet" in "glycomet-gp")
            if overlap == 0 and any(qt in haystack for qt in q_tokens if len(qt) >= 4):
                overlap = 1
            if overlap > 0:
                seed_weights[nid] = float(overlap)

        if not seed_weights:
            return []

        undir = nx.Graph()
        undir.add_nodes_from(g.nodes)
        for u, v, data in g.edges(data=True):
            # Weight deterministic factual links higher than hypothesis links
            w = 0.65 if data.get("is_hypothesis") else 1.0
            if undir.has_edge(u, v):
                undir[u][v]["weight"] = max(undir[u][v]["weight"], w)
            else:
                undir.add_edge(u, v, weight=w)

        # Pure-Python power-iteration Personalized PageRank (zero scipy dependency)
        nodes_list = list(undir.nodes)
        seed_sum = sum(seed_weights.values())
        personalization = {n: seed_weights.get(n, 0.0) / seed_sum for n in nodes_list}
        out_weight = {
            u: sum(float(undir[u][v].get("weight", 1.0)) for v in undir.neighbors(u))
            for u in nodes_list
        }
        ppr = dict(personalization)
        for _ in range(40):
            prev = ppr
            dangling = sum(prev[u] for u in nodes_list if out_weight[u] == 0.0)
            nxt: dict[str, float] = {}
            for n in nodes_list:
                nxt[n] = (1.0 - alpha) * personalization[n] + alpha * dangling * personalization[n]
            for u in nodes_list:
                ow = out_weight[u]
                if ow > 0.0:
                    share = alpha * prev[u] / ow
                    for v in undir.neighbors(u):
                        nxt[v] += share * float(undir[u][v].get("weight", 1.0))
            diff = sum(abs(nxt[n] - prev[n]) for n in nodes_list)
            ppr = nxt
            if diff < 1e-6:
                break
        # Compute minimum hop distance from any seed node
        min_hops: dict[str, int] = {}
        for seed in seed_weights:
            for target, dist in nx.single_source_shortest_path_length(undir, seed, cutoff=3).items():
                if target not in min_hops or dist < min_hops[target]:
                    min_hops[target] = dist

        ranked: list[GraphRetrievalHit] = []
        for nid, score in sorted(ppr.items(), key=lambda x: x[1], reverse=True):
            node = self._nodes.get((patient_id, nid))
            if node is None or node.node_type == "ActiveIngredient":
                continue
            ranked.append(
                GraphRetrievalHit(
                    node_id=node.node_id,
                    fhir_ref=node.fhir_ref,
                    node_type=node.node_type,
                    label=node.label,
                    ppr_score=round(float(score), 6),
                    hop_from_seed=min_hops.get(nid),
                )
            )
            if len(ranked) >= top_k:
                break
        return ranked
