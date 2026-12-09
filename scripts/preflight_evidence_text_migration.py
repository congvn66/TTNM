"""Read-only preflight before removing source payloads from PostgreSQL.

Run this against the current schema (before migrations 0019 and 0020). It
checks text evidence and source-region text against immutable R2 artifacts,
and checks legacy XLSX cell payloads against the original workbook on R2.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = ROOT / "services" / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from report_qa.config import settings  # noqa: E402
from report_qa.infrastructure.object_storage import build_object_storage  # noqa: E402

XLSX_SOURCE_PAYLOAD_FIELDS = (
    "value",
    "display_value",
    "raw_value",
    "formula",
    "cached_value",
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json_artifact_once(storage, key, *, max_bytes=256 * 1024 * 1024):
    """Hash the committed JSON stream without a temporary download/cache file."""
    digest = hashlib.sha256()
    download = storage.open_download(key)
    blocks, size = [], 0
    try:
        if download.length > max_bytes:
            raise RuntimeError("ARTIFACT_PREFLIGHT_BYTE_BUDGET")
        for block in download.chunks():
            size += len(block)
            if size > max_bytes:
                raise RuntimeError("ARTIFACT_PREFLIGHT_BYTE_BUDGET")
            digest.update(block)
            blocks.append(block)
        if size != download.length:
            raise RuntimeError("ARTIFACT_PREFLIGHT_STREAM_LENGTH")
    finally:
        download.close()
    return json.loads(b"".join(blocks)), digest.hexdigest(), size


def _transient_storage_failure(exc):
    # SDK retries the request, but not every failure while consuming its body.
    # Restart the entire GET, close each failed body and verify the final hash.
    transient = {
        "ResponseStreamingError",
        "ReadTimeoutError",
        "ConnectTimeoutError",
        "EndpointConnectionError",
        "ConnectionClosedError",
        "IncompleteReadError",
        "ConnectionResetError",
        "ConnectionAbortedError",
        "TimeoutError",
    }
    for _ in range(4):
        if exc is None:
            break
        if type(exc).__name__ in transient:
            return True
        exc = exc.__cause__
    return False


def _read_json_artifact(storage, key, *, max_bytes=256 * 1024 * 1024):
    for attempt in range(3):
        try:
            return _read_json_artifact_once(storage, key, max_bytes=max_bytes)
        except Exception as exc:
            if attempt == 2 or not _transient_storage_failure(exc):
                raise
            time.sleep(0.25 * (2**attempt))
    raise AssertionError("unreachable")


def _safe_storage_failure(exc):
    causes = []
    while exc is not None and len(causes) < 4:
        item = {"type": type(exc).__name__}
        for field in ("winerror", "errno"):
            value = getattr(exc, field, None)
            if isinstance(value, int):
                item[field] = value
        response = getattr(exc, "response", None)
        error = response.get("Error") if isinstance(response, dict) else None
        code = error.get("Code") if isinstance(error, dict) else None
        if code in {
            "NoSuchKey",
            "AccessDenied",
            "InvalidAccessKeyId",
            "SignatureDoesNotMatch",
            "RequestTimeout",
            "SlowDown",
            "PreconditionFailed",
        }:
            item["code"] = code
        causes.append(item)
        exc = exc.__cause__
    return json.dumps(causes, separators=(",", ":"))


def _load_reference_rows(
    progress=None,
    connection=None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            "Install the project postgres dependencies before running preflight"
        ) from exc

    evidence_query = """SELECT ee.id AS evidence_id, encode(sha256(convert_to(ee.raw_text,'UTF8')),'hex') AS raw_text_sha256,
                              sr.meta->>'evidence_key' AS evidence_key,
                              b.item_ref, COALESCE(b.representation_id,run_rep.id) AS representation_id,
                              dr.status AS representation_status, dr.artifact_storage_key,
                              dr.artifact_sha256
                         FROM extracted_evidences ee
                         JOIN source_regions sr ON sr.id=ee.source_region_id
                         JOIN extraction_runs er ON er.id=ee.extraction_run_id
                         LEFT JOIN source_region_bindings b ON b.source_region_id=sr.id
                         LEFT JOIN document_representations run_rep
                           ON run_rep.extraction_run_id=er.id
                          AND run_rep.document_version_id=er.document_version_id
                         LEFT JOIN document_representations dr
                           ON dr.id=COALESCE(b.representation_id,run_rep.id)
                          AND dr.document_version_id=er.document_version_id
                        WHERE ee.value_kind='text' AND ee.data_status='valid'
