"""Local synthetic services. Run from the project root."""

import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "service", choices=["api", "relay", "worker", "backup", "migrate", "status"]
    )
    service = parser.parse_args().service
    if service == "status":
        for port in (55437, 15432, 16380, 19000, 18080, 8000):
            with socket.socket() as sock:
                sock.settimeout(2)
                print(
                    port,
                    "listening" if sock.connect_ex(("127.0.0.1", port)) == 0 else "unavailable",
                )
        return
    env = os.environ.copy()
    if service in ("backup", "migrate"):
        env["MEDAI_ADMIN_URL"] = Path(".local/admin").read_text().strip()
    else:
        env.pop("MEDAI_ADMIN_URL", None)
    if service != "migrate":
        config = dict(
            s.split("=", 1) for s in Path(".local/stack.env").read_text().splitlines() if "=" in s
        )
        env.update(
            MEDAI_MINIO="127.0.0.1:19000",
            MEDAI_MINIO_USER=config["MINIO_ROOT_USER"],
            MEDAI_MINIO_SECRET=config["MINIO_ROOT_PASSWORD"],
            MEDAI_MINIO_TLS="false",
            MEDAI_REDIS="redis://127.0.0.1:16380/4",
        )
        if service == "api":
            env["MEDAI_API_URL"] = Path(".local/api").read_text().strip()
        elif service in ("worker", "relay"):
            env["MEDAI_WORKER_URL"] = Path(".local/worker").read_text().strip()
    commands = {
        "api": ["uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000"],
        "worker": [
            "celery",
            "-A",
            "backend.worker:app",
            "worker",
            "--pool=solo",
            "--loglevel=WARNING",
        ],
        "relay": ["backend.worker"],
        "backup": ["backend.backup", "daily"],
        "migrate": ["backend.db"],
    }
    subprocess.run([sys.executable, "-m", *commands[service]], env=env, check=True)


if __name__ == "__main__":
    main()
