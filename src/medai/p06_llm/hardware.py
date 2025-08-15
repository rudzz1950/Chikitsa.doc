"""P06-01 & P06-02: Hardware Profiler, Quantization VRAM Calculator & Runtime Selector."""

from __future__ import annotations

import platform
import shutil
import subprocess
from dataclasses import dataclass
from typing import Literal

import httpx
from pydantic import BaseModel, Field


class HardwareProfile(BaseModel):
    os_name: str
    cpu_cores: int
    total_ram_gb: float
    gpu_name: str | None = None
    vram_mb: int = 0
    ollama_installed: bool = False
    ollama_reachable: bool = False
    installed_ollama_models: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class QuantizationSpec:
    model_id: str
    quantization: str
    bits_per_weight: float
    weights_mb: int
    mmproj_mb: int
    kv_bytes_per_token: float  # approximate for 4B-class GQA with q8_0 KV cache
    cuda_overhead_mb: int = 350
    relative_quality_score: float = 1.0  # 1.0 = FP16 baseline


MEDGEMMA_CANDIDATES: list[QuantizationSpec] = [
    QuantizationSpec("medgemma-4b-it:fp16", "FP16", 16.0, 8100, 820, 140_000, 450, 1.00),
    QuantizationSpec("medgemma-4b-it:q8_0", "Q8_0", 8.5, 4350, 820, 95_000, 400, 0.99),
    QuantizationSpec("medgemma-4b-it:q5_k_m", "Q5_K_M", 5.6, 3050, 620, 80_000, 350, 0.97),
    QuantizationSpec("medgemma-4b-it:q4_k_m", "Q4_K_M", 4.8, 2550, 620, 72_000, 350, 0.95),
    QuantizationSpec("medgemma-4b-it:q4_0", "Q4_0", 4.5, 2350, 520, 72_000, 320, 0.91),
    QuantizationSpec("medgemma-27b-text-it:q4_k_m", "Q4_K_M", 4.8, 16500, 0, 220_000, 700, 1.05),
]


class VariantEvaluation(BaseModel):
    model_id: str
    quantization: str
    num_ctx: int
    estimated_vram_mb: int
    fits_in_gpu: bool
    recommended_gpu_offload_pct: int
    relative_quality_score: float
    notes: str


class RuntimeRecommendation(BaseModel):
    hardware: HardwareProfile
    selected_model: str
    selected_quantization: str
    selected_runtime: Literal["ollama_cuda", "llama_cpp_hybrid", "cpu_only_gguf"]
    recommended_num_ctx: int
    kv_cache_type: Literal["q8_0", "f16"]
    fallback_mode: str
    evaluations: list[VariantEvaluation]


def estimate_vram_mb(spec: QuantizationSpec, num_ctx: int, include_vision: bool = True) -> int:
    kv_mb = int((spec.kv_bytes_per_token * num_ctx) / (1024 * 1024))
    vision_mb = spec.mmproj_mb if include_vision else 0
    return spec.weights_mb + vision_mb + kv_mb + spec.cuda_overhead_mb


def probe_hardware(ollama_host: str = "http://localhost:11434") -> HardwareProfile:
    """Measure local GPU VRAM, host RAM, CPU count, and Ollama daemon status."""
    import os

    gpu_name: str | None = None
    vram_mb = 0
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if out.returncode == 0 and out.stdout.strip():
            first_line = out.stdout.strip().splitlines()[0]
            parts = [p.strip() for p in first_line.split(",")]
            if len(parts) >= 2:
                gpu_name = parts[0]
                vram_mb = int(float(parts[1]))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass

    # Query host RAM cross-platform
    total_ram_gb = 16.0
    if platform.system() == "Windows":
        try:
            ps = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if ps.returncode == 0 and ps.stdout.strip().isdigit():
                total_ram_gb = round(int(ps.stdout.strip()) / (1024**3), 1)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass

    ollama_installed = shutil.which("ollama") is not None
    ollama_reachable = False
    installed_models: list[str] = []
    try:
        r = httpx.get(f"{ollama_host.rstrip('/')}/api/tags", timeout=2.0)
        if r.is_success:
            ollama_reachable = True
            installed_models = [m.get("name", "") for m in r.json().get("models", []) if m.get("name")]
    except (httpx.HTTPError, OSError, ValueError):
        pass

    return HardwareProfile(
        os_name=f"{platform.system()} {platform.release()}",
        cpu_cores=os.cpu_count() or 4,
        total_ram_gb=total_ram_gb,
        gpu_name=gpu_name,
        vram_mb=vram_mb,
        ollama_installed=ollama_installed,
        ollama_reachable=ollama_reachable,
        installed_ollama_models=installed_models,
    )


