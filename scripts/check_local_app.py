"""Exercise the running localhost stack, then verify its data after a restart."""

from __future__ import annotations
import argparse, hashlib, io, json, secrets, sys, time
from pathlib import Path
from uuid import uuid4
import httpx
from docx import Document
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "runtime/local/smoke-account.json"
REPORT = ROOT / "runtime/local/smoke-report.json"
BASE = "http://127.0.0.1:4173"
HEADERS = {"Origin": BASE}
results = []


def call(client, method, path, *, expected=200, **kwargs):
    started = time.perf_counter()
    response = client.request(method, path, **kwargs)
    elapsed = round((time.perf_counter() - started) * 1000, 2)
    assert response.status_code in (
        (expected,) if isinstance(expected, int) else expected
    ), (method, path, response.status_code, response.text[:600])
    results.append(
        {"method": method, "path": path, "status": response.status_code, "ms": elapsed}
    )
    return response


def login(client, state):
    call(
        client,
        "POST",
        "/api/v1/auth/login",
        json={"email": state["email"], "password": state["password"]},
    )


def client():
    return httpx.Client(base_url=BASE, headers=HEADERS, timeout=90)


def wait_readings(c, sid, count):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        docs = call(c, "GET", f"/api/v1/sessions/{sid}").json()["session"]["documents"]
        failed = [d for d in docs if d["extraction_status"] == "failed"]
        assert not failed, [(d["file_name"], d.get("extraction_error")) for d in failed]
        if len(docs) == count and all(d["extraction_status"] == "ready" for d in docs):
            return docs
        time.sleep(1)
    raise AssertionError("Document workers did not finish within 180 seconds")


