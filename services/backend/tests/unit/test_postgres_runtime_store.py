import json
from contextlib import nullcontext
from uuid import UUID, uuid4

from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore
from report_qa.infrastructure.postgres.revision_store import citation_references, strip_source_citation_payload


def test_catalog_owner_match_accepts_json_string_and_uuid_forms():
    owner = uuid4()

    assert PostgresRuntimeStore._owner_matches(str(owner), owner)
    assert PostgresRuntimeStore._owner_matches(owner, str(owner))
    assert not PostgresRuntimeStore._owner_matches(str(uuid4()), owner)


def test_persisted_citation_keeps_locator_and_drops_duplicated_source_payload():
    citation = {
        "source_region_id": str(uuid4()), "document_version_id": str(uuid4()),
        "source_format": "xlsx", "item_ref": "#/sheets/Q1/cells/A1",
        "origins": [{"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}],
        "quote": "source excerpt", "text": "source excerpt", "value": "source excerpt",
        "formula": "=A1", "cached_value": "3",
    }
    persisted = citation_references([citation])[0]
    assert persisted["source_region_id"] == citation["source_region_id"]
    assert persisted["origins"] == citation["origins"]
    assert not ({"quote", "text", "value", "formula", "cached_value"} & persisted.keys())


def test_legacy_pdf_citation_without_region_id_keeps_page_bbox_but_drops_quote():
    citation = {"kind": "text", "page": 4, "bbox": [0.1, 0.2, 0.3, 0.4], "quote": "copied paragraph", "match": "exact"}

    persisted = citation_references([citation])[0]

    assert persisted == {"kind": "text", "page": 4, "bbox": [0.1, 0.2, 0.3, 0.4], "match": "exact"}


def test_source_payload_is_removed_recursively_only_inside_citations():
    value = {
        "claims": [
            {
                "text": "Answer prose remains in PostgreSQL",
                "citations": [{
                    "source_region_id": "region-1",
                    "locator": {"page": 2},
                    "quote": "source excerpt",
                    "source": {"text": "nested excerpt", "bbox": [1, 2, 3, 4]},
                }],
            }
        ]
    }

    persisted = strip_source_citation_payload(value)

    assert persisted["claims"][0]["text"] == "Answer prose remains in PostgreSQL"
    assert persisted["claims"][0]["citations"][0] == {
        "source_region_id": "region-1",
        "locator": {"page": 2},
        "source": {"bbox": [1, 2, 3, 4]},
    }


def test_nested_legacy_page_citation_is_sanitized_without_source_region_id():
    result = {
        "structured_answer": {
            "claims": [{"text": "Claim stays", "citations": [
                {"page": 3, "bbox": [0, 0, 1, 1], "quote": "source quote"},
            ]}],
        }
    }

    persisted = strip_source_citation_payload(result)

    assert persisted["structured_answer"]["claims"][0]["text"] == "Claim stays"
    assert persisted["structured_answer"]["claims"][0]["citations"] == [{"page": 3, "bbox": [0, 0, 1, 1]}]


def test_idempotency_response_sanitization_keeps_answer_and_citation_locator():
    response = {
        "assistant_message": {
            "body": "Revenue increased in the reported period.",
            "citations": [{"source_region_id": "region-2", "quote": "Revenue increased", "page": 2}],
        }
    }

    persisted = strip_source_citation_payload(response)

    assert persisted["assistant_message"]["body"] == "Revenue increased in the reported period."
    assert persisted["assistant_message"]["citations"] == [{"source_region_id": "region-2", "page": 2}]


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
    row = json.loads(params[0])[0]
    assert row["page_number"] is None and row["bbox"] is None
    assert "jsonb_to_recordset" in execute.statements("INSERT INTO source_regions")[0][0]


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
        self.batch_regions, self.batch_bindings = {}, {}

    def __call__(self, sql, params=()):
        sql = " ".join(sql.split())
        self.calls.append((sql, params))
        if sql.startswith("INSERT INTO source_regions(") and params and isinstance(params[0],str):
            for row in json.loads(params[0]):
                self.batch_regions[row["id"]] = row
        if sql.startswith("SELECT sr.id,sr.extraction_run_id"):
            return [{"id":UUID(row["id"]),"extraction_run_id":UUID(row["extraction_run_id"]),"document_version_id":UUID(row["document_version_id"])}
                    for row in self.batch_regions.values() if UUID(row["id"]) in params[0]]
        if sql.startswith("INSERT INTO source_region_bindings("):
            for row in json.loads(params[0]):
                self.batch_bindings[row["id"]] = row
        if sql.startswith("SELECT source_region_id,representation_id,item_ref"):
            return [{"source_region_id":UUID(row["id"]),"representation_id":UUID(row["representation_id"]),"item_ref":row["item_ref"]}
                    for row in self.batch_bindings.values() if UUID(row["id"]) in params[0]]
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
    region_rows = [row for _,params in regions for row in json.loads(params[0])]
    facts = [row for _,params in execute.statements("INSERT INTO extracted_evidences") for row in json.loads(params[0])]
    assert [row["region_key"] for row in region_rows] == ["q1","q2"]
    assert len({row["id"] for row in region_rows}) == 2
    assert [row["source_region_id"] for row in facts] == [row["id"] for row in region_rows]
    assert [row["raw_value"] for row in facts] == ["100","250"]
    assert all("raw_text" not in sql for sql, _ in execute.statements("INSERT INTO extracted_evidences"))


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
    rows = [row for _,params in regions for row in json.loads(params[0])]
    regions_by_key = {row["region_key"]:row for row in rows}
    assert regions_by_key["para-1-0-0"]["region_type"] == "paragraph"
    assert "extracted_text" not in regions[0][0]
    assert regions_by_key["ev-1"]["meta"]["paragraph_locator"] == locator
    assert set(regions_by_key) == {"para-1-0-0","ev-1"}
    assert artifact["paragraphs"][0]["text"] not in repr(regions)


def test_resolved_workbook_source_returns_locator_without_copying_cell_text(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    source_id, version_id, chat_id = uuid4(), uuid4(), uuid4()
    execute = _Recorder([("SELECT sr.id,sr.region_type,sr.meta", [{
        "id": source_id, "region_type": "table_cell",
        "meta": {"source_format": "xlsx", "value_kind": "number", "value_status": "valid"},
        "representation_id": uuid4(), "item_ref": "#/sheets/Q1/cells/A1",
        "selector": {"type": "table_cell", "row": 1, "column": 1},
        "origins": [{"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}],
        "document_version_id": version_id,
    }])])
    monkeypatch.setattr(store, "_execute", execute)

    result = store.resolve_source_region(chat_id=chat_id, document_version_id=version_id, source_region_id=source_id)

    assert result["text"] == ""
    assert result["origins"][0]["cell"] == "A1"
    assert "extracted_text" not in execute.calls[0][0]


def test_workbook_region_persists_locator_and_not_cell_payload(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    source_id, version_id, representation_id = uuid4(), uuid4(), uuid4()
    execute = _Recorder([
        ("SELECT dv.id FROM document_versions", [{"id": version_id}]),
        ("SELECT id FROM document_representations", [{"id": representation_id}]),
        ("SELECT COALESCE(MAX(run_no)", [{"value": 1}]),
    ])
    monkeypatch.setattr(store, "_execute", execute)
    monkeypatch.setattr(store, "transaction", lambda: nullcontext())
    store.persist_workbook_source_regions(
        chat_id=uuid4(), document_id=uuid4(), document_version_id=version_id,
        source_regions=[{
            "id": str(source_id), "source_format": "xlsx", "item_ref": "#/sheets/Q1/cells/A1",
            "document_version_id": str(version_id), "representation_id": str(representation_id),
            "selector": {"type": "table_cell", "row": 1, "column": 1},
            "origins": [{"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}],
            "value": "SECRET-CELL-CONTENT", "display_value": "SECRET-CELL-CONTENT",
            "raw_value": "SECRET-CELL-CONTENT", "formula": "=A1", "cached_value": "3",
            "value_kind": "text", "value_status": "valid", "number_format": "General",
        }],
    )
    inserts = execute.statements("INSERT INTO source_regions")
    assert inserts
    assert all("SECRET-CELL-CONTENT" not in repr(params) for _, params in inserts)
    meta = json.loads(inserts[0][1][-1])
    assert "item_ref" in meta and "value" not in meta and "raw_value" not in meta


def test_initial_text_revision_keeps_source_reference_without_copying_source_text(monkeypatch):
    from report_qa.infrastructure.postgres.revision_store import PostgresRevisionStore

    store = PostgresRevisionStore("postgresql://unused")
    owner_id, chat_id, source_id, evidence_id = uuid4(), uuid4(), uuid4(), uuid4()
    current = uuid4()
    execute = _Recorder([("SELECT sr.meta->>'evidence_key'",[{"evidence_key":"text-1","current_revision_id":current}])])
    monkeypatch.setattr(store,"_execute",execute)
    assert store.initialize_chat_evidence(owner_id,chat_id,source_id) == {"text-1":current}
    assert all("ee.raw_text" not in sql for sql,_ in execute.calls)
    sql,values = execute.statements("INSERT INTO evidence_revisions")[0]
    assert "text_value" in sql and "NULL" in sql
    assert "c.owner_id=%s" in sql and "d.owner_id=c.owner_id" in sql
    assert owner_id in values



def test_saving_an_old_snapshot_cannot_rename_or_restore_a_chat_or_document(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    monkeypatch.setattr("report_qa.infrastructure.postgres.runtime_store.lock_owner", lambda connection, owner: True)
    monkeypatch.setattr("report_qa.infrastructure.postgres.runtime_store.enforce_new_document_quota", lambda *args: None)
    execute = _Recorder([("SELECT id FROM projects", [{"id": uuid4()}])])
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
        chat_id=chat, document_version_id=version, question_plan_id="q",
        evidence_batch={"schema_version": 2, "document_version_id": str(version), "extraction_run_id": str(run), "scope": "on_demand_chart", "trigger": {"question_plan_id": "q", "chart_region_keys": ["page-1-picture-0"]}, "evidences": evidences},
    )
    statements = [sql for sql, _ in calls]
    completed = next(i for i, sql in enumerate(statements) if sql.startswith("UPDATE extraction_runs SET status='completed'"))
    assert max(i for i, sql in enumerate(statements) if sql.startswith(("INSERT INTO source_regions", "INSERT INTO extracted_evidences"))) < completed
    assert [params[2] for sql, params in calls if sql.startswith("INSERT INTO source_regions")] == ["a", "b"]
    run_insert = next(params for sql, params in calls if sql.startswith("INSERT INTO extraction_runs"))
    assert json.loads(run_insert[-1]) == {"scope": "on_demand_chart", "question_plan_id": "q"}


def test_chart_cache_persists_one_canonical_record_without_derived_columns(monkeypatch):
    store = PostgresRuntimeStore("postgresql://unused", uuid4())
    execute = _Recorder([("SELECT 1", [{"?column?": 1}])])
    monkeypatch.setattr(store, "_execute", execute)
    monkeypatch.setattr(store, "transaction", lambda: nullcontext())

    store.persist_chart_cache(
        chat_id=uuid4(), document_version_id=uuid4(), chart_region_key="chart-1",
        reader_version=2, chart_record={"raw_output": "Q1 | 10", "status": "completed"},
    )

    insert = execute.statements("INSERT INTO chart_read_cache")[0]
    assert "raw_output" not in insert[0]
    assert "parsed_table" not in insert[0]
    assert json.loads(insert[1][-2]) == {"raw_output": "Q1 | 10", "status": "completed"}
    assert len(insert[1]) == 9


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


def test_sync_document_keeps_the_published_run_key_and_never_renames_cache(
    monkeypatch, tmp_path
):
    store = PostgresRuntimeStore(
        "postgresql://unused", uuid4(), extraction_root=tmp_path
    )
    document, version, chat = uuid4(), uuid4(), uuid4()
    source_name = f"{document}.{uuid4()}.json"
    source = tmp_path / source_name
    target = tmp_path / f"{version}.json"
    source.write_bytes(b"published immutable reading")
    target.write_bytes(b"another legacy attempt")
    record = {
        "id": str(document),
        "version_id": str(version),
        "file_name": "report.pdf",
        "extraction_name": source_name,
        "extraction_status": "ready",
        "page_count": 1,
        "byte_size": 1,
        "sha256": "a" * 64,
    }
    execute = _Recorder()
    monkeypatch.setattr(store, "_execute", execute)
    store._sync_document(chat, record)
    assert record["extraction_name"] == source_name
    assert (
        source.read_bytes() == b"published immutable reading"
        and target.read_bytes() == b"another legacy attempt"
    )
