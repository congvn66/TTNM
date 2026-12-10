"""Opt-in synthetic HTTP acceptance on the already committed Supabase cutover.
Creates new example.invalid accounts and mock files only. Never mutates old
accounts/files, purges objects or changes .env. Use --phase create, restart the
owned API/worker, then --phase verify to compare durable state.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row
from dotenv import dotenv_values, load_dotenv

import check_product_flows as flows

ROOT = Path(__file__).resolve().parents[1]
LATEST = ROOT / "runtime/cutover/live-smoke-latest.json"


def digest(value):
    return sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()


def configured_target():
    receipt = json.loads(
        (ROOT / "runtime/cutover/atomic-cutover-live.json").read_text(encoding="utf-8")
    )
    if receipt.get("status") != "committed" or receipt.get("after_schema") != [
        "0023_archive_operations"
    ]:
        raise RuntimeError("LIVE_SMOKE_COMMITTED_CUTOVER_REQUIRED")
    url = dotenv_values(ROOT / ".env")["DATABASE_URL"].replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    uri = urlsplit(url)
    if (
        not (uri.hostname or "").endswith((".supabase.co", ".pooler.supabase.com"))
        or uri.path != "/postgres"
    ):
        raise RuntimeError("LIVE_SMOKE_CONFIGURED_SUPABASE_REQUIRED")
    with psycopg.connect(
        url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None
    ) as c:
        if (
            c.execute("SELECT version_num FROM public.alembic_version").fetchone()[
                "version_num"
            ]
            != "0023_archive_operations"
        ):
            raise RuntimeError("LIVE_SMOKE_SCHEMA_MISMATCH")
    return url


def verify_objects(url, account, documents):
    load_dotenv(ROOT / ".env", override=False)
    import sys

    sys.path.insert(0, str(ROOT / "services/backend/src"))
    from report_qa.config import Settings
    from report_qa.infrastructure.object_storage import build_object_storage

    storage = build_object_storage(Settings.from_env())
    if storage.backend != "r2":
        raise RuntimeError("LIVE_SMOKE_R2_REQUIRED")
    proofs = []
    with psycopg.connect(
        url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None
    ) as c:
        c.execute("SET TRANSACTION READ ONLY")
        owner = c.execute(
            "SELECT id FROM public.users WHERE normalized_email=%s", (account["email"],)
        ).fetchone()
        if not owner:
            raise RuntimeError("LIVE_SMOKE_API_DATABASE_TARGET_MISMATCH")
        for document in documents:
            row = c.execute(
                """SELECT dv.id AS version_id,dv.file_hash,dv.storage_key,dr.artifact_storage_key,dr.artifact_sha256
              FROM public.documents d JOIN public.document_versions dv ON dv.document_id=d.id
              JOIN public.document_representations dr ON dr.id=dv.active_representation_id
              WHERE d.id=%s AND d.owner_id=%s AND dr.status='ready'""",
                (document["id"], owner["id"]),
            ).fetchone()
            assert row and row["file_hash"] == document["sha256"]
            assert (
                Path(row["artifact_storage_key"]).name
                != str(row["version_id"]) + ".json"
            )
            for key, expected in (
                (row["storage_key"], row["file_hash"]),
                (row["artifact_storage_key"], row["artifact_sha256"]),
            ):
                stream = storage.open_download(key)
                hashed, size = sha256(), 0
                try:
                    for chunk in stream.chunks():
                        hashed.update(chunk)
                        size += len(chunk)
                finally:
                    stream.close()
                assert hashed.hexdigest() == expected and size == stream.length
            proofs.append({"format": document["format"], "status": "verified"})
    return proofs


def snapshot(client, url, account, documents):
    call = flows.call
    user = call(client, "GET", "/api/v1/auth/me")[0].json()["user"]
    prefs = call(client, "GET", "/api/v1/settings/preferences")[0].json()["preferences"]
    projects = call(client, "GET", "/api/v1/projects")[0].json()["projects"]
    sessions = call(client, "GET", "/api/v1/sessions")[0].json()["sessions"]
    chats = []
    for session in sorted(sessions, key=lambda x: x["id"]):
        detail = call(client, "GET", f"/api/v1/sessions/{session['id']}")[0].json()[
            "session"
        ]
        chats.append(
            {
                "id": detail["id"],
                "title": detail["title"],
                "project_id": detail.get("project_id"),
                "data_revision": detail.get("data_revision"),
                "messages_sha256": digest(detail["messages"]),
                "documents": sorted(
                    [
                        {
                            k: d.get(k)
                            for k in (
                                "id",
                                "file_name",
                                "extraction_status",
                                "folder_id",
                            )
                        }
                        for d in detail["documents"]
                    ],
                    key=lambda x: x["id"],
                ),
            }
        )
    originals = {}
    for document in documents:
        body = call(
            client,
            "GET",
            f"/api/v1/sessions/{document['session_id']}/documents/{document['id']}/file",
        )[0].content
        originals[document["id"]] = sha256(body).hexdigest()
        assert originals[document["id"]] == document["sha256"]
    with psycopg.connect(
        url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None
    ) as c:
        c.execute("SET TRANSACTION READ ONLY")
        persisted = c.execute(
            "SELECT id,password_hash FROM public.users WHERE normalized_email=%s",
            (account["email"],),
        ).fetchone()
        assert str(persisted["id"]) == user["id"]
        answers = c.execute(
            """SELECT ar.id,ar.message_id,ar.revision_no,ar.input_data_revision,ar.answer_status,ar.result,ar.assessment
          FROM public.answer_revisions ar JOIN public.chats c ON c.id=ar.chat_id WHERE c.owner_id=%s ORDER BY ar.id""",
            (persisted["id"],),
        ).fetchall()
        inputs = c.execute(
            """SELECT ai.* FROM public.answer_inputs ai JOIN public.answer_revisions ar ON ar.id=ai.answer_revision_id
          JOIN public.chats c ON c.id=ar.chat_id WHERE c.owner_id=%s ORDER BY ai.answer_revision_id,ai.evidence_revision_id""",
            (persisted["id"],),
        ).fetchall()
    return {
        "owner_id": user["id"],
        "profile_sha256": digest(user),
        "preferences_sha256": digest(prefs),
        "password_hash_fingerprint": digest(persisted["password_hash"]),
        "chats": chats,
        "projects_sha256": digest(sorted(projects, key=lambda x: x["id"])),
        "original_hashes": originals,
        "answer_graph_sha256": digest({"answers": answers, "inputs": inputs}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["create", "verify"], required=True)
    parser.add_argument("--allow-live-synthetic-writes", action="store_true")
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument(
        "--resume-flow",
        type=Path,
        help="Resume a completed mock flow namespace; do not create new accounts",
    )
    args = parser.parse_args()
    if not args.allow_live_synthetic_writes:
        raise RuntimeError("LIVE_SMOKE_EXPLICIT_OPT_IN_REQUIRED")
    url = configured_target()
    flows.BASE = f"http://127.0.0.1:{args.port}"
    with httpx.Client(base_url=flows.BASE, timeout=30) as probe:
        health = probe.get("/health").json()
        assert (
            health["database"]["status"] == "ok"
            and health["database"]["database"] == "postgres"
        )
        assert (
            health["database"]["schema_revision"] == "0023_archive_operations"
            and health["storage"]["backend"] == "r2"
        )
    if args.resume_flow:
        if args.phase != "create":
            raise RuntimeError("LIVE_SMOKE_RESUME_REQUIRES_CREATE_PHASE")
        folder = args.resume_flow.resolve()
        if not folder.is_relative_to(
            (ROOT / "runtime/cutover").resolve()
        ) or not folder.name.startswith("live-smoke-"):
            raise RuntimeError("LIVE_SMOKE_INVALID_NAMESPACE")
        flows.OUT = folder
        flows.REPORT = json.loads(
            (folder / "api-flow-report.json").read_text(encoding="utf-8")
        )
        if flows.REPORT.get("summary") != {"passed": 51, "failed": 0, "skipped": 0}:
            raise RuntimeError("LIVE_SMOKE_COMPLETED_FLOW_REQUIRED")
    elif args.phase == "create":
        folder = ROOT / "runtime/cutover" / ("live-smoke-" + uuid4().hex[:10])
        folder.mkdir()
        flows.OUT = folder
        flows.REPORT["environment"] = (
            "live Supabase + real R2/Gemini, synthetic accounts only"
        )
        result = flows.run_flows(url)
        if result:
            return result
    else:
        marker = json.loads(LATEST.read_text(encoding="utf-8"))
        folder = ROOT / marker["folder"]
        if not folder.resolve().is_relative_to((ROOT / "runtime/cutover").resolve()):
            raise RuntimeError("LIVE_SMOKE_INVALID_NAMESPACE")
    account = json.loads((folder / "qa-account.json").read_text(encoding="utf-8"))
    if not account["email"].startswith("qa-") or not account["email"].endswith(
        "@example.invalid"
    ):
        raise RuntimeError("LIVE_SMOKE_SYNTHETIC_ACCOUNT_REQUIRED")
    documents = json.loads(
        (folder / "api-flow-report.json").read_text(encoding="utf-8")
    )["documents"]
    assert len(documents) == 4
    proofs = verify_objects(url, account, documents)
    with flows.client() as client:
        flows.call(
            client,
            "POST",
            "/api/v1/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        if args.phase == "create":
            pdf = next(x for x in documents if x["format"] == ".pdf")
            base = f"/api/v1/sessions/{pdf['session_id']}/documents/{pdf['id']}"
            # A prior interrupted test may have archived this exact mock file.
            existing_trash = flows.call(
                client, "GET", "/api/v1/trash?kind=document&limit=100"
            )[0].json()["items"]
            existing = next(
                (x for x in existing_trash if x["resource_id"] == pdf["id"]), None
            )
            if existing:
                flows.call(
                    client,
                    "POST",
                    f"/api/v1/trash/{existing['operation_id']}/restore",
                    json={},
                )
            flows.call(
                client, "PATCH", base, json={"file_name": "Bao-cao-da-doi-ten.pdf"}
            )
            flows.call(client, "DELETE", base)
            trash = flows.call(client, "GET", "/api/v1/trash?kind=document&limit=100")[
                0
            ].json()["items"]
            op = next(x["operation_id"] for x in trash if x["resource_id"] == pdf["id"])
            flows.call(client, "GET", base + "/file", expected=(404,))
            restored = flows.call(
                client, "POST", f"/api/v1/trash/{op}/restore", json={}
            )[0].json()
            assert restored["status"] == "restored" and restored["reading_jobs"] == []
            assert (
                sha256(flows.call(client, "GET", base + "/file")[0].content).hexdigest()
                == pdf["sha256"]
            )
            before = snapshot(client, url, account, documents)
            (folder / "persistence-before.json").write_text(
                json.dumps(before, indent=2), encoding="utf-8"
            )
            report = {
                "at": datetime.now(timezone.utc).isoformat(),
                "status": "created",
                "object_checks": proofs,
                "folder": str(folder.relative_to(ROOT)),
                "flow_summary": flows.REPORT["summary"],
                "extra_checks": ["rename", "archive", "restore", "R2 hash unchanged"],
            }
            LATEST.write_text(json.dumps(report, indent=2), encoding="utf-8")
        else:
            before = json.loads(
                (folder / "persistence-before.json").read_text(encoding="utf-8")
            )
            after = snapshot(client, url, account, documents)
            changed = [name for name in before if before[name] != after[name]]
            report = {
                "at": datetime.now(timezone.utc).isoformat(),
                "status": "verified" if not changed else "failed",
                "changed_fields": changed,
                "object_checks": proofs,
                "checkpoint_matches": not changed,
            }
            (folder / "persistence-after.json").write_text(
                json.dumps(report, indent=2), encoding="utf-8"
            )
            if changed:
                print(json.dumps(report), flush=True)
                return 1
    print(json.dumps(report), flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        import traceback

        (ROOT / "runtime/cutover/live-smoke.error.log").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        print(
            "LIVE_SMOKE_FAILED "
            + json.dumps(
                {
                    "type": type(exc).__name__,
                    "code": (
                        str(exc)
                        if isinstance(exc, RuntimeError)
                        else "CHECK_PRIVATE_REPORT"
                    ),
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