def samples():
    doc = Document()
    doc.add_heading("Báo cáo quý", 0)
    doc.add_paragraph(
        "Doanh thu quý 1 là 120 triệu đồng. Doanh thu quý 2 là 150 triệu đồng."
    )
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Kỳ"
    table.rows[0].cells[1].text = "Doanh thu"
    for period, value in [("Quý 1", "120"), ("Quý 2", "150")]:
        cells = table.add_row().cells
        cells[0].text = period
        cells[1].text = value
    b = io.BytesIO()
    doc.save(b)
    wb = Workbook()
    ws = wb.active
    ws.title = "Doanh thu"
    ws.append(["Kỳ", "Doanh thu (triệu đồng)"])
    ws.append(["Quý 1", 120])
    ws.append(["Quý 2", 150])
    ws["B3"].number_format = "#,##0.00"
    x = io.BytesIO()
    wb.save(x)
    return [
        (
            "Bao-cao.md",
            "# Báo cáo quý\n\nĐơn vị: triệu đồng.\n\n| Kỳ | Doanh thu |\n|---|---:|\n| Quý 1 | 120 |\n| Quý 2 | 150 |\n".encode(),
            "text/markdown",
        ),
        (
            "Bao-cao.docx",
            b.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        (
            "Bao-cao.xlsx",
            x.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
        (
            "Huong-lua.pdf",
            (ROOT / "apps/web/public/samples/bao-cao-mau-huong-lua.pdf").read_bytes(),
            "application/pdf",
        ),
    ]


def create(skip_ai=False):
    state = {
        "email": f"local-{uuid4().hex[:8]}@example.com",
        "password": secrets.token_urlsafe(24),
        "display_name": "SourceLens Local",
    }
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state), encoding="utf8")
    with client() as c:
        health = call(c, "GET", "/health").json()
        assert (
            health["database"]["database"] == "sourcelens"
            and health["database"]["status"] == "ok"
        )
        assert health["storage"]["backend"] == "local"
        call(c, "POST", "/api/v1/auth/register", expected=201, json=state)
        call(c, "GET", "/api/v1/auth/me")
        call(
            c,
            "PATCH",
            "/api/v1/settings/profile",
            json={"display_name": "Kiểm tra Local"},
        )
        call(
            c,
            "PATCH",
            "/api/v1/settings/preferences",
            json={
                "theme": "dark",
                "locale": "vi-VN",
                "default_answer_style": "grounded",
            },
        )
        project = call(
            c, "POST", "/api/v1/projects", expected=201, json={"name": "Báo cáo local"}
        ).json()
        pid = project.get("id") or project.get("project", {}).get("id")
        assert pid, project
        call(
            c, "PATCH", f"/api/v1/projects/{pid}", json={"name": "Báo cáo đã cập nhật"}
        )
        session = call(
            c,
            "POST",
            "/api/v1/sessions",
            expected=200,
            json={"title": "Kiểm tra tài liệu"},
        ).json()
        sid = session["session"]["id"]
        state.update(session_id=sid, project_id=pid)
        call(c, "PATCH", f"/api/v1/sessions/{sid}/project", json={"project_id": pid})
        state["documents"] = []
        for name, blob, mime in samples():
            response = call(
                c,
                "POST",
                f"/api/v1/sessions/{sid}/documents",
                expected=(200, 201, 202),
                files={"file": (name, blob, mime)},
            ).json()
            document = response.get("document", response)
            assert document.get("id"), response
            state["documents"].append(
                {
                    "id": document["id"],
                    "sha256": hashlib.sha256(blob).hexdigest(),
                    "name": name,
                    "format": document["source_format"],
                }
            )
        STATE.write_text(json.dumps(state), encoding="utf8")
        docs = wait_readings(c, sid, 4)
        for d in state["documents"]:
            raw = call(c, "GET", f"/api/v1/sessions/{sid}/documents/{d['id']}/file")
            assert hashlib.sha256(raw.content).hexdigest() == d["sha256"]
            source = call(
                c, "GET", f"/api/v1/sessions/{sid}/documents/{d['id']}/source"
            ).json()
            assert source, d["format"]
        md = next(d for d in state["documents"] if d["format"] == "markdown")
        call(
            c,
            "PATCH",
            f"/api/v1/sessions/{sid}/documents/{md['id']}",
            json={"file_name": "Doanh-thu.md"},
        )
        call(c, "GET", f"/api/v1/sessions/{sid}")
        # A different account must not be able to read source bytes or session metadata.
        with client() as other:
            call(
                other,
                "POST",
                "/api/v1/auth/register",
                expected=201,
                json={
                    "email": f"other-{uuid4().hex[:8]}@example.com",
                    "password": secrets.token_urlsafe(24),
                    "display_name": "Other owner",
                },
            )
            call(other, "GET", f"/api/v1/sessions/{sid}", expected=404)
            call(
                other,
                "GET",
                f"/api/v1/sessions/{sid}/documents/{md['id']}/file",
                expected=404,
            )
        if not skip_ai:
            started = time.perf_counter()
            answer = call(
                c,
                "POST",
                f"/api/v1/sessions/{sid}/messages",
                expected=(200, 202),
                headers={**HEADERS, "Idempotency-Key": str(uuid4())},
                json={
                    "document_id": md["id"],
                    "question": "Doanh thu quý 2 là bao nhiêu?",
                },
            ).json()
            message = answer["assistant_message"]
            message_id = message["id"]
            deadline = time.monotonic() + 100
            while (
                message.get("status") in {"queued", "processing", "running", "pending"}
                and time.monotonic() < deadline
            ):
                time.sleep(1)
                all_messages = call(c, "GET", f"/api/v1/sessions/{sid}").json()[
                    "session"
                ]["messages"]
                message = next(m for m in all_messages if m["id"] == message_id)
            assert message.get("status") == "completed", message
            assert "150" in message.get("body", ""), message.get("body")
            assert message.get("citations"), message
            state["assistant_id"] = message_id
            results.append(
                {
                    "check": "AI answer + citations",
                    "ms": round((time.perf_counter() - started) * 1000, 2),
                }
            )
        call(
            c,
            "DELETE",
            f"/api/v1/sessions/{sid}/documents/{md['id']}",
            expected=(200, 204),
        )
        trash = call(c, "GET", "/api/v1/trash").json()["items"]
        item = next(t for t in trash if t["resource_id"] == md["id"])
        call(c, "POST", f"/api/v1/trash/{item['operation_id']}/restore", json={})
        call(c, "POST", "/api/v1/auth/logout")
        login(c, state)
        call(c, "GET", f"/api/v1/sessions/{sid}")
    STATE.write_text(json.dumps(state), encoding="utf8")
    REPORT.write_text(
        json.dumps(
            {
                "phase": "before_restart",
                "ai_status": "skipped" if skip_ai else "passed",
                "checks": results,
                "documents_ready": len(docs),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf8",
    )
    print(
        json.dumps(
            {
                "status": "passed",
                "requests": len(results),
                "documents": len(docs),
                "state": "runtime/local/smoke-account.json",
            }
        )
    )


def verify():
    state = json.loads(STATE.read_text(encoding="utf8"))
    with client() as c:
        login(c, state)
        preferences = call(c, "GET", "/api/v1/settings/preferences").json()[
            "preferences"
        ]
        assert preferences.get("theme") == "dark", preferences
        profile = call(c, "GET", "/api/v1/settings/profile").json()
        assert "Kiểm tra Local" in json.dumps(profile, ensure_ascii=False), profile
        data = call(c, "GET", f"/api/v1/sessions/{state['session_id']}").json()[
            "session"
        ]
        assert len(data["documents"]) == 4 and all(
            d["extraction_status"] == "ready" for d in data["documents"]
        )
        if state.get("assistant_id"):
            assert any(
                m["id"] == state["assistant_id"] and "150" in m.get("body", "")
                for m in data["messages"]
            )
        for d in state["documents"]:
            raw = call(
                c,
                "GET",
                f"/api/v1/sessions/{state['session_id']}/documents/{d['id']}/file",
            )
            assert hashlib.sha256(raw.content).hexdigest() == d["sha256"]
    previous = json.loads(REPORT.read_text(encoding="utf8"))
    previous.update(
        after_restart={"status": "passed", "checks": results, "hashes_verified": 4}
    )
    REPORT.write_text(
        json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(
        json.dumps({"status": "passed", "phase": "after_restart", "hashes_verified": 4})
    )


def ask_existing():
    state = json.loads(STATE.read_text(encoding="utf8"))
    with client() as c:
        login(c, state)
        doc = next(d for d in state["documents"] if d["format"] == "markdown")
        started = time.perf_counter()
        result = call(
            c,
            "POST",
            f"/api/v1/sessions/{state['session_id']}/messages",
            expected=(200, 202),
            headers={**HEADERS, "Idempotency-Key": str(uuid4())},
            json={
                "document_id": doc["id"],
                "question": "Doanh thu quý 2 là bao nhiêu?",
            },
        ).json()
        message = result["assistant_message"]
        deadline = time.monotonic() + 100
        while (
            message.get("status") in {"queued", "processing", "running", "pending"}
            and time.monotonic() < deadline
        ):
            time.sleep(1)
            data = call(c, "GET", f"/api/v1/sessions/{state['session_id']}").json()[
                "session"
            ]
            message = next(m for m in data["messages"] if m["id"] == message["id"])
        passed = (
            message.get("status") == "completed"
            and "150" in message.get("body", "")
            and bool(message.get("citations"))
        )
        record = {
            "status": "passed" if passed else "failed",
            "ms": round((time.perf_counter() - started) * 1000, 2),
            "citations": len(message.get("citations") or []),
            "error_code": (message.get("structured_answer") or {}).get("error_code"),
        }
        report = json.loads(REPORT.read_text(encoding="utf8"))
        report["ai"] = record
        report["ai_status"] = record["status"]
        REPORT.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
        )
        if passed:
            state["assistant_id"] = message["id"]
            STATE.write_text(json.dumps(state), encoding="utf8")
        print(json.dumps(record))
        if not passed:
            raise SystemExit(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--skip-ai", action="store_true")
    parser.add_argument(
        "--ask", action="store_true", help="Ask using the existing local smoke account"
    )
    args = parser.parse_args()
    ask_existing() if args.ask else verify() if args.verify else create(args.skip_ai)
