"""Format-native structure readers for Markdown, DOCX and XLSX.

All emitted source locations use one envelope: region id + representation id +
item ref + typed selector + one or more format-native origins. Native locators
are never mislabeled as PDF pages or fabricated bounding boxes.
"""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import posixpath
import re
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID, uuid5
from zipfile import ZipFile
from xml.etree import ElementTree

from report_qa.application.file_formats import FileFormatError, MAX_XLSX_CELLS
from report_qa.application.xlsx_presentation import dimension_number

PARSER_VERSIONS = {
    "markdown": "markdown-native-v1",
    "docx": "docx-ooxml-v1",
    "xlsx": "xlsx-native-v1",
}
REGION_NAMESPACE = UUID("4138a12a-141f-46c7-924a-18003e325d53")
XLSX_MAX_ROWS = 64
XLSX_MAX_COLUMNS = 16
XLSX_MAX_CELLS_PER_READ = 1024


def _representation_id(version_id: str, source_format: str) -> str:
    return str(uuid5(UUID(str(version_id)), f"representation:{source_format}:{PARSER_VERSIONS[source_format]}"))


def _region(version_id: str, representation_id: str, item_ref: str, *, kind: str, selector: dict[str, Any], origin: dict[str, Any], text: str, label: str = "") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": str(uuid5(REGION_NAMESPACE, f"{representation_id}:{item_ref}")),
        "document_version_id": str(version_id),
        "representation_id": representation_id,
        "item_ref": item_ref,
        "kind": kind,
        "selector": selector,
        "origins": [origin],
        "text": text,
        "label": label or None,
    }


def _heading_path(headings: list[str]) -> list[str]:
    return [part for part in headings if part]


def _split_markdown_table_row(line: str) -> list[str]:
    """Split one GFM table row without treating escaped/code pipes as separators."""
    value = line.strip()
    if value.startswith("|"):
        value = value[1:]
    if value.endswith("|") and not value.endswith("\\|"):
        value = value[:-1]
    cells: list[str] = []
    current: list[str] = []
    index = 0
    active_ticks = 0
    while index < len(value):
        char = value[index]
        if char == "\\" and index + 1 < len(value):
            following = value[index + 1]
            if following == "|":
                current.append("|")
                index += 2
                continue
            current.extend((char, following))
            index += 2
            continue
        if char == "`":
            end = index + 1
            while end < len(value) and value[end] == "`":
                end += 1
            tick_count = end - index
            if active_ticks == 0:
                active_ticks = tick_count
            elif active_ticks == tick_count:
                active_ticks = 0
            current.extend(value[index:end])
            index = end
            continue
        if char == "|" and active_ticks == 0:
            cells.append("".join(current).strip())
            current.clear()
            index += 1
            continue
        current.append(char)
        index += 1
    cells.append("".join(current).strip())
    return cells


def _is_markdown_table_delimiter(line: str) -> bool:
    cells = _split_markdown_table_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", value.replace(" ", "")) for value in cells)


