"""One message presentation contract shared by session and conversation reads."""

from datetime import datetime, timezone


def _iso(value):
    return (
        value.astimezone(timezone.utc).isoformat()
        if isinstance(value, datetime)
        else str(value) if value is not None else None
    )


def _obj(value):
    return dict(value) if isinstance(value, dict) else {}


def project_messages(message_rows, revision_rows, *, include_sequence=False):
    messages = []
    revisions_by_id = {str(item["id"]): item for item in revision_rows}
    messages_by_id: dict[str, dict[str, Any]] = {}
    for item in message_rows:
        message = {
            "id": str(item["id"]),
            "role": item["role"],
            "body": item["content"],
            "reply_to_message_id": (
                str(item["reply_to_message_id"])
                if item["reply_to_message_id"]
                else None
            ),
            "created_at": _iso(item["created_at"]),
            "status": item["status"],
            "needs_update": bool(item["needs_update"]),
        }
        if include_sequence:
            message["sequence_no"] = int(item["sequence_no"])
            message["updated_at"] = _iso(item.get("updated_at") or item["created_at"])
            if item.get("job_id"):
                message["job_id"] = str(item["job_id"])
            if item.get("processing_stage"):
                message["processing_stage"] = item["processing_stage"]
        revision_id = item["current_answer_revision_id"]
        if item["role"] == "assistant" and revision_id:
            revision = revisions_by_id.get(str(revision_id))
            if revision:
                question_context = _obj(revision["question_context"])
                result = _obj(revision["result"])
                assessment = _obj(revision["assessment"])
                answer_inputs = list(result.get("answer_inputs") or [])
                message.update(
                    {
                        "document_id": question_context.get("document_id"),
                        "processing_started_at": (
                            _iso(revision["created_at"])
                            if item["status"] == "processing"
                            else None
                        ),
                        "mode": assessment.get("mode"),
                        "citations": assessment.get("citations", []),
                        "trace_id": assessment.get("trace_id"),
                        "trace": assessment.get("trace", []),
                        "question_plan": question_context.get("question_plan"),
                        "calculation_result": result.get("calculation_result"),
                        "structured_answer": result.get("structured_answer"),
                        "answer_inputs": answer_inputs,
                        "current_answer_revision_id": str(revision["id"]),
                        "answer_revisions": [
                            {
                                "id": str(revision["id"]),
                                "revision_no": int(revision["revision_no"]),
                                "created_at": _iso(revision["created_at"]),
                                "answer_text": revision["answer_text"],
                                "status": revision["answer_status"],
                                "question_plan": question_context.get("question_plan"),
                                "calculation_result": result.get("calculation_result"),
                                "answer_inputs": answer_inputs,
                            }
                        ],
                    }
                )
        messages_by_id[message["id"]] = message
        messages.append(message)
    paired_by_parent = {}
    for message in messages:
        if message.get("role") == "assistant" and message.get("reply_to_message_id"):
            paired_by_parent.setdefault(message["reply_to_message_id"], message)
    for item in message_rows:
        if item["role"] != "user":
            continue
        message = messages_by_id.get(str(item["id"]))
        if message and message["role"] == "user":
            # The document ID is stored in the paired assistant revision.
            paired = paired_by_parent.get(message["id"])
            if paired:
                message["document_id"] = paired.get("document_id")
    return messages
