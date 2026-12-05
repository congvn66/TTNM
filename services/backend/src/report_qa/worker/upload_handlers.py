"""Validation and atomic publication for direct R2 uploads."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any
from uuid import UUID

from report_qa.api.object_storage_runtime import object_storage
from report_qa.application.file_formats import FileFormatError, MAX_DOCUMENT_BYTES, inspect_document
from report_qa.config import settings
from report_qa.infrastructure.postgres.upload_repository import PostgresUploadRepository, UploadRepositoryError

logger = logging.getLogger("report_qa.worker.uploads")


class UploadValidationTerminal(RuntimeError):
    """A terminal file/target error: the upload must not be published."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _measure_pdf(path: Path, expected_size: int) -> tuple[str, int, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        prefix = source.read(5)
        if not prefix.startswith(b"%PDF-"):
            raise UploadValidationTerminal("INVALID_PDF")
        digest.update(prefix); size += len(prefix)
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > 100 * 1024 * 1024:
                raise UploadValidationTerminal("PDF_TOO_LARGE")
            digest.update(chunk)
    if size != expected_size:
        raise UploadValidationTerminal("UPLOAD_SIZE_MISMATCH")

    # Parse in a child process so a malformed PDF cannot block the worker's
    # event loop/heartbeat. Timeout is bounded; OS memory limits are supplied
    # by the worker container/service configuration.
    script = (
        "import json,sys; from pypdf import PdfReader; "
        "r=PdfReader(sys.argv[1],strict=False); "
        "print(json.dumps({'encrypted':bool(r.is_encrypted),'pages':len(r.pages)}))"
    )
    try:
        result = subprocess.run([sys.executable, "-c", script, str(path)], capture_output=True, text=True, timeout=45, check=True)
        parsed = json.loads(result.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired as exc:
        raise UploadValidationTerminal("PDF_VALIDATION_TIMEOUT") from exc
    except subprocess.CalledProcessError as exc:
        message = (exc.stderr or "").lower()
        raise UploadValidationTerminal("PDF_ENCRYPTED" if "decrypt" in message or "encrypt" in message else "INVALID_PDF") from exc
    except (ValueError, IndexError, json.JSONDecodeError) as exc:
        raise UploadValidationTerminal("INVALID_PDF") from exc
    if parsed.get("encrypted"):
        raise UploadValidationTerminal("PDF_ENCRYPTED")
    page_count = int(parsed.get("pages") or 0)
    if page_count <= 0:
        raise UploadValidationTerminal("EMPTY_PDF")
    if page_count > 500:
        raise UploadValidationTerminal("PDF_TOO_MANY_PAGES")
    return digest.hexdigest(), size, page_count


def _measure_document(path: Path, intent: dict[str, Any]) -> tuple[str, int, dict[str, Any]]:
    """Hash then inspect the immutable object using its registered parser."""
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_DOCUMENT_BYTES:
                raise UploadValidationTerminal("DOCUMENT_TOO_LARGE")
            digest.update(chunk)
    if size != int(intent["expected_size"]):
        raise UploadValidationTerminal("UPLOAD_SIZE_MISMATCH")
    try:
        inspected = inspect_document(path, str(intent["file_name"]), str(intent["declared_content_type"]))
    except FileFormatError as exc:
        raise UploadValidationTerminal(exc.code) from exc
    return digest.hexdigest(), size, inspected


def _publish_upload(intent: dict[str, Any], *, sha256_hex: str, size: int, page_count: int | None, trace_id: str, job: dict[str, Any], queue: Any, lease_token: UUID) -> dict[str, Any]:
    # Import the compatibility edge only at execution time. It provides the
    # existing document mapper and extraction enqueue transaction; this worker
    # does not create an alternate persistence schema.
    from report_qa.api import main as api

    owner_id = UUID(intent["owner_id"])
    chat_id = str(intent["target_chat_id"])
    if intent["create_target_chat"]:
        session = {
            "id": chat_id, "owner_id": str(owner_id), "project_id": intent["project_id"],
            "title": "Phiên phân tích mới", "created_at": intent["created_at"], "updated_at": intent["created_at"],
            "documents": [], "messages": [],
        }
    else:
        session = api.get_session(chat_id, owner_id)
    document_id = intent["document_id"]
    storage_key = intent["_final_key"]
    now = api.utc_now()
    record = {
        "id": document_id,
        "version_id": intent["version_id"],
        "file_name": intent["file_name"],
        "byte_size": size,
        "sha256": sha256_hex,
        "status": "stored",
        "created_at": now,
        "file_url": f"/api/v1/sessions/{chat_id}/documents/{document_id}/file",
        "storage_name": storage_key,
        "source_format": intent["source_format"],
        "content_type": intent["declared_content_type"],
        "extraction_status": "queued",
        "page_count": page_count,
        "numeric_evidence_count": 0,
        "extraction_error": None,
    }
    session.setdefault("documents", []).append(record)
    session["project_id"] = intent["project_id"]
    session["updated_at"] = now

    repository = PostgresUploadRepository(settings.database_url)
    validation_job_id = UUID(job["id"])

    def commit_upload(store: Any, extraction_job: dict[str, Any]) -> None:
        repository.publish_validated(
            connection=store.connection, owner_id=owner_id, upload_id=UUID(intent["id"]),
            validation_job_id=validation_job_id, lease_token=lease_token, document_id=UUID(document_id),
            version_id=UUID(intent["version_id"]), sha256_hex=sha256_hex, verified_size=size, page_count=page_count,
            extraction_job_id=UUID(extraction_job["id"]), queue=queue,
        )

    api._save_with_job(
        session,
        kind="extract_document",
        dedup_key=f"extract:{document_id}",
        payload={"session_id": chat_id, "document_id": document_id, "trace_id": trace_id},
        prepare=commit_upload,
    )
    return {"document_id": document_id, "queue_acked": True}


def validate_uploaded_object(payload: dict[str, Any], *, job: dict[str, Any], queue: Any, job_id: UUID, lease_token: UUID) -> dict[str, Any]:
    upload_id = UUID(str(payload["upload_id"]))
    repository = PostgresUploadRepository(settings.database_url)
    found = repository.get(owner_id=UUID(job["owner_id"]), upload_id=upload_id)
    if not found:
        raise UploadValidationTerminal("UPLOAD_NOT_FOUND")
    intent, attempt = found
    if intent["status"] != "validating" or not attempt or not attempt.get("final_key"):
        # Cancelled/replaced jobs are acknowledged without publishing. The
        # janitor removes their staging/final objects after URL grace expires.
        return {"upload_id": str(upload_id), "cancelled": True}
    if not queue.can_publish(job_id=job_id, lease_token=lease_token, input_data_revision=None):
        raise UploadValidationTerminal("UPLOAD_VALIDATION_LEASE_LOST")

    suffix = Path(str(intent["file_name"])).suffix or ".bin"
    fd, raw_path = tempfile.mkstemp(prefix="sourcelens-upload-", suffix=suffix)
    os.close(fd)
    path = Path(raw_path)
    try:
        object_storage.download_file(attempt["final_key"], path)
        sha256_hex, size, metadata = _measure_document(path, intent)
        if intent.get("client_sha256") and sha256_hex.lower() != intent["client_sha256"].lower():
            raise UploadValidationTerminal("UPLOAD_HASH_MISMATCH")
        intent["_final_key"] = attempt["final_key"]
        intent["_trace_id"] = str(payload.get("trace_id") or "")
        return _publish_upload(intent, sha256_hex=sha256_hex, size=size, page_count=metadata.get("page_count"), trace_id=str(payload.get("trace_id") or ""), job=job, queue=queue, lease_token=lease_token)
    except UploadValidationTerminal as exc:
        repository.record_validation_failure(upload_id=upload_id, error_code=exc.code, retryable=False)
        try:
            object_storage.delete_file(attempt["final_key"])
        except Exception:
            logger.exception("could not clean rejected upload object upload_id=%s", upload_id)
        raise
    except UploadRepositoryError as exc:
        if exc.code in {"UPLOAD_PUBLICATION_STALE", "UPLOAD_TARGET_CHANGED", "UPLOAD_VALIDATION_LEASE_LOST"}:
            repository.record_validation_failure(upload_id=upload_id, error_code=exc.code, retryable=False)
            try:
                object_storage.delete_file(attempt["final_key"])
            except Exception:
                logger.exception("could not clean unpublished upload object upload_id=%s", upload_id)
            raise UploadValidationTerminal(exc.code) from exc
        raise
    finally:
        path.unlink(missing_ok=True)


def cleanup_upload_objects(repository: PostgresUploadRepository) -> int:
    """Delete expired staging attempts and unpublished final objects idempotently."""
    cleaned = 0
    for attempt in repository.cleanup_candidates():
        try:
            object_storage.delete_file(attempt["staging_key"])
            if attempt["status"] in {"cancelled", "expired", "rejected", "failed"} and attempt.get("final_key"):
                object_storage.delete_file(attempt["final_key"])
            if attempt["status"] != "validating":
                repository.mark_attempt_cleaned(upload_id=UUID(str(attempt["upload_id"])), attempt_no=int(attempt["attempt_no"]))
            cleaned += 1
        except Exception:
            logger.exception("upload object cleanup failed upload_id=%s attempt=%s", attempt["upload_id"], attempt["attempt_no"])
    return cleaned


__all__ = ["UploadValidationTerminal", "cleanup_upload_objects", "validate_uploaded_object"]
