"""P16-10: Automated Encrypted Backup & Disaster-Recovery Restore Utility."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from medai.p14_security.crypto_audit import EncryptedBlob, EnvelopeEncryptor


def create_encrypted_backup(source_dir: Path, output_file: Path, key: bytes) -> dict[str, str | int]:
    """Bundle JSON artifacts from source_dir into a single Fernet-encrypted, SHA-256 verified backup."""
    enc = EnvelopeEncryptor(key=key, key_id="prod-backup-key")
    archive: dict[str, str] = {}
    for p in sorted(source_dir.rglob("*.json")):
        if p.name == "questions.json":
            continue  # Never mix evaluation answer keys into clinical runtime backups
        rel = p.relative_to(source_dir).as_posix()
        archive[rel] = p.read_text(encoding="utf-8")

    payload = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_count": len(archive),
        "files": archive,
    }
    blob = enc.encrypt_bytes(json.dumps(payload, sort_keys=True).encode("utf-8"))
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(blob.model_dump_json(indent=2), encoding="utf-8")
    return {"output_file": str(output_file), "file_count": len(archive), "sha256": blob.plaintext_sha256}


def restore_encrypted_backup(backup_file: Path, restore_dir: Path, key: bytes) -> dict[str, str | int]:
    """Decrypt, verify SHA-256 integrity, and restore backup into a clean target directory."""
    enc = EnvelopeEncryptor(key=key, key_id="prod-backup-key")
    blob = EncryptedBlob.model_validate_json(backup_file.read_text(encoding="utf-8"))
    plaintext = enc.decrypt_bytes(blob)
    payload = json.loads(plaintext.decode("utf-8"))

    restore_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = payload["files"]
    for rel, content in files.items():
        target = (restore_dir / rel).resolve()
        if not str(target).startswith(str(restore_dir.resolve())):
            raise ValueError(f"Blocked unsafe path traversal in backup archive: {rel}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    return {"restore_dir": str(restore_dir), "restored_files": len(files), "sha256": blob.plaintext_sha256}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MedAI Encrypted Backup & Restore CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("backup")
    b.add_argument("--source", type=Path, required=True)
    b.add_argument("--out", type=Path, required=True)
    b.add_argument("--key-file", type=Path, required=True)

    r = sub.add_parser("restore")
    r.add_argument("--backup", type=Path, required=True)
    r.add_argument("--target", type=Path, required=True)
    r.add_argument("--key-file", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.cmd == "backup":
        if not args.key_file.exists():
            args.key_file.write_bytes(EnvelopeEncryptor().key_bytes)
        key = args.key_file.read_bytes().strip()
        print(json.dumps(create_encrypted_backup(args.source, args.out, key), indent=2))
    else:
        key = args.key_file.read_bytes().strip()
        print(json.dumps(restore_encrypted_backup(args.backup, args.target, key), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
