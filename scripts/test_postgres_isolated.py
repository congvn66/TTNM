"""Test PostgreSQL migrations and integration against a disposable local Docker database.

No live DATABASE_URL or Supabase connection is used. A fresh postgres:16-alpine
container is bound to localhost on a random port. --keep-container retains it for
browser QA and writes its test-only connection to ignored runtime/test-db.env.
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-container", action="store_true")
    args = parser.parse_args()
    name = "sourcelens-it-" + uuid4().hex[:12]
    password = secrets.token_hex(20)
    container_id = None
    try:
        lifecycle = ["--restart", "unless-stopped"] if args.keep_container else ["--rm"]
        created = subprocess.run(
            [
                "docker",
                "run",
                "-d",
                *lifecycle,
                "--label",
                "sourcelens.scope=disposable-qa",
                "--name",
                name,
                "-e",
                f"POSTGRES_PASSWORD={password}",
                "-e",
                "POSTGRES_DB=sourcelens_test",
                "-p",
                "127.0.0.1::5432",
                "postgres:16-alpine",
            ],
            capture_output=True,
            text=True,
        )
        if created.returncode:
            print(
                "DOCKER_POSTGRES_START_FAILED: check Docker Desktop and access to postgres:16-alpine"
            )
            return 1
        container_id = created.stdout.strip()
        if len(container_id) != 64 or any(
            c not in "0123456789abcdef" for c in container_id
        ):
            raise RuntimeError("Unexpected container identity")
        print(f"TEST_CONTAINER={name}", flush=True)
        for _ in range(60):
            ready = subprocess.run(
                ["docker", "exec", container_id, "pg_isready", "-U", "postgres"],
                capture_output=True,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("PostgreSQL startup timeout")
        address = subprocess.check_output(
            ["docker", "port", container_id, "5432/tcp"], text=True
        ).strip()
        if not address.startswith("127.0.0.1:") or not address.split(":")[-1].isdigit():
            raise RuntimeError("Test port is not bound only to localhost")
        port = address.split(":")[-1]
        url = f"postgresql://postgres:{password}@127.0.0.1:{port}/sourcelens_test"
        env = {
            **os.environ,
            "DATABASE_URL": url,
            "SOURCELENS_TEST_DATABASE_URL": url,
            "SOURCELENS_LIVE_INTEGRATION": "0",
            "PYTHONUTF8": "1",
            "REPORT_QA_WARM_MODELS": "0",
        }
        if args.keep_container:
            state = ROOT / "runtime" / "test-db.env"
            state.parent.mkdir(parents=True, exist_ok=True)
            state.write_text(
                f"DATABASE_URL={url}\nSOURCELENS_TEST_DATABASE_URL={url}\nTEST_CONTAINER_ID={container_id}\n",
                encoding="utf-8",
            )
        migrate = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                "services/backend/alembic.ini",
                "upgrade",
                "head",
            ],
            cwd=ROOT,
            env=env,
        )
        if migrate.returncode:
            return migrate.returncode
        base = ROOT / "runtime" / "pytest-tmp" / name
        tests = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-rs",
                "--tb=short",
                "-p",
                "no:cacheprovider",
                "--basetemp",
                str(base),
                "services/backend/tests/integration/test_postgres_jobs_and_library.py",
                "services/backend/tests/integration/test_postgres_archive_restore.py",
                "services/backend/tests/integration/test_postgres_answer_publication.py",
            ],
            cwd=ROOT,
            env=env,
        )
        if args.keep_container and tests.returncode == 0:
            # Browser/API QA must not share the DB where tests recover/cancel jobs.
            import psycopg

            with psycopg.connect(url, autocommit=True) as connection:
                connection.execute("CREATE DATABASE sourcelens_qa")
            qa_url = url.rsplit("/", 1)[0] + "/sourcelens_qa"
            qa_env = {**env, "DATABASE_URL": qa_url}
            qa_migrate = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "alembic",
                    "-c",
                    "services/backend/alembic.ini",
                    "upgrade",
                    "head",
                ],
                cwd=ROOT,
                env=qa_env,
            )
            if qa_migrate.returncode:
                return qa_migrate.returncode
            (ROOT / "runtime/qa-db.env").write_text(
                f"DATABASE_URL={qa_url}\n", encoding="utf-8"
            )
            print(
                "QA_DATABASE_READY=localhost separate sourcelens_qa; credentials saved only under ignored runtime/",
                flush=True,
            )
        return tests.returncode
    except Exception as error:
        print(f"ISOLATED_DB_FAILED: {type(error).__name__}", flush=True)
        return 1
    finally:
        if container_id and not args.keep_container:
            # Only the exact container created by this invocation is removed.
            subprocess.run(["docker", "rm", "-f", container_id], capture_output=True)
            print(f"Removed test container {name}")


if __name__ == "__main__":
    raise SystemExit(main())
