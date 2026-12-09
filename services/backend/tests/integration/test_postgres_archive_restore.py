"""Archive/restore invariants against a disposable PostgreSQL, without remote I/O."""

from __future__ import annotations

import copy
from uuid import UUID, uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from services.backend.tests.integration.test_postgres_jobs_and_library import (
    DATABASE_URL,
    _owner,
    _q,
    _save,
    _session,
    _store,
    _queue,
    _library,
    _enqueue_reading,
    _answer_session,
)
from report_qa.infrastructure.postgres.archive_store import (
    ArchiveError,
    PostgresArchiveStore,
)
from report_qa.infrastructure.postgres.upload_repository import PostgresUploadRepository

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="needs a disposable SOURCELENS_TEST_DATABASE_URL"
)


def archive(owner):
    return PostgresArchiveStore(DATABASE_URL, owner)


def project(monkeypatch, owner, name=None):
    lib = _library(monkeypatch, owner)
    return lib.create_project(
        lib.ProjectCreateRequest(name=name or f"Restore {uuid4()}"), None
    )["project"]["id"]


def test_project_archive_and_restore_exact_members_preserve_earlier_deletions(
    monkeypatch,
):
    owner = _owner()
    pid = project(monkeypatch, owner)
    first = _save(owner, _session(owner, project_id=str(pid)))
    earlier = _save(owner, _session(owner, project_id=str(pid)))
    did = first["documents"][0]["id"]
    old_did = earlier["documents"][0]["id"]
    old = archive(owner).archive("document", old_did, chat_id=earlier["id"])
    before = _q(
        "SELECT id,storage_key,file_hash FROM document_versions WHERE document_id=%s",
        (did,),
    )
    with pytest.raises(ArchiveError, match="PROJECT_NOT_EMPTY"):
        archive(owner).archive("project", pid)
    assert (
        _q("SELECT deleted_at FROM projects WHERE id=%s", (pid,))[0]["deleted_at"]
        is None
    )
    operation = archive(owner).archive("project", pid, include_documents=True)
    assert operation["counts"] == {"projects": 1, "chats": 2, "documents": 1}
    assert _store(owner).load_session(first["id"]) is None
    restored = archive(owner).restore(operation["operation_id"])
    assert restored["status"] == "restored"
    assert _store(owner).load_session(first["id"])["documents"][0]["id"] == did
    assert (
        _q("SELECT deleted_at FROM documents WHERE id=%s", (old_did,))[0]["deleted_at"]
        is not None
    )
    assert (
        _q(
            "SELECT id,storage_key,file_hash FROM document_versions WHERE document_id=%s",
            (did,),
        )
        == before
    )
    assert old["operation_id"] in {
        r["operation_id"] for r in archive(owner).list()["items"]
    }


def test_replay_after_redelete_does_not_resurrect_or_duplicate_jobs():
    owner = _owner()
    session = _save(owner, _session(owner))
    did = session["documents"][0]["id"]
    first = archive(owner).archive("document", did, chat_id=session["id"])
    assert (
        archive(owner).archive("document", did, chat_id=session["id"])["operation_id"]
        == first["operation_id"]
    )
    restored = archive(owner).restore(first["operation_id"])
    assert len(restored["reading_jobs"]) == 1
    repeated = archive(owner).restore(first["operation_id"])
    assert repeated["status"] == "already_restored" and repeated["reading_jobs"] == []
    second = archive(owner).archive("document", did, chat_id=session["id"])
    assert second["operation_id"] != first["operation_id"]
    assert archive(owner).restore(first["operation_id"])["status"] == "already_restored"
    assert (
        _q("SELECT deleted_at FROM documents WHERE id=%s", (did,))[0]["deleted_at"]
        is not None
    )


def test_parent_restore_order_is_explicit(monkeypatch):
    owner = _owner()
    pid = project(monkeypatch, owner)
    session = _save(owner, _session(owner, project_id=str(pid)))
    document = archive(owner).archive(
        "document", session["documents"][0]["id"], chat_id=session["id"]
    )
    chat = archive(owner).archive("session", session["id"])
    root = archive(owner).archive("project", pid, include_documents=True)
    with pytest.raises(ArchiveError, match="ARCHIVE_PARENT_REQUIRED"):
        archive(owner).restore(document["operation_id"])
    archive(owner).restore(root["operation_id"])
    with pytest.raises(ArchiveError, match="ARCHIVE_PARENT_REQUIRED"):
        archive(owner).restore(document["operation_id"])
    archive(owner).restore(chat["operation_id"])
    assert archive(owner).restore(document["operation_id"])["status"] == "restored"


