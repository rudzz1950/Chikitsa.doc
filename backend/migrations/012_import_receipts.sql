CREATE TABLE clinical.import_receipts (
    patient_id varchar(36) NOT NULL REFERENCES clinical.patients,
    issuer text NOT NULL,
    nonce uuid NOT NULL,
    payload_hash text NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (patient_id, issuer, nonce)
);
ALTER TABLE clinical.import_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE clinical.import_receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY own_receipts ON clinical.import_receipts
    USING (patient_id = (SELECT clinical.viewer()))
    WITH CHECK (patient_id = (SELECT clinical.viewer()));
GRANT SELECT, INSERT ON clinical.import_receipts TO medai_api;
