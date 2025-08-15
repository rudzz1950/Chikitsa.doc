-- Owner-only identity data. The HTTP role accesses these tables via scoped functions.
CREATE TABLE clinical.accounts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 principal varchar(36) UNIQUE NOT NULL REFERENCES clinical.patients
);
CREATE TABLE clinical.contacts (
 account_id uuid REFERENCES clinical.accounts, channel text CHECK(channel IN ('phone','email')),
 destination text NOT NULL, verified_at timestamptz,
 PRIMARY KEY(account_id,channel)
);
CREATE TABLE clinical.credentials (
 account_id uuid PRIMARY KEY REFERENCES clinical.accounts, key_hash text UNIQUE NOT NULL
);
CREATE TABLE clinical.profile_grants (
 account_id uuid REFERENCES clinical.accounts, patient_id varchar(36) REFERENCES clinical.patients,
 revoked_at timestamptz, PRIMARY KEY(account_id,patient_id)
);
CREATE INDEX grants_patient ON clinical.profile_grants(patient_id);
CREATE TABLE clinical.challenges (
 id uuid PRIMARY KEY, account_id uuid NOT NULL, channel text NOT NULL,
 purpose text NOT NULL CHECK(purpose IN ('verify','login')), proof text NOT NULL,
 created_at timestamptz DEFAULT now() NOT NULL, expires timestamptz NOT NULL,
 attempts int NOT NULL DEFAULT 0, closed boolean NOT NULL DEFAULT false,
 FOREIGN KEY(account_id,channel) REFERENCES clinical.contacts
);
CREATE INDEX challenge_rate ON clinical.challenges(account_id,channel,created_at);
INSERT INTO clinical.accounts(principal)
 SELECT id FROM clinical.patients WHERE id NOT IN (SELECT patient_id FROM clinical.demo_dependents);
INSERT INTO clinical.contacts(account_id,channel,destination)
 SELECT a.id,c.channel,c.dest FROM clinical.accounts a JOIN clinical.patients p ON p.id=a.principal
 CROSS JOIN LATERAL (VALUES ('phone',p.phone),('email',p.email)) c(channel,dest)
 WHERE c.dest IS NOT NULL;
INSERT INTO clinical.profile_grants(account_id,patient_id)
 SELECT a.id,d.patient_id FROM clinical.demo_dependents d JOIN clinical.accounts a ON a.principal=d.owner_id;
UPDATE clinical.patients SET email=NULL,phone=NULL WHERE email IS NOT NULL OR phone IS NOT NULL;

CREATE OR REPLACE FUNCTION clinical.new_profile(n varchar,e varchar,p varchar,token_hash varchar)
RETURNS varchar LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE pid varchar := gen_random_uuid()::text; aid uuid;
BEGIN
 INSERT INTO clinical.patients(id,name) VALUES(pid,n);
 IF token_hash IS NULL THEN
   SELECT id INTO STRICT aid FROM clinical.accounts WHERE principal=clinical.viewer();
   INSERT INTO clinical.profile_grants(account_id,patient_id) VALUES(aid,pid);
 ELSE
   INSERT INTO clinical.accounts(principal) VALUES(pid) RETURNING id INTO aid;
   IF e IS NOT NULL THEN INSERT INTO clinical.contacts VALUES(aid,'email',e,NULL); END IF;
   IF p IS NOT NULL THEN INSERT INTO clinical.contacts VALUES(aid,'phone',p,NULL); END IF;
   INSERT INTO clinical.sessions VALUES(token_hash,pid,floor(extract(epoch FROM statement_timestamp()))+3600);
 END IF;
 RETURN pid;
END $$;

CREATE FUNCTION clinical.family_ids() RETURNS SETOF varchar
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT g.patient_id FROM clinical.profile_grants g JOIN clinical.accounts a ON a.id=g.account_id
 WHERE a.principal=clinical.viewer() AND g.revoked_at IS NULL
$$;
ALTER POLICY visible_profiles ON clinical.patients USING
 (id=(SELECT clinical.viewer()) OR id IN (SELECT clinical.family_ids()));
REVOKE SELECT ON clinical.demo_dependents FROM medai_api;

