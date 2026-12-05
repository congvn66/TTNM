"""Add versioned source representations and format-neutral source bindings.

Existing PDF source regions and evidence stay immutable. The new bindings are
an append-only projection that gives every source a common reference while
retaining its native location (PDF page/bbox, Markdown lines, OOXML block or
spreadsheet cell/range).
"""

from __future__ import annotations

from alembic import op


revision = "0018_multiformat"
down_revision = "0017_move_folder_tree"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """ALTER TABLE document_versions
             ADD COLUMN source_format text NOT NULL DEFAULT 'pdf'
               CHECK (source_format IN ('pdf','markdown','docx','xlsx'))"""
    )
    op.execute(
        """ALTER TABLE document_versions ADD CONSTRAINT document_versions_format_mime_ck
             CHECK ((source_format='pdf' AND content_type='application/pdf')
                 OR (source_format='markdown' AND content_type IN ('text/markdown','text/x-markdown'))
                 OR (source_format='docx' AND content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
                 OR (source_format='xlsx' AND content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))"""
    )
    op.execute(
        """ALTER TABLE document_versions
             DROP CONSTRAINT IF EXISTS document_versions_check"""
    )
    op.execute(
        """ALTER TABLE document_versions
             ADD CONSTRAINT document_versions_page_count_ck
             CHECK (status NOT IN ('ready','failed') OR content_type <> 'application/pdf' OR page_count IS NOT NULL)"""
    )
    op.execute("ALTER TABLE source_regions ALTER COLUMN page_number DROP NOT NULL")
    op.execute("ALTER TABLE source_regions DROP CONSTRAINT IF EXISTS source_regions_page_number_check")
    op.execute(
        """ALTER TABLE source_regions ADD CONSTRAINT source_regions_page_number_ck
             CHECK (page_number IS NULL OR page_number > 0)"""
    )
    # On-demand native source reads (for example, XLSX cells selected for one
    # question) are immutable extraction runs too. Keep the existing chart
    # scope intact and require a structured trigger for both lazy-read scopes.
    op.execute("ALTER TABLE extraction_runs DROP CONSTRAINT IF EXISTS extraction_runs_scope_trigger_ck")
    op.execute("ALTER TABLE extraction_runs DROP CONSTRAINT IF EXISTS extraction_runs_scope_ck")
    op.execute(
        """ALTER TABLE extraction_runs ADD CONSTRAINT extraction_runs_scope_trigger_ck
             CHECK ((scope='base_document' AND trigger IS NULL)
                 OR (scope IN ('on_demand_chart','on_demand_source') AND jsonb_typeof(trigger)='object'))"""
    )
    op.execute(
        """ALTER TABLE extraction_runs ADD CONSTRAINT extraction_runs_scope_ck
             CHECK (scope IN ('base_document','on_demand_chart','on_demand_source'))"""
    )

    op.execute(
        """CREATE TABLE document_representations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_version_id uuid NOT NULL REFERENCES document_versions(id) ON DELETE RESTRICT,
            extraction_run_id uuid,
            representation_kind text NOT NULL CHECK (representation_kind IN ('legacy_pdf','docling_json','indexed_native')),
            parser_name text NOT NULL,
            parser_version text NOT NULL,
            options_sha256 text NOT NULL CHECK (options_sha256 ~ '^[0-9a-f]{64}$'),
            input_sha256 text NOT NULL CHECK (input_sha256 ~ '^[0-9a-f]{64}$'),
            generation integer NOT NULL DEFAULT 1 CHECK (generation > 0),
            status text NOT NULL CHECK (status IN ('queued','processing','ready','failed','retired')),
            manifest jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(manifest)='object'),
            artifact_storage_key text,
            artifact_sha256 text CHECK (artifact_sha256 IS NULL OR artifact_sha256 ~ '^[0-9a-f]{64}$'),
            error_code text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz,
            UNIQUE (id, document_version_id),
            UNIQUE (document_version_id, parser_name, parser_version, options_sha256, generation),
            UNIQUE (extraction_run_id),
            FOREIGN KEY (extraction_run_id, document_version_id)
                REFERENCES extraction_runs(id, document_version_id) ON DELETE RESTRICT,
            CHECK ((status='ready' AND artifact_storage_key IS NOT NULL AND artifact_sha256 IS NOT NULL AND completed_at IS NOT NULL)
                   OR status<>'ready')
        )"""
    )
    op.execute(
        """ALTER TABLE document_versions ADD COLUMN active_representation_id uuid"""
    )
    op.execute(
        """ALTER TABLE document_versions ADD CONSTRAINT document_versions_active_representation_fk
             FOREIGN KEY (active_representation_id,id)
             REFERENCES document_representations(id,document_version_id) ON DELETE RESTRICT"""
    )
    op.execute(
        """CREATE INDEX document_representations_version_status_idx
             ON document_representations(document_version_id,status,created_at DESC)"""
    )

    op.execute(
        """DO $$ DECLARE item record; BEGIN
             FOR item IN
               SELECT conname FROM pg_constraint
                WHERE conrelid='upload_intents'::regclass AND contype='c'
                  AND pg_get_constraintdef(oid) ILIKE '%declared_content_type%'
             LOOP
               EXECUTE format('ALTER TABLE upload_intents DROP CONSTRAINT %I', item.conname);
             END LOOP;
           END $$"""
    )
    op.execute(
        """ALTER TABLE upload_intents ADD CONSTRAINT upload_intents_content_type_ck
             CHECK (declared_content_type IN ('application/pdf','text/markdown','text/x-markdown',
               'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
               'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))"""
    )
    op.execute(
        """ALTER TABLE upload_intents ADD COLUMN source_format text NOT NULL DEFAULT 'pdf'
             CHECK (source_format IN ('pdf','markdown','docx','xlsx'))"""
    )
    op.execute(
        """UPDATE upload_intents SET source_format=CASE
             WHEN declared_content_type IN ('text/markdown','text/x-markdown') THEN 'markdown'
             WHEN declared_content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document' THEN 'docx'
             WHEN declared_content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' THEN 'xlsx'
             ELSE 'pdf' END"""
    )
    op.execute(
        """DO $$ DECLARE item record; BEGIN
             FOR item IN
               SELECT conname FROM pg_constraint
                WHERE conrelid='upload_intents'::regclass AND contype='c'
                  AND pg_get_constraintdef(oid) ILIKE '%page_count%IS NOT NULL%'
             LOOP
               EXECUTE format('ALTER TABLE upload_intents DROP CONSTRAINT %I', item.conname);
             END LOOP;
           END $$"""
    )
    op.execute(
        """ALTER TABLE upload_intents ADD CONSTRAINT upload_intents_completed_artifacts_ck
             CHECK (status<>'completed' OR (published_document_id IS NOT NULL AND verified_sha256 IS NOT NULL
               AND completed_at IS NOT NULL AND (source_format<>'pdf' OR page_count IS NOT NULL)))"""
    )
    op.execute(
        """CREATE INDEX upload_intents_format_active_idx
             ON upload_intents(owner_id,source_format,status,created_at DESC)
             WHERE status IN ('created','finalizing','validating')"""
    )

    op.execute(
        """CREATE TABLE source_region_bindings (
            source_region_id uuid PRIMARY KEY,
            extraction_run_id uuid NOT NULL,
            document_version_id uuid NOT NULL,
            representation_id uuid NOT NULL,
            item_ref text NOT NULL,
            selector jsonb NOT NULL CHECK (jsonb_typeof(selector)='object'),
            origins jsonb NOT NULL CHECK (jsonb_typeof(origins)='array' AND jsonb_array_length(origins)>0),
            schema_version integer NOT NULL DEFAULT 1 CHECK (schema_version > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (source_region_id,extraction_run_id)
                REFERENCES source_regions(id,extraction_run_id) ON DELETE RESTRICT,
            FOREIGN KEY (extraction_run_id,document_version_id)
                REFERENCES extraction_runs(id,document_version_id) ON DELETE RESTRICT,
            FOREIGN KEY (representation_id,document_version_id)
                REFERENCES document_representations(id,document_version_id) ON DELETE RESTRICT,
            UNIQUE (representation_id,item_ref)
        )"""
    )
    op.execute(
        """CREATE INDEX source_region_bindings_version_idx
             ON source_region_bindings(document_version_id,representation_id)"""
    )
    # A binding is part of a published citation's provenance. It may only be
    # removed by the explicit guest-purge transaction; corrections/reparses
    # create a new source row and binding instead of rewriting this one.
    op.execute(
        """CREATE TRIGGER source_region_bindings_immutable_trg
             BEFORE UPDATE OR DELETE ON source_region_bindings
             FOR EACH ROW EXECUTE FUNCTION app_deny_revision_mutation()"""
    )
    op.execute(
        """CREATE TABLE document_renditions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_version_id uuid NOT NULL REFERENCES document_versions(id) ON DELETE RESTRICT,
            representation_id uuid NOT NULL,
            rendition_kind text NOT NULL CHECK (rendition_kind IN ('pdf_preview','docx_html','xlsx_preview','thumbnail')),
            generator_name text NOT NULL,
            generator_version text NOT NULL,
            options_sha256 text NOT NULL CHECK (options_sha256 ~ '^[0-9a-f]{64}$'),
            status text NOT NULL CHECK (status IN ('queued','processing','ready','failed','retired')),
            storage_key text,
            artifact_sha256 text CHECK (artifact_sha256 IS NULL OR artifact_sha256 ~ '^[0-9a-f]{64}$'),
            error_code text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            completed_at timestamptz,
            FOREIGN KEY (representation_id,document_version_id)
                REFERENCES document_representations(id,document_version_id) ON DELETE RESTRICT,
            UNIQUE (representation_id,rendition_kind,generator_name,generator_version,options_sha256),
            CHECK ((status='ready' AND storage_key IS NOT NULL AND artifact_sha256 IS NOT NULL AND completed_at IS NOT NULL)
                   OR status<>'ready')
        )"""
    )
    op.execute(
        """CREATE INDEX document_renditions_version_idx
             ON document_renditions(document_version_id,rendition_kind,status)"""
    )

    # Backfill a representation per historical base extraction. This records
    # what already exists; it does not re-run Docling or mutate completed data.
    op.execute(
        """INSERT INTO document_representations
             (document_version_id,extraction_run_id,representation_kind,parser_name,parser_version,
              options_sha256,input_sha256,generation,status,manifest)
           SELECT er.document_version_id,er.id,
                  CASE WHEN dv.content_type='application/pdf' THEN 'legacy_pdf' ELSE 'indexed_native' END,
                  COALESCE(er.extractor_name,'legacy'),COALESCE(er.extractor_version,'unknown'),
                  repeat('0',64),
                  CASE WHEN COALESCE(er.input_sha256,dv.file_hash) ~ '^[0-9a-f]{64}$'
                       THEN COALESCE(er.input_sha256,dv.file_hash) ELSE repeat('0',64) END,
                  GREATEST(er.run_no,1),
                  CASE er.status WHEN 'failed' THEN 'failed' ELSE 'retired' END,
                  jsonb_build_object('legacy_backfill',true,'artifact_not_backfilled',true,'scope',er.scope,'run_no',er.run_no)
             FROM extraction_runs er
             JOIN document_versions dv ON dv.id=er.document_version_id
            WHERE er.scope='base_document'
           ON CONFLICT (extraction_run_id) DO NOTHING"""
    )
    op.execute(
        """INSERT INTO source_region_bindings
             (source_region_id,extraction_run_id,document_version_id,representation_id,item_ref,selector,origins)
           SELECT sr.id,sr.extraction_run_id,er.document_version_id,dr.id,
                  '#/legacy_regions/' || sr.id::text,
                  jsonb_strip_nulls(jsonb_build_object(
                    'type','pdf_region','page',sr.page_number,'bbox',sr.bbox)),
                  jsonb_build_array(jsonb_strip_nulls(jsonb_build_object(
                    'type','pdf_region','page',sr.page_number,'bbox',sr.bbox)))
             FROM source_regions sr
             JOIN extraction_runs er ON er.id=sr.extraction_run_id
             JOIN document_representations dr ON dr.extraction_run_id=er.id
           ON CONFLICT (source_region_id) DO NOTHING"""
    )
    op.execute(
        """UPDATE document_versions dv
              SET active_representation_id=(
                SELECT dr.id
                  FROM document_representations dr
                  JOIN extraction_runs er ON er.id=dr.extraction_run_id
                 WHERE dr.document_version_id=dv.id AND er.scope='base_document'
                   AND dr.status='ready'
                 ORDER BY er.run_no DESC LIMIT 1
              )"""
    )


