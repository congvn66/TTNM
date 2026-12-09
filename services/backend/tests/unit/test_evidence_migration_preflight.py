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

    def open_download(self, key):
        from report_qa.infrastructure.object_storage import ObjectDownload

        assert key == "extractions/run.json"
        return ObjectDownload(io.BytesIO(self.body), len(self.body))


class _MappedObjectStorage:
    def __init__(self, objects: dict[str, bytes]):
        self.objects = objects

    def head_object(self, key: str):
        return {"size": len(self.objects[key])}

    def download_file(self, key: str, destination: Path):
        destination.write_bytes(self.objects[key])

    def open_download(self, key):
        from report_qa.infrastructure.object_storage import ObjectDownload

        return ObjectDownload(io.BytesIO(self.objects[key]), len(self.objects[key]))


def _row(body: bytes, *, expected_text: str = "Revenue was 10"):
    return {
        "evidence_id": "ev-1",
        "value_kind": "text",
        "data_status": "valid",
        "raw_text": expected_text,
        "evidence_key": "ev-1-key",
        "item_ref": "#/texts/1",
        "representation_id": "rep-1",
        "representation_status": "ready",
        "artifact_storage_key": "extractions/run.json",
        "artifact_sha256": hashlib.sha256(body).hexdigest(),
    }


def test_migration_preflight_verifies_hash_key_and_exact_source_text():
    body = json.dumps(
        {
            "evidence_batch": {
                "evidences": [
                    {
                        "evidence_key": "ev-1-key",
                        "raw_text": "Revenue was 10",
                    }
                ]
            }
        },
        separators=(",", ":"),
    ).encode()

    checked, failures = validate_references([_row(body)], _ObjectStorage(body))

    assert checked == 1
    assert failures == 0


def test_migration_preflight_fails_if_text_differs_from_r2_artifact():
    body = json.dumps(
        {
            "evidence_batch": {
                "evidences": [
                    {
                        "evidence_key": "ev-1-key",
                        "raw_text": "Revenue was 11",
                    }
                ]
            }
        },
        separators=(",", ":"),
    ).encode()

    checked, failures = validate_references([_row(body)], _ObjectStorage(body))

    assert checked == 0
    assert failures == 1


def test_migration_preflight_verifies_legacy_source_region_text_against_artifact():
    body = json.dumps(
        {
            "source_regions": [
                {
                    "id": "region-1",
                    "region_key": "paragraph-1",
                    "text": "Exact paragraph",
                }
            ]
        }
    ).encode()
    row = {
        "region_id": "region-1",
        "region_key": "paragraph-1",
        "extracted_text": "Exact paragraph",
        "source_format": "pdf",
        "item_ref": "#/texts/1",
        "representation_id": "rep-1",
        "representation_status": "ready",
        "artifact_storage_key": "extractions/run.json",
        "artifact_sha256": hashlib.sha256(body).hexdigest(),
    }

    checked, failures = validate_references([], _ObjectStorage(body), [row])

    assert checked == 1
    assert failures == 0


