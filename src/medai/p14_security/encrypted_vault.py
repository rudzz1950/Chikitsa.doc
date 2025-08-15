"""P17-10: Encrypted Private Document Vault (Fernet AES + SHA-256 integrity verification at rest)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from medai.p14_security.crypto_audit import EncryptedBlob, EnvelopeEncryptor


class EncryptedFileVault:
    """Stores raw uploaded clinical documents encrypted at rest (never plaintext on disk)."""

    def __init__(self, root_dir: Path, encryptor: EnvelopeEncryptor | None = None) -> None:
        self.root_dir = root_dir
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.encryptor = encryptor or EnvelopeEncryptor(key_id="vault-at-rest-v1")

    def _object_path(self, patient_id: str, doc_id: str) -> Path:
        opaque_name = hashlib.sha256(f"{patient_id}:{doc_id}".encode()).hexdigest()
        return self.root_dir / f"{opaque_name}.enc.json"

    def put_document(self, patient_id: str, doc_id: str, raw_bytes: bytes) -> str:
        blob = self.encryptor.encrypt_bytes(raw_bytes)
        path = self._object_path(patient_id, doc_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(blob.model_dump_json(), encoding="utf-8")
        tmp.replace(path)
        return blob.plaintext_sha256

    def get_document(self, patient_id: str, doc_id: str) -> bytes:
        path = self._object_path(patient_id, doc_id)
        if not path.exists():
            raise FileNotFoundError(f"Encrypted document not found: {doc_id}")
        blob = EncryptedBlob.model_validate_json(path.read_text(encoding="utf-8"))
        return self.encryptor.decrypt_bytes(blob)

    def delete_document(self, patient_id: str, doc_id: str) -> bool:
        path = self._object_path(patient_id, doc_id)
        if path.exists():
            path.unlink()
            return True
        return False
