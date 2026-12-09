"""Real DB conversation pagination, ownership, watches and stable presentation."""

from copy import deepcopy
from uuid import UUID, uuid4
import pytest
import psycopg
from psycopg.types.json import Jsonb
from report_qa.infrastructure.postgres.conversation_store import (
    PostgresConversationStore,
)
from report_qa.infrastructure.observability import begin_timings, reset_timings
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _owner,
    _save,
    _session,
    _q,
    _store,
    _queue,
)

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs disposable SOURCELENS_TEST_DATABASE_URL"
)


def prepared(turns=5, *, two_documents=False, working_first=False):
    owner = _owner()
    session = _session(owner)
    if two_documents:
        session["documents"].append(_session(owner)["documents"][0])
    _save(owner, session)
    messages = []
    revisions = []
    pairs = []
    for i in range(turns):
        doc = session["documents"][i % len(session["documents"])]
        question, answer, revision = uuid4(), uuid4(), uuid4()
        working = working_first and i == 0
        pairs.append((str(question), str(answer), str(revision), doc["id"]))
        messages.extend(
            [
                {
                    "id": str(question),
                    "chat": session["id"],
                    "role": "user",
                    "text": f"Question {i}",
                    "seq": i * 2 + 1,
                    "status": "accepted",
                    "reply": None,
                    "revision": None,
                },
                {
                    "id": str(answer),
                    "chat": session["id"],
                    "role": "assistant",
                    "text": f"Answer {i}",
                    "seq": i * 2 + 2,
                    "status": "processing" if working else "completed",
                    "reply": str(question),
                    "revision": str(revision),
                },
            ]
        )
        revisions.append(
            {
                "id": str(revision),
                "chat": session["id"],
                "message": str(answer),
                "status": "processing" if working else "answered",
                "context": {"document_id": doc["id"]},
                "result": {
                    "structured_answer": {
                        "presentation": "document_answer_v1",
                        "answer": f"Answer {i}",
                        "tables": [
                            {
                                "columns": ["Metric", "Value"],
                                "rows": [["Revenue", "120"]],
                            }
                        ],
                    }
                },
                "text": f"Answer {i}",
            }
        )
    with psycopg.connect(DATABASE_URL) as c:
        c.execute(
            """INSERT INTO messages(id,chat_id,role,content,sequence_no,status,reply_to_message_id,current_answer_revision_id)
          SELECT x.id,x.chat,x.role,x.text,x.seq,x.status,x.reply,x.revision FROM jsonb_to_recordset(%s::jsonb)
          AS x(id uuid,chat uuid,role text,text text,seq bigint,status text,reply uuid,revision uuid)""",
            (Jsonb(messages),),
        )
        c.execute(
            """INSERT INTO answer_revisions(id,chat_id,message_id,revision_no,answer_status,question_context,result,answer_text,assessment,input_data_revision)
          SELECT x.id,x.chat,x.message,1,x.status,x.context,x.result,x.text,'{}',0 FROM jsonb_to_recordset(%s::jsonb)
          AS x(id uuid,chat uuid,message uuid,status text,context jsonb,result jsonb,text text)""",
            (Jsonb(revisions),),
        )
    return owner, session, pairs


def page(owner, session, document=None, **kwargs):
    return PostgresConversationStore(DATABASE_URL, owner).page(
        chat_id=session["id"],
        document_id=document or session["documents"][0]["id"],
        **kwargs,
    )


def test_conversation_preserves_complete_pairs_and_the_full_message_contract_in_one_sql():
    owner, session, pairs = prepared(5)
    metrics, token = begin_timings()
    try:
        result = page(owner, session, limit=2)
    finally:
        reset_timings(token)
    assert metrics.summary()["sql_calls"] == 1
    assert [m["id"] for m in result["messages"]] == [
        x for p in pairs[-2:] for x in p[:2]
    ]
    assert result["has_more"] and result["next_before_sequence"] == 7
    full = {m["id"]: m for m in _store(owner).load_session(session["id"])["messages"]}
    for message in result["messages"]:
        assert {
            k: v
            for k, v in message.items()
            if k not in {"sequence_no", "job_id", "processing_stage", "updated_at"}
        } == full[message["id"]]
    assert result["messages"][-1]["structured_answer"]["tables"][0]["rows"] == [
        ["Revenue", "120"]
    ]


