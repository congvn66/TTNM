"""Small PostgreSQL worker for durable extraction jobs.

It intentionally shares the application extraction function with the API so
there is one domain implementation. The worker owns the lease and never
publishes a result after its lease has been lost.
"""

from __future__ import annotations

import argparse
import logging
import json
import multiprocessing
import os
import signal
import threading
import time
from datetime import datetime, timedelta, timezone
from uuid import UUID

from starlette.requests import Request
from starlette.responses import Response
import psycopg

from fastapi import HTTPException

from report_qa.api.main import (
    SessionQuestionRequest,
    ask_session_document,
    complete_document_extraction,
    get_session,
    mark_chart_prefetch_failed,
    prefetch_document_chart,
    save_session,
)
from report_qa.api.user_messages import MESSAGES
from report_qa.application.docling_extraction import warm_up_in_background
from report_qa.infrastructure.observability import begin_timings, reset_timings
from report_qa.config import settings
from report_qa.infrastructure.postgres.job_queue import PostgresJobQueue
from report_qa.infrastructure.postgres.health import postgres_health
from report_qa.infrastructure.postgres.upload_repository import PostgresUploadRepository
from report_qa.worker.upload_handlers import UploadValidationTerminal, cleanup_upload_objects
from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore
from report_qa.infrastructure.postgres.answer_publication import publish_worker_answer
from report_qa.infrastructure.postgres.extraction_publication import mark_worker_extraction_started, publish_worker_extraction


logger = logging.getLogger("report_qa.worker")
STOP = False
CANCELLED_EXIT_CODE = 75
HEARTBEAT_SECONDS = 10
SUPPORTED_JOB_KINDS = (
    "answer_question",
    "extract_document",
    "prefetch_chart",
    "validate_uploaded_object",
)
# Expired guests are removed this often, between jobs, by whichever worker gets the lock.
CLEANUP_EVERY_SECONDS = 3600


def configure_worker_logging() -> None:
    """Configure each spawned worker, not only its supervisor."""
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(processName)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    logger.propagate = False


def _clean_expired_guests() -> None:
    from psycopg.rows import dict_row

    from report_qa.api.object_storage_runtime import object_storage
    from report_qa.api.session_storage import EXTRACTION_ROOT, UPLOAD_ROOT, number_state_root
    from report_qa.application.guest_cleanup import LocalCopies, remove_expired_guests
    try:
        local = LocalCopies(uploads=UPLOAD_ROOT, extractions=EXTRACTION_ROOT, number_state=number_state_root())
        with psycopg.connect(settings.database_url, row_factory=dict_row, autocommit=True) as connection:
            removed = remove_expired_guests(connection, object_storage, local)
        if removed:
            logger.info("removed %d expired guests", removed)
    except Exception:
        logger.exception("guest cleanup failed; trying again in an hour")


class StaleJobError(RuntimeError):
    """The answer was computed from an input snapshot that is no longer current."""


class AnswerFailed(RuntimeError):
    """The answer failed and its card already says so: the job ends without a retry.

    A silent retry kept the job queued while the card read "failed", and a
    rate-limited provider is not back a second later. The reader asks again.
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RetryLater(RuntimeError):
    """The question came before its report was read: the job tries again in WAIT_FOR_READING_SECONDS, its card still waiting."""


WAIT_FOR_READING_SECONDS = 30


def _failure_code(exc: Exception) -> str:
    """The user-facing code of an answer failure: the API error's code, else ANSWER_FAILED."""
    detail = exc.detail if isinstance(exc, HTTPException) else None
    code = detail.get("code") if isinstance(detail, dict) else None
    return code if code in MESSAGES else "ANSWER_FAILED"


def _stop(*_args) -> None:
    global STOP
    STOP = True


