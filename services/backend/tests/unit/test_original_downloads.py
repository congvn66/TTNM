from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from report_qa.api.file_stream import normalized_range
from report_qa.infrastructure.object_storage import ObjectDownload


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("bytes=2-5", "bytes=2-5"),
        ("bytes=8-", "bytes=8-9"),
        ("bytes=-3", "bytes=7-9"),
        ("bytes=0-999", "bytes=0-9"),
    ],
)
def test_normalize_single_http_range(header, expected):
    assert normalized_range(header, 10) == expected


@pytest.mark.parametrize(
    "header",
    [
        "bytes=",
        "bytes=-",
        "bytes=-0",
        "bytes=10-",
        "bytes=5-2",
        "bytes=0-2,5-8",
        "items=1-3",
    ],
)
def test_bad_or_multiple_ranges_are_rejected(header):
    with pytest.raises(ValueError):
        normalized_range(header, 10)


def test_r2_http_download_does_not_touch_worker_cache_and_honors_ranges(monkeypatch):
    from report_qa.api import main

    calls, bodies = [], []
    content = b"0123456789"

    def open_download(key, byte_range=None):
        calls.append((key, byte_range))
        body = BytesIO(content[2:6] if byte_range else content)
        bodies.append(body)
        return ObjectDownload(
            body, 4 if byte_range else 10, "bytes 2-5/10" if byte_range else None
        )

    monkeypatch.setattr(main, "uses_remote_object_storage", lambda: True)
    monkeypatch.setattr(main, "owner_id_for_request", lambda request: "owner")

    def document(sid, did, owner):
        if did == "foreign":
            raise HTTPException(404, detail={"code": "DOCUMENT_NOT_FOUND"})
        return {
            "byte_size": 10,
            "storage_name": "verified/owner/doc.pdf",
            "content_type": "application/pdf",
            "file_name": "Báo cáo.pdf",
        }

    monkeypatch.setattr(main, "get_document", document)
    monkeypatch.setattr(
        main, "object_storage", SimpleNamespace(open_download=open_download)
    )
    cache = Mock(
        side_effect=AssertionError("HTTP download must not access worker disk cache")
    )
    monkeypatch.setattr(main, "cache_document", cache)
    client = TestClient(main.app)
    url = "/api/v1/sessions/chat/documents/doc/file"
    full = client.get(url)
    assert full.status_code == 200 and full.content == content
    assert full.headers["cache-control"] == "private, no-store"
    assert "filename*=utf-8''B%C3%A1o" in full.headers["content-disposition"]
    part = client.get(url, headers={"Range": "bytes=2-5"})
    assert (
        part.status_code == 206
        and part.content == b"2345"
        and part.headers["content-range"] == "bytes 2-5/10"
    )
    assert client.get(url, headers={"Range": "bytes=15-"}).status_code == 416
    assert client.get(url.replace("/doc/file", "/foreign/file")).status_code == 404
    assert calls == [
        ("verified/owner/doc.pdf", None),
        ("verified/owner/doc.pdf", "bytes=2-5"),
    ]
    assert all(body.closed for body in bodies)
    cache.assert_not_called()


def test_download_reads_bounded_chunks_and_closes_on_consumer_stop():
    class TrackedBody(BytesIO):
        def read(self, size=-1):
            assert 0 < size <= 64 * 1024
            return super().read(size)

    body = TrackedBody(b"x" * (150 * 1024))
    chunks = ObjectDownload(body, 150 * 1024).chunks()
    assert len(next(chunks)) == 64 * 1024
    chunks.close()
    assert body.closed
