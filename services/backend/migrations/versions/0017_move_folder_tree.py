"""Allow atomic cross-project moves of complete folder trees."""

from __future__ import annotations

from alembic import op


revision = "0017_move_folder_tree"
down_revision = "0016_chart_prefetch_cache"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE folders DROP CONSTRAINT folders_parent_id_project_id_owner_id_fkey")
    op.execute(
        """ALTER TABLE folders ADD CONSTRAINT folders_parent_id_project_id_owner_id_fkey
           FOREIGN KEY (parent_id,project_id,owner_id) REFERENCES folders(id,project_id,owner_id)
           ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED"""
    )
    op.execute("ALTER TABLE project_documents DROP CONSTRAINT project_documents_folder_fk")
    op.execute(
        """ALTER TABLE project_documents ADD CONSTRAINT project_documents_folder_fk
           FOREIGN KEY (folder_id,project_id,owner_id) REFERENCES folders(id,project_id,owner_id)
           ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED"""
    )


def downgrade() -> None:
    op.execute("ALTER TABLE project_documents DROP CONSTRAINT project_documents_folder_fk")
    op.execute(
        """ALTER TABLE project_documents ADD CONSTRAINT project_documents_folder_fk
           FOREIGN KEY (folder_id,project_id,owner_id) REFERENCES folders(id,project_id,owner_id)
           ON DELETE RESTRICT"""
    )
    op.execute("ALTER TABLE folders DROP CONSTRAINT folders_parent_id_project_id_owner_id_fkey")
    op.execute(
        """ALTER TABLE folders ADD CONSTRAINT folders_parent_id_project_id_owner_id_fkey
           FOREIGN KEY (parent_id,project_id,owner_id) REFERENCES folders(id,project_id,owner_id)
           ON DELETE RESTRICT"""
    )
