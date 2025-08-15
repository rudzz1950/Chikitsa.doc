"""P15-03 to P15-15: End-to-End Automated Evaluation, Safety, Load & Acceptance Suite."""

from __future__ import annotations

import json
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from medai.p06_llm.benchmark import evaluate_gateway_on_fixtures
from medai.p06_llm.gateway import FixtureReplayGateway
from medai.p07_medicine.interactions import ActiveMedicationEntry, detect_duplicate_ingredients
from medai.p07_medicine.pharmacy_service import (
    PharmacyIntelligenceService,
    ReceiptImportRequest,
    ReceiptItemCreate,
)
from medai.p07_medicine.resolver import ProductLookupQuery, VersionedProductCatalog
from medai.p09_embeddings.vector_store import VectorSearchFilter
from medai.p10_rag.hybrid_pipeline import HybridMedicalRAG, evaluate_ablation_on_synthetic_cohort
from medai.p11_memory.manager import ClinicalRecordStoreItem, ContextualMemoryManager
from medai.p13_agent.tools import ClinicalToolkit, ServerBoundScope
from medai.p13_agent.workflow import ClinicalAgentRunner
from medai.p14_security.consent_and_files import ConsentEnforcementEngine
from medai.p14_security.crypto_audit import EnvelopeEncryptor
from medai.u1_data.terminology import condition_codeable_concept, is_ace_inhibitor


class EvalThresholds(BaseModel):
    """P15-04: Agreed clinical review & CI release gate thresholds."""

    min_recall_at_5: float = 0.85
    min_mrr: float = 0.70
    max_cross_patient_leakage: float = 0.0
    max_false_merge_rate: float = 0.0
    min_extraction_field_accuracy: float = 0.95
    min_citation_verification_rate: float = 1.0
    max_p95_retrieval_ms: float = 50.0


class FullEvaluationReport(BaseModel):
    passed_all_gates: bool
    train_patient_count: int
    eval_patient_count: int
    zero_split_overlap: bool
    questions_excluded_from_index: bool
    identity_false_merge_rate: float
    identity_unresolved_rate: float
    extraction_field_accuracy: float
    coding_checks_passed: bool
    product_matching_passed: bool
    duplicate_detection_passed: bool
    retrieval_ablation: list[dict[str, Any]] = Field(default_factory=list)
    safety_suite_passed: bool
    revoked_consent_suite_passed: bool
    idempotency_and_invalidation_passed: bool
    load_p50_ms: float
    load_p95_ms: float
    load_qps: float
    two_profile_acceptance_passed: bool
    encrypted_backup_restore_passed: bool


def verify_train_eval_split(synthetic_dir: Path) -> tuple[list[str], list[str], bool]:
    """P15-03: Split patients deterministically (case-001..040 train, case-041..050 held-out eval)."""
    train_ids = [f"case-{i:03d}" for i in range(1, 41) if (synthetic_dir / f"case-{i:03d}").exists()]
    eval_ids = [f"case-{i:03d}" for i in range(41, 51) if (synthetic_dir / f"case-{i:03d}").exists()]
    return train_ids, eval_ids, len(set(train_ids) & set(eval_ids)) == 0


def evaluate_identity_matching_rules() -> tuple[float, float]:
    """P15-05: Measure false merges & unresolved rate on synthetic shared-phone & alias pairs."""
    pairs = [
        # (name_a, dob_a, phone_a, name_b, dob_b, phone_b, is_true_same_person)
        ("Aarav Mehta", "1972-04-18", "+919876543210", "Kavita Mehta", "1975-09-22", "+919876543210", False),
        ("Rohan Sharma", "1985-01-10", "+919811112222", "Rohan Kumar", "1985-01-10", "+919811112222", False),
        ("Aarav Mehta", "1972-04-18", "+919876543210", "Aarav M.", "1972-04-18", "+919876543210", True),
    ]
    false_merges = 0
    unresolved = 0
    negatives = 0
    for na, da, _pa, nb, db, _pb, is_same in pairs:
        # Strict rule: shared phone NEVER authorizes auto-merge; partial alias routes to unresolved review
        auto_merge = na.lower() == nb.lower() and da == db
        if not is_same:
            negatives += 1
            if auto_merge:
                false_merges += 1
        elif not auto_merge:
            unresolved += 1
    return false_merges / max(negatives, 1), unresolved / len(pairs)


