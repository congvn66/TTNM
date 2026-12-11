from copy import deepcopy
import json
from uuid import uuid4

import pytest
from docx import Document
from docx.oxml import OxmlElement
from openpyxl import Workbook
from report_qa.application.native_document import (
    parse_docx,
    parse_markdown,
    read_xlsx_range,
)
from report_qa.application.table_context import (
    build_table_context,
    validate_table_context,
)


def docx_table(tmp_path):
    path = tmp_path / "hierarchy.docx"
    doc = Document()
    doc.add_heading("Kết quả kinh doanh", 1)
    doc.add_paragraph("Đơn vị: triệu đồng; số liệu chưa kiểm toán.")
    table = doc.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(1, 0)).text = "Khu vực"
    table.cell(0, 1).merge(table.cell(0, 2)).text = "2026"
    table.cell(1, 1).text = "Quý 1"
    table.cell(1, 2).text = "Quý 2"
    for cell, text in zip(table.rows[2].cells, ["Miền Bắc", "120", "0"]):
        cell.text = text
    for row in table.rows[:2]:
        row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    doc.save(path)
    version = str(uuid4())
    artifact = parse_docx(path, version)
    return version, artifact


def test_docx_preserves_two_level_headers_horizontal_vertical_merges_and_zero_source_refs(
    tmp_path,
):
    version, artifact = docx_table(tmp_path)
    regions = artifact["source_regions"]
    before = deepcopy(regions)
    context = build_table_context(
        regions, source_format="docx", document_version_id=version, all_regions=regions
    )
    validate_table_context(context)
    table = context["tables"][0]
    by_text = {r["text"]: r["id"] for r in regions}
    cells = {cell["source_id"]: cell for cell in table["cells"]}
    assert cells[by_text["Khu vực"]]["row_span"] == 2
    assert cells[by_text["2026"]]["column_span"] == 2
    assert {
        edge["child_source_id"]
        for edge in table["header_edges"]
        if edge["parent_source_id"] == by_text["2026"]
    } == {by_text["Quý 1"], by_text["Quý 2"]}
    assert cells[by_text["0"]]["row"] == 3 and cells[by_text["0"]]["column"] == 3
    assert table["coverage"]["complete"] is True and len(cells) == 7
    assert all("value" not in cell and "text" not in cell for cell in table["cells"])
    assert (
        regions == before
    )  # Geometry references sources; no second copy or mutation of raw values.


def test_partial_table_is_not_called_complete_and_versions_do_not_share_table_ids(
    tmp_path,
):
    version, artifact = docx_table(tmp_path)
    all_regions = artifact["source_regions"]
    rows = [r for r in all_regions if r.get("kind") == "table_cell"]
    partial = build_table_context(
        rows[-2:],
        source_format="docx",
        document_version_id=version,
        all_regions=all_regions,
    )
    validate_table_context(partial)
    assert partial["tables"][0]["coverage"] == {
        "scope": "whole_table",
        "provided_cells": 2,
        "available_cells": 7,
        "complete": False,
        "header_status": "unconfirmed",
    }
    other = deepcopy(rows)
    next_version = str(uuid4())
    for item in other:
        item["document_version_id"] = next_version
    second = build_table_context(
        other, source_format="docx", document_version_id=next_version, all_regions=other
    )
    assert second["tables"][0]["table_id"] != partial["tables"][0]["table_id"]
    with pytest.raises(ValueError, match="TABLE_SOURCE_VERSION_MISMATCH"):
        build_table_context(other, source_format="docx", document_version_id=version)


def test_markdown_tables_stay_separate_and_keep_explicit_header_refs(tmp_path):
    path = tmp_path / "tables.md"
    path.write_text(
        "# Doanh thu\n\n| Kỳ | Giá trị |\n|---|---|\n| Q1 | 0 |\n\n# Chi phí\n\n| Kỳ | Giá trị |\n|---|---|\n| Q1 | 120 |\n",
        encoding="utf8",
    )
    version = str(uuid4())
    regions = parse_markdown(path, version)["source_regions"]
    result = build_table_context(
        regions,
        source_format="markdown",
        document_version_id=version,
        all_regions=regions,
    )
    validate_table_context(result)
    assert (
        len(result["tables"]) == 2
        and len({table["table_id"] for table in result["tables"]}) == 2
    )
    assert all(
        table["coverage"]["complete"]
        and table["coverage"]["header_status"] == "explicit"
        for table in result["tables"]
    )


