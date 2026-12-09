"""Keep source text in immutable R2 artifacts and evidence edits in revisions.

PostgreSQL stores source locators and typed numeric facts. Text evidence is
resolved from its extraction artifact through the existing source-region and
representation references. Only user-authored text changes remain in revisions.
"""

from __future__ import annotations

from alembic import op
import re

revision = "0020_evidence_text_references"
down_revision = "0019_remove_source_text"
branch_labels = None
depends_on = None


def _install_exact_compaction_guards() -> list[str]:
    """Permit only this migration's canonical copy removal; restore exact definitions before commit.

    Function DDL is transactional: other sessions keep their original guards.
    The predicates cannot change an edited value, revision identity or source locator.
    """
    predicates = {
        "app_deny_revision_mutation": """
            IF TG_OP='UPDATE' AND TG_TABLE_SCHEMA='public' AND TG_TABLE_NAME='evidence_revisions' THEN
                IF OLD.action='initialize' AND NEW.text_value IS NULL
                   AND (to_jsonb(NEW)-'text_value') = (to_jsonb(OLD)-'text_value') THEN
                    RETURN NEW;
                END IF;
            ELSIF TG_OP='UPDATE' AND TG_TABLE_SCHEMA='public' AND TG_TABLE_NAME='answer_revisions' THEN
                IF (to_jsonb(NEW)-ARRAY['assessment','result']) = (to_jsonb(OLD)-ARRAY['assessment','result'])
                   AND NEW.assessment IS NOT DISTINCT FROM pg_temp.strip_source_citation_payload(OLD.assessment)
                   AND NEW.result IS NOT DISTINCT FROM pg_temp.strip_source_citation_payload(OLD.result) THEN
                    RETURN NEW;
                END IF;
            END IF;
        """,
        "app_guard_extraction_payload": """
            IF TG_OP='UPDATE' AND TG_TABLE_SCHEMA='public' AND TG_TABLE_NAME='source_regions' THEN
                IF (to_jsonb(NEW)-'meta') = (to_jsonb(OLD)-'meta')
                   AND NEW.meta = OLD.meta-ARRAY['value','display_value','raw_value','formula','cached_value']
                   AND EXISTS(SELECT 1 FROM extraction_runs er JOIN document_versions dv ON dv.id=er.document_version_id
                              WHERE er.id=OLD.extraction_run_id AND dv.source_format='xlsx') THEN
                    RETURN NEW;
                END IF;
            END IF;
        """,
    }
    originals = []
    for function, predicate in predicates.items():
        definition = (
            op.get_bind()
            .exec_driver_sql(
                "SELECT pg_get_functiondef(%s::regprocedure)",
                ("public." + function + "()",),
            )
            .scalar_one()
        )
        match = re.search(r"(?im)^\s*BEGIN\s*$", definition)
        if match is None:
            raise RuntimeError(
                "Unsupported immutable guard definition; review migration before applying"
            )
        originals.append(definition)
        op.execute(
            definition[: match.end()] + "\n" + predicate + definition[match.end() :]
        )
    return originals


def upgrade() -> None:
    # Refuse to erase text if its source cannot be found through the versioned
    # representation graph. This checks DB references; operations must still
    # verify the referenced R2 objects before applying the migration live.
    op.execute("""DO $$ BEGIN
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
           END $$""")

    # Initial revisions copied source text verbatim. Remove only those baseline
    # copies; user edits and their audit history remain intact.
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
    originals = _install_exact_compaction_guards()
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
    op.execute(
        "UPDATE evidence_revisions SET text_value=NULL WHERE action='initialize'"
    )
    op.execute("""UPDATE answer_revisions
              SET assessment = pg_temp.strip_source_citation_payload(assessment),
                  result = pg_temp.strip_source_citation_payload(result)
            WHERE assessment IS NOT NULL OR result IS NOT NULL""")
    op.execute("""UPDATE request_keys
              SET response = pg_temp.strip_source_citation_payload(response)
            WHERE response IS NOT NULL""")
    op.execute(
        """UPDATE source_regions sr
              SET meta = sr.meta - ARRAY['value','display_value','raw_value','formula','cached_value']
            WHERE EXISTS(SELECT 1 FROM extraction_runs er JOIN document_versions dv ON dv.id=er.document_version_id
                          WHERE er.id=sr.extraction_run_id AND dv.source_format='xlsx')"""
    )

    for definition in originals:
        op.execute(definition)
    op.execute("DROP FUNCTION pg_temp.strip_source_citation_payload(jsonb, boolean)")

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
