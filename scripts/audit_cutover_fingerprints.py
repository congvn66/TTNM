"""Read-only data/schema fingerprint comparison: original restored backup vs live.

Only row counts and SHA-256 digests leave PostgreSQL; no source text, auth
credential or user/profile data is printed. The original clone must be the
exact labelled localhost container from restore_public_backup_qa.py.
"""

from __future__ import annotations
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.restore_public_backup_qa import verify_owned_container


def original_clone_url():
    values = dotenv_values(ROOT / "runtime/cutover/restore-db.env")
    url, identifier = (
        values["SOURCELENS_RESTORE_DATABASE_URL"],
        values["SOURCELENS_RESTORE_CONTAINER"],
    )
    uri = urlsplit(url)
    container = verify_owned_container(identifier)
    ports = container["NetworkSettings"]["Ports"]["5432/tcp"]
    if (
        uri.hostname != "127.0.0.1"
        or uri.path != "/source_restore"
        or len(ports) != 1
        or ports[0]["HostIp"] != "127.0.0.1"
        or str(uri.port) != ports[0]["HostPort"]
    ):
        raise RuntimeError("ORIGINAL_CLONE_IDENTITY_MISMATCH")
    return url


def fingerprint(connection, progress=None):
    connection.execute("SET LOCAL TIME ZONE 'UTC'")
    connection.execute("SET LOCAL search_path=public,extensions")
    connection.execute("SET LOCAL statement_timeout='30s'")
    revisions = [
        row["version_num"]
        for row in connection.execute(
            "SELECT version_num FROM public.alembic_version ORDER BY version_num"
        ).fetchall()
    ]
    tables = [
        row["tablename"]
        for row in connection.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
        ).fetchall()
    ]
    result = {"schema_revisions": revisions, "tables": {}}
    for i, name in enumerate(tables, 1):
        row = connection.execute(
            sql.SQL(
                """SELECT count(*) AS rows,encode(sha256(convert_to(coalesce(string_agg(h,'|' ORDER BY h),''),'UTF8')),'hex') AS sha256
          FROM(SELECT encode(sha256(convert_to(to_jsonb(t)::text,'UTF8')),'hex') AS h FROM {} AS t) hashes"""
            ).format(sql.Identifier("public", name))
        ).fetchone()
        result["tables"][name] = dict(row)
        if progress:
            progress("table", current=i, total=len(tables), table=name)
    definitions = connection.execute(
        """SELECT 'constraint' AS kind,n.nspname||'.'||c.relname||'.'||con.conname AS name,pg_get_constraintdef(con.oid) AS definition
        FROM pg_constraint con JOIN pg_class c ON c.oid=con.conrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public'
        UNION ALL SELECT 'trigger',n.nspname||'.'||c.relname||'.'||t.tgname,pg_get_triggerdef(t.oid)||':'||t.tgenabled::text
        FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND NOT t.tgisinternal
        UNION ALL SELECT 'function',n.nspname||'.'||p.proname||':'||pg_get_function_identity_arguments(p.oid),pg_get_functiondef(p.oid)
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.prokind='f' AND p.proname LIKE 'app_%'
        ORDER BY kind,name"""
    ).fetchall()
    result["schema_sha256"] = sha256(
        json.dumps(definitions, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    result["active_jobs"] = connection.execute(
        "SELECT count(*) AS n FROM public.jobs WHERE status IN('queued','running')"
    ).fetchone()["n"]
    return result


def read_snapshot(url, progress=None):
    with psycopg.connect(
        url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None
    ) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        return fingerprint(connection, progress)


def differences(expected, actual):
    result = []
    for key in ("schema_revisions", "schema_sha256", "active_jobs"):
        if expected[key] != actual[key]:
            result.append(key)
    if set(expected["tables"]) != set(actual["tables"]):
        result.append("table_inventory")
    for name, row in expected["tables"].items():
        if row != actual["tables"].get(name):
            result.append("table:" + name)
    return result


def main():
    expected = read_snapshot(original_clone_url())
    if expected["schema_revisions"] != ["0018_multiformat"] or expected["active_jobs"]:
        raise RuntimeError("ORIGINAL_BACKUP_MUST_BE_IDLE_SCHEMA_0018")
    private = ROOT / "runtime/cutover/cutover-original-fingerprint.json"
    private.write_text(json.dumps(expected, indent=2), encoding="utf-8")
    url = dotenv_values(ROOT / ".env")["DATABASE_URL"].replace(
        "postgresql+psycopg://", "postgresql://", 1
    )

    def progress(stage, **values):
        print(
            "CUTOVER_FINGERPRINT " + json.dumps({"stage": stage, **values}), flush=True
        )

    actual = read_snapshot(url, progress)
    diff = differences(expected, actual)
    report = {
        "at": datetime.now(timezone.utc).isoformat(),
        "access": "read-only",
        "matches_backup": not diff,
        "differences": diff,
        "table_count": len(actual["tables"]),
        "active_jobs": actual["active_jobs"],
        "live": actual,
    }
    (ROOT / "runtime/cutover/cutover-live-fingerprint.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                k: report[k]
                for k in ("matches_backup", "differences", "table_count", "active_jobs")
            }
        ),
        flush=True,
    )
    return 1 if diff else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            "CUTOVER_FINGERPRINT_FAILED "
            + json.dumps(
                {"type": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None)}
            ),
            flush=True,
        )
        raise SystemExit(1)
