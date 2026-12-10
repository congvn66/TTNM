"""Fenced start/publication of a document reading and its queue outcome.

Only metadata/typed facts are written inside these transactions. Parsing and R2
publication happen beforehand. A crash or lease loss before ACK rolls back the
entire result; a replay can acknowledge an already published immutable reading.
"""

from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID
from .job_queue import PostgresJobQueue
from .owner_transaction import lock_owner
from .runtime_store import PostgresRuntimeStore


class StaleExtractionPublication(RuntimeError):
    def __init__(self):
        super().__init__("STALE_OR_CANCELLED_JOB")


@contextmanager
def extraction_fence(database_url, owner_id, job_id, lease_token):
    owner_id, job_id, lease_token = map(
        lambda x: UUID(str(x)), (owner_id, job_id, lease_token)
    )
    store = PostgresRuntimeStore(database_url, owner_id)
    queue = PostgresJobQueue(database_url)
    with store.transaction():
        c = store.connection
        if not lock_owner(c, owner_id):
            raise StaleExtractionPublication()
        candidate = c.execute(
            "SELECT chat_id FROM jobs WHERE id=%s AND owner_id=%s AND kind='extract_document'",
            (job_id, owner_id),
        ).fetchone()
        if not candidate or not candidate["chat_id"]:
            raise StaleExtractionPublication()
        chat = c.execute(
            """SELECT c.id,c.data_revision FROM chats c JOIN projects p ON p.id=c.project_id
            WHERE c.id=%s AND c.owner_id=%s AND p.owner_id=%s AND c.deleted_at IS NULL AND p.deleted_at IS NULL FOR UPDATE OF c""",
            (candidate["chat_id"], owner_id, owner_id),
        ).fetchone()
        job = c.execute(
            """SELECT * FROM jobs WHERE id=%s AND owner_id=%s AND kind='extract_document'
            AND status='running' AND lease_token=%s AND lease_expires_at>clock_timestamp() FOR UPDATE""",
            (job_id, owner_id, lease_token),
        ).fetchone()
        if (
            not chat
            or not job
            or (
                job["input_data_revision"] is not None
                and job["input_data_revision"] != chat["data_revision"]
            )
        ):
            raise StaleExtractionPublication()
        payload = job["payload"] or {}
        if str(payload.get("session_id")) != str(chat["id"]):
            raise StaleExtractionPublication()
        document_id = payload.get("document_id")
        documents = c.execute(
            """SELECT d.id,dv.id AS version_id,dr.status AS representation_status,
            dr.id AS representation_id,dr.artifact_storage_key,dr.artifact_sha256,
            er.id AS run_id,er.status AS run_status
            FROM documents d JOIN document_versions dv ON dv.document_id=d.id
            JOIN chat_documents cd ON cd.document_version_id=dv.id
            LEFT JOIN document_representations dr ON dr.id=dv.active_representation_id
            LEFT JOIN LATERAL(SELECT id,status FROM extraction_runs WHERE document_version_id=dv.id AND scope='base_document' ORDER BY run_no DESC LIMIT 1) er ON true
            WHERE d.id=%s AND d.owner_id=%s AND d.deleted_at IS NULL AND cd.chat_id=%s FOR UPDATE OF d,dv""",
            (document_id, owner_id, chat["id"]),
        ).fetchall()
        if len(documents) != 1:
            raise StaleExtractionPublication()
        document = documents[0]
        if payload.get("document_version_id") and str(
            payload["document_version_id"]
        ) != str(document["version_id"]):
            raise StaleExtractionPublication()
        ready = (
            document["run_status"] == "completed"
            and document["representation_status"] == "ready"
            and document["artifact_storage_key"]
            and document["artifact_sha256"]
        )
        yield store, queue, job, chat, document, bool(ready)


