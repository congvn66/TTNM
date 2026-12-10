"""Restore a completed public backup into a new, disposable PostgreSQL 17 container.

Never reads .env or connects to Supabase. Only the newly created, labelled
container may be changed or removed. A .partial file is never a valid backup.
Default: destroy the exact QA container after verification. --keep-container
retains the isolated localhost clone for migration/backfill rehearsal.
"""

from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
LABEL = "sourcelens.scope=backup-restore-qa"
DATABASE = "source_restore"
TABLES = (
    "users",
    "projects",
    "chats",
    "documents",
    "document_versions",
    "extraction_runs",
    "source_regions",
    "extracted_evidences",
    "evidence_revisions",
    "answer_revisions",
    "answer_inputs",
    "document_representations",
    "source_region_bindings",
    "jobs",
)


def require_complete_backup(path):
    if path.suffix != ".dump":
        raise ValueError(
            "A completed .dump archive is required; never restore .partial"
        )
    manifest = json.loads(
        path.with_name(path.name + ".json").read_text(encoding="utf-8")
    )
    if (
        manifest.get("file") != path.name
        or manifest.get("byte_size") != path.stat().st_size
    ):
        raise ValueError("Backup manifest size/name mismatch")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != manifest.get("sha256"):
        raise ValueError("Backup checksum mismatch")
    return manifest


def docker(*args, environment=None):
    result = subprocess.run(
        ["docker", *args],
        cwd=ROOT,
        env=environment,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
    )
    return result


def verify_owned_container(identifier):
    result = docker("inspect", identifier)
    if result.returncode:
        raise RuntimeError("RESTORE_CONTAINER_MISSING")
    row = json.loads(result.stdout)[0]
    if (
        row["Id"] != identifier
        or row.get("Config", {}).get("Labels", {}).get("sourcelens.scope")
        != "backup-restore-qa"
    ):
        raise RuntimeError("RESTORE_CONTAINER_IDENTITY_MISMATCH")
    return row


