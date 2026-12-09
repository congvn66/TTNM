"""Transactional metadata for direct-to-R2 PDF uploads.

This repository owns intent state, target authorization, attempt identity and
quota reservations. It never stores a signed URL or file bytes in PostgreSQL.
Object-store I/O is deliberately performed by the application between the
short database transactions below.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from typing import Any
from uuid import UUID, uuid4

from .connections import connection as database_connection
from .owner_transaction import lock_owner
from .schema_contract import require_schema

from report_qa.application.file_formats import FORMATS, MAX_DOCUMENT_BYTES, FileFormatError, verify_declared_format


class UploadRepositoryError(RuntimeError):
    def __init__(self, code: str, status: int = 409) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class PostgresUploadRepository:
    MAX_ACTIVE_PER_OWNER = 3
    MAX_RESERVED_BYTES = 300 * 1024 * 1024
    INTENT_TTL = timedelta(minutes=30)
    URL_TTL = timedelta(minutes=5)
    CLEANUP_GRACE = timedelta(minutes=15)

    def __init__(self, database_url: str) -> None:
        if not database_url:
            raise UploadRepositoryError("DATABASE_UNAVAILABLE", 503)
        self.database_url = database_url

    def _connect(self):
        return database_connection(self.database_url)

    @staticmethod
    def request_hash(*, project_id: UUID, target_chat_id: UUID | None, folder_id: UUID | None, file_name: str, byte_size: int, content_type: str, client_sha256: str | None) -> str:
        stable = json.dumps({
            "project_id": str(project_id), "target_chat_id": str(target_chat_id) if target_chat_id else None, "folder_id": str(folder_id) if folder_id else None,
            "file_name": file_name, "byte_size": byte_size, "content_type": content_type, "client_sha256": client_sha256,
        }, sort_keys=True, separators=(",", ":"))
        return sha256(stable.encode("utf-8")).hexdigest()

    @staticmethod
    def _object(row: dict[str, Any]) -> dict[str, Any]:
        result = dict(row)
        for key in ("id", "owner_id", "project_id", "target_chat_id", "folder_id", "document_id", "version_id", "published_document_id", "validation_job_id", "extraction_job_id"):
            if result.get(key) is not None:
                result[key] = str(result[key])
        for key in ("created_at", "updated_at", "intent_expires_at", "completed_at", "finalization_lease_until"):
            if isinstance(result.get(key), datetime):
                result[key] = result[key].astimezone(timezone.utc).isoformat()
        return result

    def create(
        self,
        *,
        owner_id: UUID,
        project_id: UUID,
        session_id: UUID | None,
        target_chat_id: UUID | None,
        folder_id: UUID | None,
        file_name: str,
        byte_size: int,
        content_type: str,
        client_sha256: str | None,
        idempotency_key: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if not 1 <= byte_size <= MAX_DOCUMENT_BYTES:
            raise UploadRepositoryError(
                (
                    "DOCUMENT_TOO_LARGE"
                    if byte_size > MAX_DOCUMENT_BYTES
                    else "EMPTY_DOCUMENT"
                ),
                413 if byte_size > MAX_DOCUMENT_BYTES else 422,
            )
        try:
            file_format = verify_declared_format(file_name, content_type)
        except FileFormatError as exc:
            raise UploadRepositoryError(exc.code, 422) from exc
        content_type = file_format.canonical_content_type
        if client_sha256 is not None and (
            len(client_sha256) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in client_sha256)
        ):
            raise UploadRepositoryError("UPLOAD_HASH_INVALID", 422)
        if not 8 <= len(idempotency_key) <= 128:
            raise UploadRepositoryError("IDEMPOTENCY_KEY_INVALID", 422)

        intent_id, document_id, version_id = uuid4(), uuid4(), uuid4()
        now = datetime.now(timezone.utc)
        expiry = now + self.INTENT_TTL
        request_hash = ""
        with self._connect() as connection, connection.transaction():
            user = connection.execute(
                """SELECT is_guest,deleted_at,
                (SELECT array_agg(version_num ORDER BY version_num) FROM public.alembic_version) AS schema_revisions
                FROM users WHERE id=%s FOR NO KEY UPDATE""",
                (owner_id,),
            ).fetchone()
            if not user or user["deleted_at"] is not None:
                raise UploadRepositoryError("UPLOAD_OWNER_NOT_FOUND", 404)
            require_schema(user["schema_revisions"])
            if session_id is not None:
                chat = connection.execute(
                    "SELECT id,project_id FROM chats WHERE id=%s AND owner_id=%s AND deleted_at IS NULL AND archived_at IS NULL FOR KEY SHARE",
                    (session_id, owner_id),
                ).fetchone()
                if not chat:
                    raise UploadRepositoryError("SESSION_NOT_FOUND", 404)
                project_id = chat["project_id"]
                if project_id is None:
                    raise UploadRepositoryError("PROJECT_NOT_FOUND", 404)
                selected_chat_id, create_target_chat = session_id, False
            elif target_chat_id is not None:
                chat = connection.execute(
                    "SELECT id FROM chats WHERE id=%s AND project_id=%s AND owner_id=%s AND deleted_at IS NULL AND archived_at IS NULL FOR KEY SHARE",
                    (target_chat_id, project_id, owner_id),
                ).fetchone()
                if not chat:
                    raise UploadRepositoryError("UPLOAD_TARGET_NOT_FOUND", 404)
                selected_chat_id, create_target_chat = target_chat_id, False
            else:
                chat = connection.execute(
                    "SELECT id FROM chats WHERE project_id=%s AND owner_id=%s AND deleted_at IS NULL AND archived_at IS NULL ORDER BY updated_at DESC,id LIMIT 1 FOR UPDATE",
                    (project_id, owner_id),
                ).fetchone()
                selected_chat_id = chat["id"] if chat else uuid4()
                create_target_chat = chat is None

            project = connection.execute("SELECT id FROM projects WHERE id=%s AND owner_id=%s AND deleted_at IS NULL FOR KEY SHARE", (project_id, owner_id)).fetchone()
            if not project:
                raise UploadRepositoryError("PROJECT_NOT_FOUND", 404)
            if folder_id is not None:
                folder = connection.execute("SELECT id FROM folders WHERE id=%s AND project_id=%s AND owner_id=%s AND deleted_at IS NULL FOR KEY SHARE", (folder_id, project_id, owner_id)).fetchone()
                if not folder:
                    raise UploadRepositoryError("FOLDER_NOT_FOUND", 404)

            request_hash = self.request_hash(project_id=project_id, target_chat_id=session_id or target_chat_id, folder_id=folder_id, file_name=file_name, byte_size=byte_size, content_type=content_type, client_sha256=client_sha256)
            existing = connection.execute("SELECT * FROM upload_intents WHERE owner_id=%s AND project_id=%s AND idempotency_key=%s FOR UPDATE", (owner_id, project_id, idempotency_key)).fetchone()
            if existing:
                if existing["request_hash"] != request_hash:
                    raise UploadRepositoryError("IDEMPOTENCY_CONFLICT", 409)
                if existing["status"] not in {"created", "finalizing", "validating", "completed"}:
                    raise UploadRepositoryError("UPLOAD_NOT_RETRYABLE", 409)
                attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s", (existing["id"], existing["current_attempt_no"])).fetchone()
                return self._object(existing), dict(attempt)

            active = connection.execute(
                """SELECT count(*) AS n,COALESCE(sum(expected_size),0) AS bytes
                     FROM upload_intents WHERE owner_id=%s AND status IN ('created','finalizing','validating')""",
                (owner_id,),
            ).fetchone()
            if int(active["n"]) >= self.MAX_ACTIVE_PER_OWNER or int(active["bytes"]) + byte_size > self.MAX_RESERVED_BYTES:
                raise UploadRepositoryError("UPLOAD_QUOTA_EXCEEDED", 429)
            if user["is_guest"]:
                guest_count = connection.execute(
                    """SELECT count(*) AS n FROM documents WHERE owner_id=%s AND deleted_at IS NULL AND created_at>now()-interval '1 day'""",
                    (owner_id,),
                ).fetchone()["n"]
                in_flight = connection.execute("SELECT count(*) AS n FROM upload_intents WHERE owner_id=%s AND status IN ('created','finalizing','validating')", (owner_id,)).fetchone()["n"]
                if int(guest_count) + int(in_flight) >= 3:
                    raise UploadRepositoryError("GUEST_UPLOAD_LIMIT", 429)

            connection.execute(
                """INSERT INTO upload_intents
                   (id,owner_id,project_id,target_chat_id,create_target_chat,folder_id,document_id,version_id,file_name,expected_size,
                    declared_content_type,source_format,client_sha256,idempotency_key,request_hash,status,intent_expires_at,cleanup_after)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'created',%s,%s)""",
                (intent_id, owner_id, project_id, selected_chat_id, create_target_chat, folder_id, document_id, version_id, file_name,
                 byte_size, content_type, file_format.key, client_sha256.lower() if client_sha256 else None, idempotency_key, request_hash, expiry, expiry + self.CLEANUP_GRACE),
            )
            attempt = self._insert_attempt(connection, owner_id, intent_id, 1, now, file_format.key)
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s", (intent_id,)).fetchone()
            return self._object(row), attempt

    @staticmethod
    def _insert_attempt(connection: Any, owner_id: UUID, upload_id: UUID, attempt_no: int, now: datetime, source_format: str) -> dict[str, Any]:
        extension = FORMATS[source_format].extensions[0]
        key = f"staging/{owner_id}/{upload_id}/{attempt_no}{extension}"
        return connection.execute(
            """INSERT INTO upload_attempts(upload_id,attempt_no,staging_key,signed_expires_at)
               VALUES(%s,%s,%s,%s) RETURNING *""",
            (upload_id, attempt_no, key, now + PostgresUploadRepository.URL_TTL),
        ).fetchone()

    def get(self, *, owner_id: UUID, upload_id: UUID) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s AND owner_id=%s", (upload_id, owner_id)).fetchone()
            if not row:
                return None
            attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s", (upload_id, row["current_attempt_no"])).fetchone()
            return self._object(row), dict(attempt) if attempt else None

    def list_active(self, *, owner_id: UUID, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM upload_intents WHERE owner_id=%s AND status IN ('created','finalizing','validating') ORDER BY created_at DESC LIMIT %s", (owner_id, max(1, min(limit, 50)))).fetchall()
            return [self._object(row) for row in rows]

    def renew(self, *, owner_id: UUID, upload_id: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
        with self._connect() as connection, connection.transaction():
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s AND owner_id=%s FOR UPDATE", (upload_id, owner_id)).fetchone()
            if not row:
                raise UploadRepositoryError("UPLOAD_NOT_FOUND", 404)
            if row["status"] != "created" or row["intent_expires_at"] < datetime.now(timezone.utc):
                raise UploadRepositoryError("UPLOAD_NOT_RENEWABLE", 409)
            old = connection.execute("SELECT signed_expires_at FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s", (upload_id, row["current_attempt_no"])).fetchone()
            if old and old["signed_expires_at"] > datetime.now(timezone.utc):
                # A still-valid URL is replayed rather than reserving another key.
                attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s", (upload_id, row["current_attempt_no"])).fetchone()
            else:
                attempt_no = int(row["current_attempt_no"]) + 1
                attempt = self._insert_attempt(connection, owner_id, upload_id, attempt_no, datetime.now(timezone.utc), str(row["source_format"]))
                row = connection.execute("UPDATE upload_intents SET current_attempt_no=%s,updated_at=now() WHERE id=%s RETURNING *", (attempt_no, upload_id)).fetchone()
            return self._object(row), dict(attempt)

    def begin_finalize(self, *, owner_id: UUID, upload_id: UUID, attempt_no: int) -> tuple[dict[str, Any], dict[str, Any], UUID | None]:
        now, token = datetime.now(timezone.utc), uuid4()
        with self._connect() as connection, connection.transaction():
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s AND owner_id=%s FOR UPDATE", (upload_id, owner_id)).fetchone()
            if not row:
                raise UploadRepositoryError("UPLOAD_NOT_FOUND", 404)
            if row["status"] in {"validating", "completed"}:
                attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s", (upload_id, row["current_attempt_no"])).fetchone()
                return self._object(row), dict(attempt), None
            if row["status"] == "finalizing" and row["finalization_lease_until"] and row["finalization_lease_until"] > now:
                raise UploadRepositoryError("UPLOAD_FINALIZE_IN_PROGRESS", 409)
            if row["status"] != "created" or int(row["current_attempt_no"]) != attempt_no or row["intent_expires_at"] < now:
                raise UploadRepositoryError("UPLOAD_NOT_COMPLETABLE", 409)
            row = connection.execute(
                """UPDATE upload_intents SET status='finalizing',finalization_token=%s,finalization_lease_until=%s,updated_at=now()
                   WHERE id=%s RETURNING *""", (token, now + timedelta(seconds=90), upload_id),
            ).fetchone()
            attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s FOR UPDATE", (upload_id, attempt_no)).fetchone()
            return self._object(row), dict(attempt), token

    def freeze_source(self, *, upload_id: UUID, attempt_no: int, token: UUID, etag: str, size: int) -> dict[str, Any]:
        if not etag:
            raise UploadRepositoryError("UPLOAD_SOURCE_CHANGED", 409)
        with self._connect() as connection, connection.transaction():
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s FOR UPDATE", (upload_id,)).fetchone()
            if not row or row["status"] != "finalizing" or row["finalization_token"] != token:
                raise UploadRepositoryError("UPLOAD_FINALIZE_STALE", 409)
            if int(size) != int(row["expected_size"]):
                raise UploadRepositoryError("UPLOAD_SIZE_MISMATCH", 422)
            attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s FOR UPDATE", (upload_id, attempt_no)).fetchone()
            if attempt["source_etag"] and attempt["source_etag"] != etag:
                raise UploadRepositoryError("UPLOAD_SOURCE_CHANGED", 409)
            extension = FORMATS[str(row["source_format"])].extensions[0]
            final_key = attempt["final_key"] or f"verified/{row['owner_id']}/{row['document_id']}/{row['version_id']}{extension}"
            connection.execute(
                """UPDATE upload_attempts SET source_etag=%s,source_size=%s,final_key=%s,finalization_token=%s
                   WHERE upload_id=%s AND attempt_no=%s""",
                (etag, size, final_key, token, upload_id, attempt_no),
            )
            return {"final_key": final_key, "source_etag": etag, "size": size}

    def reject_finalize(self, *, upload_id: UUID, token: UUID, error_code: str) -> None:
        with self._connect() as connection:
            connection.execute(
                """UPDATE upload_intents SET status='rejected',error_code=%s,retryable=false,updated_at=now(),cleanup_after=now()+interval '15 minutes',
                          finalization_lease_until=NULL,finalization_token=NULL
                   WHERE id=%s AND status='finalizing' AND finalization_token=%s""",
                (error_code[:120], upload_id, token),
            )

    def release_finalize(self, *, upload_id: UUID, token: UUID) -> None:
        """Release an incomplete R2 check so the same intent can retry safely."""
        with self._connect() as connection:
            connection.execute(
                """UPDATE upload_intents SET status='created',finalization_token=NULL,finalization_lease_until=NULL,updated_at=now()
                   WHERE id=%s AND status='finalizing' AND finalization_token=%s""",
                (upload_id, token),
            )

    def enqueue_validation(self, *, owner_id: UUID, upload_id: UUID, attempt_no: int, token: UUID, queue: Any, trace_id: str) -> dict[str, Any]:
        with self._connect() as connection, connection.transaction():
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s AND owner_id=%s FOR UPDATE", (upload_id, owner_id)).fetchone()
            if not row:
                raise UploadRepositoryError("UPLOAD_NOT_FOUND", 404)
            if row["status"] in {"validating", "completed"} and row["validation_job_id"]:
                job = connection.execute("SELECT * FROM jobs WHERE id=%s", (row["validation_job_id"],)).fetchone()
                return {"intent": self._object(row), "job": dict(job)}
            if row["status"] != "finalizing" or row["finalization_token"] != token:
                raise UploadRepositoryError("UPLOAD_FINALIZE_STALE", 409)
            attempt = connection.execute("SELECT * FROM upload_attempts WHERE upload_id=%s AND attempt_no=%s", (upload_id, attempt_no)).fetchone()
            if not attempt or not attempt["source_etag"] or not attempt["final_key"]:
                raise UploadRepositoryError("UPLOAD_FINALIZE_INCOMPLETE", 409)
            job = queue.enqueue(
                owner_id=owner_id, chat_id=None, kind="validate_uploaded_object", dedup_key=f"upload-validate:{upload_id}:{attempt_no}",
                payload={"upload_id": str(upload_id), "trace_id": trace_id}, connection=connection,
            )
            row = connection.execute(
                """UPDATE upload_intents SET status='validating',validation_job_id=%s,updated_at=now(),finalization_lease_until=NULL
                   WHERE id=%s RETURNING *""", (UUID(job["id"]), upload_id),
            ).fetchone()
            return {"intent": self._object(row), "job": job}

    def cancel(self, *, owner_id: UUID, upload_id: UUID) -> dict[str, Any]:
        with self._connect() as connection, connection.transaction():
            row = connection.execute("SELECT * FROM upload_intents WHERE id=%s AND owner_id=%s FOR UPDATE", (upload_id, owner_id)).fetchone()
            if not row:
                raise UploadRepositoryError("UPLOAD_NOT_FOUND", 404)
            if row["status"] == "completed":
                raise UploadRepositoryError("UPLOAD_ALREADY_COMPLETED", 409)
            if row["status"] not in {"cancelled", "expired", "rejected", "failed"}:
                row = connection.execute("UPDATE upload_intents SET status='cancelled',updated_at=now(),cleanup_after=now()+interval '15 minutes' WHERE id=%s RETURNING *", (upload_id,)).fetchone()
            return self._object(row)

    def record_validation_failure(self, *, upload_id: UUID, error_code: str, retryable: bool) -> None:
        with self._connect() as connection, connection.transaction():
            connection.execute(
                """UPDATE upload_intents SET status=%s,error_code=%s,retryable=%s,updated_at=now(),cleanup_after=now()+interval '15 minutes'
                   WHERE id=%s AND status='validating'""",
                ("failed" if retryable else "rejected", error_code[:120], retryable, upload_id),
            )

    def publish_validated(
        self, *, connection: Any, owner_id: UUID, upload_id: UUID, validation_job_id: UUID, lease_token: UUID,
        document_id: UUID, version_id: UUID, sha256_hex: str, verified_size: int, page_count: int | None, extraction_job_id: UUID,
        queue: Any,
    ) -> None:
        """Commit upload publication, extraction enqueue and validation ack in one PostgreSQL transaction."""
        if not lock_owner(connection,owner_id): raise UploadRepositoryError("UPLOAD_OWNER_NOT_FOUND",404)
        row = connection.execute("SELECT * FROM upload_intents WHERE id=%s AND owner_id=%s FOR UPDATE", (upload_id, owner_id)).fetchone()
        if not row or row["status"] != "validating" or row["validation_job_id"] != validation_job_id:
            raise UploadRepositoryError("UPLOAD_PUBLICATION_STALE", 409)
        target = connection.execute(
            """SELECT p.id FROM projects p WHERE p.id=%s AND p.owner_id=%s AND p.deleted_at IS NULL FOR UPDATE""",
            (row["project_id"], owner_id),
        ).fetchone()
        if not target:
            raise UploadRepositoryError("UPLOAD_TARGET_CHANGED", 409)
        if not row["create_target_chat"]:
            chat = connection.execute(
                """SELECT id FROM chats WHERE id=%s AND project_id=%s AND owner_id=%s AND deleted_at IS NULL AND archived_at IS NULL FOR UPDATE""",
                (row["target_chat_id"], row["project_id"], owner_id),
            ).fetchone()
            if not chat:
                raise UploadRepositoryError("UPLOAD_TARGET_CHANGED", 409)
        if row["folder_id"] is not None:
            folder = connection.execute("SELECT id FROM folders WHERE id=%s AND project_id=%s AND owner_id=%s AND deleted_at IS NULL FOR UPDATE", (row["folder_id"], row["project_id"], owner_id)).fetchone()
            if not folder:
                raise UploadRepositoryError("UPLOAD_TARGET_CHANGED", 409)
        updated = connection.execute(
            """UPDATE upload_intents SET status='completed',published_document_id=%s,verified_sha256=%s,verified_size=%s,page_count=%s,
                        extraction_job_id=%s,completed_at=now(),updated_at=now(),error_code=NULL,retryable=false
                 WHERE id=%s AND status='validating' AND validation_job_id=%s""",
            (document_id, sha256_hex, verified_size, page_count, extraction_job_id, upload_id, validation_job_id),
        )
        if updated.rowcount != 1:
            raise UploadRepositoryError("UPLOAD_PUBLICATION_STALE", 409)
        if row["folder_id"] is not None:
            connection.execute("UPDATE project_documents SET folder_id=%s,version=version+1 WHERE project_id=%s AND owner_id=%s AND document_id=%s", (row["folder_id"], row["project_id"], owner_id, document_id))
        if not queue.succeed(job_id=validation_job_id, lease_token=lease_token, result={"document_id": str(document_id), "extraction_job_id": str(extraction_job_id)}, connection=connection):
            raise UploadRepositoryError("UPLOAD_VALIDATION_LEASE_LOST", 409)

    def cleanup_candidates(self, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as connection, connection.transaction():
            expired = connection.execute(
                """UPDATE upload_intents SET status='expired',updated_at=now(),cleanup_after=intent_expires_at+interval '15 minutes'
                   WHERE (status='created' OR (status='finalizing' AND finalization_lease_until<now()))
                     AND intent_expires_at<now() RETURNING id"""
            ).fetchall()
            rows = connection.execute(
                """SELECT a.upload_id,a.attempt_no,a.staging_key,a.final_key,i.status,i.cleanup_after,a.signed_expires_at
                     FROM upload_attempts a JOIN upload_intents i ON i.id=a.upload_id
                    WHERE a.cleanup_status='pending' AND a.signed_expires_at<now()-interval '15 minutes'
                      AND (i.status IN ('completed','cancelled','expired','rejected','failed') OR i.status='validating')
                    ORDER BY a.signed_expires_at LIMIT %s FOR UPDATE OF a SKIP LOCKED""",
                (max(1, min(limit, 500)),),
            ).fetchall()
            return [dict(row) for row in rows]

    def mark_attempt_cleaned(self, *, upload_id: UUID, attempt_no: int) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE upload_attempts SET cleanup_status='complete' WHERE upload_id=%s AND attempt_no=%s", (upload_id, attempt_no))


__all__ = ["PostgresUploadRepository", "UploadRepositoryError"]
