CREATE TABLE clinical.authority (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), requester varchar(36) NOT NULL REFERENCES clinical.patients,
 kind text NOT NULL CHECK(kind IN ('doctor','guardian','abha')), issuer text NOT NULL, external_id text NOT NULL,
 evidence_ref text NOT NULL, state text DEFAULT 'pending', reviewer text, stamp timestamptz DEFAULT now()
);
CREATE INDEX authority_requester ON clinical.authority(requester);
CREATE UNIQUE INDEX unique_verified ON clinical.authority(kind,issuer,external_id)
 WHERE state='approved' AND kind IN ('doctor','abha');
ALTER TABLE clinical.authority ENABLE ROW LEVEL SECURITY;
CREATE POLICY owned_request ON clinical.authority USING(requester=clinical.viewer());
GRANT SELECT,INSERT(requester,kind,issuer,external_id,evidence_ref) ON clinical.authority TO medai_api;
CREATE TABLE clinical.recovery (
 account_id uuid PRIMARY KEY REFERENCES clinical.accounts, proof text UNIQUE NOT NULL
);
CREATE TABLE clinical.replacements (
 account_id uuid REFERENCES clinical.accounts, channel text, dest text NOT NULL, proof text NOT NULL,
 expires timestamptz NOT NULL, PRIMARY KEY(account_id,channel),
 FOREIGN KEY(account_id,channel) REFERENCES clinical.contacts
);
CREATE FUNCTION clinical.manage_secret(op text,secret text,fresh text,ch text,dest text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE aid uuid; pid varchar; prior text; replacement text;
BEGIN
 IF op='recover' THEN
  DELETE FROM clinical.recovery WHERE proof=secret RETURNING account_id INTO aid;
  IF NOT FOUND THEN RETURN NULL; END IF;
  SELECT principal INTO pid FROM clinical.accounts WHERE id=aid;
  UPDATE clinical.credentials SET key_hash=fresh WHERE account_id=aid;
  DELETE FROM clinical.sessions WHERE patient_id=pid;
  DELETE FROM clinical.replacements WHERE account_id=aid;
  UPDATE clinical.challenges SET closed=true WHERE account_id=aid;
  RETURN 'recovered';
 END IF;
 SELECT a.id INTO aid FROM clinical.accounts a JOIN clinical.credentials k ON a.id=k.account_id
 WHERE a.principal=clinical.viewer() AND k.key_hash=secret FOR UPDATE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF op='backup' THEN
   INSERT INTO clinical.recovery VALUES(aid,fresh) ON CONFLICT(account_id) DO UPDATE SET proof=excluded.proof;
   RETURN 'issued';
 END IF;
 SELECT destination INTO prior FROM clinical.contacts WHERE account_id=aid AND channel=ch AND verified_at IS NOT NULL;
 IF NOT FOUND THEN RETURN NULL; END IF;
 IF op='replace' AND dest<>prior THEN
  INSERT INTO clinical.replacements VALUES(aid,ch,dest,fresh,now()+interval '5 minutes')
    ON CONFLICT(account_id,channel) DO UPDATE SET proof=excluded.proof,dest=excluded.dest,expires=excluded.expires;
  RETURN 'requested';
 ELSIF op='confirm' THEN
  DELETE FROM clinical.replacements WHERE account_id=aid AND channel=ch AND proof=fresh AND expires>now()
    RETURNING clinical.replacements.dest INTO replacement;
  IF NOT FOUND THEN RETURN NULL; END IF;
  UPDATE clinical.contacts SET destination=replacement,verified_at=now() WHERE account_id=aid AND channel=ch;
  UPDATE clinical.challenges SET closed=true WHERE account_id=aid AND channel=ch;
  DELETE FROM clinical.sessions WHERE patient_id=clinical.viewer() AND digest<>current_setting('app.session_hash',true);
  RETURN prior;
 END IF;
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION clinical.manage_secret(text,text,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION clinical.manage_secret(text,text,text,text,text) TO medai_api;

CREATE FUNCTION clinical.withdraw(pid varchar) RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
 UPDATE clinical.profile_grants g SET revoked_at=now() FROM clinical.accounts a
 WHERE a.id=g.account_id AND g.patient_id=pid AND g.revoked_at IS NULL
 AND (a.principal=clinical.viewer() OR pid=clinical.viewer());
 IF NOT FOUND THEN RETURN false; END IF;
 INSERT INTO clinical.decisions(patient_id,event,detail)
 VALUES(clinical.viewer(),'revoked',jsonb_build_object('profile',pid));
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION clinical.withdraw(varchar) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION clinical.withdraw(varchar) TO medai_api;
CREATE TABLE clinical.import_grants(
 patient_id varchar(36) REFERENCES clinical.patients, issuer text, category text CHECK(category IN ('hospital','lab')),
 active boolean NOT NULL, PRIMARY KEY(patient_id,issuer,category));
ALTER TABLE clinical.import_grants ENABLE ROW LEVEL SECURITY;
CREATE POLICY grants_owner ON clinical.import_grants USING(patient_id=clinical.viewer());
GRANT SELECT,INSERT,UPDATE ON clinical.import_grants TO medai_api;