def parse_markdown(path: Path, document_version_id: str) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8-sig")
    if "\x00" in text:
        raise FileFormatError("MARKDOWN_BINARY_CONTENT")
    lines = text.splitlines()
    representation_id = _representation_id(document_version_id, "markdown")
    regions: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    heading_stack: list[tuple[int, str]] = []
    index = 0
    table_index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if not stripped:
            index += 1
            continue
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", stripped)
        if heading:
            level, title = len(heading.group(1)), heading.group(2).strip()
            heading_stack = [(depth, name) for depth, name in heading_stack if depth < level]
            heading_stack.append((level, title))
            outline.append({"level": level, "title": title, "line": index + 1})
            item_ref = f"#/texts/{len(regions)}"
            regions.append(_region(document_version_id, representation_id, item_ref, kind="heading", selector={"type": "text_span", "start": 0, "end": len(title)}, origin={"type": "md_span", "line_start": index + 1, "line_end": index + 1, "heading_path": _heading_path([name for _, name in heading_stack])}, text=title, label=title))
            index += 1
            continue
        if stripped.startswith("```") or stripped.startswith("~~~"):
            fence = stripped[:3]
            start = index
            code: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith(fence):
                code.append(lines[index]); index += 1
            end = min(index + 1, len(lines))
            item_ref = f"#/texts/{len(regions)}"
            body = "\n".join(code)
            regions.append(_region(document_version_id, representation_id, item_ref, kind="code", selector={"type": "text_span", "start": 0, "end": len(body)}, origin={"type": "md_span", "line_start": start + 1, "line_end": end, "heading_path": _heading_path([name for _, name in heading_stack])}, text=body, label="Khối mã"))
            index = end
            continue
        if stripped.startswith("|") and index + 1 < len(lines) and _is_markdown_table_delimiter(lines[index + 1]):
            current_table = table_index; table_index += 1
            row_number = 0
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = _split_markdown_table_row(lines[index])
                # A Markdown table delimiter is layout, not a data row.
                if not _is_markdown_table_delimiter(lines[index]):
                    row_number += 1
                    for column_number, value in enumerate(cells, 1):
                        item_ref = f"#/tables/{current_table}/rows/{row_number}/cells/{column_number}"
                        regions.append(_region(document_version_id, representation_id, item_ref, kind="table_cell", selector={"type": "table_cell", "row": row_number, "column": column_number}, origin={"type": "md_table_cell", "table_index": current_table, "line_start": index + 1, "line_end": index + 1, "row": row_number, "column": column_number, "is_header": row_number == 1, "heading_path": _heading_path([name for _, name in heading_stack])}, text=value))
                index += 1
            continue
        start = index
        paragraph: list[str] = []
        while index < len(lines) and lines[index].strip() and not re.match(r"^\s*(#{1,6}\s|```|~~~)" , lines[index]):
            paragraph.append(lines[index].strip()); index += 1
        body = "\n".join(paragraph)
        if body:
            item_ref = f"#/texts/{len(regions)}"
            regions.append(_region(document_version_id, representation_id, item_ref, kind="paragraph", selector={"type": "text_span", "start": 0, "end": len(body)}, origin={"type": "md_span", "line_start": start + 1, "line_end": index, "heading_path": _heading_path([name for _, name in heading_stack])}, text=body))
    return {
        "schema_version": 1,
        "document_version_id": str(document_version_id),
        "representation": {"id": representation_id, "kind": "indexed_native", "parser_name": "markdown-native", "parser_version": PARSER_VERSIONS["markdown"]},
        "source_format": "markdown",
        "outline": outline,
        "source_regions": regions,
        "manifest": {"line_count": len(lines), "region_count": len(regions), "sha256": sha256(text.encode("utf-8")).hexdigest()},
    }


