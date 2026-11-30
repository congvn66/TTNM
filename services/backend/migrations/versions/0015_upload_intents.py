"""Add durable intents for browser-to-R2 PDF uploads.

The API stores upload ownership and reservation metadata before signing a PUT.
No document row is published until the worker validates the immutable final
object. Staging objects are tracked per attempt so expiry cleanup can include
late browser PUTs.
"""

from alembic import op


revision = "0015_upload_intents"
down_revision = "0014_library_links_follow_chats"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE upload_intents (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            owner_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
            project_id uuid NOT NULL,
            target_chat_id uuid NOT NULL,
            create_target_chat boolean NOT NULL DEFAULT false,
            folder_id uuid,
            document_id uuid NOT NULL UNIQUE,
            version_id uuid NOT NULL UNIQUE,
            file_name text NOT NULL CHECK (length(btrim(file_name)) BETWEEN 1 AND 255),
            expected_size bigint NOT NULL CHECK (expected_size BETWEEN 1 AND 104857600),
            declared_content_type text NOT NULL CHECK (declared_content_type = 'application/pdf'),
            client_sha256 text CHECK (client_sha256 IS NULL OR client_sha256 ~ '^[0-9a-fA-F]{64}$'),
            idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 128),
            request_hash text NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
            status text NOT NULL DEFAULT 'created'
                CHECK (status IN ('created','finalizing','validating','completed','cancelled','expired','rejected','failed')),
            current_attempt_no integer NOT NULL DEFAULT 1 CHECK (current_attempt_no > 0),
            finalization_token uuid,
            finalization_lease_until timestamptz,
            published_document_id uuid,
            validation_job_id uuid REFERENCES jobs(id) ON DELETE RESTRICT,
            extraction_job_id uuid REFERENCES jobs(id) ON DELETE RESTRICT,
            verified_sha256 text CHECK (verified_sha256 IS NULL OR verified_sha256 ~ '^[0-9a-f]{64}$'),
            verified_size bigint CHECK (verified_size IS NULL OR verified_size > 0),
            page_count integer CHECK (page_count IS NULL OR page_count > 0),
            error_code text,
            retryable boolean NOT NULL DEFAULT false,
            intent_expires_at timestamptz NOT NULL,
            cleanup_after timestamptz,
            cleanup_status text NOT NULL DEFAULT 'pending' CHECK (cleanup_status IN ('pending','complete','held')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz,
            FOREIGN KEY (project_id,owner_id) REFERENCES projects(id,owner_id) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED,
            FOREIGN KEY (folder_id,project_id,owner_id) REFERENCES folders(id,project_id,owner_id) ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED,
            UNIQUE (owner_id,project_id,idempotency_key),
            CHECK ((status='finalizing' AND finalization_token IS NOT NULL AND finalization_lease_until IS NOT NULL) OR status<>'finalizing'),
            CHECK (status<>'completed' OR (published_document_id IS NOT NULL AND verified_sha256 IS NOT NULL AND page_count IS NOT NULL AND completed_at IS NOT NULL))
        )"""
    )
    op.execute(
        """CREATE TABLE upload_attempts (
            upload_id uuid NOT NULL REFERENCES upload_intents(id) ON DELETE RESTRICT,
            attempt_no integer NOT NULL CHECK (attempt_no > 0),
            staging_key text NOT NULL UNIQUE,
            signed_expires_at timestamptz NOT NULL,
            source_etag text,
            source_size bigint CHECK (source_size IS NULL OR source_size > 0),
            final_key text UNIQUE,
            finalization_token uuid,
            cleanup_status text NOT NULL DEFAULT 'pending' CHECK (cleanup_status IN ('pending','complete','held')),
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (upload_id,attempt_no)
        )"""
    )
    op.execute("CREATE INDEX upload_intents_owner_active_idx ON upload_intents(owner_id,status,created_at DESC) WHERE status IN ('created','finalizing','validating')")
    op.execute("CREATE INDEX upload_intents_expiry_idx ON upload_intents(intent_expires_at) WHERE status='created'")
    op.execute("CREATE INDEX upload_intents_cleanup_idx ON upload_intents(cleanup_after) WHERE cleanup_status='pending'")
    op.execute("CREATE INDEX upload_attempts_cleanup_idx ON upload_attempts(signed_expires_at) WHERE cleanup_status='pending'")
    op.execute(
        """CREATE TABLE worker_capabilities (
            worker_id text PRIMARY KEY CHECK (length(worker_id) BETWEEN 1 AND 128),
            supported_kinds text[] NOT NULL,
            last_seen timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )"""
    )
    op.execute("CREATE INDEX worker_capabilities_seen_idx ON worker_capabilities(last_seen DESC)")
    op.execute("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_kind_check")
    op.execute(
        """ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check
           CHECK (kind IN ('extract_document','answer_question','recalculate_answer','purge_resource','validate_uploaded_object'))"""
    )


def downgrade() -> None:
    op.execute("ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_kind_check")
    op.execute(
        """ALTER TABLE jobs ADD CONSTRAINT jobs_kind_check
           CHECK (kind IN ('extract_document','answer_question','recalculate_answer','purge_resource'))"""
    )
    op.execute("DROP TABLE upload_attempts")
    op.execute("DROP TABLE upload_intents")
    op.execute("DROP TABLE worker_capabilities")
