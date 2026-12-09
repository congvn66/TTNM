from __future__ import annotations

import pytest

from report_qa.infrastructure.object_storage import CloudflareR2ObjectStorage, LocalObjectStorage, ObjectStorageError, validate_object_key


@pytest.mark.parametrize("key", ["documents/abc.pdf", "extractions/abc.json", "owners/a/versions/b.pdf"])
def test_server_owned_object_key_is_relative_posix(key: str) -> None:
    assert validate_object_key(key) == key


@pytest.mark.parametrize("key", ["", "../secret.pdf", "/absolute.pdf", "documents\\escape.pdf"])
def test_object_key_rejects_path_traversal(key: str) -> None:
    with pytest.raises(ObjectStorageError):
        validate_object_key(key)


def test_local_storage_is_explicit_offline_adapter() -> None:
    assert LocalObjectStorage().health() == {
        "backend": "local",
        "configured": True,
        "durability": "local_disk",
        "status": "ok",
    }


class FakeS3Client:
    def __init__(self) -> None:
        self.calls = []

    def generate_presigned_url(self, operation, **kwargs):
        self.calls.append(("presign", operation, kwargs))
        return "https://r2.invalid/signed"

    def head_object(self, **kwargs):
        self.calls.append(("head", kwargs))
        return {"ContentLength": 12, "ContentType": "application/pdf", "ETag": '"etag-1"'}

    def copy_object(self, **kwargs):
        self.calls.append(("copy", kwargs))


def r2_with_fake_client() -> tuple[CloudflareR2ObjectStorage, FakeS3Client]:
    storage = object.__new__(CloudflareR2ObjectStorage)
    storage.bucket = "private-documents"
    client = FakeS3Client()
    storage._client = client
    return storage, client


def test_r2_presigns_only_the_named_pdf_put_and_bounds_url_lifetime() -> None:
    storage, client = r2_with_fake_client()

    assert storage.presign_put("staging/user/upload/1.pdf", content_type="application/pdf", expires_seconds=9999) == "https://r2.invalid/signed"

    _, operation, call = client.calls[0]
    assert operation == "put_object"
    assert call["Params"] == {"Bucket": "private-documents", "Key": "staging/user/upload/1.pdf", "ContentType": "application/pdf"}
    assert call["ExpiresIn"] == 900
    assert call["HttpMethod"] == "PUT"


def test_r2_head_normalizes_etag_and_copy_is_fenced_to_source_etag() -> None:
    storage, client = r2_with_fake_client()

    assert storage.head_object("staging/user/upload/1.pdf") == {
        "size": 12,
        "content_type": "application/pdf",
        "etag": "etag-1",
    }
    storage.copy_object("staging/user/upload/1.pdf", "verified/user/doc/version.pdf", source_etag='"etag-1"')

    _, args = client.calls[1]
    assert args["Key"] == "verified/user/doc/version.pdf"
    assert args["CopySourceIfMatch"] == '"etag-1"'
    assert args["MetadataDirective"] == "COPY"



def test_r2_opens_only_the_server_key_and_requested_range():
    from io import BytesIO
    storage,client = r2_with_fake_client()
    calls = []
    def get_object(**kwargs):
        calls.append(kwargs)
        return {"Body":BytesIO(b"2345"),"ContentLength":4,"ContentRange":"bytes 2-5/10"}
    client.get_object = get_object
    download = storage.open_download("verified/owner/file.pdf",byte_range="bytes=2-5")
    assert calls == [{"Bucket":"private-documents","Key":"verified/owner/file.pdf","Range":"bytes=2-5"}]
    assert download.length == 4 and b"".join(download.chunks()) == b"2345" and download.body.closed
