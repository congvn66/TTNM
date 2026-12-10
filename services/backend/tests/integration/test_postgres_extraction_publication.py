"""Real PostgreSQL gates for extraction start/result/ACK, without provider I/O."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID, uuid4
import json
import pytest
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _owner,
    _q,
    _queue,
    _store,
    _save,
    _session,
    _enqueue_reading,
)
from report_qa.infrastructure.postgres.extraction_publication import (
    mark_worker_extraction_started,
    publish_worker_extraction,
    StaleExtractionPublication,
)
from report_qa.infrastructure.postgres.archive_store import PostgresArchiveStore

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs a disposable SOURCELENS_TEST_DATABASE_URL"
)


def prepared():
    owner = _owner()
    session = _save(owner, _session(owner, status="queued"))
    document = session["documents"][0]["id"]
    version = _q("SELECT id FROM document_versions WHERE document_id=%s", (document,))[
        0
    ]["id"]
    job = _enqueue_reading(owner, session)
    lease = uuid4()
    _q(
        "UPDATE jobs SET status='running',lease_token=%s,lease_expires_at=now()+interval '2 minutes',started_at=now(),attempts=1,input_data_revision=0 WHERE id=%s",
        (lease, job["id"]),
    )
    run, representation = str(uuid4()), str(uuid4())
    artifact = {
        "document_version_id": str(version),
        "source_format": "pdf",
        "pages": [{"page": 1, "text": "Revenue 100"}],
        "representation": {
            "id": representation,
            "kind": "docling_json",
            "parser_name": "fixture",
            "parser_version": "v1",
        },
        "paragraphs": [],
        "evidence_batch": {
            "document_version_id": str(version),
            "extraction_run_id": run,
            "evidences": [
                {
                    "evidence_key": "revenue",
                    "page_number": 1,
                    "bbox": [0.1, 0.1, 0.4, 0.2],
                    "numeric_value": "100",
                    "raw_text": "Revenue 100",
                    "value_kind": "number",
                    "data_status": "valid",
                    "extraction_method": "text",
                    "semantic": {"unit": "VND"},
                }
            ],
        },
    }
    digest = sha256(
        json.dumps(artifact, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    extraction = {
        "status": "ready",
        "extraction_name": f"{document}.{run}.json",
        "artifact_sha256": digest,
        "representation_id": representation,
        "page_count": 1,
        "numeric_evidence_count": 1,
        "error": None,
    }
    context = {"owner_id": owner, "job_id": job["id"], "lease_token": lease}
    return session, document, artifact, extraction, context


def count_sources(document):
    return _q(
        "SELECT count(*) AS n FROM source_regions sr JOIN extraction_runs er ON er.id=sr.extraction_run_id JOIN document_versions dv ON dv.id=er.document_version_id WHERE dv.document_id=%s",
        (document,),
    )[0]["n"]


def test_start_and_publication_are_fenced_and_queue_ack_is_the_same_commit():
    session, document, artifact, extraction, context = prepared()
    assert mark_worker_extraction_started(DATABASE_URL, **context) == {
        "already_published": False
    }
    assert (
        _store(context["owner_id"]).load_session(session["id"])["documents"][0][
            "extraction_status"
        ]
        == "processing"
    )
    result = publish_worker_extraction(
        DATABASE_URL, **context, extraction=extraction, artifact=artifact
    )
    assert result["queue_acked"] and count_sources(document) == 1
    actual = _store(context["owner_id"]).load_session(session["id"])["documents"][0]
    assert (
        actual["extraction_status"] == "ready"
        and actual["extraction_name"] == extraction["extraction_name"]
        and actual["extraction_sha256"] == extraction["artifact_sha256"]
    )
    assert (
        _queue().get(owner_id=context["owner_id"], job_id=UUID(context["job_id"]))[
            "status"
        ]
        == "succeeded"
    )
    with pytest.raises(StaleExtractionPublication):
        publish_worker_extraction(
            DATABASE_URL, **context, extraction=extraction, artifact=artifact
        )
    assert count_sources(document) == 1


def test_crash_after_sources_before_ack_rolls_back_everything_then_retry_commits():
    session, document, artifact, extraction, context = prepared()
    mark_worker_extraction_started(DATABASE_URL, **context)

    def crash(connection):
        raise RuntimeError("injected crash before extraction ACK")

    with pytest.raises(RuntimeError, match="injected crash"):
        publish_worker_extraction(
            DATABASE_URL,
            **context,
            extraction=extraction,
            artifact=artifact,
            before_ack=crash,
        )
    assert count_sources(document) == 0
    assert (
        _q(
            "SELECT count(*) AS n FROM document_representations WHERE document_version_id=%s",
            (artifact["document_version_id"],),
        )[0]["n"]
        == 0
    )
    assert (
        _queue().get(owner_id=context["owner_id"], job_id=UUID(context["job_id"]))[
            "status"
        ]
        == "running"
    )
    assert publish_worker_extraction(
        DATABASE_URL, **context, extraction=extraction, artifact=artifact
    )["queue_acked"]


@pytest.mark.parametrize(
    "change", ["cancel", "token", "expired", "revision", "archive", "owner"]
)
def test_result_cannot_publish_after_lease_revision_or_access_changed(change):
    session, document, artifact, extraction, context = prepared()
    mark_worker_extraction_started(DATABASE_URL, **context)
    if change == "cancel":
        _queue().cancel(owner_id=context["owner_id"], job_id=UUID(context["job_id"]))
    if change == "token":
        _q("UPDATE jobs SET lease_token=%s WHERE id=%s", (uuid4(), context["job_id"]))
    if change == "expired":
        _q(
            "UPDATE jobs SET lease_expires_at=now()-interval '1 second' WHERE id=%s",
            (context["job_id"],),
        )
    if change == "revision":
        _q(
            "UPDATE chats SET data_revision=data_revision+1 WHERE id=%s",
            (session["id"],),
        )
    if change == "archive":
        PostgresArchiveStore(DATABASE_URL, context["owner_id"]).archive(
            "document", document, chat_id=session["id"]
        )
    if change == "owner":
        context["owner_id"] = _owner()
    with pytest.raises(StaleExtractionPublication):
        publish_worker_extraction(
            DATABASE_URL, **context, extraction=extraction, artifact=artifact
        )
    assert count_sources(document) == 0


def test_lease_expiry_at_ack_rolls_back_the_new_sources_and_ready_status():
    session, document, artifact, extraction, context = prepared()
    mark_worker_extraction_started(DATABASE_URL, **context)

    def expire(connection):
        connection.execute(
            "UPDATE jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=%s",
            (context["job_id"],),
        )

    with pytest.raises(StaleExtractionPublication):
        publish_worker_extraction(
            DATABASE_URL,
            **context,
            extraction=extraction,
            artifact=artifact,
            before_ack=expire,
        )
    assert count_sources(document) == 0
    assert (
        _store(context["owner_id"]).load_session(session["id"])["documents"][0][
            "extraction_status"
        ]
        == "processing"
    )


@pytest.mark.parametrize("retry", [False, True])
def test_failed_reading_and_queue_failure_or_retry_are_atomic(retry):
    session, document, artifact, extraction, context = prepared()
    mark_worker_extraction_started(DATABASE_URL, **context)
    failure = {
        "status": "failed",
        "error": "MISSING_DEPENDENCY:test",
        "page_count": None,
        "numeric_evidence_count": 0,
    }
    result = publish_worker_extraction(
        DATABASE_URL,
        **context,
        extraction=failure,
        retry_at=datetime.now(timezone.utc) + timedelta(minutes=1) if retry else None,
    )
    assert result["queue_acked"] and result["failed"] and result["retrying"] == retry
    job = _queue().get(owner_id=context["owner_id"], job_id=UUID(context["job_id"]))
    assert (
        job["status"] == ("queued" if retry else "failed")
        and count_sources(document) == 0
    )
    state = _store(context["owner_id"]).load_session(session["id"])["documents"][0]
    assert (
        state["extraction_status"] == ("queued" if retry else "failed")
        and state["page_count"] == 2
    )


def test_reclaimed_legacy_job_acknowledges_ready_reading_without_new_sources():
    session, document, artifact, extraction, context = prepared()
    mark_worker_extraction_started(DATABASE_URL, **context)
    publish_worker_extraction(
        DATABASE_URL, **context, extraction=extraction, artifact=artifact
    )
    job = _enqueue_reading(context["owner_id"], session)
    lease = uuid4()
    _q(
        "UPDATE jobs SET status='running',lease_token=%s,lease_expires_at=now()+interval '2 minutes',started_at=now(),attempts=1 WHERE id=%s",
        (lease, job["id"]),
    )
    context.update(job_id=job["id"], lease_token=lease)
    assert mark_worker_extraction_started(DATABASE_URL, **context)["already_published"]
    assert (
        publish_worker_extraction(DATABASE_URL, **context)["reused"]
        and count_sources(document) == 1
    )


@pytest.mark.parametrize("action", ["heartbeat", "succeed", "fail", "supersede"])
def test_expired_token_cannot_extend_or_finish_a_job_before_reclaim(action):
    session, document, artifact, extraction, context = prepared()
    _q(
        "UPDATE jobs SET lease_expires_at=clock_timestamp()-interval '1 second' WHERE id=%s",
        (context["job_id"],),
    )
    queue = _queue()
    arguments = {
        "job_id": UUID(context["job_id"]),
        "lease_token": context["lease_token"],
    }
    if action == "fail":
        arguments["error_code"] = "QA_EXPIRED"
    if action == "supersede":
        arguments["reason"] = "QA_EXPIRED"
    assert not getattr(queue, action)(**arguments)
    assert (
        queue.get(owner_id=context["owner_id"], job_id=UUID(context["job_id"]))[
            "status"
        ]
        == "running"
    )


@pytest.mark.parametrize("size", [100, 1001])
def test_large_publication_uses_bounded_query_groups_and_preserves_exact_facts(
    monkeypatch, size
):
    from copy import deepcopy
    from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore

    session, document, artifact, extraction, context = prepared()
    sample = artifact["evidence_batch"]["evidences"][0]
    facts = [
        {**deepcopy(sample), "evidence_key": f"fact-{i}", "numeric_value": str(i)}
        for i in range(size)
    ]
    facts[1]["numeric_value"] = "0.12345678901234567890123456789"
    facts[3].update(numeric_value=None, data_status="missing", value_kind="number")
    artifact["evidence_batch"]["evidences"] = facts
    extraction["artifact_sha256"] = sha256(
        json.dumps(artifact, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    extraction["numeric_evidence_count"] = size
    mark_worker_extraction_started(DATABASE_URL, **context)
    original = PostgresRuntimeStore._execute
    calls = []

    def measured(self, sql, values=()):
        calls.append(sql)
        return original(self, sql, values)

    monkeypatch.setattr(PostgresRuntimeStore, "_execute", measured)
    publish_worker_extraction(
        DATABASE_URL, **context, extraction=extraction, artifact=artifact
    )
    assert len(calls) < 80, f"{len(calls)} query calls for {size} facts"
    rows = _q(
        """SELECT sr.meta->>'evidence_key' AS key,ee.raw_value::text,ee.data_status,er.numeric_value::text AS current_value
         FROM extracted_evidences ee JOIN source_regions sr ON sr.id=ee.source_region_id
         JOIN source_region_bindings b ON b.source_region_id=sr.id
         JOIN chat_evidences ce ON ce.extracted_evidence_id=ee.id
         JOIN evidence_revisions er ON er.id=ce.current_revision_id WHERE ce.chat_id=%s""",
        (session["id"],),
    )
    assert len(rows) == size
    by_key = {row["key"]: row for row in rows}
    assert by_key["fact-0"]["raw_value"] == by_key["fact-0"]["current_value"] == "0"
    assert (
        by_key["fact-1"]["raw_value"]
        == by_key["fact-1"]["current_value"]
        == facts[1]["numeric_value"]
    )
    assert (
        by_key["fact-3"]["raw_value"] is None
        and by_key["fact-3"]["data_status"] == "missing"
    )


def test_native_source_batch_uses_real_sql_null_for_pdf_coordinates():
    from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore

    owner = _owner()
    session = _session(owner, status="ready")
    document = session["documents"][0]
    document.update(
        file_name="report.docx",
        source_format="docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        page_count=None,
    )
    representation, source = uuid4(), uuid4()
    artifact = {
        "representation": {
            "id": str(representation),
            "kind": "indexed_native",
            "parser_name": "fixture",
            "parser_version": "v1",
        },
        "source_regions": [
            {
                "id": str(source),
                "kind": "paragraph",
                "text": "Source",
                "item_ref": "#/blocks/1",
                "selector": {"type": "whole_item"},
                "origins": [{"type": "docx_block", "paragraph_index": 1}],
            }
        ],
        "evidence_batch": {"evidences": []},
    }
    _store(owner).sync_catalog(
        {"sessions": {session["id"]: session}}, extraction_loader=lambda _: artifact
    )
    actual = _q(
        "SELECT page_number IS NULL AS no_page,bbox IS NULL AS no_bbox FROM source_regions WHERE id=%s",
        (source,),
    )[0]
    assert actual == {"no_page": True, "no_bbox": True}
