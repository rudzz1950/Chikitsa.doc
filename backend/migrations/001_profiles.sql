-- Separate namespace from the public pgvector / HAPI bootstrap tables.
CREATE TABLE clinical.patients (
 id varchar(36) PRIMARY KEY, name varchar(100) NOT NULL,
 email varchar(254), phone varchar(16)
);
CREATE TABLE clinical.sessions (
 digest varchar(64) PRIMARY KEY, patient_id varchar(36) NOT NULL REFERENCES clinical.patients,
 expires bigint NOT NULL
);
CREATE INDEX sessions_patient ON clinical.sessions(patient_id);
CREATE TABLE clinical.demo_dependents (
 patient_id varchar(36) PRIMARY KEY REFERENCES clinical.patients,
 owner_id varchar(36) NOT NULL REFERENCES clinical.patients,
 CHECK (patient_id <> owner_id)
);
CREATE INDEX dependents_owner ON clinical.demo_dependents(owner_id);
CREATE FUNCTION clinical.viewer() RETURNS varchar
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog AS $$
 SELECT patient_id FROM clinical.sessions WHERE digest=current_setting('app.session_hash',true)
 AND expires > extract(epoch FROM statement_timestamp())
$$;
REVOKE ALL ON FUNCTION clinical.viewer() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION clinical.viewer() TO medai_api;
ALTER TABLE clinical.patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinical.sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinical.demo_dependents ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_session ON clinical.sessions FOR SELECT
 USING (patient_id=(SELECT clinical.viewer()) AND digest=current_setting('app.session_hash',true));
CREATE POLICY own_family ON clinical.demo_dependents FOR SELECT
 USING (owner_id=(SELECT clinical.viewer()));
CREATE POLICY visible_profiles ON clinical.patients FOR SELECT USING (
 id=(SELECT clinical.viewer()) OR id IN (SELECT patient_id FROM clinical.demo_dependents)
);
GRANT SELECT ON clinical.patients, clinical.sessions, clinical.demo_dependents TO medai_api;
-- Grant creation of fresh IDs only. No caller-supplied patient ID or existing profile linking.
CREATE FUNCTION clinical.new_profile(n varchar, e varchar, p varchar, token_hash varchar)
RETURNS varchar LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE pid varchar := gen_random_uuid()::text;
BEGIN
 INSERT INTO clinical.patients(id,name,email,phone) VALUES (pid,n,e,p);
 IF token_hash IS NULL THEN
   INSERT INTO clinical.demo_dependents(patient_id,owner_id) VALUES(pid,clinical.viewer());
 ELSE
   INSERT INTO clinical.sessions(digest,patient_id,expires)
   VALUES(token_hash,pid,floor(extract(epoch FROM statement_timestamp()))+3600);
 END IF;
 RETURN pid;
END $$;
REVOKE ALL ON FUNCTION clinical.new_profile(varchar,varchar,varchar,varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION clinical.new_profile(varchar,varchar,varchar,varchar) TO medai_api;