def test_keyset_reads_1001_turns_without_gaps_duplicates_or_split_pairs():
    owner, session, pairs = prepared(1001)
    before = None
    seen = set()
    pages = 0
    while True:
        result = page(owner, session, limit=100, before_sequence=before)
        rows = result["messages"]
        assert len(rows) % 2 == 0 and len(rows) <= 200
        assert not seen & {m["id"] for m in rows}
        for question, answer in zip(rows[::2], rows[1::2]):
            assert (
                question["role"] == "user"
                and answer["reply_to_message_id"] == question["id"]
            )
        seen.update(m["id"] for m in rows)
        pages += 1
        if not result["has_more"]:
            break
        assert before is None or result["next_before_sequence"] < before
        before = result["next_before_sequence"]
    assert pages == 11 and seen == {
        identifier for pair in pairs for identifier in pair[:2]
    }


def test_watch_receives_old_answer_completion_even_after_it_leaves_recent_window():
    owner, session, pairs = prepared(8, working_first=True)
    old = pairs[0][1]
    queued = _queue().enqueue(
        owner_id=owner,
        chat_id=UUID(session["id"]),
        kind="answer_question",
        dedup_key=str(uuid4()),
        payload={"assistant_message_id": old},
    )
    watched = page(owner, session, limit=1, watch_ids=[old])
    first = next(m for m in watched["messages"] if m["id"] == old)
    assert (
        len(watched["messages"]) == 4
        and first["job_id"] == queued["id"]
        and first["processing_stage"] == "queued"
    )
    with psycopg.connect(DATABASE_URL) as c:
        new = c.execute(
            """INSERT INTO answer_revisions(chat_id,message_id,revision_no,answer_status,question_context,answer_text,assessment,result,input_data_revision)
           SELECT chat_id,message_id,2,'answered',question_context,'Finished old question','{}','{}',0
           FROM answer_revisions WHERE id=%s RETURNING id""",
            (pairs[0][2],),
        ).fetchone()[0]
        c.execute(
            "UPDATE messages SET current_answer_revision_id=%s,content='Finished old question',status='completed' WHERE id=%s",
            (new, old),
        )
    completed = next(
        m
        for m in page(owner, session, limit=1, watch_ids=[old])["messages"]
        if m["id"] == old
    )
    assert completed["body"] == "Finished old question" and completed[
        "current_answer_revision_id"
    ] == str(new)
    assert "processing_stage" not in completed
    assert page(owner, session, limit=1)["next_before_sequence"] == 15


def test_document_and_owner_scopes_do_not_leak_other_turns_or_watched_ids():
    owner, session, pairs = prepared(6, two_documents=True)
    first = page(owner, session, limit=100, watch_ids=[pairs[1][1]])
    assert {m["id"] for m in first["messages"]} == {
        v for i, p in enumerate(pairs) if i % 2 == 0 for v in p[:2]
    }
    assert page(_owner(), session) is None
    assert page(owner, session, document=str(uuid4())) is None
    other = _save(owner, _session(owner))
    assert page(owner, other, document=session["documents"][0]["id"]) is None
    _q("UPDATE chats SET deleted_at=now() WHERE id=%s", (session["id"],))
    assert page(owner, session) is None


def test_empty_and_archived_document_pages_are_distinct():
    owner = _owner()
    session = _save(owner, _session(owner))
    result = page(owner, session)
    assert (
        result["messages"] == []
        and not result["has_more"]
        and result["next_before_sequence"] is None
    )
    assert (
        result["latest_sequence"] == 0
        and result["direction"] == "recent"
        and len(result["conversation_revision"]) == 64
    )
    _q(
        "UPDATE documents SET deleted_at=now() WHERE id=%s",
        (session["documents"][0]["id"],),
    )
    assert page(owner, session) is None


def test_forward_cursor_drains_every_new_turn_in_order_without_losing_a_gap():
    owner, session, pairs = prepared(101)
    after = 0
    seen = []
    for _ in range(10):
        result = page(owner, session, limit=30, after_sequence=after)
        assert result["direction"] == "newer" and result["next_before_sequence"] is None
        seen.extend(m["id"] for m in result["messages"])
        after = result["latest_sequence"]
        if not result["has_more"]:
            break
    assert seen == [x for pair in pairs for x in pair[:2]]
    idle = page(owner, session, limit=30, after_sequence=after)
    assert (
        idle["messages"] == []
        and not idle["has_more"]
        and idle["latest_sequence"] == after
    )


def test_revision_fingerprint_detects_an_old_turn_change_with_no_new_sequence():
    owner, session, pairs = prepared(5)
    before = page(owner, session)
    _q(
        "UPDATE messages SET needs_update=true,updated_at=clock_timestamp() WHERE id=%s",
        (pairs[0][1],),
    )
    after = page(owner, session, after_sequence=before["latest_sequence"])
    assert (
        after["messages"] == []
        and after["latest_sequence"] == before["latest_sequence"]
    )
    assert after["conversation_revision"] != before["conversation_revision"]