def parse_docx(path: Path, document_version_id: str) -> dict[str, Any]:
    from docx import Document as WordDocument
    from docx.table import Table, _Cell
    from docx.text.paragraph import Paragraph
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.oxml.ns import qn

    document = WordDocument(path)
    representation_id = _representation_id(document_version_id, "docx")
    regions: list[dict[str, Any]] = []
    outline: list[dict[str, Any]] = []
    heading_stack: list[tuple[int, str]] = []
    paragraph_index = 0
    table_index = 0
    for block_index, child in enumerate(document.element.body.iterchildren()):
        if isinstance(child, CT_P):
            paragraph = Paragraph(child, document)
            paragraph_index += 1
            body = paragraph.text.strip()
            if not body:
                continue
            style = (paragraph.style.name or "").strip()
            match = re.match(r"Heading\s+(\d+)", style, re.I)
            if match:
                level = max(1, min(6, int(match.group(1))))
                heading_stack = [(depth, name) for depth, name in heading_stack if depth < level]
                heading_stack.append((level, body))
                outline.append({"level": level, "title": body, "block_index": block_index, "paragraph_index": paragraph_index})
            item_ref = f"#/texts/{paragraph_index}"
            regions.append(_region(document_version_id, representation_id, item_ref, kind="heading" if match else "paragraph", selector={"type": "text_span", "start": 0, "end": len(body)}, origin={"type": "docx_block", "part": "word/document.xml", "block_index": block_index, "paragraph_index": paragraph_index, "heading_path": _heading_path([name for _, name in heading_stack])}, text=body, label=style or None))
        elif isinstance(child, CT_Tbl):
            table = Table(child, document)
            vertical_merges: dict[int, dict[str, Any]] = {}
            for row_index, row in enumerate(table.rows, 1):
                next_vertical_merges: dict[int, dict[str, Any]] = {}
                column_index = int(row.grid_cols_before) + 1
                row_properties = row._tr.trPr
                header_element = row_properties.find(qn("w:tblHeader")) if row_properties is not None else None
                is_header = bool(header_element is not None and header_element.get(qn("w:val"), "true").casefold() not in {"0", "false", "off"})
                # Walk physical OOXML cells, rather than python-docx's logical
                # grid (which repeats merged cells). This preserves both the
                # anchor and its exact row/column span.
                for cell_xml in row._tr.tc_lst:
                    cell = _Cell(cell_xml, table)
                    cell_properties = cell._tc.tcPr
                    column_span = int(cell_properties.gridSpan.val) if cell_properties is not None and cell_properties.gridSpan is not None else 1
                    merge_element = cell_properties.vMerge if cell_properties is not None else None
                    vertical_merge = (merge_element.val or "continue") if merge_element is not None else None
                    if vertical_merge == "continue" and column_index in vertical_merges:
                        record = vertical_merges[column_index]
                        record["row_span"] += 1
                        record["region"]["selector"]["row_span"] = record["row_span"]
                        record["region"]["origins"][0]["row_span"] = record["row_span"]
                        for col in range(column_index, column_index + column_span):
                            next_vertical_merges[col] = record
                        column_index += column_span
                        continue
                    body = "\n".join(p.text.strip() for p in cell.paragraphs if p.text.strip())
                    item_ref = f"#/tables/{table_index}/rows/{row_index}/cells/{column_index}"
                    region = _region(document_version_id, representation_id, item_ref, kind="table_cell", selector={"type": "table_cell", "row": row_index, "column": column_index, "row_span": 1, "column_span": column_span}, origin={"type": "docx_table_cell", "part": "word/document.xml", "block_index": block_index, "table_index": table_index, "row": row_index, "column": column_index, "row_span": 1, "column_span": column_span, "vertical_merge": vertical_merge, "is_header": is_header, "heading_path": _heading_path([name for _, name in heading_stack])}, text=body)
                    regions.append(region)
                    if vertical_merge == "restart":
                        record = {"row_span": 1, "column_span": column_span, "region": region}
                        for col in range(column_index, column_index + column_span):
                            next_vertical_merges[col] = record
                    column_index += column_span
                vertical_merges = next_vertical_merges
            table_index += 1
    return {
        "schema_version": 1,
        "document_version_id": str(document_version_id),
        "representation": {"id": representation_id, "kind": "indexed_native", "parser_name": "docx-native", "parser_version": PARSER_VERSIONS["docx"]},
        "source_format": "docx",
        "outline": outline,
        "source_regions": regions,
        "manifest": {"block_count": paragraph_index + table_index, "paragraph_count": paragraph_index, "table_count": table_index, "region_count": len(regions)},
    }


def _xlsx_sheet_paths(archive: ZipFile) -> list[dict[str, str]]:
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main", "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships", "p": "http://schemas.openxmlformats.org/package/2006/relationships"}
    workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
    rels = ElementTree.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {item.attrib["Id"]: item.attrib["Target"] for item in rels.findall("p:Relationship", ns)}
    result = []
    for sheet in workbook.findall("m:sheets/m:sheet", ns):
        target = targets.get(sheet.attrib.get(f"{{{ns['r']}}}id"), "")
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        if path == ".." or path.startswith("../") or not path.startswith("xl/"):
            raise FileFormatError("INVALID_OFFICE_DOCUMENT")
        result.append({"name": sheet.attrib.get("name", ""), "state": sheet.attrib.get("state", "visible"), "path": path})
    return result


def _excel_column_index(address: str) -> int:
    match = re.match(r"^\$?([A-Z]+)", address.upper())
    if not match:
        raise FileFormatError("INVALID_CELL_RANGE")
    value = 0
    for char in match.group(1):
        value = value * 26 + ord(char) - 64
    return value


