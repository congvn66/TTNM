"""Bounded conversational context scoped to one document, excluding unfinished/failed exchanges."""


def history_for_document(
    session: dict, document_id: str, *, max_chars: int = 8000
) -> list[dict]:
    turns = []
    for message in session.get("messages") or []:
        # A pending message in another file must never remove this file's last question.
        if message.get("document_id") != document_id:
            continue
        if (
            message.get("status") in {"processing", "queued", "failed", "cancelled"}
            or message.get("mode") == "answer_question_job"
        ):
            if (
                message.get("role") == "assistant"
                and turns
                and turns[-1]["role"] == "user"
            ):
                turns.pop()
            continue
        if message.get("role") not in {"user", "assistant"}:
            continue
        text = str(message.get("body") or "")
        if not text.strip():
            continue
        if len(text) > max_chars:
            text = text[:max_chars] + "…"
        turns.append({"role": message["role"], "text": text})
    while turns and turns[-1]["role"] == "user":
        turns.pop()
    return turns[-8:]


def bounded_conversation(turns, *, max_chars=12_000):
    """Keep recent intent and context while bounding prior replies; history is never numeric evidence."""
    import json

    bounded = [
        {"role": item["role"], "text": str(item.get("text") or "")[:4000]}
        for item in list(turns or [])[-8:]
        if isinstance(item, dict) and item.get("role") in {"user", "assistant"}
    ]
    while len(bounded) > 2 and len(json.dumps(bounded, ensure_ascii=False)) > max_chars:
        del bounded[:2]
    while bounded and len(json.dumps(bounded, ensure_ascii=False)) > max_chars:
        candidates = sorted(
            range(len(bounded)),
            key=lambda index: (
                bounded[index]["role"] != "assistant",
                -len(bounded[index]["text"]),
            ),
        )
        index = next((index for index in candidates if bounded[index]["text"]), None)
        if index is None:
            bounded.pop(0)
            continue
        excess = len(json.dumps(bounded, ensure_ascii=False)) - max_chars
        text = bounded[index]["text"]
        keep = max(0, len(text) - excess - 1)
        bounded[index]["text"] = text[:keep] + ("…" if keep else "")
    return bounded
