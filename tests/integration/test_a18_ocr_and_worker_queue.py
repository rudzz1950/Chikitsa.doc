"""A18 integration tests: expanded multi-page, multilingual, handwritten OCR evaluation
AND partial-document LLM fallback / model-failure / human-escalation through backend.worker."""

from __future__ import annotations

import io
import os
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from backend.db import database, migrate
from backend.evaluate_scans import evaluate as evaluate_scans
from backend.extract import extract
from backend.main import create_app
from backend.worker import run as run_worker_job
from medai.p06_llm.gateway import (
    InferenceMetrics,
    InferenceRequest,
    InferenceResponse,
    ModelTimeoutError,
)


def _make_partial_rx_pdf() -> bytes:
    """Create a realistic partial OPD PDF containing BOTH a clearly parseable Rx line
    AND an illegible/missed clinical line that must never be silently dropped."""
    buf = io.BytesIO()
    pdf = Canvas(buf, pagesize=(500, 260))
    pdf.setFont("Helvetica", 12)
    pdf.drawString(30, 220, "Visit Date: 14-03-2026")
    pdf.drawString(30, 190, "Rx:")
    pdf.drawString(30, 160, "1. Tab. Envas 5 mg (Enalapril) 1-0-0 x 30 days")
    pdf.drawString(30, 130, "2. Glycomet-GP ??? (illegible dose) BD x 30 days")
    pdf.save()
    return buf.getvalue()


def test_a18_partial_document_preserves_recognized_and_missed_rows() -> None:
    cands = extract(_make_partial_rx_pdf(), "application/pdf")
    kinds = [c["kind"] for c in cands]
    assert "MedicationRequest" in kinds
    assert "Unclassified" in kinds
    med = next(c for c in cands if c["kind"] == "MedicationRequest")
    missed = next(c for c in cands if c["kind"] == "Unclassified")
    assert med["fields"]["name"] == "Envas"
    assert med["fields"]["strength"] == "5 mg"
    assert missed["confidence"] < 0.8
    assert "unrecognized clinical row" in missed["missing"]


def test_a18_expanded_scan_evaluation_multipage_multilingual_handwritten() -> None:
    report = evaluate_scans()
    cats = report["by_category"]
    assert "rendered_scan_clean" in cats
    assert "rendered_scan_degraded" in cats
    assert "multipage_date_isolation" in cats
    assert "multilingual_hindi_english" in cats
    assert "simulated_handwritten_scan" in cats

    # Multi-page date isolation must have 100% exact field accuracy & zero unit errors
    mp = cats["multipage_date_isolation"]
    assert mp["exact_fields"] == mp["expected_fields"]
    assert mp["unit_errors"] == 0

    # Clean rendered scans should recover spacing with zero unit errors
    clean = cats["rendered_scan_clean"]
    assert clean["unit_errors"] == 0
    assert clean["exact_fields"] >= clean["expected_fields"] - 2

    # Multilingual Hindi/English PDFs (when Devanagari font installed) extract & flag for review
    ml = cats["multilingual_hindi_english"]
    assert ml["flagged_for_review"] == ml["cases"]
    if Path(r"C:\Windows\Fonts\Nirmala.ttc").is_file():
        assert ml["exact_fields"] == ml["expected_fields"]
        assert ml["unit_errors"] == 0

    # Simulated handwritten scans must produce zero unit errors and report metrics honestly
    hw = cats["simulated_handwritten_scan"]
    assert hw["cases"] == 3
    assert hw["unit_errors"] == 0
    if Path(r"C:\Windows\Fonts\segoesc.ttf").is_file():
        assert hw["flagged_for_review"] == hw["cases"]


class _SuccessMockGateway:
    model_id = "mock-medgemma-4b"

    def extract_structured(self, request: InferenceRequest) -> InferenceResponse:
        return InferenceResponse(
            parsed={
                "medications": [
                    {
                        "brand_or_drug_name": {
                            "value": "Glycomet-GP",
                            "raw_text": "Glycomet-GP ???",
                            "confidence": 0.62,
                            "status": "uncertain",
                        },
                        "strength": {
                            "value": None,
                            "raw_text": "???",
                            "confidence": 0.15,
                            "status": "illegible",
                        },
                        "frequency_pattern": {
                            "value": "BD",
                            "raw_text": "BD",
                            "confidence": 0.85,
                            "status": "extracted",
                        },
                    }
                ]
            },
            metrics=InferenceMetrics(
                model_id=self.model_id,
                provider="mock",
                prompt_version="1.0.0",
                latency_ms=12.5,
                prompt_tokens_est=100,
                completion_tokens_est=40,
                attempts=1,
                schema_valid=True,
            ),
        )


class _FailingGateway:
    model_id = "failing-ollama-mock"

    def extract_structured(self, request: InferenceRequest) -> InferenceResponse:
        raise ModelTimeoutError("Simulated local LLM timeout")


