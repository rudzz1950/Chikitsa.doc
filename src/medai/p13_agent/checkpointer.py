"""A19 & A21: Encrypted, Patient-Scoped, Retention-Aware Persistent Agent Thread Checkpointer."""

from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from medai.p14_security.crypto_audit import EncryptedBlob, EnvelopeEncryptor


class AgentTurnCheckpoint(BaseModel):
    thread_id: str
    patient_id: str
    turn_index: int
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    query: str
    intent: str
    cited_ids: list[str] = Field(default_factory=list)
    doctor_brief: str
    verification_passed: bool


class PersistentThreadStore:
    """Encrypted, per-patient sharded checkpointer with concurrent append lock, retention & erasure (A19/A21)."""

    def __init__(
        self,
        storage_path: Path,
        *,
        encryptor: EnvelopeEncryptor | None = None,
        retention_days: int = 30,
    ) -> None:
        # Support passing either a directory or a file path (derive shard directory from it)
        self.base_dir = storage_path.with_suffix("") if storage_path.suffix else storage_path
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._encryptor = encryptor or EnvelopeEncryptor(key_id="agent-checkpoint-ephemeral")
        self.retention_days = retention_days
        self._lock = threading.RLock()

    def _patient_dir(self, patient_id: str) -> Path:
        p_hash = hashlib.sha256(f"patient:{patient_id}".encode()).hexdigest()[:24]
        return self.base_dir / p_hash

    def _thread_file(self, patient_id: str, thread_id: str) -> Path:
        t_hash = hashlib.sha256(f"{patient_id}:{thread_id}".encode()).hexdigest()[:24]
        return self._patient_dir(patient_id) / f"{t_hash}.enc.jsonl"

    def save_turn(self, turn: AgentTurnCheckpoint) -> None:
        blob = self._encryptor.encrypt_bytes(turn.model_dump_json().encode("utf-8"))
        line = blob.model_dump_json() + "\n"
        with self._lock:
            t_file = self._thread_file(turn.patient_id, turn.thread_id)
            t_file.parent.mkdir(parents=True, exist_ok=True)
            with t_file.open("a", encoding="utf-8") as fh:
                fh.write(line)

    def load_thread(self, thread_id: str, patient_id: str) -> list[AgentTurnCheckpoint]:
        """Load strictly patient-scoped, non-expired thread history without scanning other patients."""
        cutoff = datetime.now(timezone.utc) - timedelta(days=self.retention_days)
        with self._lock:
            t_file = self._thread_file(patient_id, thread_id)
            if not t_file.exists():
                return []
            turns: list[AgentTurnCheckpoint] = []
            for line in t_file.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                blob = EncryptedBlob.model_validate_json(line)
                raw = self._encryptor.decrypt_bytes(blob).decode("utf-8")
                item = AgentTurnCheckpoint.model_validate_json(raw)
                if (
                    item.thread_id == thread_id
                    and item.patient_id == patient_id
                    and item.timestamp >= cutoff
                ):
                    turns.append(item)
            return sorted(turns, key=lambda t: t.turn_index)

    def purge_patient(self, patient_id: str) -> int:
        """Immediately erase all persisted agent checkpoints for a patient (erasure / revocation)."""
        removed = 0
        with self._lock:
            p_dir = self._patient_dir(patient_id)
            if not p_dir.exists():
                return 0
            for f in p_dir.glob("*.enc.jsonl"):
                f.unlink(missing_ok=True)
                removed += 1
            try:
                p_dir.rmdir()
            except OSError:
                pass
        return removed
