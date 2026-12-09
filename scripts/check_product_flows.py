"""Exercise the running QA backend through real HTTP, R2 uploads and AI jobs.

Requires scripts/start_product_qa.ps1 and its disposable localhost database.
Creates only synthetic example.invalid accounts/documents; never reads user files.
Artifacts/credentials stay under ignored runtime/product-qa/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runtime" / "product-qa"
BASE = "http://127.0.0.1:8000"
ORIGIN = "http://127.0.0.1:4173"
REPORT = {
    "started_at": datetime.now(timezone.utc).isoformat(),
    "steps": [],
    "requests": [],
    "documents": [],
    "environment": "localhost QA DB + configured real R2/AI",
}


def save_report():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "api-flow-report.json").write_text(
        json.dumps(REPORT, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def call(client, method, path, expected=(200,), **kwargs):
    start = time.perf_counter()
    response = client.request(method, path, **kwargs)
    elapsed = round((time.perf_counter() - start) * 1000, 2)
    REPORT["requests"].append(
        {
            "method": method,
            "path": path.split("?")[0],
            "status": response.status_code,
            "duration_ms": elapsed,
            "trace_id": response.headers.get("x-trace-id"),
        }
    )
    if response.status_code not in expected:
        try:
            detail = response.json().get("detail", {})
            code = (
                detail.get("code", "HTTP_ERROR")
                if isinstance(detail, dict)
                else "VALIDATION_ERROR"
            )
        except Exception:
            code = "NON_JSON_ERROR"
        raise AssertionError(
            f"{method} {path.split('?')[0]} -> {response.status_code} {code}"
        )
    return response, elapsed


def step(label, action):
    start = time.perf_counter()
    try:
        result = action()
        REPORT["steps"].append(
            {
                "name": label,
                "status": "passed",
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
            }
        )
        print(f"PASS {label}", flush=True)
        save_report()
        return result
    except Exception as error:
        # Exceptions contain stable codes/paths, never signed URLs or document contents.
        REPORT["steps"].append(
            {
                "name": label,
                "status": "failed",
                "error": str(error)[:260],
                "duration_ms": round((time.perf_counter() - start) * 1000, 2),
            }
        )
        print(f"FAIL {label}: {type(error).__name__}: {str(error)[:180]}", flush=True)
        save_report()
        return None


def client():
    return httpx.Client(base_url=BASE, timeout=60, headers={"Origin": ORIGIN})


def fixtures():
    import pymupdf as fitz
    from docx import Document
    from openpyxl import Workbook

    folder = OUT / "fixtures"
    folder.mkdir(parents=True, exist_ok=True)
    md = folder / "Ghi-chu-doanh-thu.md"
    md.write_text(
        "# Báo cáo Công ty Mộc Lam\n\nDoanh thu quý 1 năm 2026 là 120 tỷ đồng. Lợi nhuận là 45 tỷ đồng.\n\n| Chỉ tiêu | Q1/2025 | Q1/2026 |\n|---|---:|---:|\n| Doanh thu (tỷ đồng) | 100 | 120 |\n| Lợi nhuận (tỷ đồng) | 30 | 45 |\n",
        encoding="utf-8",
    )
    word = folder / "Bao-cao-quy.docx"
    doc = Document()
    doc.add_heading("Báo cáo quý 1 năm 2026", 0)
    doc.add_paragraph(
        "Công ty Mộc Lam ghi nhận doanh thu 120 tỷ đồng và lợi nhuận 45 tỷ đồng trong quý 1 năm 2026."
    )
    table = doc.add_table(rows=1, cols=3)
    for cell, text in zip(
        table.rows[0].cells, ["Chỉ tiêu (tỷ đồng)", "Q1/2025", "Q1/2026"]
    ):
        cell.text = text
    for values in [["Doanh thu", "100", "120"], ["Lợi nhuận", "30", "45"]]:
        for cell, text in zip(table.add_row().cells, values):
            cell.text = text
    doc.save(word)
    excel = folder / "So-lieu-quy.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "Q1"
    for values in [
        ["Chỉ tiêu (tỷ đồng)", "Q1/2025", "Q1/2026"],
        ["Doanh thu", 100, 120],
        ["Lợi nhuận", 30, 45],
        ["Tổng", 130, 165],
    ]:
        sheet.append(values)
    sheet["E8"] = "Ghi chú"
    sheet.merge_cells("E8:G8")
    sheet["F12"] = 0
    sheet["H20"] = "=SUM(C2:C3)"
    book.create_sheet("Ghi chú")["A1"] = "Đơn vị: tỷ đồng"
    book.save(excel)
    book.close()
    pdf = folder / "Bao-cao-doanh-thu.pdf"
    pdf_doc = fitz.open()
    page = pdf_doc.new_page()
    arial = Path("C:/Windows/Fonts/arial.ttf")
    name = "qa" if arial.exists() else "helv"
    if arial.exists():
        page.insert_font(fontname=name, fontfile=str(arial))
    lines = [
        "BÁO CÁO QUÝ 1/2026",
        "Công ty Mộc Lam",
        "Đơn vị: tỷ đồng",
        "Chỉ tiêu                   Q1/2025       Q1/2026",
        "Doanh thu                 100                 120",
        "Lợi nhuận                  30                   45",
        "Doanh thu quý 1 năm 2026 đạt 120 tỷ đồng.",
    ]
    for index, text in enumerate(lines):
        page.insert_text(
            (55, 75 + index * 38),
            text,
            fontname=name,
            fontsize=18 if index == 0 else 12,
        )
    pdf_doc.save(pdf)
    pdf_doc.close()
    return [pdf, md, word, excel]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-ai",
        action="store_true",
        help="Explicitly skip provider calls, recorded as skipped",
    )
    args = parser.parse_args()
    import psycopg
    from psycopg.rows import dict_row

    qa_values = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/qa-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    database_url = qa_values["DATABASE_URL"]
    uri = urlsplit(database_url)
    if uri.hostname != "127.0.0.1" or uri.path != "/sourcelens_qa":
        raise RuntimeError("Only disposable localhost QA database is allowed")
    return run_flows(database_url, no_ai=args.no_ai)


def run_flows(database_url, *, no_ai=False):
    """Internal harness; callers must validate their database/namespace first."""
    import psycopg
    from psycopg.rows import dict_row

    suffix = uuid4().hex[:10]
    credentials = {
        "email": f"qa-{suffix}@example.invalid",
        "password": "SourceLens-qa-2026!",
        "display_name": "Minh An · Demo",
    }
    a = client()
    b = client()
    registered = step(
        "register account A",
        lambda: call(
            a, "POST", "/api/v1/auth/register", expected=(201,), json=credentials
        )[0].json(),
    )
    if not registered:
        return 1
    owner = registered["user"]["id"]
    (OUT / "qa-account.json").write_text(
        json.dumps(credentials, ensure_ascii=False), encoding="utf-8"
    )
    step(
        "authenticated account persisted",
        lambda: call(a, "GET", "/api/v1/auth/me")[0].json()["user"]["id"] == owner
        or (_ for _ in ()).throw(AssertionError("Owner mismatch")),
    )
    step(
        "register account B",
        lambda: call(
            b,
            "POST",
            "/api/v1/auth/register",
            expected=(201,),
            json={
                **credentials,
                "email": f"other-{suffix}@example.invalid",
                "display_name": "Tài khoản độc lập",
            },
        ),
    )
    project = step(
        "create project",
        lambda: call(
            a,
            "POST",
            "/api/v1/projects",
            expected=(201,),
            json={"name": "Phân tích báo cáo " + suffix},
        )[0].json()["project"],
    )
    if not project:
        return 1
    pid = project["id"]
    root_folder = step(
        "create folder",
        lambda: call(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(201,),
            json={"name": "Báo cáo quý"},
        )[0].json()["folder"],
    )
    fid = root_folder["id"] if root_folder else None
    step(
        "reject foreign project read",
        lambda: call(b, "GET", f"/api/v1/projects/{pid}/library", expected=(404,)),
    )
    step(
        "reject blank folder name",
        lambda: call(
            a,
            "POST",
            f"/api/v1/projects/{pid}/folders",
            expected=(422,),
            json={"name": "   "},
        ),
    )
    capability = step(
        "direct upload worker readiness",
        lambda: call(a, "GET", "/api/v1/uploads/capability")[0].json(),
    )
    if not capability or not capability.get("enabled"):
        step(
            "direct upload enabled",
            lambda: (_ for _ in ()).throw(AssertionError("Direct upload unavailable")),
        )
        return 1
    for path in fixtures():
        extension = path.suffix.lower()
        mime = {
            ".pdf": "application/pdf",
            ".md": "text/markdown",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }[extension]

        def upload(path=path, mime=mime):
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            intent = call(
                a,
                "POST",
                f"/api/v1/projects/{pid}/uploads",
                expected=(201,),
                headers={"Idempotency-Key": str(uuid4())},
                json={
                    "file_name": path.name,
                    "byte_size": len(content),
                    "content_type": mime,
                    "client_sha256": digest,
                    "folder_id": fid,
                },
            )[0].json()
            signed = intent["upload"]
            preflight = httpx.options(
                signed["url"],
                headers={
                    "Origin": ORIGIN,
                    "Access-Control-Request-Method": "PUT",
                    "Access-Control-Request-Headers": "content-type",
                },
                timeout=20,
            )
            if preflight.headers.get("access-control-allow-origin") not in {
                ORIGIN,
                "*",
            }:
                raise AssertionError("R2 CORS does not allow the web origin")
            put = httpx.put(
                signed["url"], headers=signed["headers"], content=content, timeout=60
            )
            if put.status_code not in (200, 201, 204):
                raise AssertionError(f"R2 PUT HTTP {put.status_code}")
            call(
                a,
                "POST",
                f"/api/v1/uploads/{intent['upload_id']}/complete",
                expected=(200, 202),
                json={"attempt_no": intent["attempt_no"]},
            )
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                state = call(a, "GET", f"/api/v1/uploads/{intent['upload_id']}")[
                    0
                ].json()
                if state["status"] == "completed":
                    entry = {
                        "id": state["document"]["id"],
                        "session_id": state["session_id"],
                        "file_name": path.name,
                        "format": extension,
                        "sha256": digest,
                        "fixture": str(path),
                    }
                    REPORT["documents"].append(entry)
                    return entry
                if state["status"] in {"rejected", "failed", "cancelled", "expired"}:
                    raise AssertionError(state.get("error_code") or state["status"])
                time.sleep(0.5)
            raise AssertionError("Upload validation exceeded 90 seconds")

        doc = step(f"presigned R2 upload {extension}", upload)
        if not doc:
            continue
        base = f"/api/v1/sessions/{doc['session_id']}/documents/{doc['id']}"
        step(
            f"download original {extension}",
            lambda: hashlib.sha256(
                call(a, "GET", base + "/file")[0].content
            ).hexdigest()
            == doc["sha256"]
            or (_ for _ in ()).throw(AssertionError("Original bytes mismatch")),
        )
        step(
            f"deny cross-owner file {extension}",
            lambda: call(b, "GET", base + "/file", expected=(404,)),
        )

        def read_range():
            response = call(
                a,
                "GET",
                base + "/file",
                expected=(206,),
                headers={"Range": "bytes=0-31"},
            )[0]
            assert response.content == Path(doc["fixture"]).read_bytes()[:32]
            assert response.headers["content-range"].startswith("bytes 0-31/")
            call(
                a,
                "GET",
                base + "/file",
                expected=(416,),
                headers={"Range": "bytes=999999999-"},
            )

        step(f"original byte-range and invalid range {extension}", read_range)

        def wait_ready():
            deadline = time.monotonic() + 150
            while time.monotonic() < deadline:
                session = call(a, "GET", f"/api/v1/sessions/{doc['session_id']}")[
                    0
                ].json()["session"]
                current = next(
                    item for item in session["documents"] if item["id"] == doc["id"]
                )
                if current["extraction_status"] == "ready":
                    return current
                if current["extraction_status"] == "failed":
                    raise AssertionError(
                        current.get("extraction_error") or "Extraction failed"
                    )
                time.sleep(0.75)
            raise AssertionError("Document reading exceeded 150 seconds")

        current = step(f"worker reads {extension}", wait_ready)
        if not current:
            continue
        if extension != ".pdf":
            step(
                f"read native source {extension}",
                lambda: call(a, "GET", base + "/source"),
            )
        else:
            step("read PDF evidence", lambda: call(a, "GET", base + "/evidences"))
        if extension == ".xlsx":
            step(
                "read Excel sparse and merged cells",
                lambda: call(a, "GET", base + "/sheets/Q1/range?cell_range=A1:H20"),
            )
        if not no_ai:

            def ask():
                prompt = "Doanh thu quý 1 năm 2026 là bao nhiêu? Trích dẫn đúng căn cứ."
                accepted = call(
                    a,
                    "POST",
                    f"/api/v1/sessions/{doc['session_id']}/messages",
                    expected=(200, 202),
                    headers={"Idempotency-Key": str(uuid4())},
                    json={"document_id": doc["id"], "question": prompt},
                )[0].json()
                aid = accepted["assistant_message"]["id"]
                deadline = time.monotonic() + 75
                while time.monotonic() < deadline:
                    detail = call(a, "GET", f"/api/v1/sessions/{doc['session_id']}")[
                        0
                    ].json()["session"]
                    reply = next(
                        (m for m in detail["messages"] if m["id"] == aid), None
                    )
                    if reply and reply.get("status") in {"failed", "cancelled"}:
                        raise AssertionError(
                            reply.get("error_code")
                            or (reply.get("structured_answer") or {}).get("error_code")
                            or reply.get("status")
                        )
                    if reply and reply.get("status") == "completed":
                        if "120" not in reply.get("body", ""):
                            raise AssertionError("Expected revenue value 120 is absent")
                        evidence = reply.get("citations") or (
                            reply.get("structured_answer") or {}
                        ).get("evidence")
                        if not evidence:
                            raise AssertionError("Answer has no source references")
                        return {"assistant_id": aid, "citations": len(evidence)}
                    time.sleep(0.8)
                raise AssertionError("AI job exceeded 75 seconds")

            step(f"live AI answer with citation {extension}", ask)
        else:
            REPORT["steps"].append(
                {
                    "name": f"live AI {extension}",
                    "status": "skipped",
                    "reason": "--no-ai",
                }
            )

        def check_rows():
            with psycopg.connect(database_url, row_factory=dict_row) as conn:
                row = conn.execute(
                    """SELECT d.owner_id,d.deleted_at,v.file_hash,v.storage_key,pd.folder_id
                    FROM documents d JOIN document_versions v ON v.document_id=d.id JOIN project_documents pd ON pd.document_id=d.id
                    WHERE d.id=%s AND d.owner_id=%s""",
                    (doc["id"], owner),
                ).fetchone()
                assert (
                    row
                    and row["file_hash"] == doc["sha256"]
                    and str(row["folder_id"]) == fid
                )
                assert row["deleted_at"] is None
                return True

        step(f"PostgreSQL persisted metadata {extension}", check_rows)
    step(
        "rename folder",
        lambda: call(
            a,
            "PATCH",
            f"/api/v1/folders/{fid}",
            json={"name": "Báo cáo đã rà soát", "expected_version": 1},
        ),
    )
    step(
        "reject stale folder rename",
        lambda: call(
            a,
            "PATCH",
            f"/api/v1/folders/{fid}",
            expected=(409,),
            json={"name": "Old edit", "expected_version": 1},
        ),
    )
    step(
        "save preferences",
        lambda: call(
            a,
            "PATCH",
            "/api/v1/settings/preferences",
            json={
                "theme": "dark",
                "locale": "vi-VN",
                "default_answer_style": "grounded",
            },
        ),
    )
    fresh = client()
    step(
        "new login session",
        lambda: call(
            fresh,
            "POST",
            "/api/v1/auth/login",
            json={"email": credentials["email"], "password": credentials["password"]},
        ),
    )
    step(
        "preferences survive new login",
        lambda: call(fresh, "GET", "/api/v1/settings/preferences")[0].json()[
            "preferences"
        ]["theme"]
        == "dark"
        or (_ for _ in ()).throw(AssertionError("Preferences not persisted")),
    )
    sessions = step(
        "list account devices",
        lambda: call(a, "GET", "/api/v1/auth/sessions")[0].json()["sessions"],
    )
    other = next((item for item in sessions or [] if not item["current"]), None)
    if other:
        step(
            "revoke another session",
            lambda: call(a, "DELETE", f"/api/v1/auth/sessions/{other['id']}"),
        )
        step(
            "revoked cookie cannot access account",
            lambda: call(fresh, "GET", "/api/v1/auth/me", expected=(401,)),
        )
    step("logout", lambda: call(a, "POST", "/api/v1/auth/logout"))
    step(
        "logout invalidates cookie",
        lambda: call(a, "GET", "/api/v1/auth/me", expected=(401,)),
    )
    failed = [item for item in REPORT["steps"] if item["status"] == "failed"]
    REPORT["summary"] = {
        "passed": sum(item["status"] == "passed" for item in REPORT["steps"]),
        "failed": len(failed),
        "skipped": sum(item["status"] == "skipped" for item in REPORT["steps"]),
    }
    REPORT["finished_at"] = datetime.now(timezone.utc).isoformat()
    save_report()
    print(json.dumps(REPORT["summary"]), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
