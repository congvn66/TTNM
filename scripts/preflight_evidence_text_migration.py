"""Read-only preflight before removing source payloads from PostgreSQL.

Run this against the current schema (before migrations 0019 and 0020). It
checks text evidence and source-region text against immutable R2 artifacts,
and checks legacy XLSX cell payloads against the original workbook on R2.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND_SRC = ROOT / "services" / "backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from report_qa.config import settings  # noqa: E402
from report_qa.infrastructure.object_storage import build_object_storage  # noqa: E402


XLSX_SOURCE_PAYLOAD_FIELDS = ("value", "display_value", "raw_value", "formula", "cached_value")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_reference_rows() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError("Install the project postgres dependencies before running preflight") from exc

    evidence_query = """SELECT ee.id AS evidence_id, ee.raw_text,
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
                        ORDER BY dr.artifact_storage_key, ee.id"""
    region_query = """SELECT sr.id AS region_id, sr.region_key, sr.extracted_text,
                             sr.meta, er.document_version_id, dv.source_format,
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
                       ORDER BY dr.artifact_storage_key, sr.id"""
    with psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=10) as connection:
        evidence_rows = list(connection.execute(evidence_query).fetchall())
        region_rows = list(connection.execute(region_query).fetchall())
    return evidence_rows, region_rows


def _source_region_text(artifact: dict[str, Any], row: dict[str, Any]) -> str | None:
    region_id = str(row["region_id"])
    region_key = str(row["region_key"])
    item_ref = str(row.get("item_ref") or "")
    for region in artifact.get("source_regions") or []:
        if (str(region.get("id")) == region_id
                or str(region.get("region_key") or "") == region_key
                or (item_ref and str(region.get("item_ref") or "") == item_ref)):
            for field in ("text", "raw_text", "extracted_text"):
                if region.get(field) is not None:
                    return str(region[field])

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
    return json.dumps(left, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str) == json.dumps(
        right, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )


def _origin_cell(row: dict[str, Any]) -> dict[str, Any] | None:
    origins = row.get("origins")
    if not isinstance(origins, list):
        meta = row.get("meta")
        origins = meta.get("origins") if isinstance(meta, dict) else None
    if not isinstance(origins, list):
        return None
    return next((item for item in origins if isinstance(item, dict) and item.get("type") == "xlsx_cell"), None)


def validate_references(
    evidence_rows: list[dict[str, Any]],
    storage: Any,
    region_rows: list[dict[str, Any]] | None = None,
) -> tuple[int, int]:
    """Verify all source text and legacy XLSX payloads have an R2 source of truth."""
    failures: list[str] = []
    region_rows = region_rows or []
    artifact_refs: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    workbook_refs: dict[str, list[dict[str, Any]]] = defaultdict(list)

    def add_artifact_reference(kind: str, row: dict[str, Any], *, locator: str) -> None:
        if (not row.get("representation_id") or row.get("representation_status") != "ready"
                or not row.get("artifact_storage_key") or not row.get("artifact_sha256") or not locator):
            failures.append(f"{kind} {row.get('evidence_id') or row.get('region_id')}: missing ready representation/locator")
            return
        artifact_refs[str(row["artifact_storage_key"])].append((kind, row))

    for row in evidence_rows:
        add_artifact_reference("evidence", row, locator=str(row.get("evidence_key") or ""))

    for row in region_rows:
        source_format = str(row.get("source_format") or "").casefold()
        meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        has_xlsx_payload = source_format == "xlsx" and any(field in meta for field in XLSX_SOURCE_PAYLOAD_FIELDS)
        if source_format == "xlsx" and (row.get("extracted_text") is not None or has_xlsx_payload):
            origin = _origin_cell(row)
            key = str(row.get("original_storage_key") or "")
            if not key or not row.get("original_sha256") or not origin or not origin.get("sheet_name") or not origin.get("cell"):
                failures.append(f"region {row['region_id']}: XLSX source locator/hash missing")
                continue
            workbook_refs[key].append(row)
        elif row.get("extracted_text") is not None:
            add_artifact_reference("region", row, locator=str(row.get("item_ref") or row.get("region_key") or ""))

    checked = 0
    with tempfile.TemporaryDirectory(prefix="sourcelens-migration-preflight-") as temporary_root:
        temporary_path = Path(temporary_root)
        for index, (key, refs) in enumerate(artifact_refs.items()):
            target = temporary_path / f"artifact-{index}.json"
            try:
                metadata = storage.head_object(key)
                storage.download_file(key, target)
                digest = _sha256_file(target)
                expected_hashes = {str(row["artifact_sha256"]).lower() for _, row in refs}
                if len(expected_hashes) != 1 or digest not in expected_hashes:
                    failures.append(f"artifact {key}: SHA-256 mismatch")
                    continue
                artifact = json.loads(target.read_text(encoding="utf-8"))
                evidence_by_key = {
                    str(item.get("evidence_key")): item
                    for item in (artifact.get("evidence_batch") or {}).get("evidences", [])
                }
                for kind, row in refs:
                    if kind == "evidence":
                        source = evidence_by_key.get(str(row["evidence_key"]))
                        actual = source.get("raw_text") if source is not None else None
                        expected = row.get("raw_text")
                    else:
                        actual = _source_region_text(artifact, row)
                        expected = row.get("extracted_text")
                    if actual is None:
                        failures.append(f"{kind} {row.get('evidence_id') or row.get('region_id')}: locator missing from verified artifact")
                    elif actual != expected:
                        failures.append(f"{kind} {row.get('evidence_id') or row.get('region_id')}: stored text differs from R2 source")
                    else:
                        checked += 1
                if int(metadata.get("size", 0)) != target.stat().st_size:
                    failures.append(f"artifact {key}: downloaded size differs from object metadata")
            except Exception as exc:  # report a safe diagnostic without secrets or document text
                failures.append(f"artifact {key}: {type(exc).__name__}")

        if workbook_refs:
            from report_qa.application.native_document import read_xlsx_range

        for index, (key, rows) in enumerate(workbook_refs.items()):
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
                        failures.append(f"region {row['region_id']}: workbook cell missing")
                        continue
                    cell = cells[0]
                    expected_text = row.get("extracted_text")
                    if expected_text is not None and cell.get("text") != expected_text:
                        failures.append(f"region {row['region_id']}: stored text differs from workbook cell")
                        continue
                    meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
                    mismatched = [field for field in XLSX_SOURCE_PAYLOAD_FIELDS
                                  if field in meta and not _json_equal(meta[field], cell.get(field))]
                    if mismatched:
                        failures.append(f"region {row['region_id']}: stored XLSX payload differs from workbook")
                    else:
                        checked += 1
                if int(metadata.get("size", 0)) != target.stat().st_size:
                    failures.append(f"workbook {key}: downloaded size differs from object metadata")
            except Exception as exc:  # never print source contents or credentials
                failures.append(f"workbook {key}: {type(exc).__name__}")

    if failures:
        print(f"PREFLIGHT FAILED: {len(failures)} issue(s), {checked} source reference(s) verified")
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
    if settings.persistence_backend != "postgres" or settings.storage_backend != "r2":
        print("Preflight requires PERSISTENCE_BACKEND=postgres and STORAGE_BACKEND=r2")
        return 2
    try:
        evidence_rows, region_rows = _load_reference_rows()
        storage = build_object_storage(settings)
        _, failures = validate_references(evidence_rows, storage, region_rows)
        return 1 if failures else 0
    except Exception as exc:
        print(f"PREFLIGHT FAILED: {type(exc).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
