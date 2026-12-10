"""Read-only public-schema backup using official PostgreSQL client in Docker.
Credentials stay in an ignored, short-lived env file; no secrets in command args/log output.
The backup is local under runtime/cutover, never uploaded or committed.
"""

from __future__ import annotations
import argparse
import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--insert-statements",
        action="store_true",
        help="Use batched INSERT data for poolers that interrupt COPY streams",
    )
    options = parser.parse_args()
    values = dotenv_values(ROOT / ".env")
    url = (
        (values.get("DATABASE_URL") or "")
        .strip()
        .replace("postgresql+psycopg://", "postgresql://", 1)
    )
    uri = urlsplit(url)
    assert (
        uri.scheme in {"postgresql", "postgres"}
        and uri.hostname
        and uri.username
        and uri.password
    )
    folder = ROOT / "runtime/cutover"
    folder.mkdir(parents=True, exist_ok=True)
    tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    name = "public-" + tag + ".dump"
    partial = folder / (name + ".partial")
    target = folder / name
    private_env = folder / (".backup-" + tag + ".env")
    log = folder / (name + ".log")
    environment = {
        "PGHOST": uri.hostname,
        "PGPORT": str(uri.port or 5432),
        "PGDATABASE": unquote(uri.path.lstrip("/")),
        "PGUSER": unquote(uri.username),
        "PGPASSWORD": unquote(uri.password),
        "PGCONNECT_TIMEOUT": "10",
        "PGSSLMODE": parse_qs(uri.query).get("sslmode", ["require"])[0],
        "PGAPPNAME": "sourcelens-public-backup",
        "PGOPTIONS": "-c default_transaction_read_only=on",
    }
    if environment["PGSSLMODE"] in {"disable", "allow", "prefer"}:
        environment["PGSSLMODE"] = "require"
    assert all("\n" not in v and "\r" not in v for v in environment.values())
    private_env.write_text(
        "".join(f"{k}={v}\n" for k, v in environment.items()), encoding="utf-8"
    )
    args = [
        "docker",
        "run",
        "--rm",
        "--read-only",
        "--pids-limit",
        "64",
        "--memory",
        "256m",
        "--env-file",
        str(private_env),
        "--mount",
        f"type=bind,source={folder},target=/backup",
        "postgres:17-alpine",
        "pg_dump",
        "--format=custom",
        "--compress=6",
        "--schema=public",
        "--no-owner",
        "--no-privileges",
        "--lock-wait-timeout=15s",
        "--verbose",
        "--file=/backup/" + partial.name,
    ]
    if options.insert_statements:
        args.extend(["--inserts", "--rows-per-insert=100"])
    print("BACKUP started: read-only public schema, local ignored output", flush=True)
    try:
        with log.open("wb") as output:
            result = subprocess.run(
                args, cwd=ROOT, stdout=output, stderr=subprocess.STDOUT
            )
        if result.returncode:
            print("BACKUP failed: inspect ignored log " + log.name, flush=True)
            return 1
        assert partial.is_file() and partial.stat().st_size > 0
        partial.replace(target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        manifest = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "scope": "public schema and data",
            "file": target.name,
            "sha256": digest,
            "byte_size": target.stat().st_size,
            "source": "configured DATABASE_URL; read-only",
            "client": "postgres:17-alpine",
            "data_mode": "insert-statements" if options.insert_statements else "copy",
        }
        (folder / (name + ".json")).write_text(
            json.dumps(manifest, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "status": "complete",
                    "backup": str(target.relative_to(ROOT)),
                    "bytes": manifest["byte_size"],
                    "sha256": digest,
                }
            ),
            flush=True,
        )
        return 0
    finally:
        # Only the exact credential file created by this invocation is removed.
        private_env.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
