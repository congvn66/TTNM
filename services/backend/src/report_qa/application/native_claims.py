"""Validate native claims without silently discarding most of an answer.

When a model cites a whole row using one cell ID, a strict literal row match can
split it into its real cells. No text is guessed, and no other row is searched.
"""

from __future__ import annotations

import re
from report_qa.application.source_contract import validate_source_citation
from report_qa.application.table_context import native_table_key


def _plain_markdown(text):
    return " ".join(
        re.sub(
            r"`([^`]+)`|\*\*([^*]+)\*\*", lambda match: match[1] or match[2], text
        ).split()
    )


def _row_key(source):
    key = native_table_key(source)
    selector = source.get("selector") or {}
    row = selector.get("row")
    if key is None or not isinstance(row, int) or isinstance(row, bool):
        return None
    return (
        source.get("document_version_id"),
        source.get("representation_id"),
        key,
        row,
    )


def resolve_quote(source_id, quote, allowed, visible_text):
    source = allowed.get(source_id)
    if source is None or not quote:
        return [], False
    if quote in visible_text.get(source_id, ""):
        return [(source, quote)], False
    row_key = _row_key(source)
    if row_key is None:
        return [], False
    row = sorted(
        (item for item in allowed.values() if _row_key(item) == row_key),
        key=lambda item: (item.get("selector") or {}).get("column", 0),
    )
    segments = []
    parts = []
    offset = 0
    for item in row:
        text = _plain_markdown(visible_text.get(str(item["id"]), ""))
        if not text:
            continue
        if parts:
            offset += 1
        segments.append((offset, offset + len(text), item))
        parts.append(text)
        offset += len(text)
    needle = _plain_markdown(quote)
    joined = " ".join(parts)
    start = joined.find(needle)
    if start < 0:
        return [], False
    end = start + len(needle)
    selected = [
        (left, right, item)
        for left, right, item in segments
        if left < end and right > start
    ]
    # A repair must cover complete adjacent cells and include the cited anchor.
    if (
        len(selected) < 2
        or selected[0][0] != start
        or selected[-1][1] != end
        or not any(str(item["id"]) == source_id for _, _, item in selected)
    ):
        return [], False
    return [(item, visible_text[str(item["id"])]) for _, _, item in selected], True


def validate_native_claims(
    payload, allowed, visible_text, *, source_format, document_version_id, label
):
    citations = {}
    sections = []
    rejected = []
    total = 0
    repaired = 0
    raw_sections = payload.get("sections")
    if not isinstance(raw_sections, list):
        return {
            "sections": [],
            "evidence": [],
            "rejected": [{"code": "SECTIONS_REQUIRED"}],
            "repaired_citations": 0,
        }
    for section_index, section in enumerate(raw_sections[:12]):
        if not isinstance(section, dict):
            rejected.append({"section": section_index, "code": "SECTION_INVALID"})
            continue
        claims = []
        raw_claims = section.get("claims")
        if not isinstance(raw_claims, list):
            rejected.append({"section": section_index, "code": "CLAIMS_REQUIRED"})
            continue
        for claim_index, claim in enumerate(raw_claims[:24]):
            total += 1
            if total > 24:
                rejected.append({"code": "CLAIM_LIMIT"})
                break
            if (
                not isinstance(claim, dict)
                or not isinstance(claim.get("text"), str)
                or not claim["text"].strip()
            ):
                rejected.append(
                    {
                        "section": section_index,
                        "claim": claim_index,
                        "code": "CLAIM_TEXT_REQUIRED",
                    }
                )
                continue
            text = claim["text"].strip()
            raw_citations = claim.get("citations")
            resolved = []
            invalid = (
                not isinstance(raw_citations, list) or not 1 <= len(raw_citations) <= 8
            )
            for cite in raw_citations[:8] if isinstance(raw_citations, list) else []:
                if not isinstance(cite, dict) or not isinstance(cite.get("quote"), str):
                    invalid = True
                    continue
                source_id = str(cite.get("source_region_id") or "")
                quote = " ".join(cite["quote"].split())
                matches, was_repaired = resolve_quote(
                    source_id, quote, allowed, visible_text
                )
                if not matches:
                    invalid = True
                resolved.extend(matches)
                repaired += int(was_repaired)
            if invalid or not resolved:
                rejected.append(
                    {
                        "section": section_index,
                        "claim": claim_index,
                        "code": "CITATION_NOT_VERIFIED",
                    }
                )
                continue
            claim_ids = []
            for source, quote in resolved:
                source_id = str(source["id"])
                key = (source_id, quote)
                if key not in citations:
                    citation = {
                        "schema_version": 1,
                        "kind": "text",
                        "source_region_id": source_id,
                        "document_version_id": str(
                            source.get("document_version_id") or document_version_id
                        ),
                        "evidence_revision_id": None,
                        "quote": quote,
                        "text": source.get("text"),
                        "label": label(source),
                        "source_format": source_format,
                        "representation_id": source.get("representation_id"),
                        "item_ref": source.get("item_ref"),
                        "selector": source.get("selector"),
                        "origins": source.get("origins") or [],
                    }
                    validate_source_citation(citation)
                    citations[key] = citation
                claim_ids.append(source_id)
            claims.append(
                {
                    "text": text[:4000],
                    "source_region_ids": list(dict.fromkeys(claim_ids)),
                }
            )
        if claims:
            sections.append(
                {
                    "heading": str(section.get("heading") or "").strip()[:160],
                    "claims": claims,
                }
            )
    return {
        "sections": sections,
        "evidence": list(citations.values()),
        "rejected": rejected,
        "repaired_citations": repaired,
    }
