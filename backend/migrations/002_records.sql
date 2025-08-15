CREATE TABLE clinical.synthetic_cases (
 case_id text PRIMARY KEY, patient_id varchar(36) UNIQUE NOT NULL REFERENCES clinical.patients,
 checksum text NOT NULL
);
CREATE TABLE clinical.records (
 patient_id varchar(36) NOT NULL REFERENCES clinical.patients,
 source_id text NOT NULL, kind text NOT NULL, event_day date, payload jsonb NOT NULL,
 PRIMARY KEY (patient_id,source_id)
);
CREATE INDEX timeline ON clinical.records(patient_id,event_day DESC,source_id);
ALTER TABLE clinical.records ENABLE ROW LEVEL SECURITY;
CREATE POLICY visible_records ON clinical.records FOR SELECT USING
 (patient_id IN (SELECT id FROM clinical.patients));
GRANT SELECT ON clinical.records TO medai_api;
