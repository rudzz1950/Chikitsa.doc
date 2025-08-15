CREATE FUNCTION clinical.reindex_document_edit() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    INSERT INTO clinical.outbox(id, task)
    SELECT d.id, 'index' FROM clinical.documents d
    WHERE d.patient_id = NEW.patient_id AND d.id::text = NEW.evidence->>'job'
      AND NOT d.revoked AND d.state = 'accepted'
    ON CONFLICT (id, task) DO UPDATE SET due = now();
    RETURN NEW;
END $$;
CREATE TRIGGER reindex_document_edit AFTER UPDATE OF payload,event_day ON clinical.records
FOR EACH ROW WHEN (NOT NEW.removed AND NEW.evidence ? 'job')
EXECUTE FUNCTION clinical.reindex_document_edit();
