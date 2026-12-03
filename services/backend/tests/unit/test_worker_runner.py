from types import SimpleNamespace


def test_worker_uses_stable_environment_identity(monkeypatch):
    from report_qa.worker import runner

    calls = []

    class FakeQueue:
        def __init__(self, database_url):
            self.database_url = database_url

        def claim(self, *, worker_id):
            calls.append(worker_id)
            return None

    monkeypatch.setattr(runner, "PostgresJobQueue", FakeQueue)
    monkeypatch.setattr(runner, "settings", SimpleNamespace(persistence_backend="postgres", database_url="test"))
    monkeypatch.setenv("SOURCELENS_WORKER_ID", "deployment-worker-a")

    runner.run(once=True)

    assert calls == ["deployment-worker-a"]


def _extraction_setup(monkeypatch, *, result, persistence_error=False):
    from report_qa.api import main
    from uuid import uuid4
    sid, did = str(uuid4()), str(uuid4())
    document = {"id": did, "storage_name": "file.pdf", "extraction_name": "file.json", "extraction_status": "queued"}
    fresh = {"id": sid, "owner_id": str(uuid4()), "documents": [document]}
    loads, writes = [], []
    class Store:
        def load_session(self, identifier):
            loads.append(identifier)
            return fresh
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(main, "_runtime_for_owner", lambda owner: Store())
    monkeypatch.setattr(main, "catalog", {"sessions": {sid: {"documents": []}}})
    monkeypatch.setattr(main, "cache_pdf", lambda key: key)
    monkeypatch.setattr(main, "extract_pdf_pages", lambda *args: result)
    monkeypatch.setattr(main, "read_extraction", lambda key: {"evidence_batch": {"extraction_run_id": "run-1", "evidences": []}})
    monkeypatch.setattr(main, "ensure_document_evidence_state", lambda *args: None)
    def save(*args):
        writes.append(document["extraction_status"])
        if persistence_error and document["extraction_status"] == "ready":
            raise ValueError("invalid evidence")
    monkeypatch.setattr(main, "save_catalog", save)
    return main, sid, did, fresh["owner_id"], loads, writes


def test_extraction_reloads_session_for_second_upload(monkeypatch):
    result = {"status": "ready", "extraction_name": "file.run-1.json", "page_count": 2, "numeric_evidence_count": 3, "error": None}
    main, sid, did, owner, loads, writes = _extraction_setup(monkeypatch, result=result)
    main.complete_document_extraction(sid, did, owner_id=owner)
    assert len(loads) == 1
    assert writes == ["processing", "ready"]


def test_ready_extraction_queues_chart_prefetch_and_marks_it_processing(monkeypatch):
    from report_qa.application.chart_tool import CHART_READER_VERSION

    result = {"status": "ready", "extraction_name": "file.run-1.json", "page_count": 2, "numeric_evidence_count": 3, "error": None}
    main, sid, did, owner, _, _ = _extraction_setup(monkeypatch, result=result)
    region = {"chart_region_key": "page-2-picture-0"}
    monkeypatch.setattr(
        main,
        "_load_extraction_artifact",
        lambda _name: {"evidence_batch": {"extraction_run_id": "run-1", "evidences": []}, "chart_regions": [region]},
    )
    queued, cached = [], []

    class Queue:
        def enqueue(self, **kwargs):
            queued.append(kwargs)
            return {"status": "queued"}

    base_runtime = main._runtime_for_owner

    class Store:
        def __init__(self, owner_id):
            self.base = base_runtime(owner_id)

        def load_session(self, identifier):
            return self.base.load_session(identifier)

        def persist_chart_cache(self, **kwargs):
            cached.append(kwargs)

    monkeypatch.setattr(main, "durable_job_queue", Queue())
    monkeypatch.setattr(main, "_runtime_for_owner", lambda owner_id: Store(owner_id))
    monkeypatch.setenv("CHART_READER_BACKEND", "deplot")

    main.complete_document_extraction(sid, did, owner_id=owner)

    assert queued[0]["kind"] == "prefetch_chart"
    assert queued[0]["payload"]["chart_region_key"] == region["chart_region_key"]
    assert cached[0]["reader_version"] == CHART_READER_VERSION
    assert cached[0]["chart_record"]["status"] == "processing"


def test_ready_extraction_queues_chart_prefetch_for_gemini_backend(monkeypatch):
    from report_qa.application.chart_tool import CHART_READER_VERSION

    result = {"status": "ready", "extraction_name": "file.run-1.json", "page_count": 2, "numeric_evidence_count": 3, "error": None}
    main, sid, did, owner, _, _ = _extraction_setup(monkeypatch, result=result)
    region = {"chart_region_key": "page-2-picture-0"}
    monkeypatch.setattr(
        main,
        "_load_extraction_artifact",
        lambda _name: {"evidence_batch": {"extraction_run_id": "run-1", "evidences": []}, "chart_regions": [region]},
    )
    queued, cached = [], []

    class Queue:
        def enqueue(self, **kwargs):
            queued.append(kwargs)
            return {"status": "queued"}

    base_runtime = main._runtime_for_owner

    class Store:
        def __init__(self, owner_id):
            self.base = base_runtime(owner_id)

        def load_session(self, identifier):
            return self.base.load_session(identifier)

        def persist_chart_cache(self, **kwargs):
            cached.append(kwargs)

    monkeypatch.setattr(main, "durable_job_queue", Queue())
    monkeypatch.setattr(main, "_runtime_for_owner", lambda owner_id: Store(owner_id))
    monkeypatch.setenv("CHART_READER_BACKEND", "gemini")

    main.complete_document_extraction(sid, did, owner_id=owner)

    assert queued[0]["kind"] == "prefetch_chart"
    assert cached[0]["reader_version"] == CHART_READER_VERSION
    assert cached[0]["chart_record"]["status"] == "processing"
    assert cached[0]["chart_record"]["reader_backend"] == "gemini"