CREATE FUNCTION clinical.contact_info() RETURNS TABLE(channel text,destination text,verified boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT c.channel,c.destination,c.verified_at IS NOT NULL
 FROM clinical.contacts c JOIN clinical.accounts a ON a.id=c.account_id
 WHERE a.principal=clinical.viewer()
$$;

CREATE FUNCTION clinical.issue_challenge(cid uuid,ch text,scope text,secret text,proof_hash text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE aid uuid; dest text;
BEGIN
 IF scope='verify' THEN
   SELECT id INTO aid FROM clinical.accounts WHERE principal=clinical.viewer();
 ELSIF scope='login' THEN
   SELECT account_id INTO aid FROM clinical.credentials WHERE key_hash=secret;
 END IF;
 SELECT destination INTO dest FROM clinical.contacts
 WHERE account_id=aid AND channel=ch AND (scope='verify' OR verified_at IS NOT NULL) FOR UPDATE;
 IF dest IS NULL THEN RETURN NULL; END IF;
 IF (SELECT count(*) FROM clinical.challenges WHERE account_id=aid AND channel=ch
     AND created_at>clock_timestamp()-interval '10 minutes') >= 5 THEN RETURN NULL; END IF;
 UPDATE clinical.challenges SET closed=true WHERE account_id=aid AND channel=ch
   AND purpose=scope AND NOT closed;
 INSERT INTO clinical.challenges(id,account_id,channel,purpose,proof,expires)
 VALUES(cid,aid,ch,scope,proof_hash,clock_timestamp()+interval '5 minutes');
 RETURN dest;
END $$;

CREATE FUNCTION clinical.redeem(cid uuid,scope text,proof_hash text,new_hash text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE ticket clinical.challenges; pid varchar;
BEGIN
 SELECT * INTO ticket FROM clinical.challenges WHERE id=cid AND purpose=scope FOR UPDATE;
 IF NOT FOUND OR ticket.closed OR ticket.attempts>=5 OR ticket.expires<=clock_timestamp()
 THEN RETURN NULL; END IF;
 SELECT principal INTO pid FROM clinical.accounts WHERE id=ticket.account_id;
 IF scope='verify' AND pid IS DISTINCT FROM clinical.viewer() THEN RETURN NULL; END IF;
 IF ticket.proof<>proof_hash OR proof_hash IS NULL THEN
   UPDATE clinical.challenges SET attempts=attempts+1 WHERE id=cid;
   RETURN NULL;
 END IF;
 UPDATE clinical.challenges SET closed=true WHERE id=cid;
 IF scope='verify' THEN
   UPDATE clinical.contacts SET verified_at=clock_timestamp()
    WHERE account_id=ticket.account_id AND channel=ticket.channel;
   INSERT INTO clinical.credentials VALUES(ticket.account_id,new_hash) ON CONFLICT(account_id) DO NOTHING;
   IF FOUND THEN RETURN 'enrolled'; END IF;
   RETURN 'verified';
 END IF;
 INSERT INTO clinical.sessions VALUES(new_hash,pid,floor(extract(epoch FROM statement_timestamp()))+3600);
 RETURN pid;
END $$;

CREATE FUNCTION clinical.end_session(replacement text) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE pid varchar;
BEGIN
 DELETE FROM clinical.sessions WHERE digest=current_setting('app.session_hash',true)
 AND expires>extract(epoch FROM statement_timestamp()) RETURNING patient_id INTO pid;
 IF NOT FOUND THEN RETURN false; END IF;
 IF replacement IS NOT NULL THEN
   INSERT INTO clinical.sessions VALUES(replacement,pid,floor(extract(epoch FROM statement_timestamp()))+3600);
 END IF;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION clinical.family_ids(),clinical.contact_info(),
 clinical.issue_challenge(uuid,text,text,text,text),clinical.redeem(uuid,text,text,text),
 clinical.end_session(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION clinical.family_ids(),clinical.contact_info(),
 clinical.issue_challenge(uuid,text,text,text,text),clinical.redeem(uuid,text,text,text),
 clinical.end_session(text) TO medai_api;
