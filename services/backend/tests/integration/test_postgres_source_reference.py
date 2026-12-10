"""Citation reference owner/chat/archive fences against disposable PostgreSQL."""

from uuid import UUID, uuid4
import pytest
from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _q,
    _store,
    _save,
    _session,
    _owner,
)
from services.backend.tests.integration.test_postgres_evidence_corrections import (
    prepared,
)

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs disposable SOURCELENS_TEST_DATABASE_URL"
)


def test_source_reference_rejects_foreign_owner_unlinked_and_archived_chat():
    owner, chat, document, _ = prepared()
    row = _q(
        """SELECT b.source_region_id,b.document_version_id,b.representation_id FROM source_region_bindings b
      JOIN document_versions v ON v.id=b.document_version_id WHERE v.document_id=%s LIMIT 1""",
        (document,),
    )[0]
    kwargs = {
        "chat_id": chat,
        "document_version_id": row["document_version_id"],
        "source_region_id": row["source_region_id"],
    }
    result = _store(owner).source_region_reference(**kwargs)
    assert result and result["status"] == "ready" and result["artifact_sha256"]
    assert result["region"]["text"] == "" and result["region"][
        "representation_id"
    ] == str(row["representation_id"])
    assert _store(_owner()).source_region_reference(**kwargs) is None
    other = _save(owner, _session(owner))
    assert (
        _store(owner).source_region_reference(
            **{**kwargs, "chat_id": UUID(other["id"])}
        )
        is None
    )
    _q("UPDATE chats SET deleted_at=now() WHERE id=%s", (chat,))
    assert _store(owner).source_region_reference(**kwargs) is None
