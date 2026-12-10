from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
import pytest
from scripts.publish_backfill_artifacts import publish_one, validate_staged
from report_qa.infrastructure.object_storage import (
    CloudflareR2ObjectStorage,
    ObjectStorageError,
    ObjectDownload,
)


def test_conditional_put_never_falls_back_to_overwrite(tmp_path):
    storage = object.__new__(CloudflareR2ObjectStorage)
    storage.bucket = "test-only"
    body = b"source"
    path = tmp_path / "source.json"
    path.write_bytes(body)
    calls = []

    class PreconditionFailed(Exception):
        response = {"Error": {"Code": "PreconditionFailed"}}

    def put(**kwargs):
        calls.append(kwargs)
        assert kwargs["Body"].read() == body and kwargs["IfNoneMatch"] == "*"
        raise PreconditionFailed()

    storage._client = SimpleNamespace(put_object=put)
    assert not storage.upload_immutable_file(
        "extractions/test.json",
        path,
        content_type="application/json",
        expected_sha256=sha256(body).hexdigest(),
    )
    assert len(calls) == 1
    with pytest.raises(ObjectStorageError, match="source hash mismatch"):
        storage.upload_immutable_file(
            "extractions/test.json",
            path,
            content_type="application/json",
            expected_sha256="0" * 64,
        )
    assert len(calls) == 1


def test_publish_is_idempotent_and_verifies_existing_bytes_without_overwrite(tmp_path):
    body = b"source"
    path = tmp_path / "source.json"
    path.write_bytes(body)
    row = {
        "run_id": str(uuid4()),
        "key": "extractions/test.json",
        "sha256": sha256(body).hexdigest(),
    }
    objects = {}
    uploads = []

    class Storage:
        def upload_immutable_file(self, key, path, **kwargs):
            uploads.append(key)
            if key in objects:
                return False
            objects[key] = path.read_bytes()
            return True

        def open_download(self, key):
            return ObjectDownload(BytesIO(objects[key]), len(objects[key]))

    storage = Storage()
    assert publish_one(storage, row, path)["created"]
    assert not publish_one(storage, row, path)["created"]
    objects[row["key"]] = b"conflicting object"
    with pytest.raises(RuntimeError, match="HASH_OR_SIZE_MISMATCH"):
        publish_one(storage, row, path)
    assert objects[row["key"]] == b"conflicting object"


def test_staged_content_key_and_bytes_are_checked_before_publishing(tmp_path):
    body = b"source"
    digest = sha256(body).hexdigest()
    run = str(uuid4())
    row = {
        "run_id": run,
        "sha256": digest,
        "key": f"extractions/legacy-{run}-{digest}.json",
    }
    path = tmp_path / (row["key"].split("/")[-1])
    path.write_bytes(body)
    assert validate_staged(row, tmp_path) == path
    path.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="SOURCE_CHANGED"):
        validate_staged(row, tmp_path)


def test_runtime_publication_uses_conditional_put_and_verifies_committed_bytes(
    monkeypatch, tmp_path
):
    from report_qa.api import object_storage_runtime as runtime

    path = tmp_path / "source.json"
    path.write_bytes(b"source")
    calls = []

    class Storage:
        def upload_immutable_file(self, key, source, **kwargs):
            calls.append((key, kwargs))
            return False

        def open_download(self, key):
            return ObjectDownload(BytesIO(b"source"), 6)

    monkeypatch.setattr(runtime, "uses_remote_object_storage", lambda: True)
    monkeypatch.setattr(runtime, "object_storage", Storage())
    runtime.persist_extraction_cache("run.json", path)
    assert calls == [
        (
            "extractions/run.json",
            {
                "content_type": "application/json",
                "expected_sha256": sha256(b"source").hexdigest(),
            },
        )
    ]
    monkeypatch.setattr(
        runtime.object_storage,
        "open_download",
        lambda _: ObjectDownload(BytesIO(b"changed"), 7),
    )
    with pytest.raises(ObjectStorageError, match="hash mismatch"):
        runtime.persist_extraction_cache("run.json", path)
