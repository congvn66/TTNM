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
    monkeypatch.setattr(main, "extract_pdf_pages", lambda *args, **kwargs: result)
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


def test_ready_extraction_does_not_read_all_charts_in_background(monkeypatch):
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

    assert queued == []
    assert cached == []


def test_ready_extraction_does_not_call_gemini_for_unused_charts(monkeypatch):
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

    assert queued == []
    assert cached == []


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


def test_default_worker_lanes_are_isolated_processes(monkeypatch):
    from report_qa.worker import runner

    started = []

    class FakeProcess:
        def __init__(self, *, target, args, name, daemon):
            self.target, self.args, self.name, self.daemon = target, args, name, daemon
            self.pid = len(started) + 100
            self.exitcode = None

        def start(self):
            started.append(self)

        def join(self, timeout=None):
            pass

        def is_alive(self):
            return False

        def terminate(self):
            pass

    class FakeContext:
        Event = staticmethod(lambda: type("Event", (), {"set": lambda self: None})())
        Process = FakeProcess

    monkeypatch.setattr(runner.multiprocessing, "get_context", lambda _method: FakeContext())
    monkeypatch.setattr(runner, "STOP", True)

    runner._supervise_worker_lanes(0.1)

    assert len(started) == 2
    assert started[0].name.endswith("-answers")
    assert started[0].args[2] == ["answer_question"]
    assert started[1].name.endswith("-background")
    assert set(started[1].args[2]) == {"extract_document", "validate_uploaded_object", "prefetch_chart"}
    assert all(process.daemon is False for process in started)


def test_worker_refuses_to_advertise_unimplemented_job_kinds(monkeypatch):
    import pytest

    from report_qa.worker import runner

    monkeypatch.setattr(runner, "settings", SimpleNamespace(persistence_backend="postgres", database_url="test"))
    monkeypatch.setattr(runner, "PostgresJobQueue", lambda _url: object())

    with pytest.raises(ValueError, match="unsupported worker job kinds: purge_resource"):
        runner.run(once=True, kinds_override=["purge_resource"])


def test_base_extraction_never_queues_chart_reads(monkeypatch):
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
    monkeypatch.setenv("CHART_PREFETCH_MAX_PER_FILE", "6")

    main.complete_document_extraction(sid, did, owner_id=owner)

    assert queued == []


def test_answers_only_worker_leaves_cleanup_to_the_reading_worker():
    from report_qa.worker.runner import _does_housekeeping

    assert _does_housekeeping(None)
    assert _does_housekeeping(["extract_document", "prefetch_chart"])
    assert not _does_housekeeping(["answer_question"])



def test_cancelled_answer_cannot_publish_a_late_failure(monkeypatch):
    import pytest
    from fastapi import HTTPException
    from report_qa.worker import runner
    placeholder = {"id":"assistant","status":"processing"}
    session = {"id":"chat","messages":[placeholder]}
    monkeypatch.setattr(runner,"get_session",lambda *args: session)
    def provider_failure(*args):
        raise HTTPException(502,detail={"code":"AI_PROVIDER_UNAVAILABLE"})
    monkeypatch.setattr(runner,"ask_session_document",provider_failure)
    writes = []
    monkeypatch.setattr(runner,"save_session",lambda *args: writes.append(args))
    with pytest.raises(runner.StaleJobError):
        runner.complete_answer_job(
            {
                "session_id": "chat",
                "assistant_message_id": "assistant",
                "document_id": "document",
                "owner_id": "owner",
            },
            publish_guard=lambda: False,
        )
    assert writes == [] and placeholder["status"] == "processing"


def test_replayed_completed_reading_does_not_reparse_or_overwrite_artifact(monkeypatch):
    from uuid import uuid4
    from report_qa.api import main

    sid, did, owner = [str(uuid4()) for _ in range(3)]
    document = {
        "id": did,
        "extraction_status": "ready",
        "extraction_sha256": "a" * 64,
        "representation_id": str(uuid4()),
    }
    session = {"id": sid, "owner_id": owner, "documents": [document]}
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(
        main,
        "_runtime_for_owner",
        lambda _: SimpleNamespace(load_session=lambda _: session),
    )
    monkeypatch.setattr(main, "catalog", {"sessions": {}})
    monkeypatch.setattr(
        main,
        "extract_pdf_pages",
        lambda *_a, **_kw: __import__("pytest").fail("must not reparse"),
    )
    main.complete_document_extraction(
        sid, did, owner_id=owner, publish_guard=lambda: True
    )


def test_extraction_attempt_uses_run_key_instead_of_mutable_version_alias(monkeypatch):
    result = {
        "status": "ready",
        "extraction_name": "file.run-1.json",
        "page_count": 2,
        "numeric_evidence_count": 3,
        "error": None,
    }
    main, sid, did, owner, _, _ = _extraction_setup(monkeypatch, result=result)
    calls = []
    monkeypatch.setattr(
        main,
        "extract_pdf_pages",
        lambda *args, **kwargs: (calls.append(kwargs) or result),
    )
    main.complete_document_extraction(sid, did, owner_id=owner)
    assert calls == [{}]


def test_extraction_does_not_resurrect_a_session_missing_from_postgres(monkeypatch):
    from uuid import uuid4
    import pytest
    from report_qa.api import main

    sid, did = str(uuid4()), str(uuid4())
    monkeypatch.setattr(main, "postgres_runtime", True)
    monkeypatch.setattr(
        main,
        "_runtime_for_owner",
        lambda _: SimpleNamespace(load_session=lambda _: None),
    )
    monkeypatch.setattr(
        main, "catalog", {"sessions": {sid: {"documents": [{"id": did}]}}}
    )
    with pytest.raises(RuntimeError, match="EXTRACTION_SESSION_NOT_FOUND"):
        main.complete_document_extraction(sid, did)
    assert sid not in main.catalog["sessions"]


def test_heartbeat_ignores_a_response_arriving_after_own_completion(
    monkeypatch, caplog
):
    import threading
    from uuid import uuid4
    from report_qa.worker import runner

    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)
    stop, lost = threading.Event(), threading.Event()

    class Queue:
        def heartbeat(self, **kwargs):
            stop.set()
            return False

        def status(self, job_id):
            raise AssertionError("No status read after intentional completion")

    runner._heartbeat_loop(Queue(), uuid4(), uuid4(), stop, lost)
    assert not lost.is_set() and "lease lost" not in caplog.text


def test_heartbeat_rechecks_completion_after_slow_status_read(monkeypatch, caplog):
    import threading
    from uuid import uuid4
    from report_qa.worker import runner

    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)
    stop, lost = threading.Event(), threading.Event()

    class Queue:
        def heartbeat(self, **kwargs):
            return False

        def status(self, job_id):
            stop.set()
            return "completed"

    runner._heartbeat_loop(Queue(), uuid4(), uuid4(), stop, lost)
    assert not lost.is_set() and "lease lost" not in caplog.text
