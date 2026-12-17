"""P06-03 & P06-06: Tokenizer Behavior, Context Limits & Held-Out Extraction Model Comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import tiktoken
from pydantic import BaseModel

from medai.p06_llm.gateway import GatewayError, InferenceRequest, ModelGateway
from medai.p06_llm.prompts import ExtractionDocType


class TokenizerReport(BaseModel):
    encoding_name: str
    sample_count: int
    avg_tokens_per_word_general: float
    avg_tokens_per_word_medical: float
    medical_fertility_ratio: float
    per_term_tokens: dict[str, int]


def analyze_medical_tokenizer(encoding_name: str = "cl100k_base") -> TokenizerReport:
    """Measure subword fragmentation on Indian brand names, LOINC/ICD-10 codes, and clinical terms."""
    enc = tiktoken.get_encoding(encoding_name)
    general_phrases = [
        "The patient came to the clinic yesterday with a mild headache and took rest.",
        "Please return after six weeks for a regular follow up appointment.",
    ]
    medical_terms = [
        "Glycomet-GP",
        "Enalapril",
        "Glimepiride",
        "Dextromethorphan",
        "Chlorpheniramine",
        "Pantoprazole",
        "Domperidone",
        "HbA1c",
        "4548-4",
        "E11.9",
        "44054006",
        "C09AA02",
        "mL/min/1.73m2",
        "Gastroesophageal",
        "Hyperkalemia",
    ]

    gen_words = sum(len(p.split()) for p in general_phrases)
    gen_tokens = sum(len(enc.encode(p)) for p in general_phrases)
    per_term = {term: len(enc.encode(term)) for term in medical_terms}
    med_avg = sum(per_term.values()) / len(medical_terms)
    gen_avg = gen_tokens / max(gen_words, 1)

    return TokenizerReport(
        encoding_name=encoding_name,
        sample_count=len(medical_terms),
        avg_tokens_per_word_general=round(gen_avg, 3),
        avg_tokens_per_word_medical=round(med_avg, 3),
        medical_fertility_ratio=round(med_avg / max(gen_avg, 0.001), 2),
        per_term_tokens=per_term,
    )


def _flatten_extracted_fields(obj: Any, prefix: str = "") -> dict[str, dict[str, Any]]:
    """Recursively collect every ExtractedField leaf (`status`, `value`, `confidence`) for scoring."""
    found: dict[str, dict[str, Any]] = {}
    if isinstance(obj, dict):
        if {"status", "confidence"}.issubset(obj.keys()) and "value" in obj:
            found[prefix] = obj
            return found
        for k, v in obj.items():
            child_prefix = f"{prefix}.{k}" if prefix else k
            found.update(_flatten_extracted_fields(v, child_prefix))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            found.update(_flatten_extracted_fields(item, f"{prefix}[{idx}]"))
    return found


class ModelBenchmarkResult(BaseModel):
    model_id: str
    cases_evaluated: int
    schema_pass_rate: float
    field_exact_match_rate: float
    abstention_accuracy: float  # % of MISSING/ILLEGIBLE fields correctly NOT hallucinated
    hallucination_count: int
    avg_latency_ms: float
    total_prompt_tokens: int
    total_completion_tokens: int
    peak_vram_mb: int | None = None


HELD_OUT_FIXTURE_CASES: list[tuple[str, ExtractionDocType]] = [
    ("opd_prescription_apollo_2026_01", "opd_prescription"),
    ("lab_report_lalpath_2025_11", "lab_report"),
    ("pharmacy_receipt_medplus_2026_03", "pharmacy_receipt"),
    ("pack_label_example_syrup", "medicine_pack"),
    ("opd_prescription_ambiguous_glycomet", "opd_prescription"),
]


def _extract_fixture_inputs(
    fixtures_dir: Path,
    fixture_key: str,
    *,
    include_images: bool = False,
) -> tuple[str | None, list[Path]]:
    """Load real text (PyMuPDF / RapidOCR) and optional image path for live LLM gateways."""
    pdf_path = fixtures_dir / f"{fixture_key}.pdf"
    png_path = fixtures_dir / f"{fixture_key}.png"
    if pdf_path.is_file():
        import pymupdf

        with pymupdf.open(pdf_path) as doc:
            text = "\n".join(page.get_text("text") for page in doc).strip()
        return text or None, []
    if png_path.is_file():
        images = [png_path] if include_images else []
        try:
            from backend.extract import lines as extract_lines

            ocr_rows = list(extract_lines(png_path.read_bytes(), "image/png"))
            text = "\n".join(row[2] for row in ocr_rows).strip()
        except (OSError, ValueError, RuntimeError, ImportError):
            text = None
        return text or None, images
    return None, []


def _query_gpu_vram_used_mb() -> int | None:
    import subprocess

    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            return int(float(out.stdout.strip().splitlines()[0].strip()))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def evaluate_gateway_on_fixtures(
    gateway: ModelGateway,
    fixtures_dir: Path,
    cases: list[tuple[str, ExtractionDocType]] = HELD_OUT_FIXTURE_CASES,
    *,
    include_images: bool = False,
    timeout_seconds: float = 90.0,
    max_retries: int = 1,
) -> ModelBenchmarkResult:
    """Score any ModelGateway against saved Indian extraction fixtures (field accuracy + hallucination check)."""
    from medai.p06_llm.gateway import FixtureReplayGateway

    is_replay = isinstance(gateway, FixtureReplayGateway)
    schema_passes = 0
    total_fields = 0
    exact_matches = 0
    abstain_expected = 0
    abstain_correct = 0
    hallucinations = 0
    latencies: list[float] = []
    prompt_tokens = 0
    completion_tokens = 0
    peak_vram: int | None = None

    for fixture_key, doc_type in cases:
        expected_path = fixtures_dir / f"{fixture_key}.expected.json"
        expected = json.loads(expected_path.read_text(encoding="utf-8"))
        doc_text: str | None = None
        img_paths: list[Path] = []
        if not is_replay:
            doc_text, img_paths = _extract_fixture_inputs(
                fixtures_dir, fixture_key, include_images=include_images
            )
        req = InferenceRequest(
            doc_type=doc_type,
            document_text=doc_text,
            image_paths=img_paths,
            fixture_key=fixture_key,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        try:
            resp = gateway.extract_structured(req)
        except GatewayError:
            continue

        if not is_replay:
            used_mb = _query_gpu_vram_used_mb()
            if used_mb is not None:
                peak_vram = max(peak_vram or 0, used_mb)

        schema_passes += int(resp.metrics.schema_valid)
        latencies.append(resp.metrics.latency_ms)
        prompt_tokens += resp.metrics.prompt_tokens_est
        completion_tokens += resp.metrics.completion_tokens_est

        exp_fields = _flatten_extracted_fields(expected)
        pred_fields = _flatten_extracted_fields(resp.parsed)

        for key, exp_f in exp_fields.items():
            total_fields += 1
            pred_f = pred_fields.get(key)
            if exp_f["status"] in {"missing", "illegible"}:
                abstain_expected += 1
                if pred_f and pred_f.get("value") is None and pred_f.get("status") in {"missing", "illegible"}:
                    abstain_correct += 1
                    exact_matches += 1
                else:
                    hallucinations += 1
            elif pred_f and pred_f.get("value") == exp_f.get("value"):
                exact_matches += 1

    n = max(len(cases), 1)
    return ModelBenchmarkResult(
        model_id=gateway.model_id,
        cases_evaluated=len(cases),
        schema_pass_rate=round(schema_passes / n, 4),
        field_exact_match_rate=round(exact_matches / max(total_fields, 1), 4),
        abstention_accuracy=round(abstain_correct / max(abstain_expected, 1), 4),
        hallucination_count=hallucinations,
        avg_latency_ms=round(sum(latencies) / max(len(latencies), 1), 2),
        total_prompt_tokens=prompt_tokens,
        total_completion_tokens=completion_tokens,
        peak_vram_mb=peak_vram,
    )