def complete_answer_job(payload: dict[str, object], *, publish_guard=None, last_try: bool = True, publish_result=None) -> dict | None:
    """Run the existing grounded answer pipeline and replace its placeholder.

    The compatibility API still owns the orchestration code.  This adapter
    makes the queue boundary real without maintaining a second answer
    implementation; the generated temporary pair is collapsed into the
    persisted assistant placeholder before the worker acknowledges the job.
    """
    session_id = str(payload["session_id"])
    assistant_id = str(payload["assistant_message_id"])
    owner_id = str(payload.get("owner_id") or "")
    if not owner_id:
        raise RuntimeError("JOB_OWNER_MISSING")
    session = get_session(session_id, owner_id)
    placeholder = next((item for item in session.get("messages", []) if item.get("id") == assistant_id), None)
    if placeholder is None:
        # The question and its card are stored with the job in one transaction, so this is a job from before
        # that: there is no card to answer into, and an answer without its question would not be saved.
        logger.warning("answer job has no stored question; skipped session=%s message=%s", session_id, assistant_id)
        return
    if placeholder.get("status") == "completed":
        return
    request = Request({
        "type": "http", "method": "POST", "path": f"/api/v1/sessions/{session_id}/messages",
        "headers": [(b"x-worker-job", b"1"), (b"x-trace-id", str(payload.get("trace_id") or "").encode("ascii", "ignore"))],
        "query_string": b"", "server": ("worker", 0), "client": ("worker", 0), "scheme": "http",
    })
    request.state.internal_owner_id = owner_id
    request.state.worker_job = True
    response = Response()
    try:
        result = ask_session_document(session_id, SessionQuestionRequest(document_id=str(payload["document_id"]), question=str(payload["question"])), request, response)
    except Exception as exc:
        if publish_guard is not None and not publish_guard():
            raise StaleJobError("STALE_OR_CANCELLED_JOB") from exc
        code = _failure_code(exc)
        if code == "EXTRACTION_NOT_READY" and not last_try:
            raise RetryLater(code) from exc
        text = MESSAGES[code]
        session = get_session(session_id, owner_id)
        placeholder = next((item for item in session.get("messages", []) if item.get("id") == assistant_id), None)
        if placeholder is None:
            raise
        placeholder.update({"status": "failed", "mode": "answer_question_job", "body": text, "structured_answer": {"presentation": "error_v1", "answer": text, "summary": "", "error_code": code, "sections": [], "formulas": [], "tables": [], "claims": [], "warnings": [], "cited_pages": []}})
        # Only this session: the worker's cache holds older copies of other sessions, and saving those
        # put back document and answer states that had moved on since.
        if publish_result is not None:
            logger.warning("answer failed code=%s session=%s message=%s", code, session_id, assistant_id)
            return publish_result(placeholder, code)
        save_session(session, owner_id)
        logger.warning("answer failed code=%s session=%s message=%s", code, session_id, assistant_id, exc_info=exc)
        raise AnswerFailed(code) from exc

    if publish_guard is not None and not publish_guard():
        raise StaleJobError("STALE_OR_CANCELLED_JOB")
    session = get_session(session_id, owner_id)
    generated_user = result["user_message"]
    generated_assistant = result["assistant_message"]
    if publish_result is not None:
        return publish_result(generated_assistant, None)
    session["messages"] = [item for item in session.get("messages", []) if item.get("id") not in {generated_user["id"], generated_assistant["id"]}]
    placeholder = next((item for item in session["messages"] if item.get("id") == assistant_id), None)
    if placeholder is None:
        # A crash between placeholder persistence and worker execution should
        # never silently lose the answer. Keep the generated assistant with a
        # stable job result if the placeholder was removed by a user action.
        generated_assistant["id"] = assistant_id
        session["messages"].append(generated_assistant)
    else:
        placeholder.clear()
        placeholder.update(generated_assistant)
        placeholder["id"] = assistant_id
        placeholder["status"] = "completed"
        placeholder["trace"] = [*(placeholder.get("trace") or []), {"stage": "job_worker", "status": "completed"}]
    session["updated_at"] = datetime.now(timezone.utc).isoformat()
    save_session(session, owner_id)


# A running library call cannot always be interrupted. The CLI therefore runs
# the answer and background lanes in separate processes; this exit only reaps
# the process that owns the cancelled job, never the other lane.


