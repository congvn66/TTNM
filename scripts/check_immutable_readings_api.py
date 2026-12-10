"""Fresh four-format HTTP/R2/AI acceptance plus immutable reading-key checks.
Uses only the existing disposable localhost QA stack; leaves previous reports
and QA credentials intact. A new run has its own example.invalid accounts.
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    import check_product_flows as flows
    import psycopg
    from psycopg.rows import dict_row
    from dotenv import dotenv_values, load_dotenv

    folder = ROOT / "runtime/product-qa" / ("immutable-reading-" + uuid4().hex[:10])
    folder.mkdir(parents=True)
    flows.OUT = folder
    result = flows.main()
    values = dotenv_values(ROOT / "runtime/qa-db.env")
    url = values["DATABASE_URL"]
    if urlsplit(url).hostname != "127.0.0.1" or urlsplit(url).path != "/sourcelens_qa":
        raise RuntimeError("IMMUTABILITY_CHECK_REQUIRES_LOCAL_QA")
    load_dotenv(ROOT / ".env", override=False)
    sys.path.insert(0, str(ROOT / "services/backend/src"))
    from report_qa.config import Settings
    from report_qa.infrastructure.object_storage import build_object_storage

    storage = build_object_storage(Settings.from_env())
    if storage.backend != "r2":
        raise RuntimeError("IMMUTABILITY_CHECK_REQUIRES_R2")
    checks = []
    for item in flows.REPORT["documents"]:
        try:
            with psycopg.connect(url, row_factory=dict_row) as c:
                row = c.execute(
                    """SELECT dv.id AS version_id,dr.artifact_storage_key,dr.artifact_sha256
                     FROM document_versions dv JOIN document_representations dr ON dr.id=dv.active_representation_id
                     WHERE dv.document_id=%s AND dr.status='ready'""",
                    (item["id"],),
                ).fetchone()
            assert (
                row
                and Path(row["artifact_storage_key"]).name
                != f"{row['version_id']}.json"
            ), "mutable version alias"
            target = folder / (item["id"] + "-verified-reading.json")
            storage.download_file(row["artifact_storage_key"], target)
            assert (
                hashlib.sha256(target.read_bytes()).hexdigest()
                == row["artifact_sha256"]
            ), "reading hash mismatch"
            checks.append({"format": item["format"], "status": "passed"})
            print(
                "PASS immutable run-specific artifact and R2 hash " + item["format"],
                flush=True,
            )
        except Exception as exc:
            checks.append(
                {
                    "format": item["format"],
                    "status": "failed",
                    "error_type": type(exc).__name__,
                    "code": (
                        str(exc)
                        if isinstance(exc, AssertionError)
                        else "READING_CHECK_FAILED"
                    ),
                }
            )
            print(
                "FAIL immutable reading " + item["format"] + " " + type(exc).__name__,
                flush=True,
            )
    summary = {
        "at": datetime.now(timezone.utc).isoformat(),
        "environment": "localhost QA + real R2/Gemini",
        "flow_summary": flows.REPORT.get("summary"),
        "reading_checks": checks,
        "flow_report": str((folder / "api-flow-report.json").relative_to(ROOT)),
    }
    (folder / "immutability-report.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    (ROOT / "runtime/product-qa/latest-immutable-readings.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "flow": flows.REPORT.get("summary"),
                "reading_passed": sum(x["status"] == "passed" for x in checks),
            }
        ),
        flush=True,
    )
    return 1 if result or any(x["status"] != "passed" for x in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
