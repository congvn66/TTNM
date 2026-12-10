import hashlib
import json
import pytest
from scripts.restore_public_backup_qa import require_complete_backup


def test_partial_dump_is_never_accepted_for_restore(tmp_path):
    with pytest.raises(ValueError, match="completed"):
        require_complete_backup(tmp_path / "public.dump.partial")


def test_complete_backup_requires_matching_manifest_size_and_sha256(tmp_path):
    path = tmp_path / "public.dump"
    body = b"PGDMP-test-fixture"
    path.write_bytes(body)
    manifest = {
        "file": path.name,
        "byte_size": len(body),
        "sha256": hashlib.sha256(body).hexdigest(),
    }
    metadata = path.with_name(path.name + ".json")
    metadata.write_text(json.dumps(manifest), encoding="utf-8")
    assert require_complete_backup(path) == manifest
    path.write_bytes(b"PGDMP-test-changed")
    with pytest.raises(ValueError, match="mismatch"):
        require_complete_backup(path)
