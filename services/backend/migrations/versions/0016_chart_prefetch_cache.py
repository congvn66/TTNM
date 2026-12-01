"""Queue chart prefetches and persist their raw/verified results."""

from __future__ import annotations

from alembic import op


revision = "0016_chart_prefetch_cache"
down_revision = "0015_upload_intents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE chart_read_cache (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            chat_id uuid NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
            document_version_id uuid NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
            chart_region_key text NOT NULL,
            reader_version integer NOT NULL,
            status text NOT NULL CHECK (status IN ('processing','completed','not_readable','failed')),
            visual_check_status text NOT NULL CHECK (visual_check_status IN ('completed','failed','not_needed')),
            raw_output text NOT NULL DEFAULT '',
            parsed_table jsonb,
            chart_record jsonb NOT NULL,
            error_code text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (chat_id,document_version_id,chart_region_key,reader_version)
        )"""
    )
    op.execute(
        "CREATE INDEX chart_read_cache_document_idx ON chart_read_cache(chat_id,document_version_id,updated_at DESC)"
    )
    op.execute("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_kind_check")
    op.execute(
        """ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check
           CHECK (kind IN ('extract_document','answer_question','recalculate_answer','purge_resource',
                           'validate_uploaded_object','prefetch_chart'))"""
    )


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_kind_check")
    op.execute(
        """ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check
           CHECK (kind IN ('extract_document','answer_question','recalculate_answer','purge_resource',
                           'validate_uploaded_object'))"""
    )
    op.execute("DROP TABLE chart_read_cache")