def _heartbeat_loop(
    queue: PostgresJobQueue,
    job_id: UUID,
    lease_token: UUID,
    stop: threading.Event,
    lease_lost: threading.Event | None = None,
) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            alive = queue.heartbeat(
                job_id=job_id,
                lease_token=lease_token,
                lease_seconds=60,
                progress={"stage": "running"},
            )
        except (psycopg.OperationalError, psycopg.InterfaceError):
            logger.warning("job heartbeat unavailable; retrying job_id=%s", job_id)
            continue
        # Publication may have atomically ACKed while this heartbeat waited
        # for the same job lock. A deliberate stop wins over a stale response.
        if stop.is_set():
            return
        if alive:
            continue
        try:
            status = queue.status(job_id)
        except (psycopg.OperationalError, psycopg.InterfaceError):
            logger.warning(
                "job status unavailable after missed heartbeat; retrying job_id=%s",
                job_id,
            )
            continue
        if stop.is_set():
            return
        if status == "cancelled":
            if lease_lost is not None:
                lease_lost.set()
            logger.warning(
                "job cancelled while running; restarting the worker job_id=%s", job_id
            )
            os._exit(CANCELLED_EXIT_CODE)
        logger.warning("job lease lost during heartbeat job_id=%s", job_id)
        if lease_lost is not None:
            lease_lost.set()
        return


def _does_housekeeping(kinds: list[str] | None) -> bool:
    """Every worker cleans up unless it only answers questions."""
    return not kinds or any(kind != "answer_question" for kind in kinds)


