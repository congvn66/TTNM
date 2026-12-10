"""Remove the duplicated full source text column from PostgreSQL.

Document text and the complete reading artifact remain in object storage.
PostgreSQL keeps region locators and structured evidence/revision records.
"""

from __future__ import annotations

from alembic import op


revision = "0019_remove_source_text"
down_revision = "0018_multiformat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The application no longer writes this field. Dropping the column removes
    # historical duplicate region text from the live PostgreSQL table as well.
    op.execute("ALTER TABLE source_regions DROP COLUMN IF EXISTS extracted_text")


def downgrade() -> None:
    # Schema compatibility can be restored, but deleted source text cannot be
    # reconstructed from SQL. Use a pre-migration backup to restore its values.
    op.execute("ALTER TABLE source_regions ADD COLUMN IF NOT EXISTS extracted_text text")
