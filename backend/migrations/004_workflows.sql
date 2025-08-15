ALTER TABLE clinical.records ADD COLUMN revision int NOT NULL DEFAULT 1,
 ADD COLUMN recorded_at timestamptz NOT NULL DEFAULT now(), ADD COLUMN removed boolean NOT NULL DEFAULT false,
 ADD COLUMN evidence jsonb NOT NULL DEFAULT '{}', ADD COLUMN editor varchar(36);
CREATE TABLE clinical.versions (LIKE clinical.records INCLUDING DEFAULTS,
 PRIMARY KEY(patient_id,source_id,revision));
CREATE FUNCTION clinical.audit_record() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='UPDATE' THEN
   INSERT INTO clinical.versions SELECT OLD.*;
   NEW.revision:=OLD.revision+1;
 END IF;
 NEW.editor:=clinical.viewer();
 NEW.recorded_at:=clock_timestamp();
 RETURN NEW;
END $$;
CREATE TRIGGER version_record BEFORE INSERT OR UPDATE ON clinical.records FOR EACH ROW EXECUTE FUNCTION clinical.audit_record();
ALTER TABLE clinical.versions ENABLE ROW LEVEL SECURITY;
CREATE POLICY history ON clinical.versions FOR SELECT USING (patient_id IN (SELECT id FROM clinical.patients));
GRANT SELECT ON clinical.versions TO medai_api;
CREATE POLICY add_record ON clinical.records FOR INSERT WITH CHECK(patient_id IN (SELECT id FROM clinical.patients));
CREATE POLICY edit_record ON clinical.records FOR UPDATE USING(patient_id IN (SELECT id FROM clinical.patients));
GRANT INSERT(patient_id,source_id,kind,event_day,payload,evidence),UPDATE(event_day,payload,evidence,removed)
 ON clinical.records TO medai_api;

CREATE TABLE clinical.demographics(patient_id varchar(36) PRIMARY KEY REFERENCES clinical.patients,
 details jsonb NOT NULL, changed_at timestamptz DEFAULT now());
CREATE TABLE clinical.review_sources(patient_id varchar(36) REFERENCES clinical.patients, issuer text, local_id text,
 original jsonb NOT NULL, score jsonb NOT NULL, decision text DEFAULT 'quarantined', revision int DEFAULT 1,
 PRIMARY KEY(patient_id,issuer,local_id));
CREATE TABLE clinical.decisions(patient_id varchar(36) REFERENCES clinical.patients,
 actor varchar(36) NOT NULL DEFAULT clinical.viewer(), stamp timestamptz DEFAULT clock_timestamp(),
 event text NOT NULL, detail jsonb NOT NULL);
CREATE INDEX decision_patient ON clinical.decisions(patient_id,stamp);
CREATE TABLE clinical.documents (
 id uuid PRIMARY KEY, patient_id varchar(36) NOT NULL REFERENCES clinical.patients,
 uploader varchar(36) NOT NULL DEFAULT clinical.viewer(), checksum text NOT NULL, media text NOT NULL,
 consent_at timestamptz NOT NULL DEFAULT now(), state text NOT NULL DEFAULT 'queued',
 attempts int NOT NULL DEFAULT 0, due timestamptz DEFAULT now(), revision int NOT NULL DEFAULT 1,
 candidates jsonb, decisions jsonb, failure text, revoked boolean DEFAULT false,
 UNIQUE(patient_id,checksum));
CREATE TABLE clinical.outbox(id uuid REFERENCES clinical.documents, task text, due timestamptz DEFAULT now(),
 PRIMARY KEY(id,task));
CREATE INDEX outbox_due ON clinical.outbox(due);
CREATE TABLE clinical.search_evidence(patient_id varchar(36),source_id text, content tsvector,
 PRIMARY KEY(patient_id,source_id), FOREIGN KEY(patient_id,source_id) REFERENCES clinical.records);
CREATE INDEX evidence_search ON clinical.search_evidence USING gin(content);
DO $$
DECLARE t text;
BEGIN
FOREACH t IN ARRAY ARRAY['demographics','review_sources','decisions','documents','search_evidence'] LOOP
 EXECUTE format('ALTER TABLE clinical.%I ENABLE ROW LEVEL SECURITY',t);
 EXECUTE format('CREATE POLICY scoped ON clinical.%I USING(patient_id IN (SELECT id FROM clinical.patients)) WITH CHECK(patient_id IN (SELECT id FROM clinical.patients))',t);
END LOOP;
END $$;
GRANT SELECT,INSERT,UPDATE ON clinical.demographics,clinical.review_sources TO medai_api;
GRANT SELECT,INSERT(event,detail,patient_id) ON clinical.decisions TO medai_api;
GRANT SELECT,INSERT(id,patient_id,checksum,media),UPDATE(state,revision,decisions,revoked) ON clinical.documents TO medai_api;
CREATE FUNCTION clinical.queue_job() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 IF NEW.state IN ('queued','accepted') THEN
  INSERT INTO clinical.outbox VALUES(NEW.id,CASE WHEN NEW.state='queued' THEN 'extract' ELSE 'index' END,now())
   ON CONFLICT(id,task) DO UPDATE SET due=now();
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER outbox_write AFTER INSERT OR UPDATE OF state ON clinical.documents FOR EACH ROW EXECUTE FUNCTION clinical.queue_job();
CREATE FUNCTION clinical.drop_cache() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 DELETE FROM clinical.search_evidence WHERE patient_id=NEW.patient_id AND source_id=NEW.source_id;
 RETURN NEW;
END $$;
CREATE TRIGGER invalidate_record AFTER UPDATE ON clinical.records FOR EACH ROW EXECUTE FUNCTION clinical.drop_cache();
