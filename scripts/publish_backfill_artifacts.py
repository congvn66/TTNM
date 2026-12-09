"""Publish the rehearsed content-addressed source artifacts to configured R2.

No database writes. Every local hash is checked before any upload. Conditional
PUT cannot overwrite an existing object; GET verifies bytes after PUT or 412.
The receipt is private/ignored and is written after each completed artifact.
"""

from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/backend/src"))


def verify_remote(storage, key, expected_hash, expected_size=None):
    digest, size = sha256(), 0
    download = storage.open_download(key)
    for chunk in download.chunks():
        digest.update(chunk)
        size += len(chunk)
    if digest.hexdigest() != expected_hash or (
        expected_size is not None and size != expected_size
    ):
        raise RuntimeError("BACKFILL_REMOTE_HASH_OR_SIZE_MISMATCH")
    if download.length != size:
        raise RuntimeError("BACKFILL_REMOTE_LENGTH_MISMATCH")
    return size


def validate_staged(row, folder):
    run = str(UUID(row["run_id"]))
    digest = row["sha256"]
    if len(digest) != 64 or any(x not in "0123456789abcdef" for x in digest):
        raise RuntimeError("BACKFILL_INVALID_DIGEST")
    if row["key"] != f"extractions/legacy-{run}-{digest}.json":
        raise RuntimeError("BACKFILL_INVALID_CONTENT_KEY")
    path = (folder / Path(row["key"]).name).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise RuntimeError("BACKFILL_SOURCE_PATH_INVALID")
    if sha256(path.read_bytes()).hexdigest() != digest:
        raise RuntimeError("BACKFILL_STAGED_SOURCE_CHANGED")
    return path


def publish_one(storage, row, path):
    created = storage.upload_immutable_file(
        row["key"], path, content_type="application/json", expected_sha256=row["sha256"]
    )
    size = verify_remote(storage, row["key"], row["sha256"], path.stat().st_size)
    return {
        "key": row["key"],
        "sha256": row["sha256"],
        "run_id": row["run_id"],
        "status": "verified",
        "created": created,
        "byte_size": size,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3, choices=range(1, 5))
    args = parser.parse_args()
    plan_path = ROOT / "runtime/cutover/backfill-rehearsal.json"
    plan_bytes = plan_path.read_bytes()
    plan = json.loads(plan_bytes)
    if (
        plan.get("after", {}).get("schema") != "0023_archive_operations"
        or plan.get("preflight", {}).get("issue_count") != 0
    ):
        raise RuntimeError("BACKFILL_SUCCESSFUL_REHEARSAL_REQUIRED")
    rows = plan["artifacts"]
    if not rows or len({x["key"] for x in rows}) != len(rows):
        raise RuntimeError("BACKFILL_INVALID_MANIFEST")
    folder = ROOT / "runtime/cutover/staged"
    paths = [validate_staged(row, folder) for row in rows]
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=False)
    from report_qa.config import Settings
    from report_qa.infrastructure.object_storage import build_object_storage

    settings = Settings.from_env()
    if settings.storage_backend != "r2":
        raise RuntimeError("BACKFILL_REQUIRES_CONFIGURED_R2")
    storage = build_object_storage(settings)
    # Prove this is the bucket containing the exact original reading artifacts.
    recovery = json.loads(
        (ROOT / "runtime/cutover/ready-hash-recovery-audit.json").read_text(
            encoding="utf-8"
        )
    )
    for item in recovery:
        originals = [
            x for x in item["candidates"] if x["key"] in item["exact_originals"]
        ]
        if not originals:
            raise RuntimeError("BACKFILL_BUCKET_PROBE_MISSING")
        verify_remote(storage, originals[0]["key"], originals[0]["sha256"])
    receipt = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "rehearsal_sha256": sha256(plan_bytes).hexdigest(),
        "bucket": settings.r2_bucket,
        "database_writes": False,
        "artifacts": [],
        "status": "publishing",
    }
    output = ROOT / "runtime/cutover/backfill-publication.json"
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(publish_one, storage, row, path): row
            for row, path in zip(rows, paths)
        }
        for i, future in enumerate(as_completed(futures), 1):
            row = futures[future]
            try:
                result = future.result()
            except Exception as exc:
                result = {
                    "key": row["key"],
                    "sha256": row["sha256"],
                    "run_id": row["run_id"],
                    "status": "failed",
                    "error_type": type(exc).__name__,
                }
            receipt["artifacts"].append(result)
            output.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
            print(
                "BACKFILL_PUBLISH "
                + json.dumps(
                    {"current": i, "total": len(rows), "status": result["status"]}
                ),
                flush=True,
            )
    failures = sum(x["status"] != "verified" for x in receipt["artifacts"])
    receipt.update(
        status="verified" if not failures else "incomplete",
        finished_at=datetime.now(timezone.utc).isoformat(),
        failures=failures,
    )
    output.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "verified": len(rows) - failures,
                "failures": failures,
                "database_writes": False,
            }
        ),
        flush=True,
    )
    return 1 if failures else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            "BACKFILL_PUBLISH_FAILED "
            + json.dumps(
                {
                    "type": type(exc).__name__,
                    "code": (
                        str(exc)
                        if isinstance(exc, RuntimeError)
                        else "CHECK_CONFIGURATION"
                    ),
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
