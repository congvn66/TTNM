"""Verify correction/history/answer provenance via the real QA HTTP API and PostgreSQL.
Only the synthetic PDF/account created by check_product_flows.py is touched.
Current-value answers and immutable history are verified separately; free-text
AI comparison of original vs edited numbers is not certified by this test.
"""

from __future__ import annotations
import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
from check_product_lifecycle import request, requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runtime/product-qa"


def main():
    import psycopg
    from psycopg.rows import dict_row

    credentials = json.loads((OUT / "qa-account.json").read_text(encoding="utf-8"))
    doc = next(
        item
        for item in json.loads(
            (OUT / "api-flow-report.json").read_text(encoding="utf-8")
        )["documents"]
        if item["format"] == ".pdf"
    )
    values = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/qa-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    assert (
        urlsplit(values["DATABASE_URL"]).hostname == "127.0.0.1"
        and urlsplit(values["DATABASE_URL"]).path == "/sourcelens_qa"
    )
    client = httpx.Client(
        base_url="http://127.0.0.1:8000",
        timeout=45,
        headers={"Origin": "http://127.0.0.1:4173"},
    )
    request(
        client,
        "POST",
        "/api/v1/auth/login",
        json={"email": credentials["email"], "password": credentials["password"]},
    )
    base = f"/api/v1/sessions/{doc['session_id']}/documents/{doc['id']}"
    checks = []
    edited = False
    key = None
    started_at = datetime.now(timezone.utc).isoformat()

    def passed(label):
        checks.append({"name": label, "status": "passed"})
        print("PASS " + label, flush=True)

    def reply_for(question):
        result = request(
            client,
            "POST",
            f"/api/v1/sessions/{doc['session_id']}/messages",
            expected=(200, 202),
            headers={"Idempotency-Key": str(uuid4())},
            json={"document_id": doc["id"], "question": question},
        ).json()
        aid = result["assistant_message"]["id"]
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            session = request(
                client, "GET", f"/api/v1/sessions/{doc['session_id']}"
            ).json()["session"]
            reply = next(item for item in session["messages"] if item["id"] == aid)
            if reply.get("status") == "completed":
                return reply
            if reply.get("status") == "failed":
                raise AssertionError(
                    (reply.get("structured_answer") or {}).get("error_code")
                    or "ANSWER_FAILED"
                )
            time.sleep(0.6)
        raise AssertionError("AI_TIMEOUT")

    try:
        rows = request(client, "GET", base + "/evidences").json()["evidences"]
        item = next(
            item for item in rows if str(item.get("current_numeric_value")) == "100"
        )
        key = item["evidence_key"]
        before = request(client, "GET", base + f"/evidences/{key}/revisions").json()
        assert str(before["original_numeric_value"]) == "100"
        old = reply_for(
            "Doanh thu quý 1 năm 2025 là bao nhiêu? Dùng số liệu đang áp dụng trong cuộc trò chuyện."
        )
        assert re.search(
            r"(?<!\d)100(?!\d)", old["body"]
        ), "Original answer did not use 100"
        passed("AI answer uses original value 100")
        update = request(
            client,
            "POST",
            base + f"/evidences/{key}/revisions",
            json={
                "numeric_value": "110",
                "reason": "Kiểm thử sửa số liệu trong phiên",
                "expected_revision_id": before["current_revision_id"],
            },
        ).json()
        edited = True
        assert (
            update["revision"]["old_numeric_value"] == "100"
            and update["revision"]["numeric_value"] == "110"
        )
        history = request(client, "GET", base + f"/evidences/{key}/revisions").json()
        assert (
            history["original_numeric_value"] == "100"
            and history["revisions"][-1]["numeric_value"] == "110"
        )
        passed(
            "correction preserves original, old and new values with appended history"
        )
        request(
            client,
            "POST",
            base + f"/evidences/{key}/revisions",
            expected=(409,),
            json={
                "numeric_value": "115",
                "reason": "Stale write",
                "expected_revision_id": before["current_revision_id"],
            },
        )
        passed("stale revision cannot overwrite the new value")
        with psycopg.connect(
            values["DATABASE_URL"], row_factory=dict_row
        ) as connection:
            inputs = connection.execute(
                """SELECT er.numeric_value::text AS value FROM answer_inputs ai
                JOIN answer_revisions ar ON ar.id=ai.answer_revision_id JOIN evidence_revisions er ON er.id=ai.evidence_revision_id
                WHERE ar.message_id=%s AND ar.chat_id=%s""",
                (old["id"], doc["session_id"]),
            ).fetchall()
            assert any(
                item["value"] == "100" for item in inputs
            ), "Original answer lacks its exact input revision"
        passed(
            "old answer still references the exact original 100 revision in PostgreSQL"
        )
        new = reply_for(
            "Doanh thu quý 1 năm 2025 hiện đang áp dụng trong cuộc trò chuyện là bao nhiêu? Chỉ nêu giá trị hiện tại đã sửa và dẫn căn cứ, không nhắc lại số gốc."
        )
        assert re.search(
            r"(?<!\d)110(?!\d)", new["body"]
        ), "New answer ignored the corrected value"
        passed("new AI answer uses corrected value 110")
        with psycopg.connect(
            values["DATABASE_URL"], row_factory=dict_row
        ) as connection:
            inputs = connection.execute(
                """SELECT ai.evidence_revision_id,er.numeric_value::text AS value FROM answer_inputs ai
                JOIN answer_revisions ar ON ar.id=ai.answer_revision_id JOIN evidence_revisions er ON er.id=ai.evidence_revision_id
                WHERE ar.message_id=%s AND ar.chat_id=%s""",
                (new["id"], doc["session_id"]),
            ).fetchall()
            assert any(
                str(item["evidence_revision_id"]) == history["current_revision_id"]
                and item["value"] == "110"
                for item in inputs
            )
        passed("new answer references the exact corrected 110 revision in PostgreSQL")
        restored = request(
            client,
            "POST",
            base + f"/evidences/{key}/revisions",
            json={
                "numeric_value": "100",
                "reason": "Khôi phục số gốc sau kiểm thử",
                "expected_revision_id": history["current_revision_id"],
            },
        ).json()
        edited = False
        assert restored["revision"]["id"] != before["current_revision_id"]
        history = request(client, "GET", base + f"/evidences/{key}/revisions").json()
        assert [item["numeric_value"] for item in history["revisions"]][-3:] == [
            "100",
            "110",
            "100",
        ]
        passed("restoring 100 adds a third revision instead of reusing the first")
        assert (
            hashlib.sha256(request(client, "GET", base + "/file").content).hexdigest()
            == doc["sha256"]
        )
        passed("original PDF bytes on R2 remain unchanged after correction and restore")
    except Exception as error:
        checks.append(
            {
                "name": "revision acceptance",
                "status": "failed",
                "error": str(error)[:220],
            }
        )
        print("FAIL revision acceptance: " + str(error)[:220], flush=True)
    finally:
        if edited and key:
            current = request(
                client, "GET", base + f"/evidences/{key}/revisions"
            ).json()
            if current["revisions"][-1]["numeric_value"] != "100":
                request(
                    client,
                    "POST",
                    base + f"/evidences/{key}/revisions",
                    json={
                        "numeric_value": "100",
                        "reason": "Khôi phục fixture sau kiểm thử",
                        "expected_revision_id": current["current_revision_id"],
                    },
                )
        summary = {
            "passed": sum(item["status"] == "passed" for item in checks),
            "failed": sum(item["status"] == "failed" for item in checks),
        }
        (OUT / "api-revision-report.json").write_text(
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
