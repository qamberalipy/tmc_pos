"""sync notification_flow_settings and scheduled_email_runs columns

Revision ID: f1b2c3d4e507
Revises: e7a4b9c2d108
Create Date: 2026-12-20 22:45:00.000000

Adds columns/indexes from runtime DDL in app/utils/notification_flows.py,
app/utils/scheduled_emails.py, and app/blueprints/admin/attendance_services.py
that were omitted or narrower in e7a4b9c2d108.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'f1b2c3d4e507'
down_revision = 'e7a4b9c2d108'
branch_labels = None
depends_on = None


def upgrade():
    # 1. notification_flow_settings: add missing updated_by_name, widen flow_key to 100, ensure default on updated_at
    op.execute("""
        ALTER TABLE notification_flow_settings
        ADD COLUMN IF NOT EXISTS updated_by_name VARCHAR(120) NULL;
    """)
    op.execute("""
        ALTER TABLE notification_flow_settings
        ALTER COLUMN flow_key TYPE VARCHAR(100);
    """)
    op.execute("""
        ALTER TABLE notification_flow_settings
        ALTER COLUMN updated_at SET DEFAULT NOW();
    """)

    # 2. scheduled_email_runs: widen job_key to 80 and ensure status/details/unique index exist
    op.execute("""
        ALTER TABLE scheduled_email_runs
        ALTER COLUMN job_key TYPE VARCHAR(80);
    """)
    op.execute("""
        ALTER TABLE scheduled_email_runs
        ADD COLUMN IF NOT EXISTS status VARCHAR(32) NOT NULL DEFAULT 'sent',
        ADD COLUMN IF NOT EXISTS details TEXT NULL;
    """)
    op.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS uq_scheduled_email_runs_job_date_branch
        ON scheduled_email_runs (job_key, lab_date, branch_id);
    """)

    # 3. employees.biometric_user_id index (guarded if employees exists)
    op.execute("""
        DO $$
        BEGIN
            IF to_regclass('public.employees') IS NOT NULL THEN
                CREATE INDEX IF NOT EXISTS ix_employees_biometric_user_id
                ON employees (biometric_user_id);
            END IF;
        END $$;
    """)


def downgrade():
    # Documented no-op: never drop data-bearing columns or indexes on rollback.
    pass
