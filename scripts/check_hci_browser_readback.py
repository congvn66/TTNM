"""Read back only the bundled fictional report uploaded through the HCI browser workflow.

No account/session impersonation, writes, AI calls or private source output.
A sample hash and guest ownership guard prevent running this against another report.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from dotenv import load_dotenv
from check_live_cutover_api import configured_target, ROOT


def digest_stream(storage, key, expected):
    stream = storage.open_download(key)
    hashed = hashlib.sha256()
    size = 0
    try:
        for chunk in stream.chunks():
            hashed.update(chunk)
            size += len(chunk)
    finally:
        stream.close()
    assert hashed.hexdigest() == expected, "HCI_R2_HASH_MISMATCH"
    assert size == stream.length, "HCI_R2_LENGTH_MISMATCH"
    return {"sha256": hashed.hexdigest(), "bytes": size, "matches": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-live-readback", action="store_true")
    parser.add_argument("--document-id", type=UUID, required=True)
    args = parser.parse_args()
    if not args.allow_live_readback:
        raise RuntimeError("HCI_LIVE_READBACK_OPT_IN_REQUIRED")
    sample = ROOT / "apps/web/public/samples/bao-cao-mau-huong-lua.pdf"
    expected_hash = hashlib.sha256(sample.read_bytes()).hexdigest()
    url = configured_target()
    receipt = {
        "at": datetime.now(timezone.utc).isoformat(),
        "document_id": str(args.document_id),
    }
    with psycopg.connect(
        url, row_factory=dict_row, prepare_threshold=None, connect_timeout=10
    ) as c:
        c.execute("SET TRANSACTION READ ONLY")
        row = c.execute(
            """SELECT d.owner_id,dv.id AS version_id,dv.file_hash,dv.storage_key,
          dr.artifact_storage_key,dr.artifact_sha256
          FROM documents d JOIN users u ON u.id=d.owner_id
          JOIN document_versions dv ON dv.document_id=d.id
          JOIN document_representations dr ON dr.id=dv.active_representation_id
          WHERE d.id=%s AND d.deleted_at IS NULL AND u.is_guest AND u.deleted_at IS NULL
            AND dr.status='ready' AND dv.file_hash=%s""",
            (args.document_id, expected_hash),
        ).fetchone()
        assert row, "HCI_BUNDLED_SAMPLE_AND_GUEST_REQUIRED"
        turns = c.execute(
            """SELECT q.id AS question_id,q.sequence_no AS question_sequence,
          q.content AS question,a.id AS answer_id,a.sequence_no AS answer_sequence,
          a.status,ar.answer_status,ar.answer_text,ar.assessment,ar.result,
          q.created_at AS asked_at,a.updated_at AS answered_at
          FROM chats ch JOIN chat_documents cd ON cd.chat_id=ch.id
          JOIN messages q ON q.chat_id=ch.id AND q.role='user'
          JOIN messages a ON a.chat_id=ch.id AND a.reply_to_message_id=q.id AND a.role='assistant'
          JOIN answer_revisions ar ON ar.id=a.current_answer_revision_id AND ar.chat_id=ch.id
          WHERE ch.owner_id=%s AND cd.document_version_id=%s AND ch.deleted_at IS NULL
            AND ar.question_context->>'document_id'=%s ORDER BY q.sequence_no""",
            (row["owner_id"], row["version_id"], str(args.document_id)),
        ).fetchall()
        assert len(turns) >= 2, "HCI_TWO_COMPLETED_TURNS_REQUIRED"
        checked = []
        for turn in turns[:2]:
            assert (
                turn["question_sequence"] < turn["answer_sequence"]
            ), "HCI_REPLY_ORDER_INVALID"
            assert (
                turn["status"] == "completed" and turn["answer_status"] == "answered"
            ), "HCI_ANSWER_NOT_COMPLETED"
            assert turn["assessment"].get("citations"), "HCI_CITATION_REQUIRED"
            checked.append(
                {
                    "question_id": str(turn["question_id"]),
                    "answer_id": str(turn["answer_id"]),
                    "question_sequence": turn["question_sequence"],
                    "answer_sequence": turn["answer_sequence"],
                    "status": turn["status"],
                    "citation_count": len(turn["assessment"]["citations"]),
                    "answer_sha256": hashlib.sha256(
                        turn["answer_text"].encode()
                    ).hexdigest(),
                    "question_to_updated_ms": round(
                        (turn["answered_at"] - turn["asked_at"]).total_seconds() * 1000,
                        2,
                    ),
                }
            )
        assert (
            "18.240" in turns[0]["answer_text"] or "18240" in turns[0]["answer_text"]
        ), "HCI_FIRST_RESULT_MISMATCH"
        assert (
            "7.590" in turns[1]["answer_text"] or "7590" in turns[1]["answer_text"]
        ), "HCI_SECOND_RESULT_MISMATCH"
        jobs = c.execute(
            """SELECT id,kind,status,attempts,created_at,started_at,finished_at,error_code
          FROM jobs WHERE owner_id=%s AND payload->>'document_id'=%s ORDER BY created_at""",
            (row["owner_id"], str(args.document_id)),
        ).fetchall()
        for turn, proof in zip(turns[:2], checked):
            formulas = (turn["result"].get("structured_answer") or {}).get(
                "formulas"
            ) or []
            proof["calculations"] = [
                {
                    "engine": formula.get("name"),
                    "status": (formula.get("calculation") or {}).get("status"),
                    "values": [
                        result.get("value") for result in formula.get("result_rows", [])
                    ],
                    "manual_number_count": len(formula.get("manual_numbers") or []),
                }
                for formula in formulas
            ]
        assert any(
            item["engine"] == "Python"
            and item["status"] == "succeeded"
            and any(
                value is not None and Decimal(str(value)) == Decimal("7590")
                for value in item["values"]
            )
            and item["manual_number_count"] == 0
            for item in checked[1]["calculations"]
        ), "HCI_EXECUTED_CALCULATION_REQUIRED"
        inputs = c.execute(
            """SELECT er.numeric_value::text AS value FROM answer_inputs ai
          JOIN answer_revisions ar ON ar.id=ai.answer_revision_id
          JOIN chats ch ON ch.id=ar.chat_id AND ch.owner_id=%s
          JOIN evidence_revisions er ON er.id=ai.evidence_revision_id
          WHERE ar.message_id=%s""",
            (row["owner_id"], turns[1]["answer_id"]),
        ).fetchall()
        assert {Decimal("42290"), Decimal("49880")} <= {
            Decimal(item["value"]) for item in inputs if item["value"] is not None
        }, "HCI_EXACT_INPUT_REVISIONS_REQUIRED"
        checked[1]["input_revisions_verified"] = True
        receipt["turns"] = checked
        receipt["jobs"] = [
            {
                "id": str(j["id"]),
                "kind": j["kind"],
                "status": j["status"],
                "attempts": j["attempts"],
                "queue_wait_ms": (
                    round((j["started_at"] - j["created_at"]).total_seconds() * 1000, 2)
                    if j["started_at"]
                    else None
                ),
                "execution_ms": (
                    round(
                        (j["finished_at"] - j["started_at"]).total_seconds() * 1000, 2
                    )
                    if j["finished_at"] and j["started_at"]
                    else None
                ),
                "error_code": j["error_code"],
            }
            for j in jobs
        ]
    load_dotenv(ROOT / ".env", override=False)
    sys.path.insert(0, str(ROOT / "services/backend/src"))
    from report_qa.config import Settings
    from report_qa.infrastructure.object_storage import build_object_storage

    storage = build_object_storage(Settings.from_env())
    assert storage.backend == "r2", "HCI_R2_BACKEND_REQUIRED"
    receipt["original"] = digest_stream(storage, row["storage_key"], row["file_hash"])
    receipt["representation"] = digest_stream(
        storage, row["artifact_storage_key"], row["artifact_sha256"]
    )
    receipt["passed"] = True
    output = ROOT / "runtime/latency/hci-browser-readback-20261209.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "passed": True,
                "turns": len(checked),
                "objects_verified": 2,
                "jobs": [
                    {k: v for k, v in j.items() if k != "id"} for j in receipt["jobs"]
                ],
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("HCI_READBACK_FAILED " + type(exc).__name__)
        raise SystemExit(1)
