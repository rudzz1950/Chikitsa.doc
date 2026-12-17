# Chikitsa.doc — Patient Contextual Memory & Clinical AI Platform

[![MedAI CI & Release Gates](https://github.com/rudzz1950/Chikitsa.doc/actions/workflows/ci.yml/badge.svg)](https://github.com/rudzz1950/Chikitsa.doc/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Next.js 15](https://img.shields.io/badge/Next.js-15-black.svg)](frontend/package.json)
[![PostgreSQL 16 + pgvector](https://img.shields.io/badge/PostgreSQL-16_%2B_pgvector-336791.svg)](backend/migrations)

Patient-owned longitudinal medical memory and assistive clinical decision-support platform built on **HL7 FHIR R4 / ABDM 6.5.0**, **PostgreSQL 16 + `pgvector` + `FORCE RLS`**, **FastAPI**, **Celery/Redis**, **Next.js 15 Mobile-First PWA**, **LangGraph**, **ONNX Neural Hybrid RAG**, and **self-hosted quantized LLMs (`llama.cpp` Vulkan/CUDA or Ollama)**.

> **Synthetic Use Only:** This repository contains code only (no patient data, datasets, or model weights). Clinical deployment with real patient data (PHI) remains gated behind formal privacy (DPDP/HIPAA), clinical safety, terminology licensing, and external security sign-offs (`ready_for_real_phi = false`).

---

## Architecture Overview

```mermaid
flowchart LR
    PWA["Next.js 15 Mobile-First PWA<br/>(Patient & Clinician Portals)"] -->|Bearer Auth + Scoped Grants| API["FastAPI Clinical API + AI Bridge<br/>(backend/main.py + ai_bridge.py)"]
    API -->|FORCE RLS · medai_api| PG[("PostgreSQL 16 + pgvector<br/>Migrations 001..016")]
    API -->|Quarantine + Fernet Vault| MINIO[("MinIO / Encrypted Vault")]
    API -->|Outbox + Reindex Queue| REDIS[("Redis Broker")]
    REDIS --> WORKER["Restricted Celery Worker<br/>(medai_ingest: OCR, LLM Fallback,<br/>Background pgvector Re-embed)"]
    WORKER --> PG
    WORKER --> MINIO
    WORKER -.->|Optional Local GPU| LLM["llama.cpp Vulkan/CUDA<br/>or Ollama (Fail-Closed)"]
    API --> AGENT["LangGraph Clinical Agent<br/>13 Server-Bound Tools +<br/>Hybrid RAG + Living IPS + KG"]
```

### Repository Structure & Branch Map

| Path / Branch | Scope | Key Modules |
|---|---|---|
| `backend/migrations/` (`database`) | Single authoritative PostgreSQL 16 schema, `FORCE RLS`, `pgvector` sync, scoped roles & backup/restore | `001_profiles.sql` .. `016_scoped_roles_and_revocation.sql`, `docker/postgres/init.sql`, `backend/db.py`, `backend/backup.py`, `deploy/scripts/` |
| `backend/` (`backend`) | Core FastAPI API, auth, EMPI, FHIR/ABDM import validation, document ingestion, Celery worker & live AI bridge | `main.py`, `auth.py`, `authority.py`, `fhir_validator.py`, `import_proof.py`, `records.py`, `empi.py`, `documents.py`, `extract.py`, `evaluate_scans.py`, `worker.py`, `ai_bridge.py`, `runtime.py` |
| `src/medai/` (`ai-engine`) | Clinical AI, 249-SKU Indian medicine intelligence, Hybrid RAG, Living IPS/KG, wearables, LangGraph agent & security | `u1_data`, `p04_abdm`, `p06_llm`, `p07_medicine`, `p09_embeddings`, `p10_rag`, `p11_memory`, `p12_wearables`, `p13_agent`, `p14_security`, `p15_evals`, `api` |
| `frontend/` (`frontend`) | Patient & Clinician Mobile-First PWA (15 routes, camera prescription capture, ABDM & wearable import tabs) | `frontend/src/app/`, `frontend/src/lib/store.tsx`, `frontend/public/manifest.json` |
| `deploy/`, `docker/`, `.github/`, `scripts/`, `tests/` (`infra-ci`) | Production Dockerfiles, isolated-network Compose, Caddy reverse proxy, GitHub Actions CI, benchmarks & test suite | `deploy/docker-compose.prod.yml`, `.github/workflows/ci.yml`, `scripts/benchmark_local_llm.py`, `tests/` |

---

## Key Capabilities

- **Longitudinal 5-Memory FHIR R4 + ABDM 6.5.0 Model:** Separates clinical history, 4-tier medication state (`MedicationRequest`, `MedicationDispense`, unconfirmed `Purchase`, confirmed `MedicationStatement`), symptom logs, gap-preserving wearable telemetry, and hypothesis-tagged contextual memory. `backend/fhir_validator.py` validates FHIR R4 status value sets, ABDM 6.5.0 StructureDefinition cardinalities, references, UCUM units, and LOINC/RxNorm/ICD-10/SNOMED syntax on imports alongside Ed25519 delivery signatures and idempotent retry reconciliation.
- **Scoped Role Separation & Live Revocation Racing:** Migration `016` enforces distinct PostgreSQL RLS scopes across `owner`, `dependent_owner`, `guardian_read`, `guardian_write`, and time-limited clinician consultations (`GET /v1/consultations/{grant_id}`, `POST /v1/consultations/{grant_id}/brief`), with volatile live re-verification before returning OCR candidates, original document downloads, hybrid search results, or generated clinical briefs.
- **Background `pgvector` Embedding Worker & 3-Layer Hybrid Medical RAG:** Migration `015` + `backend/worker.py` automatically drain `clinical.memory_reindex_queue` on every clinical record or demographics edit under a restricted `medai_ingest` login, refreshing 768-dim chunks (synced to native `pgvector`), Living FHIR IPS, and Temporal KG. Retrieval fuses structured SQL/FHIR facts, persisted vector embeddings + ONNX (`BAAI/bge-small-en-v1.5`), per-patient cached BM25, RRF, and ONNX cross-encoder reranking (`Xenova/ms-marco-MiniLM-L-6-v2`).
- **Tiered Document Ingestion, Multilingual OCR & Human Review:** Deterministic PyMuPDF + RapidOCR extraction with camel-case spacing recovery, Hindi/Devanagari digit and clinical-term normalization (explicitly flagged for review), partial-document missed-row preservation, optional `llama.cpp` / Ollama structured JSON escalation (`MEDAI_LLM_FALLBACK`), graceful timeout degradation, ClamAV/Defender quarantine, Fernet vault encryption, and mandatory revision-checked human approval.
- **Indian Medicine Intelligence (249 SKUs):** Resolves Indian brands, FDCs, inhalers, insulins, and PMBJP Jan Aushadhi generics (NLEM 2022 coverage) to INN/RxCUI/ATC; detects duplicate active ingredients, cumulative daily Paracetamol (`>3,000 mg/day`), renal/eGFR Metformin & NSAID contraindications, Dual RAAS blockade, and anticoagulant + NSAID bleeding risks; includes cached zero-PHI NLM ICD-10-CM, LOINC, RxNav, and openFDA lookups.
- **Deterministic Clinical Agent Safety Gate:** 13 server-bound LangChain tools (zero `patient_id` in LLM arguments), 5-node LangGraph workflow with emergency triage bypass, prompt-injection quarantine, real wall-clock deadlines, encrypted sharded checkpoints, and deterministic citation, date, numeric-dose, and unconfirmed-purchase verification.
- **ABDM HIU Sandbox & Consented Wearables:** Revocable ABDM consent artifacts with strict subject binding and date-range enforcement, HPR sandbox lookup, and consented Apple Health XML / Android Health Connect JSON aggregation with explicit missing-interval gap preservation.

---

## Verified Test & Benchmark Snapshot

All measurements below are from synthetic fixtures and local/CI verification runs:

| Suite / Benchmark | Scope | Result |
|---|---|---|
| **GitHub Actions CI** (`.github/workflows/ci.yml`) | `python-unit-and-eval-gates`, `postgres-rls-and-bridge-integration` (`pgvector` + ClamAV), `frontend-build-and-smoke` (`DEMO=false`) | **3 / 3 jobs passing** |
| **Full Python Suite on Live PostgreSQL 16 + `pgvector`** | Unit, Phase 15 eval gates, identity, authority, workflows, import proof, AI bridge, `P09-05`, `A06`, `A16`, `A18` | **99 passed, 0 failed, 0 skipped** |
| **Isolated Loopback Stack Drill** (`deploy.scripts.isolated_drill`) | Fresh `pgvector` DB, encrypted MinIO, Redis relay, restricted Celery restart, PDF upload/review/index | **13 passed + E2E PASS** |
| **Held-Out OCR & Scan Evaluation** (`backend.evaluate_scans`) | 17 cases: clean/degraded scans (32/32), 3-page date isolation (12/12), bilingual Hindi/English PDFs (12/12), simulated script-font scans (9/12, 1 abstention) | **65 / 68 exact fields, 0 unit errors, 100% uncertain/multilingual/handwritten flagged** |
| **ONNX Hybrid Medical RAG** (25 held-out questions) | `BAAI/bge-small-en-v1.5` + cached BM25 + RRF + `Xenova/ms-marco-MiniLM-L-6-v2` | **Recall@3 = 1.00, Recall@5 = 1.00, MRR = 0.9267, nDCG@5 = 0.9452, 0.0% leakage** |
| **Local GPU Multi-Model LLM Benchmark** (GTX 1650 4 GB, `llama.cpp` Vulkan b13418, 5 Indian fixtures) | `qwen2.5-0.5b-instruct-q4_k_m` vs. `smollm2-360m-instruct-q8_0` | **40% vs. 20% schema pass; 100% vs. 0% abstention; 0 hallucinations; 776 MB vs. 979 MB peak VRAM** *(confirming fail-closed schema enforcement & need for 4B-class medical weights + deterministic fallback)* |

---

## Quick Start (Local Development)

### 1. Prerequisites
- Python 3.10+ with [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ (`npm`)
- PostgreSQL 16 (local or `pgvector/pgvector:pg16`) & Redis 7
- Optional for local GPU LLM inference: [`llama.cpp`](https://github.com/ggml-org/llama.cpp) (`llama-server` Vulkan/CUDA, `MEDAI_LLM_FALLBACK=llamacpp`) or [Ollama](https://ollama.com/) (`MEDAI_LLM_FALLBACK=ollama`, e.g., `medgemma:4b`). When unavailable or on timeout/schema failure, extraction degrades cleanly to deterministic PyMuPDF/OCR + mandatory human review.

### 2. Install Dependencies
```bash
uv sync --frozen --all-extras
cd frontend && npm ci && cd ..
```

### 3. Generate Local Synthetic Fixtures (Datasets are excluded from Git)
```bash
uv run medai-u1 generate-indian
uv run medai-u1 generate-golden
```

### 4. Lint & Run Tests
```bash
# Lint all Python packages, backend, scripts, and tests
uv run ruff check src backend tests deploy/scripts scripts

# Unit, safety, audit, FHIR validator, and Phase 15 acceptance tests
uv run pytest -v tests/unit tests/evals tests/integration/test_unified_pipeline.py tests/test_profiles.py

# Full live PostgreSQL + pgvector suite (requires dedicated test DB URLs)
# Set TEST_MEDAI_ADMIN_URL, TEST_MEDAI_API_URL, TEST_MEDAI_WORKER_URL
uv run pytest -v
```

### 5. Build, Launch & Benchmark
```powershell
# Strict production Next.js PWA build (demo fallback disabled by default)
cd frontend; npm run build; cd ..

# Launch FastAPI + PostgreSQL RLS + Next.js PWA together (Windows PowerShell)
.\scripts\start_e2e.ps1

# Run the live 9-step PostgreSQL RLS end-to-end verifier
uv run python scripts/verify_e2e_live.py

# Run the 17-case held-out OCR & multilingual scan evaluation
uv run python -m backend.evaluate_scans

# Benchmark local quantized GGUF models on held-out Indian fixtures (llama.cpp Vulkan/CUDA or Ollama)
uv run python scripts/benchmark_local_llm.py --provider llamacpp --models .local/models/model_a.gguf .local/models/model_b.gguf
```

### 6. Production Container Stack
```bash
cp deploy/.env.prod.example deploy/.env.prod
# Populate real secrets, TLS certs, ClamAV signatures & restricted PostgreSQL roles (medai_api, medai_ingest)
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

---

## Release Boundaries (Open Gates Before Real PHI)

The following items remain intentionally open and must be completed before processing real patient data:

- **Infrastructure & DR:** Live Docker image scanner-outage probes (`A08`), multi-service HAPI + remote vault disaster recovery rehearsal (`A09`), and cloud GPU/CPU provisioning, cluster monitoring, and containerized HTTP load testing (`P16-07`, `P16-09`, `P16-11`).
- **External Registries & Live Providers:** Real guardianship verification, live HPR practitioner registry checks, production ABHA/ABDM credentials, live SMS/email delivery provider onboarding, and signed issuer onboarding (`P02-09`, `P02-11`, `P02-12`, `P02-14`, `A05`).
- **Licensing & Formal Sign-Offs:** Independent SNOMED CT affiliate/national license clearance (`P04-08`) and formal human DPDP/HIPAA privacy, clinical safety, and external penetration-test sign-offs (`P14-12`).

---

## License & Third-Party Notices

This repository is licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

- **Copyleft runtime dependencies:** `pymupdf` (PyMuPDF) and the optional `minio/minio` container image are licensed under **GNU AGPL-3.0-only**; commercial/closed-source deployments should comply with AGPL-3.0, obtain a commercial license, or swap them for permissive alternatives (`pdfplumber`/`pypdf` and a managed S3-compatible store).
- **Clinical terminologies & model weights:** No proprietary terminology tables or LLM weights are bundled in this repo. Independent licenses/terms apply to **SNOMED CT**, **LOINC**, **MedGemma**, and other external resources — see [NOTICE](NOTICE).
