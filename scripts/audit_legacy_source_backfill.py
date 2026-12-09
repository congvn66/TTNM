"""Read-only audit of legacy source links before destructive payload migrations.

Writes a redacted report and private artifact cache only under ignored runtime/.
Never writes PostgreSQL or R2, chooses a candidate by filename alone, or reparses
an original document. Every retained source text, position and typed fact must
match the candidate; an ambiguous/missing source is a blocker.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def canonical(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )


def artifact_index(artifact: dict[str, Any]):
    result = defaultdict(list)
    for row in artifact.get("source_regions") or []:
        origins = row.get("origins") or []
        origin = next((x for x in origins if x.get("type") == "pdf_region"), {})
        text = next(
            (
                row[x]
                for x in ("text", "raw_text", "extracted_text")
                if row.get(x) is not None
            ),
            None,
        )
        result[str(row.get("region_key") or "")].append(
            {
                "text": text,
                "page": row.get(
                    "page_number", origin.get("page", origin.get("page_number"))
                ),
                "bbox": row.get("bbox", origin.get("bbox")),
            }
        )
    for row in artifact.get("paragraphs") or []:
        result[str(row.get("paragraph_key") or "")].append(
            {
                "text": row.get("text"),
                "page": row.get("page_number"),
                "bbox": row.get("bbox"),
            }
        )
    for row in (artifact.get("evidence_batch") or {}).get("evidences") or []:
        result[str(row.get("evidence_key") or "")].append(
            {
                "text": row.get("raw_text"),
                "page": row.get("page_number"),
                "bbox": row.get("bbox"),
                "value": row.get("numeric_value"),
                "semantic": row.get("semantic"),
                "data_status": row.get("data_status") or "valid",
                "value_kind": row.get("value_kind") or "number",
            }
        )
    return result


def exact_decimal(left, right):
    if left is None or right is None:
        return left is right
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except InvalidOperation:
        return False


def source_matches(row, candidate):
    text = candidate.get("text")
    if row.get("text_sha256") is not None:
        if (
            text is None
            or sha256(str(text).encode("utf-8")).hexdigest() != row["text_sha256"]
        ):
            return False
    if row.get("page_number") != candidate.get("page") or row.get(
        "bbox"
    ) != candidate.get("bbox"):
        return False
    if row.get("evidence_id"):
        if row.get("value_kind") != candidate.get("value_kind") or row.get(
            "data_status"
        ) != candidate.get("data_status"):
            return False
        if not exact_decimal(row.get("raw_value"), candidate.get("value")):
            return False
        if canonical(row.get("semantic") or {}) != canonical(
            candidate.get("semantic") or {}
        ):
            return False
    return True


def compare_candidate(rows, artifact):
    index = artifact_index(artifact)
    counts = defaultdict(int)
    for row in rows:
        candidates = index.get(str(row["region_key"]), [])
        matched = [x for x in candidates if source_matches(row, x)]
        # The same key must not have two contradictory meanings. A text-only
        # source-region entry plus an identical paragraph/evidence is harmless.
        if not candidates:
            counts["missing_key"] += 1
        elif not matched:
            counts["different_source"] += 1
        elif any(
            x.get("text") != matched[0].get("text")
            or x.get("page") != matched[0].get("page")
            or x.get("bbox") != matched[0].get("bbox")
            for x in candidates
        ):
            counts["ambiguous_key"] += 1
        else:
            counts["verified"] += 1
    return dict(counts)


def load_rows(url, progress):
    import psycopg
    from psycopg.rows import dict_row

    query = """SELECT sr.id,sr.extraction_run_id,sr.region_key,sr.page_number,sr.bbox,
        encode(sha256(convert_to(sr.extracted_text,'UTF8')),'hex') AS text_sha256,
        er.document_version_id,er.scope,er.status AS run_status,
        dv.document_id,dr.id AS representation_id,dr.status AS representation_status,
        ee.id AS evidence_id,ee.value_kind,ee.raw_value::text,ee.semantic,ee.data_status
        FROM source_regions sr
        JOIN extraction_runs er ON er.id=sr.extraction_run_id
        JOIN document_versions dv ON dv.id=er.document_version_id
        LEFT JOIN document_representations dr ON dr.extraction_run_id=er.id
        LEFT JOIN extracted_evidences ee ON ee.source_region_id=sr.id
        WHERE dr.id IS NULL OR (dr.manifest->>'legacy_backfill'='true' AND dr.status<>'ready')"""
    with psycopg.connect(
        url, row_factory=dict_row, connect_timeout=10, prepare_threshold=None
    ) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        connection.execute("SET LOCAL statement_timeout='60s'")
        revisions = [
            row["version_num"]
            for row in connection.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchall()
        ]
        if revisions != ["0018_multiformat"]:
            raise RuntimeError("AUDIT_REQUIRES_SCHEMA_0018")
        rows = []
        with connection.cursor(name="legacy_source_audit") as cursor:
            cursor.execute(query)
            while batch := cursor.fetchmany(512):
                rows.extend(batch)
                progress("database_batch", rows=len(rows))
        return rows


def run_audit(rows, keys, download, progress):
    groups = defaultdict(list)
    for row in rows:
        groups[str(row["extraction_run_id"])].append(row)
    requested = {}
    for run_id, sources in groups.items():
        first = sources[0]
        identifiers = (
            run_id,
            str(first["document_id"]),
            str(first["document_version_id"]),
        )
        requested[run_id] = [
            key for key in keys if any(x in Path(key).name for x in identifiers)
        ]
    artifacts, errors = {}, {}
    wanted = sorted({key for candidates in requested.values() for key in candidates})
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(download, key): key for key in wanted}
        for i, future in enumerate(as_completed(futures), 1):
            key = futures[future]
            try:
                artifacts[key] = future.result()
            except Exception as exc:
                errors[key] = type(exc).__name__
            progress("artifact_checked", current=i, total=len(wanted))
    report = []
    for run_id, sources in groups.items():
        candidates = []
        for key in requested[run_id]:
            if key in artifacts:
                artifact, digest = artifacts[key]
                counts = compare_candidate(sources, artifact)
                candidates.append(
                    {
                        "key": key,
                        "sha256": digest,
                        "counts": counts,
                        "exact": counts.get("verified", 0) == len(sources),
                    }
                )
            else:
                candidates.append({"key": key, "error": errors[key], "exact": False})
        exact = [x for x in candidates if x["exact"]]
        report.append(
            {
                "run_id": run_id,
                "version_id": str(sources[0]["document_version_id"]),
                "representation_id": (
                    str(sources[0]["representation_id"])
                    if sources[0]["representation_id"]
                    else None
                ),
                "scope": sources[0]["scope"],
                "run_status": sources[0]["run_status"],
                "source_count": len(sources),
                "status": (
                    "exact_candidate"
                    if exact
                    else "requires_source_snapshot_or_manual_mapping"
                ),
                "candidates": candidates,
            }
        )
    return {
        "access": "PostgreSQL/R2 read-only",
        "source_count": len(rows),
        "run_count": len(report),
        "exact_runs": sum(x["status"] == "exact_candidate" for x in report),
        "blocked_runs": sum(x["status"] != "exact_candidate" for x in report),
        "runs": report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="runtime/cutover/legacy-source-audit.json")
    args = parser.parse_args()
    output = (ROOT / args.output).resolve()
    if not output.is_relative_to(ROOT / "runtime"):
        raise RuntimeError("OUTPUT_MUST_STAY_IN_IGNORED_RUNTIME")
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env", override=True)
    sys.path.insert(0, str(ROOT / "services/backend/src"))
    from report_qa.config import settings
    from report_qa.infrastructure.object_storage import build_object_storage

    if settings.persistence_backend != "postgres" or settings.storage_backend != "r2":
        raise RuntimeError("AUDIT_REQUIRES_POSTGRES_AND_R2")

    def progress(stage, **counts):
        print("SOURCE_AUDIT " + json.dumps({"stage": stage, **counts}), flush=True)

    storage = build_object_storage(settings)
    rows = load_rows(settings.database_url, progress)
    keys = storage.list_keys("extractions/")
    cache = ROOT / "runtime/cutover/source-audit-cache"
    cache.mkdir(parents=True, exist_ok=True)

    def download(key):
        # Unique per object and per audit. Do not alter runtime's Windows cache protocol.
        from uuid import uuid4

        target = cache / (
            sha256(key.encode()).hexdigest() + "-" + uuid4().hex + ".json"
        )
        metadata = storage.head_object(key)
        storage.download_file(key, target)
        raw = target.read_bytes()
        if int(metadata["size"]) != len(raw):
            raise RuntimeError("OBJECT_SIZE_CHANGED")
        return json.loads(raw), sha256(raw).hexdigest()

    report = run_audit(rows, keys, download, progress)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        "SOURCE_AUDIT " + json.dumps({k: v for k, v in report.items() if k != "runs"}),
        flush=True,
    )
    return 0 if not report["blocked_runs"] else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(
            "SOURCE_AUDIT_FAILED "
            + json.dumps(
                {"type": type(exc).__name__, "sqlstate": getattr(exc, "sqlstate", None)}
            ),
            flush=True,
        )
        raise SystemExit(1)
