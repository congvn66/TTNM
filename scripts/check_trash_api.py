"""Direct HTTP archive/restore acceptance on synthetic QA documents and local PostgreSQL.
Run after check_product_flows.py. No deletion of R2 objects or live Supabase data.
"""

from __future__ import annotations
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
import psycopg
from psycopg.rows import dict_row
from check_product_lifecycle import request, requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runtime/product-qa"
checks = []
started_at = datetime.now(timezone.utc).isoformat()


def check(name, action):
    start = time.perf_counter()
    try:
        result = action()
        checks.append(
            {
                "name": name,
                "status": "passed",
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
            }
        )
        print("PASS " + name, flush=True)
        return result
    except Exception as error:
        checks.append({"name": name, "status": "failed", "error": str(error)[:240]})
        print("FAIL " + name + ": " + str(error)[:200], flush=True)
    finally:
        save()


def save():
    summary = {s: sum(c["status"] == s for c in checks) for s in ("passed", "failed")}
    (OUT / "api-trash-report.json").write_text(
        json.dumps(
            {
                "started_at": started_at,
                "checks": checks,
                "requests": requests,
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main():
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

    account = json.loads((OUT / "qa-account.json").read_text(encoding="utf-8"))
    docs = json.loads((OUT / "api-flow-report.json").read_text(encoding="utf-8"))[
        "documents"
    ]
    suffix = account["email"].split("@")[0].removeprefix("qa-")
    options = {
        "base_url": "http://127.0.0.1:8000",
        "timeout": 45,
        "headers": {"Origin": "http://127.0.0.1:4173"},
    }
    a, b, anonymous = (
        httpx.Client(**options),
        httpx.Client(**options),
        httpx.Client(**options),
    )
    auth = request(
        a,
        "POST",
        "/api/v1/auth/login",
        json={"email": account["email"], "password": account["password"]},
    ).json()
    request(
        b,
        "POST",
        "/api/v1/auth/login",
        json={
            "email": f"other-{suffix}@example.invalid",
            "password": account["password"],
        },
    )
    owner = auth["user"]["id"]
    pdf = next(d for d in docs if d["format"] == ".pdf")
    base = f"/api/v1/sessions/{pdf['session_id']}/documents/{pdf['id']}"
    pid = request(a, "GET", f"/api/v1/sessions/{pdf['session_id']}").json()["session"][
        "project_id"
    ]
    graph_sql = "SELECT ar.id,ar.revision_no,ar.answer_status FROM answer_revisions ar JOIN messages m ON m.id=ar.message_id WHERE m.chat_id=%s ORDER BY ar.id"
    before_graph = db(graph_sql, (pdf["session_id"],))
    original = db(
        "SELECT id,storage_key,file_hash FROM document_versions WHERE document_id=%s",
        (pdf["id"],),
    )
    check(
        "anonymous trash access requires authentication",
        lambda: request(anonymous, "GET", "/api/v1/trash", expected=(401,)),
    )
    check(
        "foreign owner cannot archive document",
        lambda: request(b, "DELETE", base, expected=(404,)),
    )
    operation = check(
        "archive document through API", lambda: request(a, "DELETE", base).json()
    )
    if not operation:
        return 1

    def find_document():
        response = request(a, "GET", "/api/v1/trash?kind=document&limit=1")
        assert response.headers["cache-control"] == "private, no-store"
        found, cursor = [], None
        while True:
            page = request(
                a,
                "GET",
                "/api/v1/trash",
                params={
                    "kind": "document",
                    "limit": 1,
                    **({"cursor": cursor} if cursor else {}),
                },
            ).json()
            found += page["items"]
            cursor = page["next_cursor"]
            if not cursor:
                break
        assert len({x["operation_id"] for x in found}) == len(found)
        item = next(x for x in found if x["resource_id"] == pdf["id"])
        assert item["counts"]["documents"] == 1 and item["blocked_by"] is None
        assert not {"storage_key", "content", "text"} & item.keys()
        return item

    item = check("owner-scoped private list and stable pagination", find_document)
    if not item:
        return 1
    op = item["operation_id"]
    check(
        "foreign owner cannot restore operation",
        lambda: request(
            b, "POST", f"/api/v1/trash/{op}/restore", expected=(404,), json={}
        ),
    )

    def restored_bytes():
        body = request(a, "POST", f"/api/v1/trash/{op}/restore", json={}).json()
        assert body["status"] == "restored" and body["reading_jobs"] == []
        assert (
            hashlib.sha256(request(a, "GET", base + "/file").content).hexdigest()
            == pdf["sha256"]
        )
        assert (
            db(
                "SELECT id,storage_key,file_hash FROM document_versions WHERE document_id=%s",
                (pdf["id"],),
            )
            == original
        )
        assert db(graph_sql, (pdf["session_id"],)) == before_graph

    check(
        "restore retains R2 hash, version IDs and answer revision graph", restored_bytes
    )

    def replay():
        assert (
            request(a, "POST", f"/api/v1/trash/{op}/restore", json={}).json()["status"]
            == "already_restored"
        )
        request(a, "DELETE", base)
        request(a, "POST", f"/api/v1/trash/{op}/restore", json={})
        request(a, "GET", base + "/file", expected=(404,))
        current = next(
            x
            for x in request(a, "GET", "/api/v1/trash?kind=document").json()["items"]
            if x["resource_id"] == pdf["id"]
        )
        assert current["operation_id"] != op
        request(a, "POST", f"/api/v1/trash/{current['operation_id']}/restore", json={})

    check("old restore replay cannot undo a later deletion", replay)

    def folder_restore():
        label = "Restore folder " + uuid4().hex[:6]
        folder = request(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(201,),
            json={"name": label},
        ).json()["folder"]
        child = request(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(201,),
            json={"name": "Con", "parent_id": folder["id"]},
        ).json()["folder"]
        op = request(a, "DELETE", f"/api/v1/folders/{folder['id']}").json()[
            "operation_id"
        ]
        request(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(201,),
            json={"name": label},
        )
        conflict = request(
            a, "POST", f"/api/v1/trash/{op}/restore", expected=(409,), json={}
        ).json()
        assert conflict["detail"]["code"] == "FOLDER_NAME_CONFLICT"
        assert (
            db("SELECT deleted_at FROM folders WHERE id=%s", (child["id"],))[0][
                "deleted_at"
            ]
            is not None
        )
        request(
            a,
            "POST",
            f"/api/v1/trash/{op}/restore",
            json={"name": label + " khôi phục"},
        )
        rows = request(a, "GET", f"/api/v1/projects/{pid}/folders").json()["folders"]
        assert next(x for x in rows if x["id"] == folder["id"])["name"].endswith(
            "khôi phục"
        )
        assert (
            next(x for x in rows if x["id"] == child["id"])["parent_id"] == folder["id"]
        )

    check(
        "folder conflict rolls back subtree and rename-restore succeeds", folder_restore
    )

    def invalid_requests():
        request(a, "GET", "/api/v1/trash?cursor=garbage", expected=(422,))
        request(a, "GET", "/api/v1/trash?limit=101", expected=(422,))
        request(
            a,
            "POST",
            f"/api/v1/trash/{op}/restore",
            json={"name": "   "},
            expected=(422,),
        )
        request(
            a,
            "POST",
            f"/api/v1/trash/{op}/restore",
            json={},
            headers={"Origin": "https://untrusted.example.invalid"},
            expected=(403,),
        )

    check(
        "invalid cursor, form and cross-origin restore are rejected", invalid_requests
    )

    def atomic_project():
        request(a, "DELETE", f"/api/v1/projects/{pid}", expected=(409,))
        before = {
            str(r["id"])
            for r in db(
                "SELECT d.id FROM documents d JOIN project_documents pd ON pd.document_id=d.id WHERE pd.project_id=%s AND d.deleted_at IS NULL",
                (pid,),
            )
        }
        result = request(
            a, "DELETE", f"/api/v1/projects/{pid}?include_documents=true"
        ).json()
        assert result["counts"]["documents"] == len(before)
        for d in docs:
            request(
                a,
                "GET",
                f"/api/v1/sessions/{d['session_id']}/documents/{d['id']}/file",
                expected=(404,),
            )
        manifest = db(
            "SELECT members FROM archive_operations WHERE id=%s",
            (result["operation_id"],),
        )[0]["members"]
        assert set(manifest["documents"]) == before
        pending = db(
            "SELECT id FROM jobs WHERE owner_id=%s AND chat_id=ANY(%s::uuid[]) AND status IN ('queued','running')",
            (owner, manifest["chats"]),
        )
        assert pending == []
        request(a, "POST", f"/api/v1/trash/{result['operation_id']}/restore", json={})
        for d in docs:
            data = request(
                a, "GET", f"/api/v1/sessions/{d['session_id']}/documents/{d['id']}/file"
            ).content
            assert hashlib.sha256(data).hexdigest() == d["sha256"]
        assert db(graph_sql, (pdf["session_id"],)) == before_graph

    check(
        "atomic project archive and restore all four formats with exact membership",
        atomic_project,
    )

    def project_conflict():
        name = "Conflict " + uuid4().hex[:8]
        p = request(
            a, "POST", "/api/v1/projects", expected=(201,), json={"name": name}
        ).json()["project"]
        op = request(a, "DELETE", f"/api/v1/projects/{p['id']}").json()["operation_id"]
        request(a, "POST", "/api/v1/projects", expected=(201,), json={"name": name})
        conflict = request(
            a, "POST", f"/api/v1/trash/{op}/restore", expected=(409,), json={}
        ).json()
        assert conflict["detail"]["code"] == "PROJECT_NAME_CONFLICT"
        request(
            a, "POST", f"/api/v1/trash/{op}/restore", json={"name": name + " recovered"}
        )

    check(
        "project name collision returns actionable code and supports rename",
        project_conflict,
    )
    save()
    summary = {s: sum(c["status"] == s for c in checks) for s in ("passed", "failed")}
    print(json.dumps(summary), flush=True)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
