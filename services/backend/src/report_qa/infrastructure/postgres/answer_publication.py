"""Commit a worker answer and its queue acknowledgement in one fenced transaction."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from uuid import UUID

from .job_queue import PostgresJobQueue
from .owner_transaction import lock_owner
from .runtime_store import PostgresRuntimeStore


class StaleAnswerPublication(RuntimeError):
    def __init__(self):
        super().__init__("STALE_OR_CANCELLED_JOB")


def publish_worker_answer(
    database_url,
    *,
    owner_id,
    job_id,
    lease_token,
    answer,
    error_code=None,
    before_ack=None,
):
    """No provider/storage I/O here. before_ack is a crash-injection hook for integration tests."""
    owner_id, job_id, lease_token = (
        UUID(str(owner_id)),
        UUID(str(job_id)),
        UUID(str(lease_token)),
    )
    store = PostgresRuntimeStore(database_url, owner_id)
    queue = PostgresJobQueue(database_url)
    with store.transaction():
        connection = store.connection
        if not lock_owner(connection, owner_id):
            raise StaleAnswerPublication()
        candidate = connection.execute(
            "SELECT chat_id FROM jobs WHERE id=%s AND owner_id=%s", (job_id, owner_id)
        ).fetchone()
        if not candidate or not candidate["chat_id"]:
            raise StaleAnswerPublication()
        chat = connection.execute(
            """SELECT c.id,c.data_revision FROM chats c JOIN projects p ON p.id=c.project_id
            WHERE c.id=%s AND c.owner_id=%s AND p.owner_id=%s AND c.deleted_at IS NULL AND p.deleted_at IS NULL
            FOR UPDATE OF c""",
            (candidate["chat_id"], owner_id, owner_id),
        ).fetchone()
        if not chat:
            raise StaleAnswerPublication()
        job = connection.execute(
            """SELECT * FROM jobs WHERE id=%s AND owner_id=%s AND kind='answer_question'
            AND status='running' AND lease_token=%s AND lease_expires_at>clock_timestamp() FOR UPDATE""",
            (job_id, owner_id, lease_token),
        ).fetchone()
        if not job or (
            job["input_data_revision"] is not None
            and job["input_data_revision"] != chat["data_revision"]
        ):
            raise StaleAnswerPublication()
        payload = job["payload"] or {}
        document_id = payload.get("document_id")
        target_id = payload.get("assistant_message_id")
        if not document_id or not target_id:
            raise StaleAnswerPublication()
        document = connection.execute(
            """SELECT d.id FROM documents d JOIN document_versions dv ON dv.document_id=d.id
            JOIN chat_documents cd ON cd.document_version_id=dv.id WHERE d.id=%s AND d.owner_id=%s
            AND cd.chat_id=%s AND d.deleted_at IS NULL FOR UPDATE OF d""",
            (document_id, owner_id, chat["id"]),
        ).fetchone()
        if not document:
            raise StaleAnswerPublication()
        session = store.load_session(chat["id"])
        placeholder = (
            next((m for m in session["messages"] if m["id"] == target_id), None)
            if session
            else None
        )
        if (
            not placeholder
            or placeholder.get("status") != "processing"
            or placeholder.get("document_id") != str(document_id)
        ):
            raise StaleAnswerPublication()
        replacement = deepcopy(answer)
        # IDs/timestamps come from the accepted conversation, never the temporary AI exchange.
        replacement.update(
            id=target_id,
            role="assistant",
            document_id=str(document_id),
            created_at=placeholder["created_at"],
            status="failed" if error_code else "completed",
        )
        session["messages"] = [
            replacement if m["id"] == target_id else m for m in session["messages"]
        ]
        session["updated_at"] = datetime.now(timezone.utc).isoformat()
        store.sync_catalog({"sessions": {session["id"]: session}})
        if before_ack is not None:
            before_ack()
        if error_code:
            acknowledged = queue.fail(
                job_id=job_id,
                lease_token=lease_token,
                error_code=error_code,
                connection=connection,
            )
        else:
            acknowledged = queue.succeed(
                job_id=job_id,
                lease_token=lease_token,
                result={"assistant_message_id": target_id},
                connection=connection,
            )
        if not acknowledged:
            raise StaleAnswerPublication()
    return {
        "queue_acked": True,
        "assistant_message_id": target_id,
        **({"error_code": error_code} if error_code else {}),
    }
