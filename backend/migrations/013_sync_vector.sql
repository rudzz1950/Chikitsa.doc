-- Keep the searchable native column aligned with the portable embedding array.
-- Older local database installations without pgvector retain the array path.
DO $migration$
DECLARE extension_schema text;
BEGIN
    SELECT n.nspname INTO extension_schema FROM pg_extension e
    JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='vector';
    IF extension_schema IS NULL THEN RETURN; END IF;
    EXECUTE format('ALTER TABLE clinical.patient_chunks ADD COLUMN IF NOT EXISTS embedding %I.vector(768)', extension_schema);
    EXECUTE format($definition$
        CREATE FUNCTION clinical.sync_patient_vector() RETURNS trigger
        LANGUAGE plpgsql SET search_path=pg_catalog AS $body$
        BEGIN
            NEW.embedding := CASE WHEN cardinality(NEW.embedding_arr) = 768
                THEN NEW.embedding_arr::%I.vector(768) ELSE NULL END;
            RETURN NEW;
        END $body$
    $definition$, extension_schema);
    CREATE TRIGGER sync_patient_vector BEFORE INSERT OR UPDATE OF embedding_arr,embedding_model_id
        ON clinical.patient_chunks FOR EACH ROW EXECUTE FUNCTION clinical.sync_patient_vector();
    UPDATE clinical.patient_chunks SET embedding_arr=embedding_arr WHERE embedding_arr IS NOT NULL;
END $migration$;
