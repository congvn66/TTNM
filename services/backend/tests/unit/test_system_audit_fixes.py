from uuid import uuid4
from datetime import datetime, timezone
from contextlib import contextmanager

import pytest
from fastapi import HTTPException


def test_postgres_missing_session_does_not_fall_back_to_cached_snapshot(monkeypatch):
    from report_qa.api import main

    owner_id = str(uuid4())
    session_id = str(uuid4())
    stale = {"id": session_id, "owner_id": owner_id, "documents": [], "messages": []}
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "catalog", {"sessions": {session_id: stale}})

    class Store:
        def load_session(self, _session_id):
            return None

    monkeypatch.setattr(main, "_runtime_for_owner", lambda _owner_id: Store())

    with pytest.raises(HTTPException) as error:
        main.get_session(session_id, owner_id)

    assert error.value.status_code == 404
    assert session_id not in main.catalog["sessions"]


def test_postgres_read_error_does_not_return_cached_snapshot(monkeypatch):
    from report_qa.api import main

    owner_id = str(uuid4())
    session_id = str(uuid4())
    stale = {"id": session_id, "owner_id": owner_id, "documents": [], "messages": []}
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "catalog", {"sessions": {session_id: stale}})

    class Store:
        def load_session(self, _session_id):
            raise RuntimeError("database unavailable")

    monkeypatch.setattr(main, "_runtime_for_owner", lambda _owner_id: Store())

    with pytest.raises(RuntimeError, match="database unavailable"):
        main.get_session(session_id, owner_id)

    assert main.catalog["sessions"][session_id] is stale


def test_postgres_connection_error_returns_retryable_503_not_cached_data(monkeypatch):
    import psycopg
    from report_qa.api import main

    owner_id, session_id = str(uuid4()), str(uuid4())
    stale = {"id": session_id, "owner_id": owner_id, "documents": [], "messages": []}
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "catalog", {"sessions": {session_id: stale}})

    class Store:
        def load_session(self, _session_id):
            raise psycopg.OperationalError("dsn details must not be returned")

    monkeypatch.setattr(main, "_runtime_for_owner", lambda _owner_id: Store())

    with pytest.raises(HTTPException) as error:
        main.get_session(session_id, owner_id)

    assert error.value.status_code == 503
    assert error.value.detail["code"] == "DATABASE_UNAVAILABLE"
    assert "dsn details" not in str(error.value.detail)


def test_postgres_document_metadata_is_authorized_without_loading_chat_history(monkeypatch):
    from contextlib import contextmanager
    from datetime import datetime, timezone
    from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore

    owner_id, chat_id, document_id, version_id = uuid4(), uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    store = PostgresRuntimeStore("postgresql://unused", owner_id)
    queries = []

    @contextmanager
    def transaction():
        yield store

    def execute(sql, params=()):
        queries.append(" ".join(sql.split()))
        assert params == (chat_id, owner_id, document_id)
        return [{
            "document_id": document_id, "library_project_id": None, "version_id": version_id,
            "file_name": "report.pdf", "storage_key": "private/key", "content_type": "application/pdf",
            "source_format": "pdf", "file_hash": "hash", "byte_size": 4096, "version_status": "ready",
            "page_count": 2, "extraction_status": "completed", "extraction_error": None,
            "evidence_count": 0, "extraction_job_live": False, "created_at": now,
        }]

    monkeypatch.setattr(store, "transaction", transaction)
    monkeypatch.setattr(store, "_execute", execute)

    document = store.load_document_metadata(chat_id, document_id)

    assert document["storage_name"] == "private/key"
    assert document["extraction_status"] == "ready"
    assert len(queries) == 1
    assert "c.owner_id=%s" in queries[0]
    assert "d.deleted_at IS NULL" in queries[0]
    assert "FROM messages" not in queries[0]


def test_postgres_reading_artifact_is_written_once_to_its_final_version_key(monkeypatch, tmp_path):
    from report_qa.api import main

    version_id = str(uuid4())
    run_id = str(uuid4())
    events = []
    monkeypatch.setattr(main, "EXTRACTION_ROOT", tmp_path)
    monkeypatch.setattr(main, "build_native_representation", lambda *_args: {
        "schema_version": 1,
        "document_version_id": version_id,
        "source_format": "markdown",
        "representation": {"id": str(uuid4()), "kind": "indexed_native", "parser_name": "md", "parser_version": "v1"},
        "source_regions": [], "outline": [], "manifest": {},
        "evidence_batch": {"extraction_run_id": run_id, "evidences": [], "warnings": []},
    })
    monkeypatch.setattr(main, "validate_document_representation", lambda _value: None)
    monkeypatch.setattr(main, "persist_extraction_cache", lambda name, _path: events.append(("r2", name)))
    monkeypatch.setattr(main, "extraction_path", lambda name: tmp_path / name)

    result = main.extract_pdf_pages(tmp_path / "source.md", str(uuid4()), version_id, "markdown", artifact_name=f"{version_id}.json")

    assert result["status"] == "ready"
    assert result["extraction_name"] == f"{version_id}.json"
    assert events == [("r2", f"{version_id}.json")]
    assert (tmp_path / f"{version_id}.json").is_file()


