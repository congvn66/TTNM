"""Persist document-aware assistant answers using the local session runtime."""

import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from uuid import uuid4

from report_qa.api.ai_provider import MAX_ANSWER_CHARS, ProviderError, planner_client
from report_qa.application.ai_observability import observed_completion
from report_qa.application.conversation_context import history_for_document
from report_qa.application.table_context import build_table_context
from report_qa.api.number_input import document_number_locale
from report_qa.api.session_storage import (
    catalog_lock,
    document_path,
    extraction_path,
    save_catalog,
    utc_now,
)
from report_qa.application.chart_tool import CHART_READER_VERSION, current_chart_reads, read_chart_region
from report_qa.application.document_assistant import (
    answer_timeout_seconds,
    data_rows,
    evidence_label,
    named_pages,
    page_relevance,
    result_rows,
    run_assistant,
    stated_quantities,
    with_time_budget,
)
from report_qa.application.python_calculator import run_calculation
from report_qa.application.extraction_contract import validate_extraction_batch
from report_qa.application.text_evidence import quote_bbox, quote_boxes
from report_qa.application.pdf_source_text import broken_text_score, repair_pdf_pages
from report_qa.application.text_safety import storable

MAX_CONTEXT_CHARS = 300_000
DEFAULT_READ_AHEAD_WAIT_SECONDS = 300


def read_ahead_wait_seconds() -> float:
    """How long a question trusts a chart's "being read" marker before reading the chart itself."""
    try:
        return max(0.0, float(os.getenv("CHART_PREFETCH_WAIT_SECONDS", "") or DEFAULT_READ_AHEAD_WAIT_SECONDS))
    except ValueError:
        return DEFAULT_READ_AHEAD_WAIT_SECONDS


def read_ahead_overdue(record: dict, now: datetime | None = None) -> bool:
    """A "being read" marker older than the wait: its worker died, the job was cancelled, or it is stuck in the queue."""
    try:
        queued_at = datetime.fromisoformat(str(record.get("created_at")))
    except ValueError:
        return True
    if queued_at.tzinfo is None:
        queued_at = queued_at.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - queued_at).total_seconds() > read_ahead_wait_seconds()


def needs_reading(record: dict | None) -> bool:
    """Whether a question must read the chart now instead of reusing the stored record.

    A failed read (provider 429/503, or a read-ahead that gave up) is read
    again: storing it for good left the chart unreadable forever. A read
    whose visual check failed repeats only the check, reusing its raw table.
    """
    if record is None:
        return True
    status = record.get("status")
    if status == "processing":
        return read_ahead_overdue(record)
    if status == "failed":
        return True
    return bool(record.get("visual_check_error") and record.get("raw_output"))


def _size(value) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _model_view(context) -> dict:
    """What the model is sent about the document (the payload's document part)."""
    return {"pages": context["pages"], "data": data_rows(context["evidences"]),
            "chart_regions": context["chart_regions"], "history": context["history"]}


