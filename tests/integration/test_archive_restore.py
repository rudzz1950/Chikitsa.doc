import hashlib
import os
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import text
from sqlalchemy.engine import make_url

from backend.backup import backup, restore
from backend.db import database, migrate
from backend.documents import vault
from backend.reconcile import reconcile


def test_archive_restore(tmp_path, monkeypatch):
    url = os.getenv("TEST_MEDAI_ADMIN_URL")
    if not url:
        pytest.skip("Dedicated PostgreSQL required")
    admin = database(url)
    monkeypatch.delenv("MEDAI_MINIO", raising=False)
    monkeypatch.setenv("MEDAI_VAULT", str(tmp_path / "in"))
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", key)
    monkeypatch.setenv("MEDAI_VAULT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    created = {}
    try:
        for _ in range(2):
            name = "medai_drill_" + uuid4().hex
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                c.exec_driver_sql("CREATE DATABASE " + name)
            created[name] = database(
                make_url(url).set(database=name).render_as_string(hide_password=False)
            )
        source, target = created.values()
        raw = b"Synthetic original"
        digest = hashlib.sha256(raw).hexdigest()
        with source.begin() as c:
            migrate(c)
            pid = c.scalar(
                text("SELECT clinical.new_profile('Fixture',NULL,'+12025550123',repeat('a',64))")
            )
            c.execute(
                text("""INSERT INTO clinical.documents(id, patient_id, uploader, checksum, media, revoked)
                VALUES (gen_random_uuid(), :p,:p,:s,'application/pdf',true)"""),
                {"p": pid, "s": digest},
            )
            vault(digest, pid, raw)
        path = tmp_path / "snapshot.medai"
        backup(source, path)
        archive = path.read_bytes()
        assert b"Fixture" not in archive and pid.encode() not in archive
        monkeypatch.setenv("MEDAI_VAULT", str(tmp_path / "restored"))
        monkeypatch.setenv("MEDAI_VAULT_ENCRYPTION_KEY", Fernet.generate_key().decode())
        monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", Fernet.generate_key().decode())
        with pytest.raises(InvalidToken):
            restore(target, path)
        monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", key)
        path.write_bytes(b"".join(archive.splitlines(keepends=True)[:-1]))
        with pytest.raises(ValueError, match="Incomplete"):
            restore(target, path)
        path.write_bytes(archive)
        restore(target, path)
        with target.connect() as c:
            assert c.scalar(text("SELECT revoked FROM clinical.documents"))
            assert c.scalar(text("SELECT count(*) FROM clinical.sessions")) == 0
            assert c.scalar(text("SELECT count(*) FROM clinical.patients")) == 1
        assert vault(digest, pid) == raw
        assert reconcile(target) == {"expected": 1, "missing": [], "unclaimed": [], "corrupt": []}
        folder = tmp_path / "restored"
        original = next(folder.iterdir())
        original.write_bytes(b"damaged")
        (folder / "unused").write_bytes(b"orphan")
        report = reconcile(target)
        assert report["corrupt"] == [original.name] and report["unclaimed"] == ["unused"]
        original.unlink()
        assert reconcile(target)["missing"] == [original.name]
        with pytest.raises(ValueError, match="empty"):
            restore(target, path)
    finally:
        for name, engine in created.items():
            engine.dispose()
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                c.exec_driver_sql("DROP DATABASE " + name)
        admin.dispose()