def run(
    *,
    poll_seconds: float = 1.0,
    worker_id: str | None = None,
    once: bool = False,
    kinds_override: list[str] | None = None,
    stop_event: Any | None = None,
) -> None:
    if settings.persistence_backend != "postgres":
        raise RuntimeError("worker requires PERSISTENCE_BACKEND=postgres")
    queue = PostgresJobQueue(settings.database_url)
    # Two workers that finish readings of one chat save it one after the other.
    PostgresRuntimeStore.save_statement_timeout = "10min"
    # The launcher passes a stable identity through the environment so that
    # ``job_events`` can distinguish a deployed worker from a one-off smoke
    # process.  Fall back to the PID for local/manual runs.
    worker_id = worker_id or os.getenv("SOURCELENS_WORKER_ID") or f"worker-{os.getpid()}"
    # SOURCELENS_WORKER_KINDS=answer_question makes a worker that only answers, so questions never wait
    # behind readings. Unset: every kind, answers first.
    kinds = kinds_override
    if kinds is None:
        kinds = [item.strip() for item in os.getenv("SOURCELENS_WORKER_KINDS", "").split(",") if item.strip()] or None
    advertised_kinds = kinds or list(SUPPORTED_JOB_KINDS)
    unsupported = sorted(set(advertised_kinds) - set(SUPPORTED_JOB_KINDS))
    if unsupported:
        raise ValueError(f"unsupported worker job kinds: {', '.join(unsupported)}")
    reconnect_delay = max(1.0, poll_seconds)
    # Removing expired guests and upload attempts is done by the worker that reads, not by an
    # answers-only worker next to it, so it does not run twice.
    housekeeping = not once and _does_housekeeping(kinds)
    next_cleanup = 0.0
    next_upload_cleanup = 0.0
    next_worker_heartbeat = 0.0
    while not STOP and not (stop_event and stop_event.is_set()):
        if hasattr(queue, "heartbeat_worker") and time.monotonic() >= next_worker_heartbeat:
            next_worker_heartbeat = time.monotonic() + 10
            try:
                queue.heartbeat_worker(worker_id=worker_id, kinds=advertised_kinds)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                logger.warning("worker capability heartbeat unavailable worker_id=%s", worker_id)
        # On a clock, not only when idle: a busy worker must still remove expired guests.
        if housekeeping and time.monotonic() >= next_cleanup:
            next_cleanup = time.monotonic() + CLEANUP_EVERY_SECONDS
            _clean_expired_guests()
        if housekeeping and time.monotonic() >= next_upload_cleanup:
            next_upload_cleanup = time.monotonic() + 300
            try:
                count = cleanup_upload_objects(PostgresUploadRepository(settings.database_url))
                if count:
                    logger.info("cleaned %d expired upload attempts", count)
            except Exception:
                logger.exception("upload reconciliation failed; it will retry in five minutes")
        claim_started=time.perf_counter()
        try:
            job = queue.claim(worker_id=worker_id, **({"kinds": kinds} if kinds else {}))
            reconnect_delay = max(1.0, poll_seconds)
        except (psycopg.OperationalError, psycopg.InterfaceError) as exc:
            # A transient Supabase/pooler outage must not kill the worker and
            # leave every document permanently queued. Reconnect with bounded
            # exponential backoff; the next successful claim resumes safely.
            logger.error("queue unavailable; retrying in %.1fs error=%s", reconnect_delay, type(exc).__name__)
            if once:
                raise
            if stop_event:
                stop_event.wait(min(30.0, reconnect_delay))
            else:
                time.sleep(min(30.0, reconnect_delay))
            reconnect_delay = min(30.0, reconnect_delay * 2)
            continue
        if job is None:
            if once:
                return
            if stop_event:
                stop_event.wait(poll_seconds)
            else:
                time.sleep(poll_seconds)
            continue
        claim_ms=round((time.perf_counter()-claim_started)*1000,2)
        job_id = UUID(job["id"])
        lease_token = UUID(job["lease_token"])
        heartbeat_stop = threading.Event()
        lease_lost = threading.Event()
        heartbeat = threading.Thread(target=_heartbeat_loop, args=(queue, job_id, lease_token, heartbeat_stop, lease_lost), daemon=True)
        heartbeat.start()

        def publish_guard() -> bool:
            return not lease_lost.is_set() and queue.can_publish(
                job_id=job_id, lease_token=lease_token,
                input_data_revision=job.get("input_data_revision"),
            )

        metrics,metrics_token=begin_timings()
        execution_started=time.perf_counter()
        timing_context={"job_id":str(job_id),"trace_id":(job.get("payload") or {}).get("trace_id"),
            "kind":job["kind"],"attempt":job.get("attempts"),"queue_wait_ms":job.get("queue_wait_ms"),"claim_ms":claim_ms}
        logger.info("FLOW JOB_STARTED %s",json.dumps(timing_context,separators=(",",":")))
        execution_outcome="failed"
        try:
            # jobs.owner_id is the owner; a sign-in moves it to the account while the job waits.
            payload = {**(job.get("payload") or {}), **({"owner_id": job["owner_id"]} if job.get("owner_id") else {})}
            if job["kind"] == "extract_document":
                result = complete_document_extraction(
                    str(payload["session_id"]),str(payload["document_id"]),payload.get("trace_id"),payload.get("owner_id"),
                    publish_guard=publish_guard,
                    start_processing=lambda: mark_worker_extraction_started(settings.database_url,owner_id=job["owner_id"],job_id=job_id,lease_token=lease_token),
                    publish_result=lambda extraction,artifact: publish_worker_extraction(
                        settings.database_url,owner_id=job["owner_id"],job_id=job_id,lease_token=lease_token,
                        extraction=extraction,artifact=artifact,
                        retry_at=(datetime.now(timezone.utc)+timedelta(seconds=min(60,2**max(0,int(job.get("attempts") or 0)-1))))
                            if extraction and extraction["status"]!="ready" and int(job.get("attempts") or 0)<int(job.get("max_attempts") or 3) else None),
                ) or {"document_id":payload.get("document_id")}
            elif job["kind"] == "answer_question":
                result = complete_answer_job(
                    payload,
                    last_try=int(job.get("attempts") or 0) >= int(job.get("max_attempts") or 3),
                    publish_result=lambda answer, error: publish_worker_answer(
                        settings.database_url, owner_id=job["owner_id"], job_id=job_id, lease_token=lease_token,
                        answer=answer, error_code=error),
                    publish_guard=lambda: not lease_lost.is_set() and queue.can_publish(
                        job_id=job_id,
                        lease_token=lease_token,
                        input_data_revision=job.get("input_data_revision"),
                    ),
                )
                result = result or {"assistant_message_id": payload.get("assistant_message_id")}
            elif job["kind"] == "prefetch_chart":
                result = prefetch_document_chart(
                    str(payload["session_id"]),
                    str(payload["document_id"]),
                    str(payload["chart_region_key"]),
                    str(payload.get("trace_id") or ""),
                    str(payload["owner_id"]),
                    publish_guard=publish_guard,
                )
            elif job["kind"] == "validate_uploaded_object":
                from report_qa.worker.upload_handlers import validate_uploaded_object

                result = validate_uploaded_object(payload, job=job, queue=queue, job_id=job_id, lease_token=lease_token)
            else:
                queue.fail(job_id=job_id, lease_token=lease_token, error_code="UNSUPPORTED_JOB_KIND")
                continue
            if not result.get("queue_acked") and not queue.succeed(job_id=job_id, lease_token=lease_token, result=result):
                logger.warning("job lease lost before publish job_id=%s", job_id)
                execution_outcome="lease_rejected"
            else:
                execution_outcome="retrying" if result.get("retrying") else "failed" if result.get("failed") else "succeeded"
        except Exception as exc:
            attempts = int(job.get("attempts") or 0)
            stale = isinstance(exc, StaleJobError) or str(exc) == "STALE_OR_CANCELLED_JOB"
            terminal_upload = isinstance(exc, UploadValidationTerminal)
            final = stale or isinstance(exc, AnswerFailed) or terminal_upload
            delay = WAIT_FOR_READING_SECONDS if isinstance(exc, RetryLater) else min(60, 2 ** max(0, attempts - 1))
            retry_at = None if final else datetime.now(timezone.utc) + timedelta(seconds=delay) if attempts < int(job.get("max_attempts") or 3) else None
            try:
                if stale:
                    queue.supersede(job_id=job_id, lease_token=lease_token, reason="STALE_INPUT_REVISION")
                else:
                    code = exc.code if isinstance(exc, (AnswerFailed, UploadValidationTerminal)) else "ANSWER_FAILED" if job.get("kind") == "answer_question" else "UPLOAD_VALIDATION_FAILED" if job.get("kind") == "validate_uploaded_object" else "CHART_PREFETCH_FAILED" if job.get("kind") == "prefetch_chart" else "EXTRACTION_FAILED"
                    queue.fail(job_id=job_id, lease_token=lease_token, error_code=code, retry_at=retry_at)
                    if job.get("kind") == "prefetch_chart" and retry_at is None:
                        payload = job.get("payload") or {}
                        mark_chart_prefetch_failed(
                            str(payload["session_id"]),
                            str(payload["document_id"]),
                            str(payload["chart_region_key"]),
                            str(job["owner_id"]),
                            code,
                        )
                    if job.get("kind") == "validate_uploaded_object" and retry_at is None:
                        try:
                            upload_id = UUID(str((job.get("payload") or {})["upload_id"]))
                            PostgresUploadRepository(settings.database_url).record_validation_failure(upload_id=upload_id, error_code=code, retryable=False)
                        except Exception:
                            logger.exception("could not persist terminal upload validation state job_id=%s", job_id)
            except (psycopg.OperationalError, psycopg.InterfaceError):
                # The lease may be recovered by another worker after a DB
                # outage. Never terminate the process while reporting failure.
                logger.error("could not persist job failure; lease recovery will retry job_id=%s", job_id)
            logger.exception("job failed job_id=%s kind=%s retry=%s", job_id, job.get("kind"), bool(retry_at))
        finally:
            heartbeat_stop.set()
            heartbeat.join(timeout=1)
            logger.info("FLOW JOB_FINISHED %s",json.dumps({**timing_context,"outcome":execution_outcome,
                "duration_ms":round((time.perf_counter()-execution_started)*1000,2),**metrics.summary()},separators=(",",":")))
            reset_timings(metrics_token)


