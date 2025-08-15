-- Source links are reversible. They never grant access to another profile.
CREATE FUNCTION clinical.undo_link() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE t text;
BEGIN
 IF OLD.decision='link' AND NEW.decision='unlink' THEN
  UPDATE clinical.import_grants SET active=false
    WHERE patient_id=OLD.patient_id AND issuer=OLD.issuer;
  UPDATE clinical.records SET removed=true
    WHERE patient_id=OLD.patient_id AND evidence->>'issuer'=OLD.issuer
     AND evidence->>'local_id'=OLD.local_id AND NOT removed;
  -- Invalidate derived projections when the optional pgvector schema is installed.
  FOREACH t IN ARRAY ARRAY['patient_chunks','patient_ips_snapshots','kg_edges','kg_nodes'] LOOP
   IF to_regclass('public.'||t) IS NOT NULL THEN
    EXECUTE format('DELETE FROM public.%I WHERE patient_id=$1',t) USING OLD.patient_id;
   END IF;
  END LOOP;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER identity_unlink AFTER UPDATE OF decision ON clinical.review_sources
 FOR EACH ROW EXECUTE FUNCTION clinical.undo_link();

-- A removed import must not reappear in reads of a previous revision.
ALTER POLICY history ON clinical.versions USING (
 EXISTS (SELECT 1 FROM clinical.records r WHERE r.patient_id=versions.patient_id
 AND r.source_id=versions.source_id AND NOT r.removed));
CREATE FUNCTION clinical.revoke_authority() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF OLD.kind='guardian' AND OLD.state='approved' AND NEW.state='revoked' THEN
    UPDATE clinical.profile_grants g SET revoked_at=now() FROM clinical.accounts a
    WHERE a.id=g.account_id AND a.principal=OLD.requester AND g.patient_id=OLD.external_id;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER authority_change AFTER UPDATE OF state ON clinical.authority
 FOR EACH ROW EXECUTE FUNCTION clinical.revoke_authority();
