"""Conversation page contract and the equivalent offline projection."""

import hashlib
import json
from typing import Any, Literal
from pydantic import BaseModel


class ConversationPageResponse(BaseModel):
    messages: list[dict[str, Any]]
    has_more: bool
    next_before_sequence: int | None = None
    direction: Literal["recent", "older", "newer"] = "recent"
    latest_sequence: int = 0
    conversation_revision: str = ""


def local_conversation_page(
    messages,
    document_id,
    *,
    limit=30,
    before_sequence=None,
    after_sequence=None,
    watch_ids=(),
):
    ordered = [
        {**m, "sequence_no": int(m.get("sequence_no") or i + 1)}
        for i, m in enumerate(messages)
    ]
    by_id = {m["id"]: m for m in ordered}
    turns = {}
    last_question = None
    for message in ordered:
        if message.get("role") == "user":
            last_question = message
            continue
        if message.get("role") != "assistant" or str(message.get("document_id")) != str(
            document_id
        ):
            continue
        question = by_id.get(message.get("reply_to_message_id")) or last_question
        if question is not None and question.get("role") != "user":
            question = None
        key = question["id"] if question else message["id"]
        turn = turns.setdefault(
            key,
            {
                "sequence": (
                    question["sequence_no"] if question else message["sequence_no"]
                ),
                "messages": {},
            },
        )
        if question:
            turn["messages"][question["id"]] = {
                **question,
                "document_id": str(document_id),
            }
        turn["messages"][message["id"]] = message
    eligible = sorted(
        (
            t
            for t in turns.values()
            if (before_sequence is None or t["sequence"] < before_sequence)
            and (after_sequence is None or t["sequence"] > after_sequence)
        ),
        key=lambda t: t["sequence"],
        reverse=after_sequence is None,
    )
    selected = eligible[:limit]
    watched = set(map(str, watch_ids))
    extras = [
        t
        for t in turns.values()
        if any(
            m.get("role") == "assistant" and str(m["id"]) in watched
            for m in t["messages"].values()
        )
    ]
    merged = {
        m["id"]: m for turn in selected + extras for m in turn["messages"].values()
    }
    more = len(eligible) > limit
    return {
        "messages": sorted(merged.values(), key=lambda m: m["sequence_no"]),
        "has_more": more,
        "direction": (
            "newer"
            if after_sequence is not None
            else "older" if before_sequence is not None else "recent"
        ),
        "latest_sequence": max(
            (t["sequence"] for t in selected), default=after_sequence or 0
        ),
        "conversation_revision": hashlib.sha256(
            json.dumps(ordered, sort_keys=True, default=str).encode()
        ).hexdigest(),
        "next_before_sequence": (
            min(t["sequence"] for t in selected)
            if more and after_sequence is None
            else None
        ),
    }
