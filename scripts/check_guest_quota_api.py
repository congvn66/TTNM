"""Direct API quota preflight, reservation cancellation and compatibility upload checks."""

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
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
    u = urlsplit(values["DATABASE_URL"])
    assert u.hostname == "127.0.0.1" and u.path == "/sourcelens_qa"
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
        ) as c:
            owner = request(c, "POST", "/api/v1/auth/guest", expected=(201,)).json()[
                "user"
            ]["id"]
            project = request(
                c,
                "POST",
                "/api/v1/projects",
                expected=(201,),
                json={"name": "Quota QA " + uuid4().hex[:6]},
            ).json()["project"]["id"]
            intents = []
            for i in range(3):
                body = request(
                    c,
                    "POST",
                    f"/api/v1/projects/{project}/uploads",
                    expected=(201,),
                    headers={"Idempotency-Key": str(uuid4())},
                    json={
                        "file_name": f"reserved-{i}.md",
                        "byte_size": 20,
                        "content_type": "text/markdown",
                    },
                ).json()
                intents.append(body["upload_id"])
            passed(
                "three direct intents reserve the guest quota without transferring any bytes"
            )
            content = "# Mock quota probe\nNo private content.\n".encode()
            failure = request(
                c,
                "POST",
                f"/api/v1/projects/{project}/documents",
                expected=(429,),
                files={"file": ("quota-probe.md", content, "text/markdown")},
            ).json()
            assert failure["detail"]["code"] == "GUEST_UPLOAD_LIMIT"
            with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
                assert (
                    conn.execute(
                        "SELECT count(*) AS n FROM documents WHERE owner_id=%s",
                        (owner,),
                    ).fetchone()["n"]
                    == 0
                )
            passed(
                "compatibility upload refuses reserved quota before storage and writes no document"
            )
            request(c, "DELETE", f"/api/v1/projects/{project}?include_documents=true")
            with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
                assert all(
                    r["status"] == "cancelled"
                    for r in conn.execute(
                        "SELECT status FROM upload_intents WHERE id=ANY(%s::uuid[])",
                        (intents,),
                    )
                )
            passed("archiving the project cancels all reservations in one transaction")
            request(
                c,
                "POST",
                "/api/v1/auth/login",
                json={"email": account["email"], "password": account["password"]},
            )
            upload = request(
                c,
                "POST",
                "/api/v1/documents/uploads",
                files={"file": ("compatibility.md", content, "text/markdown")},
            ).json()["upload"]
            assert (
                "/api/v1/sessions/" in upload["file_url"]
                and "legacy-upload" not in upload["file_url"]
            )
            assert (
                hashlib.sha256(request(c, "GET", upload["file_url"]).content).digest()
                == hashlib.sha256(content).digest()
            )
            passed(
                "legacy upload delegates to the valid UUID session flow and original download works"
            )
    except Exception as error:
        checks.append(
            {
                "name": "guest quota API acceptance",
                "status": "failed",
                "error": str(error)[:240],
            }
        )
        print("FAIL " + str(error)[:240], flush=True)
    summary = {s: sum(c["status"] == s for c in checks) for s in ("passed", "failed")}
    (OUT / "api-guest-quota-report.json").write_text(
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