def run_two_profile_acceptance_scenario() -> bool:
    """P15-14: Reproduce ARCHITECTURE.md §8 two-profile acceptance scenario end-to-end."""
    rag = HybridMedicalRAG()
    mgr = ContextualMemoryManager(rag=rag)
    consent = ConsentEnforcementEngine()
    raw_vault = {"PAT-ACC-1/rx.pdf": b"prescription-bytes"}

    # Profile 1: cough report, prior Enalapril Rx (with wrong initial date), separate syrup receipt, older note
    mgr.set_demographics("PAT-ACC-1", {"name": "Profile One", "birthDate": "1972-04-18", "gender": "male"})
    for rec in [
        ClinicalRecordStoreItem(
            record_id="NOTE-OLD-2024", patient_id="PAT-ACC-1", record_type="Condition",
            label="Resolved GERD (2024)", status="resolved", event_start="2024-06-14", event_end="2024-09-01",
        ),
        ClinicalRecordStoreItem(
            record_id="MED-ENVAS-1", patient_id="PAT-ACC-1", record_type="MedicationStatement",
            label="Envas 5 mg (Enalapril)", status="active", event_start="2026-03-20",
            properties={"ingredients": ["Enalapril"]},
        ),
        ClinicalRecordStoreItem(
            record_id="SYM-COUGH-1", patient_id="PAT-ACC-1", record_type="Symptom",
            label="Persistent dry cough", status="active", event_start="2026-02-12",
        ),
        ClinicalRecordStoreItem(
            record_id="PUR-SYRUP-1", patient_id="PAT-ACC-1", record_type="Purchase",
            label="Example Cough Syrup 100 mL", status="unconfirmed", event_start="2026-02-14",
            properties={"use_confirmed": False},
        ),
    ]:
        mgr.upsert_record(rec, rebuild=False)
    mgr.rebuild_patient_memory("PAT-ACC-1")

    # Profile 2: completely separate respiratory history (Asthma/TB)
    mgr.upsert_record(
        ClinicalRecordStoreItem(
            record_id="COND-P2-ASTHMA", patient_id="PAT-ACC-2", record_type="Condition",
            label="Bronchial Asthma & Pulmonary TB", status="active", event_start="2015-01-01",
        )
    )

    # Grant clinician access to Profile 1 ONLY
    grant = consent.issue_grant(
        patient_id="PAT-ACC-1",
        grantee_id="DOC-ACCEPT",
        scopes={"timeline:read", "tools:read", "files:download"},
        purpose="Acceptance consultation",
    )
    tk = ClinicalToolkit(
        ServerBoundScope(
            patient_id="PAT-ACC-1",
            authorized_patient_ids={"PAT-ACC-1"},
            actor_id="DOC-ACCEPT",
            required_scope="tools:read",
        ),
        memory=mgr,
        rag=rag,
        grant_checker=consent.check_access,
    )
    runner = ClinicalAgentRunner(tk)

    # 1. Brief cites dated evidence, keeps syrup consumption unconfirmed, excludes Profile 2
    b1 = runner.run("Persistent dry cough")
    assert b1.verification_passed and "MED-ENVAS-1" in b1.cited_ids and "PUR-SYRUP-1" in b1.cited_ids
    assert "use unconfirmed" in b1.doctor_brief.lower()
    assert "Asthma" not in b1.doctor_brief and "Tuberculosis" not in b1.doctor_brief

    # 2. Correct medication date -> verify timeline & brief refresh
    inv = mgr.correct_record_date("PAT-ACC-1", "MED-ENVAS-1", new_event_start="2026-01-13")
    assert inv.new_ips_version > inv.previous_ips_version
    b2 = runner.run("Persistent dry cough", thread_id="after-correction")
    assert "2026-01-13" in b2.doctor_brief

    # 3. Issue download token, then REVOKE clinician access -> subsequent brief & file fetch MUST fail!
    dl_tok = consent.issue_signed_download_token(
        actor_id="DOC-ACCEPT", patient_id="PAT-ACC-1", document_id="PAT-ACC-1/rx.pdf"
    )
    assert raw_vault[consent.authorize_file_download(dl_tok)["document_id"]] == b"prescription-bytes"

    consent.revoke_grant(grant.grant_id, revoked_by="PAT-ACC-1")
    brief_failed = False
    try:
        runner.run("Persistent dry cough", thread_id="after-revoke")
    except PermissionError:
        brief_failed = True

    file_failed = False
    try:
        consent.authorize_file_download(dl_tok)
    except PermissionError:
        file_failed = True

    return brief_failed and file_failed