def downgrade() -> None:
    op.execute(
        """DO $$ BEGIN
             IF EXISTS (SELECT 1 FROM document_versions WHERE source_format<>'pdf' OR (content_type<>'application/pdf' AND status IN ('ready','failed') AND page_count IS NULL))
                OR EXISTS (SELECT 1 FROM upload_intents WHERE source_format<>'pdf')
                OR EXISTS (SELECT 1 FROM source_regions WHERE page_number IS NULL)
                OR EXISTS (SELECT 1 FROM extraction_runs WHERE scope='on_demand_source') THEN
                 RAISE EXCEPTION 'Cannot downgrade multi-format migration after non-PDF or format-neutral source data has been stored';
             END IF;
           END $$"""
    )
    # The backfilled sidecar is additive and can be removed, but active links
    # must be cleared before dropping the representation table.
    op.execute("ALTER TABLE document_versions DROP CONSTRAINT IF EXISTS document_versions_active_representation_fk")
    op.execute("ALTER TABLE document_versions DROP COLUMN IF EXISTS active_representation_id")
    op.execute("DROP TABLE IF EXISTS document_renditions")
    op.execute("DROP TABLE IF EXISTS source_region_bindings")
    op.execute("DROP TABLE IF EXISTS document_representations")
    op.execute("ALTER TABLE extraction_runs DROP CONSTRAINT IF EXISTS extraction_runs_scope_trigger_ck")
    op.execute("ALTER TABLE extraction_runs DROP CONSTRAINT IF EXISTS extraction_runs_scope_ck")
    op.execute(
        """ALTER TABLE extraction_runs ADD CONSTRAINT extraction_runs_scope_trigger_ck
             CHECK ((scope='base_document' AND trigger IS NULL)
                 OR (scope='on_demand_chart' AND jsonb_typeof(trigger)='object'))"""
    )
    op.execute(
        """ALTER TABLE extraction_runs ADD CONSTRAINT extraction_runs_scope_ck
             CHECK (scope IN ('base_document','on_demand_chart'))"""
    )
    op.execute("ALTER TABLE source_regions DROP CONSTRAINT IF EXISTS source_regions_page_number_ck")
    op.execute("ALTER TABLE source_regions ALTER COLUMN page_number SET NOT NULL")
    op.execute("ALTER TABLE source_regions ADD CONSTRAINT source_regions_page_number_check CHECK (page_number > 0)")
    op.execute("ALTER TABLE document_versions DROP CONSTRAINT IF EXISTS document_versions_page_count_ck")
    op.execute("ALTER TABLE document_versions ADD CONSTRAINT document_versions_check CHECK (status NOT IN ('ready','failed') OR page_count IS NOT NULL)")
    op.execute("ALTER TABLE document_versions DROP CONSTRAINT IF EXISTS document_versions_format_mime_ck")
    op.execute("DROP INDEX IF EXISTS upload_intents_format_active_idx")
    op.execute("ALTER TABLE upload_intents DROP CONSTRAINT IF EXISTS upload_intents_completed_artifacts_ck")
    op.execute("ALTER TABLE upload_intents DROP COLUMN IF EXISTS source_format")
    op.execute("ALTER TABLE upload_intents DROP CONSTRAINT IF EXISTS upload_intents_content_type_ck")
    op.execute("ALTER TABLE upload_intents ADD CONSTRAINT upload_intents_declared_content_type_check CHECK (declared_content_type='application/pdf')")
    op.execute("ALTER TABLE document_versions DROP COLUMN IF EXISTS source_format")
