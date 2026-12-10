"""Lease/revision/cancellation and crash gates for the real publication transaction."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import pytest
import psycopg

from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _owner,
    _answer_session,
    _q,
    _queue,
    _store,
)
from report_qa.infrastructure.postgres.answer_publication import (
    publish_worker_answer,
    StaleAnswerPublication,
)
from report_qa.infrastructure.postgres.archive_store import PostgresArchiveStore

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs a disposable SOURCELENS_TEST_DATABASE_URL"
)


def prepared():
    owner = _owner()
    session, assistant = _answer_session(owner, status="processing")
    did = session["documents"][0]["id"]
    job = _queue().enqueue(
        owner_id=owner,
        chat_id=UUID(session["id"]),
        kind="answer_question",
        dedup_key=f"publication:{uuid4()}",
        payload={
            "session_id": session["id"],
            "document_id": did,
            "assistant_message_id": assistant,
        },
        input_data_revision=0,
    )
    lease = uuid4()
    _q(
        "UPDATE jobs SET status='running',lease_token=%s,lease_expires_at=now()+interval '2 minutes',started_at=now(),attempts=1 WHERE id=%s",
        (lease, job["id"]),
    )
    answer = {
        "id": str(uuid4()),
        "role": "assistant",
        "document_id": did,
        "body": "Đã kiểm tra tài liệu.",
        "status": "completed",
        "mode": "answer_question_job",
        "created_at": "2099-01-01T00:00:00Z",
        "structured_answer": {
            "presentation": "document_answer_v1",
            "answer": "Đã kiểm tra tài liệu.",
            "sections": [],
            "claims": [],
            "tables": [],
        },
    }
    options = {
        "owner_id": owner,
        "job_id": job["id"],
        "lease_token": lease,
        "answer": answer,
    }
    return session, assistant, options


def card(session, assistant, owner):
    return next(
        m
        for m in _store(owner).load_session(session["id"])["messages"]
        if m["id"] == assistant
    )


def test_publication_and_ack_are_one_commit_and_replay_does_not_add_revision():
    session, assistant, options = prepared()
    old = card(session, assistant, options["owner_id"])
    result = publish_worker_answer(DATABASE_URL, **options)
    assert result["queue_acked"]
    current = card(session, assistant, options["owner_id"])
    assert (
        current["body"] == options["answer"]["body"]
        and current["status"] == "completed"
    )
    assert current["created_at"] == old["created_at"]
    assert (
        _queue().get(owner_id=options["owner_id"], job_id=UUID(options["job_id"]))[
            "status"
        ]
        == "succeeded"
    )
    assert len(_store(options["owner_id"]).load_session(session["id"])["messages"]) == 2
    revisions = _q(
        "SELECT id FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
        (assistant,),
    )
    with pytest.raises(StaleAnswerPublication):
        publish_worker_answer(DATABASE_URL, **options)
    assert (
        _q(
            "SELECT id FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
            (assistant,),
        )
        == revisions
    )


def test_crash_between_answer_write_and_ack_rolls_back_both_then_retry_commits():
    session, assistant, options = prepared()
    before = _q(
        "SELECT id FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
        (assistant,),
    )

    def crash():
        raise RuntimeError("injected pre-ack process failure")

    with pytest.raises(RuntimeError, match="injected pre-ack"):
        publish_worker_answer(DATABASE_URL, **options, before_ack=crash)
    assert card(session, assistant, options["owner_id"])["status"] == "processing"
    assert (
        _q(
            "SELECT id FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
            (assistant,),
        )
        == before
    )
    assert (
        _queue().get(owner_id=options["owner_id"], job_id=UUID(options["job_id"]))[
            "status"
        ]
        == "running"
    )
    assert publish_worker_answer(DATABASE_URL, **options)["queue_acked"]


@pytest.mark.parametrize(
    "reason",
    [
        "cancelled",
        "expired",
        "replaced_lease",
        "stale_revision",
        "foreign_owner",
        "archived_document",
    ],
)
def test_stale_publication_is_rejected_without_rewriting_answer(reason):
    session, assistant, options = prepared()
    owner = options["owner_id"]
    if reason == "cancelled":
        _queue().cancel(owner_id=owner, job_id=UUID(options["job_id"]))
    elif reason == "expired":
        _q(
            "UPDATE jobs SET lease_expires_at=now()-interval '1 second' WHERE id=%s",
            (options["job_id"],),
        )
    elif reason == "replaced_lease":
        _q("UPDATE jobs SET lease_token=%s WHERE id=%s", (uuid4(), options["job_id"]))
    elif reason == "stale_revision":
        _q("UPDATE chats SET data_revision=1 WHERE id=%s", (session["id"],))
    elif reason == "foreign_owner":
        options["owner_id"] = _owner()
    else:
        PostgresArchiveStore(DATABASE_URL, owner).archive(
            "document", session["documents"][0]["id"], chat_id=session["id"]
        )
    before = _q(
        "SELECT id,answer_text FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
        (assistant,),
    )
    with pytest.raises(StaleAnswerPublication):
        publish_worker_answer(DATABASE_URL, **options)
    assert (
        _q(
            "SELECT id,answer_text FROM answer_revisions WHERE message_id=%s ORDER BY revision_no",
            (assistant,),
        )
        == before
    )


def test_provider_failure_commits_failed_card_and_failed_job_together():
    session, assistant, options = prepared()
    options["answer"].update(
        body="Ch?a th? k?t n?i tr? l?.",
        structured_answer={
            "presentation": "error_v1",
            "error_code": "AI_PROVIDER_UNAVAILABLE",
            "answer": "Ch?a th? k?t n?i tr? l?.",
        },
    )
    publish_worker_answer(DATABASE_URL, **options, error_code="AI_PROVIDER_UNAVAILABLE")
    assert card(session, assistant, options["owner_id"])["status"] == "failed"
    job = _queue().get(owner_id=options["owner_id"], job_id=UUID(options["job_id"]))
    assert job["status"] == "failed" and job["error_code"] == "AI_PROVIDER_UNAVAILABLE"


def test_cancel_waiting_on_publication_lock_cannot_overwrite_completed_answer(
    monkeypatch,
):
    session, assistant, options = prepared()
    ready = Event()
    from report_qa.infrastructure.postgres import job_queue

    original = job_queue.lock_owner

    def observed(connection, owner):
        ready.set()
        return original(connection, owner)

    monkeypatch.setattr(job_queue, "lock_owner", observed)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = []

        def at_commit():
            pending.append(
                executor.submit(
                    _queue().cancel,
                    owner_id=options["owner_id"],
                    job_id=UUID(options["job_id"]),
                )
            )
            assert ready.wait(5), "Cancel thread did not reach the owner lock"
            assert not pending[0].done(), "Cancel bypassed the publication owner lock"

        publish_worker_answer(DATABASE_URL, **options, before_ack=at_commit)
        assert pending[0].result(timeout=5) is False
    assert card(session, assistant, options["owner_id"])["status"] == "completed"
