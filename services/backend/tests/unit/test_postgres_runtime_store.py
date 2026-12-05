import json
from uuid import uuid4

from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore


def test_catalog_owner_match_accepts_json_string_and_uuid_forms():
    owner = uuid4()

    assert PostgresRuntimeStore._owner_matches(str(owner), owner)
    assert PostgresRuntimeStore._owner_matches(owner, str(owner))
    assert not PostgresRuntimeStore._owner_matches(str(uuid4()), owner)


def test_native_region_uses_sql_null_for_absent_pdf_coordinates(monkeypatch):
    """JSON null is a value and violates the existing bbox array constraint."""
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    run, version, representation, region = uuid4(), uuid4(), uuid4(), uuid4()
    execute = _Recorder([("SELECT extraction_run_id FROM source_regions", [{"extraction_run_id": run}])])
    monkeypatch.setattr(store, "_execute", execute)
    store._persist_source_region_bindings(version, run, representation, {"source_format": "docx"}, {
        "source_regions": [{"id": str(region), "kind": "paragraph", "text": "Doanh thu", "item_ref": "#/texts/1",
                            "origins": [{"type": "docx_block", "paragraph_index": 1}], "selector": {"type": "whole_item"}}],
    })
    _, params = execute.statements("INSERT INTO source_regions")[0]
    assert params[3] is None
    assert params[4] is None


def test_active_representation_metadata_keeps_real_artifact_pointer():
    version, representation = uuid4(), uuid4()
    metadata = PostgresRuntimeStore._reading_metadata({
        "version_id": version, "representation_id": representation,
        "artifact_storage_key": "extractions/immutable-run-name.json", "artifact_sha256": "a" * 64,
    })
    assert metadata == {"extraction_name": "immutable-run-name.json", "representation_id": str(representation), "extraction_sha256": "a" * 64}


class _Recorder:
    """Record SQL; answer the few reads the code under test needs."""

    def __init__(self, answers=()):
        self.calls, self.answers = [], list(answers)

    def __call__(self, sql, params=()):
        sql = " ".join(sql.split())
        self.calls.append((sql, params))
        return next((rows for start, rows in self.answers if sql.startswith(start)), [])

    def statements(self, start):
        return [(sql, params) for sql, params in self.calls if sql.startswith(start)]


def test_two_numbers_in_one_text_span_keep_their_own_region(monkeypatch):
    """The region names one evidence_key; a shared region mixed the two values up."""
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    execute = _Recorder([("SELECT extraction_run_id FROM source_regions", [{"extraction_run_id": "run"}])])
    monkeypatch.setattr(store, "_execute", execute)
    evidences = [
        {"evidence_key": key, "source_region_key": "page-1-span-0", "source_type": "text", "page_number": 1, "bbox": [0, 0, 1, 1], "raw_text": value, "numeric_value": value, "data_status": "valid", "extraction_method": "text"}
        for key, value in (("q1", "100"), ("q2", "250"))
    ]
    store._complete_extraction(uuid4(), uuid4(), uuid4(), {"page_count": 1}, {"evidence_batch": {"evidences": evidences}})
    regions = execute.statements("INSERT INTO source_regions")
    regions_by_id = {}
    for _, params in regions:
        regions_by_id.setdefault(params[0], params)
    assert [params[2] for params in regions_by_id.values()] == ["q1", "q2"]
    assert all(params[2] == regions_by_id[params[0]][2] for _, params in regions)
    assert [params[2] for _, params in execute.statements("INSERT INTO extracted_evidences")] == [params[0] for params in regions_by_id.values()]


