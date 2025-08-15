"""Synthea FHIR R4 Synthetic Patient Generator Runner (uses local OpenJDK 17)."""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

SYNTHEA_JAR_URL = (
    "https://github.com/synthetichealth/synthea/releases/download/master-branch-latest/"
    "synthea-with-dependencies.jar"
)


def ensure_synthea_jar(synthea_dir: Path) -> Path:
    """Download synthea-with-dependencies.jar if not already cached locally."""
    synthea_dir.mkdir(parents=True, exist_ok=True)
    jar_path = synthea_dir / "synthea-with-dependencies.jar"
    if jar_path.exists() and jar_path.stat().st_size > 10_000_000:
        return jar_path

    tmp_path = jar_path.with_suffix(".jar.part")
    with httpx.stream("GET", SYNTHEA_JAR_URL, follow_redirects=True, timeout=180.0) as resp:
        resp.raise_for_status()
        with tmp_path.open("wb") as fh:
            for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                fh.write(chunk)
    tmp_path.replace(jar_path)
    return jar_path


def run_synthea(
    synthea_dir: Path,
    population_count: int = 5,
    seed: int = 42,
    state: str = "Massachusetts",
) -> dict[str, Any]:
    """Run Synthea via local Java 17 to generate realistic FHIR R4 synthetic patient bundles."""
    java_bin = shutil.which("java")
    if not java_bin:
        raise RuntimeError("Java runtime not found on PATH; OpenJDK 17+ is required for Synthea.")

    jar_path = ensure_synthea_jar(synthea_dir)
    out_dir = synthea_dir / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        java_bin,
        "-Xmx1024m",
        "-jar",
        str(jar_path),
        "-p",
        str(population_count),
        "-s",
        str(seed),
        f"--exporter.baseDirectory={out_dir.as_posix()}",
        "--exporter.fhir.export=true",
        "--exporter.fhir.use_us_core_ig=false",
        "--exporter.ccda.export=false",
        "--exporter.csv.export=false",
        "--exporter.hospital.fhir.export=true",
        "--exporter.practitioner.fhir.export=true",
        state,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Synthea exited with code {proc.returncode}:\nSTDOUT:\n{proc.stdout[-1500:]}\nSTDERR:\n{proc.stderr[-1500:]}"
        )

    return summarize_synthea_fhir_output(out_dir / "fhir")


def summarize_synthea_fhir_output(fhir_dir: Path) -> dict[str, Any]:
    """Inspect generated Synthea FHIR R4 bundles and return resource counts per type."""
    if not fhir_dir.exists():
        return {"fhir_dir": str(fhir_dir), "bundle_count": 0, "resource_counts": {}}

    bundle_files = sorted(fhir_dir.glob("*.json"))
    resource_counts: Counter[str] = Counter()
    patient_bundles: list[str] = []

    for bf in bundle_files:
        data = json.loads(bf.read_text(encoding="utf-8"))
        if data.get("resourceType") != "Bundle":
            continue
        if not bf.name.startswith(("hospitalInformation", "practitionerInformation")):
            patient_bundles.append(bf.name)
        for entry in data.get("entry", []):
            res = entry.get("resource", {})
            rtype = res.get("resourceType")
            if rtype:
                resource_counts[rtype] += 1

    return {
        "fhir_dir": str(fhir_dir),
        "bundle_count": len(bundle_files),
        "patient_bundle_count": len(patient_bundles),
        "resource_counts": dict(resource_counts.most_common()),
    }
