"""Owner/archive/CAS and unit/period preservation for real evidence corrections."""

from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4
import pytest
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _owner,
    _session,
    _q,
    _store,
)
from report_qa.infrastructure.postgres.archive_store import PostgresArchiveStore

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs a disposable SOURCELENS_TEST_DATABASE_URL"
)


def prepared():
    owner = _owner()
    session = _session(owner, status="ready")
    document = session["documents"][0]
    artifact = {
        "pages": [{"page": 1, "text": "Revenue 100 VND"}],
        "paragraphs": [],
        "evidence_batch": {
            "evidences": [
                {
                    "evidence_key": "revenue-q1",
                    "source_type": "text",
                    "page_number": 1,
                    "bbox": [0.1, 0.1, 0.4, 0.2],
                    "raw_text": "Revenue 100 VND",
                    "numeric_value": "100",
                    "value_kind": "number",
                    "data_status": "valid",
                    "extraction_method": "text",
                    "semantic": {
                        "metric": "revenue",
                        "unit": "VND",
                        "period": "Q1/2026",
                    },
                }
            ]
        },
    }
    _store(owner).sync_catalog(
        {"sessions": {session["id"]: session}}, extraction_loader=lambda _: artifact
    )
    row = _q(
        """SELECT ce.current_revision_id,ce.id FROM chat_evidences ce
                 JOIN extracted_evidences ee ON ee.id=ce.extracted_evidence_id
                 JOIN source_regions sr ON sr.id=ee.source_region_id
                 WHERE ce.chat_id=%s AND sr.meta->>'evidence_key'='revenue-q1'""",
        (session["id"],),
    )[0]
    return owner, UUID(session["id"]), UUID(document["id"]), row


def correct(owner, chat, document, expected, value="110"):
    _store(owner).append_evidence_revision(
        chat_id=chat,
        document_id=document,
        evidence_key="revenue-q1",
        expected_revision_id=expected,
        revision={
            "id": str(uuid4()),
            "numeric_value": value,
            "reason": "QA correction",
        },
    )


def history(chat):
    return _q(
        "SELECT id,numeric_value::text,semantic,action FROM evidence_revisions WHERE chat_id=%s ORDER BY revision_no",
        (chat,),
    )


def test_correction_preserves_units_period_and_original_history():
    owner, chat, document, row = prepared()
    before = history(chat)
    correct(owner, chat, document, row["current_revision_id"])
    after = history(chat)
    assert after[:-1] == before and after[-1]["numeric_value"] == "110"
    assert (
        after[-1]["semantic"]
        == before[0]["semantic"]
        == {"metric": "revenue", "unit": "VND", "period": "Q1/2026"}
    )
    assert (
        _q("SELECT data_revision FROM chats WHERE id=%s", (chat,))[0]["data_revision"]
        == 1
    )


def test_store_itself_rejects_cross_owner_correction_without_any_write():
    owner, chat, document, row = prepared()
    before = history(chat)
    with pytest.raises(PermissionError, match="CHAT_NOT_FOUND"):
        correct(_owner(), chat, document, row["current_revision_id"])
    assert history(chat) == before


def test_correction_of_archived_document_or_chat_cannot_append_history():
    for kind in ("document", "session"):
        owner, chat, document, row = prepared()
        before = history(chat)
        PostgresArchiveStore(DATABASE_URL, owner).archive(
            kind,
            document if kind == "document" else chat,
            **({"chat_id": chat} if kind == "document" else {}),
        )
        with pytest.raises((PermissionError, ValueError)):
            correct(owner, chat, document, row["current_revision_id"])
        assert history(chat) == before


def test_two_concurrent_edits_of_the_same_revision_have_one_winner():
    owner, chat, document, row = prepared()

    def edit(value):
        try:
            correct(owner, chat, document, row["current_revision_id"], value)
            return "saved"
        except ValueError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(edit, ("110", "120")))
    assert sorted(outcomes) == ["EVIDENCE_REVISION_CONFLICT", "saved"]
    assert len(history(chat)) == 2
