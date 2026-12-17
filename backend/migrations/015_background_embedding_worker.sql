-- 015_background_embedding_worker.sql (P09-05):
-- Connect versioned background embedding workers (medai_ingest) to clinical.memory_reindex_queue
-- and clinical.patient_chunks (synced to native pgvector via 013_sync_vector.sql).

ALTER TABLE clinical.memory_reindex_queue
    ADD COLUMN IF NOT EXISTS lease_id uuid,
    ADD COLUMN IF NOT EXISTS lease_until timestamptz,
    ADD COLUMN IF NOT EXISTS attempts int NOT NULL DEFAULT 0;

CREATE INDEX IF NOT EXISTS idx_memory_reindex_due
    ON clinical.memory_reindex_queue (enqueued_at)
    WHERE lease_until IS NULL;

-- Any clinical record insert/update/soft-delete resets any active lease so edits arriving
-- mid-reembed always trigger a fresh background pass.
CREATE OR REPLACE FUNCTION clinical.enqueue_memory_refresh() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.patient_id, 912));
    DELETE FROM clinical.patient_chunks WHERE patient_id = NEW.patient_id AND source_id = NEW.source_id;
    DELETE FROM clinical.kg_nodes WHERE patient_id = NEW.patient_id AND node_id = NEW.source_id;
    INSERT INTO clinical.memory_reindex_queue (patient_id, reason, enqueued_at, lease_id, lease_until, attempts)
    VALUES (NEW.patient_id, 'record_updated:' || NEW.source_id, clock_timestamp(), NULL, NULL, 0)
    ON CONFLICT (patient_id) DO UPDATE SET
        reason = EXCLUDED.reason,
        enqueued_at = EXCLUDED.enqueued_at,
        lease_id = NULL,
        lease_until = NULL,
        attempts = 0;
    RETURN NEW;
END $$;

-- Also enqueue memory refresh when demographics change so IPS & contextual headers stay fresh.
CREATE OR REPLACE FUNCTION clinical.enqueue_demographics_refresh() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.patient_id, 912));
    INSERT INTO clinical.memory_reindex_queue (patient_id, reason, enqueued_at, lease_id, lease_until, attempts)
    VALUES (NEW.patient_id, 'demographics_updated', clock_timestamp(), NULL, NULL, 0)
    ON CONFLICT (patient_id) DO UPDATE SET
        reason = EXCLUDED.reason,
        enqueued_at = EXCLUDED.enqueued_at,
        lease_id = NULL,
        lease_until = NULL,
        attempts = 0;
    RETURN NEW;
END $$;

DROP TRIGGER IF EXISTS refresh_ai_memory_on_demographics_change ON clinical.demographics;
CREATE TRIGGER refresh_ai_memory_on_demographics_change
    AFTER INSERT OR UPDATE ON clinical.demographics
    FOR EACH ROW EXECUTE FUNCTION clinical.enqueue_demographics_refresh();

-- Allow the restricted medai_ingest worker role to read active clinical records, demographics,
-- and patient names for background embedding, while keeping credentials/sessions/challenges denied.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'medai_ingest') THEN
        GRANT SELECT(id, name) ON clinical.patients TO medai_ingest;
        GRANT SELECT ON clinical.demographics TO medai_ingest;
        DROP POLICY IF EXISTS work_patients ON clinical.patients;
        CREATE POLICY work_patients ON clinical.patients FOR SELECT TO medai_ingest USING (true);
        DROP POLICY IF EXISTS work_demographics ON clinical.demographics;
        CREATE POLICY work_demographics ON clinical.demographics FOR SELECT TO medai_ingest USING (true);
        ALTER POLICY work_records ON clinical.records TO medai_ingest USING (NOT removed);
    END IF;
END $$;
