"""Typer CLI for Module U1 — Medical Data Understanding."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table

from medai.config import settings
from medai.u1_data.golden_dataset import build_golden_dry_cough_case
from medai.u1_data.indian_fixtures import generate_all_indian_fixtures
from medai.u1_data.loader import (
    check_stack_health,
    load_postgres_u1_seeds,
    post_fhir_bundle,
    upload_fixtures_to_minio,
)
from medai.u1_data.synthea_runner import run_synthea

app = typer.Typer(help="Module U1 CLI: FHIR R4, Terminologies, Synthea & Indian Clinical Fixtures")
console = Console()


@app.command("generate-indian")
def cmd_generate_indian(
    out_dir: Annotated[Path | None, typer.Option(help="Output directory for Indian fixtures")] = None,
) -> None:
    """Generate synthetic Indian prescriptions, lab PDFs, pharmacy receipts & pack labels."""
    target = out_dir or (settings.data_dir / "indian_fixtures" / "generated")
    result = generate_all_indian_fixtures(target)
    console.print(f"[green]Generated Indian clinical fixtures in[/green] {target}")
    console.print_json(data=result)


@app.command("generate-golden")
def cmd_generate_golden(
    out_dir: Annotated[Path | None, typer.Option(help="Output directory for golden FHIR datasets")] = None,
) -> None:
    """Generate the Golden 'Dry Cough' (PAT-IN-001) + Shared-Phone Distractor (PAT-IN-002) datasets."""
    target = out_dir or (settings.data_dir / "golden_cases" / "generated")
    result = build_golden_dry_cough_case(target)
    console.print(f"[green]Generated Golden FHIR R4 + Safety datasets in[/green] {target}")
    console.print_json(data=result)


@app.command("run-synthea")
def cmd_run_synthea(
    count: int = typer.Option(5, min=1, max=100, help="Number of synthetic patients to generate"),
    seed: int = typer.Option(42, help="Deterministic random seed"),
) -> None:
    """Download Synthea JAR (if missing) and generate synthetic FHIR R4 bundles using Java 17."""
    synthea_dir = settings.data_dir / "synthea"
    console.print(f"[cyan]Running Synthea ({count} patients, seed={seed})...[/cyan]")
    summary = run_synthea(synthea_dir=synthea_dir, population_count=count, seed=seed)
    table = Table(title="Synthea FHIR R4 Generation Summary")
    table.add_column("FHIR ResourceType")
    table.add_column("Count", justify="right")
    for rtype, cnt in summary["resource_counts"].items():
        table.add_row(rtype, str(cnt))
    console.print(table)
    console.print(f"Output directory: {summary['fhir_dir']}")


@app.command("check-stack")
def cmd_check_stack() -> None:
    """Check reachability of Docker production stack (HAPI FHIR, Postgres, MinIO)."""
    status = check_stack_health()
    table = Table(title="Docker Stack Health")
    table.add_column("Service")
    table.add_column("Status")
    for k, v in status.items():
        color = "green" if v.startswith("ok") else "yellow"
        table.add_row(k, f"[{color}]{v}[/{color}]")
    console.print(table)


@app.command("load-stack")
def cmd_load_stack() -> None:
    """Upload raw fixtures to MinIO, POST Golden + Synthea FHIR bundles to HAPI FHIR, seed Postgres."""
    health = check_stack_health()
    if any(not v.startswith("ok") for v in health.values()):
        console.print("[red]One or more Docker services are unreachable:[/red]", health)
        console.print("Start the stack first: [bold]docker compose -f docker/docker-compose.yml up -d[/bold]")
        raise typer.Exit(code=1)

    indian_dir = settings.data_dir / "indian_fixtures" / "generated"
    golden_dir = settings.data_dir / "golden_cases" / "generated"
    synthea_fhir = settings.data_dir / "synthea" / "output" / "fhir"

    uploaded = upload_fixtures_to_minio(indian_dir)
    console.print(f"[green]Uploaded {len(uploaded)} evidence files to MinIO[/green]")

    for bundle_name in ("pat_in_001_fhir_bundle.json", "pat_in_002_fhir_bundle.json"):
        post_fhir_bundle(golden_dir / bundle_name)
        console.print(f"[green]Loaded {bundle_name} into HAPI FHIR R4[/green]")

    if synthea_fhir.exists():
        loaded_synthea = 0
        for bf in sorted(synthea_fhir.glob("*.json")):
            post_fhir_bundle(bf)
            loaded_synthea += 1
        console.print(f"[green]Loaded {loaded_synthea} Synthea FHIR R4 bundles into HAPI FHIR[/green]")

    pg_counts = load_postgres_u1_seeds(golden_dir)
    console.print(f"[green]Seeded PostgreSQL U1 tables:[/green] {pg_counts}")


if __name__ == "__main__":
    app()
