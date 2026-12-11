"""add transferred out columns and dual share support

Revision ID: b14c92df7801
Revises: a37b3a49878a
Create Date: 2026-11-30 09:42:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b14c92df7801'
down_revision = 'a37b3a49878a'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Drop mr_no unique constraint to allow multi-branch transfer retention
    op.execute("ALTER TABLE test_booking DROP CONSTRAINT IF EXISTS test_booking_mr_no_key")

    # 2. Add columns to test_booking
    op.execute("""
        ALTER TABLE test_booking 
        ADD COLUMN IF NOT EXISTS is_transferred_out BOOLEAN DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS transferred_to_branch_id INTEGER,
        ADD COLUMN IF NOT EXISTS transferred_to_booking_id INTEGER,
        ADD COLUMN IF NOT EXISTS transferred_from_branch_id INTEGER,
        ADD COLUMN IF NOT EXISTS transferred_from_booking_id INTEGER,
        ADD COLUMN IF NOT EXISTS transferred_cash_held NUMERIC(10, 2) DEFAULT 0.0,
        ADD COLUMN IF NOT EXISTS transfer_reason TEXT,
        ADD COLUMN IF NOT EXISTS transferred_at TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS transferred_by INTEGER;
    """)

    # 3. Add branch_id to referral_share
    op.execute("""
        ALTER TABLE referral_share
        ADD COLUMN IF NOT EXISTS branch_id INTEGER;
    """)


def downgrade():
    pass