def fit_context(context: dict, question: str, budget: int = MAX_CONTEXT_CHARS) -> dict:
    """The whole document when it fits the budget; otherwise as much of it as fits.

    First the oldest history turns are dropped. If the document is still too
    large, the last exchange (two turns) is kept, so a follow-up keeps its
    context, and the most relevant pages are sent whole in the room left,
    each with its Data rows and chart regions: pages the question names
    first, then the others by page_relevance (ties in page order), each page
    taken while it fits. The model is told which pages were left out.
    """
    # Each part is measured once: a 250-page document has tens of thousands of rows.
    data = data_rows(context["evidences"])
    tables = build_table_context(context["evidences"], source_format="pdf", document_version_id=context.get("document_version_id"))
    document_size = _size({"pages": context["pages"], "data": data, "chart_regions": context["chart_regions"], **({"table_context": tables} if tables["tables"] else {}), "history": []})
    history = list(context["history"])
    while history and document_size + _size(history) > budget:
        history.pop(0)
    if document_size + _size(history) <= budget:
        return context if len(history) == len(context["history"]) else {**context, "history": history}
    scores = page_relevance(context["pages"], question, context["history"])
    named = named_pages(question)
    recent = context["history"][-2:]
    room = budget - _size({"pages": [], "data": [], "chart_regions": [], "history": recent,
                           "omitted_pages": [p["page"] for p in context["pages"]]})
    rows_by_page, charts_by_page, evidence_by_page = defaultdict(list), defaultdict(list), defaultdict(list)
    for evidence in context["evidences"]:
        evidence_by_page[evidence["page_number"]].append(evidence)
    structure_cost = {}
    for page, rows in evidence_by_page.items():
        table_context = build_table_context(rows, source_format="pdf", document_version_id=context.get("document_version_id"))
        structure_cost[page] = _size({"table_context": table_context}) if table_context["tables"] else 0
    for row in data:
        rows_by_page[row["page"]].append(row)
    for region in context["chart_regions"]:
        charts_by_page[region.get("page_number")].append(region)
    kept = set()
    for page in sorted(context["pages"], key=lambda p: (p["page"] not in named, -scores[p["page"]], p["page"])):
        cost = _size(page) + _size(rows_by_page[page["page"]]) + _size(charts_by_page[page["page"]]) + structure_cost.get(page["page"], 0) + 3  # separators between items
        if cost <= room:
            room -= cost
            kept.add(page["page"])
    return {
        **context,
        "pages": [p for p in context["pages"] if p["page"] in kept],
        "evidences": [e for e in context["evidences"] if e["page_number"] in kept],
        "chart_regions": [r for r in context["chart_regions"] if r.get("page_number") in kept],
        "history": recent,
        "omitted_pages": [p["page"] for p in context["pages"] if p["page"] not in kept],
    }


def with_chart_batches(document, extraction):
    """Base Docling evidence plus every on-demand chart batch, newest first.

    The rows are those of the inputs, not copies: neither is changed.
    """
    evidences = list(extraction["evidence_batch"]["evidences"])
    seen = {e["evidence_key"] for e in evidences}
    for record in reversed(current_chart_reads(document)):
        for e in record["evidence_batch"]["evidences"]:
            if e["evidence_key"] not in seen:
                evidences.append(e)
                seen.add(e["evidence_key"])
    return {**extraction, "evidence_batch": {**extraction["evidence_batch"], "evidences": evidences}}


def _citation(evidence):
    return {
        "kind": "data",
        "page": evidence["page_number"],
        "bbox": evidence["bbox"],
        "evidence_key": evidence["evidence_key"],
        "evidence_revision_id": evidence.get("current_revision_id"),
        "method_label": evidence["method_label"],
        "label": evidence_label(evidence),
        "value": evidence.get("numeric_value"),
        "raw_text": evidence.get("raw_text"),
        "data_status": evidence.get("data_status"),
    }


def _quote_citation(pdf_path, source):
    try:
        boxes = quote_boxes(pdf_path, source["page"], source["quote"])
        bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None
    except (ImportError, OSError, RuntimeError, ValueError):
        boxes, bbox = [], None  # the viewer still highlights by matching the quote text
    return {"kind": "text", "page": source["page"], "boxes": boxes, "bbox": bbox, "quote": source["quote"], "match": source["match"]}


def quoted_rows(sources, evidences, locale=None):
    """Data rows a quote states: same page, and every quantity of the row's printed text is a quantity of the quote.

    Quantities are compared as values read in the document's number format
    ("1250" is "1.250"), a percent only with a percent; years and other
    periods are not quantities, so a row "2023" is never a quote's input.
    """
    rows = []
    for source in sources:
        quoted = stated_quantities(source["quote"], locale)
        rows += [
            e for e in evidences
            if e["page_number"] == source["page"] and (printed := stated_quantities(e.get("raw_text"), locale))
            and quoted.issuperset(printed)
        ]
    return rows


def _display(value):
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)


