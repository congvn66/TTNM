"""Record recoverable archive operations without copying source content."""

from alembic import op

revision = "0023_archive_operations"
down_revision = "0022_native_source_scope"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE archive_operations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        owner_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        resource_kind text NOT NULL CHECK(resource_kind IN ('project','session','document','folder')),
        resource_id uuid NOT NULL, display_name text NOT NULL,
        archived_at timestamptz NOT NULL DEFAULT now(), restored_at timestamptz,
        members jsonb NOT NULL CHECK(jsonb_typeof(members)='object'),
        context jsonb NOT NULL DEFAULT '{}'::jsonb CHECK(jsonb_typeof(context)='object'),
        CHECK(restored_at IS NULL OR restored_at>=archived_at))""")
    op.execute(
        "CREATE UNIQUE INDEX archive_active_root_uk ON archive_operations(owner_id,resource_kind,resource_id) WHERE restored_at IS NULL"
    )
    op.execute(
        "CREATE INDEX archive_owner_page_idx ON archive_operations(owner_id,archived_at DESC,id DESC) WHERE restored_at IS NULL"
    )
    # Historical deletions were not grouped. Never guess which children belonged to a deletion.
    for table, kind, label, context in [
        ("projects", "project", "name", "'{}'::jsonb"),
        ("chats", "session", "title", "jsonb_build_object('project_id',r.project_id)"),
        (
            "folders",
            "folder",
            "name",
            "jsonb_build_object('project_id',r.project_id,'parent_id',r.parent_id)",
        ),
        (
            "documents",
            "document",
            "title",
            "jsonb_build_object('project_id',(SELECT pd.project_id FROM project_documents pd WHERE pd.document_id=r.id AND pd.owner_id=r.owner_id ORDER BY pd.added_at LIMIT 1),'chat_id',(SELECT cd.chat_id FROM chat_documents cd JOIN document_versions dv ON dv.id=cd.document_version_id JOIN chats c ON c.id=cd.chat_id WHERE dv.document_id=r.id AND c.owner_id=r.owner_id ORDER BY c.created_at LIMIT 1))",
        ),
    ]:
        op.execute(
            f"""INSERT INTO archive_operations(owner_id,resource_kind,resource_id,display_name,archived_at,members,context)
            SELECT r.owner_id,'{kind}',r.id,r.{label},r.deleted_at,jsonb_build_object('{table}',jsonb_build_array(r.id)),{context}
            FROM {table} r JOIN users u ON u.id=r.owner_id AND u.deleted_at IS NULL WHERE r.deleted_at IS NOT NULL"""
        )
    op.execute("ALTER TABLE archive_operations ENABLE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON archive_operations FROM PUBLIC")
    op.execute("""DO $$ DECLARE role_name text; BEGIN
        FOREACH role_name IN ARRAY ARRAY['anon','authenticated'] LOOP
            IF to_regrole(role_name) IS NOT NULL THEN EXECUTE format('REVOKE ALL ON archive_operations FROM %I',role_name); END IF;
        END LOOP; END $$""")


def downgrade():
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM archive_operations) THEN
        RAISE EXCEPTION 'Archive history exists; restore a backup instead of dropping recovery metadata';
        END IF; END $$""")
    op.drop_table("archive_operations")
