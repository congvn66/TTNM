"""Repair legacy unnamed scope checks that still reject native source reads.

0018 added named checks for on_demand_source but the initial SQL also created
inline extraction_runs_check/extraction_runs_scope_check constraints. Their
names depend on PostgreSQL's allocation, so match check definitions, not names.
"""

from __future__ import annotations
from alembic import op

revision = "0022_native_source_scope"
down_revision = "0021_compact_chart_read_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(r"""DO $$ DECLARE item record; BEGIN
        FOR item IN SELECT conname FROM pg_constraint
          WHERE conrelid='extraction_runs'::regclass AND contype='c'
            AND pg_get_constraintdef(oid) ~ '\mscope\M'
        LOOP EXECUTE format('ALTER TABLE extraction_runs DROP CONSTRAINT %I', item.conname); END LOOP;
    END $$""")
    op.execute("""ALTER TABLE extraction_runs ADD CONSTRAINT extraction_runs_scope_ck
        CHECK (scope IN ('base_document','on_demand_chart','on_demand_source'))""")
    op.execute(
        """ALTER TABLE extraction_runs ADD CONSTRAINT extraction_runs_scope_trigger_ck
        CHECK ((scope='base_document' AND trigger IS NULL) OR
               (scope IN ('on_demand_chart','on_demand_source') AND trigger IS NOT NULL AND jsonb_typeof(trigger)='object'))"""
    )


def downgrade() -> None:
    # 0018 already intended these exact named checks. Restoring its accidental
    # duplicate checks would invalidate legitimate native source rows.
    pass
