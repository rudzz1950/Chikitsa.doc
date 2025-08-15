-- Serialize projection publication and invalidation per patient, including the first record.
CREATE OR REPLACE FUNCTION clinical.enqueue_memory_refresh() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.patient_id, 912));
    DELETE FROM clinical.patient_chunks WHERE patient_id = NEW.patient_id AND source_id = NEW.source_id;
    DELETE FROM clinical.kg_nodes WHERE patient_id = NEW.patient_id AND node_id = NEW.source_id;
    INSERT INTO clinical.memory_reindex_queue (patient_id, reason, enqueued_at)
    VALUES (NEW.patient_id, 'record_updated:' || NEW.source_id, clock_timestamp())
    ON CONFLICT (patient_id) DO UPDATE SET reason = EXCLUDED.reason, enqueued_at = EXCLUDED.enqueued_at;
    RETURN NEW;
END $$;
CREATE INDEX IF NOT EXISTS kg_edge_target_idx ON clinical.kg_edges(patient_id,target_node_id);
CREATE INDEX IF NOT EXISTS kg_edge_source_idx ON clinical.kg_edges(patient_id,source_node_id);
-- Rebuild legacy projections once with current evidence metadata.
INSERT INTO clinical.memory_reindex_queue(patient_id, reason)
SELECT patient_id, 'projection_upgrade' FROM clinical.ips_snapshots
ON CONFLICT DO NOTHING;

