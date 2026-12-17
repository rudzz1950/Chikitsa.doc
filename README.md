# Chikitsa.doc — Patient Contextual Memory & Clinical AI Platform

[![MedAI CI & Release Gates](https://github.com/rudzz1950/Chikitsa.doc/actions/workflows/ci.yml/badge.svg)](https://github.com/rudzz1950/Chikitsa.doc/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![Next.js 15](https://img.shields.io/badge/Next.js-15-black.svg)](frontend/package.json)
[![PostgreSQL 16 + pgvector](https://img.shields.io/badge/PostgreSQL-16_%2B_pgvector-336791.svg)](backend/migrations)

**Structured medical memory, clinical document extraction, drug safety analysis and evidence-backed AI synthesis with Python, PostgreSQL and LangGraph.**

Chikitsa.doc is designed for real-world Indian healthcare fragmentation — scanned prescriptions, multilingual lab PDFs, multi-member households sharing a single phone number, multi-ingredient Indian brand/FDC medicines, unconfirmed pharmacy receipts, wearable traces with missing gaps, and strict row-level privacy isolation (`FORCE RLS`).

> **Synthetic Use Only:** This repository contains code only (no patient data, datasets, or model weights). Real patient data (PHI) and clinical use remain disabled (`ready_for_real_phi = false`) until formal DPDP/HIPAA privacy, clinical safety, terminology licensing, and external penetration-test sign-offs are completed.

---

## Table of Contents

1. [System Architecture & 5-Memory Data Model](#1-system-architecture--5-memory-data-model)
2. [Database Schema, RLS & Migration History (`001`..`016`)](#2-database-schema-rls--migration-history-001016)
3. [Document Ingestion, Multilingual OCR & Human Review Pipeline](#3-document-ingestion-multilingual-ocr--human-review-pipeline)
4. [3-Layer Hybrid Medical RAG, Living FHIR IPS & Temporal KG](#4-3-layer-hybrid-medical-rag-living-fhir-ips--temporal-kg)
5. [Clinical AI Agent & Deterministic Safety Gate](#5-clinical-ai-agent--deterministic-safety-gate)
6. [Indian Medicine Intelligence (249 SKUs) & Safety Engine](#6-indian-medicine-intelligence-249-skus--safety-engine)
7. [Security, Identity, EMPI, Consent & Encrypted Recovery](#7-security-identity-empi-consent--encrypted-recovery)
8. [REST API Reference (57 Endpoints)](#8-rest-api-reference-57-endpoints)
9. [Frontend Mobile-First PWA (Next.js 15)](#9-frontend-mobile-first-pwa-nextjs-15)
10. [Configuration & Environment Variables](#10-configuration--environment-variables)
11. [Verified Tests & Benchmarks](#11-verified-tests--benchmarks)
12. [Quick Start & Developer Commands](#12-quick-start--developer-commands)
13. [Release Boundaries (Open Gates Before Real PHI)](#13-release-boundaries-open-gates-before-real-phi)
14. [License & Third-Party Notices](#14-license--third-party-notices)

---

## 1. System Architecture & 5-Memory Data Model

```mermaid
flowchart LR
    PWA["Next.js 15 Mobile-First PWA<br/>(12 Pages · Patient & Clinician Portals)"] -->|Bearer Auth + Scoped Grants| API["FastAPI Clinical API + AI Bridge<br/>(backend/main.py + ai_bridge.py)"]
    API -->|FORCE RLS · medai_api| PG[("PostgreSQL 16 + pgvector<br/>Migrations 001..016")]
    API -->|ClamAV / Defender + Fernet| MINIO[("MinIO / Encrypted File Vault")]
    API -->|Outbox + Reindex Queue| REDIS[("Redis Broker<br/>(Opaque Job IDs Only)")]
    REDIS --> WORKER["Restricted Celery Worker<br/>(medai_ingest: OCR, LLM Fallback,<br/>Background pgvector Re-embed)"]
    WORKER --> PG
    WORKER --> MINIO
    WORKER -.->|Optional Local GPU| LLM["llama.cpp Vulkan/CUDA<br/>or Ollama (Fail-Closed)"]
    API --> AGENT["LangGraph Clinical Agent<br/>13 Server-Bound Tools +<br/>Hybrid RAG + Living IPS + KG"]
```

### The 5-Memory Longitudinal Clinical Model

Rather than flattening everything into unstructured text chunks, Chikitsa.doc maintains five strictly separated clinical memories anchored to **HL7 FHIR R4** and **ABDM 6.5.0**:

| Memory Layer | Clinical Content | Key Invariants |
|---|---|---|
| **1. Clinical History** | `Encounter`, `Condition`, `AllergyIntolerance`, `Procedure`, `Immunization`, `FamilyMemberHistory`, `Observation`, `DiagnosticReport` | Event-date ordered (`event_day`) separately from `recorded_at`; immutable version history (`clinical.versions`); resolved allergies & preliminary labs never promoted to active/final trends. |
| **2. 4-Tier Medication Memory** | `MedicationRequest` (prescribed), `MedicationDispense` (dispensed), `Purchase` (receipt/pack), `MedicationStatement` (confirmed intake/stop) | A pharmacy receipt (`Purchase`) **never** proves consumption (`use_confirmed = false`); stopped medications preserve `stop_reason` (e.g., ACE-inhibitor cough) as history. |
| **3. Symptom & Patient Narrative** | Dated patient-reported symptoms, severity, corrections, and source provenance | Preserves original text alongside structured corrections; untrusted text passes through `PromptInjectionFirewall` before synthesis. |
| **4. Physiological / Wearable Memory** | Consented Apple Health XML & Android Health Connect JSON (HR, SpO2, sleep, steps, BP, glucose, weight) | Explicit `coverage` and `gaps` tracking — missing days are **never** interpolated or treated as zero measurements; dynamic median-baseline anomaly detection exports non-gap daily FHIR `Observation`s. |
| **5. Contextual Memory & Temporal KG** | Safety-priority Living FHIR IPS + dated NetworkX Knowledge Graph (`kg_nodes`, `kg_edges`) | Recurring clinical patterns (e.g., cough episodes across 2022 and 2026) are linked with `is_hypothesis = true` without ever asserting undocumented causation. |

### Repository Branch & Module Layout

| Directory / Branch | Responsibility | Key Files |
|---|---|---|
| `backend/migrations/` (`database`) | Single authoritative PostgreSQL 16 schema, RLS, `pgvector` sync, leases & scoped roles | `001_profiles.sql` .. `016_scoped_roles_and_revocation.sql`, `docker/postgres/init.sql`, `backend/db.py`, `backend/backup.py`, `backend/reconcile.py` |
| `backend/` (`backend`) | FastAPI clinical API, auth, authority, FHIR/ABDM validator, EMPI, document ingestion, Celery worker & AI bridge | `main.py`, `auth.py`, `authority.py`, `fhir_validator.py`, `import_proof.py`, `records.py`, `empi.py`, `documents.py`, `extract.py`, `evaluate_scans.py`, `worker.py`, `ai_bridge.py`, `runtime.py` |
| `src/medai/` (`ai-engine`) | Core AI/clinical libraries & standalone gateway | `u1_data`, `p04_abdm`, `p06_llm`, `p07_medicine`, `p09_embeddings`, `p10_rag`, `p11_memory`, `p12_wearables`, `p13_agent`, `p14_security`, `p15_evals`, `api` |
| `frontend/` (`frontend`) | Next.js 15 App Router mobile-first PWA | `frontend/src/app/*`, `frontend/src/lib/store.tsx`, `frontend/public/manifest.json` |
| `deploy/`, `docker/`, `.github/`, `scripts/`, `tests/` (`infra-ci`) | Multi-stage Dockerfiles, isolated Compose, Caddy TLS/redacted logging, CI/CD, GPU benchmarks & test suite | `deploy/docker-compose.prod.yml`, `.github/workflows/ci.yml`, `scripts/benchmark_local_llm.py`, `deploy/scripts/isolated_drill.py`, `tests/` |

---

## 2. Database Schema, RLS & Migration History (`001`..`016`)

PostgreSQL bootstrap (`docker/postgres/init.sql` and `deploy/postgres-base.sql`) initializes only the `hapi_fhir` database, extensions (`vector`, `pg_trgm`, `uuid-ossp`), and `REVOKE CREATE ON SCHEMA public FROM PUBLIC`. Every table, trigger, and RLS policy lives exclusively in checksum-verified `backend/migrations/` (`python -m backend.db`):

| Migration | Purpose |
|---|---|
| `001_profiles.sql` | `clinical.patients`, `clinical.sessions`, `clinical.viewer()` bound to `app.session_hash`, initial RLS. |
| `002_records.sql` | `clinical.records`, `clinical.synthetic_cases`, chronological `(patient_id, event_day DESC, source_id)` index. |
| `003_identity.sql` | Separates `accounts`, `contacts`, `credentials`, `profile_grants`, `challenges`; single-use challenge throttling & session rotation. |
| `004_workflows.sql` | Record versioning trigger (`clinical.versions`), `demographics`, `review_sources`, `decisions` audit log, `documents`, `outbox`, `search_evidence`. |
| `005_authority.sql` | Offline-reviewed `clinical.authority` (`doctor`, `guardian`, `abha`), one-use `recovery`, `replacements`, `import_grants`, `clinical.withdraw()`. |
| `006_unlink.sql` | Reversible EMPI unlink trigger (`undo_link`) withdrawing grants, soft-removing unlinked records & purging stale projections. |
| `007_access.sql` | Restricted `medai_ingest` NOLOGIN worker group (zero credential/session access) & `linked_memory` invalidation trigger. |
| `008_ai_memory_rag.sql` | `clinical.patient_chunks` (768d + `content_tsv` + conditional HNSW `vector(768)`), `knowledge_chunks` (zero `patient_id`), `ips_snapshots`, `kg_nodes`, `kg_edges`, `memory_reindex_queue`, `FORCE RLS`. |
| `008_consult.sql` | Time-limited `clinical.consultations` backed by approved doctor authority (`consult_action`, `consult_read`). |
| `009_projection_fence.sql` | Serializes projection publication and record invalidation per patient via `pg_advisory_xact_lock(hashtextextended(patient_id, 912))`. |
| `010_extraction_lease.sql` | Adds paired `(lease_id, lease_until)` columns to `clinical.outbox` so expired workers cannot overwrite a fresh claim. |
| `011_reindex_edits.sql` | Re-enqueues document search evidence indexing whenever a document-backed record is edited. |
| `012_import_receipts.sql` | `clinical.import_receipts` (`FORCE RLS`) tracking `(patient_id, issuer, nonce)` to reject replay attacks (`409`). |
| `013_sync_vector.sql` | Trigger `sync_patient_vector()` synchronizing 768-dim `embedding_arr` writes to native `pgvector` `vector(768)` column. |
| `014_history_scope.sql` | Keeps removed manual records auditable by their owner while hiding unlinked external imports. |
| `015_background_embedding_worker.sql` | Adds lease/retry tracking to `clinical.memory_reindex_queue`, triggers refresh on demographics edits, and grants `medai_ingest` read access to active records for background embedding (`P09-05`). |
| `016_scoped_roles_and_revocation.sql` | Separates `dependent_owner`, `guardian_read`, `guardian_write`, and scoped clinician consultations (`timeline:read`, `brief:read`) with `VOLATILE` live revocation/expiry checks (`verify_active_access`, `consult_verify`, `consult_bundle`) (`A06`). |

### Least-Privilege Database Roles

| Role | Used By | Allowed Operations | Explicitly Denied |
|---|---|---|---|
| `medai_admin` | Migration & backup CLI only | Schema DDL, `backend.db`, `backend.backup`, offline `backend.authority` review | Never configured on API or worker containers |
| `medai_api` | FastAPI HTTP service | Scoped `SELECT`/`INSERT`/`UPDATE` strictly filtered by `FORCE RLS` + `clinical.viewer()` | Direct access to `credentials`, `challenges`, `recovery`, cross-patient rows |
| `medai_ingest` | Celery workers & outbox relay | `outbox`, `memory_reindex_queue`, `documents` status/candidates, active `records` read, `patient_chunks`/`ips_snapshots`/`kg_*` writes | `sessions`, `credentials`, `contacts`, `challenges`, `recovery`, `decisions` |

---

## 3. Document Ingestion, Multilingual OCR & Human Review Pipeline

```mermaid
sequenceDiagram
    participant User as Patient / Guardian (documents:write)
    participant API as FastAPI (documents.py)
    participant AV as ClamAV / Defender
    participant Vault as MinIO / Fernet Vault
    participant DB as PostgreSQL (outbox)
    participant Worker as Celery Worker (medai_ingest)
    participant LLM as Local LLM (Optional)

    User->>API: POST /v1/patients/{pid}/documents?consent=true
    API->>AV: Quarantine scan (fail-closed 503 if unavailable)
    API->>API: Structural scan (PDF active-content/JS rejection, image bounds, FHIR Observation subject check)
    API->>DB: Deduplicated INSERT clinical.documents + outbox('extract')
    API->>Vault: Encrypt bytes (Fernet EnvelopeEncryptor) & store by SHA-256
    API-->>User: 202 Accepted {id, state: "queued", revision}

    Worker->>DB: Claim outbox lease (5m) + verify active grant & documents:write
    Worker->>Vault: Decrypt & verify SHA-256 checksum
    Worker->>Worker: PyMuPDF text/layout -> RapidOCR -> camel-case spacing & Hindi/Devanagari norm -> partial-row retention
    opt MEDAI_LLM_FALLBACK=llamacpp|ollama and unstructured/low-confidence rows
        Worker->>LLM: Schema-constrained extraction (untrusted-data fence + repeat_penalty=1.15)
        LLM-->>Worker: Validated JSON or graceful fallback to OCR candidates
    end
    Worker->>DB: Re-verify lease + unrevoked/unexpired grant -> publish state='review'

    User->>API: POST /v1/jobs/{jid}/review (revision-checked decisions + corrections)
    API->>DB: Atomic commit to clinical.records + trigger memory_reindex_queue
    Worker->>DB: Background pgvector 768d embedding + IPS + KG refresh
```

### Key Safety Guarantees in Ingestion
- **Zero silent drops & multi-column table parsing:** Detects 2-column pathology/biochemistry layouts with horizontal gutter separation so adjacent columns never scramble values. When a document mixes clean rows and smudged/illegible rows (e.g., `Glycomet-GP ??? BD`), recognized rows remain structured while missed clinical lines are preserved as low-confidence `Unclassified` candidates (`confidence <= 0.45`) for LLM escalation or human review.
- **Multilingual Indian support:** Devanagari numerals (`०-९`), Hindi date headers (`दिनांक`, `तारीख`), medication forms (`गोली`, `कैप्सूल`, `सिरप`), and common analytes (`हीमोग्लोबिन`, `ग्लूकोज`, `क्रिएटिनिन`) are normalized while keeping `raw_text` verbatim and flagging `verify multilingual extraction` (`confidence <= 0.78`).
- **Mandatory human approval:** Low-confidence candidates (`< 0.80`) or prescriptions missing `strength` return **HTTP 422** if blindly accepted without human correction or rejection. Measured observations require numeric-only corrections with matching UCUM units.

---

## 4. 3-Layer Hybrid Medical RAG, Living FHIR IPS & Temporal KG

1. **Layer 1 — Structured Clinical Facts & Safety-Priority IPS (`src/medai/p11_memory/ips.py`):**
   - Compiles a compact, versioned FHIR International Patient Summary (`<= 1,100` tokens) with content-hash-gated versioning (`clinical.ips_snapshots`), `feed_freshness` metadata, and safety-priority overflow protection — **all allergies, active medications, stopped-with-reason medications, conflicts, and unconfirmed purchases are never dropped** under token limits.
2. **Layer 2 — Tenant-Scoped 3-Channel Hybrid Retrieval (`src/medai/p09_embeddings/`, `src/medai/p10_rag/`):**
   - Section-aware clinical chunks store `patient_id`, `source_id`, `source_version`, `visit_date`, `char_start`/`char_end`, `verification_state`, and `embedding_model_id`.
   - Pre-filters strictly by `patient_id` before scoring (0.0% cross-patient leakage).
   - Combines **dense vector retrieval** (768d Postgres-persisted vectors + ONNX `BAAI/bge-small-en-v1.5`), **per-patient cached BM25** (`BM25Okapi` with automatic invalidation on upsert/delete), **Personalized PageRank over the patient Knowledge Graph** (`nx.pagerank` multi-hop associative recall), **Reciprocal Rank Fusion (RRF)**, **ONNX cross-encoder reranking** (`Xenova/ms-marco-MiniLM-L-6-v2`), and **gentle temporal weighting** that retains older high-relevance events (e.g., 2022 drug discontinuation).
3. **Layer 3 — Isolated External Clinical Knowledge (`clinical.knowledge_chunks`):**
   - Architecturally has **no `patient_id` column**; holds versioned external clinical guidelines and drug monographs separated from patient data.
4. **Bi-Temporal Knowledge Graph & Clinical Trajectory Analytics (`src/medai/p11_memory/graph.py`, `analytics.py`):**
   - Persists dated `kg_nodes` and bi-temporal `kg_edges` (`valid_from`, `valid_until`, `recorded_at`, `superseded_by`), supporting point-in-time (`query_bitemporal`), multi-hop associative traversal, and deterministic deterioration alerts (**KDIGO AKI** creatinine rise `>= 0.3 mg/dL` in 48h or `>= 1.5x`, rapid eGFR decline `> 5 mL/min/1.73m²/yr`, worsening HbA1c, and evidence-cited **Pre-Visit Consultation Prep**).

---

## 5. Clinical AI Agent & Deterministic Safety Gate

```mermaid
stateDiagram-v2
    [*] --> triage
    triage --> urgent_escalation: Red-flag emergency symptoms<br/>(chest pain, severe dyspnea, SpO2 drop, stroke signs)
    triage --> gather_evidence: Routine clinical query
    urgent_escalation --> [*]
    gather_evidence --> synthesize: 13 server-bound tools +<br/>PromptInjectionFirewall
    synthesize --> verify_citations: Wall-clock LLM deadline +<br/>deterministic fallback
    verify_citations --> [*]: Strip unsupported IDs, wrong dates,<br/>dose/purchase contradictions; abstain if unverified
```

### 15 Server-Bound LangChain Tools & Clinical Assertion Scoping (`src/medai/p13_agent/`)

Every tool binds `patient_id` from the authenticated server session (`ServerBoundScope`) — **`patient_id` never appears in any LLM tool schema or argument**. Clinical assertion scoping (`assertion_nlp.py`) classifies negation (*"denies chest pain"*), uncertainty (*"possible"*), conditional advice (*"return if chest pain occurs"*), and family history (*"father had MI"*) so triage never false-escalates and citation verification catches semantic polarity contradictions:

| Tool | Scope & Function |
|---|---|
| `get_patient_summary` | Returns the patient's versioned Living FHIR IPS snapshot. |
| `get_patient_conditions` | Lists active, resolved, and uncertain conditions with onset/abatement dates. |
| `get_patient_allergies` | Returns active allergies and separately flags historical/resolved allergies. |
| `get_patient_medications` | Returns confirmed `MedicationStatement`, `MedicationRequest`, and stopped medications with `stop_reason`. |
| `get_pharmacy_purchases` | Returns unconfirmed pharmacy receipts (`use_confirmed = false`) separately from confirmed meds. |
| `get_medicine_formulation` | Resolves an Indian brand/product to active ingredients (INN/RxCUI/ATC) via the 249-SKU catalog. |
| `get_lab_trends` | Returns dated numeric lab trajectories (excluding preliminary, cancelled, or entered-in-error results). |
| `get_hospital_visits` | Lists chronological encounters with hospital/provider provenance. |
| `get_wearable_summary` | Auto-detects the latest wearable window, computes median preceding baseline, and preserves gap counts. |
| `get_historical_symptoms` | Searches dated symptom entries and recurring episode clusters. |
| `search_patient_notes` | Runs scoped Hybrid RAG over authorized patient chunks only. |
| `search_clinical_knowledge` | Queries isolated Layer-3 external clinical references (zero patient data). |
| `verify_clinical_evidence` | Verifies cited `record_id`, `event_date`, revision, numeric doses, polarity, and purchase-vs-use claims. |
| `compute_clinical_scores` | Computes deterministic scores (CKD-EPI 2021 eGFR, HbA1c eAG) from verified patient records. |
| `get_clinical_trajectory_alerts` | Detects KDIGO AKI, rapid eGFR decline, and glycemic deterioration trends from dated labs. |

---

## 6. Indian Medicine Intelligence (249 SKUs) & Safety Engine

- **National Catalog (`src/medai/p07_medicine/national_catalog.py`):** 249 versioned Indian SKUs covering **NLEM 2022**, **PMBJP Jan Aushadhi** generics, Indian single-ingredient brands (`Envas 5`, `Enam 5`, `Dolo-650`, `Calpol 650`), fixed-dose combinations (`Glycomet-GP 1` vs `Glycomet-GP 2`), inhalers, and insulins — keeping pack size/volume strictly separate from active-ingredient concentration.
- **Ambiguity Review Gate:** Ambiguous shorthand brands without variant strength (e.g., bare `Glycomet-GP`) return `status = "ambiguous"` and require human disambiguation rather than guessing.
- **Clinical Safety Checks (`POST /v1/patients/{pid}/safety-check`):**
  - Binds automatically to the patient's RLS-visible active medications, allergies, conditions, symptoms, and latest eGFR, and explicitly reports `missing_inputs` (e.g., `latest_egfr_unavailable`, `documented_allergies_absent_or_unrecorded`, `unresolved_brands:*`).
  - **Duplicate active ingredient detection** across distinct Indian brands and FDCs (separating concurrent active use from unconfirmed purchase overlap).
  - **Cumulative daily Paracetamol limit** (`> 3,000 mg/day` across standalone & FDC products).
  - **Renal / eGFR safety alerts:** Metformin caution (`eGFR < 45`) / contraindication (`eGFR < 30`) and NSAID avoidance in CKD.
  - **Auto-derived CKD-EPI 2021 eGFR & Clinical Calculators (`clinical_calculators.py`):** 10 deterministic, peer-reviewed calculators (**CKD-EPI 2021 eGFR**, **Cockcroft-Gault CrCl**, **BMI/Mosteller BSA**, **HbA1c ↔ eAG**, **MAP**, **Albumin-Corrected Anion Gap**, **Corrected Calcium**, **CHA₂DS₂-VASc**, **HAS-BLED**, **CURB-65**). When explicit eGFR is absent, safety checks auto-compute CKD-EPI 2021 eGFR from Serum Creatinine + demographics.
  - **Expanded Pharmacological DDI Matrix (`ddi_matrix.py`):** 30+ high-impact clinical interaction & contraindication rules including **Triple Whammy AKI** (RAAS blocker + NSAID + diuretic), **Nitrate + PDE5 inhibitor** contraindication, **Clopidogrel + Omeprazole** CYP2C19 inhibition, **CYP3A4 statin myopathy**, **dual QT prolongation**, **serotonin syndrome**, **Dual RAAS blockade**, **anticoagulant + NSAID/antiplatelet bleeding**, **lithium/methotrexate/digoxin toxicity**, and **levothyroxine/fluoroquinolone cation chelation**.
- **Zero-PHI Terminology Service (`src/medai/p07_medicine/terminology_service.py`):** Controlled-vocabulary cached lookups against public **NLM RxNav**, **NLM LOINC**, **NLM ICD-10-CM**, and **openFDA** APIs (no patient identifiers ever leave the host).

---

## 7. Security, Identity, EMPI, Consent & Encrypted Recovery

- **Household Shared-Phone Isolation:** Multiple accounts may register with the same phone number (`clinical.contacts` is scoped per `account_id`); a shared phone **never** merges identities or leaks profiles across accounts.
- **Scoped Authority & Clinician Consultations:** Guardian requests (`POST /v1/authority`) require offline independent review (`python -m backend.authority`) and default to read-only (`guardian_read`: no record writes or raw document downloads). Clinicians access patient data exclusively via time-limited `clinical.consultations` grants with explicit `scopes` (`timeline:read`, `brief:read`); revoking mid-request immediately aborts delivery.
- **EMPI Record Linking (`backend/empi.py`):** Scores fuzzy/multilingual names, birth dates, historical contacts, and addresses into `quarantined` review candidates (`56/60` recall, `0` false auto-merges on 1,200 held-out pairs). Unlinking (`action = "unlink"`) atomically disables issuer import grants, soft-removes linked records, and purges `patient_chunks`, `ips_snapshots`, and `kg_*`.
- **Signed External Imports (`backend/import_proof.py`):** Production deliveries require Ed25519 signatures (`MEDAI_ISSUER_PUBLIC_KEYS`), 5-minute timestamp window (`±30s` skew), and single-use UUID nonces persisted in `clinical.import_receipts`.
- **Encrypted Backup, Restore & Reconciliation (`backend/backup.py`, `backend/reconcile.py`):** Streams authenticated, sequence-checked Fernet `.medai` archives (separate `BACKUP_ENCRYPTION_KEY` from `MEDAI_VAULT_ENCRYPTION_KEY`), excluding live sessions and temporary challenges. `backend.reconcile` audits missing, corrupt, and unclaimed vault objects read-only without automatic deletion.
- **Indian & Clinical PHI De-Identification (`src/medai/p14_security/phi_deid.py`) & Production Fail-Closed (`backend/runtime.py`):** Deterministically redacts bearer tokens, ABHA IDs, Aadhaar numbers, Indian PANs, phone numbers, emails, labeled patient/clinician names, MRNs/UIDs, DOBs, and PIN codes from logs and exports, and refuses to start in `APP_ENV=production` if placeholder `CHANGE_ME` secrets, non-TLS MinIO, or missing scanner/role dependencies are detected.
- **Authenticated Clinical MCP Server (`src/medai/mcp_server.py`):** Exposes read-only JSON-RPC 2.0 Model Context Protocol (`initialize`, `tools/list`, `tools/call`) via `POST /v1/patients/{pid}/mcp`, strictly bound to the caller's PostgreSQL `FORCE RLS` session and rejecting any client-supplied `patient_id`.

---

## 8. REST API Reference (61 Endpoints)

| Domain | Endpoints |
|---|---|
| **Health & Profiles** (`backend/main.py`) | `GET /health`, `POST /v1/register`, `GET /v1/me`, `POST /v1/profiles`, `GET /v1/profiles`, `GET /v1/profiles/{patient_id}` |
| **Auth & Contact Proof** (`backend/auth.py`, `authority.py`) | `POST /v1/contacts/challenges`, `POST /v1/contacts/verify`, `POST /v1/auth/challenges`, `POST /v1/auth/login`, `POST /v1/auth/refresh`, `POST /v1/auth/logout`, `POST /v1/auth/recovery-key`, `POST /v1/auth/recover`, `POST /v1/contacts/replace`, `POST /v1/contacts/confirm` |
| **Authority, Grants & Consultations** (`backend/authority.py`, `ai_bridge.py`) | `POST /v1/authority`, `GET /v1/authority`, `DELETE /v1/grants/{pid}`, `POST /v1/consultations`, `GET /v1/consultations/{grant_id}`, `POST /v1/consultations/{grant_id}/brief`, `DELETE /v1/consultations/{grant_id}`, `GET /v1/consent` |
| **Clinical Records, Timeline & EMPI** (`backend/records.py`, `authority.py`) | `GET /v1/patients/{pid}/timeline`, `POST/GET/PUT/DELETE /v1/patients/{pid}/records`, `PATCH /v1/patients/{pid}/records/observation`, `GET/PUT /v1/patients/{pid}/details`, `POST/GET /v1/patients/{pid}/sources`, `POST /v1/patients/{pid}/sources/review`, `POST /v1/imports/consent`, `POST /v1/imports` |
| **Document Ingestion & Review** (`backend/documents.py`) | `POST /v1/patients/{pid}/documents`, `GET /v1/jobs/{jid}`, `POST /v1/jobs/{jid}/retry`, `GET /v1/jobs/{jid}/original`, `DELETE /v1/jobs/{jid}`, `POST /v1/jobs/{jid}/review`, `GET /review` |
| **AI Memory, Hybrid RAG, Briefs, Analytics, Calculators & MCP** (`backend/ai_bridge.py`) | `GET /v1/patients/{pid}/ips`, `POST /v1/patients/{pid}/search/hybrid`, `POST /v1/patients/{pid}/briefs`, `POST /v1/medicine/resolve`, `POST /v1/patients/{pid}/safety-check`, `POST /v1/patients/{pid}/calculators`, `GET /v1/patients/{pid}/analytics`, `GET /v1/patients/{pid}/pre-visit-prep`, `POST /v1/patients/{pid}/mcp` |
| **ABDM HIU, HPR & Wearables** (`backend/ai_bridge.py`) | `POST /v1/patients/{pid}/abdm/consent-requests`, `GET /v1/patients/{pid}/abdm/consents`, `POST /v1/patients/{pid}/abdm/consents/{consent_id}/grant`, `POST /v1/patients/{pid}/abdm/consents/{consent_id}/revoke`, `POST /v1/patients/{pid}/abdm/ingest-bundle`, `GET /v1/abdm/hpr/verify/{practitioner_id}`, `POST /v1/patients/{pid}/wearables/import` |

---

## 9. Frontend Mobile-First PWA (Next.js 15)

Built with Next.js 15 App Router, React 19, Tailwind CSS v4, and PWA manifest (`frontend/public/manifest.json`). Defaults to strict live API mode (`NEXT_PUBLIC_SYNTHETIC_DEMO=false`) with profile-switch request abort fencing so stale responses never leak across family profiles.

| Route | View / Capability |
|---|---|
| `/` & `/login` | Landing, registration, mock challenge verification, login & session onboarding |
| `/dashboard` | Patient overview, Living IPS summary & family profile switcher |
| `/timeline` | Cursor-paginated chronological hospital/lab/Rx timeline with original source viewer |
| `/medications` | 4-tier medication reconciliation (active, stopped with reason, allergies, unconfirmed pharmacy purchases) |
| `/trends` | Dated lab trajectories & wearable physiological trends with explicit missing-interval gaps |
| `/symptoms` | Patient symptom entry, edit & recurring-episode log |
| `/uploads` | File upload, mobile camera prescription capture (`capture="environment"`), ABDM pull, wearable import & side-by-side extraction review |
| `/assistant` | Cited patient clinical assistant wired to `POST /v1/patients/{pid}/briefs` with original evidence links |
| `/consent` | Consent history audit log, clinician consultation grants & immediate revocation controls |
| `/settings` | Demographics, historical addresses, contact replacement & recovery key controls |
| `/clinician` | Scoped clinician portal with consented timeline, lab trends, live safety check & cited consultation brief |
| `/api/cohort/[caseId]` | Isolated local demo cohort endpoint (disabled when `NEXT_PUBLIC_SYNTHETIC_DEMO=false`) |

---

## 10. Configuration & Environment Variables

See [`deploy/.env.prod.example`](deploy/.env.prod.example) for the complete production template:

| Variable | Purpose |
|---|---|
| `APP_ENV` | `development` or `production` (production rejects `CHANGE_ME` defaults, requires TLS MinIO & scanner) |
| `MEDAI_ADMIN_URL` | Migration-owner / backup PostgreSQL URL (never passed to API or worker) |
| `MEDAI_API_URL` | Least-privilege `medai_api` PostgreSQL URL for FastAPI (`FORCE RLS` enforced) |
| `MEDAI_WORKER_URL` | Least-privilege `medai_ingest` PostgreSQL URL for Celery workers & outbox relay |
| `MEDAI_REDIS` | Redis broker URL (carries opaque job UUIDs only, never clinical payloads) |
| `MEDAI_MINIO`, `MEDAI_MINIO_USER`, `MEDAI_MINIO_SECRET`, `MEDAI_MINIO_TLS` | Private encrypted object storage for raw uploaded documents |
| `MEDAI_VAULT_ENCRYPTION_KEY`, `BACKUP_ENCRYPTION_KEY` | Separate 32-byte URL-safe base64 Fernet keys for raw document vault vs. `.medai` archives |
| `MEDAI_ISSUER_PUBLIC_KEYS` | JSON map of `{issuer: base64_ed25519_pubkey}` required for signed production `/v1/imports` |
| `MEDAI_LLM_FALLBACK` | `off` (default), `llamacpp` (`LLAMACPP_BASE_URL`, `LLAMACPP_MODEL`), or `ollama` (`OLLAMA_BASE_URL`, `OLLAMA_MODEL`) |
| `TEST_MEDAI_ADMIN_URL`, `TEST_MEDAI_API_URL`, `TEST_MEDAI_WORKER_URL` | Explicit isolated PostgreSQL URLs used by integration tests (never falls back to dev DB) |
| `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_SYNTHETIC_DEMO` | Frontend API base URL & strict demo toggle (`false` in production) |

---

## 11. Verified Tests & Benchmarks

### End-to-End Verification Matrix

| Suite | Scope | Verified Result |
|---|---|---|
| **GitHub Actions CI** (`.github/workflows/ci.yml`) | `python-unit-and-eval-gates`, `postgres-rls-and-bridge-integration` (`pgvector` + ClamAV), `frontend-build-and-smoke` (`DEMO=false`) | **3 / 3 jobs green** |
| **Full Python Suite (Live PostgreSQL 16 + `pgvector`)** | Unit, evals, identity, authority, workflows, import proof, AI bridge, calculators, DDI, assertion NLP, bi-temporal KG/PPR, analytics, MCP, `P09-05`, `A06`, `A16`, `A18` | **110 passed, 0 failed, 0 skipped** |
| **Isolated Loopback Drill** (`deploy.scripts.isolated_drill`) | Ephemeral `pgvector` DB, encrypted MinIO, Redis relay, restricted Celery restart, review & native vector index | **13 passed + E2E PASS** |
| **Ruff Lint & Next.js Strict Build** | `ruff check src backend tests deploy/scripts scripts` + `NEXT_PUBLIC_SYNTHETIC_DEMO=false npm run build` | **0 lint errors · 15 / 15 routes built** |

### Held-Out OCR & Scan Evaluation (`python -m backend.evaluate_scans`)

| Category | Cases | Exact Fields | Unit Errors | Abstentions | Flagged for Human Review |
|---|---:|---:|---:|---:|---:|
| Clean rendered lab scans | 4 | 16 / 16 | 0 | 0 | 2 / 4 (compact spacing recovery) |
| Degraded scans (rotated, blurred, JPEG Q40) | 4 | 16 / 16 | 0 | 0 | 4 / 4 |
| Multi-page date isolation (3 pages) | 3 | 12 / 12 | 0 | 0 | 0 / 3 |
| Bilingual Hindi (Devanagari) + English PDFs | 3 | 12 / 12 | 0 | 0 | 3 / 3 |
| Simulated script-font handwritten scans | 3 | 9 / 12 | 0 | 1 | 3 / 3 |
| **Total** | **17** | **65 / 68** | **0** | **1** | **100% of degraded/multilingual/handwritten** |

### Hybrid Medical RAG Ablation & Local GPU LLM Comparison

| Retrieval Method (ONNX Neural, 25 held-out questions) | Recall@1 | Recall@3 | Recall@5 | MRR | nDCG@5 | Leakage |
|---|---:|---:|---:|---:|---:|---:|
| `hybrid_rrf_rerank` (`bge-small-en-v1.5` + cached BM25 + RRF + `ms-marco-MiniLM-L-6-v2`) | **0.78** | **1.00** | **1.00** | **0.9267** | **0.9452** | **0.0%** |

| Local GPU Model (GTX 1650 4 GB · `llama.cpp` Vulkan b13418 · 5 Indian fixtures) | Schema Pass | Field Exact | Abstention Acc. | Hallucinations | Peak VRAM | Avg Latency |
|---|---:|---:|---:|---:|---:|---:|
| `qwen2.5-0.5b-instruct-q4_k_m` | 40.0% | 4.35% | 100.0% | 0 | 776 MB | 32.2 s |
| `smollm2-360m-instruct-q8_0` | 20.0% | 0.00% | 0.0% | 0 | 979 MB | 41.6 s |

*Takeaway:* Sub-1B quantized models fit comfortably under 1 GB VRAM and fail closed on strict Pydantic schemas with zero silent hallucinations, empirically confirming why deterministic PyMuPDF/OCR + human review remains the primary path and why 4B-class medical weights (`medgemma-4b-it:q4_0` / `q4_k_m`) are required before enabling autonomous LLM extraction.

---

## 12. Quick Start & Developer Commands

### 1. Prerequisites & Install
```bash
# Python 3.10+ with uv, Node.js 22+, PostgreSQL 16 (with pgvector), Redis 7
uv sync --frozen --all-extras
cd frontend && npm ci && cd ..
```

### 2. Generate Local Synthetic Fixtures (Excluded from Git)
```bash
uv run medai-u1 generate-indian
uv run medai-u1 generate-golden
```

### 3. Lint, Unit Tests & Live PostgreSQL Integration Tests
```bash
# Lint across all modules
uv run ruff check src backend tests deploy/scripts scripts

# Fast unit, FHIR validator, audit & Phase 15 release-gate tests
uv run pytest -v tests/unit tests/evals tests/integration/test_unified_pipeline.py tests/test_profiles.py

# Full live PostgreSQL + pgvector suite (configure dedicated test DB credentials first)
# export TEST_MEDAI_ADMIN_URL=... TEST_MEDAI_API_URL=... TEST_MEDAI_WORKER_URL=...
uv run pytest -v
```

### 4. Local Services, E2E Verifier, OCR Eval & GPU Benchmark
```powershell
# Build Next.js PWA (strict live mode by default)
cd frontend; npm run build; cd ..

# Launch FastAPI + PostgreSQL RLS + Next.js PWA together (Windows PowerShell)
.\scripts\start_e2e.ps1

# Run the live 9-step PostgreSQL RLS end-to-end journey
uv run python scripts/verify_e2e_live.py

# Run local loopback stack drill (ephemeral pgvector DB + MinIO + Redis + Celery)
uv run python -m deploy.scripts.isolated_drill

# Run the 17-case held-out OCR & multilingual scan evaluation
uv run python -m backend.evaluate_scans

# Benchmark local quantized GGUF models on held-out Indian fixtures (llama.cpp Vulkan/CUDA or Ollama)
uv run python scripts/benchmark_local_llm.py --provider llamacpp --models .local/models/model_a.gguf .local/models/model_b.gguf

# Encrypted backup, restore & read-only vault reconciliation
uv run python -m backend.backup once
uv run python -m backend.backup restore --file <archive.medai>
uv run python -m backend.reconcile
```

### 5. Production Container Stack
```bash
cp deploy/.env.prod.example deploy/.env.prod
# Populate real secrets, TLS certs, ClamAV signatures & restricted PostgreSQL roles (medai_api, medai_ingest)
docker compose -f deploy/docker-compose.prod.yml up -d --build
```

---

## 13. Release Boundaries (Open Gates Before Real PHI)

The following gates remain intentionally open and must pass before processing real patient data:

- **Infrastructure & Disaster Recovery:** Building & probing production images with scanner-outage fail-closed verification (`A08`), full-stack HAPI + remote vault DR failover drills (`A09`), and cloud GPU/CPU provisioning, live cluster alerting, and containerized HTTP load/cost tuning (`P16-07`, `P16-09`, `P16-11`).
- **External Registries & Live Providers:** Real guardianship authority verification, live HPR practitioner registry checks, production ABHA/ABDM credentials, live SMS/email delivery providers, and external issuer onboarding (`P02-09`, `P02-11`, `P02-12`, `P02-14`, `A05`).
- **Terminology Licensing & Human Compliance Sign-Offs:** Independent SNOMED CT affiliate/national license clearance (`P04-08`) and formal human DPDP/HIPAA privacy, clinical safety, and external penetration-test sign-offs (`P14-12`).

---

## 14. License & Third-Party Notices

This repository is licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

- **Copyleft runtime dependencies:** `pymupdf` (PyMuPDF) and the optional `minio/minio` container image are licensed under **GNU AGPL-3.0-only**; commercial/closed-source deployments should comply with AGPL-3.0, obtain a commercial license, or swap them for permissive alternatives (`pdfplumber`/`pypdf` and a managed S3-compatible store).
- **Clinical terminologies & model weights:** No proprietary terminology tables or LLM weights are bundled in this repo. Independent licenses/terms apply to **SNOMED CT**, **LOINC**, **MedGemma**, and other external resources — see [NOTICE](NOTICE).
