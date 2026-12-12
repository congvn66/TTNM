"""Bounded, source-referenced table geometry for model context; never a second copy of cell values."""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
import hashlib
import json
import re
from importlib.resources import files
from typing import Any

from jsonschema import Draft202012Validator

MAX_TABLE_CELLS = 512
MAX_TABLES = 32
ADDRESS = re.compile(r"^\$?([A-Z]{1,3})\$?([1-9]\d{0,6})$")


def _integer(value, minimum=1, maximum=1_048_576):
    return (
        value
        if isinstance(value, int)
        and not isinstance(value, bool)
        and minimum <= value <= maximum
        else None
    )


def _address(text):
    match = ADDRESS.fullmatch(str(text).upper())
    if not match:
        return None
    column = 0
    for character in match[1]:
        column = column * 26 + ord(character) - 64
    row = int(match[2])
    return (row, column) if row <= 1_048_576 and column <= 16_384 else None


def native_table_key(region: dict) -> tuple | None:
    for origin in region.get("origins") or []:
        kind = origin.get("type")
        if (
            kind in {"docx_table_cell", "md_table_cell"}
            and _integer(origin.get("table_index"), 0) is not None
        ):
            return (kind, str(origin.get("part") or ""), origin["table_index"])
        if (
            kind == "xlsx_cell"
            and origin.get("sheet_name")
            and _address(origin.get("cell"))
        ):
            return (kind, origin["sheet_name"])
    return None


def _native_cell(region):
    key = native_table_key(region)
    if key is None or not region.get("id"):
        return None
    origin = next(item for item in region["origins"] if item.get("type") == key[0])
    if key[0] == "xlsx_cell":
        row, column = _address(origin["cell"])
    else:
        row, column = _integer(origin.get("row")), _integer(
            origin.get("column"), maximum=16_384
        )
        if row is None or column is None:
            return None
    row_span = _integer(origin.get("row_span", 1)) or 1
    column_span = _integer(origin.get("column_span", 1), maximum=16_384) or 1
    row_span = min(row_span, 1_048_576 - row + 1)
    column_span = min(column_span, 16_384 - column + 1)
    anchor = None
    merge = region.get("merge_range")
    if key[0] == "xlsx_cell" and isinstance(merge, str):
        first, _, last = merge.partition(":")
        start, end = _address(first), _address(last or first)
        if start and end and start[0] <= row <= end[0] and start[1] <= column <= end[1]:
            anchor = first.replace("$", "").upper()
            # Only the anchor has a span; covered cells remain identifiable source records.
            if (row, column) == start:
                row_span, column_span = end[0] - row + 1, end[1] - column + 1
    return key, {
        "source_id": str(region["id"]),
        "source_kind": "source_region",
        "row": row,
        "column": column,
        "row_span": row_span,
        "column_span": column_span,
        "role": "column_header" if origin.get("is_header") is True else "unknown",
        "merge_anchor": anchor,
        "header_labels": [],
    }


def _pdf_cell(evidence):
    locator = evidence.get("table_locator") or {}
    table_key = locator.get("table_region_key")
    row, column = _integer(locator.get("row_index"), 0), _integer(
        locator.get("column_index"), 0, 16_383
    )
    if (
        not table_key
        or row is None
        or column is None
        or not evidence.get("evidence_key")
    ):
        return None
    page = _integer(evidence.get("page_number"))
    if page is None:
        return None
    return ("pdf", page, str(table_key)), {
        "source_id": str(evidence["evidence_key"]),
        "source_kind": "evidence",
        "row": row + 1,
        "column": column + 1,
        "row_span": 1,
        "column_span": 1,
        "role": "value",
        "merge_anchor": None,
        # These extractor labels are context, not fabricated citations or new facts.
        "header_labels": [
            str(locator[name])[:1000]
            for name in ("row_header", "column_header")
            if locator.get(name)
        ],
    }


def _header_edges(cells):
    headers = [cell for cell in cells if cell["role"] == "column_header"]
    edges = []
    for child in headers:
        parents = [
            parent
            for parent in headers
            if parent["row"] + parent["row_span"] <= child["row"]
            and parent["column"] <= child["column"]
            and parent["column"] + parent["column_span"]
            >= child["column"] + child["column_span"]
        ]
        if parents:
            rank = lambda item: (item["row"] + item["row_span"], -item["column_span"])
            best = max(map(rank, parents))
            nearest = [item for item in parents if rank(item) == best]
            if len(nearest) == 1:
                edges.append(
                    {
                        "parent_source_id": nearest[0]["source_id"],
                        "child_source_id": child["source_id"],
                    }
                )
    return edges


