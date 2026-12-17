-- 016_scoped_roles_and_revocation.sql (A06):
-- Separate owner, dependent_owner, guardian_read, guardian_write, and clinician consultation
-- scopes at PostgreSQL RLS + function level, and enforce live revocation & expiry checks.

ALTER TABLE clinical.profile_grants
    ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'dependent_owner'
        CHECK (role IN ('dependent_owner', 'guardian_read', 'guardian_write')),
    ADD COLUMN IF NOT EXISTS scopes text[] NOT NULL DEFAULT ARRAY[
        'timeline:read', 'records:write', 'documents:read', 'documents:write',
        'brief:read', 'search:read', 'demographics:write'
    ]::text[],
    ADD COLUMN IF NOT EXISTS expires_at timestamptz;

ALTER TABLE clinical.consultations
    ADD COLUMN IF NOT EXISTS scopes text[] NOT NULL DEFAULT ARRAY[
        'timeline:read', 'brief:read'
    ]::text[];

-- Ensure family_ids() honors both revocation and expiry using live clock_timestamp().
CREATE OR REPLACE FUNCTION clinical.family_ids() RETURNS SETOF varchar
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT g.patient_id
    FROM clinical.profile_grants g
    JOIN clinical.accounts a ON a.id = g.account_id
    WHERE a.principal = clinical.viewer()
      AND g.revoked_at IS NULL
      AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
$$;

-- Scope-checked family visibility for separate read/write/document operations.
CREATE OR REPLACE FUNCTION clinical.scoped_family_ids(required_scope text) RETURNS SETOF varchar
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT g.patient_id
    FROM clinical.profile_grants g
    JOIN clinical.accounts a ON a.id = g.account_id
    WHERE a.principal = clinical.viewer()
      AND g.revoked_at IS NULL
      AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
      AND required_scope = ANY(g.scopes)
$$;

-- Volatile live access verification re-evaluated against committed revocations & expiry
-- right before returning downloads, search results, or clinical briefs.
CREATE OR REPLACE FUNCTION clinical.verify_active_access(target_pid varchar, required_scope text)
RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    v_principal varchar;
BEGIN
    SELECT patient_id INTO v_principal
    FROM clinical.sessions
    WHERE digest = current_setting('app.session_hash', true)
      AND expires > extract(epoch FROM clock_timestamp());
    IF v_principal IS NULL THEN
        RETURN false;
    END IF;
    IF v_principal = target_pid THEN
        RETURN true;
    END IF;
    RETURN EXISTS (
        SELECT 1
        FROM clinical.profile_grants g
        JOIN clinical.accounts a ON a.id = g.account_id
        WHERE a.principal = v_principal
          AND g.patient_id = target_pid
          AND g.revoked_at IS NULL
          AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())
          AND required_scope = ANY(g.scopes)
    );
END $$;

-- Separate write/document RLS policies from read-only family visibility.
ALTER POLICY add_record ON clinical.records
    WITH CHECK (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('records:write'))
    );

ALTER POLICY edit_record ON clinical.records
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('records:write'))
    );

DROP POLICY IF EXISTS scoped ON clinical.documents;
CREATE POLICY docs_read ON clinical.documents FOR SELECT TO medai_api
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('documents:read'))
    );
CREATE POLICY docs_insert ON clinical.documents FOR INSERT TO medai_api
    WITH CHECK (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('documents:write'))
    );
CREATE POLICY docs_update ON clinical.documents FOR UPDATE TO medai_api
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('documents:write'))
    );

DROP POLICY IF EXISTS scoped ON clinical.demographics;
CREATE POLICY demo_read ON clinical.demographics FOR SELECT TO medai_api
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('timeline:read'))
    );
CREATE POLICY demo_insert ON clinical.demographics FOR INSERT TO medai_api
    WITH CHECK (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('demographics:write'))
    );
CREATE POLICY demo_update ON clinical.demographics FOR UPDATE TO medai_api
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('demographics:write'))
    );

DROP POLICY IF EXISTS scoped ON clinical.review_sources;
CREATE POLICY sources_read ON clinical.review_sources FOR SELECT TO medai_api
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('timeline:read'))
    );
CREATE POLICY sources_insert ON clinical.review_sources FOR INSERT TO medai_api
    WITH CHECK (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('records:write'))
    );
CREATE POLICY sources_update ON clinical.review_sources FOR UPDATE TO medai_api
    USING (
        patient_id = (SELECT clinical.viewer())
        OR patient_id IN (SELECT clinical.scoped_family_ids('records:write'))
    );

-- Scoped clinician consultation verification & read helpers.
CREATE OR REPLACE FUNCTION clinical.consult_action_scoped(
    g text,
    recipient varchar,
    reason text,
    until_time timestamptz,
    grant_scopes text[]
) RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE
    principal varchar := clinical.viewer();
    proof uuid;
    allowed_scopes text[];
