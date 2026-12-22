"""Harden system_expense_head_mappings constraints, index, and default backfill.

Revision ID: g9d1e2f3a410
Revises: f8c9d0e1a209
Create Date: 2026-12-22 23:10:00.000000

Ensures any existing database where system_expense_head_mappings was created
prior to FK/index enforcement gets:
  - missing audit columns (updated_by, updated_at)
  - orphan mapping cleanup
  - named FK constraint on expense_head(id) ON DELETE CASCADE
  - index on expense_head_id
  - idempotent global (branch_id=0) default backfill for active heads
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = 'g9d1e2f3a410'
down_revision = 'f8c9d0e1a209'
branch_labels = None
depends_on = None


def upgrade():
    # 1. Ensure table and all expected columns exist
    op.execute("""
        CREATE TABLE IF NOT EXISTS system_expense_head_mappings (
            branch_id INTEGER NOT NULL DEFAULT 0,
            role_key VARCHAR(40) NOT NULL,
            expense_head_id INTEGER NOT NULL,
            updated_by INTEGER NULL,
            updated_at TIMESTAMPTZ NULL,
            PRIMARY KEY (branch_id, role_key)
        );
    """)
    op.execute("""
        ALTER TABLE system_expense_head_mappings
        ADD COLUMN IF NOT EXISTS updated_by INTEGER NULL,
        ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NULL;
    """)

    # 2. Clean up any orphaned mappings before adding the FK constraint
    op.execute("""
        DELETE FROM system_expense_head_mappings m
        WHERE NOT EXISTS (
            SELECT 1 FROM expense_head eh WHERE eh.id = m.expense_head_id
        );
    """)

    # 3. Idempotently add FK constraint on expense_head_id -> expense_head(id)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint c
                JOIN pg_class t ON c.conrelid = t.oid
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(c.conkey)
                WHERE t.relname = 'system_expense_head_mappings'
                  AND c.contype = 'f'
                  AND a.attname = 'expense_head_id'
            ) THEN
                ALTER TABLE system_expense_head_mappings
                ADD CONSTRAINT fk_system_expense_head_mappings_head_id
                FOREIGN KEY (expense_head_id) REFERENCES expense_head(id) ON DELETE CASCADE;
            END IF;
        END $$;
    """)

    # 4. Index on expense_head_id for fast reverse lookups / cascade deletes
    op.execute("""
        CREATE INDEX IF NOT EXISTS ix_system_expense_head_mappings_head_id
        ON system_expense_head_mappings (expense_head_id);
    """)

    # 5. Idempotent global (branch_id=0) backfill without overwriting admin overrides
    backfill_rules = [
        ("referred_share", "(name ILIKE '%referred share%' OR name ILIKE '%referral share%' OR name ILIKE '%commission%')"),
        ("refund", "name ILIKE '%refund%'"),
        ("salary_advance", "(name ILIKE '%salary advance%' OR (name ILIKE '%advance%' AND name NOT ILIKE '%overtime%'))"),
        ("overtime", "name ILIKE '%overtime%'"),
    ]
    for role_key, where_sql in backfill_rules:
        op.execute(f"""
            INSERT INTO system_expense_head_mappings (branch_id, role_key, expense_head_id, updated_at)
            SELECT 0, '{role_key}', eh.id, NOW()
            FROM expense_head eh
            WHERE COALESCE(eh.is_active, TRUE) = TRUE
              AND {where_sql}
            ORDER BY eh.id ASC
            LIMIT 1
            ON CONFLICT (branch_id, role_key) DO NOTHING;
        """)


def downgrade():
    # Documented no-op: preserve admin-configured system expense head mappings on rollback.
    pass
