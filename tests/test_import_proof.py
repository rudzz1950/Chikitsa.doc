import base64
import json
import time
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_workflows import user  # noqa: F401

from backend.authority import Import
from backend.import_proof import canonical_import


def test_issuer_delivery_replay_and_content_binding(user, monkeypatch):  # noqa: F811
    client, _, path = user
    pid = path.rsplit("/", 1)[1]
    issuer = "fixture.lab"
    private = Ed25519PrivateKey.generate()
    public = base64.b64encode(private.public_key().public_bytes_raw()).decode()
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MEDAI_ISSUER_PUBLIC_KEYS", json.dumps({issuer: public}))
    grant = {"issuer": issuer, "category": "lab"}
    assert client.post("/v1/imports/consent", json=dict(grant, active=True)).status_code == 200

    def signed(timestamp, target=pid):
        batch = Import(
            **grant,
            issued_at=timestamp,
            nonce=uuid4(),
            resources=[
                {
                    "resourceType": "Observation",
                    "id": "sample-1",
                    "subject": {"reference": "Patient/" + pid},
                    "effectiveDateTime": "2025-02-03",
                    "valueString": "Synthetic result",
                }
            ],
        )
        sig = private.sign(canonical_import(target, batch))
        return dict(batch.model_dump(mode="json"), signature=base64.b64encode(sig).decode())

    now = int(time.time())
    body = signed(now)
    assert client.post("/v1/imports", json=dict(body, signature=None)).status_code == 403
    assert client.post("/v1/imports", json=signed(now - 900)).status_code == 403
    assert client.post("/v1/imports", json=signed(now, "different")).status_code == 403
    altered = dict(body, resources=[dict(body["resources"][0], valueString="altered")])
    assert client.post("/v1/imports", json=altered).status_code == 403
    assert client.post("/v1/imports", json=body).status_code == 200
    assert client.post("/v1/imports", json=body).status_code == 409
    assert len(client.get(path + "/timeline").json()) == 1
