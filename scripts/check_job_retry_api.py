"""Retry a genuine failed AI job belonging only to a synthetic QA account."""

from __future__ import annotations
import json
import argparse
import time
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID
import httpx
from check_product_lifecycle import request, requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runtime/product-qa"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--format", choices=["pdf", "markdown", "docx", "xlsx"], default=None
    )
    args = parser.parse_args()
    import psycopg
    from psycopg.rows import dict_row

    values = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/qa-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    target = urlsplit(values["DATABASE_URL"])
    assert target.hostname == "127.0.0.1" and target.path == "/sourcelens_qa"

    def db(sql, params=()):
        with psycopg.connect(
            values["DATABASE_URL"], row_factory=dict_row
        ) as connection:
            return connection.execute(sql, params).fetchall()

    jobs = db(
        """SELECT j.id,j.owner_id,j.chat_id,j.payload,u.email,c.data_revision FROM jobs j
             JOIN users u ON u.id=j.owner_id JOIN chats c ON c.id=j.chat_id AND c.deleted_at IS NULL
             JOIN documents d ON d.id::text=j.payload->>'document_id' AND d.deleted_at IS NULL
            WHERE j.kind='answer_question' AND j.status='failed' AND u.normalized_email LIKE 'qa-%%@example.invalid'
              AND (%s::text IS NULL OR EXISTS(SELECT 1 FROM document_versions v WHERE v.document_id=d.id AND v.source_format=%s))
            ORDER BY j.created_at DESC LIMIT 1""",
        (args.format, args.format),
    )
    if not jobs:
        print("SKIP No genuine failed job from a QA account is available")
        return 0
    job = jobs[0]
    checks = []

    def passed(name):
        checks.append({"name": name, "status": "passed"})
        print("PASS " + name, flush=True)

    client = httpx.Client(
        base_url="http://127.0.0.1:8000",
        timeout=45,
        headers={"Origin": "http://127.0.0.1:4173"},
    )
    request(
        client,
        "POST",
        "/api/v1/auth/login",
        json={"email": job["email"], "password": "SourceLens-qa-2026!"},
    )
    message_id = job["payload"]["assistant_message_id"]
    before = db(
        "SELECT id,answer_status FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
        (message_id,),
    )
    try:
        retried = request(client, "POST", f"/api/v1/jobs/{job['id']}/retry").json()[
            "job"
        ]
        assert retried["id"] == str(job["id"]) and retried["status"] == "queued"
        passed("real failed job is requeued with its original identity")
        detail = request(client, "GET", f"/api/v1/sessions/{job['chat_id']}").json()[
            "session"
        ]
        card = next(m for m in detail["messages"] if m["id"] == message_id)
        assert card["status"] in {
            "processing",
            "completed",
        }, "Retry left the failed answer visible"
        assert retried["input_data_revision"] == detail["data_revision"]
        passed(
            "retry immediately resets the answer card and snapshots current data revision"
        )
        assert (
            db(
                "SELECT id,answer_status FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
                (message_id,),
            )[: len(before)]
            == before
        )
        passed("failed answer revisions remain unchanged")
        request(client, "POST", f"/api/v1/jobs/{job['id']}/retry", expected=(409,))
        passed("double retry is rejected without duplicating the job")
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            state = request(client, "GET", f"/api/v1/jobs/{job['id']}").json()["job"]
            if state["status"] in {"succeeded", "failed", "cancelled", "superseded"}:
                break
            time.sleep(0.6)
        assert state["status"] == "succeeded", (
            state.get("error_code") or state["status"]
        )
        detail = request(client, "GET", f"/api/v1/sessions/{job['chat_id']}").json()[
            "session"
        ]
        card = next(m for m in detail["messages"] if m["id"] == message_id)
        assert card["status"] == "completed" and card["body"]
        passed("retried job publishes a completed answer into the same card")
    except Exception as error:
        checks.append(
            {"name": "retry completion", "status": "failed", "error": str(error)[:240]}
        )
        print("FAIL retry completion: " + str(error)[:240], flush=True)
    summary = {
        "passed": sum(c["status"] == "passed" for c in checks),
        "failed": sum(c["status"] == "failed" for c in checks),
    }
    (
        OUT
        / (
            f"api-retry-{args.format}-report.json"
            if args.format
            else "api-retry-report.json"
        )
    ).write_text(
        json.dumps(
            {
                "job_id": str(job["id"]),
                "checks": checks,
                "requests": requests,
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary), flush=True)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