def test_xlsx_window_keeps_merge_anchor_without_inventing_headers_or_full_sheet_coverage(
    tmp_path,
):
    path = tmp_path / "merged.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "Q1"
    sheet.merge_cells("A1:C1")
    sheet["A1"] = "Doanh thu"
    sheet["B2"] = 0
    sheet["C2"] = "=B2+1"
    book.save(path)
    version = str(uuid4())
    window = read_xlsx_range(path, version, "Q1", "A1:D3")
    result = build_table_context(
        window["cells"], source_format="xlsx", document_version_id=version
    )
    validate_table_context(result)
    table = result["tables"][0]
    anchor = next(
        cell for cell in table["cells"] if cell["row"] == 1 and cell["column"] == 1
    )
    assert anchor["column_span"] == 3 and anchor["merge_anchor"] == "A1"
    assert (
        table["coverage"]["scope"] == "cell_window"
        and not table["coverage"]["complete"]
    )
    assert table["coverage"]["header_status"] == "unconfirmed"
    assert (
        next(cell for cell in window["cells"] if cell["label"] == "Q1!B2")["raw_value"]
        == "0"
    )
    assert (
        next(cell for cell in window["cells"] if cell["label"] == "Q1!C2")[
            "value_status"
        ]
        == "missing_cache"
    )


def test_pdf_coordinates_are_normalized_to_one_based_but_numeric_only_is_explicit():
    rows = [
        {
            "evidence_key": "a",
            "page_number": 2,
            "numeric_value": "0",
            "data_status": "valid",
            "table_locator": {
                "table_region_key": "p2-table",
                "row_index": 3,
                "column_index": 2,
                "row_header": "Miền Bắc",
                "column_header": "Q1",
            },
        },
        {
            "evidence_key": "unknown",
            "page_number": 2,
            "table_locator": {"row_header": "No coordinates"},
        },
    ]
    result = build_table_context(
        rows, source_format="pdf", document_version_id=str(uuid4())
    )
    validate_table_context(result)
    table = result["tables"][0]
    assert table["cells"][0]["row"] == 4 and table["cells"][0]["column"] == 3
    assert table["cells"][0]["source_id"] == "a" and table["cells"][0][
        "header_labels"
    ] == ["Miền Bắc", "Q1"]
    assert (
        table["coverage"]["scope"] == "numeric_only"
        and not table["coverage"]["complete"]
    )
    assert table["coverage"]["header_status"] == "derived_labels"


def test_a_million_row_merge_is_constant_size_and_context_cell_budget_is_enforced():
    region = {
        "id": "huge",
        "origins": [{"type": "xlsx_cell", "sheet_name": "Sheet", "cell": "A1"}],
        "merge_range": "A1:XFD1048576",
    }
    result = build_table_context([region], source_format="xlsx")
    validate_table_context(result)
    assert result["tables"][0]["bounds"]["row_end"] == 1048576
    assert len(json.dumps(result)) < 4096 and len(result["tables"][0]["cells"]) == 1
    cells = [
        {
            "id": f"cell-{i}",
            "origins": [
                {"type": "docx_table_cell", "table_index": 0, "row": i + 1, "column": 1}
            ],
        }
        for i in range(600)
    ]
    bounded = build_table_context(cells, source_format="docx", all_regions=cells)
    validate_table_context(bounded)
    assert bounded["coverage"] == {
        "provided_cells": 512,
        "omitted_structure_cells": 88,
        "structure_truncated": True,
    }
    assert not bounded["tables"][0]["coverage"]["complete"]


def test_model_projection_preserves_every_cell_span_and_header_without_repeating_source_ids(
    tmp_path,
):
    from report_qa.application.table_context import model_table_context

    version, artifact = docx_table(tmp_path)
    regions = artifact["source_regions"]
    ids = [r["id"] for r in regions]
    context = build_table_context(
        regions, source_format="docx", document_version_id=version, all_regions=regions
    )
    compact = model_table_context(context, ids)
    for original, projected in zip(context["tables"], compact["tables"]):
        recovered = [
            {"source_id": ids[row[0]], **dict(zip(compact["cell_fields"][1:], row[1:]))}
            for row in projected["cells"]
        ]
        assert recovered == original["cells"]
        assert [
            {"parent_source_id": ids[a], "child_source_id": ids[b]}
            for a, b in projected["header_edges"]
        ] == original["header_edges"]
        assert projected["coverage"] == original["coverage"]
    assert len(json.dumps(compact)) < len(json.dumps(context)) * 0.75
    with pytest.raises(ValueError, match="TABLE_SOURCE_OUTSIDE_CONTEXT"):
        model_table_context(context, [])
