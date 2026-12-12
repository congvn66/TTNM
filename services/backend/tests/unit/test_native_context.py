from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from report_qa.api.ai_provider import ProviderError
from report_qa.application import native_answer
from report_qa.application.conversation_context import history_for_document
from report_qa.application.native_context import (
    SourceSelectionError,
    select_native_context,
    source_blocks,
)
from report_qa.application.native_document import parse_markdown


def paragraph(number, text):
    return {
        "id": f"r-{number}",
        "kind": "paragraph",
        "text": text,
        "origins": [
            {
                "type": "md_span",
                "line_start": number + 1,
                "line_end": number + 1,
                "heading_path": [],
            }
        ],
    }


def view(region):
    return {"source_region_id": region["id"], "text": region["text"][:8000]}


def test_small_sources_are_sent_whole_in_order_without_a_planning_call_or_token_overlap_filter():
    regions = [
        paragraph(0, "thu nhập"),
        paragraph(1, "Kết quả hoàn toàn khác từ ngữ trong câu hỏi"),
    ]
    complete = Mock(side_effect=AssertionError("unnecessary call"))
    before = deepcopy(regions)
    selected, trace = select_native_context(
        regions, "revenue?", complete=complete, source_view=view
    )
    assert (
        selected == regions
        and trace[0]["strategy"] == "whole_document"
        and regions == before
    )
    complete.assert_not_called()


def test_large_sources_use_ai_block_ids_and_keep_table_headers_values_and_nearby_unit_note():
    regions = [
        paragraph(0, "Ghi chú: triệu đồng"),
        *[
            {
                "id": f"c-{i}",
                "kind": "table_cell",
                "text": text,
                "origins": [
                    {
                        "type": "md_table_cell",
                        "table_index": 0,
                        "row": i // 2 + 1,
                        "column": i % 2 + 1,
                        "is_header": i < 2,
                        "heading_path": ["Kết quả"],
                    }
                ],
            }
            for i, text in enumerate(["Kỳ", "Doanh thu", "Q1", "0"])
        ],
        paragraph(6, "Chú thích phạm vi"),
        paragraph(7, "x" * 2000),
    ]
    observed = []

    def complete(system, user):
        request = json.loads(user)
        observed.append(request)
        table = next(item for item in request["blocks"] if item["kind"] == "table")
        return json.dumps(
            {"block_ids": [table["id"]], "reason": "Đối chiếu đầy đủ các kỳ trong bảng"}
        )

    selected, trace = select_native_context(
        regions,
        "Which periods have listed revenues?",
        complete=complete,
        source_view=view,
        max_chars=3000,
        max_regions=6,
        history=[{"role": "user", "text": "Đang hỏi về doanh thu"}],
    )
    assert {item["id"] for item in selected} == {
        "r-0",
        "c-0",
        "c-1",
        "c-2",
        "c-3",
        "r-6",
    }
    assert observed[0]["conversation"][0]["text"] == "Đang hỏi về doanh thu"
    assert trace[0]["strategy"] == "ai_blocks" and trace[0]["unread_source_count"] == 1
    assert "reason" not in trace[0]  # Model/document content is not logged.


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        {"block_ids": ["outside"], "reason": "unknown"},
        {"block_ids": ["block-0"], "reason": "ok", "owner_id": "attacker"},
        {"block_ids": ["block-0", "block-0"], "reason": "duplicate"},
    ],
)
def test_bad_selection_does_not_fall_back_to_local_keyword_rules(reply):
    complete = lambda *_: reply if isinstance(reply, str) else json.dumps(reply)
    with pytest.raises(SourceSelectionError):
        select_native_context(
            [paragraph(0, "x" * 1000)],
            "q",
            complete=complete,
            source_view=view,
            max_chars=200,
        )


def test_provider_failure_is_not_changed_to_document_not_found():
    error = ProviderError("AI_PROVIDER_UNAVAILABLE", "offline")
    with pytest.raises(ProviderError) as caught:
        select_native_context(
            [paragraph(0, "x" * 1000)],
            "q",
            complete=Mock(side_effect=error),
            source_view=view,
            max_chars=200,
        )
    assert caught.value is error


def test_source_budget_reports_partial_selected_table_without_inventing_values():
    cells = [
        {
            "id": f"c{i}",
            "kind": "table_cell",
            "text": "1234567890",
            "origins": [
                {"type": "md_table_cell", "table_index": 0, "row": i + 1, "column": 1}
            ],
        }
        for i in range(20)
    ]
    selected, trace = select_native_context(
        cells,
        "q",
        complete=lambda *_: json.dumps({"block_ids": ["block-0"], "reason": "table"}),
        source_view=view,
        max_regions=5,
        max_chars=1000,
    )
    assert len(selected) == 5 and trace[0]["context_truncated"] is True
    assert trace[0]["omitted_selected_source_count"] == 15


