import hashlib
import io
import json
from pathlib import Path
from uuid import uuid4

from scripts.preflight_evidence_text_migration import validate_references


class _ObjectStorage:
    def __init__(self, body: bytes):
        self.body = body

    def head_object(self, key: str):
        assert key == "extractions/run.json"
        return {"size": len(self.body)}

    def download_file(self, key: str, destination: Path):
        assert key == "extractions/run.json"
        destination.write_bytes(self.body)


class _MappedObjectStorage:
    def __init__(self, objects: dict[str, bytes]):
        self.objects = objects

    def head_object(self, key: str):
        return {"size": len(self.objects[key])}

    def download_file(self, key: str, destination: Path):
        destination.write_bytes(self.objects[key])


def _row(body: bytes, *, expected_text: str = "Revenue was 10"):
    return {
        "evidence_id": "ev-1", "value_kind": "text", "data_status": "valid",
        "raw_text": expected_text, "evidence_key": "ev-1-key", "item_ref": "#/texts/1",
        "representation_id": "rep-1", "representation_status": "ready",
        "artifact_storage_key": "extractions/run.json",
        "artifact_sha256": hashlib.sha256(body).hexdigest(),
    }


def test_migration_preflight_verifies_hash_key_and_exact_source_text():
    body = json.dumps({"evidence_batch": {"evidences": [{
        "evidence_key": "ev-1-key", "raw_text": "Revenue was 10",
    }]}}, separators=(",", ":")).encode()

    checked, failures = validate_references([_row(body)], _ObjectStorage(body))

    assert checked == 1
    assert failures == 0


def test_migration_preflight_fails_if_text_differs_from_r2_artifact():
    body = json.dumps({"evidence_batch": {"evidences": [{
        "evidence_key": "ev-1-key", "raw_text": "Revenue was 11",
    }]}}, separators=(",", ":")).encode()

    checked, failures = validate_references([_row(body)], _ObjectStorage(body))

    assert checked == 0
    assert failures == 1


def test_migration_preflight_verifies_legacy_source_region_text_against_artifact():
    body = json.dumps({"source_regions": [{
        "id": "region-1", "region_key": "paragraph-1", "text": "Exact paragraph",
    }]}).encode()
    row = {
        "region_id": "region-1", "region_key": "paragraph-1", "extracted_text": "Exact paragraph",
        "source_format": "pdf", "item_ref": "#/texts/1", "representation_id": "rep-1",
        "representation_status": "ready", "artifact_storage_key": "extractions/run.json",
        "artifact_sha256": hashlib.sha256(body).hexdigest(),
    }

    checked, failures = validate_references([], _ObjectStorage(body), [row])

    assert checked == 1
    assert failures == 0


def test_migration_preflight_fails_when_legacy_region_text_has_no_artifact_locator():
    body = json.dumps({"source_regions": []}).encode()
    row = {
        "region_id": "region-1", "region_key": "paragraph-1", "extracted_text": "Only in database",
        "source_format": "pdf", "item_ref": "#/texts/1", "representation_id": "rep-1",
        "representation_status": "ready", "artifact_storage_key": "extractions/run.json",
        "artifact_sha256": hashlib.sha256(body).hexdigest(),
    }

    checked, failures = validate_references([], _ObjectStorage(body), [row])

    assert checked == 0
    assert failures == 1


def test_migration_preflight_verifies_legacy_xlsx_cell_payload_against_workbook():
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Q1"
    sheet["A1"] = "Revenue"
    buffer = io.BytesIO()
    workbook.save(buffer)
    body = buffer.getvalue()
    workbook.close()
    version_id = str(uuid4())
    row = {
        "region_id": "region-xlsx-1", "region_key": "#/sheets/Q1/cells/A1",
        "extracted_text": "Revenue", "source_format": "xlsx", "document_version_id": version_id,
        "original_storage_key": "documents/source.xlsx", "original_sha256": hashlib.sha256(body).hexdigest(),
        "meta": {"source_format": "xlsx", "value": "Revenue", "display_value": "Revenue", "raw_value": "Revenue"},
        "origins": [{"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}],
    }

    checked, failures = validate_references([], _MappedObjectStorage({"documents/source.xlsx": body}), [row])

    assert checked == 1
    assert failures == 0
