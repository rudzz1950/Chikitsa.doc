CREATE TABLE clinical.consultations (
 grant_id text PRIMARY KEY, patient_id varchar(36) NOT NULL REFERENCES clinical.patients,
 grantee_id varchar(36) NOT NULL REFERENCES clinical.patients,
 purpose text NOT NULL, expires_at timestamptz NOT NULL, revoked_at timestamptz,
 authority_id uuid NOT NULL REFERENCES clinical.authority,
 CHECK (patient_id<>grantee_id)
);
CREATE INDEX consult_owner ON clinical.consultations(patient_id);
CREATE INDEX consult_recipient ON clinical.consultations(grantee_id);
CREATE INDEX consult_proof ON clinical.consultations(authority_id);

CREATE FUNCTION clinical.consult_action(g text,recipient varchar,reason text,until_time timestamptz)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE principal varchar := clinical.viewer(); proof uuid; action text;
BEGIN
 IF principal IS NULL THEN RETURN false; END IF;
 IF recipient IS NULL THEN
  UPDATE clinical.consultations SET revoked_at=now() WHERE grant_id=g AND patient_id=principal AND revoked_at IS NULL;
  IF NOT FOUND THEN RETURN false; END IF;
  action:='consult-revoked';
 ELSE
  SELECT id INTO proof FROM clinical.authority WHERE kind='doctor' AND state='approved' AND requester=recipient LIMIT 1;
  IF proof IS NULL OR recipient=principal OR until_time<=now() OR until_time>now()+interval '24 hours' THEN RETURN false; END IF;
  INSERT INTO clinical.consultations VALUES(g,principal,recipient,reason,until_time,NULL,proof);
  action:='consult-issued';
 END IF;
 INSERT INTO clinical.decisions(patient_id,event,detail)
 SELECT principal,action,jsonb_build_object('grant_id',g,'doctor',grantee_id,'purpose',purpose,'expires_at',expires_at,'scope','timeline:read')
 FROM clinical.consultations WHERE grant_id=g;
 RETURN true;
END $$;

CREATE FUNCTION clinical.consult_read(g text) RETURNS jsonb
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT (SELECT coalesce(jsonb_agg(jsonb_build_object('date',event_day,'kind',kind,'source',source_id,
   'payload',payload) ORDER BY event_day,source_id),'[]'::jsonb)
   FROM clinical.records r WHERE r.patient_id=c.patient_id AND NOT removed AND event_day IS NOT NULL)
 FROM clinical.consultations c JOIN clinical.authority a ON a.id=c.authority_id
 WHERE c.grant_id=g AND c.grantee_id=clinical.viewer() AND c.revoked_at IS NULL
 AND c.expires_at>statement_timestamp() AND a.state='approved' AND a.kind='doctor'
$$;
REVOKE ALL ON FUNCTION clinical.consult_read(text),clinical.consult_action(text,varchar,text,timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION clinical.consult_read(text),clinical.consult_action(text,varchar,text,timestamptz) TO medai_api;