def _formula(record, by_key):
    """One executed script: code, the Data rows it read and its output."""
    result = record["result"]
    inputs = [by_key[k] for k in result.get("used_evidence_keys", []) if k in by_key]
    return {
        "name": "Python",
        "expression": record["code"],
        "substitution": record["explanation"],
        "result": _display(result["result"]),
        # [{label, name, value, source_keys}]: label is the Data row's label when the value is that row's value, else name.
        "result_rows": result.get("result_rows") or [],
        "unit": None,
        "stdout": result.get("stdout") or "",
        "manual_numbers": result.get("manual_numbers") or [],
        "inputs": [
            {
                "evidence_key": e["evidence_key"],
                "label": evidence_label(e),
                "value": e.get("numeric_value"),
                "page": e["page_number"],
                "bbox": e["bbox"],
            }
            for e in inputs
        ],
        "calculation": {"status": "succeeded", "computed_result": _display(result["result"]), "unit": None},
    }


# How a script reads a cell: value('ev-…') or value( "ev-…" ). Used only to show the swapped script.
_VALUE_CALL = re.compile(r"""value\(\s*(['"])([^'"]+)\1\s*\)""")


def recalculate(formula, by_key, swap):
    """Run an answer's stored script again on today's numbers, with some cells swapped for others.

    ``swap`` maps a key the script reads to the key to read instead. The
    runner swaps inside value(), so the script text is never rewritten for
    running and a key read through a list or a loop swaps too. The script is
    the stored one, never code from the caller. Nothing is saved.
    """
    code = formula.get("expression") or ""
    if "value(" not in code:
        raise ValueError("FORMULA_NOT_RECALCULABLE")
    if any(new not in by_key for new in swap.values()):
        raise ValueError("FORMULA_SWAP_INVALID")
    result = run_calculation(code, by_key, swap)
    if result["status"] != "succeeded":
        return {"status": "failed", "error": result.get("error") or "Calculation failed"}
    # A swap of a cell the script never reads changed nothing: say so instead of returning the old result.
    if set(swap) - set(result.get("swapped_keys", [])):
        raise ValueError("FORMULA_SWAP_INVALID")
    result["result_rows"] = result_rows(result["result_rows"], by_key)
    # The script as it ran, for the formula shown to the reader.
    shown = _VALUE_CALL.sub(lambda match: f"value({match.group(1)}{swap.get(match.group(2), match.group(2))}{match.group(1)})", code)
    return {"status": "succeeded", "formula": _formula({"code": shown, "explanation": formula.get("substitution") or "", "result": result}, by_key)}


def extraction_marker(document):
    """Changes whenever a re-run archives the extraction an answer may have read."""
    return len(document.get("extraction_history") or [])


def flag_if_inputs_changed(document, assistant, marker):
    """Mark an answer stale if its inputs changed while it was being made. Call under catalog_lock."""
    inputs = assistant.get("answer_inputs") or []
    if not inputs:
        return
    items = (document.get("evidence_state") or {}).get("items", {})
    edited = any(
        item.get("evidence_revision_id") is not None
        and item["evidence_key"] in items
        and items[item["evidence_key"]]["current_revision_id"] != item["evidence_revision_id"]
        for item in inputs
    )
    if edited or extraction_marker(document) != marker:
        assistant["needs_update"] = True


def _calculation_summary(calculations):
    if not calculations:
        return ""
    if any(record["result"].get("manual_numbers") for record in calculations):
        return "Phép tính được chạy bằng script Python; có số được gõ tay trong script, không lấy từ bảng Dữ liệu."
    return "Phép tính được chạy bằng script Python trên giá trị hiện tại của bảng Dữ liệu."


NO_DATA_WARNING = "Báo cáo để trống (—) ở một số ô được dùng."


def _history(session, document_id):
    return history_for_document(session, document_id, max_chars=MAX_ANSWER_CHARS)