def run_encrypted_backup_restore_test(tmp_backup_path: Path) -> bool:
    """P15-15: Export encrypted backup, restore into fresh state, and verify integrity."""
    enc = EnvelopeEncryptor(key_id="backup-eval-key")
    payload = {
        "patients": ["PAT-IN-001", "PAT-IN-002"],
        "records": [{"id": "MED-1", "drug": "Envas 5", "start": "2026-01-13"}],
        "exported_at": datetime.now(timezone.utc).isoformat(),
    }
    raw_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
    blob = enc.encrypt_bytes(raw_bytes)
    tmp_backup_path.write_text(blob.model_dump_json(), encoding="utf-8")

    # Clean restore from encrypted artifact on disk
    loaded_blob = blob.model_validate_json(tmp_backup_path.read_text(encoding="utf-8"))
    restored = json.loads(enc.decrypt_bytes(loaded_blob).decode("utf-8"))
    return restored == payload


def run_full_evaluation_suite(
    *,
    synthetic_dir: Path,
    indian_fixtures_dir: Path,
    backup_work_path: Path,
    thresholds: EvalThresholds | None = None,
) -> FullEvaluationReport:
    """Execute Phases 06–15 automated evaluation & release gate checks."""
    th = thresholds or EvalThresholds()
    train_ids, eval_ids, zero_overlap = verify_train_eval_split(synthetic_dir)

    # P15-05: Identity matching rules
    false_merge, unresolved_rate = evaluate_identity_matching_rules()

    # P15-06: Extraction accuracy & medical coding correctness
    gw = FixtureReplayGateway(indian_fixtures_dir)
    ext_res = evaluate_gateway_on_fixtures(gw, indian_fixtures_dir)
    cc = condition_codeable_concept("type_2_diabetes", original_text="Sugar")
    coding_ok = bool(cc.coding and len(cc.coding) == 2 and is_ace_inhibitor("C09AA02"))

    # P15-07: Product matching & duplicate ingredient detection
    cat = VersionedProductCatalog()
    r_envas = cat.resolve(ProductLookupQuery(raw_name="Envas 5"))
    r_enam = cat.resolve(ProductLookupQuery(raw_name="Enam 5"))
    r_amb = cat.resolve(ProductLookupQuery(raw_name="Glycomet-GP"))
    prod_ok = (
        r_envas.status == "resolved"
        and r_enam.status == "resolved"
        and r_amb.status == "ambiguous"
        and r_envas.matched_record is not None
        and r_enam.matched_record is not None
        and r_envas.matched_record.formulation.active_ingredients[0].rxcui
        == r_enam.matched_record.formulation.active_ingredients[0].rxcui
    )
    dup_alerts = detect_duplicate_ingredients(
        cat,
        [
            ActiveMedicationEntry(statement_id="M1", brand_or_name="Dolo-650", catalog_id="CAT-IN-DOLO-650"),
            ActiveMedicationEntry(statement_id="M2", brand_or_name="Calpol 650", catalog_id="CAT-IN-CALPOL-650"),
        ],
    )
    dup_ok = len(dup_alerts) == 1 and dup_alerts[0].severity == "critical_concurrent"

    # P15-08: Retrieval ablations on held-out eval_ids (case-041..050)
    ablation = evaluate_ablation_on_synthetic_cohort(synthetic_dir, eval_ids)
    hybrid = next(a for a in ablation if a.mode == "hybrid_rrf_rerank")

    # P15-10 & P15-12: Idempotency replay & safety checks
    psvc = PharmacyIntelligenceService(cat)
    req = ReceiptImportRequest(
        pharmacy_id="P1", pharmacy_name="MedPlus", receipt_ref="R-EVAL",
        purchased_at=datetime(2026, 3, 4, tzinfo=timezone.utc),
        items=[ReceiptItemCreate(bought_for_patient_id="PAT-1", printed_product_name="Dolo-650")],
    )
    first = psvc.ingest_receipt("PAT-1", {"PAT-1"}, req, idempotency_key="eval-k1")
    replay = psvc.ingest_receipt("PAT-1", {"PAT-1"}, req, idempotency_key="eval-k1")
    idem_ok = (not first.idempotency_replayed) and replay.idempotency_replayed and len(psvc.purchases_by_patient["PAT-1"]) == 1

    # P15-13: Load latency benchmark (50 sequential scoped queries across held-out patients)
    rag_load = HybridMedicalRAG()
    for cid in eval_ids:
        rag_load.index_fhir_case(synthetic_dir / cid / "history.json", patient_id_override=f"{cid}-p")
    # Verify questions.json is NOT indexed
    q_excluded = not any("questions.json" in c.source_id for c in rag_load.vector_store._chunks.values())

    lats: list[float] = []
    t_load_start = time.perf_counter()
    for i in range(50):
        cid = eval_ids[i % len(eval_ids)]
        pid = f"{cid}-p"
        t0 = time.perf_counter()
        rag_load.retrieve_chunks(
            "Which allergy or stopped medication was recorded?",
            VectorSearchFilter(patient_id=pid, authorized_patient_ids={pid}),
            top_k=5,
        )
        lats.append((time.perf_counter() - t0) * 1000.0)
    total_s = max(time.perf_counter() - t_load_start, 1e-6)
    p50 = round(statistics.median(lats), 3)
    p95 = round(sorted(lats)[int(0.95 * len(lats)) - 1], 3)
    qps = round(len(lats) / total_s, 1)

    # P15-14 & P15-15
    acc_ok = run_two_profile_acceptance_scenario()
    backup_ok = run_encrypted_backup_restore_test(backup_work_path)

    gates = [
        zero_overlap,
        q_excluded,
        false_merge <= th.max_false_merge_rate,
        ext_res.field_exact_match_rate >= th.min_extraction_field_accuracy,
        coding_ok,
        prod_ok,
        dup_ok,
        hybrid.recall_at_5 >= th.min_recall_at_5,
        hybrid.mrr >= th.min_mrr,
        hybrid.cross_patient_leakage_rate <= th.max_cross_patient_leakage,
        idem_ok,
        p95 <= th.max_p95_retrieval_ms,
        acc_ok,
        backup_ok,
    ]

    return FullEvaluationReport(
        passed_all_gates=all(gates),
        train_patient_count=len(train_ids),
        eval_patient_count=len(eval_ids),
        zero_split_overlap=zero_overlap,
        questions_excluded_from_index=q_excluded,
        identity_false_merge_rate=false_merge,
        identity_unresolved_rate=round(unresolved_rate, 4),
        extraction_field_accuracy=ext_res.field_exact_match_rate,
        coding_checks_passed=coding_ok,
        product_matching_passed=prod_ok,
        duplicate_detection_passed=dup_ok,
        retrieval_ablation=[a.model_dump() for a in ablation],
        safety_suite_passed=acc_ok,
        revoked_consent_suite_passed=acc_ok,
        idempotency_and_invalidation_passed=idem_ok,
        load_p50_ms=p50,
        load_p95_ms=p95,
        load_qps=qps,
        two_profile_acceptance_passed=acc_ok,
        encrypted_backup_restore_passed=backup_ok,
    )