@pytest.mark.skipif(
    not (os.getenv("TEST_MEDAI_ADMIN_URL") and os.getenv("TEST_MEDAI_API_URL")),
    reason="Dedicated Postgres URLs required",
)
def test_a18_worker_queue_partial_doc_llm_fallback_failure_and_human_escalation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise partial document (recognized + missed row), LLM fallback success, LLM timeout
    graceful degradation, and mandatory human review through backend.worker.run()."""
    monkeypatch.setenv("MEDAI_VAULT", str(tmp_path / "vault"))
    monkeypatch.setattr("backend.documents.quarantine", lambda raw: None)
    admin_db = database(os.environ["TEST_MEDAI_ADMIN_URL"])
    with admin_db.begin() as c:
        migrate(c)
    try:
        with TestClient(create_app(os.environ["TEST_MEDAI_API_URL"])) as client:
            reg = client.post(
                "/v1/register", json={"name": "A18 Queue Patient", "phone": "+919800004001"}
            ).json()
            pid = reg["patient_id"]
            h = {"Authorization": f"Bearer {reg['access_token']}"}
            pdf_bytes = _make_partial_rx_pdf()

            # 1. Worker with working LLM fallback: recognized row preserved + missed row escalated
            monkeypatch.setattr("backend.worker._configured_llm_gateway", lambda: _SuccessMockGateway())
            up1 = client.post(
                f"/v1/patients/{pid}/documents?consent=true",
                headers={**h, "content-type": "application/pdf"},
                content=pdf_bytes,
            )
            assert up1.status_code == 202
            jid1 = up1.json()["id"]
            run_worker_job(admin_db, UUID(jid1), "extract")
            job1 = client.get(f"/v1/jobs/{jid1}", headers=h).json()
            assert job1["state"] == "review"
            assert len(job1["candidates"]) == 2
            names = [c["fields"].get("name") for c in job1["candidates"]]
            assert "Envas" in names and "Glycomet-GP" in names
            llm_cand = next(c for c in job1["candidates"] if c["fields"].get("name") == "Glycomet-GP")
            assert "strength" in llm_cand["missing"]

            # Blindly accepting the low-confidence / missing-strength LLM candidate MUST fail (422)
            bad_review = client.post(
                f"/v1/jobs/{jid1}/review",
                headers=h,
                json={
                    "revision": job1["revision"],
                    "decisions": [
                        {"index": 0, "accept": True, "day": "2026-03-14"},
                        {"index": 1, "accept": True, "day": "2026-03-14"},
                    ],
                },
            )
            assert bad_review.status_code == 422

            # Human correction on candidate 1 succeeds and commits both cleanly!
            ok_review = client.post(
                f"/v1/jobs/{jid1}/review",
                headers=h,
                json={
                    "revision": job1["revision"],
                    "decisions": [
                        {"index": 0, "accept": True, "day": "2026-03-14"},
                        {
                            "index": 1,
                            "accept": True,
                            "day": "2026-03-14",
                            "corrected_text": "Glycomet-GP 1 (Glimepiride 1mg + Metformin 500mg)",
                        },
                    ],
                },
            )
            assert ok_review.status_code == 200
            assert len(ok_review.json()["accepted"]) == 2

            # 2. Worker with FAILING LLM gateway (timeout): degrades gracefully to deterministic
            # OCR candidates for human review without dropping the recognized row or crashing!
            buf2 = io.BytesIO()
            pdf2 = Canvas(buf2, pagesize=(500, 260))
            pdf2.setFont("Helvetica", 12)
            pdf2.drawString(30, 220, "Visit Date: 15-03-2026")
            pdf2.drawString(30, 190, "Rx:")
            pdf2.drawString(30, 160, "1. Tab. Dolo-650 650 mg SOS x 5 days")
            pdf2.drawString(30, 130, "2. Syrup ??? 10 ml BD")
            pdf2.save()
            pdf2_bytes = buf2.getvalue()

            monkeypatch.setattr("backend.worker._configured_llm_gateway", lambda: _FailingGateway())
            up2 = client.post(
                f"/v1/patients/{pid}/documents?consent=true",
                headers={**h, "content-type": "application/pdf"},
                content=pdf2_bytes,
            )
            assert up2.status_code == 202
            jid2 = up2.json()["id"]
            run_worker_job(admin_db, UUID(jid2), "extract")
            job2 = client.get(f"/v1/jobs/{jid2}", headers=h).json()
            assert job2["state"] == "review"
            assert any(c["kind"] == "MedicationRequest" and c["fields"]["name"] == "Dolo-650" for c in job2["candidates"])
            assert any(c["kind"] == "Unclassified" for c in job2["candidates"])

            # Human accepts recognized row 0 and rejects unclassified row 1
            rev2 = client.post(
                f"/v1/jobs/{jid2}/review",
                headers=h,
                json={
                    "revision": job2["revision"],
                    "decisions": [
                        {"index": 0, "accept": True, "day": "2026-03-15"},
                        {"index": 1, "accept": False},
                    ],
                },
            )
            assert rev2.status_code == 200
            assert len(rev2.json()["accepted"]) == 1
    finally:
        admin_db.dispose()