def _range_contains_cell(cell_range: str, address: str) -> bool:
    from openpyxl.utils.cell import range_boundaries

    try:
        min_col, min_row, max_col, max_row = range_boundaries(cell_range.replace("$", ""))
        cell_col, cell_row = range_boundaries(address.replace("$", ""))[:2]
        return min_row <= cell_row <= max_row and min_col <= cell_col <= max_col
    except Exception:
        return False


def read_xlsx_range(
    path: Path, document_version_id: str, sheet_name: str, cell_range: str
) -> dict[str, Any]:
    """Read a bounded workbook window, preserving exact numeric XML lexemes.

    Window reads are intentionally small and never enumerate the whole workbook.
    The raw formula, cached value, and effective display value remain separate.
    """
    from openpyxl.utils.cell import range_boundaries

    try:
        min_col, min_row, max_col, max_row = range_boundaries(
            cell_range.replace("$", "")
        )
    except Exception as exc:
        raise FileFormatError("INVALID_CELL_RANGE") from exc
    rows, columns = max_row - min_row + 1, max_col - min_col + 1
    if (
        min_row <= 0
        or min_col <= 0
        or rows > 64
        or columns > 16
        or rows * columns > XLSX_MAX_CELLS_PER_READ
    ):
        raise FileFormatError("XLSX_RANGE_LIMIT")

    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(path) as archive:
        sheet_refs = _xlsx_sheet_paths(archive)
        selected = next(
            (item for item in sheet_refs if item["name"] == sheet_name), None
        )
        if selected is None:
            raise FileFormatError("XLSX_SHEET_NOT_FOUND")
        xml_values: dict[str, dict[str, Any]] = {}
        merged_ranges: list[str] = []
        presentation = {"columns": {}, "rows": {}, "defaults": {}}
        with archive.open(selected["path"]) as stream:
            events = ElementTree.iterparse(stream, events=("end",))
            root = None
            for _event, element in events:
                if root is None:
                    root = events.root
                if element.tag.endswith("}sheetFormatPr"):
                    presentation["defaults"] = {
                        "row_height_pt": dimension_number(
                            element.get("defaultRowHeight"), 15
                        ),
                        "column_width": dimension_number(
                            element.get("defaultColWidth"), 8.43, 255
                        ),
                    }
                elif element.tag.endswith("}col"):
                    first = max(min_col, int(element.get("min", "1")))
                    last = min(max_col, int(element.get("max", "1")))
                    for column_index in range(first, last + 1):
                        presentation["columns"][str(column_index)] = {
                            "width": dimension_number(element.get("width"), 8.43, 255),
                            "hidden": element.get("hidden") == "1",
                        }
                elif element.tag.endswith("}c"):
                    address = element.attrib.get("r", "")
                    match = re.match(r"^\$?([A-Z]+)\$?(\d+)$", address.upper())
                    if match:
                        col = _excel_column_index(match.group(1))
                        row = int(match.group(2))
                        if min_row <= row <= max_row and min_col <= col <= max_col:
                            formula = element.find("m:f", ns)
                            value = element.find("m:v", ns)
                            cell_type = element.attrib.get("t", "n")
                            xml_values[address.replace("$", "")] = {
                                "formula": (
                                    ("=" + formula.text)
                                    if formula is not None and formula.text
                                    else None
                                ),
                                "raw_value": value.text if value is not None else None,
                                "cell_type": cell_type,
                            }
                    element.clear()
                elif element.tag.endswith("}mergeCell"):
                    reference = element.attrib.get("ref", "")
                    try:
                        merge_min_col, merge_min_row, merge_max_col, merge_max_row = (
                            range_boundaries(reference.replace("$", ""))
                        )
                    except Exception:
                        continue
                    if (
                        merge_min_row <= max_row
                        and merge_max_row >= min_row
                        and merge_min_col <= max_col
                        and merge_max_col >= min_col
                    ):
                        merged_ranges.append(reference.replace("$", ""))
                elif element.tag.endswith("}row"):
                    row_index = int(element.get("r", "0"))
                    if min_row <= row_index <= max_row:
                        presentation["rows"][str(row_index)] = {
                            "height_pt": dimension_number(
                                element.get("ht"),
                                presentation["defaults"].get("row_height_pt", 15),
                            ),
                            "hidden": element.get("hidden") == "1",
                        }
                    element.clear()
                    if root is not None:
                        root.clear()

    # openpyxl applies shared strings, dates, booleans and error types. Its
    # numeric float is never returned as the raw value when the XML lexeme exists.
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
    cached_workbook = None
    try:
        cached_workbook = load_workbook(
            path, read_only=True, data_only=True, keep_links=False
        )
        result = _read_xlsx_range_loaded(
            path,
            document_version_id,
            sheet_name,
            cell_range,
            min_col,
            min_row,
            max_col,
            max_row,
            xml_values,
            merged_ranges,
            workbook,
            cached_workbook,
        )
        result["presentation"].update(presentation)
        return result
    finally:
        workbook.close()
        if cached_workbook is not None:
            cached_workbook.close()


