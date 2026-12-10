"""Guest quota gate at metadata publication, under the caller's owner lock."""

from __future__ import annotations


class GuestQuotaExceeded(RuntimeError):
    code = "GUEST_UPLOAD_LIMIT"


def enforce_new_document_quota(connection, owner_id, document_id):
    # Existing documents may be saved repeatedly by workers; this charges only a new logical document.
    user = connection.execute(
        """SELECT is_guest FROM users WHERE id=%s AND deleted_at IS NULL
        AND NOT EXISTS(SELECT 1 FROM documents WHERE id=%s AND owner_id=%s)""",
        (owner_id, document_id, owner_id),
    ).fetchone()
    if not user or not user["is_guest"]:
        return
    quota = connection.execute(
        """SELECT
        (SELECT count(*) FROM documents WHERE owner_id=%s AND deleted_at IS NULL AND created_at>now()-interval '1 day') +
        (SELECT count(*) FROM upload_intents WHERE owner_id=%s AND status IN ('created','finalizing','validating') AND document_id<>%s) AS reserved""",
        (owner_id, owner_id, document_id),
    ).fetchone()["reserved"]
    if quota >= 3:
        raise GuestQuotaExceeded("GUEST_UPLOAD_LIMIT")
