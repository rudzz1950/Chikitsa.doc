"""P11-09: Contextual Memory Manager with Deterministic Invalidation on Edits, Deletions & Relinking."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field

from medai.p09_embeddings.chunker import ClinicalChunk
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.graph import GraphEdge, GraphNode, TemporalKnowledgeGraph
from medai.p11_memory.ips import (
    IpsConditionSummary,
    IpsLabTrajectory,
    IpsMedicationSummary,
    IpsUncertaintyFlag,
    IpsUnconfirmedPurchase,
    PatientIpsSnapshot,
    build_ips_snapshot,
)


class ClinicalRecordStoreItem(BaseModel):
    record_id: str
    patient_id: str
    record_type: str  # Condition, MedicationStatement, Symptom, LabObservation, Purchase, Allergy
    label: str
    status: str = "active"
    event_start: str | None = None
    event_end: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class InvalidationResult(BaseModel):
    patient_id: str
    trigger_action: str
    affected_record_id: str
    previous_ips_version: int
    new_ips_version: int
    rebuilt_graph_nodes: int
    reindexed_rag_chunks: int


class ContextualMemoryManager:
    """Maintains synchronized Timeline, Living IPS, Temporal KG, and Hybrid RAG with strict invalidation."""

    def __init__(self, rag: HybridMedicalRAG | None = None) -> None:
        self.rag = rag
        self.kg = TemporalKnowledgeGraph()
        if self.rag is not None and getattr(self.rag, "kg", None) is None:
            self.rag.kg = self.kg
        self._records: dict[str, dict[str, ClinicalRecordStoreItem]] = defaultdict(dict)
        self._demographics: dict[str, dict[str, Any]] = {}
        self._feed_freshness: dict[str, dict[str, str | None]] = {}
        self._ips_snapshots: dict[str, PatientIpsSnapshot] = {}

    def set_demographics(self, patient_id: str, demographics: dict[str, Any]) -> None:
        self._demographics[patient_id] = demographics

    def set_feed_freshness(self, patient_id: str, freshness: dict[str, str | None]) -> None:
        self._feed_freshness[patient_id] = freshness

    def upsert_record(self, item: ClinicalRecordStoreItem, *, rebuild: bool = True) -> PatientIpsSnapshot | None:
        self._records[item.patient_id][item.record_id] = item
        if rebuild:
            return self.rebuild_patient_memory(item.patient_id)
        return None

    def get_timeline(self, patient_id: str) -> list[ClinicalRecordStoreItem]:
        """Return patient records sorted chronologically by clinical event_start date."""
        return sorted(
            self._records.get(patient_id, {}).values(),
            key=lambda r: (r.event_start or "0000-00-00", r.record_id),
        )

    def get_ips(self, patient_id: str) -> PatientIpsSnapshot:
        if patient_id not in self._ips_snapshots:
            return self.rebuild_patient_memory(patient_id)
        return self._ips_snapshots[patient_id]

    def rebuild_patient_memory(self, patient_id: str, *, version: int | None = None) -> PatientIpsSnapshot:
        """Deterministically rebuild IPS snapshot, temporal KG edges, and RAG chunks for a patient."""
        records = list(self._records.get(patient_id, {}).values())
        self.kg.clear_patient(patient_id)

        allergies: list[str] = []
        conditions: list[IpsConditionSummary] = []
        medications: list[IpsMedicationSummary] = []
        purchases: list[IpsUnconfirmedPurchase] = []
        wearables: list[str] = []
        labs_grouped: dict[tuple[str, str], list[tuple[str, float]]] = defaultdict(list)
        uncertainty: list[IpsUncertaintyFlag] = []

        # Detect conflicting active vs stopped entries for the same medication label (P11-08)
        med_states_by_label: dict[str, list[ClinicalRecordStoreItem]] = defaultdict(list)

        for r in records:
            if r.properties.get("uncertainty"):
                uncertainty.append(
                    IpsUncertaintyFlag(
                        topic=r.record_type,
                        record_ids=[r.record_id],
                        description=r.properties["uncertainty"],
                    )
                )
            if r.record_type == "Allergy":
                allergies.append(r.label)
            elif r.record_type == "Condition":
                conditions.append(
                    IpsConditionSummary(
                        record_id=r.record_id,
                        display=r.label,
                        icd10=r.properties.get("icd10"),
                        snomed=r.properties.get("snomed"),
                        clinical_status=r.status,
                        onset_date=r.event_start,
                        abatement_date=r.event_end,
                    )
                )
                self.kg.add_node(
                    GraphNode(
                        node_id=r.record_id,
                        patient_id=patient_id,
                        node_type="Condition",
                        label=r.label,
                        fhir_ref=r.record_id,
                        event_start=r.event_start,
                        event_end=r.event_end,
                        properties=r.properties,
                    )
                )
            elif r.record_type == "MedicationStatement":
                med_states_by_label[r.label.lower()].append(r)
                medications.append(
                    IpsMedicationSummary(
                        record_id=r.record_id,
                        name=r.label,
                        status=r.status,
                        start_date=r.event_start,
                        end_date=r.event_end,
                        stop_reason=r.properties.get("stop_reason"),
                        ingredients=list(r.properties.get("ingredients", [])),
                    )
                )
                self.kg.add_node(
                    GraphNode(
                        node_id=r.record_id,
                        patient_id=patient_id,
                        node_type="Medication",
                        label=r.label,
                        fhir_ref=r.record_id,
                        event_start=r.event_start,
                        event_end=r.event_end,
                        properties=r.properties,
                    )
                )
                for ing in r.properties.get("ingredients", []):
                    ing_id = f"ING:{ing.lower()}"
                    self.kg.add_node(
                        GraphNode(
                            node_id=ing_id,
                            patient_id=patient_id,
                            node_type="ActiveIngredient",
                            label=ing,
                        )
                    )
                    self.kg.add_edge(
                        GraphEdge(
                            patient_id=patient_id,
                            source_node_id=r.record_id,
                            target_node_id=ing_id,
                            relation="CONTAINS_INGREDIENT",
                            source_ref_id=r.record_id,
                        )
                    )
            elif r.record_type == "Symptom":
                self.kg.add_node(
                    GraphNode(
                        node_id=r.record_id,
                        patient_id=patient_id,
                        node_type="Symptom",
                        label=r.label,
                        fhir_ref=r.record_id,
                        event_start=r.event_start,
                        event_end=r.event_end,
                        properties=r.properties,
                    )
                )
            elif r.record_type == "Purchase":
                use_conf = bool(r.properties.get("use_confirmed", False))
                if not use_conf:
                    purchases.append(
                        IpsUnconfirmedPurchase(
                            purchase_id=r.record_id,
                            product_name=r.label,
                            purchased_date=r.event_start or "unknown",
                            use_confirmed=False,
                        )
                    )
                self.kg.add_node(
                    GraphNode(
                        node_id=r.record_id,
                        patient_id=patient_id,
                        node_type="Purchase",
                        label=r.label,
                        fhir_ref=r.record_id,
                        event_start=r.event_start,
                        properties=r.properties,
                    )
                )
            elif r.record_type == "LabObservation":
                val = r.properties.get("value")
                unit = str(r.properties.get("unit", ""))
                if val is not None and r.event_start:
                    labs_grouped[(r.label, unit)].append((r.event_start, float(val)))
                self.kg.add_node(
                    GraphNode(
                        node_id=r.record_id,
                        patient_id=patient_id,
                        node_type="LabObservation",
                        label=f"{r.label} {val} {unit}".strip(),
                        fhir_ref=r.record_id,
                        event_start=r.event_start,
                        properties=r.properties,
                    )
                )
            elif r.record_type == "WearableAnomaly":
                wearables.append(f"{r.event_start}: {r.label}")

        for med_label, entries in med_states_by_label.items():
            # Overlapping active records with differing start dates or conflicting status without stop date
            if len(entries) >= 2 and any(e.status == "active" for e in entries) and any(
                e.status == "stopped" and e.event_end is None for e in entries
            ):
                uncertainty.append(
                    IpsUncertaintyFlag(
                        topic=f"Conflicting medication timeline: {med_label}",
                        record_ids=[e.record_id for e in entries],
                        description="Conflicting active and undated stopped entries preserved for review.",
                    )
                )

        # Build temporal association hypothesis edges
        self.kg.build_temporal_hypothesis_links(patient_id)

        lab_trajs: list[IpsLabTrajectory] = []
        for (name, unit), pts in labs_grouped.items():
            pts_s = sorted(pts, key=lambda x: x[0])
            direction = "single"
            if len(pts_s) >= 2:
                diff = pts_s[-1][1] - pts_s[0][1]
                direction = "increasing" if diff > 0 else ("decreasing" if diff < 0 else "stable")
            lab_trajs.append(IpsLabTrajectory(test_name=name, unit=unit, values=pts_s, direction=direction))

        prev_snap = self._ips_snapshots.get(patient_id)
        prev_ver = prev_snap.version if prev_snap else 0
        latest_record_date = max((r.event_start for r in records if r.event_start), default=None)
        latest_wearable_date = max(
            (r.event_start for r in records if r.record_type == "WearableAnomaly" and r.event_start),
            default=None,
        )
        freshness = {
            "latest_record_date": latest_record_date,
            "latest_wearable_date": latest_wearable_date,
            "demographics_status": "present" if len(self._demographics.get(patient_id, {})) > 1 else "name_only",
            **self._feed_freshness.get(patient_id, {}),
        }
        # First compute digest at candidate version; only advance version when content_hash changed (A12)
        candidate = build_ips_snapshot(
            patient_id=patient_id,
            version=version or (prev_ver + 1),
            demographics=self._demographics.get(patient_id, {"name": patient_id}),
            feed_freshness=freshness,
            allergies=allergies,
            conditions=conditions,
            medications=medications,
            lab_trajectories=lab_trajs,
            wearable_anomalies=wearables,
            unconfirmed_purchases=purchases,
            uncertainty_flags=uncertainty,
        )
        if version is None and prev_snap is not None and prev_snap.content_hash == candidate.content_hash:
            snap = build_ips_snapshot(
                patient_id=patient_id,
                version=prev_snap.version,
                demographics=self._demographics.get(patient_id, {"name": patient_id}),
                feed_freshness=freshness,
                allergies=allergies,
                conditions=conditions,
                medications=medications,
                lab_trajectories=lab_trajs,
                wearable_anomalies=wearables,
                unconfirmed_purchases=purchases,
                uncertainty_flags=uncertainty,
            )
        else:
            snap = candidate
        self._ips_snapshots[patient_id] = snap

        # Sync revision-aware chunks to RAG if wired (A13: chunk IDs track source revision, not snapshot churn)
        if self.rag is not None:
            chunks: list[ClinicalChunk] = []
            for r in records:
                src_rev = r.properties.get("source_revision") or 1
                vstate = (
                    "unconfirmed"
                    if r.record_type == "Purchase" and not r.properties.get("use_confirmed")
                    else str(r.properties.get("verification_state", "verified"))
                )
                display = r.label
                if r.record_type == "LabObservation" and r.properties.get("value") is not None:
                    display += f" {r.properties['value']} {r.properties.get('unit', '')}"
                content = f"{r.record_type}: {display} ({r.status}, start={r.event_start}, end={r.event_end})"
                chunks.append(
                    ClinicalChunk(
                        chunk_id=f"{patient_id}:{r.record_id}:v{src_rev}:0",
                        patient_id=patient_id,
                        visit_date=r.event_start,
                        doc_type=r.record_type.lower(),
                        section=r.record_type.lower(),
                        source_id=r.record_id,
                        source_version=f"v{src_rev}",
                        char_start=0,
                        char_end=len(content),
                        verification_state=vstate,
                        content=content,
                        contextual_text=f"[{r.event_start or 'undated'} | {r.record_type} | v{src_rev}] {display} ({r.status})",
                        content_sha256=hashlib.sha256(content.encode()).hexdigest(),
                        metadata={
                            **r.properties,
                            "source_revision": src_rev,
                            "ips_version": snap.version,
                        },
                    )
                )
            self.rag.index_chunks(chunks)

        return snap

    def correct_record_date(
        self,
        patient_id: str,
        record_id: str,
        *,
        new_event_start: str | None = None,
        new_event_end: str | None = None,
    ) -> InvalidationResult:
        """P11-09: Correct a record date and deterministically refresh IPS, KG, Timeline & RAG."""
        prev_ver = self.get_ips(patient_id).version
        rec = self._records[patient_id][record_id]
        if new_event_start is not None:
            rec.event_start = new_event_start
        if new_event_end is not None:
            rec.event_end = new_event_end
        new_snap = self.rebuild_patient_memory(patient_id)
        return InvalidationResult(
            patient_id=patient_id,
            trigger_action="date_correction",
            affected_record_id=record_id,
            previous_ips_version=prev_ver,
            new_ips_version=new_snap.version,
            rebuilt_graph_nodes=len(self.kg.get_nodes(patient_id)),
            reindexed_rag_chunks=len(self._records[patient_id]) if self.rag else 0,
        )

    def delete_record(self, patient_id: str, record_id: str) -> InvalidationResult:
        """P11-09: Delete a record and purge stale IPS, KG edges, and RAG chunks."""
        prev_ver = self.get_ips(patient_id).version
        self._records[patient_id].pop(record_id, None)
        if self.rag is not None:
            self.rag.delete_source(patient_id, record_id)
        new_snap = self.rebuild_patient_memory(patient_id)
        return InvalidationResult(
            patient_id=patient_id,
            trigger_action="deletion",
            affected_record_id=record_id,
            previous_ips_version=prev_ver,
            new_ips_version=new_snap.version,
            rebuilt_graph_nodes=len(self.kg.get_nodes(patient_id)),
            reindexed_rag_chunks=len(self._records[patient_id]) if self.rag else 0,
        )

    def relink_record_owner(
        self,
        from_patient_id: str,
        to_patient_id: str,
        record_id: str,
    ) -> tuple[InvalidationResult, InvalidationResult]:
        """P11-09: Undo mistaken link/ownership and rebuild BOTH patients' summaries, KG & indexes."""
        prev_from = self.get_ips(from_patient_id).version
        prev_to = self.get_ips(to_patient_id).version
        rec = self._records[from_patient_id].pop(record_id)
        if self.rag is not None:
            self.rag.delete_source(from_patient_id, record_id)
        rec.patient_id = to_patient_id
        self._records[to_patient_id][record_id] = rec
        snap_from = self.rebuild_patient_memory(from_patient_id)
        snap_to = self.rebuild_patient_memory(to_patient_id)
        return (
            InvalidationResult(
                patient_id=from_patient_id,
                trigger_action="relink_removed",
                affected_record_id=record_id,
                previous_ips_version=prev_from,
                new_ips_version=snap_from.version,
                rebuilt_graph_nodes=len(self.kg.get_nodes(from_patient_id)),
                reindexed_rag_chunks=len(self._records[from_patient_id]) if self.rag else 0,
            ),
            InvalidationResult(
                patient_id=to_patient_id,
                trigger_action="relink_added",
                affected_record_id=record_id,
                previous_ips_version=prev_to,
                new_ips_version=snap_to.version,
                rebuilt_graph_nodes=len(self.kg.get_nodes(to_patient_id)),
                reindexed_rag_chunks=len(self._records[to_patient_id]) if self.rag else 0,
            ),
        )
