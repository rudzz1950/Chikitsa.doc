"""P06-02 & P06-06: Live Local LLM Multi-Model Benchmark (llama.cpp Vulkan/CUDA or Ollama).

Evaluates 1+ local quantized models on identical held-out Indian clinical fixtures
(`HELD_OUT_FIXTURE_CASES`) and writes a reproducible JSON report measuring schema pass rate,
field exact match, abstention accuracy, hallucinations, peak GPU VRAM, and latency.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from medai.p06_llm.benchmark import evaluate_gateway_on_fixtures
from medai.p06_llm.gateway import LlamaCppServerGateway, OllamaModelGateway
from medai.p06_llm.hardware import probe_hardware, select_medgemma_runtime


def _wait_for_server(base_url: str, timeout_s: float = 60.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url.rstrip('/')}/health", timeout=2.0)
            if r.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"llama-server at {base_url} did not become healthy within {timeout_s}s")


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark local quantized LLMs on held-out fixtures.")
    parser.add_argument(
        "--provider",
        choices=["llamacpp", "ollama"],
        default="llamacpp",
        help="Local inference runtime.",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        required=True,
        help="Model GGUF paths (for llamacpp) or model tags (for ollama).",
    )
    parser.add_argument(
        "--server-bin",
        default=".local/llama-cpp/llama-server.exe",
        help="Path to llama-server binary (for llamacpp).",
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:18088",
        help="Local server base URL.",
    )
    parser.add_argument("--num-ctx", type=int, default=4096)
    parser.add_argument("--gpu-layers", type=int, default=99)
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--output", default="data/reference/llm-benchmark.json")
    args = parser.parse_args()

    hw = probe_hardware()
    rec = select_medgemma_runtime(hw)
    fixtures_dir = Path("data/indian_fixtures/generated")
    comparisons = []

    if args.provider == "ollama":
        for model_id in args.models:
            gw = OllamaModelGateway(
                model_id=model_id,
                base_url=args.base_url,
                num_ctx=args.num_ctx,
                keep_alive="1m",
            )
            res = evaluate_gateway_on_fixtures(gw, fixtures_dir, timeout_seconds=args.timeout)
            comparisons.append(res.model_dump(mode="json"))
            print(json.dumps(res.model_dump(mode="json")))
    else:
        port = int(args.base_url.rsplit(":", 1)[-1])
        for gguf_path in args.models:
            model_file = Path(gguf_path)
            model_name = model_file.stem
            proc = subprocess.Popen(
                [
                    args.server_bin,
                    "-m",
                    str(model_file),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "-c",
                    str(args.num_ctx),
                    "-ngl",
                    str(args.gpu_layers),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                _wait_for_server(args.base_url, timeout_s=90.0)
                gw = LlamaCppServerGateway(
                    model_id=model_name,
                    base_url=args.base_url,
                    num_ctx=args.num_ctx,
                )
                res = evaluate_gateway_on_fixtures(gw, fixtures_dir, timeout_seconds=args.timeout)
                comparisons.append(res.model_dump(mode="json"))
                print(json.dumps(res.model_dump(mode="json")))
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": args.provider,
        "hardware": hw.model_dump(mode="json"),
        "recommended_runtime": {
            "selected_model": rec.selected_model,
            "selected_quantization": rec.selected_quantization,
            "selected_runtime": rec.selected_runtime,
            "fallback_mode": rec.fallback_mode,
        },
        "models": comparisons,
    }
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Wrote benchmark report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
