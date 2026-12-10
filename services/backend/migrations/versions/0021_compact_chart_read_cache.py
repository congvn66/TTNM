"""Remove duplicate chart-cache payload columns and answer-run snapshots."""

from __future__ import annotations

from alembic import op


revision = "0021_compact_chart_read_cache"
down_revision = "0020_evidence_text_references"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Successful chart results were stored twice: once in the cache row and
    # once in extraction_runs.config. Remove only exact duplicates; a different
    # snapshot can be a meaningful historical result and must remain intact.
    op.execute(
        """UPDATE extraction_runs er
              SET config = er.config - 'chart_record'
             WHERE er.scope='on_demand_chart'
               AND er.config ? 'chart_record'
               AND EXISTS (
                   SELECT 1
                     FROM chat_sources cs
                     JOIN chart_read_cache crc
                       ON crc.chat_id=cs.chat_id
                      AND crc.document_version_id=er.document_version_id
                      AND crc.chart_region_key=er.config->'chart_record'->>'chart_region_key'
                      AND crc.reader_version::text=er.config->'chart_record'->>'reader_version'
                      AND crc.chart_record=er.config->'chart_record'
                    WHERE cs.extraction_run_id=er.id
               )"""
    )
    # These columns duplicate fields in chart_record. No runtime reader uses
    # parsed_table, while raw_output remains available inside chart_record for
    # diagnostics/retry behavior.
    op.execute("ALTER TABLE chart_read_cache DROP COLUMN IF EXISTS raw_output")
    op.execute("ALTER TABLE chart_read_cache DROP COLUMN IF EXISTS parsed_table")


def downgrade() -> None:
    # Restore compatibility columns. raw_output can be reprojected from the
    # retained chart_record; parsed_table is a disposable derived cache.
    op.execute("ALTER TABLE chart_read_cache ADD COLUMN IF NOT EXISTS raw_output text NOT NULL DEFAULT ''")
    op.execute("ALTER TABLE chart_read_cache ADD COLUMN IF NOT EXISTS parsed_table jsonb")
    op.execute(
        "UPDATE chart_read_cache SET raw_output=COALESCE(chart_record->>'raw_output','')"
    )
