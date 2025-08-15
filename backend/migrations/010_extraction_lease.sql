ALTER TABLE clinical.outbox ADD COLUMN lease_id uuid, ADD COLUMN lease_until timestamptz;
ALTER TABLE clinical.outbox ADD CONSTRAINT lease_pair CHECK ((lease_id IS NULL) = (lease_until IS NULL));
