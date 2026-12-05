"""Control-plane API for direct browser-to-R2 uploads.

The signed URL is returned only by create/renew and is never persisted or
included in status/list responses. PDF bytes bypass FastAPI entirely.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from report_qa.application.file_formats import FORMATS, FileFormatError, MAX_DOCUMENT_BYTES, verify_declared_format
from report_qa.config import settings
from report_qa.infrastructure.object_storage import ObjectStorageError
from report_qa.infrastructure.postgres.job_queue import PostgresJobQueue
from report_qa.infrastructure.postgres.upload_repository import PostgresUploadRepository, UploadRepositoryError

from .auth import owner_id_for_request
from .object_storage_runtime import object_storage


router = APIRouter(tags=["uploads"])
_filename_controls = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_MESSAGES = {
    "DIRECT_UPLOAD_UNAVAILABLE": "Tải trực tiếp chưa được bật cho môi trường này.",
    "UPLOAD_WORKER_UNAVAILABLE": "Dịch vụ xác minh tệp chưa sẵn sàng. Tệp chưa được gửi đi.",
    "PDF_REQUIRED": "Chỉ nhận tệp PDF.",
    "UNSUPPORTED_FILE_TYPE": "Định dạng chưa được hỗ trợ. Hãy chọn PDF, Markdown, DOCX hoặc XLSX.",
    "FILE_TYPE_MISMATCH": "Phần mở rộng và loại nội dung của tệp không khớp.",
    "INVALID_OFFICE_DOCUMENT": "Tệp Office không đúng cấu trúc hoặc đã bị hỏng.",
    "EMPTY_DOCUMENT": "Tệp không có nội dung.",
    "DOCUMENT_TOO_LARGE": "Tệp lớn hơn 100 MiB.",
    "INVALID_DOCX": "Không đọc được tài liệu Word này.",
    "INVALID_XLSX": "Không đọc được bảng tính Excel này.",
    "MARKDOWN_NOT_UTF8": "Tệp Markdown phải được mã hóa UTF-8.",
    "MARKDOWN_BINARY_CONTENT": "Tệp Markdown chứa dữ liệu không phải văn bản.",
    "DOCUMENT_EXPANSION_LIMIT": "Tệp nén có nội dung giải nén vượt giới hạn an toàn.",
    "DOCUMENT_BLOCK_LIMIT": "Tài liệu có quá nhiều thành phần để xử lý an toàn.",
    "XLSX_SHEET_LIMIT": "Bảng tính có quá nhiều sheet.",
    "XLSX_DIMENSION_LIMIT": "Phạm vi bảng tính vượt giới hạn xử lý.",
    "EMPTY_PDF": "Tệp PDF đang trống.",
    "PDF_TOO_LARGE": "Tệp vượt quá giới hạn 100 MiB.",
    "UPLOAD_HASH_INVALID": "Mã kiểm tra tệp không hợp lệ.",
    "IDEMPOTENCY_KEY_INVALID": "Không thể nhận diện lần tải lên này. Hãy thử lại.",
    "IDEMPOTENCY_CONFLICT": "Yêu cầu tải lên bị thay đổi trong khi đang thử lại.",
    "UPLOAD_QUOTA_EXCEEDED": "Bạn đang có quá nhiều tệp chờ tải lên. Hãy đợi hoặc hủy một tệp.",
    "GUEST_UPLOAD_LIMIT": "Phiên dùng thử đã hết lượt tải tài liệu hôm nay.",
    "UPLOAD_NOT_FOUND": "Không tìm thấy lần tải lên.",
    "UPLOAD_NOT_RENEWABLE": "Lần tải lên này không thể cấp lại đường truyền.",
    "UPLOAD_NOT_COMPLETABLE": "Tệp chưa sẵn sàng để xác nhận. Hãy tải lên lại.",
    "UPLOAD_FINALIZE_IN_PROGRESS": "Tệp đang được xác nhận.",
    "UPLOAD_SIZE_MISMATCH": "Kích thước tệp tải lên không khớp.",
    "UPLOAD_SOURCE_CHANGED": "Tệp đã thay đổi trong lúc xác nhận. Hãy tải lên lại.",
    "UPLOAD_FINALIZE_STALE": "Lần xác nhận đã hết hiệu lực. Hãy thử lại.",
    "UPLOAD_ALREADY_COMPLETED": "Tài liệu đã được thêm vào thư viện.",
    "UPLOAD_TARGET_NOT_FOUND": "Không tìm thấy phiên đích trong dự án này.",
    "PROJECT_NOT_FOUND": "Không tìm thấy dự án.",
    "FOLDER_NOT_FOUND": "Không tìm thấy thư mục.",
    "SESSION_NOT_FOUND": "Không tìm thấy phiên làm việc.",
    "UPLOAD_OWNER_NOT_FOUND": "Tài khoản không còn hoạt động.",
    "OBJECT_STORAGE_UNAVAILABLE": "Không thể kết nối kho lưu trữ tệp lúc này.",
    "DATABASE_UNAVAILABLE": "Không thể kết nối dữ liệu lúc này.",
}


class UploadCreateRequest(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    byte_size: int = Field(gt=0)
    content_type: str = Field(default="application/octet-stream", max_length=100)
    client_sha256: str | None = Field(default=None, max_length=64)
    target_chat_id: UUID | None = None
    folder_id: UUID | None = None


class UploadCompleteRequest(BaseModel):
    attempt_no: int = Field(ge=1)


def _repo() -> PostgresUploadRepository:
    return PostgresUploadRepository(settings.database_url)


def _queue() -> PostgresJobQueue:
    return PostgresJobQueue(settings.database_url)


def _available() -> None:
    if not (settings.direct_upload_enabled and settings.persistence_backend == "postgres" and settings.storage_backend == "r2"):
        raise HTTPException(status_code=503, detail={"code": "DIRECT_UPLOAD_UNAVAILABLE", "message": _MESSAGES["DIRECT_UPLOAD_UNAVAILABLE"]})
    try:
        if not _queue().worker_supports(kind="validate_uploaded_object"):
            raise HTTPException(status_code=503, detail={"code": "UPLOAD_WORKER_UNAVAILABLE", "message": _MESSAGES["UPLOAD_WORKER_UNAVAILABLE"]})
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=503, detail={"code": "DATABASE_UNAVAILABLE", "message": _MESSAGES["DATABASE_UNAVAILABLE"]}) from exc


def _error(exc: UploadRepositoryError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail={"code": exc.code, "message": _MESSAGES.get(exc.code, "Không thể xử lý lần tải lên.")})


def _safe_name(value: str, content_type: str) -> tuple[str, str, str]:
    name = _filename_controls.sub("", value.replace("\\", "/").split("/")[-1]).strip()
    spec = verify_declared_format(name, content_type)
    extension = next((item for item in spec.extensions if name.casefold().endswith(item)), None)
    if extension is None:
        raise FileFormatError("UNSUPPORTED_FILE_TYPE")
    if len(name) > 255:
        suffix = extension
        stem = name[:-len(suffix)][:255-len(suffix)].rstrip()
        name = f"{stem}{suffix}"
    return name, spec.key, spec.canonical_content_type


def _upload_response(intent: dict[str, Any], attempt: dict[str, Any], *, include_url: bool = True) -> dict[str, Any]:
    result: dict[str, Any] = {
        "upload_id": intent["id"], "document_id": intent["document_id"], "status": intent["status"],
        "phase": "uploading" if intent["status"] == "created" else intent["status"],
        "attempt_no": int(attempt["attempt_no"]), "intent_expires_at": intent["intent_expires_at"],
        "source_format": intent["source_format"],
        "limits": {"max_bytes": MAX_DOCUMENT_BYTES},
    }
    if include_url and intent["status"] == "created":
        try:
            result["upload"] = {
                "method": "PUT",
                "url": object_storage.presign_put(attempt["staging_key"], content_type=intent["declared_content_type"], expires_seconds=300),
                "headers": {"Content-Type": intent["declared_content_type"]},
                "expires_at": attempt["signed_expires_at"].astimezone().isoformat() if hasattr(attempt["signed_expires_at"], "astimezone") else attempt["signed_expires_at"],
            }
        except ObjectStorageError as exc:
            raise HTTPException(status_code=503, detail={"code": "OBJECT_STORAGE_UNAVAILABLE", "message": _MESSAGES["OBJECT_STORAGE_UNAVAILABLE"]}) from exc
    return result


def _create(*, owner_id: UUID, project_id: UUID, session_id: UUID | None, payload: UploadCreateRequest, key: str) -> dict[str, Any]:
    _available()
    try:
        safe_name, _source_format, content_type = _safe_name(payload.file_name, payload.content_type)
        intent, attempt = _repo().create(
            owner_id=owner_id, project_id=project_id, session_id=session_id, target_chat_id=payload.target_chat_id,
            folder_id=payload.folder_id, file_name=safe_name, byte_size=payload.byte_size,
            content_type=content_type, client_sha256=payload.client_sha256, idempotency_key=key,
        )
        if intent["status"] == "created" and attempt["signed_expires_at"] <= datetime.now(timezone.utc):
            intent, attempt = _repo().renew(owner_id=owner_id, upload_id=UUID(intent["id"]))
        return _upload_response(intent, attempt)
    except UploadRepositoryError as exc:
        raise _error(exc) from exc
    except FileFormatError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": _MESSAGES.get(exc.code, "Định dạng tệp không hợp lệ.")}) from exc


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"


@router.get("/api/v1/uploads/capability", summary="Check whether direct upload is ready")
def upload_capability(response: Response) -> dict[str, Any]:
    _no_store(response)
    configured = settings.direct_upload_enabled and settings.persistence_backend == "postgres" and settings.storage_backend == "r2"
    worker_ready = False
    if configured:
        try:
            worker_ready = _queue().worker_supports(kind="validate_uploaded_object")
        except Exception:
            worker_ready = False
    enabled = configured and worker_ready
    return {
        "enabled": enabled,
        "status": "available" if enabled else "waiting_for_validation_worker" if configured else "disabled",
        "max_bytes": MAX_DOCUMENT_BYTES,
        "supported_formats": [{"key": item.key, "label": item.label, "extensions": list(item.extensions), "content_types": list(item.content_types)} for item in FORMATS.values()],
    }


@router.post("/api/v1/projects/{project_id}/uploads", status_code=status.HTTP_201_CREATED, summary="Start a direct upload for a supported document")
def create_project_upload(project_id: UUID, payload: UploadCreateRequest, request: Request, response: Response, idempotency_key: str = Header(alias="Idempotency-Key")) -> dict[str, Any]:
    _no_store(response)
    return _create(owner_id=owner_id_for_request(request), project_id=project_id, session_id=None, payload=payload, key=idempotency_key)


@router.post("/api/v1/sessions/{session_id}/uploads", status_code=status.HTTP_201_CREATED, summary="Start a direct upload into a session")
def create_session_upload(session_id: UUID, payload: UploadCreateRequest, request: Request, response: Response, idempotency_key: str = Header(alias="Idempotency-Key")) -> dict[str, Any]:
    _no_store(response)
    _available()
    try:
        safe_name, _source_format, content_type = _safe_name(payload.file_name, payload.content_type)
        intent, attempt = _repo().create(
            owner_id=owner_id_for_request(request), project_id=UUID(int=0), session_id=session_id, target_chat_id=None,
            folder_id=payload.folder_id, file_name=safe_name, byte_size=payload.byte_size,
            content_type=content_type, client_sha256=payload.client_sha256, idempotency_key=idempotency_key,
        )
        if intent["status"] == "created" and attempt["signed_expires_at"] <= datetime.now(timezone.utc):
            intent, attempt = _repo().renew(owner_id=owner_id_for_request(request), upload_id=UUID(intent["id"]))
        return _upload_response(intent, attempt)
    except UploadRepositoryError as exc:
        raise _error(exc) from exc
    except FileFormatError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": _MESSAGES.get(exc.code, "Định dạng tệp không hợp lệ.")}) from exc


@router.post("/api/v1/uploads/{upload_id}/renew", summary="Renew an expired direct-upload URL")
def renew_upload(upload_id: UUID, request: Request, response: Response) -> dict[str, Any]:
    _no_store(response); _available()
    try:
        intent, attempt = _repo().renew(owner_id=owner_id_for_request(request), upload_id=upload_id)
        return _upload_response(intent, attempt)
    except UploadRepositoryError as exc:
        raise _error(exc) from exc


@router.post("/api/v1/uploads/{upload_id}/complete", status_code=202, summary="Verify the uploaded object and queue validation")
def complete_upload(upload_id: UUID, payload: UploadCompleteRequest, request: Request, response: Response) -> dict[str, Any]:
    _no_store(response); _available()
    owner_id, repository = owner_id_for_request(request), _repo()
    try:
        intent, attempt, token = repository.begin_finalize(owner_id=owner_id, upload_id=upload_id, attempt_no=payload.attempt_no)
        if token is None:
            return {"upload_id": intent["id"], "status": intent["status"], "validation_job_id": intent.get("validation_job_id")}
        source = object_storage.head_object(attempt["staging_key"])
        try:
            frozen = repository.freeze_source(upload_id=upload_id, attempt_no=payload.attempt_no, token=token, etag=str(source.get("etag") or ""), size=int(source.get("size") or 0))
        except UploadRepositoryError as exc:
            if exc.code in {"UPLOAD_SIZE_MISMATCH", "UPLOAD_SOURCE_CHANGED"}:
                repository.reject_finalize(upload_id=upload_id, token=token, error_code=exc.code)
            raise
        object_storage.copy_object(attempt["staging_key"], frozen["final_key"], source_etag=frozen["source_etag"])
        final = object_storage.head_object(frozen["final_key"])
        if int(final.get("size") or 0) != int(intent["expected_size"]):
            raise UploadRepositoryError("UPLOAD_SIZE_MISMATCH", 422)
        queued = repository.enqueue_validation(owner_id=owner_id, upload_id=upload_id, attempt_no=payload.attempt_no, token=token, queue=_queue(), trace_id=getattr(request.state, "trace_id", ""))
        return {"upload_id": intent["id"], "status": queued["intent"]["status"], "validation_job_id": queued["job"]["id"], "trace_id": getattr(request.state, "trace_id", None)}
    except UploadRepositoryError as exc:
        raise _error(exc) from exc
    except ObjectStorageError as exc:
        if "token" in locals() and token is not None:
            repository.release_finalize(upload_id=upload_id, token=token)
        raise HTTPException(status_code=503, detail={"code": "OBJECT_STORAGE_UNAVAILABLE", "message": _MESSAGES["OBJECT_STORAGE_UNAVAILABLE"]}) from exc


@router.get("/api/v1/uploads/{upload_id}", summary="Read the owner-scoped upload status")
def get_upload(upload_id: UUID, request: Request, response: Response) -> dict[str, Any]:
    # Durable status must remain readable while the validator worker is offline.
    _no_store(response)
    found = _repo().get(owner_id=owner_id_for_request(request), upload_id=upload_id)
    if not found:
        raise HTTPException(status_code=404, detail={"code": "UPLOAD_NOT_FOUND", "message": _MESSAGES["UPLOAD_NOT_FOUND"]})
    intent, _attempt = found
    result = {"upload_id": intent["id"], "document_id": intent["published_document_id"] or intent["document_id"], "status": intent["status"], "phase": intent["status"], "error_code": intent["error_code"], "retryable": intent["retryable"], "validation_job_id": intent["validation_job_id"], "extraction_job_id": intent["extraction_job_id"]}
    if intent["status"] == "completed":
        result.update({"project_id": intent["project_id"], "session_id": intent["target_chat_id"], "page_count": intent["page_count"], "sha256": intent["verified_sha256"]})
        try:
            from report_qa.api import main as api

            session = api.get_session(intent["target_chat_id"], owner_id_for_request(request))
            document = next((item for item in session.get("documents", []) if item.get("id") == intent["published_document_id"]), None)
            if document:
                result["document"] = api.public_document(document)
                result["session_id"] = session["id"]
        except Exception:
            # The durable intent remains completed; a later GET reloads the
            # resource graph and retries this projection.
            pass
    return result


@router.get("/api/v1/uploads", summary="List active owner-scoped uploads")
def list_uploads(request: Request, response: Response) -> dict[str, Any]:
    _no_store(response)
    rows = _repo().list_active(owner_id=owner_id_for_request(request))
    return {"items": [{"upload_id": row["id"], "document_id": row["document_id"], "status": row["status"], "phase": row["status"], "file_name": row["file_name"], "byte_size": row["expected_size"], "attempt_no": row["current_attempt_no"]} for row in rows]}


@router.delete("/api/v1/uploads/{upload_id}", status_code=204, summary="Cancel an upload before publication")
def cancel_upload(upload_id: UUID, request: Request, response: Response) -> Response:
    # Cancellation is a database transition and must work without a live worker.
    _no_store(response)
    try:
        _repo().cancel(owner_id=owner_id_for_request(request), upload_id=upload_id)
    except UploadRepositoryError as exc:
        raise _error(exc) from exc
    return Response(status_code=204, headers={"Cache-Control": "no-store, private"})


__all__ = ["router"]
