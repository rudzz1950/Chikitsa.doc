"""Docker Stack Loader for Module U1 (HAPI FHIR R4 + PostgreSQL + MinIO).

Gracefully checks live connectivity so fixtures can be validated offline or loaded directly
once Docker Compose (`docker/docker-compose.yml`) is running.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import psycopg
from minio import Minio

from medai.config import settings


def check_stack_health() -> dict[str, str]:
    """Check reachability of HAPI FHIR, PostgreSQL, and MinIO."""
    status: dict[str, str] = {}

    # HAPI FHIR
    try:
        r = httpx.get(f"{settings.hapi_fhir_base_url}/metadata", timeout=3.0)
        status["hapi_fhir"] = f"ok ({r.status_code})" if r.is_success else f"error ({r.status_code})"
    except (httpx.HTTPError, OSError) as exc:
        status["hapi_fhir"] = f"unreachable ({type(exc).__name__})"

    # PostgreSQL
    try:
        with psycopg.connect(settings.postgres_dsn, connect_timeout=3) as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
        status["postgres"] = "ok"
    except (psycopg.Error, OSError) as exc:
        status["postgres"] = f"unreachable ({type(exc).__name__})"

    # MinIO
    try:
        client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_root_user,
            secret_key=settings.minio_root_password,
            secure=settings.minio_secure,
        )
        client.list_buckets()
        status["minio"] = "ok"
    except Exception as exc:  # noqa: BLE001 — connectivity probe for MinIO/urllib3 errors
        status["minio"] = f"unreachable ({type(exc).__name__})"

    return status


def upload_fixtures_to_minio(fixtures_dir: Path, patient_id: str = "PAT-IN-001") -> list[str]:
    """Upload generated PDF/PNG evidence files into MinIO `raw-vault` bucket."""
    client = Minio(
        settings.minio_endpoint,
        access_key=settings.minio_root_user,
        secret_key=settings.minio_root_password,
        secure=settings.minio_secure,
    )
    if not client.bucket_exists(settings.minio_bucket):
        client.make_bucket(settings.minio_bucket)

    uploaded: list[str] = []
    for path in sorted(fixtures_dir.iterdir()):
        if path.suffix.lower() not in {".pdf", ".png", ".jpg", ".jpeg"}:
            continue
        object_name = f"{patient_id}/{path.name}"
        content_type = "application/pdf" if path.suffix.lower() == ".pdf" else "image/png"
        client.fput_object(settings.minio_bucket, object_name, str(path), content_type=content_type)
        uploaded.append(f"s3://{settings.minio_bucket}/{object_name}")
    return uploaded


def post_fhir_bundle(bundle_path: Path) -> dict[str, Any]:
    """POST a FHIR R4 transaction Bundle to HAPI FHIR R4."""
    payload = json.loads(bundle_path.read_text(encoding="utf-8"))
    resp = httpx.post(
        settings.hapi_fhir_base_url,
        json=payload,
        headers={"Content-Type": "application/fhir+json"},
        timeout=30.0,
    )
    resp.raise_for_status()
    return resp.json()


def load_postgres_u1_seeds(golden_dir: Path) -> dict[str, int]:
    """Load product_catalog, contact_links, and purchase_log into PostgreSQL (idempotent)."""
    catalog = json.loads((golden_dir / "product_catalog_seed.json").read_text(encoding="utf-8"))
    contacts = json.loads((golden_dir / "patient_contact_links.json").read_text(encoding="utf-8"))
    purchases = json.loads((golden_dir / "purchase_log_seed.json").read_text(encoding="utf-8"))

    with psycopg.connect(settings.postgres_dsn) as conn:
        with conn.cursor() as cur:
            for item in catalog:
                pack = item.get("pack_size") or {}
                prov = item["provenance"]
                cur.execute(
                    """
                    INSERT INTO med_product_catalog (
                        catalog_id, country, brand_name, manufacturer, dosage_form, route,
                        release_mechanism, pack_size_value, pack_size_unit, active_ingredients,
                        excipients, source_url, label_revision, retrieved_at, match_status
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s, %s
                    )
                    ON CONFLICT (catalog_id) DO UPDATE SET
                        active_ingredients = EXCLUDED.active_ingredients,
                        retrieved_at = EXCLUDED.retrieved_at
                    """,
                    (
                        item["catalog_id"], item["country"], item["brand_name"], item.get("manufacturer"),
                        item["dosage_form"], item.get("route"), item.get("release_mechanism"),
                        pack.get("value"), pack.get("unit"), json.dumps(item["active_ingredients"]),
                        json.dumps(item.get("excipients", [])), prov.get("source_url"),
                        prov.get("label_revision"), prov["retrieved_at"], prov["match_status"],
                    ),
                )

            for link in contacts:
                cur.execute(
                    """
                    INSERT INTO patient_contact_links (
                        patient_id, channel, contact_value, verified, verified_at, is_shared_device
                    ) VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (patient_id, channel, contact_value) DO NOTHING
                    """,
                    (
                        link["patient_id"], link["channel"], link["contact_value"],
                        link["verified"], link.get("verified_at"), link["is_shared_device"],
                    ),
                )

            for pur in purchases:
                cur.execute(
                    """
                    INSERT INTO purchase_log (
                        patient_id, bought_for_patient_id, purchased_at, pharmacy_name,
                        receipt_ref, printed_product_name, manufacturer, strength_text,
                        dosage_form, pack_size_text, quantity, catalog_id,
                        linked_symptom_text, use_confirmed, document_ref_id
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        pur["patient_id"], pur["bought_for_patient_id"], pur["purchased_at"],
                        pur.get("pharmacy_name"), pur.get("receipt_ref"), pur["printed_product_name"],
                        pur.get("manufacturer"), pur.get("strength_text"), pur.get("dosage_form"),
                        pur.get("pack_size_text"), pur["quantity"], pur.get("catalog_id"),
                        pur.get("linked_symptom_text"), pur["use_confirmed"], pur.get("document_ref_id"),
                    ),
                )
        conn.commit()

    return {"catalog": len(catalog), "contacts": len(contacts), "purchases": len(purchases)}
