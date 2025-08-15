"""Only opaque IDs enter Redis. Run the relay independently of Celery."""

import json
import os
import time
from functools import lru_cache
from pathlib import Path
from uuid import UUID, uuid4

from celery import Celery
from sqlalchemy import text

from .db import database
from .documents import vault
from .extract import extract, extract_with_llm_fallback
from .records import query


def _configured_llm_gateway():
    mode = os.getenv("MEDAI_LLM_FALLBACK", "off").strip().lower()
    if mode == "ollama":
        from medai.p06_llm.gateway import OllamaModelGateway

        return OllamaModelGateway(
            base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
            model_id=os.getenv("OLLAMA_MODEL", "medgemma-4b-it:q4_0"),
        )
    return None
from .runtime import validate_runtime

validate_runtime("worker")

app = Celery("medai", broker=os.getenv("MEDAI_REDIS", "redis://127.0.0.1:16380/4"))
app.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_queue="medai-ingest",
    broker_connection_retry_on_startup=True,
)


@lru_cache
def engine():
    return database(os.environ["MEDAI_WORKER_URL"])


def dispatch(db):
    with db.begin() as c:
        items = query(
            c,
            "SELECT id,task FROM clinical.outbox WHERE due<=now() AND (lease_until IS NULL OR lease_until<=now()) ORDER BY due LIMIT 20 FOR UPDATE SKIP LOCKED",
        ).all()
        for jid, task in items:
            process.delay(str(jid), task)
            query(
                c,
                "UPDATE clinical.outbox SET due=now()+interval '5 minutes' WHERE id=:id AND task=:t",
                id=jid,
                t=task,
            )
        return len(items)


@app.task
def process(jid, task):
    run(engine(), UUID(jid), task)


def _allowed(c, row):
    return not row["revoked"] and (
        row["patient_id"] == row["uploader"]
        or c.scalar(
            text("""SELECT EXISTS(SELECT 1 FROM clinical.accounts a JOIN clinical.profile_grants g
            ON g.account_id=a.id WHERE a.principal=:u AND g.patient_id=:p AND g.revoked_at IS NULL)"""),
            {"u": row["uploader"], "p": row["patient_id"]},
        )
    )


def _locked_job(c, args):
    return (
        query(
            c,
            """SELECT d.*, o.lease_id, o.lease_until>clock_timestamp() AS leased
        FROM clinical.documents d JOIN clinical.outbox o USING(id)
        WHERE d.id=:id AND o.task=:t FOR UPDATE OF d,o""",
            **args,
        )
        .mappings()
        .first()
    )


def run(db, jid, task):
    args = {"id": jid, "t": task}
    if task == "extract":
        lease = uuid4()
        with db.begin() as c:
            row = _locked_job(c, args)
            if not row or row["leased"]:
                return
            if not _allowed(c, row) or row["state"] != "queued":
                if not _allowed(c, row):
                    query(c, "UPDATE clinical.documents SET revoked=true WHERE id=:id", id=jid)
                query(c, "DELETE FROM clinical.outbox WHERE id=:id AND task=:t", **args)
                return
            query(
                c,
                """UPDATE clinical.outbox SET lease_id=:lease,
                lease_until=clock_timestamp()+interval '5 minutes' WHERE id=:id AND task=:t""",
                lease=lease,
                **args,
            )
        # Vault IO and OCR run without an open transaction or an exclusive document lock.
        failure = None
        try:
            data = vault(row["checksum"], row["patient_id"])
            gw = _configured_llm_gateway()
            candidates = (
                extract_with_llm_fallback(data, row["media"], patient_id=row["patient_id"], gateway=gw)
                if gw is not None
                else extract(data, row["media"], patient_id=row["patient_id"])
            )
        except Exception as exc:  # noqa: BLE001 - record parser failures by type and retry safely
            failure = exc

    with db.begin() as c:
        current = _locked_job(c, args)
        if not current:
            return
        if task == "extract" and (current["lease_id"] != lease or not current["leased"]):
            return
        if not _allowed(c, current):
            query(c, "UPDATE clinical.documents SET revoked=true WHERE id=:id", id=jid)
        elif task == "extract":
            if current["state"] != "queued" or current["revision"] != row["revision"]:
                return
            if failure is not None:
                attempts = current["attempts"] + 1
                failed = attempts >= 3 or isinstance(failure, ValueError)
                query(
                    c,
                    """UPDATE clinical.documents SET attempts=:n,failure=:err,
                    state=:s WHERE id=:id""",
                    id=jid,
                    n=attempts,
                    err=type(failure).__name__,
                    s="failed" if failed else "queued",
                )
                if not failed:
                    query(
                        c,
                        """UPDATE clinical.outbox SET lease_id=NULL, lease_until=NULL,
                        due=now()+make_interval(secs=>:seconds) WHERE id=:id AND task=:t""",
                        **args,
                        seconds=10**attempts,
                    )
                    return
            else:
                query(
                    c,
                    """UPDATE clinical.documents SET state='review',revision=revision+1,
                    candidates=cast(:j as jsonb),failure=NULL WHERE id=:id""",
                    j=json.dumps(candidates),
                    id=jid,
                )
        elif task == "index" and current["state"] == "accepted":
            query(
                c,
                """INSERT INTO clinical.search_evidence
              SELECT patient_id,source_id,to_tsvector('simple',payload::text) FROM clinical.records
              WHERE patient_id=:p AND evidence->>'job'=:job AND NOT removed
              ON CONFLICT(patient_id,source_id) DO UPDATE SET content=excluded.content""",
                p=current["patient_id"],
                job=str(jid),
            )
        query(c, "DELETE FROM clinical.outbox WHERE id=:id AND task=:t", **args)


if __name__ == "__main__":
    from redis import Redis

    broker = Redis.from_url(os.environ["MEDAI_REDIS"], socket_connect_timeout=2, socket_timeout=2)
    while True:
        dispatch(engine())
        broker.set("medai:relay:alive", "1", ex=30)
        Path("/tmp/medai-relay-heartbeat" if os.name != "nt" else ".local/relay-heartbeat").touch()
        time.sleep(2)