def test_project_name_conflict_rolls_back_and_accepts_a_new_name(monkeypatch):
    owner = _owner()
    name = f"Same name {uuid4()}"
    pid = project(monkeypatch, owner, name)
    operation = archive(owner).archive("project", pid)
    project(monkeypatch, owner, name)
    with pytest.raises(psycopg.errors.UniqueViolation):
        archive(owner).restore(operation["operation_id"])
    assert (
        _q("SELECT deleted_at FROM projects WHERE id=%s", (pid,))[0]["deleted_at"]
        is not None
    )
    assert (
        _q(
            "SELECT restored_at FROM archive_operations WHERE id=%s",
            (operation["operation_id"],),
        )[0]["restored_at"]
        is None
    )
    archive(owner).restore(operation["operation_id"], name="Recovered project")
    assert (
        _q("SELECT name FROM projects WHERE id=%s", (pid,))[0]["name"]
        == "Recovered project"
    )


def test_restore_folder_subtree_does_not_move_files_back(monkeypatch):
    owner = _owner()
    pid = project(monkeypatch, owner)
    lib = _library(monkeypatch, owner)
    root = lib.create_folder(pid, lib.FolderCreateRequest(name="Reports"), None)[
        "folder"
    ]
    child = lib.create_folder(
        pid, lib.FolderCreateRequest(name="Quarter", parent_id=root["id"]), None
    )["folder"]
    session = _save(owner, _session(owner, project_id=str(pid)))
    did = UUID(session["documents"][0]["id"])
    lib.update_project_document(
        pid,
        did,
        lib.ProjectDocumentUpdateRequest(folder_id=child["id"], expected_version=1),
        None,
    )
    operation = archive(owner).archive("folder", root["id"])
    assert operation["documents_moved"] == 1
    archive(owner).restore(operation["operation_id"])
    rows = lib.list_folders(pid, None)["folders"]
    assert len(rows) == 2 and {r["version"] for r in rows} == {3}
    assert (
        _store(owner).load_session(session["id"])["documents"][0]["folder_id"] is None
    )


def test_cross_owner_and_tampered_manifest_never_restore_foreign_rows(monkeypatch):
    owner, other = _owner(), _owner()
    own = project(monkeypatch, owner)
    foreign = project(monkeypatch, other)
    operation = archive(owner).archive("project", own)
    assert archive(other).list()["items"] == []
    with pytest.raises(ArchiveError) as failure:
        archive(other).restore(operation["operation_id"])
    assert failure.value.status == 404
    _q(
        "UPDATE archive_operations SET members=%s WHERE id=%s",
        (Jsonb({"projects": [str(own), str(foreign)]}), operation["operation_id"]),
    )
    with pytest.raises(ArchiveError, match="ARCHIVE_STATE_CHANGED"):
        archive(owner).restore(operation["operation_id"])
    assert (
        _q("SELECT deleted_at FROM projects WHERE id=%s", (own,))[0]["deleted_at"]
        is not None
    )
    assert (
        _q("SELECT deleted_at FROM projects WHERE id=%s", (foreign,))[0]["deleted_at"]
        is None
    )


def test_archive_cancels_pending_upload_and_jobs_restore_only_reading(monkeypatch):
    owner = _owner()
    pid = project(monkeypatch, owner)
    session, assistant = _answer_session(owner, status="processing")
    # Move this chat to the named project using the supported transaction.
    lib = _library(monkeypatch, owner)
    lib.move_session_to_project(
        UUID(session["id"]), lib.SessionProjectUpdateRequest(project_id=pid), None
    )
    reading = _enqueue_reading(owner, session)
    answer = _queue().enqueue(
        owner_id=owner,
        chat_id=UUID(session["id"]),
        kind="answer_question",
        dedup_key=f"answer:{uuid4()}",
        payload={
            "document_id": session["documents"][0]["id"],
            "assistant_message_id": assistant,
        },
    )
    intent, _ = PostgresUploadRepository(DATABASE_URL).create(
        owner_id=owner,
        project_id=pid,
        session_id=None,
        target_chat_id=UUID(session["id"]),
        folder_id=None,
        file_name="later.pdf",
        byte_size=20,
        content_type="application/pdf",
        client_sha256=None,
        idempotency_key=str(uuid4()),
    )
    operation = archive(owner).archive("project", pid, include_documents=True)
    assert (
        _q("SELECT status FROM upload_intents WHERE id=%s", (intent["id"],))[0][
            "status"
        ]
        == "cancelled"
    )
    assert (
        _queue().get(owner_id=owner, job_id=UUID(answer["id"]))["status"] == "cancelled"
    )
    restored = archive(owner).restore(operation["operation_id"])
    assert len(restored["reading_jobs"]) == 1
    assert (
        _queue().get(owner_id=owner, job_id=UUID(reading["id"]))["status"]
        == "cancelled"
    )
    assert (
        _queue().get(owner_id=owner, job_id=UUID(answer["id"]))["status"] == "cancelled"
    )
    assert (
        _q("SELECT status FROM messages WHERE id=%s", (assistant,))[0]["status"]
        == "failed"
    )


