"""Live PostgreSQL <-> MedAI Bridge mounting Phases 07–14 onto backend/main.py under Postgres RLS."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, Field

from medai.p04_abdm.abdm_adapter import (
    AbdmConsentArtifact,
    AbdmConsentRequestCreate,
    AbdmHiuConsentManager,
    AbdmIngestResult,
    HprPractitionerVerifier,
    HprVerificationResult,
)
from medai.p07_medicine.interactions import (
    ActiveMedicationEntry,
    check_cumulative_dose_and_renal_safety,
    check_reviewed_interactions,
    detect_duplicate_ingredients,
)
from medai.p07_medicine.resolver import (
    ProductLookupQuery,
    ResolutionResult,
    VersionedProductCatalog,
)
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope
from medai.p13_agent.workflow import BriefRequest, ClinicalAgentRunner, ClinicalBriefResponse

from .records import audit, check, query, require_scope, save

_CATALOG = VersionedProductCatalog()
_ABDM = AbdmHiuConsentManager(environment="sandbox")
_HPR = HprPractitionerVerifier()


class AbdmBundleIngestBody(BaseModel):
    consent_id: str = Field(min_length=4, max_length=64)
    hip_id: str = Field(default="HIP-SANDBOX-01", min_length=2, max_length=64)
    bundle: dict[str, Any]


class WearableImportBody(BaseModel):
    source: str = Field(pattern="^(apple_health_xml|health_connect_json)$")
    payload: str | dict[str, Any] | list[dict[str, Any]]
    consented: bool = True


class HybridQueryBody(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    top_k: int = Field(default=5, ge=1, le=20)
    include_knowledge: bool = True


class SafetyCheckBody(BaseModel):
    active_medications: list[ActiveMedicationEntry] = Field(default_factory=list)
    active_conditions_icd10: list[str] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    reported_symptoms: list[str] = Field(default_factory=list)
    latest_egfr: float | None = None
    include_patient_records: bool = True


def _obj(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _code(value: Any) -> str | None:
    coding = _obj(value).get("coding")
    if isinstance(coding, list) and coding:
        code = _obj(coding[0]).get("code")
        if isinstance(code, str):
            return code
    return None


def _row_to_memory_item(pid: str, row: dict[str, Any]) -> ClinicalRecordStoreItem | None:
    kind = str(row["kind"])
    payload = _obj(row["payload"])
    status = str(payload.get("status") or "unknown")
    verification = _code(payload.get("verificationStatus"))
    if status in {"entered-in-error", "cancelled", "canceled"} or verification in {
        "entered-in-error",
        "refuted",
    }:
        return None
    code = _obj(payload.get("code")).get("text")
    value = payload.get("value")
    reviewed = payload.get("reviewed_text")
    label = reviewed or payload.get("name") or code or value or kind
    end = None
    evidence = _obj(row.get("evidence"))
    props: dict[str, Any] = {
        "source_revision": row.get("revision"),
        "verification_state": "unconfirmed" if kind == "Purchase" else "patient_reported",
        "evidence": {k: evidence[k] for k in ("job", "sha256", "candidate", "page", "bbox", "issuer", "channel") if k in evidence},
    }
    if kind in {"AllergyIntolerance", "Condition"}:
        status = _code(payload.get("clinicalStatus")) or status
        end = payload.get("abatementDateTime")
        if kind == "AllergyIntolerance":
            kind = "Allergy"
            if status != "active" or verification in {"unconfirmed", "provisional"}:
                label = f"{label} [{status}, {verification or 'verification unknown'}]"
        elif status not in {"active", "resolved", "inactive"}:
            kind = "ConditionStatusUncertain"
            props["uncertainty"] = f"{label} - clinical status {status}"
    elif kind in {"MedicationRequest", "MedicationStatement", "MedicationDispense"}:
        label = _obj(payload.get("medicationCodeableConcept")).get("text") or label
        end = _obj(payload.get("effectivePeriod")).get("end")
        reasons = payload.get("statusReason")
        if isinstance(reasons, list):
            props["stop_reason"] = (
                ", ".join(str(reason["text"]) for reason in reasons if _obj(reason).get("text"))
                or None
            )
        if kind == "MedicationStatement" and status not in {"active", "stopped", "completed"}:
            kind = "MedicationUseUncertain"
            props["uncertainty"] = f"{label} - medication use status {status}"
    elif kind == "Purchase":
        label = payload.get("product_as_printed") or label
        status = "unconfirmed"
        props["use_confirmed"] = False
    elif kind == "Observation":
        quantity = _obj(payload.get("valueQuantity"))
        if "valueQuantity" in payload or payload.get("unit"):
            raw = quantity.get("value", value)
            unit = quantity.get("unit") or payload.get("unit")
            try:
                number = float(raw)
            except (ValueError, TypeError, OverflowError):
                number = math.nan
            label = code or payload.get("name") or "Observation"
            if (
                math.isfinite(number)
                and not isinstance(raw, bool)
                and isinstance(unit, str)
                and unit.strip()
                and not quantity.get("comparator")
                and status in {"final", "corrected", "amended"}
                and label != "Observation"
            ):
                kind = "LabObservation"
                props.update(value=number, unit=unit)
            else:
                props["uncertainty"] = f"{label} - {status}, excluded from numeric trends"
        else:
            label = reviewed or payload.get("valueString") or value or code or kind
            if code == "Patient-reported symptom" or (
                value is not None and not code and not reviewed and status == "active"
            ):
                kind = "Symptom"
    return ClinicalRecordStoreItem(
        record_id=row["source_id"],
        patient_id=pid,
        record_type=kind,
        label=str(label),
        status=status,
        event_start=str(row["event_day"]) if row.get("event_day") else None,
        event_end=str(end)[:10] if end else None,
        properties=props,
    )


def _hydrate_patient_from_rls_conn(
    conn: Any,
    pid: str,
    *,
    persist_projections: bool = True,
    enforce_rls_check: bool = True,
) -> tuple[ContextualMemoryManager, HybridMedicalRAG, str]:
    """Read ONLY visible rows from clinical.records and build/persist IPS, KG & Hybrid RAG (A12, A13, A22, A23, P09-05)."""
    from medai.p09_embeddings.chunker import ClinicalChunk

    if enforce_rls_check:
        check(conn, pid)
    previous = None
    dirty = False
    if persist_projections:
        # Same transaction lock as the invalidation trigger. Later edits enqueue after commit.
        query(conn, "SELECT pg_advisory_xact_lock(hashtextextended(:pid, 912))", pid=pid)
        if enforce_rls_check:
            check(conn, pid)
        previous = (
            query(
                conn,
                "SELECT version, content_hash, ips_json FROM clinical.ips_snapshots WHERE patient_id=:pid",
                pid=pid,
            )
            .mappings()
            .first()
        )
        dirty = bool(
            query(
                conn,
                "SELECT 1 FROM clinical.memory_reindex_queue WHERE patient_id=:pid",
                pid=pid,
            ).scalar()
        )
    patient_row = (
        query(conn, "SELECT id, name FROM clinical.patients WHERE id=:pid", pid=pid)
        .mappings()
        .first()
    )
    demo_row = (
        query(conn, "SELECT details, changed_at FROM clinical.demographics WHERE patient_id=:pid", pid=pid)
        .mappings()
        .first()
    )
    demographics: dict[str, Any] = {"name": patient_row["name"] if patient_row else pid}
    if demo_row and isinstance(demo_row.get("details"), dict):
        details = demo_row["details"]
        if details.get("birth_date"):
            demographics["birthDate"] = details["birth_date"]
        if details.get("gender"):
            demographics["gender"] = details["gender"]

    rows = list(
        query(
            conn,
            """SELECT source_id, kind, event_day, payload, evidence, revision
               FROM clinical.records
               WHERE patient_id=:pid AND NOT removed
               ORDER BY event_day, source_id""",
            pid=pid,
        ).mappings()
    )

    rag = HybridMedicalRAG()
    mem = ContextualMemoryManager(rag=rag)
    mem.set_demographics(pid, demographics)
    mem.set_feed_freshness(
        pid,
        {
            "demographics_updated_at": str(demo_row["changed_at"])[:10] if demo_row and demo_row.get("changed_at") else None,
            "wearable_feed_status": "not_connected",
        },
    )
    for r in rows:
        item = _row_to_memory_item(pid, dict(r))
        if item is not None:
            mem.upsert_record(item, rebuild=False)

    # Check if persisted chunks can be reused directly without re-embedding (A12 & A23)
    persisted_chunk_rows = (
        list(
            query(
                conn,
                """SELECT chunk_id, source_id, source_version, visit_date, doc_type, section,
                          chunk_index, char_start, char_end, verification_state, embedding_model_id,
                          content, contextual_text, embedding_arr, metadata
                   FROM clinical.patient_chunks
                   WHERE patient_id=:pid""",
                pid=pid,
            ).mappings()
        )
        if previous and not dirty
        else []
    )

    # Build snapshot first without mutating DB; only advance version when content_hash actually changed (A12)
    draft_ips = mem.rebuild_patient_memory(pid, version=(previous["version"] if previous else 1))
    content_changed = previous is None or previous["content_hash"] != draft_ips.content_hash
    if previous and not dirty and not content_changed:
        # Reuse persisted Postgres chunk embeddings when model matches (A23)
        expected = {(r.record_id, "v" + str(r.properties.get("source_revision") or 1))
                    for r in mem.get_timeline(pid)}
        stored = {(cr["source_id"], cr["source_version"]) for cr in persisted_chunk_rows}
        if expected == stored and len(stored) == len(persisted_chunk_rows) and all(
            cr["embedding_model_id"] == rag.embedder.model_id and cr["embedding_arr"] is not None
            for cr in persisted_chunk_rows
        ):
            reused_rag = HybridMedicalRAG(embedder=rag.embedder, reranker=rag.reranker, kg=mem.kg)
            chunks_loaded: list[ClinicalChunk] = []
            vecs_loaded: dict[str, list[float]] = {}
            for cr in persisted_chunk_rows:
                chunks_loaded.append(
                    ClinicalChunk(
                        chunk_id=cr["chunk_id"],
                        patient_id=pid,
                        visit_date=str(cr["visit_date"]) if cr.get("visit_date") else None,
                        doc_type=cr["doc_type"],
                        section=cr["section"],
                        source_id=cr["source_id"],
                        source_version=cr["source_version"],
                        chunk_index=int(cr["chunk_index"]),
                        char_start=int(cr["char_start"]),
                        char_end=int(cr["char_end"]),
                        verification_state=cr["verification_state"],
                        content=cr["content"],
                        contextual_text=cr["contextual_text"],
                        content_sha256=hashlib.sha256(cr["content"].encode()).hexdigest(),
                        metadata=cr["metadata"] if isinstance(cr.get("metadata"), dict) else {},
                    )
                )
                vecs_loaded[cr["chunk_id"]] = list(cr["embedding_arr"])
            reused_rag.load_persisted_chunks(chunks_loaded, vecs_loaded)
            mem.rag = reused_rag
            return mem, reused_rag, "postgres_persisted_chunks"
        # Missing revisions or a model change require a complete index replacement.

    next_version = (previous["version"] + 1) if (previous and content_changed) else (previous["version"] if previous else 1)
    mem.rag = rag
    ips = mem.rebuild_patient_memory(pid, version=next_version)

    if persist_projections:
        # Persist Living IPS, Patient Chunks & KG Nodes/Edges atomically under RLS (A12 & A13)
        query(
            conn,
            """INSERT INTO clinical.ips_snapshots (patient_id, version, content_hash, token_count, ips_json, ips_markdown)
               VALUES (:pid, :ver, :h, :tok, cast(:js as jsonb), :md)
               ON CONFLICT (patient_id) DO UPDATE SET
                 version = EXCLUDED.version,
                 content_hash = EXCLUDED.content_hash,
                 token_count = EXCLUDED.token_count,
                 ips_json = EXCLUDED.ips_json,
                 ips_markdown = EXCLUDED.ips_markdown,
                 updated_at = now()""",
            pid=pid,
            ver=ips.version,
            h=ips.content_hash,
            tok=ips.token_count,
            js=ips.model_dump_json(),
            md=ips.ips_markdown,
        )

        # All projections are published together or rolled back together.
        query(conn, "DELETE FROM clinical.kg_nodes WHERE patient_id=:pid", pid=pid)
        for node in mem.kg.get_nodes(pid):
            query(
                conn,
                """INSERT INTO clinical.kg_nodes
                (patient_id,node_id,node_type,label,fhir_ref,event_start,event_end,properties)
                VALUES (:patient_id,:node_id,:node_type,:label,:fhir_ref,:event_start,:event_end,cast(:properties as jsonb))""",
                **{**node.model_dump(), "properties": json.dumps(node.properties, default=str)},
            )
        for edge in mem.kg.get_edges(pid):
            query(
                conn,
                """INSERT INTO clinical.kg_edges
                (patient_id,source_node_id,target_node_id,relation,event_time,is_hypothesis,source_ref_id,properties)
                VALUES (:patient_id,:source_node_id,:target_node_id,:relation,:event_time,:is_hypothesis,:source_ref_id,cast(:properties as jsonb))""",
                **{**edge.model_dump(), "properties": json.dumps(edge.properties, default=str)},
            )
        query(conn, "DELETE FROM clinical.patient_chunks WHERE patient_id=:pid", pid=pid)
        for chunk in rag.vector_store._chunks.values():
            vec = rag.vector_store._vectors[chunk.chunk_id].tolist()
            query(
                conn,
                """INSERT INTO clinical.patient_chunks (
                     chunk_id, patient_id, source_id, source_version, visit_date,
                     doc_type, section, chunk_index, char_start, char_end,
                     verification_state, embedding_model_id, content, contextual_text,
                     embedding_arr, metadata
                   ) VALUES (
                     :cid, :pid, :sid, :sver, :vdate, :dtype, :sec, :cidx, :cs, :ce,
                     :vstate, :emod, :content, :ctx, :emb, cast(:meta as jsonb)
                   )""",
                cid=chunk.chunk_id,
                pid=pid,
                sid=chunk.source_id,
                sver=chunk.source_version,
                vdate=chunk.visit_date,
                dtype=chunk.doc_type,
                sec=chunk.section,
                cidx=chunk.chunk_index,
                cs=chunk.char_start,
                ce=chunk.char_end,
                vstate=chunk.verification_state,
                emod=rag.embedder.model_id,
                content=chunk.content,
                ctx=chunk.contextual_text,
                emb=vec,
                meta=json.dumps(chunk.metadata, default=str),
            )

        # Clear pending reindex marker for this patient
        query(conn, "DELETE FROM clinical.memory_reindex_queue WHERE patient_id=:pid", pid=pid)

    return mem, rag, "postgres_rebuilt_and_persisted"


def rebuild_and_persist_patient_memory(
    conn: Any, pid: str
) -> tuple[ContextualMemoryManager, HybridMedicalRAG, str]:
    """Background worker entrypoint (P09-05): recompute IPS, KG, and 768d pgvector chunks."""
    return _hydrate_patient_from_rls_conn(
        conn, pid, persist_projections=True, enforce_rls_check=False
    )


def install(api: Any, auth: Any) -> None:
    """Mount AI Memory, Hybrid RAG, Medicine Intelligence & Clinical Agent onto backend/main.py."""

    @api.get("/v1/patients/{pid}/ips")
    def get_live_ips(pid: str, owner=auth) -> dict[str, Any]:
        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "timeline:read")
        mem, _, _ = _hydrate_patient_from_rls_conn(conn, pid)
        require_scope(conn, pid, "timeline:read")
        audit(conn, pid, "read-ips")
        return mem.get_ips(pid).model_dump(mode="json")

    @api.post("/v1/patients/{pid}/search/hybrid")
    def search_live_hybrid(pid: str, body: HybridQueryBody, owner=auth) -> dict[str, Any]:
        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "search:read")
        mem, rag, index_source = _hydrate_patient_from_rls_conn(conn, pid)
        audit(conn, pid, "read-hybrid")
        flt = VectorSearchFilter(patient_id=pid, authorized_patient_ids={pid})
        assembled = rag.retrieve_and_assemble(
            body.query, flt, top_k=body.top_k, include_knowledge=body.include_knowledge
        )
        payload = assembled.model_dump(mode="json")
        payload["diagnostics"] = rag.diagnostics(
            index_source=index_source,
            ips_version=mem.get_ips(pid).version,
        )
        # Re-verify committed revocation/expiry BEFORE delivering search results (A06)
        check(conn, pid)
        require_scope(conn, pid, "search:read")
        return payload

    @api.post("/v1/patients/{pid}/briefs", response_model=ClinicalBriefResponse)
    def generate_live_brief(pid: str, body: BriefRequest, owner=auth) -> ClinicalBriefResponse:
        conn, viewer = owner
        check(conn, pid)
        require_scope(conn, pid, "brief:read")
        mem, rag, _ = _hydrate_patient_from_rls_conn(conn, pid)
        audit(conn, pid, "read-brief")
        tk = ClinicalToolkit(
            ServerBoundScope(patient_id=pid, authorized_patient_ids={pid}, actor_id=viewer["id"]),
            memory=mem,
            rag=rag,
            catalog=_CATALOG,
        )
        runner = ClinicalAgentRunner(tk)
        response = runner.run(body.query, thread_id=f"pg:{pid}:{viewer['id']}")
        # Re-verify committed revocation/expiry BEFORE delivering brief (A06)
        check(conn, pid)
        require_scope(conn, pid, "brief:read")
        return response

    @api.post("/v1/consultations/{grant_id}/brief", response_model=ClinicalBriefResponse)
    def generate_consultation_brief(
        grant_id: str, body: BriefRequest, owner=auth
    ) -> ClinicalBriefResponse:
        """Scoped clinician brief endpoint (A06): verifies 'brief:read' before AND after generation."""
        conn, viewer = owner
        bundle = query(
            conn, "SELECT clinical.consult_bundle(:g, 'brief:read')", g=grant_id
        ).scalar()
        if not bundle:
            raise HTTPException(404, "Unavailable or unpermitted consultation grant")
        target_pid = str(bundle["patient_id"])
        mem = ContextualMemoryManager()
        rag = HybridMedicalRAG()
        mem.rag = rag
        mem.set_demographics(target_pid, {"name": bundle.get("patient_name") or target_pid})
        for row in bundle.get("records") or []:
            item = _row_to_memory_item(target_pid, dict(row))
            if item is not None:
                mem.upsert_record(item, rebuild=False)
        mem.rebuild_patient_memory(target_pid, version=1)
        tk = ClinicalToolkit(
            ServerBoundScope(
                patient_id=target_pid,
                authorized_patient_ids={target_pid},
                actor_id=viewer["id"],
            ),
            memory=mem,
            rag=rag,
            catalog=_CATALOG,
        )
        runner = ClinicalAgentRunner(tk)
        response = runner.run(body.query, thread_id=f"consult:{grant_id}:{viewer['id']}")
        # Re-verify active, unexpired, unrevoked consultation grant BEFORE delivery (A06)
        still_allowed = query(
            conn, "SELECT clinical.consult_verify(:g, 'brief:read')", g=grant_id
        ).scalar()
        if still_allowed != target_pid:
            raise HTTPException(404, "Consultation grant revoked or expired before delivery")
        audit(conn, viewer["id"], "read-consultation-brief", grant_id=grant_id)
        return response

    @api.post("/v1/medicine/resolve", response_model=ResolutionResult)
    def resolve_live_medicine(body: ProductLookupQuery, owner=auth) -> ResolutionResult:
        _ = owner
        return _CATALOG.resolve(body)

    @api.post("/v1/patients/{pid}/safety-check")
    def run_live_safety_check(pid: str, body: SafetyCheckBody, owner=auth) -> dict[str, Any]:
        """A20: Bind safety checks to reviewed patient records first, merge optional candidates, and expose missing inputs."""
        conn, _ = owner
        check(conn, pid)
        audit(conn, pid, "read-safety-check")

        combined_meds: list[ActiveMedicationEntry] = []
        combined_allergies: list[str] = list(body.allergies)
        combined_symptoms: list[str] = list(body.reported_symptoms)
        combined_icds: list[str] = list(body.active_conditions_icd10)
        latest_egfr = body.latest_egfr
        missing_inputs: list[str] = []
        unresolved_brands: list[str] = []

        if body.include_patient_records:
            mem, _, _ = _hydrate_patient_from_rls_conn(conn, pid, persist_projections=False)
            ips = mem.get_ips(pid)
            for am in ips.active_medications:
                combined_meds.append(
                    ActiveMedicationEntry(
                        statement_id=am.record_id,
                        brand_or_name=am.name,
                        ingredient_inns=list(am.ingredients),
                        status="active",
                    )
                )
            for allergy in mem.get_timeline(pid):
                if allergy.record_type != "Allergy":
                    continue
                if allergy.status != "active":
                    missing_inputs.append("historical_or_uncertain_allergy_requires_review")
                elif allergy.label not in combined_allergies:
                    combined_allergies.append(allergy.label)
            for cond in ips.active_conditions:
                if cond.icd10 and cond.icd10 not in combined_icds:
                    combined_icds.append(cond.icd10)
            for lt in ips.lab_trajectories:
                if latest_egfr is None and "egfr" in lt.test_name.lower() and lt.values:
                    latest_egfr = float(lt.values[-1][1])
            # Auto-derive CKD-EPI 2021 eGFR from Serum Creatinine + demographics when eGFR lab is absent
            if latest_egfr is None:
                from medai.p11_memory.analytics import analyze_clinical_trajectories

                ana = analyze_clinical_trajectories(mem, pid)
                for sc in ana.derived_scores:
                    if sc.calculator_id == "egfr_ckd_epi_2021" and sc.value is not None:
                        latest_egfr = float(sc.value)
                        break
            for rec in mem.get_timeline(pid):
                if rec.record_type == "Symptom" and rec.label not in combined_symptoms:
                    combined_symptoms.append(rec.label)

        seen_stmt_ids = {m.statement_id for m in combined_meds}
        for entry in body.active_medications:
            if entry.statement_id not in seen_stmt_ids:
                combined_meds.append(entry)

        enriched_meds: list[ActiveMedicationEntry] = []
        for entry in combined_meds:
            if not entry.catalog_id:
                res = _CATALOG.resolve(ProductLookupQuery(raw_name=entry.brand_or_name))
                if res.status == "resolved" and res.matched_record is not None:
                    entry = entry.model_copy(
                        update={
                            "catalog_id": res.matched_record.catalog_id,
                            "catalog_version": res.matched_record.version,
                        }
                    )
                elif not entry.ingredient_inns:
                    unresolved_brands.append(entry.brand_or_name)
            enriched_meds.append(entry)

        if not combined_allergies:
            missing_inputs.append("documented_allergies_absent_or_unrecorded")
        if latest_egfr is None:
            missing_inputs.append("latest_egfr_unavailable")
        if not combined_meds:
            missing_inputs.append("no_active_medications_found")
        if unresolved_brands:
            missing_inputs.append(f"unresolved_brands:{','.join(sorted(set(unresolved_brands)))}")

        dups = detect_duplicate_ingredients(_CATALOG, enriched_meds)
        inter = check_reviewed_interactions(
            _CATALOG,
            enriched_meds,
            active_conditions_icd10=combined_icds,
            allergies=combined_allergies,
            reported_symptoms=combined_symptoms,
        )
        dose_renal = check_cumulative_dose_and_renal_safety(
            _CATALOG, enriched_meds, latest_egfr=latest_egfr
        )
        return {
            "duplicate_alerts": [d.model_dump() for d in dups],
            "clinical_interactions": [f.model_dump() for f in inter + dose_renal],
            "evaluated_medication_count": len(enriched_meds),
            "missing_inputs": missing_inputs,
            "catalog_provenance": {
                "catalog_entries": len(_CATALOG.latest_records()),
                "source_mode": "reviewed_patient_records_and_candidates" if body.include_patient_records else "request_only",
            },
        }

    # --- ABDM HIU Sandbox & HPR Practitioner Verification Endpoints ---
    @api.post("/v1/patients/{pid}/abdm/consent-requests", response_model=AbdmConsentArtifact, status_code=201)
    def create_abdm_consent(pid: str, body: AbdmConsentRequestCreate, owner=auth) -> AbdmConsentArtifact:
        conn, _ = owner
        check(conn, pid)
        try:
            art = _ABDM.create_consent_request(pid, body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        audit(conn, pid, "abdm-consent-requested", consent_id=art.consent_id, hi_types=art.hi_types)
        return art

    @api.get("/v1/patients/{pid}/abdm/consents", response_model=list[AbdmConsentArtifact])
    def list_abdm_consents(pid: str, owner=auth) -> list[AbdmConsentArtifact]:
        conn, _ = owner
        check(conn, pid)
        return _ABDM.list_consents(pid)

    @api.post("/v1/patients/{pid}/abdm/consents/{consent_id}/grant", response_model=AbdmConsentArtifact)
    def grant_abdm_consent(pid: str, consent_id: str, owner=auth) -> AbdmConsentArtifact:
        conn, _ = owner
        check(conn, pid)
        try:
            art = _ABDM.grant_consent(consent_id, pid)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        audit(conn, pid, "abdm-consent-granted", consent_id=consent_id)
        return art

    @api.post("/v1/patients/{pid}/abdm/consents/{consent_id}/revoke", response_model=AbdmConsentArtifact)
    def revoke_abdm_consent(pid: str, consent_id: str, owner=auth) -> AbdmConsentArtifact:
        conn, _ = owner
        check(conn, pid)
        try:
            art = _ABDM.revoke_consent(consent_id, pid)
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        audit(conn, pid, "abdm-consent-revoked", consent_id=consent_id)
        return art

    @api.post("/v1/patients/{pid}/abdm/ingest-bundle", response_model=AbdmIngestResult)
    def ingest_abdm_bundle(pid: str, body: AbdmBundleIngestBody, owner=auth) -> AbdmIngestResult:
        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "records:write")
        try:
            res = _ABDM.ingest_hi_bundle(
                patient_id=pid,
                consent_id=body.consent_id,
                bundle=body.bundle,
                hip_id=body.hip_id,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        for rec in res.accepted_records:
            save(conn, pid, rec.source_id, rec.kind, rec.event_day, rec.payload, rec.evidence)
        audit(
            conn,
            pid,
            "abdm-bundle-ingested",
            consent_id=body.consent_id,
            accepted_count=len(res.accepted_records),
            skipped_count=len(res.skipped_out_of_scope),
        )
        return res

    @api.get("/v1/abdm/hpr/verify/{practitioner_id}", response_model=HprVerificationResult)
    def verify_hpr_practitioner(practitioner_id: str, name: str = "", owner=auth) -> HprVerificationResult:
        _ = owner
        return _HPR.verify(practitioner_id, claimed_name=name)

    # --- Consented Wearable Import Endpoint (Apple Health XML / Android Health Connect JSON) ---
    @api.post("/v1/patients/{pid}/wearables/import")
    def import_live_wearables(pid: str, body: WearableImportBody, owner=auth) -> dict[str, Any]:
        from datetime import date as _date

        from medai.p12_wearables.aggregator import WearableMemoryService
        from medai.p12_wearables.importers import (
            parse_apple_health_xml,
            parse_health_connect_json,
        )

        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "records:write")
        if not body.consented:
            raise HTTPException(403, "Explicit wearable import consent required")
        try:
            if body.source == "apple_health_xml":
                if not isinstance(body.payload, str):
                    raise ValueError("apple_health_xml requires XML string payload")
                samples = parse_apple_health_xml(body.payload, patient_id=pid, consent_active=True)
            else:
                recs = body.payload.get("records") if isinstance(body.payload, dict) else body.payload
                if not isinstance(recs, list):
                    raise ValueError("health_connect_json requires a records list or {'records': [...]}")
                samples = parse_health_connect_json(recs, patient_id=pid, consent_active=True)
        except (ValueError, PermissionError) as exc:
            raise HTTPException(422, str(exc)) from exc

        svc = WearableMemoryService()
        svc.add_raw_samples(samples)
        window = svc.get_latest_date_window(pid)
        metrics_seen = sorted({s.metric for s in samples})
        anomalies = []
        persisted = 0
        if window:
            for metric in metrics_seen:
                anomalies.extend(svc.detect_anomalies(pid, metric, window[0], window[1]))
                for idx, obs in enumerate(
                    svc.export_daily_fhir_observations(pid, metric, window[0], window[1])
                ):
                    obs_dict = obs.model_dump(mode="json")
                    ev_str = str(obs_dict.get("effectiveDateTime") or window[1])[:10]
                    sid = f"wearable-{body.source}-{obs_dict.get('id', f'{metric}-{idx}')}"
                    save(
                        conn,
                        pid,
                        sid,
                        "Observation",
                        _date.fromisoformat(ev_str),
                        obs_dict,
                        {"channel": body.source, "source": "consented-wearable-aggregator"},
                    )
                    persisted += 1
        audit(conn, pid, "wearable-import", source=body.source, samples=len(samples), observations=persisted)
        return {
            "patient_id": pid,
            "source": body.source,
            "samples_ingested": len(samples),
            "fhir_observations_persisted": persisted,
            "anomalies": [a.model_dump(mode="json") for a in anomalies],
        }

    # --- Clinical Calculators, Trajectory Deterioration Analytics, Pre-Visit Prep & Scoped MCP ---
    @api.get("/v1/patients/{pid}/analytics")
    def get_clinical_analytics(pid: str, owner=auth) -> dict[str, Any]:
        from medai.p11_memory.analytics import analyze_clinical_trajectories

        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "timeline:read")
        mem, _, _ = _hydrate_patient_from_rls_conn(conn, pid, persist_projections=False)
        report = analyze_clinical_trajectories(mem, pid)
        require_scope(conn, pid, "timeline:read")
        audit(conn, pid, "read-analytics")
        return report.model_dump(mode="json")

    @api.get("/v1/patients/{pid}/pre-visit-prep")
    def get_pre_visit_prep(pid: str, owner=auth) -> dict[str, Any]:
        from medai.p11_memory.analytics import build_pre_visit_prep

        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "brief:read")
        mem, _, _ = _hydrate_patient_from_rls_conn(conn, pid, persist_projections=False)
        prep = build_pre_visit_prep(mem, _CATALOG, pid)
        require_scope(conn, pid, "brief:read")
        audit(conn, pid, "read-pre-visit-prep")
        return prep.model_dump(mode="json")

    @api.post("/v1/patients/{pid}/calculators")
    def run_clinical_calculators(pid: str, body: dict[str, Any] | None = None, owner=auth) -> dict[str, Any]:
        from medai.p07_medicine.clinical_calculators import (
            calc_anion_gap,
            calc_bmi_and_bsa,
            calc_cha2ds2_vasc,
            calc_cockcroft_gault_crcl,
            calc_corrected_calcium,
            calc_curb65,
            calc_eag_from_hba1c,
            calc_egfr_ckd_epi_2021,
            calc_has_bled,
            calc_map,
        )
        from medai.p11_memory.analytics import _compute_age_years

        conn, _ = owner
        check(conn, pid)
        require_scope(conn, pid, "timeline:read")
        mem, _, _ = _hydrate_patient_from_rls_conn(conn, pid, persist_projections=False)
        ips = mem.get_ips(pid)
        demo = mem._demographics.get(pid, {})
        overrides = body or {}

        age = overrides.get("age_years")
        if age is None:
            age = _compute_age_years(demo.get("birthDate") or demo.get("birth_date"))
        sex = overrides.get("sex") or demo.get("gender") or demo.get("sex")
        creat = overrides.get("serum_creatinine_mg_dl")
        hba1c = overrides.get("hba1c_pct")
        for lt in ips.lab_trajectories:
            tl = lt.test_name.lower()
            if creat is None and "creatinine" in tl and "egfr" not in tl and lt.values:
                creat = float(lt.values[-1][1])
            if hba1c is None and "hba1c" in tl and lt.values:
                hba1c = float(lt.values[-1][1])

        cond_text = " ".join(c.display.lower() for c in ips.active_conditions)
        results = [
            calc_egfr_ckd_epi_2021(serum_creatinine_mg_dl=creat, age_years=age, sex=sex),
            calc_cockcroft_gault_crcl(
                serum_creatinine_mg_dl=creat,
                age_years=age,
                weight_kg=overrides.get("weight_kg"),
                sex=sex,
            ),
            *calc_bmi_and_bsa(weight_kg=overrides.get("weight_kg"), height_cm=overrides.get("height_cm")),
            calc_eag_from_hba1c(hba1c_pct=hba1c),
            calc_map(systolic_mmhg=overrides.get("systolic_mmhg"), diastolic_mmhg=overrides.get("diastolic_mmhg")),
            calc_anion_gap(
                sodium_meq_l=overrides.get("sodium_meq_l"),
                chloride_meq_l=overrides.get("chloride_meq_l"),
                bicarbonate_meq_l=overrides.get("bicarbonate_meq_l"),
                albumin_g_dl=overrides.get("albumin_g_dl"),
            ),
            calc_corrected_calcium(
                total_calcium_mg_dl=overrides.get("total_calcium_mg_dl"),
                albumin_g_dl=overrides.get("albumin_g_dl"),
            ),
            calc_cha2ds2_vasc(
                age_years=age,
                sex=sex,
                congestive_heart_failure=bool(overrides.get("congestive_heart_failure", "heart failure" in cond_text)),
                hypertension=bool(overrides.get("hypertension", "hypertension" in cond_text)),
                diabetes=bool(overrides.get("diabetes", "diabetes" in cond_text)),
                stroke_tia_thromboembolism=bool(overrides.get("stroke_tia_thromboembolism", "stroke" in cond_text)),
                vascular_disease=bool(overrides.get("vascular_disease", "coronary" in cond_text or "vascular" in cond_text)),
            ),
            calc_has_bled(
                uncontrolled_hypertension=bool(overrides.get("uncontrolled_hypertension", False)),
                abnormal_renal_function=bool(overrides.get("abnormal_renal_function", "kidney" in cond_text or "ckd" in cond_text)),
                abnormal_liver_function=bool(overrides.get("abnormal_liver_function", "cirrhosis" in cond_text)),
                prior_stroke=bool(overrides.get("prior_stroke", "stroke" in cond_text)),
                bleeding_history=bool(overrides.get("bleeding_history", False)),
                labile_inr=bool(overrides.get("labile_inr", False)),
                age_years=age,
                bleeding_predisposing_drugs=bool(overrides.get("bleeding_predisposing_drugs", False)),
                alcohol_use=bool(overrides.get("alcohol_use", False)),
            ),
            calc_curb65(
                confusion=bool(overrides.get("confusion", False)),
                bun_mg_dl=overrides.get("bun_mg_dl"),
                respiratory_rate=overrides.get("respiratory_rate"),
                systolic_mmhg=overrides.get("systolic_mmhg"),
                diastolic_mmhg=overrides.get("diastolic_mmhg"),
                age_years=age,
            ),
        ]
        require_scope(conn, pid, "timeline:read")
        audit(conn, pid, "read-calculators")
        return {"patient_id": pid, "calculators": [r.model_dump(mode="json") for r in results]}

    @api.post("/v1/patients/{pid}/mcp")
    def handle_clinical_mcp(pid: str, body: dict[str, Any], owner=auth) -> dict[str, Any]:
        """Authenticated read-only Clinical MCP JSON-RPC 2.0 endpoint bound to PostgreSQL RLS."""
        from medai.mcp_server import ClinicalMcpServer, McpJsonRpcRequest

        conn, viewer = owner
        check(conn, pid)
        require_scope(conn, pid, "brief:read")
        req = McpJsonRpcRequest.model_validate(body)
        mem, rag, _ = _hydrate_patient_from_rls_conn(conn, pid, persist_projections=False)
        tk = ClinicalToolkit(
            ServerBoundScope(patient_id=pid, authorized_patient_ids={pid}, actor_id=viewer["id"]),
            memory=mem,
            rag=rag,
            catalog=_CATALOG,
        )
        server = ClinicalMcpServer(tk, catalog=_CATALOG)
        response = server.handle_request(req)
        require_scope(conn, pid, "brief:read")
        audit(conn, pid, "read-mcp", method=req.method, tool=req.params.get("name"))
        return response