def test_history_is_document_scoped_and_excludes_failed_pending_and_unsent_questions():
    messages = [
        {"role": "user", "body": "Doanh thu?", "document_id": "a"},
        {
            "role": "assistant",
            "body": "Pending unrelated file",
            "document_id": "b",
            "status": "processing",
        },
        {"role": "assistant", "body": "Có trong bảng", "document_id": "a"},
        {"role": "user", "body": "Bị lỗi", "document_id": "a"},
        {
            "role": "assistant",
            "body": "Provider error",
            "document_id": "a",
            "status": "failed",
        },
        {"role": "user", "body": "Chưa xong", "document_id": "a"},
        {
            "role": "assistant",
            "body": "Working",
            "document_id": "a",
            "status": "processing",
        },
    ]
    assert history_for_document({"messages": messages}, "a") == [
        {"role": "user", "text": "Doanh thu?"},
        {"role": "assistant", "text": "Có trong bảng"},
    ]


def test_native_generation_receives_table_geometry_and_latest_question_history(
    tmp_path, monkeypatch
):
    path = tmp_path / "source.md"
    path.write_text(
        "# Kết quả\n\nĐơn vị: triệu đồng\n\n| Kỳ | Doanh thu |\n|---|---|\n| Q1 | 0 |\n",
        encoding="utf8",
    )
    version = str(uuid4())
    artifact = parse_markdown(path, version)
    zero = next(r for r in artifact["source_regions"] if r["text"] == "0")
    payloads = []

    def complete(system, user, timeout=None):
        payloads.append(json.loads(user))
        return json.dumps(
            {
                "sections": [
                    {
                        "heading": "Giá trị được báo cáo",
                        "claims": [
                            {
                                "text": "Doanh thu được ghi là 0.",
                                "citations": [
                                    {"source_region_id": zero["id"], "quote": "0"}
                                ],
                            }
                        ],
                    }
                ],
                "warnings": [],
            }
        )

    monkeypatch.setattr(
        native_answer,
        "planner_client",
        lambda: SimpleNamespace(mode="fixture", model="fixture", complete=complete),
    )
    result = native_answer.answer_native_document(
        "Còn quý đầu?",
        artifact,
        source_format="markdown",
        document_version_id=version,
        history=[{"role": "user", "text": "Doanh thu của các kỳ được ghi thế nào?"}],
    )
    assert (
        len(payloads) == 1 and result["evidence"][0]["source_region_id"] == zero["id"]
    )
    assert payloads[0]["conversation"][0]["text"].startswith("Doanh thu")
    assert payloads[0]["table_context"]["tables"][0]["coverage"]["complete"] is True
    assert any(
        payloads[0]["sources"][cell[0]]["source_region_id"] == zero["id"]
        for cell in payloads[0]["table_context"]["tables"][0]["cells"]
    )
    assert result["trace"][-2]["prompt_id"] == "native_runtime_stable_v1"


def test_a_quote_outside_the_text_shown_to_the_model_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "long.md"
    path.write_text("x" * 8100 + " Chưa từng gửi đoạn đuôi này.", encoding="utf8")
    version = str(uuid4())
    artifact = parse_markdown(path, version)
    region = artifact["source_regions"][0]
    complete = lambda *_args, **_kw: json.dumps(
        {
            "sections": [
                {
                    "heading": "Kết quả",
                    "claims": [
                        {
                            "text": "Đoạn bị cắt",
                            "citations": [
                                {
                                    "source_region_id": region["id"],
                                    "quote": "Chưa từng gửi đoạn đuôi này.",
                                }
                            ],
                        }
                    ],
                }
            ],
            "warnings": [],
        }
    )
    monkeypatch.setattr(
        native_answer,
        "planner_client",
        lambda: SimpleNamespace(mode="fixture", model="fixture", complete=complete),
    )
    with pytest.raises(ProviderError, match="AI không trả về nội dung câu trả lời"):
        native_answer.answer_native_document(
            "Thông tin?",
            artifact,
            source_format="markdown",
            document_version_id=version,
        )


def test_geometry_history_and_sources_share_the_actual_serialized_model_budget():
    from report_qa.application.native_context import bounded_model_context

    version = str(uuid4())
    regions = [
        {
            "id": str(uuid4()),
            "document_version_id": version,
            "kind": "table_cell",
            "text": str(index),
            "origins": [
                {
                    "type": "md_table_cell",
                    "table_index": 0,
                    "row": index // 4 + 1,
                    "column": index % 4 + 1,
                    "is_header": index < 4,
                }
            ],
        }
        for index in range(100)
    ]
    before = deepcopy(regions)
    payload, selected, event = bounded_model_context(
        regions,
        {
            "question": "Đối chiếu các kỳ",
            "conversation": [{"role": "user", "text": "Bối cảnh " * 120}],
            "coverage": {},
        },
        source_view=view,
        source_format="markdown",
        document_version_id=version,
        all_regions=regions,
        max_chars=6000,
    )
    assert (
        0 < len(selected) < len(regions)
        and len(json.dumps(payload, ensure_ascii=False)) <= 6000
    )
    assert event["model_input_chars"] == len(json.dumps(payload, ensure_ascii=False))
    assert (
        event["omitted_source_count"] == len(regions) - len(selected)
        and event["context_truncated"]
    )
    sent_ids = {source["source_region_id"] for source in payload["sources"]}
    assert sent_ids == {item["id"] for item in selected}
    assert all(
        payload["sources"][cell[0]]["source_region_id"] in sent_ids
        for table in payload["table_context"]["tables"]
        for cell in table["cells"]
    )
    assert not payload["table_context"]["tables"][0]["coverage"]["complete"]
    assert regions == before


