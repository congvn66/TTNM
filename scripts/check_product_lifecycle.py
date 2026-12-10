"""Direct HTTP acceptance checks after check_product_flows.py, using its synthetic QA account.
Tests real AI/source persistence, duplicate requests, cancel, CRUD, CSRF and archive.
Only localhost QA database and test-owned R2 objects are inspected.
"""

from __future__ import annotations
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runtime/product-qa"
BASE = "http://127.0.0.1:8000"
ORIGIN = "http://127.0.0.1:4173"
checks = []
requests = []
started_at = datetime.now(timezone.utc).isoformat()


def request(client, method, path, expected=(200,), **kwargs):
    started = time.perf_counter()
    response = client.request(method, path, **kwargs)
    requests.append(
        {
            "method": method,
            "path": path.split("?")[0],
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "trace_id": response.headers.get("x-trace-id"),
        }
    )
    if response.status_code not in expected:
        detail = response.json().get("detail", {})
        code = (
            detail.get("code", "HTTP_ERROR")
            if isinstance(detail, dict)
            else "VALIDATION_ERROR"
        )
        raise AssertionError(
            f"{method} {path.split('?')[0]} -> {response.status_code} {code}"
        )
    return response


def check(label, action):
    started = time.perf_counter()
    try:
        value = action()
        checks.append(
            {
                "name": label,
                "status": "passed",
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        )
        print("PASS " + label, flush=True)
        return value
    except Exception as error:
        checks.append(
            {
                "name": label,
                "status": "failed",
                "error": str(error)[:260],
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        )
        print("FAIL " + label + ": " + str(error)[:180], flush=True)
    finally:
        (OUT / "api-lifecycle-report.json").write_text(
            json.dumps(
                {"checks": checks, "requests": requests, "started_at": started_at},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


def main():
    sys.path.insert(0, str(ROOT / "services/backend/src"))
    import psycopg
    from psycopg.rows import dict_row

    qa = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/qa-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    assert (
        urlsplit(qa["DATABASE_URL"]).hostname == "127.0.0.1"
        and urlsplit(qa["DATABASE_URL"]).path == "/sourcelens_qa"
    )
    account = json.loads((OUT / "qa-account.json").read_text(encoding="utf-8"))
    original = json.loads((OUT / "api-flow-report.json").read_text(encoding="utf-8"))
    documents = original["documents"]
    a = httpx.Client(base_url=BASE, timeout=45, headers={"Origin": ORIGIN})
    b = httpx.Client(base_url=BASE, timeout=45, headers={"Origin": ORIGIN})
    auth = request(
        a,
        "POST",
        "/api/v1/auth/login",
        json={"email": account["email"], "password": account["password"]},
    ).json()
    suffix = account["email"].split("@")[0].removeprefix("qa-")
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
    xlsx = next(item for item in documents if item["format"] == ".xlsx")
    pdf = next(item for item in documents if item["format"] == ".pdf")
    session = request(a, "GET", f"/api/v1/sessions/{pdf['session_id']}").json()[
        "session"
    ]
    pid = session["project_id"]

    def db(sql, params=()):
        with psycopg.connect(qa["DATABASE_URL"], row_factory=dict_row) as connection:
            return connection.execute(sql, params).fetchall()

    def ask(doc, prompt, key=None):
        return request(
            a,
            "POST",
            f"/api/v1/sessions/{doc['session_id']}/messages",
            expected=(200, 202),
            headers={"Idempotency-Key": key or str(uuid4())},
            json={"document_id": doc["id"], "question": prompt},
        ).json()

    def finish(doc, accepted):
        aid = accepted["assistant_message"]["id"]
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            detail = request(a, "GET", f"/api/v1/sessions/{doc['session_id']}").json()[
                "session"
            ]
            reply = next(
                (item for item in detail["messages"] if item["id"] == aid), None
            )
            if reply and reply.get("status") == "completed":
                return reply
            if reply and reply.get("status") in {"failed", "cancelled"}:
                raise AssertionError(
                    (reply.get("structured_answer") or {}).get("error_code")
                    or reply["status"]
                )
            time.sleep(0.6)
        raise AssertionError("Answer exceeded 75 seconds")

    def xlsx_answer():
        reply = finish(
            xlsx,
            ask(
                xlsx,
                "Doanh thu Q1/2026 trong ô C2 của trang tính Q1 là bao nhiêu? Trích dẫn ô gốc.",
            ),
        )
        assert "120" in reply["body"]
        refs = reply.get("citations") or (reply.get("structured_answer") or {}).get(
            "evidence"
        )
        assert refs, "No source citation"
        sources = db(
            """SELECT b.item_ref FROM source_region_bindings b JOIN extraction_runs er ON er.id=b.extraction_run_id
                     WHERE er.document_version_id=%s AND er.scope='on_demand_source' AND er.status='completed'""",
            (xlsx["id"],),
        )
        # Version IDs can differ from logical document IDs under direct upload.
        if not sources:
            sources = db(
                """SELECT b.item_ref FROM source_region_bindings b JOIN extraction_runs er ON er.id=b.extraction_run_id
                           JOIN document_versions dv ON dv.id=er.document_version_id WHERE dv.document_id=%s AND er.scope='on_demand_source' AND er.status='completed'""",
                (xlsx["id"],),
            )
        assert sources, "Cell citation was not persisted"

    check(
        "Excel AI answer and persisted cell citation after migration 0022", xlsx_answer
    )

    def idempotency_cancel():
        key = str(uuid4())
        prompt = "Tóm tắt ngắn doanh thu của báo cáo và chỉ rõ nguồn."
        first = ask(pdf, prompt, key)
        second = ask(pdf, prompt, key)
        assert first["assistant_message"]["id"] == second["assistant_message"]["id"]
        request(
            a,
            "POST",
            f"/api/v1/sessions/{pdf['session_id']}/messages",
            expected=(409,),
            headers={"Idempotency-Key": key},
            json={"document_id": pdf["id"], "question": "Nội dung khác"},
        )
        aid = first["assistant_message"]["id"]
        jobs = request(a, "GET", "/api/v1/jobs?limit=100").json()["jobs"]
        job = next(
            item
            for item in jobs
            if item.get("payload", {}).get("assistant_message_id") == aid
        )
        request(b, "POST", f"/api/v1/jobs/{job['id']}/cancel", expected=(404,))
        request(a, "POST", f"/api/v1/jobs/{job['id']}/cancel")
        state = request(a, "GET", f"/api/v1/jobs/{job['id']}").json()["job"]
        assert state["status"] == "cancelled"
        rows = db(
            "SELECT m.status,m.content FROM messages m JOIN chats c ON c.id=m.chat_id WHERE m.id=%s AND c.owner_id=%s",
            (aid, owner),
        )
        assert (
            rows
            and rows[0]["status"] == "failed"
            and rows[0]["content"].startswith("Đã dừng")
        ), "Cancelled card not persisted"
        detail = request(a, "GET", f"/api/v1/sessions/{pdf['session_id']}").json()[
            "session"
        ]
        reply = next(item for item in detail["messages"] if item["id"] == aid)
        assert (
            reply["structured_answer"]["error_code"] == "ANSWER_CANCELLED"
        ), "Cancellation reason not structured"

    check(
        "idempotent ask, mismatched key rejection, foreign cancel and real cancellation",
        idempotency_cancel,
    )

    def rename_pdf():
        before = db(
            "SELECT v.storage_key FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE d.id=%s AND d.owner_id=%s",
            (pdf["id"], owner),
        )[0]["storage_key"]
        base = f"/api/v1/sessions/{pdf['session_id']}/documents/{pdf['id']}"
        request(a, "PATCH", base, json={"file_name": "Bao-cao-da-doi-ten.pdf"})
        assert (
            hashlib.sha256(request(a, "GET", base + "/file").content).hexdigest()
            == pdf["sha256"]
        )
        after = db(
            "SELECT v.storage_key,v.file_name FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE d.id=%s AND d.owner_id=%s",
            (pdf["id"], owner),
        )[0]
        assert (
            before == after["storage_key"]
            and after["file_name"] == "Bao-cao-da-doi-ten.pdf"
        )

    check(
        "rename document changes metadata and preserves original R2 bytes", rename_pdf
    )

    def csrf_check():
        request(
            a,
            "PATCH",
            f"/api/v1/projects/{pid}",
            expected=(403,),
            headers={"Origin": "https://untrusted.example.invalid"},
            json={"name": "Foreign origin must not change this project"},
        )

    check("reject foreign-origin library mutation", csrf_check)

    def folder_cycle():
        root = request(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(201,),
            json={"name": "API cycle " + uuid4().hex[:5]},
        ).json()["folder"]
        child = request(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(201,),
            json={"name": "Thư mục con", "parent_id": root["id"]},
        ).json()["folder"]
        request(
            a,
            "PATCH",
            f"/api/v1/folders/{root['id']}",
            expected=(422,),
            json={"parent_id": child["id"], "expected_version": 1},
        )
        contents = request(a, "GET", f"/api/v1/projects/{pid}/library").json()
        link = next(
            item for item in contents["documents"] if item["document_id"] == pdf["id"]
        )
        placed = request(
            a,
            "PATCH",
            f"/api/v1/projects/{pid}/documents/{pdf['id']}",
            json={"folder_id": child["id"], "expected_version": link["version"]},
        ).json()["document"]
        assert placed["folder_id"] == child["id"]
        archived = request(a, "DELETE", f"/api/v1/folders/{root['id']}").json()
        assert len(archived["archived_folder_ids"]) == 2
        session = request(a, "GET", f"/api/v1/sessions/{pdf['session_id']}").json()[
            "session"
        ]
        current = next(item for item in session["documents"] if item["id"] == pdf["id"])
        assert current["folder_id"] is None

    check(
        "folder cycle rejected; placement and subtree deletion preserve files",
        folder_cycle,
    )

    def archive_duplicate():
        content = Path(pdf["fixture"]).read_bytes()
        duplicate = request(
            a,
            "POST",
            f"/api/v1/projects/{pid}/documents",
            files={"file": (pdf["file_name"], content, "application/pdf")},
        ).json()
        did = duplicate["document"]["id"]
        sid = duplicate["session_id"]
        assert did != pdf["id"]
        row = db(
            "SELECT v.storage_key FROM document_versions v JOIN documents d ON d.id=v.document_id WHERE d.id=%s AND d.owner_id=%s",
            (did, owner),
        )[0]
        archived = request(
            a, "DELETE", f"/api/v1/sessions/{sid}/documents/{did}"
        ).json()
        assert archived["storage"] == "soft_deleted"
        work = db(
            "SELECT id,status FROM jobs WHERE owner_id=%s AND payload->>'document_id'=%s",
            (owner, did),
        )
        assert work and not any(
            item["status"] in {"queued", "running"} for item in work
        ), "Archived document still has active jobs"
        for item in work:
            request(a, "POST", f"/api/v1/jobs/{item['id']}/retry", expected=(409,))
        request(
            a, "GET", f"/api/v1/sessions/{sid}/documents/{did}/file", expected=(404,)
        )
        assert (
            db(
                "SELECT deleted_at FROM documents WHERE id=%s AND owner_id=%s",
                (did, owner),
            )[0]["deleted_at"]
            is not None
        )
        from dotenv import dotenv_values

        for key, value in dotenv_values(ROOT / ".env").items():
            if key.startswith("R2_") or key == "STORAGE_BACKEND":
                os.environ[key] = value or ""
        from report_qa.config import Settings
        from report_qa.infrastructure.object_storage import build_object_storage

        storage = build_object_storage(Settings.from_env())
        assert storage.head_object(
            row["storage_key"]
        ), "Archive unexpectedly purged immutable R2 original"
        assert (
            hashlib.sha256(
                request(
                    a,
                    "GET",
                    f"/api/v1/sessions/{pdf['session_id']}/documents/{pdf['id']}/file",
                ).content
            ).hexdigest()
            == pdf["sha256"]
        )

    check(
        "duplicate name creates independent document; archive persists and keeps R2 original",
        archive_duplicate,
    )

    def profile():
        request(
            a,
            "PATCH",
            "/api/v1/settings/profile",
            json={"display_name": "Minh An · SourceLens"},
        )
        assert (
            request(a, "GET", "/api/v1/auth/me").json()["user"]["display_name"]
            == "Minh An · SourceLens"
        )

    check("profile update persists", profile)
    summary = {
        "passed": sum(item["status"] == "passed" for item in checks),
        "failed": sum(item["status"] == "failed" for item in checks),
    }
    (OUT / "api-lifecycle-report.json").write_text(
        json.dumps(
            {
                "checks": checks,
                "requests": requests,
                "summary": summary,
                "started_at": started_at,
                "finished_at": datetime.now(timezone.utc).isoformat(),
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
