"""A guest archives a mock Markdown document, signs into an account, then restores it."""

from __future__ import annotations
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
    account = json.loads((OUT / "qa-account.json").read_text(encoding="utf-8"))
    checks = []

    def passed(name):
        checks.append({"name": name, "status": "passed"})
        print("PASS " + name, flush=True)

    try:
        with httpx.Client(
            base_url="http://127.0.0.1:8000",
            timeout=45,
            headers={"Origin": "http://127.0.0.1:4173"},
        ) as client:
            guest = request(
                client, "POST", "/api/v1/auth/guest", expected=(201,)
            ).json()["user"]["id"]
            pid = next(
                p["id"]
                for p in request(client, "GET", "/api/v1/projects").json()["projects"]
                if p["name"] == "Báo cáo của tôi"
            )
            content = "# Ghi chú thử nghiệm\n\nDoanh thu quý 1 năm 2026 là 120 tỷ đồng.\n".encode(
                "utf-8"
            )
            upload = request(
                client,
                "POST",
                f"/api/v1/projects/{pid}/documents",
                files={"file": ("Guest-khoi-phuc.md", content, "text/markdown")},
            ).json()
            sid, did = upload["session_id"], upload["document"]["id"]
            base = f"/api/v1/sessions/{sid}/documents/{did}"
            request(client, "DELETE", base)
            item = next(
                x
                for x in request(client, "GET", "/api/v1/trash?kind=document").json()[
                    "items"
                ]
                if x["resource_id"] == did
            )
            passed("guest uploads and archives a synthetic Markdown document")
            signed = request(
                client,
                "POST",
                "/api/v1/auth/login",
                json={"email": account["email"], "password": account["password"]},
            ).json()
            assert not signed["adopt_failed"] and signed["user"]["id"] != guest
            owner = signed["user"]["id"]
            item = next(
                x
                for x in request(client, "GET", "/api/v1/trash?kind=document").json()[
                    "items"
                ]
                if x["resource_id"] == did
            )
            assert item["blocked_by"] is None and item["context"]["project_id"] != pid
            passed(
                "sign-in transfers archive ownership and remaps the default-project context"
            )
            request(
                client, "POST", f"/api/v1/trash/{item['operation_id']}/restore", json={}
            )
            assert (
                hashlib.sha256(request(client, "GET", base + "/file").content).digest()
                == hashlib.sha256(content).digest()
            )
            with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
                row = conn.execute(
                    "SELECT owner_id,deleted_at FROM documents WHERE id=%s", (did,)
                ).fetchone()
                assert str(row["owner_id"]) == owner and row["deleted_at"] is None
                chat = conn.execute(
                    "SELECT owner_id,deleted_at FROM chats WHERE id=%s", (sid,)
                ).fetchone()
                assert str(chat["owner_id"]) == owner and chat["deleted_at"] is None
                operation = conn.execute(
                    "SELECT owner_id,restored_at FROM archive_operations WHERE id=%s",
                    (item["operation_id"],),
                ).fetchone()
                assert (
                    str(operation["owner_id"]) == owner
                    and operation["restored_at"] is not None
                )
            passed(
                "restored source hash and chat context persist under the account owner"
            )
    except Exception as error:
        checks.append(
            {
                "name": "guest archive adoption",
                "status": "failed",
                "error": str(error)[:240],
            }
        )
        print("FAIL guest archive adoption: " + str(error)[:240], flush=True)
    summary = {s: sum(c["status"] == s for c in checks) for s in ("passed", "failed")}
    (OUT / "api-guest-recovery-report.json").write_text(
        json.dumps(
            {"checks": checks, "requests": requests, "summary": summary},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(json.dumps(summary), flush=True)
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