"""
    region_query = """SELECT sr.id AS region_id, sr.region_key, sr.extracted_text IS NOT NULL AS has_extracted_text,
                             encode(sha256(convert_to(sr.extracted_text,'UTF8')),'hex') AS extracted_text_sha256,
                             CASE WHEN dv.source_format='xlsx' THEN sr.meta ELSE '{}'::jsonb END AS meta, er.document_version_id, dv.source_format,
                             dv.storage_key AS original_storage_key, dv.file_hash AS original_sha256,
                             b.item_ref, b.origins, COALESCE(b.representation_id,run_rep.id) AS representation_id,
                             dr.status AS representation_status, dr.artifact_storage_key,
                             dr.artifact_sha256
                        FROM source_regions sr
                        JOIN extraction_runs er ON er.id=sr.extraction_run_id
                        JOIN document_versions dv ON dv.id=er.document_version_id
                        LEFT JOIN source_region_bindings b ON b.source_region_id=sr.id
                        LEFT JOIN document_representations run_rep
                          ON run_rep.extraction_run_id=er.id
                         AND run_rep.document_version_id=er.document_version_id
                        LEFT JOIN document_representations dr
                          ON dr.id=COALESCE(b.representation_id,run_rep.id)
                         AND dr.document_version_id=er.document_version_id
                       WHERE sr.extracted_text IS NOT NULL
                          OR (dv.source_format='xlsx' AND sr.meta ?| ARRAY[
                                'value','display_value','raw_value','formula','cached_value'
                             ])
