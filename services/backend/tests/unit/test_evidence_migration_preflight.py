import hashlib
import json
from pathlib import Path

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
