"""One SQL schema contract shared by readiness, workers and metadata write fences."""

from __future__ import annotations

REQUIRED_SCHEMA_REVISION = "0023_archive_operations"


class DatabaseSchemaMismatch(RuntimeError):
    code = "DATABASE_SCHEMA_MISMATCH"

    def __init__(self, revisions):
        self.revisions = list(revisions or [])
        super().__init__(self.code)


def schema_status(revisions: list[str]):
    compatible = revisions == [REQUIRED_SCHEMA_REVISION]
    return {
        "status": "ok" if compatible else "schema_mismatch",
        "schema_revision": revisions[0] if len(revisions) == 1 else None,
        "schema_revisions": revisions,
        "required_revision": REQUIRED_SCHEMA_REVISION,
        **({} if compatible else {"error_code": DatabaseSchemaMismatch.code}),
    }


def require_schema(revisions):
    if list(revisions or []) != [REQUIRED_SCHEMA_REVISION]:
        raise DatabaseSchemaMismatch(revisions)
