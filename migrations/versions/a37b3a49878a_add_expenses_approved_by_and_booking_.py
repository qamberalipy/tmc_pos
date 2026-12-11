"""add expenses approved_by and booking_refund_logs

Revision ID: a37b3a49878a
Revises: 34340d79d8cf
Create Date: 2026-11-30 07:15:09.393913

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a37b3a49878a'
down_revision = '34340d79d8cf'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE IF NOT EXISTS booking_refund_logs (
            id SERIAL PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            mr_no VARCHAR(225),
            patient_name VARCHAR(225) NOT NULL,
            contact_no VARCHAR(20),
            branch_id INTEGER NOT NULL,
            refund_amount NUMERIC(10, 2),
            reason TEXT,
            tests_summary TEXT,
            approved_by_user_id INTEGER NOT NULL REFERENCES "user"(id),
            initiated_by_user_id INTEGER NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE
        );
    """)

    # Ensure every base column exists if booking_refund_logs was created earlier outside Alembic
    op.execute("""
        ALTER TABLE booking_refund_logs
        ADD COLUMN IF NOT EXISTS booking_id INTEGER,
        ADD COLUMN IF NOT EXISTS mr_no VARCHAR(225),
        ADD COLUMN IF NOT EXISTS patient_name VARCHAR(225),
        ADD COLUMN IF NOT EXISTS contact_no VARCHAR(20),
        ADD COLUMN IF NOT EXISTS branch_id INTEGER,
        ADD COLUMN IF NOT EXISTS refund_amount NUMERIC(10, 2),
        ADD COLUMN IF NOT EXISTS reason TEXT,
        ADD COLUMN IF NOT EXISTS tests_summary TEXT,
        ADD COLUMN IF NOT EXISTS approved_by_user_id INTEGER,
        ADD COLUMN IF NOT EXISTS initiated_by_user_id INTEGER,
        ADD COLUMN IF NOT EXISTS created_at TIMESTAMP WITH TIME ZONE;
    """)

    op.execute("CREATE INDEX IF NOT EXISTS ix_booking_refund_logs_booking_id ON booking_refund_logs (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_booking_refund_logs_branch_id ON booking_refund_logs (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_booking_refund_logs_created_at ON booking_refund_logs (created_at);")

    op.execute("""
        ALTER TABLE expenses
        ADD COLUMN IF NOT EXISTS approved_by VARCHAR(150);
    """)


def downgrade():
    # Documented no-op: booking_refund_logs or expenses.approved_by may have pre-existed
    # outside Alembic in production, so dropping them could cause data loss.
    pass