def _read_xlsx_range_loaded(
    path: Path,
    document_version_id: str,
    sheet_name: str,
    cell_range: str,
    min_col: int,
    min_row: int,
    max_col: int,
    max_row: int,
    xml_values: dict[str, dict[str, Any]],
    merged_ranges: list[str],
    workbook: Any,
    cached_workbook: Any,
) -> dict[str, Any]:
    if sheet_name not in workbook.sheetnames:
        raise FileFormatError("XLSX_SHEET_NOT_FOUND")
    sheet = workbook[sheet_name]
    cached_sheet = cached_workbook[sheet_name]
    date_system = "1904" if getattr(workbook.epoch, "year", 1900) == 1904 else "1900"
    rep_id = _representation_id(document_version_id, "xlsx")
    cells: list[dict[str, Any]] = []
    value_rows = sheet.iter_rows(
        min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col
    )
    cached_rows = cached_sheet.iter_rows(
        min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col
    )
    from openpyxl.utils import get_column_letter
    from openpyxl.cell.cell import Cell
    from report_qa.application.xlsx_presentation import cell_presentation, theme_palette

    palette = theme_palette(workbook)
    styles = {"0": cell_presentation(Cell(sheet, row=1, column=1), palette)}
    cell_styles = {}

    from openpyxl.cell.read_only import EmptyCell

    empty_cell = EmptyCell()
    for row in range(min_row, max_row + 1):
        row_cells = next(value_rows, ())
        cached_cells = next(cached_rows, ())
        for column in range(min_col, max_col + 1):
            offset = column - min_col
            cell = row_cells[offset] if offset < len(row_cells) else empty_cell
            cached = cached_cells[offset] if offset < len(cached_cells) else empty_cell
            # Read-only mode represents empty cells with EmptyCell, which has no
            # ``coordinate`` attribute. The iterator bounds are authoritative.
            address = f"{get_column_letter(column)}{row}"
            style_id = str(getattr(cell, "style_id", getattr(cell, "_style_id", 0)))
            cell_styles[address] = style_id
            if style_id not in styles:
                styles[style_id] = cell_presentation(cell, palette)
            xml = xml_values.get(address, {})
            raw = xml.get("raw_value")
            formula = xml.get("formula") or (
                str(cell.value)
                if cell.data_type == "f" and isinstance(cell.value, str)
                else None
            )
            if formula:
                cached_value = (
                    raw
                    if raw is not None
                    else str(cached.value) if cached.value is not None else None
                )
                value = cached.value
                value_status = "cached" if cached_value is not None else "missing_cache"
                value_kind = "formula"
            elif (
                xml.get("cell_type") == "n"
                and raw is not None
                and not getattr(cell, "is_date", False)
            ):
                value = raw
                cached_value = None
                value_status = "valid"
                value_kind = "number"
            else:
                value = cell.value
                cached_value = None
                value_status = "valid" if value is not None else "empty"
                value_kind = (
                    "error"
                    if cell.data_type == "e"
                    else (
                        "date"
                        if isinstance(value, (date, datetime, time))
                        else (
                            "boolean"
                            if isinstance(value, bool)
                            else "text" if value is not None else "empty"
                        )
                    )
                )
            display_value: str | None
            if isinstance(value, (date, datetime, time)):
                display_value = value.isoformat()
            elif value is None:
                display_value = None
            elif value_kind in {"number", "formula"} and "%" in str(
                cell.number_format or ""
            ):
                numeric_source = cached_value if value_kind == "formula" else raw
                try:
                    percent_value = Decimal(str(numeric_source)) * Decimal(100)
                    precision = (
                        len(re.search(r"\.(0+)\s*%", str(cell.number_format)).group(1))
                        if re.search(r"\.(0+)\s*%", str(cell.number_format))
                        else 0
                    )
                    display_value = f"{percent_value:.{precision}f}%"
                except (InvalidOperation, ValueError, AttributeError):
                    display_value = str(value)
            else:
                display_value = str(value)
            item_ref = f"#/sheets/{sheet_name}/cells/{address}"
            merge_range = next(
                (
                    reference
                    for reference in merged_ranges
                    if _range_contains_cell(reference, address)
                ),
                None,
            )
            merge_anchor = merge_range.split(":", 1)[0] if merge_range else None
            cell_type = xml.get("cell_type", "")
            cells.append(
                {
                    "schema_version": 1,
                    "id": str(uuid5(REGION_NAMESPACE, f"{rep_id}:{item_ref}")),
                    "document_version_id": str(document_version_id),
                    "representation_id": rep_id,
                    "source_format": "xlsx",
                    "item_ref": item_ref,
                    "kind": "table_cell",
                    "selector": {"type": "table_cell", "row": row, "column": column},
                    "origins": [
                        {
                            "type": "xlsx_cell",
                            "sheet_id": None,
                            "sheet_name": sheet_name,
                            "cell": address,
                        }
                    ],
                    "text": display_value or "",
                    "label": f"{sheet_name}!{address}",
                    "value": display_value,
                    "display_value": display_value,
                    "raw_value": (
                        raw
                        if cell_type == "n" or formula
                        else str(cell.value) if cell.value is not None else None
                    ),
                    "formula": formula,
                    "cached_value": cached_value if formula else None,
                    "number_format": cell.number_format,
                    "date_system": date_system,
                    "merge_range": merge_range,
                    "merge_anchor": merge_anchor,
                    "value_status": value_status,
                    "value_kind": value_kind,
                }
            )
    return {
        "schema_version": 1,
        "document_version_id": str(document_version_id),
        "representation_id": rep_id,
        "sheet_name": sheet_name,
        "cell_range": cell_range,
        "cells": cells,
        "merged_ranges": merged_ranges,
        "presentation": {"styles": styles, "cell_styles": cell_styles},
        "range": {
            "row_start": min_row,
            "row_end": max_row,
            "column_start": min_col,
            "column_end": max_col,
        },
    }


