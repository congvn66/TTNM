"""Additional account/project API acceptance on the disposable QA runtime only."""

from __future__ import annotations
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import httpx
from check_product_lifecycle import request, requests

checks = []


def check(label, action):
    try:
        action()
        checks.append({"name": label, "status": "passed"})
        print("PASS " + label, flush=True)
    except Exception as error:
        checks.append({"name": label, "status": "failed", "error": str(error)[:240]})
        print("FAIL " + label + ": " + str(error)[:240], flush=True)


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
    a = httpx.Client(
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:4173"},
        timeout=30,
    )
    b = httpx.Client(
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:4173"},
        timeout=30,
    )
    email = f"qa-security-{uuid4().hex[:10]}@example.invalid"
    old = "SourceLens-qa-2026!"
    new = "SourceLens-qa-next-2026!"
    owner = request(
        a,
        "POST",
        "/api/v1/auth/register",
        expected=(201,),
        json={"email": email, "password": old, "display_name": "QA bảo mật"},
    ).json()["user"]["id"]
    request(b, "POST", "/api/v1/auth/login", json={"email": email, "password": old})

    def change_password():
        request(
            a,
            "POST",
            "/api/v1/auth/change-password",
            expected=(401,),
            json={"current_password": "incorrect", "new_password": new},
        )
        request(
            a,
            "POST",
            "/api/v1/auth/change-password",
            expected=(422,),
            json={"current_password": old, "new_password": "tiny"},
        )
        request(
            a,
            "POST",
            "/api/v1/auth/change-password",
            json={"current_password": old, "new_password": new},
        )
        request(a, "GET", "/api/v1/auth/me")
        request(b, "GET", "/api/v1/auth/me", expected=(401,))
        request(
            b,
            "POST",
            "/api/v1/auth/login",
            expected=(401,),
            json={"email": email, "password": old},
        )
        request(b, "POST", "/api/v1/auth/login", json={"email": email, "password": new})
        with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
            row = conn.execute(
                "SELECT password_hash FROM users WHERE id=%s", (owner,)
            ).fetchone()
            assert row["password_hash"].startswith(
                "argon2$"
            ), "Missing versioned Argon2 password hash"
            assert old not in row["password_hash"] and new not in row["password_hash"]
            from argon2 import PasswordHasher

            assert PasswordHasher().verify(
                row["password_hash"].removeprefix("argon2$"), new
            )

    check(
        "change password validates input, persists Argon2 hash and revokes other devices",
        change_password,
    )

    def projects():
        items = request(a, "GET", "/api/v1/projects").json()["projects"]
        default = next(item for item in items if item["name"] == "Báo cáo của tôi")
        request(a, "DELETE", f"/api/v1/projects/{default['id']}", expected=(409,))
        request(
            a,
            "PATCH",
            f"/api/v1/projects/{default['id']}",
            expected=(409,),
            json={"name": "Đổi mặc định"},
        )
        project = request(
            a,
            "POST",
            "/api/v1/projects",
            expected=(201,),
            json={"name": "Dự án cần kiểm tra"},
        ).json()["project"]
        request(
            a,
            "PATCH",
            f"/api/v1/projects/{project['id']}",
            json={"name": "Dự án đã đổi tên"},
        )
        assert (
            next(
                p
                for p in request(a, "GET", "/api/v1/projects").json()["projects"]
                if p["id"] == project["id"]
            )["name"]
            == "Dự án đã đổi tên"
        )
        request(a, "DELETE", f"/api/v1/projects/{project['id']}")
        request(a, "GET", f"/api/v1/projects/{project['id']}/library", expected=(404,))
        with psycopg.connect(values["DATABASE_URL"], row_factory=dict_row) as conn:
            assert (
                conn.execute(
                    "SELECT deleted_at FROM projects WHERE id=%s AND owner_id=%s",
                    (project["id"], owner),
                ).fetchone()["deleted_at"]
                is not None
            )

    check("default project is protected; project rename and archive persist", projects)
    summary = {
        "passed": sum(c["status"] == "passed" for c in checks),
        "failed": sum(c["status"] == "failed" for c in checks),
    }
    (OUT / "api-account-report.json").write_text(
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
