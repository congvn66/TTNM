"""Short owner write fence and schema check in one DB round trip; no external I/O."""

from uuid import UUID
from .schema_contract import require_schema


def lock_owner(connection, owner_id: UUID) -> bool:
    row = connection.execute(
        """SELECT id,
        (SELECT array_agg(version_num ORDER BY version_num) FROM public.alembic_version) AS schema_revisions
        FROM users WHERE id=%s AND deleted_at IS NULL FOR NO KEY UPDATE""",
        (owner_id,),
    ).fetchone()
    if not row:
        return False
    require_schema(row["schema_revisions"])
    return True
