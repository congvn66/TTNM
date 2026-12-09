"""Record/compare synthetic account state across QA API/worker/PostgreSQL restart.
Usage: --phase before; restart ONLY the disposable QA stack; --phase after.
The reports contain hashes, IDs and timings, never cookies or signed URLs.
"""

from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
import httpx
import psycopg
from psycopg.rows import dict_row
from check_product_lifecycle import request, requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runtime/product-qa"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["before", "after"], required=True)
    args = parser.parse_args()
    values = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/qa-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    target = urlsplit(values["DATABASE_URL"])
    assert target.hostname == "127.0.0.1" and target.path == "/sourcelens_qa"
    account = json.loads((OUT / "qa-account.json").read_text(encoding="utf-8"))
    documents = json.loads((OUT / "api-flow-report.json").read_text(encoding="utf-8"))[
        "documents"
    ]
    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        timeout=45,
        headers={"Origin": "http://127.0.0.1:4173"},
    ) as client:
        owner = request(
            client,
            "POST",
            "/api/v1/auth/login",
            json={"email": account["email"], "password": account["password"]},
        ).json()["user"]["id"]
        me = request(client, "GET", "/api/v1/auth/me").json()["user"]
        preferences = request(client, "GET", "/api/v1/settings/preferences").json()[
            "preferences"
        ]
        projects = request(client, "GET", "/api/v1/projects").json()["projects"]
        project_state = sorted(
            [
                {k: p.get(k) for k in ("id", "name", "document_count", "session_count")}
                for p in projects
            ],
            key=lambda x: x["id"],
        )
        sessions = request(client, "GET", "/api/v1/sessions").json()["sessions"]
        chat_state = []
        for session in sessions:
            detail = request(client, "GET", f"/api/v1/sessions/{session['id']}").json()[
                "session"
            ]
            chat_state.append(
                {
                    "id": detail["id"],
                    "title": detail["title"],
                    "project_id": detail.get("project_id"),
                    "data_revision": detail.get("data_revision"),
                    "documents": sorted(
                        [
                            {
                                k: d.get(k)
                                for k in (
                                    "id",
                                    "file_name",
                                    "extraction_status",
                                    "folder_id",
                                    "library_version",
                                )
                            }
                            for d in detail["documents"]
                        ],
                        key=lambda x: x["id"],
                    ),
                    "message_hash": digest(
                        [
                            {
                                k: m.get(k)
                                for k in (
                                    "id",
                                    "role",
                                    "body",
                                    "created_at",
                                    "status",
                                    "answer_inputs",
                                    "structured_answer",
                                )
                            }
                            for m in detail["messages"]
                        ]
                    ),
                }
            )
        originals = {}
        for doc in documents:
            response = request(
                client,
                "GET",
                f"/api/v1/sessions/{doc['session_id']}/documents/{doc['id']}/file",
            )
            originals[doc["id"]] = hashlib.sha256(response.content).hexdigest()
            assert originals[doc["id"]] == doc["sha256"]
        trash = request(client, "GET", "/api/v1/trash?limit=100").json()
        assert trash["next_cursor"] is None, "Fixture needs paginated snapshot support"
    with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
        schema = conn.execute("SELECT version_num FROM alembic_version").fetchone()[
            "version_num"
        ]
        password = conn.execute(
            "SELECT password_hash FROM users WHERE id=%s", (owner,)
        ).fetchone()["password_hash"]
        history = conn.execute(
            """SELECT ar.id,ar.message_id,ar.revision_no,ar.answer_status,ar.input_data_revision
            FROM answer_revisions ar JOIN chats c ON c.id=ar.chat_id WHERE c.owner_id=%s ORDER BY ar.id""",
            (owner,),
        ).fetchall()
    snapshot = {
        "schema": schema,
        "owner_id": owner,
        "profile_hash": digest({k: me.get(k) for k in ("id", "email", "display_name")}),
        "password_hash_fingerprint": hashlib.sha256(password.encode()).hexdigest(),
        "preferences_hash": digest(preferences),
        "projects": project_state,
        "chats": sorted(chat_state, key=lambda x: x["id"]),
        "original_hashes": originals,
        "trash_hash": digest(trash),
        "answer_history_hash": digest(history),
    }
    checkpoint = OUT / "persistence-before.json"
    if args.phase == "before":
        checkpoint.write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            "CHECKPOINT saved synthetic profile, config, metadata, chat/revision hashes, trash and four original hashes",
            flush=True,
        )
        return 0
    before = json.loads(checkpoint.read_text(encoding="utf-8"))
    failed = [key for key, value in snapshot.items() if before.get(key) != value]
    report = {
        "checks": [
            {"name": key, "status": "failed" if key in failed else "passed"}
            for key in snapshot
        ],
        "requests": requests,
        "summary": {"passed": len(snapshot) - len(failed), "failed": len(failed)},
    }
    (OUT / "api-persistence-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for check in report["checks"]:
        print(check["status"].upper() + " " + check["name"], flush=True)
    print(json.dumps(report["summary"]), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