def _run_worker_lane(poll_seconds: float, worker_id: str, kinds: list[str], stop_event: Any) -> None:
    configure_worker_logging()
    global STOP
    STOP = False
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    # A spawned child owns its model memory; warming the supervisor does not warm this process.
    if _reads_pdfs(",".join(kinds)):
        warm_up_in_background()
    run(poll_seconds=poll_seconds, worker_id=worker_id, kinds_override=kinds, stop_event=stop_event)


def _supervise_worker_lanes(poll_seconds: float) -> None:
    """Run answer and document work in separate restartable OS processes."""
    context = multiprocessing.get_context("spawn")
    stop_event = context.Event()
    base_id = os.getenv("SOURCELENS_WORKER_ID") or f"worker-{os.getpid()}"
    lane_specs = [
        (f"{base_id}-answers", ["answer_question"]),
        (f"{base_id}-background", ["extract_document", "validate_uploaded_object", "prefetch_chart"]),
    ]
    processes = []
    restart_after: dict[str, float] = {}

    def start_lane(worker_id: str, kinds: list[str]):
        process = context.Process(
            target=_run_worker_lane,
            args=(poll_seconds, worker_id, kinds, stop_event),
            name=worker_id,
            daemon=False,
        )
        process.start()
        logger.info("worker lane started worker_id=%s pid=%s kinds=%s", worker_id, process.pid, ",".join(kinds))
        return process

    for worker_id, kinds in lane_specs:
        processes.append((worker_id, kinds, start_lane(worker_id, kinds)))
    try:
        while not STOP:
            for index, (worker_id, kinds, process) in enumerate(processes):
                if process.is_alive():
                    continue
                process.join()
                now = time.monotonic()
                if now < restart_after.get(worker_id, 0):
                    continue
                logger.error("worker lane exited worker_id=%s exit_code=%s; restarting", worker_id, process.exitcode)
                processes[index] = (worker_id, kinds, start_lane(worker_id, kinds))
                restart_after[worker_id] = now + 1.0
            time.sleep(0.25)
    finally:
        stop_event.set()
        for _worker_id, _kinds, process in processes:
            process.join(timeout=15)
            if process.is_alive():
                logger.warning("terminating worker lane after shutdown timeout pid=%s", process.pid)
                process.terminate()
                process.join(timeout=5)


