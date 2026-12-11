from copy import deepcopy
import json
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import Mock

import pytest
from report_qa.application import native_answer
from report_qa.application.native_claims import resolve_quote, validate_native_claims
from report_qa.application.native_document import parse_markdown


@pytest.fixture
def sources(tmp_path):
    path = tmp_path / "api.md"
    path.write_text(
        "# API demo\n\n| Method | Path | Mô tả |\n|---|---|---|\n| POST | `/demo/items` | Tạo mục |\n| GET | `/demo/items/{id}` | Đọc mục |\n",
        encoding="utf8",
    )
    version = str(uuid4())
    artifact = parse_markdown(path, version)
    allowed = {r["id"]: r for r in artifact["source_regions"]}
    visible = {key: " ".join(r["text"].split()) for key, r in allowed.items()}
    return artifact, version, allowed, visible


def test_literal_combined_table_quote_resolves_to_real_cells_without_changing_sources(
    sources,
):
    _, _, allowed, visible = sources
    anchor = next(key for key, text in visible.items() if text == "POST")
    before = deepcopy(allowed)
    matches, repaired = resolve_quote(anchor, "POST /demo/items", allowed, visible)
    assert repaired and [r["text"] for r, _ in matches] == ["POST", "`/demo/items`"]
    assert [quote for _, quote in matches] == ["POST", "`/demo/items`"]
    assert allowed == before


@pytest.mark.parametrize(
    "quote",
    [
        "POST /demo/items/{id}",
        "GET /demo/items",
        "POST /demo/items/99",
        "POST Tạo mục",
        "P0ST /demo/items",
    ],
)
def test_repair_never_joins_another_row_skips_a_cell_or_changes_numbers(sources, quote):
    _, _, allowed, visible = sources
    anchor = next(key for key, text in visible.items() if text == "POST")
    assert resolve_quote(anchor, quote, allowed, visible) == ([], False)
    assert resolve_quote("unknown", "POST /demo/items", allowed, visible) == ([], False)


def test_one_valid_citation_does_not_hide_another_invalid_citation_in_the_same_claim(
    sources,
):
    _, version, allowed, visible = sources
    anchor = next(key for key, text in visible.items() if text == "POST")
    payload = {
        "sections": [
            {
                "claims": [
                    {
                        "text": "Tạo mục",
                        "citations": [
                            {"source_region_id": anchor, "quote": "POST"},
                            {"source_region_id": "outside", "quote": "99"},
                        ],
                    }
                ]
            }
        ]
    }
    result = validate_native_claims(
        payload,
        allowed,
        visible,
        source_format="markdown",
        document_version_id=version,
        label=lambda _: "Vị trí nguồn",
    )
    assert result["sections"] == result["evidence"] == []
    assert result["rejected"][0]["code"] == "CITATION_NOT_VERIFIED"


def test_bad_item_is_repaired_once_instead_of_publishing_only_a_generic_intro(
    sources, monkeypatch
):
    artifact, version, allowed, visible = sources
    ids = {value: key for key, value in visible.items()}

    def reply(valid):
        return json.dumps(
            {
                "sections": [
                    {
                        "heading": "API",
                        "claims": [
                            {
                                "text": "Danh sách API demo",
                                "citations": [
                                    {
                                        "source_region_id": ids["Method"],
                                        "quote": "Method",
                                    }
                                ],
                            },
                            {
                                "text": "POST /demo/items: Tạo mục",
                                "citations": [
                                    {
                                        "source_region_id": ids["POST"],
                                        "quote": (
                                            "POST /demo/items"
                                            if valid
                                            else "POST /not-present"
                                        ),
                                    }
                                ],
                            },
                        ],
                    }
                ],
                "warnings": [],
            }
        )

    complete = Mock(side_effect=[reply(False), reply(True)])
    monkeypatch.setattr(
        native_answer,
        "planner_client",
        lambda: SimpleNamespace(mode="fixture", model="fixture", complete=complete),
    )
    result = native_answer.answer_native_document(
        "Các endpoint?", artifact, source_format="markdown", document_version_id=version
    )
    assert complete.call_count == 2 and "POST /demo/items" in result["answer"]
    repair = json.loads(complete.call_args.args[1])["validation_feedback"]
    assert repair["errors"][0]["code"] == "CITATION_NOT_VERIFIED"
    assert result["trace"][-1]["validation_attempts"] == 2
    assert result["trace"][-1]["repaired_row_citation_count"] == 1
    assert not result["warnings"]


def test_still_invalid_item_is_reported_after_bounded_retry_not_silently_omitted(
    sources, monkeypatch
):
    artifact, version, allowed, visible = sources
    anchor = next(key for key, text in visible.items() if text == "POST")
    payload = {
        "sections": [
            {
                "claims": [
                    {
                        "text": "Phương thức POST",
                        "citations": [{"source_region_id": anchor, "quote": "POST"}],
                    },
                    {
                        "text": "Nội dung chưa chứng minh",
                        "citations": [{"source_region_id": anchor, "quote": "DELETE"}],
                    },
                ]
            }
        ],
        "warnings": [],
    }
    complete = Mock(return_value=json.dumps(payload))
    monkeypatch.setattr(
        native_answer,
        "planner_client",
        lambda: SimpleNamespace(mode="fixture", model="fixture", complete=complete),
    )
    result = native_answer.answer_native_document(
        "Các endpoint?", artifact, source_format="markdown", document_version_id=version
    )
    assert complete.call_count == 2
    assert "chưa xác minh" in result["warnings"][0]
    assert result["trace"][-1]["rejected_claim_count"] == 1
    assert "Nội dung chưa chứng minh" not in result["answer"]
