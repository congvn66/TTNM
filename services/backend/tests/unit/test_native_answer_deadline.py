import json
import time
from types import SimpleNamespace
from uuid import uuid4
import pytest
from openpyxl import Workbook
from report_qa.api.ai_provider import ProviderError
from report_qa.application import native_answer, document_assistant
from report_qa.application.native_document import build_native_representation


def setup_xlsx(monkeypatch, tmp_path, elapsed):
    path = tmp_path / "report.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Q1"
    sheet.append(["Chỉ tiêu", "Q1/2025", "Q1/2026"])
    sheet.append(["Doanh thu", 100, 120])
    workbook.save(path)
    workbook.close()
    version = str(uuid4())
    artifact = build_native_representation(path, "xlsx", version)
    clock = [0.0]
    timeouts = []
    instances = []
    monkeypatch.setenv("REPORT_QA_ANSWER_TIMEOUT_SECONDS", "60")
    monkeypatch.setattr(
        native_answer, "time", SimpleNamespace(monotonic=lambda: clock[0])
    )
    monkeypatch.setattr(
        document_assistant,
        "time",
        SimpleNamespace(monotonic=lambda: clock[0], perf_counter=time.perf_counter),
    )

    class Client:
        mode = "fixture"
        model = "recorded"

        def complete(self, system, user, timeout=None):
            timeouts.append(timeout)
            if len(timeouts) == 1:
                clock[0] += elapsed
                return json.dumps({"ranges": [{"sheet": "Q1", "range": "A1:C2"}]})
            source = next(s for s in json.loads(user)["sources"] if s["text"] == "120")
            return json.dumps(
                {
                    "sections": [
                        {
                            "heading": "Doanh thu",
                            "claims": [
                                {
                                    "text": "Doanh thu là 120.",
                                    "citations": [
                                        {
                                            "source_region_id": source[
                                                "source_region_id"
                                            ],
                                            "quote": "120",
                                        }
                                    ],
                                }
                            ],
                        }
                    ],
                    "warnings": [],
                }
            )

    client = Client()

    def factory():
        instances.append(client)
        return client

    monkeypatch.setattr(native_answer, "planner_client", factory)
    return path, version, artifact, timeouts, instances


def test_xlsx_selection_and_generation_share_one_client_and_wall_clock_budget(
    monkeypatch, tmp_path
):
    path, version, artifact, timeouts, instances = setup_xlsx(monkeypatch, tmp_path, 40)
    answer = native_answer.answer_native_document(
        "Doanh thu Q1/2026?",
        artifact,
        source_format="xlsx",
        source_path=path,
        document_version_id=version,
        trace_id="test-trace",
    )
    assert timeouts == [60, 20] and len(instances) == 1
    assert (
        "120" in answer["answer"]
        and answer["evidence"][0]["origins"][0]["cell"] == "C2"
    )


def test_xlsx_cannot_start_generation_after_selection_spent_the_budget(
    monkeypatch, tmp_path
):
    path, version, artifact, timeouts, instances = setup_xlsx(monkeypatch, tmp_path, 60)
    with pytest.raises(ProviderError) as error:
        native_answer.answer_native_document(
            "Doanh thu?",
            artifact,
            source_format="xlsx",
            source_path=path,
            document_version_id=version,
        )
    assert error.value.code == "AI_ANSWER_TIMEOUT" and timeouts == [60]


def test_no_matching_source_does_not_require_a_provider_key(monkeypatch):
    monkeypatch.setattr(
        native_answer,
        "planner_client",
        lambda: pytest.fail("No provider should be called"),
    )
    result = native_answer.answer_native_document(
        "Unrelated?", {"source_regions": []}, source_format="markdown"
    )
    assert result["status"] == "not_found"


def test_live_timing_records_do_not_contain_prompts_or_response_text(monkeypatch):
    from report_qa.application import ai_observability

    logs = []
    monkeypatch.setattr(
        ai_observability.logger,
        "info",
        lambda _format, payload: logs.append(json.loads(payload)),
    )
    call, _ = ai_observability.observed_completion(
        lambda *args, **kwargs: "private answer", trace_id="trace", provider="fixture"
    )
    assert call("private system", "private document", timeout=10) == "private answer"
    assert [item["status"] for item in logs] == ["started", "completed"]
    assert logs[-1]["trace_id"] == "trace" and "duration_ms" in logs[-1]
    assert "private" not in json.dumps(logs)
