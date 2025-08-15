"""Authenticated, bounded-memory backup stream. Each frame binds archive ID and sequence."""

import gzip
import os
from contextlib import contextmanager
from uuid import uuid4

from cryptography.fernet import Fernet


def _cipher():
    return Fernet(os.environ["BACKUP_ENCRYPTION_KEY"].encode("ascii"))


class Writer:
    def __init__(self, file):
        self.file = file
        self.cipher = _cipher()
        self.archive_id = uuid4().bytes
        self.seq = 0

    def write(self, payload):
        header = self.archive_id + self.seq.to_bytes(8, "big")
        self.file.write(self.cipher.encrypt(header + gzip.compress(payload)) + b"\n")
        self.seq += 1


def frames(file):
    cipher = _cipher()
    archive_id = None
    for seq, line in enumerate(file):
        raw = cipher.decrypt(line.strip())
        archive_id = archive_id or raw[:16]
        if raw[:24] != archive_id + seq.to_bytes(8, "big"):
            raise ValueError("Backup sequence mismatch")
        payload = gzip.decompress(raw[24:])
        if not payload:
            if file.read(1):
                raise ValueError("Trailing backup data")
            return
        yield payload
    raise ValueError("Incomplete backup")


@contextmanager
def output(path):
    with path.open("xb") as file:
        stream = Writer(file)
        yield stream
        stream.write(b"")


@contextmanager
def input_stream(path):
    with path.open("rb") as file:
        # Authenticate the entire archive before writing any database rows or objects.
        for _ in frames(file):
            pass
        file.seek(0)
        yield frames(file)
