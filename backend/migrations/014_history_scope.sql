-- A removed manual fact remains auditable only by its owner. Unlinked imports stay hidden.
ALTER POLICY history ON clinical.versions USING (
    EXISTS (
        SELECT 1 FROM clinical.records r
        WHERE r.patient_id=versions.patient_id AND r.source_id=versions.source_id
        AND (NOT r.removed OR (r.patient_id=(SELECT clinical.viewer()) AND r.source_id LIKE 'manual-%'))
    )
);