def build_native_representation(path: Path, source_format: str, document_version_id: str) -> dict[str, Any]:
    if source_format == "markdown":
        return parse_markdown(path, document_version_id)
    if source_format == "docx":
        return parse_docx(path, document_version_id)
    if source_format == "xlsx":
        from openpyxl import load_workbook

        workbook = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        try:
            sheets = [{"name": sheet.title, "state": sheet.sheet_state, "max_row": max(0, int(sheet.max_row or 0)), "max_column": max(0, int(sheet.max_column or 0))}
                      for sheet in workbook.worksheets]
        finally:
            workbook.close()
        representation_id = _representation_id(document_version_id, "xlsx")
        return {"schema_version": 1, "document_version_id": str(document_version_id),
                "representation": {"id": representation_id, "kind": "indexed_native", "parser_name": "xlsx-native", "parser_version": PARSER_VERSIONS["xlsx"]},
                "source_format": "xlsx", "outline": [{"title": sheet["name"], "level": 1, **sheet} for sheet in sheets],
                "source_regions": [], "manifest": {"sheet_count": len(sheets), "sheets": sheets, "cell_reads": "on_demand"}}
    raise FileFormatError("UNSUPPORTED_FILE_TYPE")


__all__ = [
    "PARSER_VERSIONS",
    "build_native_representation",
    "parse_docx",
    "parse_markdown",
    "read_xlsx_range",
]