"""
    if progress:
        progress("database_connect")
    from contextlib import nullcontext

    provided = connection is not None
    with (
        nullcontext(connection)
        if provided
        else psycopg.connect(
            settings.database_url,
            row_factory=dict_row,
            connect_timeout=10,
            prepare_threshold=None,
        )
    ) as connection:
        if not provided:
            connection.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
        connection.execute("SET LOCAL statement_timeout='60s'")
        if progress:
            progress("query_text_evidence")
        evidence_rows = list(connection.execute(evidence_query).fetchall())
        if progress:
            progress("query_source_regions", evidence_rows=len(evidence_rows))
        region_rows = []
        with connection.cursor(name="preflight_regions") as cursor:
            cursor.execute(region_query)
            while batch := cursor.fetchmany(512):
                region_rows.extend(batch)
                if progress:
                    progress("source_region_batch", rows=len(region_rows))
        if progress:
            progress(
                "database_complete",
                evidence_rows=len(evidence_rows),
                region_rows=len(region_rows),
            )
    return evidence_rows, region_rows


def _has_source_text(row: dict[str, Any]) -> bool:
    return bool(row.get("has_extracted_text", row.get("extracted_text") is not None))


def _source_text_matches(actual: str | None, row: dict[str, Any], field: str) -> bool:
    if actual is None:
        return False
    expected_hash = row.get(field + "_sha256")
    if expected_hash is not None:
        return hashlib.sha256(actual.encode("utf-8")).hexdigest() == expected_hash
    return actual == row.get(field)


def _source_region_text(artifact: dict[str, Any], row: dict[str, Any]) -> str | None:
    region_id = str(row["region_id"])
    region_key = str(row["region_key"])
    item_ref = str(row.get("item_ref") or "")
    regions = artifact.get("source_regions") or []
    # Exact identity takes precedence over a legacy key. Conflicting duplicate
    # keys cannot be accepted merely because one matching string appears first.
    for field, expected in (
        ("id", region_id),
        ("item_ref", item_ref),
        ("region_key", region_key),
    ):
        matches = [
            region
            for region in regions
            if expected and str(region.get(field) or "") == expected
        ]
        if matches:
            values = {
                next(
                    (
                        str(region[name])
                        for name in ("text", "raw_text", "extracted_text")
                        if region.get(name) is not None
                    ),
                    None,
                )
                for region in matches
            }
            return next(iter(values)) if len(values) == 1 else None

    for paragraph in artifact.get("paragraphs") or []:
        if str(paragraph.get("paragraph_key") or "") == region_key:
            value = paragraph.get("text")
            return str(value) if value is not None else None

    for evidence in (artifact.get("evidence_batch") or {}).get("evidences", []):
        if str(evidence.get("evidence_key") or "") == region_key:
            value = evidence.get("raw_text")
            return str(value) if value is not None else None
    return None


def _json_equal(left: Any, right: Any) -> bool:
    return json.dumps(
        left, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ) == json.dumps(
        right, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )


def _origin_cell(row: dict[str, Any]) -> dict[str, Any] | None:
    origins = row.get("origins")
    if not isinstance(origins, list):
        meta = row.get("meta")
        origins = meta.get("origins") if isinstance(meta, dict) else None
    if not isinstance(origins, list):
        return None
    return next(
        (
            item
            for item in origins
            if isinstance(item, dict) and item.get("type") == "xlsx_cell"
        ),
        None,
    )


def validate_references(
    evidence_rows: list[dict[str, Any]],
    storage: Any,
    region_rows: list[dict[str, Any]] | None = None,
    *,
    progress=None,
    diagnostics: dict[str, Any] | None = None,
) -> tuple[int, int]:
    """Verify all source text and legacy XLSX payloads have an R2 source of truth."""
    failures: list[str] = []
    region_rows = region_rows or []
    artifact_refs: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    workbook_refs: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def add_artifact_reference(kind: str, row: dict[str, Any], *, locator: str) -> None:
        if (
            not row.get("representation_id")
            or row.get("representation_status") != "ready"
            or not row.get("artifact_storage_key")
            or not row.get("artifact_sha256")
            or not locator
        ):
            failures.append(
                f"{kind} {row.get('evidence_id') or row.get('region_id')}: missing ready representation/locator"
            )
            return
        artifact_refs[str(row["artifact_storage_key"])].append((kind, row))

    for row in evidence_rows:
        add_artifact_reference(
            "evidence", row, locator=str(row.get("evidence_key") or "")
        )

    for row in region_rows:
        source_format = str(row.get("source_format") or "").casefold()
        meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        has_xlsx_payload = source_format == "xlsx" and any(
            field in meta for field in XLSX_SOURCE_PAYLOAD_FIELDS
        )
        if source_format == "xlsx" and (_has_source_text(row) or has_xlsx_payload):
            origin = _origin_cell(row)
            key = str(row.get("original_storage_key") or "")
            if (
                not key
                or not row.get("original_sha256")
                or not origin
                or not origin.get("sheet_name")
                or not origin.get("cell")
            ):
                failures.append(
                    f"region {row['region_id']}: XLSX source locator/hash missing"
                )
                continue
            workbook_refs[key].append(row)
        elif _has_source_text(row):
            add_artifact_reference(
                "region",
                row,
                locator=str(row.get("item_ref") or row.get("region_key") or ""),
            )

    checked = 0
    with tempfile.TemporaryDirectory(
        prefix="sourcelens-migration-preflight-"
    ) as temporary_root:
        temporary_path = Path(temporary_root)
        for index, (key, refs) in enumerate(artifact_refs.items()):
            if progress:
                progress("r2_artifact", current=index + 1, total=len(artifact_refs))
            target = temporary_path / f"artifact-{index}.json"
            try:
                metadata = storage.head_object(key)
                artifact, digest, byte_size = _read_json_artifact(storage, key)
                expected_hashes = {
                    str(row["artifact_sha256"]).lower() for _, row in refs
                }
                if len(expected_hashes) != 1 or digest not in expected_hashes:
                    failures.append(f"artifact {key}: SHA-256 mismatch")
                    continue
                evidence_by_key = {
                    str(item.get("evidence_key")): item
                    for item in (artifact.get("evidence_batch") or {}).get(
                        "evidences", []
                    )
                }
                for kind, row in refs:
                    if kind == "evidence":
                        source = evidence_by_key.get(str(row["evidence_key"]))
                        actual = source.get("raw_text") if source is not None else None
                        field = "raw_text"
                    else:
                        actual = _source_region_text(artifact, row)
                        field = "extracted_text"
                    if actual is None:
                        failures.append(
                            f"{kind} {row.get('evidence_id') or row.get('region_id')}: locator missing from verified artifact"
                        )
                    elif not _source_text_matches(actual, row, field):
                        failures.append(
                            f"{kind} {row.get('evidence_id') or row.get('region_id')}: stored text differs from R2 source"
                        )
                    else:
                        checked += 1
                if int(metadata.get("size", 0)) != byte_size:
                    failures.append(
                        f"artifact {key}: downloaded size differs from object metadata"
                    )
            except (
                Exception
            ) as exc:  # report a safe diagnostic without secrets or document text
                failures.append(f"artifact {key}: {_safe_storage_failure(exc)}")

        if workbook_refs:
            from report_qa.application.native_document import read_xlsx_range

        for index, (key, rows) in enumerate(workbook_refs.items()):
            if progress:
                progress("r2_workbook", current=index + 1, total=len(workbook_refs))
            target = temporary_path / f"workbook-{index}{Path(key).suffix or '.xlsx'}"
            try:
                metadata = storage.head_object(key)
                storage.download_file(key, target)
                digest = _sha256_file(target)
                expected_hashes = {str(row["original_sha256"]).lower() for row in rows}
                if len(expected_hashes) != 1 or digest not in expected_hashes:
                    failures.append(f"workbook {key}: SHA-256 mismatch")
                    continue
                for row in rows:
                    origin = _origin_cell(row)
                    window = read_xlsx_range(
                        target,
                        str(row["document_version_id"]),
                        str(origin["sheet_name"]),
                        str(origin["cell"]),
                    )
                    cells = window.get("cells") or []
                    if not cells:
                        failures.append(
                            f"region {row['region_id']}: workbook cell missing"
                        )
                        continue
                    cell = cells[0]
                    if _has_source_text(row) and not _source_text_matches(
                        cell.get("text"), row, "extracted_text"
                    ):
                        failures.append(
                            f"region {row['region_id']}: stored text differs from workbook cell"
                        )
                        continue
                    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
                    mismatched = [
                        field
                        for field in XLSX_SOURCE_PAYLOAD_FIELDS
                        if field in meta
                        and not _json_equal(meta[field], cell.get(field))
                    ]
                    if mismatched:
                        failures.append(
                            f"region {row['region_id']}: stored XLSX payload differs from workbook"
                        )
                    else:
                        checked += 1
                if int(metadata.get("size", 0)) != target.stat().st_size:
                    failures.append(
                        f"workbook {key}: downloaded size differs from object metadata"
                    )
            except Exception as exc:  # never print source contents or credentials
                failures.append(f"workbook {key}: {type(exc).__name__}")

    if diagnostics is not None:
        diagnostics.update(
            {
                "checked": checked,
                "issue_count": len(failures),
                "issues": failures,
                "artifact_count": len(artifact_refs),
                "workbook_count": len(workbook_refs),
            }
        )
    if failures:
        print(
            f"PREFLIGHT FAILED: {len(failures)} issue(s), {checked} source reference(s) verified"
        )
        for failure in failures[:50]:
            print(f"- {failure}")
        if len(failures) > 50:
            print(f"- ... {len(failures) - 50} more issue(s)")
        return checked, len(failures)
    artifact_count = len(artifact_refs)
    workbook_count = len(workbook_refs)
    print(
        f"PREFLIGHT OK: {checked} source reference(s) verified; "
        f"{artifact_count} R2 artifact(s) and {workbook_count} workbook(s) hash-verified"
    )
    return checked, 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--progress",
        action="store_true",
        help="Print redacted phase/count progress immediately",
    )
    parser.add_argument(
        "--report",
        default="runtime/cutover/evidence-preflight.json",
        help="Redacted complete issue report under ignored runtime/",
    )
    args = parser.parse_args()
    report_path = (ROOT / args.report).resolve()
    if not report_path.is_relative_to((ROOT / "runtime").resolve()):
        parser.error("report must stay in ignored runtime/")
    from dotenv import load_dotenv
    from report_qa.config import Settings

    load_dotenv(ROOT / ".env", override=False)
    global settings
    settings = Settings.from_env()

    def progress(stage, **counts):
        if args.progress:
            print(
                "PREFLIGHT_PROGRESS " + json.dumps({"stage": stage, **counts}),
                flush=True,
            )

    if settings.persistence_backend != "postgres" or settings.storage_backend != "r2":
        print("Preflight requires PERSISTENCE_BACKEND=postgres and STORAGE_BACKEND=r2")
        return 2
    try:
        evidence_rows, region_rows = _load_reference_rows(progress)
        storage = build_object_storage(settings)
        diagnostics = {}
        _, failures = validate_references(
            evidence_rows,
            storage,
            region_rows,
            progress=progress,
            diagnostics=diagnostics,
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(diagnostics, indent=2), encoding="utf-8")
        return 1 if failures else 0
    except Exception as exc:
        text = str(exc).casefold()
        reason = next(
            (
                code
                for needle, code in [
                    ("statement timeout", "STATEMENT_TIMEOUT"),
                    ("connection timeout", "CONNECT_TIMEOUT"),
                    ("timeout expired", "CONNECT_TIMEOUT"),
                    ("password authentication", "AUTHENTICATION_FAILED"),
                    ("ssl", "TLS_CONNECTION_ERROR"),
                    ("connection", "CONNECTION_ERROR"),
                ]
                if needle in text
            ),
            "PREFLIGHT_ERROR",
        )
        print(
            "PREFLIGHT FAILED: "
            + json.dumps(
                {
                    "type": type(exc).__name__,
                    "sqlstate": getattr(exc, "sqlstate", None),
                    "reason": reason,
                }
            ),
            flush=True,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