def build_table_context(
    regions: list[dict],
    *,
    source_format: str,
    document_version_id: str | None = None,
    all_regions: list[dict] | None = None,
) -> dict:
    if source_format not in {"pdf", "markdown", "docx", "xlsx"}:
        raise ValueError("TABLE_SOURCE_FORMAT_UNSUPPORTED")
    parser = _pdf_cell if source_format == "pdf" else _native_cell
    available = defaultdict(set)
    for region in all_regions if all_regions is not None else regions:
        described = parser(region)
        if described:
            available[described[0]].add(described[1]["source_id"])
    groups = {}
    seen = set()
    omitted = 0
    for region in regions:
        if document_version_id and region.get("document_version_id") not in (
            None,
            document_version_id,
        ):
            raise ValueError("TABLE_SOURCE_VERSION_MISMATCH")
        described = parser(region)
        if not described:
            continue
        key, cell = described
        if cell["source_id"] in seen:
            continue
        seen.add(cell["source_id"])
        if len(seen) > MAX_TABLE_CELLS or (
            key not in groups and len(groups) >= MAX_TABLES
        ):
            omitted += 1
            continue
        groups.setdefault(key, []).append(cell)
    tables = []
    for key, cells in groups.items():
        cells.sort(key=lambda item: (item["row"], item["column"], item["source_id"]))
        scope = (
            "numeric_only"
            if source_format == "pdf"
            else "cell_window" if source_format == "xlsx" else "whole_table"
        )
        identity = json.dumps(
            [document_version_id, key], ensure_ascii=False, separators=(",", ":")
        )
        provided = {cell["source_id"] for cell in cells}
        tables.append(
            {
                "table_id": "table-"
                + hashlib.sha256(identity.encode("utf8")).hexdigest()[:24],
                "source_key": list(key),
                "cells": cells,
                "header_edges": _header_edges(cells),
                "bounds": {
                    "row_start": min(c["row"] for c in cells),
                    "column_start": min(c["column"] for c in cells),
                    "row_end": max(c["row"] + c["row_span"] - 1 for c in cells),
                    "column_end": max(
                        c["column"] + c["column_span"] - 1 for c in cells
                    ),
                },
                "coverage": {
                    "scope": scope,
                    "provided_cells": len(cells),
                    "available_cells": len(available[key]),
                    "complete": scope == "whole_table"
                    and all_regions is not None
                    and provided == available[key],
                    "header_status": (
                        "explicit"
                        if any(c["role"] == "column_header" for c in cells)
                        else (
                            "derived_labels"
                            if source_format == "pdf"
                            else "unconfirmed"
                        )
                    ),
                },
            }
        )
    return {
        "schema_version": 1,
        "source_format": source_format,
        "document_version_id": document_version_id,
        "tables": tables,
        "coverage": {
            "provided_cells": sum(len(t["cells"]) for t in tables),
            "omitted_structure_cells": omitted,
            "structure_truncated": omitted > 0,
        },
    }


@lru_cache(maxsize=1)
def _validator():
    schema = json.loads(
        files("report_qa.resources")
        .joinpath("table-context-v1.schema.json")
        .read_text(encoding="utf8")
    )
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_table_context(payload: dict) -> None:
    _validator().validate(payload)


def model_table_context(context: dict, source_ids: list[str]) -> dict:
    """Lossless model projection: reference sources by position instead of repeating UUIDs per cell."""
    indices = {key: index for index, key in enumerate(source_ids)}
    if len(indices) != len(source_ids):
        raise ValueError("TABLE_SOURCE_IDS_AMBIGUOUS")
    tables = []
    for table in context["tables"]:
        cells = []
        for cell in table["cells"]:
            if cell["source_id"] not in indices:
                raise ValueError("TABLE_SOURCE_OUTSIDE_CONTEXT")
            cells.append(
                [
                    indices[cell["source_id"]],
                    cell["row"],
                    cell["column"],
                    cell["row_span"],
                    cell["column_span"],
                    cell["role"],
                    cell["source_kind"],
                    cell["merge_anchor"],
                    cell["header_labels"],
                ]
            )
        tables.append(
            {
                "table_id": table["table_id"],
                "source_key": table["source_key"],
                "cells": cells,
                "header_edges": [
                    [
                        indices[edge["parent_source_id"]],
                        indices[edge["child_source_id"]],
                    ]
                    for edge in table["header_edges"]
                ],
                "bounds": table["bounds"],
                "coverage": table["coverage"],
            }
        )
    return {
        "schema_version": 1,
        "encoding": "source_indices_v1",
        "source_array": "sources",
        "cell_fields": [
            "source_index",
            "row",
            "column",
            "row_span",
            "column_span",
            "role",
            "source_kind",
            "merge_anchor",
            "header_labels",
        ],
        "document_version_id": context["document_version_id"],
        "source_format": context["source_format"],
        "tables": tables,
        "coverage": context["coverage"],
    }