def test_stale_save_cannot_resurrect_chat_project_or_document(monkeypatch):
    owner = _owner()
    pid = project(monkeypatch, owner)
    session = _save(owner, _session(owner, project_id=str(pid)))
    snapshot = copy.deepcopy(session)
    did = session["documents"][0]["id"]
    archive(owner).archive("document", did, chat_id=session["id"])
    _save(owner, snapshot)
    assert (
        _q("SELECT deleted_at FROM documents WHERE id=%s", (did,))[0]["deleted_at"]
        is not None
    )
    archive(owner).archive("session", session["id"])
    with pytest.raises(ArchiveError, match="SESSION_NOT_FOUND"):
        _save(owner, snapshot)
    archive(owner).archive("project", pid, include_documents=True)
    new = _session(owner, project_id=str(pid))
    with pytest.raises(ArchiveError, match="PROJECT_NOT_FOUND"):
        _save(owner, new)
    assert not _q("SELECT id FROM chats WHERE id=%s", (new["id"],))


def test_stale_project_snapshot_uses_current_project(monkeypatch):
    owner = _owner()
    old, new = project(monkeypatch, owner), project(monkeypatch, owner)
    session = _save(owner, _session(owner, project_id=str(old)))
    lib = _library(monkeypatch, owner)
    lib.move_session_to_project(
        UUID(session["id"]), lib.SessionProjectUpdateRequest(project_id=new), None
    )
    _save(owner, session)
    assert _q(
        "SELECT project_id FROM project_documents WHERE document_id=%s",
        (session["documents"][0]["id"],),
    ) == [{"project_id": new}]


def test_completed_extraction_restores_without_new_job():
    owner = _owner()
    session = _save(owner, _session(owner, status="ready"))
    did = session["documents"][0]["id"]
    _q(
        "UPDATE extraction_runs SET status='completed',started_at=now(),completed_at=now() WHERE document_version_id IN (SELECT id FROM document_versions WHERE document_id=%s)",
        (did,),
    )
    revisions = _q(
        "SELECT id,status FROM extraction_runs WHERE document_version_id IN (SELECT id FROM document_versions WHERE document_id=%s)",
        (did,),
    )
    operation = archive(owner).archive("document", did, chat_id=session["id"])
    assert archive(owner).restore(operation["operation_id"])["reading_jobs"] == []
    assert (
        _q(
            "SELECT id,status FROM extraction_runs WHERE document_version_id IN (SELECT id FROM document_versions WHERE document_id=%s)",
            (did,),
        )
        == revisions
    )


def test_cursor_and_literal_search_do_not_skip_or_repeat(monkeypatch):
    owner = _owner()
    for index in range(5):
        archive(owner).archive(
            "project", project(monkeypatch, owner, f"Trash % {index}")
        )
    found, cursor = [], None
    while True:
        page = archive(owner).list(kind="project", query="%", limit=2, cursor=cursor)
        found.extend(r["operation_id"] for r in page["items"])
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(found) == len(set(found)) == 5
    assert archive(owner).list(query="absent")["items"] == []
    for invalid in ("garbage", "%%%%", "e30"):
        with pytest.raises(ArchiveError, match="INVALID_TRASH_CURSOR"):
            archive(owner).list(cursor=invalid)


def test_rename_store_proves_owner_and_live_chat_before_touching_any_table():
    owner, foreign = _owner(), _owner()
    session = _save(owner, _session(owner))
    did = session["documents"][0]["id"]
    before = _q("SELECT file_name FROM document_versions WHERE document_id=%s", (did,))
    assert not _store(foreign).rename_document(session["id"], did, "unauthorized.pdf")
    assert (
        _q("SELECT file_name FROM document_versions WHERE document_id=%s", (did,))
        == before
    )
    archive(owner).archive("session", session["id"])
    assert not _store(owner).rename_document(session["id"], did, "after-archive.pdf")
    assert (
        _q("SELECT file_name FROM document_versions WHERE document_id=%s", (did,))
        == before
    )


