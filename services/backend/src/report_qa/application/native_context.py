"""AI selects coherent source blocks; budgets and known IDs are enforced by code."""

from __future__ import annotations

from collections import OrderedDict
import json

from jsonschema import ValidationError
from report_qa.application.prompt_registry import prompt_stage, validate_stage_output
from report_qa.application.table_context import (
    build_table_context,
    model_table_context,
    native_table_key,
)


class SourceSelectionError(ValueError):
    pass


def _cost(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def source_blocks(regions: list[dict]) -> list[dict]:
    grouped = OrderedDict()
    for index, region in enumerate(regions):
        if not region.get("id"):
            continue
        key = native_table_key(region)
        identity = ("table", key) if key is not None else ("source", str(region["id"]))
        grouped.setdefault(identity, []).append(index)
    blocks = []
    for number, (key, indices) in enumerate(grouped.items()):
        first = regions[indices[0]]
        origin = (first.get("origins") or [{}])[0]
        preview = [str(regions[index].get("text") or "")[:100] for index in indices[:8]]
        blocks.append(
            {
                "id": f"block-{number}",
                "kind": (
                    "table"
                    if key[0] == "table"
                    else str(first.get("kind") or "paragraph")
                ),
                "heading_path": [
                    str(title)[:240] for title in (origin.get("heading_path") or [])[:8]
                ],
                "source_count": len(indices),
                "preview": " | ".join(preview)[:900],
                "indices": indices,
            }
        )
    return blocks


def select_native_context(
    regions: list[dict],
    question: str,
    *,
    complete,
    source_view,
    history=(),
    max_chars=48_000,
    max_regions=256,
) -> tuple[list[dict], list[dict]]:
    if not regions:
        return [], [
            {
                "stage": "source_selection",
                "status": "empty",
                "selected_source_count": 0,
                "context_truncated": False,
            }
        ]
    total = sum(_cost(source_view(region)) for region in regions)
    if len(regions) <= max_regions and total <= max_chars:
        clipped = any(len(str(region.get("text") or "")) > 8000 for region in regions)
        return list(regions), [
            {
                "stage": "source_selection",
                "status": "partial" if clipped else "completed",
                "strategy": "whole_document",
                "selected_source_count": len(regions),
                "context_chars": total,
                "context_truncated": clipped,
            }
        ]
    blocks = source_blocks(regions)
    catalogue = []
    chars = 0
    for block in blocks:
        descriptor = {key: value for key, value in block.items() if key != "indices"}
        cost = _cost(descriptor)
        if chars + cost > max_chars // 2:
            break
        catalogue.append(descriptor)
        chars += cost
    allowed_blocks = {block["id"]: block for block in blocks[: len(catalogue)]}
    prompt = prompt_stage("native_source_select_v1")
    raw = complete(
        prompt.text,
        json.dumps(
            {
                "blocks": catalogue,
                "coverage": {
                    "total_blocks": len(blocks),
                    "catalogue_truncated": len(catalogue) < len(blocks),
                },
                "conversation": list(history),
                "question": question,
            },
            ensure_ascii=False,
        ),
    )
    try:
        plan = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise SourceSelectionError("SOURCE_SELECTION_INVALID_JSON") from exc
    try:
        validate_stage_output("native_source_select_v1", plan)
    except ValidationError as exc:
        raise SourceSelectionError("SOURCE_SELECTION_INVALID_SHAPE") from exc
    ids = plan.get("block_ids") if isinstance(plan, dict) else None
    if (
        not isinstance(ids, list)
        or len(ids) > 12
        or any(not isinstance(key, str) or key not in allowed_blocks for key in ids)
    ):
        raise SourceSelectionError("SOURCE_SELECTION_INVALID_IDS")
    indices = set()
    for key in dict.fromkeys(ids):
        block = allowed_blocks[key]
        indices.update(block["indices"])
        if block["kind"] == "table":
            # Preserve nearby title/unit/footnote sources as real refs, not inferred metadata.
            for index in (
                block["indices"][0] - 2,
                block["indices"][0] - 1,
                block["indices"][-1] + 1,
            ):
                if (
                    0 <= index < len(regions)
                    and native_table_key(regions[index]) is None
                ):
                    indices.add(index)
    selected = []
    used = 0
    for index in sorted(indices):
        region = regions[index]
        cost = _cost(source_view(region))
        if len(selected) >= max_regions or used + cost > max_chars:
            continue
        selected.append(region)
        used += cost
    truncated = (
        len(catalogue) < len(blocks)
        or len(selected) < len(indices)
        or any(len(str(region.get("text") or "")) > 8000 for region in selected)
    )
    return selected, [
        {
            "stage": "source_selection",
            "status": "partial" if truncated else "completed",
            "strategy": "ai_blocks",
            "selected_block_count": len(set(ids)),
            "selected_source_count": len(selected),
            "available_source_count": len(regions),
            "unread_source_count": len(regions) - len(selected),
            "omitted_selected_source_count": len(indices) - len(selected),
            "context_chars": used,
            "catalogue_truncated": len(catalogue) < len(blocks),
            "context_truncated": truncated,
            **prompt.metadata(),
        }
    ]


def bounded_model_context(
    regions,
    base_payload,
    *,
    source_view,
    source_format,
    document_version_id,
    all_regions=None,
    max_chars=48_000,
):
    """Budget the actual serialized sources + geometry + history, not just cell text."""
    original_count = len(regions)

    def build(count):
        selected = regions[:count]
        table_context = build_table_context(
            selected,
            source_format=source_format,
            document_version_id=document_version_id,
            all_regions=all_regions,
        )
        if table_context["tables"]:
            table_context = model_table_context(
                table_context, [str(region["id"]) for region in selected]
            )
        payload = {
            **base_payload,
            "coverage": {
                **base_payload.get("coverage", {}),
                "context_truncated": bool(
                    base_payload.get("coverage", {}).get("context_truncated")
                )
                or count < original_count,
            },
            "sources": [source_view(region) for region in selected],
            **({"table_context": table_context} if table_context["tables"] else {}),
        }
        return payload, len(json.dumps(payload, ensure_ascii=False))

    payload, size = build(original_count)
    if size <= max_chars:
        return (
            payload,
            list(regions),
            {
                "stage": "context_budget",
                "status": "completed",
                "model_input_chars": size,
                "omitted_source_count": 0,
                "context_truncated": False,
            },
        )
    low, high = 0, original_count
    while low < high:
        middle = (low + high + 1) // 2
        _, candidate_size = build(middle)
        if candidate_size <= max_chars:
            low = middle
        else:
            high = middle - 1
    if not low:
        raise SourceSelectionError("SOURCE_CONTEXT_OVER_BUDGET")
    payload, size = build(low)
    return (
        payload,
        list(regions[:low]),
        {
            "stage": "context_budget",
            "status": "partial",
            "model_input_chars": size,
            "omitted_source_count": original_count - low,
            "context_truncated": True,
        },
    )