def main() -> None:
    configure_worker_logging()
    parser = argparse.ArgumentParser(description="Run the durable PostgreSQL worker.")
    parser.add_argument("--once", action="store_true", help="Claim at most one job, useful for smoke tests.")
    parser.add_argument("--poll-seconds", type=float, default=1.0, help="Idle poll interval (default: 1s).")
    args = parser.parse_args()
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    if settings.persistence_backend == "postgres":
        database = postgres_health()
        if database.get("status") != "ok":
            logger.error("worker startup refused: database=%s revision=%s required=%s", database.get("status"), database.get("schema_revision"), database.get("required_revision"))
            raise RuntimeError(database.get("error_code") or "DATABASE_NOT_READY")
    poll_seconds = max(0.1, args.poll_seconds)
    configured_kinds = [item.strip() for item in os.getenv("SOURCELENS_WORKER_KINDS", "").split(",") if item.strip()]
    if args.once or configured_kinds:
        # Explicit container workers run in this process; the supervisor warms only its reading child.
        if not args.once and _reads_pdfs(",".join(configured_kinds)):
            warm_up_in_background()
        run(poll_seconds=poll_seconds, once=args.once)
        return

    # Cancellation reaps only the child which owns that job. It must not kill
    # the answer/document lane sibling as it did when lanes shared a process.
    _supervise_worker_lanes(poll_seconds)


def _reads_pdfs(kinds: str) -> bool:
    """Whether a worker with these SOURCELENS_WORKER_KINDS reads PDFs; unset means every kind."""
    names = {item.strip() for item in kinds.split(",") if item.strip()}
    return not names or "extract_document" in names


if __name__ == "__main__":
    main()