def test_a_context_that_cannot_fit_a_single_source_fails_instead_of_sending_an_unbounded_payload():
    from report_qa.application.native_context import bounded_model_context

    with pytest.raises(SourceSelectionError, match="SOURCE_CONTEXT_OVER_BUDGET"):
        bounded_model_context(
            [paragraph(0, "Source")],
            {"question": "x" * 10000},
            source_view=view,
            source_format="markdown",
            document_version_id=None,
            max_chars=1000,
        )


def test_clipped_source_text_is_reported_even_when_the_document_count_is_small():
    _, events = select_native_context(
        [paragraph(0, "x" * 9000)], "q", complete=Mock(), source_view=view
    )
    assert events[0]["context_truncated"] and events[0]["status"] == "partial"


def test_conversation_budget_keeps_latest_question_and_bounds_the_exact_serialization():
    from report_qa.application.conversation_context import bounded_conversation

    turns = [
        {"role": "user", "text": "câu cũ"},
        {"role": "assistant", "text": "reply " * 4000},
        {"role": "user", "text": "Còn quý 2 thì sao?"},
        {"role": "assistant", "text": "line\n\\" * 4000},
    ]
    result = bounded_conversation(turns, max_chars=1500)
    assert len(json.dumps(result, ensure_ascii=False)) <= 1500
    assert result[0] == {"role": "user", "text": "Còn quý 2 thì sao?"}
    assert len(turns[3]["text"]) > 10000


def test_pdf_page_selection_accounts_for_geometry_and_never_sends_other_page_source_refs():
    from report_qa.api.document_assistant_flow import fit_context
    from report_qa.application.document_assistant import run_assistant

    rows = []
    for page in [1, 2]:
        for row in range(16):
            rows.append(
                {
                    "evidence_key": f"p{page}-r{row}",
                    "page_number": page,
                    "numeric_value": str(row),
                    "raw_text": str(row),
                    "data_status": "valid",
                    "source_type": "table",
                    "table_locator": {
                        "table_region_key": f"table-{page}",
                        "row_index": row,
                        "column_index": 1,
                        "row_header": f"Khu vực {row}",
                        "column_header": "Doanh thu",
                    },
                }
            )
    context = {
        "pages": [{"page": page, "text": "Báo cáo doanh thu " * 20} for page in [1, 2]],
        "evidences": rows,
        "chart_regions": [],
        "history": [],
    }
    fitted = fit_context(context, "Mở trang 2", budget=9000)
    assert [page["page"] for page in fitted["pages"]] == [2]
    observed = []

    def complete(system, user):
        observed.append(json.loads(user))
        return json.dumps(
            {
                "action": "answer",
                "answer": "Chưa đủ nguồn để xác nhận.",
                "not_found": True,
            }
        )

    run_assistant("Mở trang 2", fitted, complete=complete, read_chart=Mock())
    sent = observed[0]["document"]
    sent_ids = {item["key"] for item in sent["data"]}
    assert all(
        cell["source_id"] in sent_ids
        for table in sent["table_context"]["tables"]
        for cell in table["cells"]
    )
    assert all(table["source_key"][1] == 2 for table in sent["table_context"]["tables"])


@pytest.mark.parametrize(
    "question, allowed",
    [
        ("NoHiddenScope", False),
        ("Ch? ??c Visible", False),
        ("??c sheet Hidden gi?p t?i", True),
    ],
)
def test_hidden_sheet_check_repeats_the_exact_named_scope_rule_after_model_selection(
    tmp_path, question, allowed
):
    from openpyxl import Workbook
    from report_qa.application.native_document import build_native_representation

    path = tmp_path / "hidden.xlsx"
    book = Workbook()
    book.active.title = "Visible"
    book.create_sheet("Hidden")["A1"] = "Private synthetic value"
    book["Hidden"].sheet_state = "hidden"
    book.save(path)
    version = str(uuid4())
    artifact = build_native_representation(path, "xlsx", version)
    requests = []

    def complete(system, user):
        requests.append(json.loads(user))
        return json.dumps({"ranges": [{"sheet": "Hidden", "range": "A1:A1"}]})

    selected, trace = native_answer._read_workbook_ranges(
        question,
        artifact,
        path,
        version,
        client=SimpleNamespace(mode="fixture", model="fixture", complete=complete),
    )
    assert any(sheet["name"] == "Hidden" for sheet in requests[0]["sheets"]) is allowed
    assert bool(selected) is allowed
    assert trace[0]["rejected_hidden_sheet_count"] == (0 if allowed else 1)
