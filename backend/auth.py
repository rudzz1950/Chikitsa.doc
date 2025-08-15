"""Synthetic-only delivery. No outbox contents are served by the API."""

import hashlib
import json
import os
import secrets
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from .db import bind_session


def digest(value: str):
    return hashlib.sha256(value.encode()).hexdigest()


class Channel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Literal["phone", "email"]


class Login(Channel):
    login_key: str = Field(min_length=32, max_length=128)


class Proof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    challenge_id: UUID
    code: str = Field(min_length=1, max_length=128)


class LoginProof(Proof):
    login_key: str = Field(min_length=32, max_length=128)


def deliver(cid, scope, channel, destination, code):
    directory = Path(os.getenv("MEDAI_MOCK_OUTBOX", ".local/mock-outbox"))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    message = {"channel": channel, "destination": destination, "purpose": scope, "code": code}
    if channel == "email" and scope in ("verify", "login"):
        message["link"] = f"http://127.0.0.1:8000/v1/auth/email#{scope}/{cid}/{code}"
    with (directory / f"{cid}.json").open("x", encoding="utf8") as f:
        json.dump(message, f)


def install(api, engine, authenticated):
    def issue(conn, channel, key=None):
        scope = "login" if key else "verify"
        cid = uuid4()
        code = (
            f"{secrets.randbelow(1000000):06}" if channel == "phone" else secrets.token_urlsafe(32)
        )
        dest = conn.scalar(
            text("SELECT clinical.issue_challenge(:id,:ch,:scope,:key,:proof)"),
            {
                "id": cid,
                "ch": channel,
                "scope": scope,
                "key": digest(key or ""),
                "proof": digest(f"{cid}:{code}:{key or ''}"),
            },
        )
        if dest:
            deliver(cid, scope, channel, dest, code)
        elif scope == "verify":
            raise HTTPException(429, "Channel unavailable or request limit reached")
        return {"challenge_id": str(cid), "expires_in": 300}

    def redeem(conn, body, scope):
        token = secrets.token_urlsafe(32)
        key = body.login_key if scope == "login" else ""
        result = conn.scalar(
            text("SELECT clinical.redeem(:id,:scope,:proof,:new)"),
            {
                "id": body.challenge_id,
                "scope": scope,
                "proof": digest(f"{body.challenge_id}:{body.code}:{key}"),
                "new": digest(token),
            },
        )
        if not result:
            # Return normally so the transaction commits the failed attempt.
            return JSONResponse(
                {"detail": "Invalid or expired challenge"},
                status_code=401,
                headers={"Cache-Control": "no-store"},
            )
        if scope == "verify":
            return {"verified": True, "login_key": token if result == "enrolled" else None}
        return session_response(conn, token)

    def session_response(conn, token):
        bind_session(conn, digest(token))
        expiry = conn.scalar(text("SELECT expires FROM clinical.sessions"))
        return {"access_token": token, "expires_at": expiry}

    @api.post("/v1/contacts/challenges", status_code=202)
    def challenge(body: Channel, owner=authenticated):
        return issue(owner[0], body.channel)

    @api.post("/v1/contacts/verify")
    def verify(body: Proof, owner=authenticated):
        return redeem(owner[0], body, "verify")

    @api.post("/v1/auth/challenges", status_code=202)
    def login_challenge(body: Login, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as conn:
            return issue(conn, body.channel, body.login_key)

    @api.post("/v1/auth/login")
    def login(body: LoginProof, response: Response):
        response.headers["Cache-Control"] = "no-store"
        with engine.begin() as conn:
            return redeem(conn, body, "login")

    @api.post("/v1/auth/refresh")
    def rotate(owner=authenticated):
        token = secrets.token_urlsafe(32)
        conn = owner[0]
        if not conn.scalar(text("SELECT clinical.end_session(:new)"), {"new": digest(token)}):
            raise HTTPException(401, "Session expired")
        return session_response(conn, token)

    @api.post("/v1/auth/logout")
    def logout(owner=authenticated):
        owner[0].execute(text("SELECT clinical.end_session(NULL)"))
        return {"revoked": True}

    @api.get("/v1/auth/email", include_in_schema=False)
    def email():
        return HTMLResponse(
            """<!doctype html><title>Synthetic verification</title>
        <h1>Confirm synthetic email</h1>
        <label><span id="label">Current registration token</span> <input type="password" id="session"></label>
        <button id="submit">Confirm</button><pre id="result"></pre>
        <script>
        const [scope,challenge_id,code]=location.hash.slice(1).split('/');
        history.replaceState(null,'',location.pathname);
        const verify=scope==='verify';
        if(!verify) document.querySelector('#label').textContent='Account login key';
        document.querySelector('#submit').onclick=async()=>{
          const headers={'Content-Type':'application/json'};
          const secret=document.querySelector('#session').value;
          if(verify) headers.Authorization='Bearer '+secret;
          const payload={challenge_id,code};
          if(!verify) payload.login_key=secret;
          const res=await fetch(verify?'/v1/contacts/verify':'/v1/auth/login',
            {method:'POST',headers,body:JSON.stringify(payload)});
          document.querySelector('#result').textContent=JSON.stringify(await res.json(),null,2);
        };
        </script>""",
            headers={
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
            },
        )
