"""Question-scoped grounded answers for non-PDF source representations.

Retrieval narrows the material sent to the model. The model may only cite IDs
provided by the server; each quote is checked against the exact persisted
source region before an answer is accepted. Numeric transformations are
deliberately rejected here until native values are wired to the revision graph
and deterministic calculation contract.
"""

from __future__ import annotations

import json
import re
import time
from types import SimpleNamespace
from typing import Any

from report_qa.api.ai_provider import ProviderError, planner_client
from report_qa.application.ai_observability import observed_completion
from report_qa.application.document_assistant import (
    answer_timeout_seconds,
    with_time_budget,
)
from report_qa.application.file_formats import FileFormatError
from report_qa.application.prompt_registry import answer_prompt, prompt_bundle
from report_qa.application.native_context import (
    SourceSelectionError,
    bounded_model_context,
    select_native_context,
)
from report_qa.application.conversation_context import bounded_conversation
from report_qa.application.native_document import read_xlsx_range
from report_qa.application.native_claims import validate_native_claims
from report_qa.application.source_contract import (
    validate_source_citation,
    validate_source_region,
)

MAX_CONTEXT_CHARS = 48_000
MAX_CONTEXT_CELLS = 256
_CALCULATION = re.compile(
    r"\b(tính tổng|cộng lại|tính trung bình|trung bình cộng|chênh lệch bao nhiêu|hiệu số|tăng bao nhiêu(?:\s*%| phần trăm)?|giảm bao nhiêu(?:\s*%| phần trăm)?|phần trăm thay đổi|xếp hạng theo số liệu|calculate the total|sum these|average these|percentage change|rank by value)\b",
    re.I,
)


def _parse_object(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ProviderError(
            "AI_PROVIDER_BAD_RESPONSE", "AI trả về dữ liệu không phải JSON hợp lệ"
        ) from exc
    if not isinstance(value, dict):
        raise ProviderError(
            "AI_PROVIDER_BAD_RESPONSE", "AI trả về cấu trúc câu trả lời không hợp lệ"
        )
    return value


def _label(region: dict[str, Any]) -> str:
    origins = region.get("origins") or []
    origin = origins[0] if origins else {}
    kind = origin.get("type")
    if kind == "xlsx_cell":
        return f"{origin.get('sheet_name')}!{origin.get('cell')}"
    if kind == "xlsx_range":
        return f"{origin.get('sheet_name')}!{origin.get('range')}"
    if kind == "md_span":
        return f"Dòng {origin.get('line_start')}–{origin.get('line_end')}"
    if kind == "docx_block":
        return f"Đoạn Word {origin.get('paragraph_index')}"
    if kind == "docx_table_cell":
        return f"Bảng {origin.get('table_index', 0) + 1} · hàng {origin.get('row')} · cột {origin.get('column')}"
    return str(region.get("label") or "Nguồn tài liệu")


def _workbook_context_item(region: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_region_id": str(region.get("id") or ""),
        "label": _label(region),
        "text": str(region.get("text") or "")[:8_000],
        **{
            field: region[field]
            for field in (
                "raw_value",
                "number_format",
                "formula",
                "cached_value",
                "value_status",
                "value_kind",
                "date_system",
                "merge_range",
                "merge_anchor",
            )
            if field in region
        },
    }


def _question_names_sheet(question: str, sheet_name: Any) -> bool:
    name = str(sheet_name or "").strip()
    return bool(name) and bool(
        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, flags=re.IGNORECASE)
    )


