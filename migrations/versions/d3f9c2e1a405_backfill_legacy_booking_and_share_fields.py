"""backfill legacy booking tech_work_status and referral_share branch_id

Revision ID: d3f9c2e1a405
Revises: c2e8a1b4d902
Create Date: 2026-12-11 16:30:00.000000

Idempotent backfill for pre-release rows after c2e8a1b4d902:
1. Populate referral_share.branch_id from test_booking.branch_id where NULL.
2. Mark historical (>1 day old) non-appointment, non-transferred-out bookings
   still holding default tech_work_status='Preparing' with tech_done_at IS NULL
   as 'Done' so historical reports/queues do not show old cases as 'Waiting'.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'd3f9c2e1a405'
down_revision = 'c2e8a1b4d902'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Backfill referral_share.branch_id from test_booking.branch_id
    op.execute("""
        UPDATE referral_share AS rs
        SET branch_id = tb.branch_id
        FROM test_booking AS tb
        WHERE rs.booking_id = tb.id
          AND rs.branch_id IS NULL;
    """)

    # 2. Backfill historical test_booking.tech_work_status='Done' for pre-release cases
    op.execute("""
        UPDATE test_booking
        SET tech_work_status = 'Done'
        WHERE tech_work_status = 'Preparing'
          AND tech_done_at IS NULL
          AND COALESCE(is_appointment, FALSE) = FALSE
          AND COALESCE(is_transferred_out, FALSE) = FALSE
          AND create_at < NOW() - INTERVAL '1 day';
    """)


def downgrade():
    # Revert only rows that have no tech_done_at timestamp (meaning they were backfilled, not marked via UI)
    op.execute("""
        UPDATE test_booking
        SET tech_work_status = 'Preparing'
        WHERE tech_work_status = 'Done'
          AND tech_done_at IS NULL
          AND COALESCE(is_appointment, FALSE) = FALSE
          AND COALESCE(is_transferred_out, FALSE) = FALSE
          AND create_at < NOW() - INTERVAL '1 day';
    """)
