"""Add system_expense_head_mappings table for admin-configurable head IDs.

Revision ID: f8c9d0e1a209
Revises: f1b2c3d4e507
Create Date: 2026-12-22 03:30:00.000000
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'f8c9d0e1a209'
down_revision = 'f1b2c3d4e507'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS system_expense_head_mappings (
            branch_id INTEGER NOT NULL DEFAULT 0,
            role_key VARCHAR(40) NOT NULL,
            expense_head_id INTEGER NOT NULL REFERENCES expense_head(id) ON DELETE CASCADE,
            updated_by INTEGER NULL,
            updated_at TIMESTAMPTZ NULL,
            PRIMARY KEY (branch_id, role_key)
        );
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS system_expense_head_mappings;")