def test_migration_preflight_fails_when_legacy_region_text_has_no_artifact_locator():
    body = json.dumps({"source_regions": []}).encode()
    row = {
        "region_id": "region-1",
        "region_key": "paragraph-1",
        "extracted_text": "Only in database",
        "source_format": "pdf",
        "item_ref": "#/texts/1",
        "representation_id": "rep-1",
        "representation_status": "ready",
        "artifact_storage_key": "extractions/run.json",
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
        "region_id": "region-xlsx-1",
        "region_key": "#/sheets/Q1/cells/A1",
        "extracted_text": "Revenue",
        "source_format": "xlsx",
        "document_version_id": version_id,
        "original_storage_key": "documents/source.xlsx",
        "original_sha256": hashlib.sha256(body).hexdigest(),
        "meta": {
            "source_format": "xlsx",
            "value": "Revenue",
            "display_value": "Revenue",
            "raw_value": "Revenue",
        },
        "origins": [{"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}],
    }

    checked, failures = validate_references(
        [], _MappedObjectStorage({"documents/source.xlsx": body}), [row]
    )

    assert checked == 1
    assert failures == 0


def test_preflight_compares_database_hashes_without_shipping_source_text():
    body = json.dumps(
        {"source_regions": [{"id": "r1", "text": "Nội dung gốc"}]}
    ).encode()
    row = {
        "region_id": "r1",
        "region_key": "paragraph-1",
        "source_format": "pdf",
        "has_extracted_text": True,
        "extracted_text_sha256": hashlib.sha256("Nội dung gốc".encode()).hexdigest(),
        "item_ref": "#/texts/1",
        "representation_id": "rep",
        "representation_status": "ready",
        "artifact_storage_key": "extractions/run.json",
        "artifact_sha256": hashlib.sha256(body).hexdigest(),
    }
    assert validate_references([], _ObjectStorage(body), [row]) == (1, 0)
    row["extracted_text_sha256"] = "0" * 64
    assert validate_references([], _ObjectStorage(body), [row]) == (0, 1)


def test_preflight_progress_exposes_counts_but_no_source_content_or_credentials():
    events = []
    body = json.dumps(
        {
            "evidence_batch": {
                "evidences": [
                    {"evidence_key": "ev-1-key", "raw_text": "Revenue was 10"}
                ]
            }
        }
    ).encode()
    assert validate_references(
        [_row(body)],
        _ObjectStorage(body),
        progress=lambda stage, **fields: events.append((stage, fields)),
    ) == (1, 0)
    assert events == [("r2_artifact", {"current": 1, "total": 1})]


def test_preflight_keeps_complete_redacted_issue_report_without_source_text():
    diagnostics = {}
    body = json.dumps({"source_regions": []}).encode()
    rows = [
        {
            "region_id": "r1",
            "region_key": "secret-key",
            "extracted_text": "private-source-content",
            "source_format": "pdf",
        }
    ]
    assert validate_references(
        [], _ObjectStorage(body), rows, diagnostics=diagnostics
    ) == (0, 1)
    assert diagnostics["issue_count"] == len(diagnostics["issues"]) == 1
    assert "private-source-content" not in json.dumps(diagnostics)


def test_source_region_exact_id_beats_a_conflicting_legacy_key():
    from scripts.preflight_evidence_text_migration import _source_region_text

    artifact = {
        "source_regions": [
            {"id": "other", "region_key": "key", "text": "wrong"},
            {"id": "right", "region_key": "key", "text": "correct"},
        ]
    }
    assert (
        _source_region_text(artifact, {"region_id": "right", "region_key": "key"})
        == "correct"
    )
    assert (
        _source_region_text(artifact, {"region_id": "absent", "region_key": "key"})
        is None
    )


def test_json_preflight_stream_closes_on_budget_error_and_never_creates_cache():
    import pytest
    from scripts.preflight_evidence_text_migration import _read_json_artifact
    from report_qa.infrastructure.object_storage import ObjectDownload

    body = io.BytesIO(b"{}")

    class Storage:
        def open_download(self, key):
            return ObjectDownload(body, 1_000_000)

        def download_file(self, *args):
            pytest.fail("JSON preflight must stream")

    with pytest.raises(RuntimeError, match="BYTE_BUDGET"):
        _read_json_artifact(Storage(), "extractions/source.json", max_bytes=100)
    assert body.closed


def test_storage_error_report_keeps_causes_without_driver_secret_text():
    from scripts.preflight_evidence_text_migration import _safe_storage_failure
    from report_qa.infrastructure.object_storage import ObjectStorageError

    inner = PermissionError("private-token-and-local-path")
    outer = ObjectStorageError("safe")
    outer.__cause__ = inner
    report = _safe_storage_failure(outer)
    assert (
        "PermissionError" in report
        and "ObjectStorageError" in report
        and "private-token" not in report
    )


def test_storage_error_report_handles_non_mapping_response():
    from scripts.preflight_evidence_text_migration import _safe_storage_failure

    for response in (None, "private-url", {"Error": None}):
        exc = ConnectionResetError("private-token")
        exc.response = response
        report = _safe_storage_failure(exc)
        assert "ConnectionResetError" in report
        assert "private" not in report


def test_preflight_retries_interrupted_stream_with_fresh_hash_and_closed_body(
    monkeypatch,
):
    from scripts import preflight_evidence_text_migration as preflight
    from report_qa.infrastructure.object_storage import ObjectDownload

    monkeypatch.setattr(preflight.time, "sleep", lambda delay: None)
    opened = []
    payload = b'{"value":42}'

    class Interrupted(io.BytesIO):
        def read(self, size=-1):
            if self.tell():
                raise ConnectionResetError("private-url")
            return super().read(3)

    class Storage:
        def open_download(self, key):
            stream = Interrupted(payload) if not opened else io.BytesIO(payload)
            opened.append(stream)
            return ObjectDownload(stream, len(payload))

    artifact, digest, size = preflight._read_json_artifact(
        Storage(), "extractions/test.json"
    )
    assert artifact == {"value": 42}
    assert digest == hashlib.sha256(payload).hexdigest()
    assert size == len(payload)
    assert len(opened) == 2 and all(stream.closed for stream in opened)


def test_preflight_stream_retry_is_bounded_and_does_not_retry_corrupt_json(monkeypatch):
    import pytest
    from scripts import preflight_evidence_text_migration as preflight
    from report_qa.infrastructure.object_storage import ObjectDownload

    monkeypatch.setattr(preflight.time, "sleep", lambda delay: None)

    class Storage:
        def __init__(self, transient):
            self.calls = 0
            self.transient = transient

        def open_download(self, key):
            self.calls += 1
            if self.transient:
                raise ConnectionResetError("private-url")
            return ObjectDownload(io.BytesIO(b"invalid"), 7)

    transient = Storage(True)
    with pytest.raises(ConnectionResetError):
        preflight._read_json_artifact(transient, "extractions/test.json")
    assert transient.calls == 3
    corrupt = Storage(False)
    with pytest.raises(ValueError):
        preflight._read_json_artifact(corrupt, "extractions/test.json")
    assert corrupt.calls == 1
