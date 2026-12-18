"""Add test_booking_details.discount_amount and consolidate portal settings tables.

Revision ID: e7a4b9c2d108
Revises: d3f9c2e1a405
Create Date: 2026-12-19 04:45:00.000000
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'e7a4b9c2d108'
down_revision = 'd3f9c2e1a405'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Per-test discount column on test_booking_details
    op.execute("""
        ALTER TABLE test_booking_details
        ADD COLUMN IF NOT EXISTS discount_amount NUMERIC(10, 2) DEFAULT 0;
    """)

    # 2. Biometric user ID on employees (if table exists)
    op.execute("""
        DO $$
        BEGIN
            IF to_regclass('public.employees') IS NOT NULL THEN
                ALTER TABLE employees ADD COLUMN IF NOT EXISTS biometric_user_id VARCHAR(64);
            END IF;
        END $$;
    """)

    # 3. Centralized sticker size settings
    op.execute("""
        CREATE TABLE IF NOT EXISTS sticker_size_settings (
            id INTEGER PRIMARY KEY DEFAULT 1,
            patient_sticker_size VARCHAR(16) NOT NULL DEFAULT '4x5',
            day_closing_sticker_size VARCHAR(16) NOT NULL DEFAULT '4x5',
            updated_by INTEGER NULL,
            updated_at TIMESTAMPTZ NULL
        );
    """)
    op.execute("""
        INSERT INTO sticker_size_settings (id, patient_sticker_size, day_closing_sticker_size)
        VALUES (1, '4x5', '4x5')
        ON CONFLICT (id) DO NOTHING;
    """)

    # 4. Force logout & login lockout table
    op.execute("""
        CREATE TABLE IF NOT EXISTS user_force_logouts (
            user_id INTEGER PRIMARY KEY REFERENCES "user"(id) ON DELETE CASCADE,
            forced_at TIMESTAMPTZ NOT NULL,
            locked_until TIMESTAMPTZ NOT NULL,
            forced_by INTEGER NULL,
            reason TEXT NULL
        );
    """)

    # 5. Notification flow toggles
    op.execute("""
        CREATE TABLE IF NOT EXISTS notification_flow_settings (
            flow_key VARCHAR(80) PRIMARY KEY,
            is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NULL,
            updated_by INTEGER NULL
        );
    """)

    # 6. Referring-doctor WhatsApp template settings
    op.execute("""
        CREATE TABLE IF NOT EXISTS whatsapp_template_settings (
            id INTEGER PRIMARY KEY DEFAULT 1,
            template_body TEXT NOT NULL,
            include_case_info BOOLEAN NOT NULL DEFAULT FALSE,
            updated_by INTEGER NULL,
            updated_at TIMESTAMPTZ NULL
        );
    """)

    # 7. Scheduled email idempotency runs
    op.execute("""
        CREATE TABLE IF NOT EXISTS scheduled_email_runs (
            id SERIAL PRIMARY KEY,
            job_key VARCHAR(64) NOT NULL,
            lab_date DATE NOT NULL,
            branch_id INTEGER NOT NULL DEFAULT 0,
            status VARCHAR(32) NOT NULL DEFAULT 'sent',
            details TEXT NULL,
            sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (job_key, lab_date, branch_id)
        );
    """)


def downgrade():
    op.execute("ALTER TABLE test_booking_details DROP COLUMN IF EXISTS discount_amount;")
    op.execute("DROP TABLE IF EXISTS sticker_size_settings;")
    op.execute("DROP TABLE IF EXISTS user_force_logouts;")
    op.execute("DROP TABLE IF EXISTS whatsapp_template_settings;")
