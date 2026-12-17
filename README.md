# Chikitsa.doc — Patient Contextual Memory & Clinical AI Platform

Patient-owned longitudinal medical memory and assistive clinical decision-support platform built on **HL7 FHIR R4**, **PostgreSQL 16 + `pgvector` + `FORCE RLS`**, **FastAPI**, **Next.js 15 Mobile-First PWA**, **LangGraph**, **ONNX Neural Hybrid RAG**, and **self-hosted quantized MedGemma (Ollama)**.

> **Synthetic Use Only:** This repository contains code only (no patient data or datasets). Clinical deployment requires formal privacy (DPDP/HIPAA), clinical safety, and security sign-offs.

---

## Repository Branch Architecture

Each architectural layer is maintained on a dedicated branch and integrated cleanly into `main`:

| Branch | Scope | Key Modules |
|---|---|---|
| `main` | Full integrated end-to-end codebase | All layers combined |
| `database` | Schema, migrations, RLS & backup/restore | `backend/migrations/001..016`, `docker/postgres/`, `backend/db.py`, `backend/backup.py`, `deploy/scripts/` |
| `backend` | Core API, Auth, EMPI, Ingestion & AI Bridge | `backend/main.py`, `auth.py`, `authority.py`, `fhir_validator.py`, `records.py`, `empi.py`, `documents.py`, `extract.py`, `worker.py`, `ai_bridge.py`, `runtime.py` |
| `ai-engine` | Clinical AI, RAG, Memory & Medicine Intelligence | `src/medai/` (`u1_data`, `p04_abdm`, `p06_llm`, `p07_medicine`, `p09_embeddings`, `p10_rag`, `p11_memory`, `p12_wearables`, `p13_agent`, `p14_security`, `p15_evals`, `api`) |
| `frontend` | Patient & Clinician Mobile-First PWA | `frontend/` (Next.js 15 App Router, 15 routes, camera prescription capture, ABDM & wearable import tabs) |
| `infra-ci` | Containers, Reverse Proxy, CI/CD & Test Suite | `deploy/`, `docker/`, `.github/workflows/ci.yml`, `scripts/`, `tests/` |

---

## Key Capabilities

- **5-Memory Longitudinal FHIR R4 Model:** Separates clinical history, 4-tier medication state (`MedicationRequest`, `MedicationDispense`, unconfirmed `Purchase`, confirmed `MedicationStatement`), symptom logs, gap-preserving wearable telemetry, and hypothesis-tagged contextual memory.
- **Indian Medicine Intelligence (249 SKUs):** Resolves real Indian brands, FDCs, inhalers, insulins, and PMBJP Jan Aushadhi generics to INN/RxCUI/ATC, detecting duplicate active ingredients, cumulative daily Paracetamol (`>3,000 mg/day`), renal/eGFR Metformin/NSAID alerts, Dual RAAS blockade, and anticoagulant+NSAID bleeding risks — plus cached zero-PHI NLM ICD-10-CM, LOINC, RxNav, and openFDA lookups.
- **3-Layer Hybrid Medical RAG + Living Safety-Priority IPS + Temporal KG:** Combines structured FHIR facts, section-aware chunking with ONNX embeddings (`BAAI/bge-small-en-v1.5`) + cached BM25 + RRF + ONNX cross-encoder reranking (`Xenova/ms-marco-MiniLM-L-6-v2`), and a safety-priority FHIR IPS that never drops allergies, active meds, conflicts, or unconfirmed purchases under token budgets.
- **Deterministic Clinical Agent Safety Gate:** 13 server-bound LangChain tools (zero `patient_id` in LLM arguments), 5-node LangGraph workflow with emergency triage bypass, prompt-injection quarantine, wall-clock LLM deadlines, encrypted sharded checkpoints, and deterministic citation/date/numeric-dose/contradiction verification.
- **ABDM HIU Sandbox & Consented Wearables:** ABHA identifier binding, revocable ABDM consent artifacts with strict subject binding and date-range enforcement, HPR sandbox verification, and Apple Health XML / Android Health Connect JSON daily aggregation with explicit missing-interval gap preservation.
- **Zero-PHI Privacy & Fail-Closed Production Controls:** PostgreSQL `FORCE RLS`, Fernet-encrypted raw document vault and checkpoints, ClamAV quarantine, strict `APP_ENV=production` fail-closed startup checks, and immediate mid-session consent revocation.

---

## Quick Start (Local Development)

### 1. Prerequisites
- Python 3.10+ with [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ (`npm`)
- PostgreSQL 16 (local or Docker `pgvector/pgvector:pg16`) & Redis 7
- Optional for local GPU LLM inference: [llama.cpp](https://github.com/ggml-org/llama.cpp) (`llama-server` Vulkan/CUDA, `MEDAI_LLM_FALLBACK=llamacpp`) or [Ollama](https://ollama.com/) (`MEDAI_LLM_FALLBACK=ollama`, e.g. `medgemma:4b`). When unavailable or on schema/timeout failure, extraction degrades cleanly to deterministic PyMuPDF/OCR + mandatory human review.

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

### 4. Run Tests & Lint
```bash
uv run ruff check src backend tests deploy/scripts scripts
uv run pytest -v tests/unit tests/evals tests/integration/test_unified_pipeline.py tests/test_profiles.py
```

### 5. Build & Launch End-to-End Stack
```powershell
# Build Next.js PWA (strict live mode by default)
cd frontend; npm run build; cd ..

# Launch FastAPI + PostgreSQL RLS + Next.js PWA together (Windows PowerShell)
.\scripts\start_e2e.ps1

# Or run the live 9-step PostgreSQL RLS end-to-end verifier
uv run python scripts/verify_e2e_live.py

# Benchmark local quantized GGUF models on held-out Indian fixtures (llama.cpp Vulkan/CUDA or Ollama)
uv run python scripts/benchmark_local_llm.py --provider llamacpp --models .local/models/model_a.gguf .local/models/model_b.gguf
```

### 6. Production Container Stack
```bash
cp deploy/.env.prod.example deploy/.env.prod
# Populate real secrets & restricted PostgreSQL roles (medai_api, medai_ingest)
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

---

## License & Third-Party Notices

This repository is licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

- **Copyleft runtime dependencies:** `pymupdf` (PyMuPDF) and the optional `minio/minio` container image are licensed under **GNU AGPL-3.0-only**; commercial/closed-source deployments should comply with AGPL-3.0, obtain a commercial license, or swap them for permissive alternatives (`pdfplumber`/`pypdf` and a managed S3-compatible store).
- **Clinical terminologies & model weights:** No proprietary terminology tables or LLM weights are bundled in this repo. Independent licenses/terms apply to **SNOMED CT**, **LOINC**, **MedGemma**, and other external resources — see [NOTICE](NOTICE).