def test_api_document_lookup_uses_the_postgres_document_repository(monkeypatch):
    from report_qa.api import main

    chat_id, document_id, owner_id = uuid4(), uuid4(), uuid4()
    expected = {"id": str(document_id), "storage_name": "r2-key", "file_name": "report.pdf"}
    calls = []

    class Store:
        def load_document_metadata(self, chat, document):
            calls.append((chat, document))
            return expected

    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "_runtime_for_owner", lambda _owner: Store())
    monkeypatch.setattr(main, "get_session", lambda *_args: (_ for _ in ()).throw(AssertionError("full session hydration")))

    assert main.get_document(str(chat_id), str(document_id), owner_id) is expected
    assert calls == [(chat_id, document_id)]


def test_session_hydration_batches_evidence_charts_and_answer_revisions(monkeypatch):
    from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore

    owner_id, chat_id = uuid4(), uuid4()
    documents = [(uuid4(), uuid4()), (uuid4(), uuid4())]
    revisions = [uuid4(), uuid4()]
    user_ids = [uuid4(), uuid4()]
    now = datetime.now(timezone.utc)
    calls = []
    store = PostgresRuntimeStore("postgresql://unused", owner_id)

    @contextmanager
    def transaction():
        yield store

    monkeypatch.setattr(store, "transaction", transaction)

    def execute(sql, params=()):
        normalized = " ".join(sql.split())
        calls.append(normalized)
        if normalized.startswith("SELECT id,project_id,title,created_at,updated_at,data_revision FROM chats"):
            return [{"id": chat_id, "project_id": None, "title": "Audit", "created_at": now, "updated_at": now, "data_revision": 0}]
        if normalized.startswith("SELECT DISTINCT ON (d.id)"):
            return [
                {"document_id": document_id, "version_id": version_id, "file_name": f"{index}.pdf", "storage_key": f"{index}.pdf", "content_type": "application/pdf", "source_format": "pdf", "file_hash": "hash", "byte_size": 100, "version_status": "ready", "page_count": 1, "extraction_status": "completed", "extraction_error": None, "evidence_count": 0, "extraction_job_live": False, "created_at": now}
                for index, (document_id, version_id) in enumerate(documents)
            ]
        if normalized.startswith("SELECT dv.document_id, ce.id AS chat_evidence_id"):
            return []
        if normalized.startswith("SELECT er.document_version_id") or normalized.startswith("SELECT document_version_id, chart_record"):
            return []
        if normalized.startswith("SELECT id,role,content,reply_to_message_id,sequence_no,status"):
            return [
                {"id": user_ids[0], "role": "user", "content": "Q1?", "reply_to_message_id": None, "sequence_no": 1, "status": "completed", "needs_update": False, "created_at": now, "updated_at": now, "current_answer_revision_id": None},
                {"id": uuid4(), "role": "assistant", "content": "100", "reply_to_message_id": user_ids[0], "sequence_no": 2, "status": "completed", "needs_update": False, "created_at": now, "updated_at": now, "current_answer_revision_id": revisions[0]},
                {"id": user_ids[1], "role": "user", "content": "Q2?", "reply_to_message_id": None, "sequence_no": 3, "status": "completed", "needs_update": False, "created_at": now, "updated_at": now, "current_answer_revision_id": None},
                {"id": uuid4(), "role": "assistant", "content": "200", "reply_to_message_id": user_ids[1], "sequence_no": 4, "status": "completed", "needs_update": False, "created_at": now, "updated_at": now, "current_answer_revision_id": revisions[1]},
            ]
        if normalized.startswith("SELECT id,revision_no,answer_status"):
            assert params[0] == revisions
            assert "ANY(%s::uuid[])" in normalized
            return [
                {"id": revision_id, "revision_no": 1, "answer_status": "completed", "question_context": {"document_id": str(documents[index][0])}, "operation": "lookup", "result": {}, "answer_text": "ok", "assessment": {}, "input_data_revision": 0, "created_at": now}
                for index, revision_id in enumerate(revisions)
            ]
        if normalized.startswith("SELECT route,key,request_hash,response FROM request_keys"):
            return []
        raise AssertionError(f"unexpected query: {normalized}")

    monkeypatch.setattr(store, "_execute", execute)
    session = store.load_session(chat_id)

    assert len(session["documents"]) == 2
    assert len(session["messages"]) == 4
    assert sum("FROM chat_evidences ce" in query for query in calls) == 1
    assert sum(query.startswith("SELECT er.document_version_id") for query in calls) == 1
    assert sum(query.startswith("SELECT document_version_id, chart_record") for query in calls) == 1
    assert sum(query.startswith("SELECT id,revision_no,answer_status") for query in calls) == 1
