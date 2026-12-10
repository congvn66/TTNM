"""An archive/revoke racing a correction stays a 404 and never updates memory."""

from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi import HTTPException


def test_correction_race_does_not_update_ram_after_database_permission_loss(
    monkeypatch,
):
    from report_qa.api import main

    owner, chat, document, revision = [str(uuid4()) for _ in range(4)]
    current = {"id": revision, "numeric_value": "100"}
    state = {"items": {"revenue": {"revisions": [current]}}}
    monkeypatch.setattr(main, "owner_id_for_request", lambda _: owner)
    monkeypatch.setattr(main, "get_session", lambda *_: {})
    monkeypatch.setattr(main, "_ready_document", lambda *_: ({}, {}))
    monkeypatch.setattr(main, "document_number_locale", lambda _: "en-US")
    monkeypatch.setattr(main, "ensure_document_evidence_state", lambda *_: state)
    monkeypatch.setattr(main, "_reading_evidence", lambda *_: {})
    monkeypatch.setattr(main, "_requested_value", lambda *_: "110")
    monkeypatch.setattr(main, "postgres_runtime", True)

    def rejected(**kwargs):
        raise PermissionError("CHAT_NOT_FOUND")

    monkeypatch.setattr(
        main,
        "_runtime_for_owner",
        lambda _: SimpleNamespace(append_evidence_revision=rejected),
    )
    monkeypatch.setattr(
        main, "_append_edit", lambda *_: pytest.fail("must not change memory")
    )
    payload = main.EvidenceRevisionCreateRequest(
        numeric_value="110", reason="QA correction", expected_revision_id=revision
    )
    with pytest.raises(HTTPException) as error:
        main.create_evidence_revision(chat, document, "revenue", payload, None)
    assert (
        error.value.status_code == 404
        and error.value.detail["code"] == "DOCUMENT_NOT_FOUND"
    )
    assert state["items"]["revenue"]["revisions"] == [current]