def mark_worker_extraction_started(database_url, *, owner_id, job_id, lease_token):
    with extraction_fence(database_url, owner_id, job_id, lease_token) as (
        store,
        queue,
        job,
        chat,
        document,
        ready,
    ):
        if not ready:
            if not document["run_id"] or document["run_status"] == "completed":
                # A completed extraction lacking a valid representation needs an
                # explicit repair/new run; never replace its immutable payload.
                raise RuntimeError("EXTRACTION_REPRESENTATION_REPAIR_REQUIRED")
            c = store.connection
            c.execute(
                "UPDATE extraction_runs SET status='running',started_at=now(),completed_at=NULL,error_code=NULL WHERE id=%s AND status<>'completed'",
                (document["run_id"],),
            )
            c.execute(
                "UPDATE document_versions SET status='processing' WHERE id=%s",
                (document["version_id"],),
            )
            c.execute(
                "UPDATE chat_documents SET status='processing',error_code=NULL,updated_at=now() WHERE chat_id=%s AND document_version_id=%s",
                (chat["id"], document["version_id"]),
            )
        return {"already_published": ready}


def publish_worker_extraction(
    database_url,
    *,
    owner_id,
    job_id,
    lease_token,
    extraction=None,
    artifact=None,
    retry_at=None,
    before_ack=None,
):
    with extraction_fence(database_url, owner_id, job_id, lease_token) as (
        store,
        queue,
        job,
        chat,
        document,
        ready,
    ):
        c = store.connection
        failed = False
        if not ready:
            if not extraction:
                raise RuntimeError("EXTRACTION_RESULT_REQUIRED")
            failed = extraction["status"] != "ready"
            session = store.load_session(chat["id"])
            current = next(
                (
                    d
                    for d in session["documents"]
                    if d["id"] == str(document["id"])
                    and d["version_id"] == str(document["version_id"])
                ),
                None,
            )
            if current is None:
                raise StaleExtractionPublication()
            if not failed:
                batch = (artifact or {}).get("evidence_batch") or {}
                version = (artifact or {}).get("document_version_id") or batch.get(
                    "document_version_id"
                )
                if str(version) != str(document["version_id"]):
                    raise RuntimeError("EXTRACTION_ARTIFACT_VERSION_MISMATCH")
                if not extraction.get("extraction_name") or (
                    artifact.get("representation") or {}
                ).get("id") != extraction.get("representation_id"):
                    raise RuntimeError("EXTRACTION_ARTIFACT_IDENTITY_MISMATCH")
                if sha256(
                    store._json(artifact).encode("utf-8")
                ).hexdigest() != extraction.get("artifact_sha256"):
                    raise RuntimeError("EXTRACTION_ARTIFACT_HASH_MISMATCH")
            current.update(
                extraction_status="failed" if failed else "ready",
                page_count=(
                    extraction.get("page_count")
                    if extraction.get("page_count") is not None
                    else current.get("page_count")
                ),
                numeric_evidence_count=extraction.get("numeric_evidence_count") or 0,
                extraction_error=extraction.get("error") if failed else None,
            )
            if not failed:
                current.update(
                    extraction_name=extraction["extraction_name"],
                    extraction_sha256=extraction["artifact_sha256"],
                    representation_id=extraction["representation_id"],
                    extraction_run_id=batch.get("extraction_run_id"),
                )
                current.pop("evidence_state", None)
            session["updated_at"] = datetime.now(timezone.utc).isoformat()
            # Metadata publication needs only this document, not the worker's
            # stale session/messages from before parsing. Other current rows
            # were loaded inside the same owner/chat fence.
            snapshot = {**session, "documents": [current], "messages": []}
            store.sync_catalog(
                {"sessions": {session["id"]: snapshot}},
                extraction_loader=(lambda _: artifact) if not failed else None,
            )
        if before_ack is not None:
            before_ack(c)
        result = {
            "document_id": str(document["id"]),
            "document_version_id": str(document["version_id"]),
            "reused": ready,
        }
        if failed:
            acknowledged = queue.fail(
                job_id=UUID(str(job_id)),
                lease_token=UUID(str(lease_token)),
                error_code="EXTRACTION_FAILED",
                retry_at=retry_at,
                connection=c,
            )
        else:
            acknowledged = queue.succeed(
                job_id=UUID(str(job_id)),
                lease_token=UUID(str(lease_token)),
                result=result,
                connection=c,
            )
        if not acknowledged:
            raise StaleExtractionPublication()
    return {
        **result,
        "queue_acked": True,
        **({"failed": True, "retrying": retry_at is not None} if failed else {}),
    }
