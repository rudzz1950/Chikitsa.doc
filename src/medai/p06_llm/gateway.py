"""P06-02 & P06-05: Replaceable Model Gateway with Normalized Errors, Timeouts, Retries & PHI Redaction."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Protocol, TypeVar

import httpx
from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from medai.p06_llm.prompts import (
    SCHEMA_BY_DOC_TYPE,
    ExtractionDocType,
    build_schema_constrained_messages,
)

logger = logging.getLogger(__name__)
TModel = TypeVar("TModel", bound=BaseModel)

# Redaction patterns ensuring prompts, tokens, phones, emails & patient IDs never enter logs
_REDACT_PATTERNS = [
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.IGNORECASE), "Bearer [REDACTED]"),
    (re.compile(r"\+[1-9][0-9\-\s]{7,16}"), "[REDACTED_PHONE]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"\bPAT-[A-Z0-9\-]+\b"), "[REDACTED_PATIENT_ID]"),
    (re.compile(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b"), "[REDACTED_ABHA_ID]"),
]


def redact_for_logs(text: str) -> str:
    """Strip sensitive tokens, contact details, Indian IDs, and patient names before emitting any log message."""
    from medai.p14_security.phi_deid import deidentify_clinical_text

    out = deidentify_clinical_text(text).redacted_text
    for pattern, replacement in _REDACT_PATTERNS:
        out = pattern.sub(replacement, out)
    return out


# =============================================================================
# Normalized Error Hierarchy (P06-05)
# =============================================================================
class GatewayError(RuntimeError):
    """Base error for all LLM gateway failures."""

    def __init__(self, code: str, message: str, retryable: bool = False) -> None:
        super().__init__(redact_for_logs(message))
        self.code = code
        self.retryable = retryable


class ModelUnavailableError(GatewayError):
    def __init__(self, message: str) -> None:
        super().__init__("MODEL_UNAVAILABLE", message, retryable=True)


class ModelTimeoutError(GatewayError):
    def __init__(self, message: str) -> None:
        super().__init__("MODEL_TIMEOUT", message, retryable=True)


class ContextBudgetExceededError(GatewayError):
    def __init__(self, message: str) -> None:
        super().__init__("CONTEXT_BUDGET_EXCEEDED", message, retryable=False)


class SchemaValidationFailure(GatewayError):
    def __init__(self, message: str, validation_errors: list[str] | None = None) -> None:
        super().__init__("SCHEMA_VALIDATION_FAILED", message, retryable=True)
        self.validation_errors = validation_errors or []


# =============================================================================
# Typed Gateway Request / Response Models
# =============================================================================
class InferenceRequest(BaseModel):
    doc_type: ExtractionDocType
    prompt_version: str = "1.0.0"
    document_text: str | None = None
    image_paths: list[Path] = Field(default_factory=list)
    fixture_key: str | None = None  # Used only by FixtureReplayGateway
    max_tokens: int = 1400
    temperature: float = 0.0
    timeout_seconds: float = 45.0
    max_retries: int = 2


class InferenceMetrics(BaseModel):
    model_id: str
    provider: str
    prompt_version: str
    latency_ms: float
    prompt_tokens_est: int
    completion_tokens_est: int
    attempts: int
    schema_valid: bool


class InferenceResponse(BaseModel):
    parsed: dict[str, Any]
    metrics: InferenceMetrics


class ModelGateway(Protocol):
    model_id: str

    def extract_structured(self, request: InferenceRequest) -> InferenceResponse: ...


def preprocess_image_for_vlm(image_path: Path, max_dim: int = 896) -> str:
    """Resize and RGB-normalize an image to keep vision patch tokens within 4GB VRAM budget."""
    with Image.open(image_path) as img:
        rgb = img.convert("RGB")
        rgb.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=88)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def _extract_json_block(raw_text: str) -> str:
    raw_text = raw_text.strip()
    if raw_text.startswith("```"):
        lines = raw_text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        raw_text = "\n".join(lines).strip()
    return raw_text


def _estimate_tokens(text: str) -> int:
    return max(1, int(len(text) / 3.8))


class OllamaModelGateway:
    """Private local Ollama gateway using native `/api/chat` + JSON-schema constrained decoding."""

    def __init__(
        self,
        model_id: str = "medgemma-4b-it:q4_k_m",
        base_url: str = "http://localhost:11434",
        num_ctx: int = 4096,
        keep_alive: str = "5m",
    ) -> None:
        self.model_id = model_id
        self.base_url = base_url.rstrip("/")
        self.num_ctx = num_ctx
        self.keep_alive = keep_alive

    def extract_structured(self, request: InferenceRequest) -> InferenceResponse:
        tpl, messages = build_schema_constrained_messages(
            doc_type=request.doc_type,
            document_text=request.document_text,
            version=request.prompt_version,
        )
        prompt_tokens_est = sum(_estimate_tokens(m["content"]) for m in messages) + 256 * len(request.image_paths)
        if prompt_tokens_est + request.max_tokens > self.num_ctx:
            raise ContextBudgetExceededError(
                f"Estimated tokens ({prompt_tokens_est + request.max_tokens}) exceed num_ctx ({self.num_ctx})."
            )

        encoded_images = [preprocess_image_for_vlm(p) for p in request.image_paths]
        if encoded_images:
            messages[-1]["images"] = encoded_images  # type: ignore[assignment]

        target_cls = SCHEMA_BY_DOC_TYPE[request.doc_type]
        schema = tpl.output_json_schema()

        start = time.perf_counter()
        last_error: GatewayError | None = None

        for attempt in range(1, request.max_retries + 2):
            try:
                payload = {
                    "model": self.model_id,
                    "messages": messages,
                    "format": schema,
                    "stream": False,
                    "keep_alive": self.keep_alive,
                    "options": {
                        "temperature": request.temperature,
                        "repeat_penalty": 1.15,
                        "num_ctx": self.num_ctx,
                        "num_predict": request.max_tokens,
                    },
                }
                resp = httpx.post(
                    f"{self.base_url}/api/chat",
                    json=payload,
                    timeout=request.timeout_seconds,
                )
                if resp.status_code >= 500 or resp.status_code == 404:
                    raise ModelUnavailableError(
                        f"Ollama returned HTTP {resp.status_code} for model {self.model_id}"
                    )
                resp.raise_for_status()
                body = resp.json()
                raw_content = body.get("message", {}).get("content", "")
                parsed_obj = target_cls.model_validate_json(_extract_json_block(raw_content))
                latency_ms = (time.perf_counter() - start) * 1000.0
                return InferenceResponse(
                    parsed=parsed_obj.model_dump(mode="json"),
                    metrics=InferenceMetrics(
                        model_id=self.model_id,
                        provider="ollama",
                        prompt_version=tpl.version,
                        latency_ms=round(latency_ms, 2),
                        prompt_tokens_est=int(body.get("prompt_eval_count", prompt_tokens_est)),
                        completion_tokens_est=int(body.get("eval_count", _estimate_tokens(raw_content))),
                        attempts=attempt,
                        schema_valid=True,
                    ),
                )
            except httpx.TimeoutException as exc:
                last_error = ModelTimeoutError(f"Ollama request timed out after {request.timeout_seconds}s: {exc}")
            except httpx.ConnectError as exc:
                last_error = ModelUnavailableError(f"Ollama unreachable at {self.base_url}: {exc}")
            except (ValidationError, json.JSONDecodeError) as exc:
                err_text = str(exc)[:400]
                last_error = SchemaValidationFailure(
                    f"Model output failed {target_cls.__name__} schema validation",
                    validation_errors=[err_text],
                )
                # Append targeted repair prompt for bounded retry (never logging PHI)
                messages.append(
                    {
                        "role": "user",
                        "content": f"Your previous JSON failed schema validation: {err_text}. Return corrected JSON only.",
                    }
                )

            if attempt <= request.max_retries and last_error and last_error.retryable:
                backoff = min(2.0 ** (attempt - 1) * 0.25, 2.0)
                logger.warning("Gateway retry %d (%s) after %.2fs", attempt, last_error.code, backoff)
                time.sleep(backoff)
            else:
                break

        assert last_error is not None
        raise last_error


class LlamaCppServerGateway:
    """Private local llama.cpp server gateway (`/v1/chat/completions` + JSON-schema grammar)."""

    def __init__(
        self,
        model_id: str = "qwen2.5-0.5b-instruct-q4_k_m",
        base_url: str = "http://127.0.0.1:18088",
        num_ctx: int = 4096,
    ) -> None:
        self.model_id = model_id
        self.base_url = base_url.rstrip("/")
        self.num_ctx = num_ctx

    def extract_structured(self, request: InferenceRequest) -> InferenceResponse:
        tpl, messages = build_schema_constrained_messages(
            doc_type=request.doc_type,
            document_text=request.document_text,
            version=request.prompt_version,
        )
        prompt_tokens_est = sum(_estimate_tokens(m["content"]) for m in messages)
        if prompt_tokens_est + request.max_tokens > self.num_ctx:
            raise ContextBudgetExceededError(
                f"Estimated tokens ({prompt_tokens_est + request.max_tokens}) exceed num_ctx ({self.num_ctx})."
            )

        target_cls = SCHEMA_BY_DOC_TYPE[request.doc_type]
        schema = tpl.output_json_schema()

        start = time.perf_counter()
        last_error: GatewayError | None = None

        for attempt in range(1, request.max_retries + 2):
            try:
                payload = {
                    "model": self.model_id,
                    "messages": messages,
                    "temperature": request.temperature,
                    "repeat_penalty": 1.15,
                    "max_tokens": request.max_tokens,
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {
                            "name": target_cls.__name__,
                            "strict": True,
                            "schema": schema,
                        },
                    },
                }
                resp = httpx.post(
                    f"{self.base_url}/v1/chat/completions",
                    json=payload,
                    timeout=request.timeout_seconds,
                )
                if resp.status_code >= 500 or resp.status_code == 404:
                    raise ModelUnavailableError(
                        f"llama.cpp returned HTTP {resp.status_code} for model {self.model_id}"
                    )
                resp.raise_for_status()
                body = resp.json()
                raw_content = (
                    body.get("choices", [{}])[0].get("message", {}).get("content", "")
                )
                parsed_obj = target_cls.model_validate_json(_extract_json_block(raw_content))
                latency_ms = (time.perf_counter() - start) * 1000.0
                usage = body.get("usage") or {}
                return InferenceResponse(
                    parsed=parsed_obj.model_dump(mode="json"),
                    metrics=InferenceMetrics(
                        model_id=self.model_id,
                        provider="llama_cpp",
                        prompt_version=tpl.version,
                        latency_ms=round(latency_ms, 2),
                        prompt_tokens_est=int(usage.get("prompt_tokens", prompt_tokens_est)),
                        completion_tokens_est=int(
                            usage.get("completion_tokens", _estimate_tokens(raw_content))
                        ),
                        attempts=attempt,
                        schema_valid=True,
                    ),
                )
            except httpx.TimeoutException as exc:
                last_error = ModelTimeoutError(
                    f"llama.cpp request timed out after {request.timeout_seconds}s: {exc}"
                )
            except httpx.ConnectError as exc:
                last_error = ModelUnavailableError(
                    f"llama.cpp unreachable at {self.base_url}: {exc}"
                )
            except (ValidationError, json.JSONDecodeError) as exc:
                err_text = str(exc)[:400]
                last_error = SchemaValidationFailure(
                    f"Model output failed {target_cls.__name__} schema validation",
                    validation_errors=[err_text],
                )
                messages.append(
                    {
                        "role": "user",
                        "content": f"Your previous JSON failed schema validation: {err_text}. Return corrected JSON only.",
                    }
                )

            if attempt <= request.max_retries and last_error and last_error.retryable:
                backoff = min(2.0 ** (attempt - 1) * 0.25, 2.0)
                logger.warning(
                    "llama.cpp retry %d (%s) after %.2fs", attempt, last_error.code, backoff
                )
                time.sleep(backoff)
            else:
                break

        assert last_error is not None
        raise last_error


class FixtureReplayGateway:
    """Deterministic saved-fixture gateway for offline testing & controlled fault/ablation benchmarks."""

    def __init__(
        self,
        fixtures_dir: Path,
        model_id: str = "fixture-replay:medgemma-4b-q4_k_m",
        simulated_latency_ms: float = 12.0,
        simulate_timeout: bool = False,
        simulate_hallucination: bool = False,
    ) -> None:
        self.fixtures_dir = fixtures_dir
        self.model_id = model_id
        self.simulated_latency_ms = simulated_latency_ms
        self.simulate_timeout = simulate_timeout
        self.simulate_hallucination = simulate_hallucination

    def extract_structured(self, request: InferenceRequest) -> InferenceResponse:
        if self.simulate_timeout:
            raise ModelTimeoutError(f"Simulated timeout on {self.model_id}")

        tpl, messages = build_schema_constrained_messages(
            doc_type=request.doc_type,
            document_text=request.document_text,
            version=request.prompt_version,
        )
        if not request.fixture_key:
            raise ModelUnavailableError("FixtureReplayGateway requires request.fixture_key")

        expected_path = self.fixtures_dir / f"{request.fixture_key}.expected.json"
        if not expected_path.exists():
            raise ModelUnavailableError(f"Saved fixture not found: {expected_path.name}")

        raw = json.loads(expected_path.read_text(encoding="utf-8"))

        # Optional hallucination fault injector used to prove P06-06 benchmark catches hallucinations
        if self.simulate_hallucination and request.doc_type == "opd_prescription":
            for med in raw.get("medications", []):
                if med.get("strength", {}).get("status") == "illegible":
                    med["strength"] = {
                        "value": "2 mg + 500 mg (HALLUCINATED)",
                        "raw_text": "[strength smudged]",
                        "status": "extracted",
                        "confidence": 0.91,
                        "review_note": None,
                    }

        target_cls = SCHEMA_BY_DOC_TYPE[request.doc_type]
        validated = target_cls.model_validate(raw)
        prompt_tokens_est = sum(_estimate_tokens(m["content"]) for m in messages)
        completion_str = validated.model_dump_json()

        return InferenceResponse(
            parsed=validated.model_dump(mode="json"),
            metrics=InferenceMetrics(
                model_id=self.model_id,
                provider="fixture_replay",
                prompt_version=tpl.version,
                latency_ms=self.simulated_latency_ms,
                prompt_tokens_est=prompt_tokens_est,
                completion_tokens_est=_estimate_tokens(completion_str),
                attempts=1,
                schema_valid=True,
            ),
        )
