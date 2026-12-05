"""Keep source text in immutable R2 artifacts and evidence edits in revisions.

PostgreSQL stores source locators and typed numeric facts. Text evidence is
resolved from its extraction artifact through the existing source-region and
representation references. Only user-authored text changes remain in revisions.
"""

from __future__ import annotations

from alembic import op


revision = "0020_evidence_text_references"
down_revision = "0019_remove_source_text"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Refuse to erase text if its source cannot be found through the versioned
    # representation graph. This checks DB references; operations must still
    # verify the referenced R2 objects before applying the migration live.
    op.execute(
        """DO $$ BEGIN
             IF EXISTS (
                 SELECT 1
                   FROM extracted_evidences ee
                   JOIN source_regions sr ON sr.id=ee.source_region_id
                   JOIN extraction_runs er ON er.id=ee.extraction_run_id
                   LEFT JOIN source_region_bindings b ON b.source_region_id=sr.id
                   LEFT JOIN document_representations dr
                     ON dr.id=b.representation_id AND dr.document_version_id=b.document_version_id
                  WHERE ee.value_kind='text' AND ee.data_status='valid'
                    AND (b.source_region_id IS NULL OR dr.id IS NULL OR dr.status <> 'ready'
                         OR dr.artifact_storage_key IS NULL)
             ) THEN
                 RAISE EXCEPTION 'Cannot remove source text: some evidence has no ready representation artifact';
             END IF;
           END $$"""
    )

    # Initial revisions copied source text verbatim. Remove only those baseline
    # copies; user edits and their audit history remain intact.
    op.execute(
        "UPDATE evidence_revisions SET text_value=NULL WHERE action='initialize'"
    )
    # Citation payloads can occur at multiple levels (assessment.citations,
    # structured_answer claims, and nested source objects). Remove copied
    # source fields only inside citation objects; preserve the answer/claim text.
    op.execute(
        """CREATE OR REPLACE FUNCTION pg_temp.strip_source_citation_payload(node jsonb, inside_citation boolean DEFAULT false)
             RETURNS jsonb LANGUAGE plpgsql IMMUTABLE AS $function$
           DECLARE sanitized jsonb; item record; citation_context boolean;
           BEGIN
             IF jsonb_typeof(node)='object' THEN
               citation_context := inside_citation OR node ? 'source_region_id';
               IF citation_context THEN
                 node := node - ARRAY[
                   'quote','text','raw_text','source_text','excerpt','value',
                   'display_value','raw_value','formula','cached_value'
                 ]::text[];
               END IF;
               sanitized := '{}'::jsonb;
               FOR item IN SELECT key, value FROM jsonb_each(node) LOOP
                 sanitized := sanitized || jsonb_build_object(
                   item.key, pg_temp.strip_source_citation_payload(
                     item.value, citation_context OR lower(item.key)='citations'
                   )
                 );
               END LOOP;
               RETURN sanitized;
             ELSIF jsonb_typeof(node)='array' THEN
               SELECT COALESCE(jsonb_agg(
                        pg_temp.strip_source_citation_payload(value, inside_citation) ORDER BY ordinal
                      ), '[]'::jsonb)
                 INTO sanitized
                 FROM jsonb_array_elements(node) WITH ORDINALITY AS entries(value, ordinal);
               RETURN sanitized;
             END IF;
             RETURN node;
           END
           $function$"""
    )
    op.execute(
        """UPDATE answer_revisions
              SET assessment = pg_temp.strip_source_citation_payload(assessment),
                  result = pg_temp.strip_source_citation_payload(result)
            WHERE assessment IS NOT NULL OR result IS NOT NULL"""
    )
    op.execute(
        """UPDATE request_keys
              SET response = pg_temp.strip_source_citation_payload(response)
            WHERE response IS NOT NULL"""
    )
    op.execute("DROP FUNCTION pg_temp.strip_source_citation_payload(jsonb, boolean)")
    op.execute(
        """UPDATE source_regions
              SET meta = meta - ARRAY['value','display_value','raw_value','formula','cached_value']
            WHERE meta->>'source_format'='xlsx'"""
    )

    op.execute(
        "ALTER TABLE extracted_evidences DROP CONSTRAINT IF EXISTS extracted_evidences_value_shape_check"
    )
    op.execute(
        "ALTER TABLE extracted_evidences DROP CONSTRAINT IF EXISTS extracted_evidences_check"
    )
    op.execute("ALTER TABLE extracted_evidences DROP COLUMN IF EXISTS raw_text")
    op.execute(
        """ALTER TABLE extracted_evidences ADD CONSTRAINT extracted_evidences_value_shape_check
           CHECK (
             (data_status='valid' AND value_kind='number' AND raw_value IS NOT NULL)
             OR (data_status='valid' AND value_kind='text' AND raw_value IS NULL)
             OR (data_status IN ('missing','unreadable','ambiguous','error') AND raw_value IS NULL)
           )"""
    )

    op.execute(
        "ALTER TABLE evidence_revisions DROP CONSTRAINT IF EXISTS evidence_revisions_value_shape_check"
    )
    op.execute(
        """ALTER TABLE evidence_revisions ADD CONSTRAINT evidence_revisions_value_shape_check
           CHECK (
             (data_status='valid' AND value_kind='number' AND numeric_value IS NOT NULL AND text_value IS NULL)
             OR (data_status='valid' AND value_kind='text' AND numeric_value IS NULL
                 AND (text_value IS NOT NULL OR action='initialize'))
             OR (data_status IN ('missing','unreadable','ambiguous','error')
                 AND numeric_value IS NULL AND text_value IS NULL)
           )"""
    )


def downgrade() -> None:
    # Restores a compatibility column, not the deleted duplicate snapshots.
    # Legacy code can repopulate it from the immutable R2 artifact on a new run.
    op.execute(
        "ALTER TABLE extracted_evidences DROP CONSTRAINT IF EXISTS extracted_evidences_value_shape_check"
    )
    op.execute("ALTER TABLE extracted_evidences ADD COLUMN IF NOT EXISTS raw_text text")
    op.execute(
        """ALTER TABLE extracted_evidences ADD CONSTRAINT extracted_evidences_value_shape_check
           CHECK (
             (data_status='valid' AND value_kind='number' AND raw_value IS NOT NULL)
             OR (data_status='valid' AND value_kind='text' AND raw_value IS NULL)
             OR (data_status IN ('missing','unreadable','ambiguous','error') AND raw_value IS NULL AND raw_text IS NULL)
           )"""
    )
    op.execute(
        "ALTER TABLE evidence_revisions DROP CONSTRAINT IF EXISTS evidence_revisions_value_shape_check"
    )
    op.execute(
        """ALTER TABLE evidence_revisions ADD CONSTRAINT evidence_revisions_value_shape_check
           CHECK (
             (data_status='valid' AND value_kind='number' AND numeric_value IS NOT NULL AND text_value IS NULL)
             OR (data_status='valid' AND value_kind='text' AND text_value IS NOT NULL AND numeric_value IS NULL)
             OR (data_status IN ('missing','unreadable','ambiguous','error') AND numeric_value IS NULL AND text_value IS NULL)
           )"""
    )