def test_paragraph_text_stays_in_object_artifact_and_postgres_keeps_locator_only(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    execute = _Recorder([("SELECT extraction_run_id FROM source_regions", [{"extraction_run_id": "run"}])])
    monkeypatch.setattr(store, "_execute", execute)
    locator = {"paragraph_key": "para-1-0-0", "start": 18, "end": 21}
    artifact = {
        "paragraphs": [{"paragraph_key": "para-1-0-0", "page_number": 1, "bbox": [0.1, 0.1, 0.9, 0.2], "text": "Mục tiêu năm là 220 tỷ đồng.", "label": "text"}],
        "evidence_batch": {"evidences": [{"evidence_key": "ev-1", "source_region_key": "ev-1-region", "source_type": "text", "page_number": 1, "bbox": [0.4, 0.1, 0.45, 0.2], "raw_text": "220", "numeric_value": "220", "data_status": "valid", "extraction_method": "text", "paragraph_locator": locator}]},
    }
    store._complete_extraction(uuid4(), uuid4(), uuid4(), {"page_count": 1}, artifact)
    regions = execute.statements("INSERT INTO source_regions")
    regions_by_key = {}
    for _, params in regions:
        regions_by_key.setdefault(params[2], params)
    paragraph = regions_by_key["para-1-0-0"]
    evidence = regions_by_key["ev-1"]
    assert paragraph[5] == "paragraph"
    assert "extracted_text" not in regions[0][0]
    assert json.loads(evidence[6])["paragraph_locator"] == locator
    assert all(params[2] in {"para-1-0-0", "ev-1"} for _, params in regions)


def test_resolved_workbook_source_uses_typed_value_metadata_without_source_text_column(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    source_id, version_id, chat_id = uuid4(), uuid4(), uuid4()
    execute = _Recorder([("SELECT sr.id,sr.region_type,sr.meta", [{
        "id": source_id, "region_type": "table_cell",
        "meta": {"source_format": "xlsx", "display_value": "0", "value": "0", "value_status": "valid"},
        "representation_id": uuid4(), "item_ref": "#/sheets/Q1/cells/A1",
        "selector": {"type": "table_cell", "row": 1, "column": 1},
        "origins": [{"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}],
        "document_version_id": version_id,
    }])])
    monkeypatch.setattr(store, "_execute", execute)

    result = store.resolve_source_region(chat_id=chat_id, document_version_id=version_id, source_region_id=source_id)

    assert result["text"] == "0"
    assert "extracted_text" not in execute.calls[0][0]


def test_saving_an_old_snapshot_cannot_rename_or_restore_a_chat_or_document(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    execute = _Recorder()
    monkeypatch.setattr(store, "_execute", execute)
    session = {"id": str(uuid4()), "project_id": str(uuid4()), "title": "old", "messages": [], "documents": [{"id": str(uuid4()), "file_name": "old.pdf", "extraction_status": "queued"}]}
    store._sync_session(session, extraction_loader=None)
    for table in ("chats", "documents", "document_versions"):
        update = execute.statements(f"INSERT INTO {table} ")[0][0].split("DO UPDATE SET")[1]
        assert not any(column in update for column in ("deleted_at", "title=", "file_name="))


def test_stale_pending_snapshot_cannot_reset_completed_message(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    calls = []
    def execute(sql, params=()):
        calls.append((sql, params))
        return [{"id": params[0], "status": "completed", "current_answer_revision_id": uuid4()}]
    monkeypatch.setattr(store, "_execute", execute)
    store._sync_messages(uuid4(), [
        {"id": str(uuid4()), "role": "user", "body": "question"},
        {"id": str(uuid4()), "role": "assistant", "status": "processing", "mode": "answer_question_job"},
    ])
    assert not any(sql.startswith("UPDATE") for sql, _ in calls)


def test_failed_job_mode_is_persisted_as_failed_not_processing(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    calls = []
    revision_id = uuid4()
    def execute(sql, params=()):
        calls.append((sql, params))
        if sql.startswith("SELECT id,status"):
            return [{"id": params[0], "status": "processing", "current_answer_revision_id": revision_id}]
        if sql.startswith(("SELECT 1", "SELECT COALESCE")):
            return [{"value": 1}]
        return []
    monkeypatch.setattr(store, "_execute", execute)
    store._sync_messages(uuid4(), [
        {"id": str(uuid4()), "role": "user", "body": "question"},
        {"id": str(uuid4()), "role": "assistant", "status": "failed", "mode": "answer_question_job", "answer_revisions": [{"id": str(revision_id)}]},
    ])
    writes = [params for sql, params in calls if sql.startswith("UPDATE messages SET content")]
    assert writes[0][1] == "failed"
    # answer_revisions rows are immutable: the failure is a new revision.
    assert not any(sql.lstrip().startswith("UPDATE answer_revisions") for sql, _ in calls)


def test_saving_a_failed_answer_again_does_not_add_another_revision(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    revision_id, failed_id = uuid4(), uuid4()
    execute = _Recorder([
        ("SELECT id,status", [{"id": uuid4(), "status": "failed", "current_answer_revision_id": failed_id}]),
        ("SELECT 1 FROM answer_revisions", [{"value": 1}]),
        ("SELECT answer_status", [{"answer_status": "processing_error"}]),
    ])
    monkeypatch.setattr(store, "_execute", execute)
    store._sync_messages(uuid4(), [
        {"id": str(uuid4()), "role": "user", "body": "question"},
        {"id": str(uuid4()), "role": "assistant", "status": "failed", "mode": "answer_question_job", "answer_revisions": [{"id": str(revision_id)}]},
    ])
    assert not execute.statements("INSERT INTO answer_revisions")
    assert execute.statements("UPDATE messages SET content")[0][1][3] == failed_id


def test_chart_run_is_completed_only_after_its_values_are_inserted(monkeypatch):
    """Payload rows of a completed run are immutable, and points of one chart share a source region."""
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    version, run, chat = uuid4(), uuid4(), uuid4()
    calls = []

    def execute(sql, params=()):
        calls.append((" ".join(sql.split()), params))
        if "FOR UPDATE" in sql:
            return [{"id": version}]
        if "MAX(run_no)" in sql:
            return [{"value": 2}]
        if sql.startswith("SELECT id FROM chat_sources"):
            return [{"id": uuid4()}]
        return []

    class NoTransaction:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(store, "_execute", execute)
    monkeypatch.setattr(store, "transaction", NoTransaction)
    monkeypatch.setattr(store, "initialize_chat_evidence", lambda *args: {"a": uuid4()})
    evidences = [
        {"evidence_key": key, "source_region_key": "page-1-picture-0", "page_number": 1, "bbox": [0, 0, 1, 1], "raw_text": "1", "numeric_value": "1", "data_status": "valid", "extraction_method": "axis_estimation", "confidence": 0.8}
        for key in ("a", "b")
    ]
    store.persist_on_demand_chart(
        chat_id=chat, document_version_id=version, question_plan_id="q", chart_record={"chart_region_key": "page-1-picture-0"},
        evidence_batch={"schema_version": 2, "document_version_id": str(version), "extraction_run_id": str(run), "scope": "on_demand_chart", "trigger": {"question_plan_id": "q", "chart_region_keys": ["page-1-picture-0"]}, "evidences": evidences},
    )
    statements = [sql for sql, _ in calls]
    completed = next(i for i, sql in enumerate(statements) if sql.startswith("UPDATE extraction_runs SET status='completed'"))
    assert max(i for i, sql in enumerate(statements) if sql.startswith(("INSERT INTO source_regions", "INSERT INTO extracted_evidences"))) < completed
    assert [params[2] for sql, params in calls if sql.startswith("INSERT INTO source_regions")] == ["a", "b"]


def test_a_chart_point_already_in_the_chat_is_reused_not_stored_twice(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    version, kept = uuid4(), uuid4()

    class NoTransaction:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    execute = _Recorder([
        ("SELECT dv.id", [{"id": version}]),
        ("SELECT COALESCE(MAX(run_no)", [{"value": 3}]),
        ("SELECT sr.meta", [{"evidence_key": "a", "current_revision_id": kept}]),
        ("SELECT id FROM chat_sources", [{"id": uuid4()}]),
    ])
    monkeypatch.setattr(store, "_execute", execute)
    monkeypatch.setattr(store, "transaction", NoTransaction)
    fresh = uuid4()
    monkeypatch.setattr(store, "initialize_chat_evidence", lambda *args: {"b": fresh})
    evidences = [
        {"evidence_key": key, "source_region_key": "r", "page_number": 1, "bbox": [0, 0, 1, 1], "raw_text": "1", "numeric_value": "1", "data_status": "valid", "extraction_method": "axis_estimation", "confidence": 0.8}
        for key in ("a", "b")
    ]
    revisions = store.persist_on_demand_chart(
        chat_id=uuid4(), document_version_id=version, question_plan_id="q2",
        evidence_batch={"schema_version": 2, "document_version_id": str(version), "extraction_run_id": str(uuid4()), "scope": "on_demand_chart", "trigger": {"question_plan_id": "q2", "chart_region_keys": ["r"]}, "evidences": evidences},
    )
    assert [params[2] for _, params in execute.statements("INSERT INTO source_regions")] == ["b"]
    assert revisions == {"a": kept, "b": fresh}