def select_medgemma_runtime(
    hardware: HardwareProfile,
    num_ctx: int = 4096,
    display_headroom_mb: int = 450,
    include_vision: bool = True,
) -> RuntimeRecommendation:
    """Evaluate MedGemma quantization variants against measured VRAM & RAM."""
    usable_vram = max(0, hardware.vram_mb - display_headroom_mb)
    evals: list[VariantEvaluation] = []

    for spec in MEDGEMMA_CANDIDATES:
        req = estimate_vram_mb(spec, num_ctx=num_ctx, include_vision=include_vision)
        fits = usable_vram >= req
        if usable_vram == 0:
            offload_pct = 0
            note = "No CUDA GPU detected; CPU-only GGUF execution."
        elif fits:
            offload_pct = 100
            note = f"Fits fully inside usable GPU VRAM ({usable_vram} MB available)."
        else:
            offload_pct = max(0, min(95, int((usable_vram / max(req, 1)) * 100)))
            note = (
                f"Exceeds usable VRAM by {req - usable_vram} MB; requires partial CPU offload "
                f"(~{offload_pct}% GPU layers) or smaller quantization/context."
            )
        evals.append(
            VariantEvaluation(
                model_id=spec.model_id,
                quantization=spec.quantization,
                num_ctx=num_ctx,
                estimated_vram_mb=req,
                fits_in_gpu=fits,
                recommended_gpu_offload_pct=offload_pct,
                relative_quality_score=spec.relative_quality_score,
                notes=note,
            )
        )

    # Choose highest-quality multimodal 4B variant that fits (or best partial-offload Q4_K_M on 4GB)
    multimodal_evals = [e for e in evals if "4b" in e.model_id]
    fitting = [e for e in multimodal_evals if e.fits_in_gpu]
    if fitting:
        best = max(fitting, key=lambda e: e.relative_quality_score)
        runtime: Literal["ollama_cuda", "llama_cpp_hybrid", "cpu_only_gguf"] = "ollama_cuda"
    elif hardware.vram_mb >= 3500:
        # 4 GB GTX 1650 class: Q4_K_M with ~85-95% GPU offload + q8_0 KV cache is the sweet spot
        best = next(e for e in multimodal_evals if e.quantization == "Q4_K_M")
        runtime = "ollama_cuda"
    else:
        best = next(e for e in multimodal_evals if e.quantization == "Q4_0")
        runtime = "cpu_only_gguf" if hardware.vram_mb == 0 else "llama_cpp_hybrid"

    return RuntimeRecommendation(
        hardware=hardware,
        selected_model=best.model_id,
        selected_quantization=best.quantization,
        selected_runtime=runtime,
        recommended_num_ctx=4096 if hardware.vram_mb <= 4096 else 8192,
        kv_cache_type="q8_0" if hardware.vram_mb <= 6144 else "f16",
        fallback_mode=(
            "1) Ollama native CUDA with OLLAMA_KV_CACHE_TYPE=q8_0 and OLLAMA_MAX_LOADED_MODELS=1; "
            "2) llama-cpp-python GGUF with partial n_gpu_layers; "
            "3) FixtureReplayGateway for deterministic CI/offline testing."
        ),
        evaluations=evals,
    )
