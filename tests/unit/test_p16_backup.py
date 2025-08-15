"""Unit test verifying Phase 16 encrypted backup & clean-environment restore script."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def test_encrypted_backup_and_clean_restore_roundtrip(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("backup_restore", Path("deploy/scripts/backup_restore.py"))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    src = tmp_path / "src_data"
    src.mkdir()
    (src / "history.json").write_text('{"resourceType": "Bundle", "id": "b1"}', encoding="utf-8")
    (src / "questions.json").write_text('[{"question": "excluded"}]', encoding="utf-8")

    key_file = tmp_path / "backup.key"
    enc_file = tmp_path / "snap.enc.json"
    restored = tmp_path / "restored"

    assert mod.main(["backup", "--source", str(src), "--out", str(enc_file), "--key-file", str(key_file)]) == 0
    assert enc_file.exists()
    # Confirm raw plaintext JSON is encrypted on disk
    assert "Bundle" not in enc_file.read_text(encoding="utf-8")

    assert mod.main(["restore", "--backup", str(enc_file), "--target", str(restored), "--key-file", str(key_file)]) == 0
    assert (restored / "history.json").read_text(encoding="utf-8") == '{"resourceType": "Bundle", "id": "b1"}'
    # Confirm questions.json was excluded from runtime backups
    assert not (restored / "questions.json").exists()
