"""Verify migration 0023 up/down/backfill only in a new DB on disposable localhost PostgreSQL."""

from __future__ import annotations
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]


def main():
    values = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/test-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    admin_url = values["SOURCELENS_TEST_DATABASE_URL"]
    target = urlsplit(admin_url)
    assert target.hostname == "127.0.0.1" and target.path == "/sourcelens_test"
    name = "archive_migration_" + uuid4().hex
    database_url = admin_url.rsplit("/", 1)[0] + "/" + name
    report = {
        "checks": [],
        "environment": "disposable localhost PostgreSQL; no live DB",
    }
    created = False

    def passed(label):
        report["checks"].append({"name": label, "status": "passed"})
        print("PASS " + label, flush=True)

    def migrate(action, revision, expected=True):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                "services/backend/alembic.ini",
                action,
                revision,
            ],
            cwd=ROOT,
            env={**os.environ, "DATABASE_URL": database_url, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if expected and result.returncode:
            raise RuntimeError("Migration failed: " + action + " " + revision)
        return result

    try:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created = True
        migrate("upgrade", "head")
        passed("empty database upgrades to 0023")
        migrate("downgrade", "0022_native_source_scope")
        migrate("upgrade", "head")
        passed("empty archive history supports downgrade and re-upgrade")
        migrate("downgrade", "0022_native_source_scope")
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            owner = uuid4()
            email = f"migration-{owner}@example.invalid"
            conn.execute(
                "INSERT INTO users(id,email,normalized_email,password_hash,display_name) VALUES(%s,%s,%s,'test-only','Migration QA')",
                (owner, email, email),
            )
            project = conn.execute(
                "INSERT INTO projects(owner_id,name,deleted_at) VALUES(%s,'Legacy project',now()) RETURNING id",
                (owner,),
            ).fetchone()["id"]
            conn.execute(
                "INSERT INTO chats(owner_id,project_id,title,deleted_at) VALUES(%s,%s,'Legacy chat',now())",
                (owner, project),
            )
            conn.execute(
                "INSERT INTO documents(owner_id,title,deleted_at) VALUES(%s,'Legacy document',now())",
                (owner,),
            )
        migrate("upgrade", "head")
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            rows = conn.execute(
                "SELECT resource_kind,members FROM archive_operations WHERE owner_id=%s",
                (owner,),
            ).fetchall()
            assert len(rows) == 3 and {r["resource_kind"] for r in rows} == {
                "project",
                "session",
                "document",
            }
            assert all(
                sum(len(values) for values in r["members"].values()) == 1 for r in rows
            )
            assert conn.execute(
                "SELECT relrowsecurity FROM pg_class WHERE oid='archive_operations'::regclass"
            ).fetchone()["relrowsecurity"]
        passed(
            "legacy tombstones backfill individually without invented child grouping; RLS enabled"
        )
        rejected = migrate("downgrade", "0022_native_source_scope", expected=False)
        assert rejected.returncode and "Archive history exists" in rejected.stderr
        with psycopg.connect(database_url, row_factory=dict_row) as conn:
            assert (
                conn.execute("SELECT version_num FROM alembic_version").fetchone()[
                    "version_num"
                ]
                == "0023_archive_operations"
            )
            assert (
                conn.execute("SELECT count(*) AS n FROM archive_operations").fetchone()[
                    "n"
                ]
                == 3
            )
        passed(
            "downgrade with real history refuses data loss and leaves head/data unchanged"
        )
    except Exception as error:
        report["checks"].append(
            {
                "name": "migration acceptance",
                "status": "failed",
                "error": str(error)[:200],
            }
        )
        print("FAIL migration acceptance: " + str(error)[:200], flush=True)
    finally:
        if created:
            # This invocation created exactly this database; never use a shared/live name.
            assert (
                name.startswith("archive_migration_")
                and len(name) == 50
                and urlsplit(database_url).hostname == "127.0.0.1"
            )
            with psycopg.connect(admin_url, autocommit=True) as admin:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
        report["summary"] = {
            s: sum(c["status"] == s for c in report["checks"])
            for s in ("passed", "failed")
        }
        (ROOT / "runtime/product-qa/migration23-report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(report["summary"]), flush=True)
    return 1 if report["summary"]["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
