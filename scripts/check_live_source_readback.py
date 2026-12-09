"""Opt-in post-cutover source readback, with metadata-only private reports.
HTTP checks use only the new mock account from check_live_cutover_api.py.
Legacy samples read authorized binding references with the operator's configured
DB credentials; no sessions are created for old users, no old rows are changed,
no source text or storage keys are printed, and no AI service is called.
"""

from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
from uuid import UUID
import httpx
import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from check_live_cutover_api import configured_target, LATEST, ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-live-readback", action="store_true")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    if not args.allow_live_readback:
        raise RuntimeError("LIVE_READBACK_EXPLICIT_OPT_IN_REQUIRED")
    url = configured_target()
    marker = json.loads(LATEST.read_text(encoding="utf-8"))
    folder = ROOT / marker["folder"]
    if not folder.resolve().is_relative_to((ROOT / "runtime/cutover").resolve()):
        raise RuntimeError("LIVE_READBACK_NAMESPACE_INVALID")
    account = json.loads((folder / "qa-account.json").read_text(encoding="utf-8"))
    assert account["email"].startswith("qa-") and account["email"].endswith(
        "@example.invalid"
    )
    documents = json.loads(
        (folder / "api-flow-report.json").read_text(encoding="utf-8")
    )["documents"]
    report = {"at": datetime.now(timezone.utc).isoformat(), "http": [], "legacy": []}
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}",
        timeout=45,
        headers={"Origin": "http://127.0.0.1:4173"},
    ) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert login.status_code == 200
        owner = login.json()["user"]["id"]
        with psycopg.connect(
            url, row_factory=dict_row, prepare_threshold=None, connect_timeout=10
        ) as c:
            c.execute("SET TRANSACTION READ ONLY")
            for document in documents:
                row = c.execute(
                    """SELECT sr.id,b.item_ref FROM public.source_regions sr
                  JOIN public.source_region_bindings b ON b.source_region_id=sr.id
                  JOIN public.document_versions dv ON dv.id=b.document_version_id JOIN public.documents d ON d.id=dv.document_id
                  JOIN public.extraction_runs er ON er.id=sr.extraction_run_id
                  WHERE d.id=%s AND d.owner_id=%s AND er.status='completed'
                  ORDER BY (sr.meta ? 'evidence_key') DESC,(b.item_ref LIKE '%%C2%%') DESC,sr.id LIMIT 1""",
                    (document["id"], owner),
                ).fetchone()
                assert row
                path = f"/api/v1/sessions/{document['session_id']}/documents/{document['id']}/source-regions/{row['id']}"
                started = time.perf_counter()
                response = client.get(path)
                item = {
                    "format": document["format"],
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                }
                if response.status_code == 200:
                    result = response.json()
                    item.update(
                        identity_matches=result["id"] == str(row["id"])
                        and result["item_ref"] == row["item_ref"],
                        has_text=bool(result.get("text")),
                        private_response=response.headers.get("cache-control")
                        == "private, no-store",
                        no_storage_key="artifact_storage_key" not in result,
                    )
                if str(document["format"]).lower().lstrip(".") in {
                    "md",
                    "markdown",
                    "docx",
                }:
                    offset = (
                        result.get("source_offset")
                        if response.status_code == 200
                        else None
                    )
                    item["active_ordinal"] = type(offset) is int and offset >= 0
                    item["ordinal_matches_source_page"] = False
                    if item["active_ordinal"]:
                        page_response = client.get(
                            f"/api/v1/sessions/{document['session_id']}/documents/{document['id']}/source",
                            params={"offset": offset, "limit": 1},
                        )
                        entries = (
                            page_response.json().get("source_regions", [])
                            if page_response.status_code == 200
                            else []
                        )
                        item["ordinal_matches_source_page"] = (
                            len(entries) == 1
                            and entries[0].get("id") == result["id"]
                            and entries[0].get("text") == result.get("text")
                        )
                report["http"].append(item)
                print("SOURCE_HTTP " + json.dumps(item), flush=True)
            legacy = c.execute(
                """SELECT DISTINCT ON(category) category,sr.id,d.owner_id,cd.chat_id,b.document_version_id
              FROM public.source_regions sr JOIN public.source_region_bindings b ON b.source_region_id=sr.id
              JOIN public.document_representations dr ON dr.id=b.representation_id
              JOIN public.extraction_runs er ON er.id=sr.extraction_run_id
              JOIN public.document_versions dv ON dv.id=b.document_version_id JOIN public.documents d ON d.id=dv.document_id
              JOIN public.chat_documents cd ON cd.document_version_id=dv.id
              JOIN public.chats ch ON ch.id=cd.chat_id AND ch.owner_id=d.owner_id
              CROSS JOIN LATERAL(SELECT CASE WHEN er.scope='on_demand_chart' THEN 'chart'
                  WHEN dr.manifest->'legacy_source_backfill'->>'coverage'='stored_regions_only' THEN 'preservation_only'
                  ELSE 'base_legacy' END AS category) kind
              WHERE dr.manifest ? 'legacy_source_backfill' AND dr.status='ready' AND er.status='completed'
                AND d.deleted_at IS NULL AND ch.deleted_at IS NULL ORDER BY category,sr.id"""
            ).fetchall()
    load_dotenv(ROOT / ".env", override=False)
    sys.path.insert(0, str(ROOT / "services/backend/src"))
    from report_qa.config import Settings
    from report_qa.infrastructure.object_storage import build_object_storage
    from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore
    from report_qa.api.source_reference import read_source_reference

    storage = build_object_storage(Settings.from_env())
    assert storage.backend == "r2"
    for row in legacy:
        store = PostgresRuntimeStore(url, row["owner_id"])
        reference = store.source_region_reference(
            chat_id=row["chat_id"],
            document_version_id=row["document_version_id"],
            source_region_id=row["id"],
        )
        assert reference
        result = read_source_reference(reference, storage)
        item = {
            "category": row["category"],
            "status": "verified",
            "identity_matches": result["id"] == str(row["id"]),
            "has_text": bool(result.get("text")),
            "has_locator": bool(result.get("origins")),
        }
        report["legacy"].append(item)
        print("SOURCE_LEGACY " + json.dumps(item), flush=True)
    report["passed"] = (
        len(report["http"]) == 4
        and all(
            x["status"] == 200
            and x["identity_matches"]
            and x["has_text"]
            and x["private_response"]
            and x["no_storage_key"]
            and (
                str(x["format"]).lower().lstrip(".") not in {"md", "markdown", "docx"}
                or (x["active_ordinal"] and x["ordinal_matches_source_page"])
            )
            for x in report["http"]
        )
        and {x["category"] for x in report["legacy"]}
        == {"base_legacy", "chart", "preservation_only"}
        and all(x["identity_matches"] and x["has_locator"] for x in report["legacy"])
    )
    output = folder / (
        "source-readback-"
        + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        + ".json"
    )
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "passed": report["passed"],
                "http_checks": len(report["http"]),
                "legacy_samples": len(report["legacy"]),
            }
        ),
        flush=True,
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        import traceback

        (ROOT / "runtime/cutover/source-readback.error.log").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        print(
            "SOURCE_READBACK_FAILED " + json.dumps({"type": type(exc).__name__}),
            flush=True,
        )
        raise SystemExit(1)
