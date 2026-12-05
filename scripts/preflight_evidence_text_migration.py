"""Read-only preflight before applying migration 0020 on PostgreSQL + R2."""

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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_reference_rows() -> list[dict[str, Any]]:
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError("Install the project postgres dependencies before running preflight") from exc

    query = """SELECT ee.id AS evidence_id, ee.value_kind, ee.data_status, ee.raw_text,
                      sr.meta->>'evidence_key' AS evidence_key,
                      b.item_ref, b.representation_id,
                      dr.status AS representation_status, dr.artifact_storage_key,
                      dr.artifact_sha256
                 FROM extracted_evidences ee
                 JOIN source_regions sr ON sr.id=ee.source_region_id
                 JOIN extraction_runs er ON er.id=ee.extraction_run_id
                 LEFT JOIN source_region_bindings b ON b.source_region_id=sr.id
                 LEFT JOIN document_representations dr
                   ON dr.id=b.representation_id AND dr.document_version_id=b.document_version_id
                WHERE ee.value_kind='text' AND ee.data_status='valid'
                ORDER BY dr.artifact_storage_key, ee.id"""
    with psycopg.connect(settings.database_url, row_factory=dict_row, connect_timeout=10) as connection:
        return list(connection.execute(query).fetchall())


def validate_references(rows: list[dict[str, Any]], storage: Any) -> tuple[int, int]:
    failures: list[str] = []
    by_artifact: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if (not row.get("representation_id") or row.get("representation_status") != "ready"
                or not row.get("artifact_storage_key") or not row.get("artifact_sha256")
                or not row.get("evidence_key")):
            failures.append(f"evidence {row['evidence_id']}: missing ready representation/evidence locator")
            continue
        by_artifact[str(row["artifact_storage_key"])].append(row)

    checked = 0
    with tempfile.TemporaryDirectory(prefix="sourcelens-migration-preflight-") as temporary_root:
        temporary_path = Path(temporary_root)
        for index, (key, artifact_rows) in enumerate(by_artifact.items()):
            target = temporary_path / f"artifact-{index}.json"
            try:
                metadata = storage.head_object(key)
                storage.download_file(key, target)
                digest = _sha256_file(target)
                expected = {str(row["artifact_sha256"]).lower() for row in artifact_rows}
                if len(expected) != 1 or digest not in expected:
                    failures.append(f"artifact {key}: SHA-256 mismatch")
                    continue
                artifact = json.loads(target.read_text(encoding="utf-8"))
                evidence_by_key = {
                    str(item.get("evidence_key")): item
                    for item in (artifact.get("evidence_batch") or {}).get("evidences", [])
                }
                for row in artifact_rows:
                    source = evidence_by_key.get(str(row["evidence_key"]))
                    if source is None:
                        failures.append(f"evidence {row['evidence_id']}: key missing from verified artifact")
                    elif row.get("raw_text") is not None and source.get("raw_text") != row["raw_text"]:
                        failures.append(f"evidence {row['evidence_id']}: stored text differs from R2 source")
                    else:
                        checked += 1
                if int(metadata.get("size", 0)) != target.stat().st_size:
                    failures.append(f"artifact {key}: downloaded size differs from object metadata")
            except Exception as exc:  # report a safe diagnostic without secrets or document text
                failures.append(f"artifact {key}: {type(exc).__name__}")

    if failures:
        print(f"PREFLIGHT FAILED: {len(failures)} issue(s), {checked} evidence reference(s) verified")
        for failure in failures[:50]:
            print(f"- {failure}")
        if len(failures) > 50:
            print(f"- ... {len(failures) - 50} more issue(s)")
        return checked, len(failures)
    print(f"PREFLIGHT OK: {checked} valid text evidence reference(s), {len(by_artifact)} R2 artifact(s) hash-verified")
    return checked, 0


def main() -> int:
    if settings.persistence_backend != "postgres" or settings.storage_backend != "r2":
        print("Preflight requires PERSISTENCE_BACKEND=postgres and STORAGE_BACKEND=r2")
        return 2
    try:
        rows = _load_reference_rows()
        storage = build_object_storage(settings)
        _, failures = validate_references(rows, storage)
        return 1 if failures else 0
    except Exception as exc:
        print(f"PREFLIGHT FAILED: {type(exc).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