def database_summary(identifier):
    statements = [
        f"SELECT '{name}',count(*)::text FROM public.{name}" for name in TABLES
    ]
    statements.extend(
        [
            "SELECT 'schema',version_num FROM public.alembic_version",
            "SELECT 'evidence_revision_ids',md5(coalesce(string_agg(id::text,',' ORDER BY id),'')) FROM public.evidence_revisions",
            "SELECT 'answer_revision_ids',md5(coalesce(string_agg(id::text,',' ORDER BY id),'')) FROM public.answer_revisions",
            "SELECT 'answer_inputs_hash',md5(coalesce(string_agg(to_jsonb(t)::text,',' ORDER BY to_jsonb(t)::text),'')) FROM public.answer_inputs t",
            "SELECT 'evidence_history_hash',md5(coalesce(string_agg((CASE WHEN action='initialize' THEN to_jsonb(t)-'text_value' ELSE to_jsonb(t) END)::text,',' ORDER BY id),'')) FROM public.evidence_revisions t",
        ]
    )
    result = docker(
        "exec",
        identifier,
        "psql",
        "-X",
        "-U",
        "postgres",
        "-d",
        DATABASE,
        "-A",
        "-t",
        "-F",
        "=",
        "-v",
        "ON_ERROR_STOP=1",
        "-c",
        ";\n".join(statements),
    )
    if result.returncode:
        raise RuntimeError("RESTORED_DATABASE_INSPECTION_FAILED")
    return dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--backup", required=True, help="Completed archive under runtime/cutover/"
    )
    parser.add_argument("--keep-container", action="store_true")
    args = parser.parse_args()
    path = (ROOT / args.backup).resolve()
    if not path.is_relative_to((ROOT / "runtime/cutover").resolve()):
        raise ValueError("Backup must stay in the ignored cutover directory")
    manifest = require_complete_backup(path)
    environment = dict(os.environ)
    password = secrets.token_hex(24)
    environment["POSTGRES_PASSWORD"] = password
    tag = uuid4().hex[:12]
    name = "sourcelens-backup-restore-" + tag
    result = docker(
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "--label",
        LABEL,
        "--env",
        "POSTGRES_PASSWORD",
        "--publish",
        "127.0.0.1::5432",
        "--mount",
        f"type=bind,source={path.parent},target=/backup,readonly",
        "postgres:17-alpine",
        environment=environment,
    )
    if result.returncode:
        raise RuntimeError("RESTORE_CONTAINER_START_FAILED")
    identifier = result.stdout.strip()
    success = False
    try:
        row = verify_owned_container(identifier)
        print(
            "RESTORE started: new isolated localhost PostgreSQL 17; Supabase untouched",
            flush=True,
        )
        for _ in range(45):
            if (
                docker("exec", identifier, "pg_isready", "-U", "postgres").returncode
                == 0
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("RESTORE_POSTGRES_START_TIMEOUT")
        result = docker("exec", identifier, "createdb", "-U", "postgres", DATABASE)
        if result.returncode:
            raise RuntimeError("RESTORE_DATABASE_CREATE_FAILED")
        # Keep the pristine public schema; omit only its CREATE SCHEMA TOC entry.
        result = docker(
            "exec",
            identifier,
            "psql",
            "-X",
            "-U",
            "postgres",
            "-d",
            DATABASE,
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            "CREATE SCHEMA IF NOT EXISTS extensions; CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA extensions;",
        )
        if result.returncode:
            raise RuntimeError("RESTORE_EXTENSION_PREPARATION_FAILED")
        listing = docker(
            "exec", identifier, "pg_restore", "--list", "/backup/" + path.name
        )
        if listing.returncode:
            raise RuntimeError("RESTORE_ARCHIVE_LIST_FAILED")
        import re

        lines = [
            line
            for line in listing.stdout.splitlines()
            if not re.match(r"^\d+;\s+\d+\s+\d+\s+SCHEMA\s+-\s+public(?:\s|$)", line)
        ]
        restore_list = path.with_name(".restore-" + tag + ".list")
        restore_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log = path.with_name(path.name + ".restore.log")
        restore = docker(
            "exec",
            identifier,
            "pg_restore",
            "--no-owner",
            "--no-privileges",
            "--exit-on-error",
            "--single-transaction",
            "-U",
            "postgres",
            "-d",
            DATABASE,
            "--use-list=/backup/" + restore_list.name,
            "/backup/" + path.name,
        )
        log.write_text(restore.stdout + restore.stderr, encoding="utf-8")
        if restore.returncode:
            raise RuntimeError("RESTORE_FAILED_INSPECT_IGNORED_LOG")
        summary = database_summary(identifier)
        report = {
            "at": datetime.now(timezone.utc).isoformat(),
            "status": "restored_and_inspected",
            "backup_sha256": manifest["sha256"],
            "summary": summary,
            "scope": "public schema/data only; database roles and other schemas excluded",
        }
        if args.keep_container:
            row = verify_owned_container(identifier)
            bindings = row["NetworkSettings"]["Ports"]["5432/tcp"]
            if len(bindings) != 1 or bindings[0]["HostIp"] != "127.0.0.1":
                raise RuntimeError("RESTORE_LOCALHOST_BINDING_REQUIRED")
            url = f"postgresql://postgres:{password}@127.0.0.1:{bindings[0]['HostPort']}/{DATABASE}"
            config = ROOT / "runtime/cutover/restore-db.env"
            config.write_text(
                f"SOURCELENS_RESTORE_DATABASE_URL={url}\nSOURCELENS_RESTORE_CONTAINER={identifier}\n",
                encoding="utf-8",
            )
            report["container"] = identifier
        path.with_name(path.name + ".restored.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        success = True
        print(
            json.dumps(
                {
                    "status": report["status"],
                    "schema": summary.get("schema"),
                    "tables_checked": len(TABLES),
                    "kept": args.keep_container,
                }
            ),
            flush=True,
        )
        return 0
    finally:
        if "restore_list" in locals():
            restore_list.unlink(missing_ok=True)
        if not (success and args.keep_container):
            verify_owned_container(identifier)
            docker("rm", "-f", identifier)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            "RESTORE_FAILED "
            + json.dumps(
                {
                    "type": type(exc).__name__,
                    "code": str(exc) if str(exc).isupper() else "CHECK_LOG",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
