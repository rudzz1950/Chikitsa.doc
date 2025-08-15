-- Scope cached projections in both the legacy public and optional clinical stores.
CREATE FUNCTION clinical.invalidate_linked_memory() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE t text;
BEGIN
 IF OLD.decision='link' AND NEW.decision='unlink' THEN
  FOREACH t IN ARRAY ARRAY['patient_chunks','ips_snapshots','kg_edges','kg_nodes'] LOOP
   IF to_regclass('clinical.'||t) IS NOT NULL THEN
    EXECUTE format('DELETE FROM clinical.%I WHERE patient_id=$1',t) USING OLD.patient_id;
   END IF;
  END LOOP;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER linked_memory AFTER UPDATE OF decision ON clinical.review_sources
 FOR EACH ROW EXECUTE FUNCTION clinical.invalidate_linked_memory();

-- No credential access, login role or superuser rights are given to the job group.
DO $$
BEGIN
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='medai_ingest') THEN
  CREATE ROLE medai_ingest NOLOGIN;
 END IF;
END $$;
GRANT USAGE ON SCHEMA clinical TO medai_ingest;
GRANT SELECT(id,principal) ON clinical.accounts TO medai_ingest;
GRANT SELECT ON clinical.profile_grants TO medai_ingest;
GRANT SELECT,UPDATE,DELETE ON clinical.outbox TO medai_ingest;
GRANT SELECT,UPDATE(attempts,failure,state,revision,revoked,candidates) ON clinical.documents TO medai_ingest;
GRANT SELECT ON clinical.records TO medai_ingest;
GRANT SELECT,INSERT,UPDATE ON clinical.search_evidence TO medai_ingest;
CREATE POLICY work_documents ON clinical.documents TO medai_ingest USING(true);
CREATE POLICY work_evidence ON clinical.search_evidence TO medai_ingest USING(true);
CREATE POLICY work_records ON clinical.records FOR SELECT TO medai_ingest
 USING (evidence ? 'job' AND NOT removed);
GRANT EXECUTE ON FUNCTION clinical.viewer(),clinical.family_ids() TO medai_ingest;
GRANT SELECT(id) ON clinical.patients TO medai_ingest;