BEGIN
    IF principal IS NULL THEN RETURN false; END IF;
    SELECT ARRAY(
        SELECT DISTINCT s
        FROM unnest(coalesce(grant_scopes, ARRAY['timeline:read']::text[])) AS s
        WHERE s IN ('timeline:read', 'brief:read')
    ) INTO allowed_scopes;
    IF cardinality(allowed_scopes) = 0 THEN RETURN false; END IF;
    SELECT id INTO proof
    FROM clinical.authority
    WHERE kind = 'doctor' AND state = 'approved' AND requester = recipient
    LIMIT 1;
    IF proof IS NULL OR recipient = principal OR until_time <= clock_timestamp()
       OR until_time > clock_timestamp() + interval '24 hours' THEN
        RETURN false;
    END IF;
    INSERT INTO clinical.consultations(grant_id, patient_id, grantee_id, purpose, expires_at, revoked_at, authority_id, scopes)
    VALUES (g, principal, recipient, reason, until_time, NULL, proof, allowed_scopes);
    INSERT INTO clinical.decisions(patient_id, event, detail)
    VALUES (
        principal,
        'consult-issued',
        jsonb_build_object(
            'grant_id', g,
            'doctor', recipient,
            'purpose', reason,
            'expires_at', until_time,
            'scope', array_to_string(allowed_scopes, ',')
        )
    );
    RETURN true;
END $$;

CREATE OR REPLACE FUNCTION clinical.consult_verify(g text, required_scope text) RETURNS varchar
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT c.patient_id
    FROM clinical.consultations c
    JOIN clinical.authority a ON a.id = c.authority_id
    WHERE c.grant_id = g
      AND c.grantee_id = clinical.viewer()
      AND c.revoked_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND a.state = 'approved'
      AND a.kind = 'doctor'
      AND required_scope = ANY(c.scopes)
$$;

-- Return patient name + active clinical records for an active, unexpired consultation grant
-- with the requested scope (never exposes raw documents, credentials, or write access).
CREATE OR REPLACE FUNCTION clinical.consult_bundle(g text, required_scope text) RETURNS jsonb
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT jsonb_build_object(
        'patient_id', c.patient_id,
        'patient_name', p.name,
        'records', (
            SELECT coalesce(jsonb_agg(jsonb_build_object(
                'source_id', r.source_id,
                'kind', r.kind,
                'event_day', r.event_day,
                'payload', r.payload,
                'evidence', r.evidence,
                'revision', r.revision
            ) ORDER BY r.event_day, r.source_id), '[]'::jsonb)
            FROM clinical.records r
            WHERE r.patient_id = c.patient_id AND NOT r.removed
        )
    )
    FROM clinical.consultations c
    JOIN clinical.authority a ON a.id = c.authority_id
    JOIN clinical.patients p ON p.id = c.patient_id
    WHERE c.grant_id = g
      AND c.grantee_id = clinical.viewer()
      AND c.revoked_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND a.state = 'approved'
      AND a.kind = 'doctor'
      AND required_scope = ANY(c.scopes)
$$;

-- Update consult_read to use clock_timestamp() and enforce 'timeline:read' scope.
CREATE OR REPLACE FUNCTION clinical.consult_read(g text) RETURNS jsonb
LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog AS $$
    SELECT (
        SELECT coalesce(jsonb_agg(jsonb_build_object(
            'date', event_day, 'kind', kind, 'source', source_id, 'payload', payload
        ) ORDER BY event_day, source_id), '[]'::jsonb)
        FROM clinical.records r
        WHERE r.patient_id = c.patient_id AND NOT removed AND event_day IS NOT NULL
    )
    FROM clinical.consultations c
    JOIN clinical.authority a ON a.id = c.authority_id
    WHERE c.grant_id = g
      AND c.grantee_id = clinical.viewer()
      AND c.revoked_at IS NULL
      AND c.expires_at > clock_timestamp()
      AND a.state = 'approved'
      AND a.kind = 'doctor'
      AND 'timeline:read' = ANY(c.scopes)
$$;

REVOKE ALL ON FUNCTION
    clinical.scoped_family_ids(text),
    clinical.verify_active_access(varchar, text),
    clinical.consult_action_scoped(text, varchar, text, timestamptz, text[]),
    clinical.consult_verify(text, text),
    clinical.consult_bundle(text, text)
FROM PUBLIC;

GRANT EXECUTE ON FUNCTION
    clinical.scoped_family_ids(text),
    clinical.verify_active_access(varchar, text),
    clinical.consult_action_scoped(text, varchar, text, timestamptz, text[]),
    clinical.consult_verify(text, text),
    clinical.consult_bundle(text, text)
TO medai_api;
