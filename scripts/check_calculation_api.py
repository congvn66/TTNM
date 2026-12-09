"""Verify a real AI-selected Python calculation and its persisted evidence revisions."""

from __future__ import annotations
import json
import re
import time
from decimal import Decimal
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

    values = dict(
        line.split("=", 1)
        for line in (ROOT / "runtime/qa-db.env")
        .read_text(encoding="utf-8")
        .splitlines()
        if "=" in line
    )
    target = urlsplit(values["DATABASE_URL"])
    assert target.hostname == "127.0.0.1" and target.path == "/sourcelens_qa"
    c = json.loads((OUT / "qa-account.json").read_text(encoding="utf-8"))
    doc = next(
        d
        for d in json.loads((OUT / "api-flow-report.json").read_text(encoding="utf-8"))[
            "documents"
        ]
        if d["format"] == ".pdf"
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
        json={"email": c["email"], "password": c["password"]},
    )
    checks = []
    started = time.perf_counter()
    try:
        accepted = request(
            client,
            "POST",
            f"/api/v1/sessions/{doc['session_id']}/messages",
            expected=(200, 202),
            headers={"Idempotency-Key": str(uuid4())},
            json={
                "document_id": doc["id"],
                "question": "Doanh thu quý 1/2026 tăng bao nhiêu phần trăm so với quý 1/2025? Dùng số liệu hiện tại của cuộc trò chuyện và tính bằng Python.",
            },
        ).json()
        aid = accepted["assistant_message"]["id"]
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            detail = request(
                client, "GET", f"/api/v1/sessions/{doc['session_id']}"
            ).json()["session"]
            reply = next(m for m in detail["messages"] if m["id"] == aid)
            if reply["status"] == "completed":
                break
            if reply["status"] == "failed":
                raise AssertionError(
                    (reply.get("structured_answer") or {}).get("error_code")
                    or "ANSWER_FAILED"
                )
            time.sleep(0.6)
        assert reply["status"] == "completed", "Calculation job exceeded its budget"
        assert re.search(
            r"(?<!\d)20(?:[,.]0+)?\s*%", reply["body"]
        ), "Answer does not show the expected 20% growth"
        formulas = (reply.get("structured_answer") or {}).get("formulas") or []
        assert any(
            f.get("name") == "Python"
            and "value(" in f.get("expression", "")
            and f.get("calculation", {}).get("status") == "succeeded"
            for f in formulas
        ), "No executed Python provenance"
        numbers = [
            Decimal(str(row["value"]))
            for f in formulas
            for row in f.get("result_rows", [])
            if row.get("value") is not None
        ]
        assert any(
            value in {Decimal("20"), Decimal("0.2")} for value in numbers
        ), "Program output is not 20%"
        assert not any(
            f.get("manual_numbers") for f in formulas
        ), "Calculation typed a report value instead of using evidence keys"
        with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
            inputs = conn.execute(
                """SELECT er.numeric_value::text AS value FROM answer_inputs ai JOIN answer_revisions ar ON ar.id=ai.answer_revision_id
                       JOIN evidence_revisions er ON er.id=ai.evidence_revision_id WHERE ar.message_id=%s AND ar.chat_id=%s""",
                (aid, doc["session_id"]),
            ).fetchall()
            assert {"100", "120"} <= {
                item["value"] for item in inputs
            }, "Both exact input revisions were not persisted"
        checks.append(
            {
                "name": "AI selects Python; 100 to 120 produces 20% with exact stored input revisions",
                "status": "passed",
            }
        )
        print(
            "PASS deterministic growth calculation, citations and persisted revisions",
            flush=True,
        )
    except Exception as error:
        checks.append(
            {
                "name": "deterministic growth acceptance",
                "status": "failed",
                "error": str(error)[:240],
            }
        )
        print("FAIL calculation: " + str(error)[:240], flush=True)
    summary = {
        "passed": sum(c["status"] == "passed" for c in checks),
        "failed": sum(c["status"] == "failed" for c in checks),
    }
    (OUT / "api-calculation-report.json").write_text(
        json.dumps(
            {
                "checks": checks,
                "requests": requests,
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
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
