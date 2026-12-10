"""Authenticated original downloads bypass the worker's disposable disk cache."""

from __future__ import annotations

import re
from urllib.parse import quote
from fastapi import Request
from fastapi.responses import Response, StreamingResponse
from starlette.background import BackgroundTask
from report_qa.infrastructure.object_storage import (
    ObjectNotFoundError,
    ObjectRangeError,
    ObjectStorageError,
)
from .user_messages import user_error


def normalized_range(header: str | None, size: int) -> str | None:
    if header is None:
        return None
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not match or not any(match.groups()) or size <= 0:
        raise ValueError("RANGE_NOT_SATISFIABLE")
    first, last = match.groups()
    if not first:
        count = int(last)
        if count <= 0:
            raise ValueError("RANGE_NOT_SATISFIABLE")
        start, end = max(0, size - count), size - 1
    else:
        start, end = int(first), min(int(last), size - 1) if last else size - 1
        if start >= size or start > end:
            raise ValueError("RANGE_NOT_SATISFIABLE")
    return f"bytes={start}-{end}"


def stream_original(document: dict, request: Request, storage) -> Response:
    """Ownership has already been checked by the route; never accept a client object key."""
    size = int(document["byte_size"])
    headers = {
        "Cache-Control": "private, no-store",
        "Pragma": "no-cache",
        "Vary": "Cookie, Authorization",
        "Accept-Ranges": "bytes",
        "X-Content-Type-Options": "nosniff",
    }
    try:
        byte_range = normalized_range(request.headers.get("range"), size)
        download = storage.open_download(
            document["storage_name"], byte_range=byte_range
        )
    except (ValueError, ObjectRangeError):
        return Response(
            status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"}
        )
    except ObjectNotFoundError as exc:
        raise user_error(404, "DOCUMENT_FILE_MISSING") from exc
    if byte_range and not download.content_range:
        download.close()
        raise ObjectStorageError("R2 did not honor the requested byte range")
    filename = quote(document["file_name"], safe="")
    headers.update(
        {
            "Content-Disposition": f"inline; filename*=utf-8''{filename}",
            "Content-Length": str(download.length),
        }
    )
    if download.content_range:
        headers["Content-Range"] = download.content_range
    return StreamingResponse(
        download.chunks(),
        status_code=206 if byte_range else 200,
        media_type=document.get("content_type") or "application/octet-stream",
        headers=headers,
        background=BackgroundTask(download.close),
    )
