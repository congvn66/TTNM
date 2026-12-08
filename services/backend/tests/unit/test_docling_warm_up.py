import threading
import time

from report_qa.application import docling_extraction
from report_qa.worker.runner import _reads_pdfs


class _Converter:
    def __init__(self, fail=False):
        self.fail, self.formats = fail, []

    def initialize_pipeline(self, fmt):
        if self.fail:
            raise FileNotFoundError("models missing")
        self.formats.append(fmt)


def test_warm_up_loads_the_shared_converters_pdf_pipeline(monkeypatch):
    converter = _Converter()
    monkeypatch.setattr(docling_extraction, "_converter", lambda: converter)
    assert docling_extraction.warm_up() is True
    from docling.datamodel.base_models import InputFormat

    assert converter.formats == [InputFormat.PDF]


def test_a_failed_warm_up_never_raises(monkeypatch):
    monkeypatch.setattr(docling_extraction, "_converter", lambda: _Converter(fail=True))
    assert docling_extraction.warm_up() is False


def test_warm_up_runs_only_where_docling_reads_pdfs(monkeypatch):
    started = []
    monkeypatch.setattr(docling_extraction, "warm_up", lambda: started.append(True))
    monkeypatch.setenv("REPORT_QA_WARM_MODELS", "0")
    assert docling_extraction.warm_up_in_background() is None
    monkeypatch.setenv("REPORT_QA_WARM_MODELS", "1")
    monkeypatch.setenv("PDF_EXTRACTION_BACKEND", "legacy")
    assert docling_extraction.warm_up_in_background() is None
    monkeypatch.setenv("PDF_EXTRACTION_BACKEND", "docling")
    docling_extraction.warm_up_in_background().join(timeout=5)
    assert started == [True]


def test_an_upload_during_the_warm_up_waits_for_the_same_converter(monkeypatch):
    """Two first calls at once build one converter, so the models load once."""
    built = []

    def slow_build():
        time.sleep(0.05)
        built.append(object())
        return built[-1]

    cached = docling_extraction.lru_cache(maxsize=1)(slow_build)
    monkeypatch.setattr(docling_extraction, "_build_converter", cached)
    results = []
    threads = [threading.Thread(target=lambda: results.append(docling_extraction._converter())) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(built) == 1 and results[0] is results[1]


def test_only_a_worker_that_reads_pdfs_warms_up():
    assert _reads_pdfs("")
    assert _reads_pdfs("extract_document, answer_question")
    assert not _reads_pdfs("answer_question")


def test_spawned_worker_warms_only_its_reading_lane(monkeypatch):
    from report_qa.worker import runner

    warmed, ran = [], []
    monkeypatch.setattr(runner.signal, "signal", lambda *args: None)
    monkeypatch.setattr(runner, "warm_up_in_background", lambda: warmed.append(True))
    monkeypatch.setattr(runner, "run", lambda **kwargs: ran.append(kwargs))
    runner._run_worker_lane(0.1, "reader", ["extract_document"], None)
    runner._run_worker_lane(0.1, "answer", ["answer_question"], None)
    assert warmed == [True]
    assert [call["worker_id"] for call in ran] == ["reader", "answer"]
