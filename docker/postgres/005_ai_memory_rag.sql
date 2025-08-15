-- P17-02: Unified clinical.* Schema Migration reconciling Phases 01-05 (clinical.*) with Phases 06-16 AI tables.
-- Shares clinical.patients foreign keys and clinical.viewer() / clinical.family_ids() RLS policies.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- 1. Layer 2: Scoped Patient Clinical Chunks (pgvector + FTS under clinical.*)
CREATE TABLE IF NOT EXISTS clinical.patient_chunks (
    chunk_id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id           varchar(36) NOT NULL REFERENCES clinical.patients(id) ON DELETE CASCADE,
    source_id            text NOT NULL,
    source_version       text NOT NULL DEFAULT 'v1',
    encounter_id         text,
    visit_date           date,
    hospital             text,
    doc_type             text NOT NULL,
    section              text NOT NULL,
    chunk_index          int NOT NULL DEFAULT 0,
    char_start           int NOT NULL DEFAULT 0,
    char_end             int NOT NULL DEFAULT 0,
    verification_state   text NOT NULL DEFAULT 'verified'
                         CHECK (verification_state IN ('verified','patient_reported','unconfirmed','rejected')),
    embedding_model_id   text NOT NULL DEFAULT 'medai/hashed-clinical-768',
    content              text NOT NULL,
    contextual_text      text NOT NULL,
    content_tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', contextual_text)) STORED,
    embedding            vector(768),
    metadata             jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_clin_chunks_tenant ON clinical.patient_chunks (patient_id, visit_date DESC);
CREATE INDEX IF NOT EXISTS idx_clin_chunks_tsv ON clinical.patient_chunks USING gin (content_tsv);
CREATE INDEX IF NOT EXISTS idx_clin_chunks_vec ON clinical.patient_chunks USING hnsw (embedding vector_cosine_ops);

-- 2. Layer 3: Isolated External Clinical Knowledge (no patient_id column by design!)
CREATE TABLE IF NOT EXISTS clinical.knowledge_chunks (
    knowledge_id         text PRIMARY KEY,
    source_name          text NOT NULL,
    source_url           text,
    version              text NOT NULL,
    topic                text NOT NULL,
    drug_atc             text,
    content              text NOT NULL,
    content_tsv          tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
    embedding            vector(768),
    retrieved_at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_clin_know_tsv ON clinical.knowledge_chunks USING gin (content_tsv);

-- 3. Living Patient Summary (FHIR IPS) & Temporal Knowledge Graph
CREATE TABLE IF NOT EXISTS clinical.ips_snapshots (
    patient_id           varchar(36) PRIMARY KEY REFERENCES clinical.patients(id) ON DELETE CASCADE,
    version              int NOT NULL DEFAULT 1,
    content_hash         text NOT NULL,
    token_count          int NOT NULL,
    ips_json             jsonb NOT NULL,
    ips_markdown         text NOT NULL,
    updated_at           timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS clinical.kg_nodes (
    patient_id           varchar(36) NOT NULL REFERENCES clinical.patients(id) ON DELETE CASCADE,
    node_id              text NOT NULL,
    node_type            text NOT NULL,
    label                text NOT NULL,
    fhir_ref             text,
    event_start          date,
    event_end            date,
    properties           jsonb NOT NULL DEFAULT '{}'::jsonb,
    PRIMARY KEY (patient_id, node_id)
);

CREATE TABLE IF NOT EXISTS clinical.kg_edges (
    edge_id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    patient_id           varchar(36) NOT NULL REFERENCES clinical.patients(id) ON DELETE CASCADE,
    source_node_id       text NOT NULL,
    target_node_id       text NOT NULL,
    relation             text NOT NULL,
    event_time           date,
    is_hypothesis        boolean NOT NULL DEFAULT false,
    source_ref_id        text,
    properties           jsonb NOT NULL DEFAULT '{}'::jsonb,
    FOREIGN KEY (patient_id, source_node_id) REFERENCES clinical.kg_nodes(patient_id, node_id) ON DELETE CASCADE,
    FOREIGN KEY (patient_id, target_node_id) REFERENCES clinical.kg_nodes(patient_id, node_id) ON DELETE CASCADE
);

-- 4. Unified RLS Policies bound to clinical.patients visibility (clinical.viewer() + clinical.family_ids())
DO $$
DECLARE tbl text;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['patient_chunks', 'ips_snapshots', 'kg_nodes', 'kg_edges'] LOOP
        EXECUTE format('ALTER TABLE clinical.%I ENABLE ROW LEVEL SECURITY', tbl);
        EXECUTE format('ALTER TABLE clinical.%I FORCE ROW LEVEL SECURITY', tbl);
        EXECUTE format('DROP POLICY IF EXISTS scoped ON clinical.%I', tbl);
        EXECUTE format(
            'CREATE POLICY scoped ON clinical.%I USING (patient_id IN (SELECT id FROM clinical.patients)) WITH CHECK (patient_id IN (SELECT id FROM clinical.patients))',
            tbl
        );
    END LOOP;
END $$;

-- 5. Fix GAP-03: Auto-invalidate stale chunks/IPS AND enqueue reindex outbox task when clinical.records updates!
CREATE TABLE IF NOT EXISTS clinical.memory_reindex_queue (
    patient_id           varchar(36) PRIMARY KEY REFERENCES clinical.patients(id) ON DELETE CASCADE,
    reason               text NOT NULL,
    enqueued_at          timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION clinical.enqueue_memory_refresh() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    DELETE FROM clinical.patient_chunks WHERE patient_id = NEW.patient_id AND source_id = NEW.source_id;
    INSERT INTO clinical.memory_reindex_queue (patient_id, reason, enqueued_at)
    VALUES (NEW.patient_id, 'record_updated:' || NEW.source_id, now())
    ON CONFLICT (patient_id) DO UPDATE SET reason = EXCLUDED.reason, enqueued_at = now();
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS refresh_ai_memory_on_record_change ON clinical.records;
CREATE TRIGGER refresh_ai_memory_on_record_change
    AFTER INSERT OR UPDATE ON clinical.records
    FOR EACH ROW EXECUTE FUNCTION clinical.enqueue_memory_refresh();