def answer_document(
    session, document, question, trace_id, trace, catalog, *,
    overlay, snapshot, complete=None, load_extraction=None, resolve_pdf=None, save=None, persist_chart=None,
    record=True, max_steps=7, drop_untraced_on_last_step=True,
):
    """Answer with the tools assistant and persist the exchange.

    With record=False the answer is returned but not added to the chat (the
    document overview uses this).

    The caller injects storage: local JSON by default, or PostgreSQL/R2 through
    load_extraction, resolve_pdf, save and persist_chart.
    """
    marker = extraction_marker(document)
    load_extraction = load_extraction or (lambda name: json.loads(extraction_path(name).read_text(encoding="utf-8")))
    resolve_pdf = resolve_pdf or document_path
    save = save or save_catalog
    client = planner_client() if complete is None else None
    if complete is None and client is None:
        raise ProviderError("AI_NOT_CONFIGURED", "Document assistant requires an AI provider")
    # One time budget covers the whole answer: model calls, chart checks and DePlot reads (with_time_budget).
    logged_complete,event_sink = observed_completion(complete or client.complete,trace_id=trace_id,
                                                    provider=f"{client.mode}/{client.model}" if client else "injected")
    complete = with_time_budget(logged_complete,answer_timeout_seconds())
    extraction = load_extraction(document["extraction_name"])
    unstored_keys = set()
    current = overlay(document, with_chart_batches(document, extraction))
    # Only verified reads count as available data. A background read still
    # processing remains read=false so the assistant can report its status.
    read_regions = {
        r.get("chart_region_key")
        for r in current_chart_reads(document)
        if r.get("status") == "completed" and not r.get("visual_check_error")
    }
    # Full text, current numeric values and readable chart regions.
    context = {
        "document_version_id": str(document.get("version_id") or document["id"]),
        "pages": current["pages"],
        "evidences": current["evidence_batch"]["evidences"],
        "chart_regions": [
            {**region, "read": region["chart_region_key"] in read_regions}
            for region in current.get("chart_regions", [])
        ],
        "history": _history(session, document["id"]),
        # Answer numbers are read in the document's number format (not sent to the model).
        "number_locale": document_number_locale(current),
    }
    pdf_path = None
    # Decoder quality and answer quality are separate gates. Opt in until
    # multi-column label/value associations pass live evaluation.
    if os.getenv("REPORT_QA_PDF_UNICODE_FALLBACK", "0") == "1" and any(broken_text_score(str(page.get("text") or "")) for page in context["pages"]):
        pdf_path = resolve_pdf(document["storage_name"])
        context["pages"], text_event = repair_pdf_pages(pdf_path, context["pages"])
        trace.append(text_event)
        event_sink(text_event)
    context = fit_context(context, question)
    trace.append({
        "stage": "ai_context",
        "status": "ready",
        "at": utc_now(),
        "pages": len(context["pages"]),
        "numeric_values": len(context["evidences"]),
        "chart_regions": len(context["chart_regions"]),
        "omitted_pages": context.get("omitted_pages", []),
        "provider": f"{client.mode}/{client.model}" if client else "injected",
    })

    def chart_tool(key):
        # Reuse a completed read, but not one whose visual check failed (e.g.
        # provider HTTP 503): caching that left every value of the chart
        # unverified for good. DePlot's own output is cached on disk, so a
        # retry only repeats the visual check.
        cached = next(
            (
                r for r in reversed(current_chart_reads(document))
                if r.get("chart_region_key") == key
            ),
            None,
        )
        if cached is not None and cached.get("status") == "processing" and not read_ahead_overdue(cached):
            return {
                "status": "processing",
                "evidences": [],
                "warnings": (cached.get("evidence_batch") or {}).get("warnings") or [
                    {"message": "Biểu đồ đang được xử lý nền. Hãy thử lại sau."}
                ],
                "all_evidences": context["evidences"],
            }
        if needs_reading(cached):
            complete.check()  # DePlot cannot be stopped once started: start it only while time is left
            region = next(r for r in context["chart_regions"] if r["chart_region_key"] == key)
            result = storable(read_chart_region(
                resolve_pdf(document["storage_name"]),
                region,
                document.get("version_id") or document["id"],
                f"tools:{key}",
                complete=complete,
                # A failed visual check may be retried, but never rerun the
                # expensive DePlot inference when its raw table is cached.
                **({"predictor": lambda _image: cached["raw_output"]} if cached is not None and cached.get("raw_output") else {}),
            ))
            validate_extraction_batch(result["evidence_batch"])
            # Persist chart values immediately so the Data drawer shows them,
            # even if a later model request fails.
            if persist_chart is not None:
                persist_chart(result, key)
            if persist_chart is not None and result.get("visual_check_error"):
                unstored_keys.update(e["evidence_key"] for e in result["evidence_batch"]["evidences"])
            with catalog_lock:
                document.setdefault("chart_extractions", []).append({**result, "reader_version": CHART_READER_VERSION, "chart_region_key": key, "created_at": utc_now(), "document_run_id": extraction["evidence_batch"].get("extraction_run_id")})
            if persist_chart is None:
                save(catalog)
        else:
            result = cached
        refreshed = overlay(document, with_chart_batches(document, extraction))
        batch_keys = {e["evidence_key"] for e in result["evidence_batch"]["evidences"]}
        sent_pages = {p["page"] for p in context["pages"]}
        return {
            "status": result["status"],
            "evidences": [e for e in refreshed["evidence_batch"]["evidences"] if e["evidence_key"] in batch_keys],
            "warnings": result["evidence_batch"]["warnings"],
            "all_evidences": [e for e in refreshed["evidence_batch"]["evidences"] if e["page_number"] in sent_pages],
        }

    result = run_assistant(question, context, complete=complete, read_chart=chart_tool, max_steps=max_steps,
                           drop_untraced_on_last_step=drop_untraced_on_last_step, event_sink=event_sink)
    by_key = {e["evidence_key"]: e for e in context["evidences"]}
    used = [by_key[k] for k in result["evidence_keys"]]
    pdf_path = pdf_path or resolve_pdf(document["storage_name"])
    citations = [_quote_citation(pdf_path, source) for source in result["sources"]]
    citations += [_citation(e) for e in used]
    citations += [
        {"kind": "page", "page": page, "bbox": None}
        for page in result["pages"]
        if page not in {c["page"] for c in citations}
    ]
    structured = {
        "presentation": "document_assistant",
        "answer": result["answer"],
        "summary": _calculation_summary(result["calculations"]),
        "sections": [],
        "formulas": [_formula(record, by_key) for record in result["calculations"]],
        "tables": [],
        "claims": [],
        # Numbers that may be misread are flagged per number on the page and in the answer;
        # the one answer-level warning is a cited cell the report leaves empty.
        "warnings": [NO_DATA_WARNING] if result["no_data_keys"] else [],
        "cited_pages": sorted({c["page"] for c in citations}),
        "evidence": citations,
        "not_found": result["not_found"],
        "options": result["options"],
    }
    now = utc_now()
    assistant = {
        "id": str(uuid4()),
        "role": "assistant",
        "body": result["answer"],
        "document_id": document["id"],
        "created_at": now,
        "mode": f"ai:{client.mode}" if client else "ai:injected",
        "trace_id": trace_id,
        "citations": citations,
        "structured_answer": structured,
        "answer_inputs": [
            {
                "evidence_key": e["evidence_key"],
                "evidence_revision_id": None if e["evidence_key"] in unstored_keys else e.get("current_revision_id"),
                "value": e["numeric_value"],
                "page_number": e["page_number"],
                "bbox": e["bbox"],
            }
            for e in {e["evidence_key"]: e for e in used + quoted_rows(result["sources"], context["evidences"],
                                                                      context.get("number_locale"))}.values()
        ],
        "tool_calculations": result["calculations"],
        "tool_results": result["tool_results"],
    }
    snapshot(assistant)
    trace.extend({**event, "at": utc_now()} for event in result["trace"])
    trace.append({"stage": "persistence", "status": "committed", "at": utc_now(), "assistant_message_id": assistant["id"]})
    assistant["trace"] = trace
    if not record:
        return {"assistant_message": storable(assistant), "trace_id": trace_id}
    user = {"id": str(uuid4()), "role": "user", "body": question, "document_id": document["id"], "created_at": now}
    user, assistant = storable(user), storable(assistant)
    with catalog_lock:
        flag_if_inputs_changed(document, assistant, marker)
        session["messages"].extend([user, assistant])
        session["updated_at"] = now
    try:
        save(catalog)
    except Exception:
        # Not stored: keep the refused pair out of every later save.
        with catalog_lock:
            session["messages"] = [item for item in session["messages"] if item is not user and item is not assistant]
        raise
    return {"user_message": user, "assistant_message": assistant, "trace_id": trace_id, "limitations": []}