def _read_workbook_ranges(
    question: str,
    artifact: dict[str, Any],
    path,
    document_version_id: str,
    *,
    client=None,
    history=None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    client = client or planner_client()
    if client is None:
        raise ProviderError(
            "AI_NOT_CONFIGURED", "Chưa cấu hình AI provider để đọc bảng tính"
        )
    manifest = artifact.get("manifest") or {}
    sheets = manifest.get("sheets") or []
    # Do not disclose names or dimensions of hidden sheets to an external
    # provider unless the user explicitly names that sheet in this question.
    # The authoritative check below is repeated after the model proposes a
    # range; this filter only narrows the prompt sent to the provider.
    requested_sheets = [
        item
        for item in sheets
        if isinstance(item, dict)
        and (
            item.get("state", "visible") == "visible"
            or _question_names_sheet(question, item.get("name"))
        )
    ]
    request = {
        "question": question,
        "conversation": history or [],
        "sheets": [
            {
                "name": item.get("name"),
                "visible": item.get("state", "visible") == "visible",
                "max_row": item.get("max_row"),
                "max_column": item.get("max_column"),
            }
            for item in requested_sheets
        ],
        "limit": "Tối đa 3 vùng, mỗi vùng không quá 64 hàng × 16 cột. Câu hỏi không nêu ô vẫn có thể đọc vùng tiêu đề mở đầu của sheet được phép; chỉ trả ranges rỗng khi không xác định được sheet được phép phù hợp.",
    }
    raw = client.complete(
        prompt_bundle("native_range_v2").text,
        json.dumps(request, ensure_ascii=False),
    )
    plan = _parse_object(raw)
    selected: list[dict[str, Any]] = []
    seen_region_ids: set[str] = set()
    rejected_hidden_sheets = 0
    candidates = plan.get("ranges") if isinstance(plan.get("ranges"), list) else []
    sheet_by_name = {
        str(item.get("name") or ""): item for item in sheets if isinstance(item, dict)
    }
    ignored_range_count = max(0, len(candidates) - 3)
    invalid_range_count = 0
    unavailable_sheet_count = 0
    unreadable_range_count = 0
    duplicate_range_count = 0
    seen_ranges: set[tuple[str, str]] = set()
    ranges_read: list[dict[str, str]] = []
    for candidate in candidates[:3]:
        if not isinstance(candidate, dict):
            invalid_range_count += 1
            continue
        sheet = str(candidate.get("sheet") or "")
        cell_range = str(candidate.get("range") or "")
        sheet_info = sheet_by_name.get(sheet)
        if not sheet or not cell_range:
            invalid_range_count += 1
            continue
        range_key = (sheet.casefold(), cell_range.replace("$", "").upper())
        if range_key in seen_ranges:
            duplicate_range_count += 1
            continue
        seen_ranges.add(range_key)
        if sheet_info is None:
            unavailable_sheet_count += 1
            continue
        # Hidden sheets are excluded unless the user named that sheet. The model
        # cannot silently expand the requested scope into hidden workbook data.
        is_visible = sheet_info.get("state", "visible") == "visible"
        if not is_visible and not _question_names_sheet(question, sheet):
            rejected_hidden_sheets += 1
            continue
        try:
            result = read_xlsx_range(path, document_version_id, sheet, cell_range)
        except FileFormatError:
            unreadable_range_count += 1
            continue
        ranges_read.append({"sheet": sheet, "range": cell_range})
        for cell in result["cells"]:
            region_id = str(cell.get("id") or "")
            if region_id and region_id not in seen_region_ids:
                selected.append(cell)
                seen_region_ids.add(region_id)
    bounded: list[dict[str, Any]] = []
    context_chars = 0
    omitted_empty_cells = 0
    omitted_budget_cells = 0
    truncated_text_cells = 0
    for cell in selected:
        if cell.get("value_status") == "empty" and not cell.get("formula"):
            omitted_empty_cells += 1
            continue
        if len(str(cell.get("text") or "")) > 8_000:
            truncated_text_cells += 1
        context_item = _workbook_context_item(cell)
        cost = len(json.dumps(context_item, ensure_ascii=False, separators=(",", ":")))
        if (
            len(bounded) >= MAX_CONTEXT_CELLS
            or context_chars + cost > MAX_CONTEXT_CHARS
        ):
            omitted_budget_cells += 1
            continue
        bounded.append(cell)
        context_chars += cost
    selected = bounded
    context_truncated = bool(
        omitted_budget_cells
        or truncated_text_cells
        or ignored_range_count
        or invalid_range_count
        or unavailable_sheet_count
        or unreadable_range_count
        or rejected_hidden_sheets
    )
    selection_status = (
        "partial" if context_truncated else "completed" if selected else "empty"
    )
    return selected, [
        {
            "stage": "source_selection",
            "status": selection_status,
            "ranges": ranges_read,
            "selected_cell_count": len(selected),
            "omitted_empty_cell_count": omitted_empty_cells,
            "omitted_budget_cell_count": omitted_budget_cells,
            "context_chars": context_chars,
            "truncated_text_cell_count": truncated_text_cells,
            "ignored_range_count": ignored_range_count,
            "invalid_range_count": invalid_range_count,
            "unavailable_sheet_count": unavailable_sheet_count,
            "unreadable_range_count": unreadable_range_count,
            "duplicate_range_count": duplicate_range_count,
            "context_truncated": context_truncated,
            "rejected_hidden_sheet_count": rejected_hidden_sheets,
            "provider": client.mode,
            "model": client.model,
            **prompt_bundle("native_range_v2").metadata(),
        }
    ]


def answer_native_document(
    question: str,
    artifact: dict[str, Any],
    *,
    source_format: str,
    source_path=None,
    document_version_id: str | None = None,
    trace_id: str | None = None,
    history: list[dict] | None = None,
) -> dict[str, Any]:
    deadline = time.monotonic() + answer_timeout_seconds()
    history = bounded_conversation(history, max_chars=MAX_CONTEXT_CHARS // 4)
    client = None

    def answer_client():
        provider = planner_client()
        if provider is None:
            raise ProviderError(
                "AI_NOT_CONFIGURED", "Chưa cấu hình AI provider để trả lời tài liệu"
            )
        logged, _ = observed_completion(
            provider.complete,
            trace_id=trace_id,
            provider=f"{provider.mode}/{provider.model}",
        )
        # Range selection and generation share this one deadline/client.
        return SimpleNamespace(
            mode=provider.mode,
            model=provider.model,
            complete=with_time_budget(logged, max(0, deadline - time.monotonic())),
        )

    if _CALCULATION.search(question):
        return {
            "status": "unsupported_operation",
            "answer": "Tôi đã xác định đây là yêu cầu tổng hợp hoặc tính toán. Luồng tính toán cho tài liệu này chưa được bật, nên tôi chưa đưa ra con số kết quả. Bạn có thể hỏi giá trị được ghi tại một mục hoặc ô cụ thể.",
            "evidence": [],
            "trace": [
                {"stage": "question_scope", "status": "needs_calculation_contract"}
            ],
        }
    if source_format == "xlsx":
        if source_path is None or not document_version_id:
            raise ValueError("XLSX_SOURCE_CONTEXT_REQUIRED")
        client = answer_client()
        regions, trace = _read_workbook_ranges(
            question,
            artifact,
            source_path,
            document_version_id,
            client=client,
            history=history,
        )
    else:

        def select_complete(system, user):
            nonlocal client
            client = client or answer_client()
            return client.complete(system, user)

        try:
            regions, trace = select_native_context(
                list(artifact.get("source_regions") or []),
                question,
                complete=select_complete,
                history=(history or [])[-8:],
                max_chars=MAX_CONTEXT_CHARS,
                source_view=lambda item: {
                    "source_region_id": str(item.get("id") or ""),
                    "label": _label(item),
                    "text": str(item.get("text") or "")[:8000],
                },
            )
        except SourceSelectionError as exc:
            raise ProviderError(
                "AI_PROVIDER_BAD_RESPONSE", "AI chưa chọn được phạm vi nguồn hợp lệ"
            ) from exc
    if not regions:
        return {
            "status": "not_found",
            "answer": "Tôi chưa tìm thấy đoạn nguồn phù hợp trong tài liệu.",
            "evidence": [],
            "trace": [*trace, {"stage": "source_retrieval", "status": "empty"}],
        }
    for region in regions:
        validate_source_region(region)

    client = client or answer_client()

    def source_view(item):
        return (
            _workbook_context_item(item)
            if source_format == "xlsx"
            else {
                "source_region_id": str(item["id"]),
                "label": _label(item),
                "text": str(item.get("text") or "")[:8000],
            }
        )

    base_payload = {
        "question": question,
        "conversation": (history or [])[-8:],
        "coverage": {
            "context_truncated": any(
                (event.get("context_truncated") for event in trace)
            ),
            "unread_source_count": next(
                (
                    event.get("unread_source_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "ranges_read": next(
                (
                    event.get("ranges", [])
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                [],
            ),
            "selected_cell_count": next(
                (
                    event.get("selected_cell_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "omitted_empty_cell_count": next(
                (
                    event.get("omitted_empty_cell_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "omitted_budget_cell_count": next(
                (
                    event.get("omitted_budget_cell_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "ignored_range_count": next(
                (
                    event.get("ignored_range_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "invalid_range_count": next(
                (
                    event.get("invalid_range_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "unavailable_sheet_count": next(
                (
                    event.get("unavailable_sheet_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "unreadable_range_count": next(
                (
                    event.get("unreadable_range_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
            "rejected_hidden_sheet_count": next(
                (
                    event.get("rejected_hidden_sheet_count", 0)
                    for event in trace
                    if event.get("stage") == "source_selection"
                ),
                0,
            ),
        },
    }
    try:
        model_payload, regions, budget_event = bounded_model_context(
            regions,
            base_payload,
            source_view=source_view,
            source_format=source_format,
            document_version_id=document_version_id,
            all_regions=(
                artifact.get("source_regions")
                if source_format in {"docx", "markdown"}
                else None
            ),
            max_chars=MAX_CONTEXT_CHARS,
        )
    except SourceSelectionError as exc:
        raise ProviderError(
            "AI_CONTEXT_TOO_LARGE", "Phạm vi nguồn vượt giới hạn trả lời trong một lượt"
        ) from exc
    trace.append(budget_event)
    allowed = {str(item["id"]): item for item in regions}
    model_context = model_payload["sources"]
    visible_text = {
        item["source_region_id"]: " ".join(item["text"].split())
        for item in model_context
    }
    selected_prompt = answer_prompt("native")
    repair_feedback = None
    for validation_attempt in range(2):
        request_payload = {
            **model_payload,
            **({"validation_feedback": repair_feedback} if repair_feedback else {}),
        }
        answer_payload = _parse_object(
            client.complete(
                selected_prompt.text, json.dumps(request_payload, ensure_ascii=False)
            )
        )
        validated = validate_native_claims(
            answer_payload,
            allowed,
            visible_text,
            source_format=source_format,
            document_version_id=document_version_id,
            label=_label,
        )
        if not validated["rejected"]:
            break
        repair_feedback = {
            "errors": validated["rejected"],
            "instruction": "Giữ và trả đầy đủ các ý đã được hỏi. Sửa trích dẫn về đúng từng source_region_id/quote đã cho; thông tin ở nhiều ô thì dẫn từng ô riêng. Không chỉ giữ một câu đếm/tóm tắt để tránh lỗi. Trả lại toàn bộ JSON sections/claims.",
        }
    accepted_sections = validated["sections"]
    citations = validated["evidence"]
    answer_lines: list[str] = []
    for section in accepted_sections:
        if section["heading"]:
            answer_lines.append(f"### {section['heading']}")
        answer_lines.extend(f"- {claim['text']}" for claim in section["claims"])
        answer_lines.append("")
    answer = "\n".join(answer_lines).strip()[:12_000]
    raw_warnings = answer_payload.get("warnings")
    if not isinstance(raw_warnings, list):
        raw_warnings = []
    warnings = [
        str(item).strip()[:400] for item in raw_warnings[:8] if str(item).strip()
    ]
    if validated["rejected"]:
        warnings.insert(
            0,
            "Một phần câu trả lời chưa xác minh được nguồn sau khi thử lại. Phần dưới chỉ gồm nội dung đã xác minh.",
        )
    if any(event.get("context_truncated") for event in trace):
        warnings.insert(
            0,
            "Một phần nguồn vượt giới hạn đọc trong lượt này; câu trả lời chỉ dựa trên nội dung đã gửi cho trợ lý.",
        )
    if not answer:
        raise ProviderError(
            "AI_PROVIDER_BAD_RESPONSE", "AI không trả về nội dung câu trả lời"
        )
    if not citations:
        raise ProviderError(
            "AI_UNSUPPORTED_EVIDENCE",
            "Không xác minh được trích dẫn về đúng nội dung nguồn",
        )
    cited_region_ids = list(
        dict.fromkeys(item["source_region_id"] for item in citations)
    )
    cited_regions = [
        allowed[region_id] for region_id in cited_region_ids if region_id in allowed
    ]
    return {
        "status": "completed",
        "answer": answer,
        "sections": accepted_sections,
        "warnings": warnings,
        "evidence": citations,
        "source_regions": cited_regions,
        "trace": [
            *trace,
            {
                "stage": "answer_generation",
                "status": "completed",
                "provider": client.mode,
                "model": client.model,
                **selected_prompt.metadata(),
            },
            {
                "stage": "citation_validation",
                "status": "completed",
                "citation_count": len(citations),
                "rejected_claim_count": len(validated["rejected"]),
                "repaired_row_citation_count": validated["repaired_citations"],
                "validation_attempts": validation_attempt + 1,
            },
        ],
    }


__all__ = ["answer_native_document"]