def test_failed_extraction_is_not_acknowledged_as_success(monkeypatch):
    import pytest
    result = {"status": "failed", "page_count": None, "numeric_evidence_count": 0, "error": "MODEL_FAILED"}
    main, sid, did, owner, _, writes = _extraction_setup(monkeypatch, result=result)
    with pytest.raises(RuntimeError, match="EXTRACTION_FAILED"):
        main.complete_document_extraction(sid, did, owner_id=owner)
    assert writes == ["processing", "failed"]


def test_publish_error_leaves_visible_failed_state(monkeypatch):
    import pytest
    result = {"status": "ready", "extraction_name": "file.run-1.json", "page_count": 2, "numeric_evidence_count": 3, "error": None}
    main, sid, did, owner, _, writes = _extraction_setup(monkeypatch, result=result, persistence_error=True)
    with pytest.raises(ValueError, match="invalid evidence"):
        main.complete_document_extraction(sid, did, owner_id=owner)
    assert writes == ["processing", "ready", "failed"]



def test_answer_job_marks_its_request_as_the_worker(monkeypatch):
    from report_qa.worker import runner

    session = {"messages": [{"id": "placeholder", "status": "processing"}]}
    seen = []

    def ask(session_id, payload, request, response):
        seen.append(getattr(request.state, "worker_job", False))
        return {"user_message": {"id": "u"}, "assistant_message": {"id": "a", "body": "ok"}}

    monkeypatch.setattr(runner, "get_session", lambda *args: session)
    monkeypatch.setattr(runner, "ask_session_document", ask)
    monkeypatch.setattr(runner, "save_session", lambda *args: None)

    runner.complete_answer_job({"session_id": "s", "assistant_message_id": "placeholder", "owner_id": "o", "document_id": "d", "question": "q"})

    assert seen == [True]


class _LostLease:
    def __init__(self, status):
        self._status = status

    def heartbeat(self, **_kwargs):
        return False

    def status(self, _job_id):
        return self._status


def test_a_worker_whose_running_job_is_cancelled_exits_to_stop_the_work(monkeypatch) -> None:
    import threading
    from uuid import uuid4

    from report_qa.worker import runner as worker_runner

    exits = []
    monkeypatch.setattr(worker_runner, "HEARTBEAT_SECONDS", 0)
    monkeypatch.setattr(worker_runner.os, "_exit", lambda code: exits.append(code) or (_ for _ in ()).throw(SystemExit(code)))
    try:
        worker_runner._heartbeat_loop(_LostLease("cancelled"), uuid4(), uuid4(), threading.Event())
    except SystemExit:
        pass
    assert exits == [worker_runner.CANCELLED_EXIT_CODE]

    exits.clear()
    lost = threading.Event()
    worker_runner._heartbeat_loop(_LostLease("running"), uuid4(), uuid4(), threading.Event(), lost)
    assert exits == []
    assert lost.is_set()


def test_read_ahead_takes_captioned_charts_first_up_to_the_limit(monkeypatch):
    from report_qa.api.main import chart_prefetch_regions

    regions = [
        {"chart_region_key": "page-1-picture-0", "page_number": 1, "text": ""},
        {"chart_region_key": "page-3-picture-2", "page_number": 3, "text": "Biểu đồ 2: Lợi nhuận"},
        {"chart_region_key": "page-2-picture-1", "page_number": 2, "text": "Hình 1. Doanh thu"},
        {"chart_region_key": "", "page_number": 1, "text": "Hình 9"},
    ]
    monkeypatch.setenv("CHART_PREFETCH_MAX_PER_FILE", "2")
    assert [r["chart_region_key"] for r in chart_prefetch_regions(regions)] == ["page-2-picture-1", "page-3-picture-2"]
    monkeypatch.setenv("CHART_PREFETCH_MAX_PER_FILE", "0")
    assert chart_prefetch_regions(regions) == []
    monkeypatch.delenv("CHART_PREFETCH_MAX_PER_FILE")
    many = [{"chart_region_key": f"page-1-picture-{i}", "page_number": 1, "text": ""} for i in range(19)]
    assert len(chart_prefetch_regions(many)) == 6


def test_read_ahead_switched_off_queues_nothing(monkeypatch):
    result = {"status": "ready", "extraction_name": "file.run-1.json", "page_count": 2, "numeric_evidence_count": 3, "error": None}
    main, sid, did, owner, _, _ = _extraction_setup(monkeypatch, result=result)
    monkeypatch.setattr(
        main,
        "_load_extraction_artifact",
        lambda _name: {"evidence_batch": {"extraction_run_id": "run-1", "evidences": []}, "chart_regions": [{"chart_region_key": "page-2-picture-0"}]},
    )
    queued = []

    class Queue:
        def enqueue(self, **kwargs):
            queued.append(kwargs)
            return {"status": "queued"}

    monkeypatch.setattr(main, "durable_job_queue", Queue())
    monkeypatch.setenv("CHART_READER_BACKEND", "gemini")
    monkeypatch.setenv("CHART_PREFETCH_MAX_PER_FILE", "0")

    main.complete_document_extraction(sid, did, owner_id=owner)

    assert queued == []


def test_answers_only_worker_leaves_cleanup_to_the_reading_worker():
    from report_qa.worker.runner import _does_housekeeping

    assert _does_housekeeping(None)
    assert _does_housekeeping(["extract_document", "prefetch_chart"])
    assert not _does_housekeeping(["answer_question"])
