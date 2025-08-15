-- Bootstrap databases, extensions, and core schemas for MedAI Platform (Modules U1-U6)

-- Separate database for HAPI FHIR R4 server
SELECT 'CREATE DATABASE hapi_fhir'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'hapi_fhir')\gexec

-- The entrypoint already connects to POSTGRES_DB. CREATE DATABASE does not switch it.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ============================================================================
-- U1 / U2: Patient Identity Links & Raw Provenance Staging (HITL Gate)
-- ============================================================================
CREATE TABLE IF NOT EXISTS patient_contact_links (
    link_id             UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    patient_id          TEXT NOT NULL,
    channel             TEXT NOT NULL CHECK (channel IN ('phone', 'email')),
    contact_value       TEXT NOT NULL,
    verified            BOOLEAN NOT NULL DEFAULT FALSE,
    verified_at         TIMESTAMPTZ,
    is_shared_device    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (patient_id, channel, contact_value)
);
-- Note: contact_value is intentionally NOT unique across patient_id so shared family phones
-- are supported WITHOUT ever auto-merging or exposing another patient's records.

CREATE TABLE IF NOT EXISTS staging_extractions (
    extraction_id        UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    patient_id           TEXT NOT NULL,
    document_ref_id      TEXT NOT NULL,
    minio_object_uri     TEXT NOT NULL,
    source_sha256        TEXT NOT NULL,
    doc_type             TEXT NOT NULL,
    model_name           TEXT NOT NULL,
    raw_extraction_json  JSONB NOT NULL,
    min_confidence       DOUBLE PRECISION NOT NULL,
    requires_human_review BOOLEAN NOT NULL DEFAULT TRUE,
    review_status        TEXT NOT NULL DEFAULT 'pending'
                         CHECK (review_status IN ('pending', 'confirmed', 'rejected', 'amended')),
    reviewed_by          TEXT,
    reviewed_at          TIMESTAMPTZ,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_staging_patient ON staging_extractions (patient_id, review_status);

-- ============================================================================
-- U1 / U3: Versioned Medicine Product Catalog & Separate Purchase Log
-- ============================================================================
CREATE TABLE IF NOT EXISTS med_product_catalog (
    catalog_id           TEXT PRIMARY KEY,
    country              TEXT NOT NULL DEFAULT 'IN',
    brand_name           TEXT NOT NULL,
    manufacturer         TEXT,
    dosage_form          TEXT NOT NULL,
    route                TEXT,
    release_mechanism    TEXT DEFAULT 'immediate',
    pack_size_value      DOUBLE PRECISION,
    pack_size_unit       TEXT,
    active_ingredients   JSONB NOT NULL,  -- list of {inn, rxcui, atc, numerator_val, numerator_unit, denominator_val, denominator_unit}
    excipients           JSONB DEFAULT '[]'::jsonb,
    source_url           TEXT,
    label_revision       TEXT,
    retrieved_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    match_status         TEXT NOT NULL DEFAULT 'verified'
                         CHECK (match_status IN ('verified', 'ambiguous', 'needs_review', 'deprecated'))
);
CREATE INDEX IF NOT EXISTS idx_med_catalog_brand_trgm ON med_product_catalog USING gin (brand_name gin_trgm_ops);

CREATE TABLE IF NOT EXISTS purchase_log (
    purchase_id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    patient_id           TEXT NOT NULL,
    bought_for_patient_id TEXT NOT NULL,
    purchased_at         TIMESTAMPTZ NOT NULL,
    pharmacy_name        TEXT,
    receipt_ref          TEXT,
    printed_product_name TEXT NOT NULL,
    manufacturer         TEXT,
    strength_text        TEXT,
    dosage_form          TEXT,
    pack_size_text       TEXT,
    quantity             DOUBLE PRECISION,
    catalog_id           TEXT REFERENCES med_product_catalog(catalog_id),
    linked_symptom_text  TEXT,
    linked_encounter_id  TEXT,
    use_confirmed        BOOLEAN NOT NULL DEFAULT FALSE,
    fhir_statement_id    TEXT,            -- NULL until patient explicitly confirms actual intake
    document_ref_id      TEXT,
    source_sha256        TEXT,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_purchase_patient ON purchase_log (patient_id, purchased_at DESC);

-- ============================================================================
-- U4: 3-Layer Hybrid RAG Tables (Strict Tenant Separation)
-- ============================================================================
-- Layer 2: Patient Unstructured Clinical Chunks (ALWAYS filtered by patient_id)
CREATE TABLE IF NOT EXISTS patient_chunks (
    chunk_id             UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    patient_id           TEXT NOT NULL,
    encounter_id         TEXT,
    visit_date           DATE,
    hospital             TEXT,
    doctor               TEXT,
    doc_type             TEXT NOT NULL,
    section              TEXT NOT NULL,
    document_ref_id      TEXT NOT NULL,
    chunk_index          INTEGER NOT NULL,
    content              TEXT NOT NULL,
    contextual_text      TEXT NOT NULL,
    content_tsv          TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', contextual_text)) STORED,
    embedding            VECTOR(768),
    metadata             JSONB DEFAULT '{}'::jsonb,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_patient_chunks_tenant ON patient_chunks (patient_id, visit_date DESC);
CREATE INDEX IF NOT EXISTS idx_patient_chunks_tsv ON patient_chunks USING gin (content_tsv);
CREATE INDEX IF NOT EXISTS idx_patient_chunks_vec ON patient_chunks USING hnsw (embedding vector_cosine_ops);

-- Layer 3: External Clinical Knowledge Index (Completely isolated from patient data)
CREATE TABLE IF NOT EXISTS clinical_knowledge_chunks (
    chunk_id             UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source_name          TEXT NOT NULL,   -- e.g., openFDA, DailyMed, WHO, ICMR
    source_url           TEXT,
    topic                TEXT NOT NULL,
    drug_rxcui           TEXT,
    drug_atc             TEXT,
    section              TEXT NOT NULL,
    content              TEXT NOT NULL,
    content_tsv          TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    embedding            VECTOR(768),
    retrieved_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_knowledge_tsv ON clinical_knowledge_chunks USING gin (content_tsv);
CREATE INDEX IF NOT EXISTS idx_knowledge_vec ON clinical_knowledge_chunks USING hnsw (embedding vector_cosine_ops);

-- ============================================================================
-- U5: Living Patient Summary (IPS) & Temporal Knowledge Graph
-- ============================================================================
CREATE TABLE IF NOT EXISTS patient_ips_snapshots (
    patient_id           TEXT PRIMARY KEY,
    ips_json             JSONB NOT NULL,
    ips_markdown         TEXT NOT NULL,
    token_count          INTEGER NOT NULL,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS kg_nodes (
    node_id              TEXT PRIMARY KEY,
    patient_id           TEXT NOT NULL,
    node_type            TEXT NOT NULL,   -- Encounter, Condition, Medication, ActiveIngredient, Symptom, LabTrend, WearableAnomaly, Purchase
    label                TEXT NOT NULL,
    fhir_ref             TEXT,
    event_start          TIMESTAMPTZ,
    event_end            TIMESTAMPTZ,
    properties           JSONB DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_kg_nodes_patient ON kg_nodes (patient_id, node_type);

CREATE TABLE IF NOT EXISTS kg_edges (
    edge_id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    patient_id           TEXT NOT NULL,
    source_node_id       TEXT NOT NULL REFERENCES kg_nodes(node_id) ON DELETE CASCADE,
    target_node_id       TEXT NOT NULL REFERENCES kg_nodes(node_id) ON DELETE CASCADE,
    relation             TEXT NOT NULL,   -- DIAGNOSED, PRESCRIBED, CONTAINS_INGREDIENT, REPORTED_USE, PURCHASED, KNOWN_ADR, CONCURRENT_WITH
    event_time           TIMESTAMPTZ,
    confidence           DOUBLE PRECISION DEFAULT 1.0,
    source_ref_id        TEXT,
    properties           JSONB DEFAULT '{}'::jsonb
);
CREATE INDEX IF NOT EXISTS idx_kg_edges_patient ON kg_edges (patient_id, relation);