def test_library_write_cannot_move_a_chat_into_an_archived_project(monkeypatch):
    owner = _owner()
    pid = project(monkeypatch, owner)
    session = _save(owner, _session(owner))
    archive(owner).archive("project", pid)
    lib = _library(monkeypatch, owner)
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        lib.move_session_to_project(
            UUID(session["id"]), lib.SessionProjectUpdateRequest(project_id=pid), None
        )
    assert error.value.status_code == 404
    assert (
        _q("SELECT project_id FROM chats WHERE id=%s", (session["id"],))[0][
            "project_id"
        ]
        != pid
    )


def test_guest_adoption_keeps_archived_document_recoverable(monkeypatch):
    from report_qa.api.auth import adopt_guest
    from services.backend.tests.integration.test_postgres_jobs_and_library import _db

    guest, account = _owner(), _owner()
    _q(
        "UPDATE users SET is_guest=true,guest_expires_at=now()+interval '1 day' WHERE id=%s",
        (guest,),
    )
    session = _save(guest, _session(guest))
    _save(account, _session(account))  # Existing account's default project.
    did = session["documents"][0]["id"]
    operation = archive(guest).archive("document", did, chat_id=session["id"])
    with _db() as connection:
        assert (
            adopt_guest(connection, guest, account) == 0
        )  # No live report; archived one still transfers.
    item = next(
        x
        for x in archive(account).list()["items"]
        if x["operation_id"] == operation["operation_id"]
    )
    assert item["blocked_by"] is None
    assert _q(
        "SELECT owner_id,deleted_at FROM chats WHERE id=%s", (session["id"],)
    ) == [{"owner_id": account, "deleted_at": None}]
    result = archive(account).restore(operation["operation_id"])
    assert result["status"] == "restored"
    assert _store(account).load_session(session["id"])["documents"][0]["id"] == did
    assert archive(guest).list()["items"] == []


def test_guest_parallel_publications_share_quota_and_direct_reservations_count(
    monkeypatch,
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from report_qa.infrastructure.postgres.guest_quota import GuestQuotaExceeded

    owner = _owner()
    _q(
        "UPDATE users SET is_guest=true,guest_expires_at=now()+interval '1 day' WHERE id=%s",
        (owner,),
    )
    first = _save(owner, _session(owner))
    _save(owner, _session(owner))
    gate = Barrier(2)

    def publish():
        gate.wait(timeout=5)
        try:
            _save(owner, _session(owner))
            return "stored"
        except GuestQuotaExceeded:
            return "limited"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: publish(), range(2)))
    assert sorted(results) == ["limited", "stored"]
    assert (
        _q("SELECT count(*) AS n FROM documents WHERE owner_id=%s", (owner,))[0]["n"]
        == 3
    )
    archive(owner).archive("document", first["documents"][0]["id"], chat_id=first["id"])
    pid = _q("SELECT project_id FROM chats WHERE id=%s", (first["id"],))[0][
        "project_id"
    ]
    intent, _ = PostgresUploadRepository(DATABASE_URL).create(
        owner_id=owner,
        project_id=pid,
        session_id=None,
        target_chat_id=None,
        folder_id=None,
        file_name="reserved.pdf",
        byte_size=20,
        content_type="application/pdf",
        client_sha256=None,
        idempotency_key=str(uuid4()),
    )
    with pytest.raises(GuestQuotaExceeded):
        _save(owner, _session(owner))
    reserved = _session(owner)
    reserved["documents"][0]["id"] = intent["document_id"]
    _save(owner, reserved)  # Its own reserved slot is not counted twice.


def test_guest_preflight_and_publication_do_not_deadlock(monkeypatch):
    from types import SimpleNamespace
    from report_qa.api import auth
    from report_qa.infrastructure.postgres.connections import connection

    owner = _owner()
    _q(
        "UPDATE users SET is_guest=true,guest_expires_at=now()+interval '1 day' WHERE id=%s",
        (owner,),
    )
    monkeypatch.setattr(
        auth,
        "settings",
        SimpleNamespace(persistence_backend="postgres", database_url=DATABASE_URL),
    )
    monkeypatch.setattr(
        auth, "_connection", lambda **kwargs: connection(DATABASE_URL, **kwargs)
    )
    store = _store(owner)
    store.save_statement_timeout = "2s"
    session = _session(owner)
    with auth.guest_upload_slot(owner):
        store.sync_catalog({"sessions": {session["id"]: session}})
    assert store.load_session(session["id"]) is not None
