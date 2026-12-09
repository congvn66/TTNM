"""Safe live timings: no prompts, document content, response text or credentials."""

import json
import logging
import time

logger = logging.getLogger("report_qa.flow")


def observed_completion(complete, *, trace_id: str | None, provider: str):
    call_no = 0

    def emit(event):
        logger.info(
            "FLOW AI_STEP %s",
            json.dumps({"trace_id": trace_id, **event}, separators=(",", ":")),
        )

    def logged(system, user, timeout=None):
        nonlocal call_no
        call_no += 1
        started = time.perf_counter()
        emit(
            {
                "stage": "provider",
                "status": "started",
                "call": call_no,
                "provider": provider,
                "request_chars": len(system) + len(user),
                "timeout_seconds": round(timeout, 2) if timeout else None,
            }
        )
        try:
            content = complete(system, user, timeout=timeout)
        except Exception as exc:
            emit(
                {
                    "stage": "provider",
                    "status": "failed",
                    "call": call_no,
                    "code": getattr(exc, "code", type(exc).__name__),
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                }
            )
            raise
        emit(
            {
                "stage": "provider",
                "status": "completed",
                "call": call_no,
                "response_chars": len(content),
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            }
        )
        return content

    return logged, emit
