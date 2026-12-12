"""Run the isolated, single-user offline demo without reading or changing .env.

Usage: python scripts/start_local_demo.py api|web [--check]
This is a local demo, not the account/job/cloud integration profile.
"""

from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def demo_environment():
    env = os.environ.copy()
    # Never forward inherited provider/storage credentials into an offline demo.
    for name in list(env):
        if name.startswith(("OPENROUTER_", "GEMINI_", "SAMBANOVA_", "R2_")) or name in {
            "DATABASE_URL",
            "SOURCELENS_TEST_DATABASE_URL",
        }:
            env.pop(name, None)
    env.update(
        {
            "PERSISTENCE_BACKEND": "json",
            "STORAGE_BACKEND": "local",
            "AUTH_REQUIRED": "false",
            "AUTH_COOKIE_SECURE": "false",
            "ASYNC_ANSWER_JOBS": "false",
            "DIRECT_UPLOAD_ENABLED": "false",
            "REPORT_QA_AI_MODE": "deterministic",
            "REPORT_QA_PLANNER_MODE": "none",
            "REPORT_QA_ASSISTANT_MODE": "legacy",
            "PDF_EXTRACTION_BACKEND": "legacy",
            "CHART_READER_BACKEND": "vector",
            "REPORT_QA_WARM_MODELS": "0",
            "SOURCELENS_RUNTIME_ROOT": str(ROOT / "runtime/local-demo"),
            "PYTHONPATH": str(ROOT / "services/backend/src"),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "VITE_AUTH_REQUIRED": "false",
            "VITE_API_URL": "http://127.0.0.1:8000",
            "REPORT_QA_PROMPT_PROFILE": "stable",
            "REPORT_QA_PDF_UNICODE_FALLBACK": "0",
        }
    )
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=["api", "web"])
    parser.add_argument(
        "--check",
        action="store_true",
        help="Print non-secret effective settings, then exit",
    )
    args = parser.parse_args()
    env = demo_environment()
    if args.check:
        fields = [
            "PERSISTENCE_BACKEND",
            "STORAGE_BACKEND",
            "AUTH_REQUIRED",
            "ASYNC_ANSWER_JOBS",
            "REPORT_QA_AI_MODE",
            "REPORT_QA_PLANNER_MODE",
            "SOURCELENS_RUNTIME_ROOT",
        ]
        print(
            json.dumps({key: env[key] for key in fields}, ensure_ascii=False, indent=2)
        )
        return 0
    print(
        "SourceLens LOCAL DEMO: single user, JSON + local files; no provider, account DB or cloud calls.",
        flush=True,
    )
    if args.component == "api":
        command = [
            sys.executable,
            "-m",
            "uvicorn",
            "report_qa.api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
        ]
    else:
        command = [
            "npm.cmd" if os.name == "nt" else "npm",
            "run",
            "dev",
            "--prefix",
            "apps/web",
        ]
    try:
        return subprocess.call(command, cwd=ROOT, env=env)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
