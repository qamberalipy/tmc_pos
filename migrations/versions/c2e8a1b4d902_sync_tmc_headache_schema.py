"""sync tmc_headache schema (missing tables and columns)

Revision ID: c2e8a1b4d902
Revises: b14c92df7801
Create Date: 2026-12-11 16:00:00.000000

Hand-written additive, idempotent migration covering all new models and columns
introduced on tmc-headache without an Alembic migration.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c2e8a1b4d902'
down_revision = 'b14c92df7801'
branch_labels = None
depends_on = None


def upgrade():
    # ------------------------------------------------------------------
    # 1. Existing tables: additive columns & safe type widening
    # ------------------------------------------------------------------
    op.execute("""
        ALTER TABLE test_booking
        ADD COLUMN IF NOT EXISTS is_queued BOOLEAN NOT NULL DEFAULT TRUE,
        ADD COLUMN IF NOT EXISTS queued_at TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS queued_by INTEGER,
        ADD COLUMN IF NOT EXISTS tech_work_status VARCHAR(20) NOT NULL DEFAULT 'Preparing',
        ADD COLUMN IF NOT EXISTS tech_done_at TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS tech_done_by INTEGER;
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_test_booking_tech_work_status ON test_booking (tech_work_status);")

    op.execute("""
        ALTER TABLE booking_refund_logs
        ADD COLUMN IF NOT EXISTS linked_booking_id INTEGER,
        ADD COLUMN IF NOT EXISTS linked_branch_id INTEGER,
        ADD COLUMN IF NOT EXISTS is_transferred BOOLEAN DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS origin_branch_id INTEGER,
        ADD COLUMN IF NOT EXISTS dest_branch_id INTEGER,
        ADD COLUMN IF NOT EXISTS origin_booking_id INTEGER,
        ADD COLUMN IF NOT EXISTS dest_booking_id INTEGER,
        ADD COLUMN IF NOT EXISTS booking_created_at TIMESTAMP WITH TIME ZONE,
        ADD COLUMN IF NOT EXISTS booking_created_by_name VARCHAR(225),
        ADD COLUMN IF NOT EXISTS referred_dr_name VARCHAR(225),
        ADD COLUMN IF NOT EXISTS total_amount DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS discount_amount DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS due_amount DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS approval_source VARCHAR(50);
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_booking_refund_logs_linked_booking_id ON booking_refund_logs (linked_booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_booking_refund_logs_linked_branch_id ON booking_refund_logs (linked_branch_id);")

    op.execute("ALTER TABLE expenses ALTER COLUMN description TYPE TEXT;")
    op.execute("""
        ALTER TABLE expenses
        ADD COLUMN IF NOT EXISTS receipt_photo_url TEXT,
        ADD COLUMN IF NOT EXISTS employee_id INTEGER,
        ADD COLUMN IF NOT EXISTS employee_expense_type VARCHAR(20),
        ADD COLUMN IF NOT EXISTS overtime_hours DOUBLE PRECISION,
        ADD COLUMN IF NOT EXISTS payroll_issuance_id INTEGER;
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_expenses_employee_id ON expenses (employee_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_expenses_employee_expense_type ON expenses (employee_expense_type);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_expenses_payroll_issuance_id ON expenses (payroll_issuance_id);")

    op.execute("""
        ALTER TABLE test_registration
        ADD COLUMN IF NOT EXISTS max_discounted_price DOUBLE PRECISION;
    """)

    # ------------------------------------------------------------------
    # 2. Booking workflow & audit tables (app/models/test_booking.py)
    # ------------------------------------------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS film_issue_logs (
            id SERIAL PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            test_id INTEGER NOT NULL,
            test_name VARCHAR(255),
            action VARCHAR(30) NOT NULL,
            user_id INTEGER REFERENCES "user"(id),
            branch_id INTEGER REFERENCES branch(id),
            created_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_film_issue_logs_booking_id ON film_issue_logs (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_film_issue_logs_created_at ON film_issue_logs (created_at);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS inter_branch_settlements (
            id SERIAL PRIMARY KEY,
            entry_type VARCHAR(40) NOT NULL,
            booking_id INTEGER,
            mr_no VARCHAR(100),
            patient_name VARCHAR(225),
            from_branch_id INTEGER NOT NULL REFERENCES branch(id),
            to_branch_id INTEGER NOT NULL REFERENCES branch(id),
            amount NUMERIC(10, 2) NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'Pending',
            description TEXT,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE,
            settled_by INTEGER REFERENCES "user"(id),
            settled_at TIMESTAMP WITH TIME ZONE,
            settlement_method VARCHAR(50),
            settlement_note TEXT
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_inter_branch_settlements_entry_type ON inter_branch_settlements (entry_type);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inter_branch_settlements_booking_id ON inter_branch_settlements (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inter_branch_settlements_from_branch_id ON inter_branch_settlements (from_branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inter_branch_settlements_to_branch_id ON inter_branch_settlements (to_branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inter_branch_settlements_status ON inter_branch_settlements (status);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inter_branch_settlements_created_at ON inter_branch_settlements (created_at);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS refund_approval_requests (
            id SERIAL PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            linked_booking_id INTEGER,
            mr_no VARCHAR(100),
            patient_name VARCHAR(225),
            contact_no VARCHAR(30),
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            refund_amount NUMERIC(10, 2) NOT NULL,
            cash_breakdown TEXT,
            tests_summary TEXT,
            reason TEXT NOT NULL,
            requested_by INTEGER NOT NULL REFERENCES "user"(id),
            requested_at TIMESTAMP WITH TIME ZONE,
            status VARCHAR(20) NOT NULL DEFAULT 'Pending',
            reviewed_by INTEGER REFERENCES "user"(id),
            reviewed_at TIMESTAMP WITH TIME ZONE,
            admin_note TEXT,
            processed_refund_log_id INTEGER
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_refund_approval_requests_booking_id ON refund_approval_requests (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_refund_approval_requests_linked_booking_id ON refund_approval_requests (linked_booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_refund_approval_requests_branch_id ON refund_approval_requests (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_refund_approval_requests_requested_at ON refund_approval_requests (requested_at);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_refund_approval_requests_status ON refund_approval_requests (status);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS doctor_message_approvals (
            id SERIAL PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            branch_id INTEGER REFERENCES branch(id),
            mr_no VARCHAR(100),
            patient_name VARCHAR(225),
            tests_summary TEXT,
            referred_id INTEGER,
            doctor_name VARCHAR(225) NOT NULL,
            doctor_phone VARCHAR(50),
            normalized_phone VARCHAR(50) NOT NULL,
            trigger_type VARCHAR(40) NOT NULL DEFAULT 'New Booking',
            message_text TEXT NOT NULL,
            status VARCHAR(20) NOT NULL DEFAULT 'Pending',
            delivery_note TEXT,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE,
            reviewed_by INTEGER REFERENCES "user"(id),
            reviewed_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_doctor_message_approvals_booking_id ON doctor_message_approvals (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_doctor_message_approvals_branch_id ON doctor_message_approvals (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_doctor_message_approvals_referred_id ON doctor_message_approvals (referred_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_doctor_message_approvals_status ON doctor_message_approvals (status);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_doctor_message_approvals_created_at ON doctor_message_approvals (created_at);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS discount_review_requests (
            id SERIAL PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            branch_id INTEGER REFERENCES branch(id),
            mr_no VARCHAR(100),
            patient_name VARCHAR(225),
            tests_summary TEXT,
            tests_breakdown TEXT,
            total_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            allowed_floor_price DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            max_allowed_discount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            discount_type VARCHAR(30),
            discount_value DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            actual_discount_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            net_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            excess_discount_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            booked_by INTEGER REFERENCES "user"(id),
            status VARCHAR(20) NOT NULL DEFAULT 'Pending',
            reviewed_by INTEGER REFERENCES "user"(id),
            reviewed_at TIMESTAMP WITH TIME ZONE,
            admin_note TEXT,
            created_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_discount_review_requests_booking_id ON discount_review_requests (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_discount_review_requests_branch_id ON discount_review_requests (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_discount_review_requests_status ON discount_review_requests (status);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_discount_review_requests_created_at ON discount_review_requests (created_at);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS deleted_booking_logs (
            id SERIAL PRIMARY KEY,
            booking_id INTEGER NOT NULL,
            linked_booking_id INTEGER,
            mr_no VARCHAR(225),
            patient_name VARCHAR(225) NOT NULL,
            gender VARCHAR(30),
            age INTEGER,
            age_unit VARCHAR(20),
            contact_no VARCHAR(30),
            branch_id INTEGER NOT NULL,
            branch_name VARCHAR(225),
            tests_summary TEXT,
            referred_dr_name VARCHAR(225),
            referred_non_dr_name VARCHAR(225),
            total_amount DOUBLE PRECISION DEFAULT 0.0,
            discount_amount DOUBLE PRECISION DEFAULT 0.0,
            net_receivable DOUBLE PRECISION DEFAULT 0.0,
            paid_amount DOUBLE PRECISION DEFAULT 0.0,
            due_amount DOUBLE PRECISION DEFAULT 0.0,
            payment_type VARCHAR(50),
            removed_payments_total DOUBLE PRECISION DEFAULT 0.0,
            removed_referral_share_total DOUBLE PRECISION DEFAULT 0.0,
            removed_paid_share_total DOUBLE PRECISION DEFAULT 0.0,
            is_transferred BOOLEAN DEFAULT FALSE,
            transfer_info TEXT,
            booking_created_at TIMESTAMP WITH TIME ZONE,
            booking_created_by_name VARCHAR(225),
            reason TEXT NOT NULL,
            deleted_by_user_id INTEGER NOT NULL REFERENCES "user"(id),
            deleted_by_name VARCHAR(225),
            deleted_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_deleted_booking_logs_booking_id ON deleted_booking_logs (booking_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_deleted_booking_logs_branch_id ON deleted_booking_logs (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_deleted_booking_logs_deleted_at ON deleted_booking_logs (deleted_at);")

    # ------------------------------------------------------------------
    # 3. Expense audit logs (app/models/expenses.py)
    # ------------------------------------------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS expense_audit_logs (
            id SERIAL PRIMARY KEY,
            expense_id INTEGER NOT NULL,
            branch_id INTEGER NOT NULL,
            action VARCHAR(30) NOT NULL,
            actor_id INTEGER,
            actor_role VARCHAR(30),
            expense_head_name VARCHAR(150),
            amount INTEGER,
            paid_to VARCHAR(225),
            payment_method VARCHAR(30),
            description TEXT,
            photo_url TEXT,
            details TEXT,
            created_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_expense_audit_logs_expense_id ON expense_audit_logs (expense_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_expense_audit_logs_branch_id ON expense_audit_logs (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_expense_audit_logs_action ON expense_audit_logs (action);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_expense_audit_logs_actor_id ON expense_audit_logs (actor_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_expense_audit_logs_created_at ON expense_audit_logs (created_at);")

    # ------------------------------------------------------------------
    # 4. Financials tables (app/models/financials.py)
    # ------------------------------------------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS daily_branch_reconciliations (
            id SERIAL PRIMARY KEY,
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            lab_date DATE NOT NULL,
            adjustment_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            actual_envelope_cash DOUBLE PRECISION,
            adjustment_note TEXT,
            envelope_received BOOLEAN NOT NULL DEFAULT FALSE,
            envelope_received_at TIMESTAMP WITH TIME ZONE,
            envelope_received_by INTEGER REFERENCES "user"(id),
            updated_by INTEGER REFERENCES "user"(id),
            updated_at TIMESTAMP WITH TIME ZONE,
            CONSTRAINT uq_daily_branch_recon_branch_date UNIQUE (branch_id, lab_date)
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_daily_branch_reconciliations_branch_id ON daily_branch_reconciliations (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_daily_branch_reconciliations_lab_date ON daily_branch_reconciliations (lab_date);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS admin_financial_entries (
            id SERIAL PRIMARY KEY,
            entry_date DATE NOT NULL,
            entry_type VARCHAR(20) NOT NULL,
            category VARCHAR(100) NOT NULL,
            branch_id INTEGER REFERENCES branch(id),
            payment_method VARCHAR(30) NOT NULL DEFAULT 'Cash',
            amount DOUBLE PRECISION NOT NULL,
            description TEXT,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE,
            updated_by INTEGER REFERENCES "user"(id),
            updated_at TIMESTAMP WITH TIME ZONE,
            is_deleted BOOLEAN NOT NULL DEFAULT FALSE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_admin_financial_entries_entry_date ON admin_financial_entries (entry_date);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_admin_financial_entries_entry_type ON admin_financial_entries (entry_type);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_admin_financial_entries_branch_id ON admin_financial_entries (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_admin_financial_entries_created_at ON admin_financial_entries (created_at);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_admin_financial_entries_is_deleted ON admin_financial_entries (is_deleted);")

    # ------------------------------------------------------------------
    # 5. Payroll & Attendance tables (app/models/payroll.py)
    # ------------------------------------------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id SERIAL PRIMARY KEY,
            name VARCHAR(225) NOT NULL,
            designation VARCHAR(150),
            phone VARCHAR(50),
            cnic VARCHAR(40),
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            base_salary DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            daily_working_hours DOUBLE PRECISION NOT NULL DEFAULT 8.0,
            working_days_per_month INTEGER NOT NULL DEFAULT 30,
            overtime_multiplier DOUBLE PRECISION NOT NULL DEFAULT 1.5,
            custom_overtime_rate DOUBLE PRECISION,
            shift_timing VARCHAR(80),
            biometric_user_id VARCHAR(64),
            joining_date DATE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            notes TEXT,
            created_by INTEGER REFERENCES "user"(id),
            updated_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            updated_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_employees_branch_id ON employees (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employees_biometric_user_id ON employees (biometric_user_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employees_is_active ON employees (is_active);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS salary_increment_logs (
            id SERIAL PRIMARY KEY,
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            batch_key VARCHAR(64),
            scope VARCHAR(20) NOT NULL DEFAULT 'INDIVIDUAL',
            increment_mode VARCHAR(20) NOT NULL,
            increment_value DOUBLE PRECISION NOT NULL,
            previous_salary DOUBLE PRECISION NOT NULL,
            delta_amount DOUBLE PRECISION NOT NULL,
            new_salary DOUBLE PRECISION NOT NULL,
            effective_date DATE NOT NULL,
            note TEXT,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_salary_increment_logs_employee_id ON salary_increment_logs (employee_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_salary_increment_logs_branch_id ON salary_increment_logs (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_salary_increment_logs_batch_key ON salary_increment_logs (batch_key);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_salary_increment_logs_created_at ON salary_increment_logs (created_at);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS payroll_issuances (
            id SERIAL PRIMARY KEY,
            payroll_month VARCHAR(7) NOT NULL,
            cycle_label VARCHAR(120),
            cycle_start_at TIMESTAMP WITH TIME ZONE,
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            employees_count INTEGER NOT NULL DEFAULT 0,
            gross_salary_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            overtime_added_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            advances_deducted_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            net_dispatchable_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            payment_method VARCHAR(50) NOT NULL DEFAULT 'Cash',
            admin_financial_entry_id INTEGER REFERENCES admin_financial_entries(id),
            status VARCHAR(20) NOT NULL DEFAULT 'ISSUED',
            notes TEXT,
            issued_by INTEGER REFERENCES "user"(id),
            issued_at TIMESTAMP WITH TIME ZONE NOT NULL,
            reversed_by INTEGER REFERENCES "user"(id),
            reversed_at TIMESTAMP WITH TIME ZONE
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payroll_issuances_payroll_month ON payroll_issuances (payroll_month);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payroll_issuances_branch_id ON payroll_issuances (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payroll_issuances_status ON payroll_issuances (status);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS payroll_issuance_items (
            id SERIAL PRIMARY KEY,
            issuance_id INTEGER NOT NULL REFERENCES payroll_issuances(id),
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            employee_name VARCHAR(225) NOT NULL,
            designation VARCHAR(150),
            branch_id INTEGER NOT NULL,
            original_salary DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            overtime_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            overtime_snapshot_json TEXT,
            advances_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            advances_snapshot_json TEXT,
            dispatchable_salary DOUBLE PRECISION NOT NULL DEFAULT 0.0
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_payroll_issuance_items_issuance_id ON payroll_issuance_items (issuance_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_payroll_issuance_items_employee_id ON payroll_issuance_items (employee_id);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS employee_overtime_logs (
            id SERIAL PRIMARY KEY,
            employee_id INTEGER NOT NULL REFERENCES employees(id),
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            work_date DATE NOT NULL,
            payout_mode VARCHAR(20) NOT NULL DEFAULT 'PAYROLL_ACCRUED',
            calculation_mode VARCHAR(20) NOT NULL DEFAULT 'AUTO',
            hours DOUBLE PRECISION,
            hourly_rate_used DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            calculated_amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            amount DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            formula_snapshot TEXT,
            reason TEXT,
            expense_id INTEGER,
            payroll_issuance_id INTEGER,
            approval_status VARCHAR(20) NOT NULL DEFAULT 'APPROVED',
            reviewed_by INTEGER REFERENCES "user"(id),
            reviewed_at TIMESTAMP WITH TIME ZONE,
            review_note TEXT,
            is_deleted BOOLEAN NOT NULL DEFAULT FALSE,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_employee_id ON employee_overtime_logs (employee_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_branch_id ON employee_overtime_logs (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_work_date ON employee_overtime_logs (work_date);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_payout_mode ON employee_overtime_logs (payout_mode);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_expense_id ON employee_overtime_logs (expense_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_payroll_issuance_id ON employee_overtime_logs (payroll_issuance_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_approval_status ON employee_overtime_logs (approval_status);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_is_deleted ON employee_overtime_logs (is_deleted);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_employee_overtime_logs_created_at ON employee_overtime_logs (created_at);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS biometric_devices (
            id SERIAL PRIMARY KEY,
            name VARCHAR(150) NOT NULL,
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            device_serial VARCHAR(120) UNIQUE,
            device_model VARCHAR(120),
            ip_address VARCHAR(64),
            port INTEGER NOT NULL DEFAULT 4370,
            api_key VARCHAR(96) NOT NULL UNIQUE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            last_sync_at TIMESTAMP WITH TIME ZONE,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_biometric_devices_branch_id ON biometric_devices (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_biometric_devices_api_key ON biometric_devices (api_key);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_biometric_devices_is_active ON biometric_devices (is_active);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS attendance_punch_logs (
            id SERIAL PRIMARY KEY,
            employee_id INTEGER REFERENCES employees(id),
            biometric_user_id VARCHAR(64),
            device_id INTEGER REFERENCES biometric_devices(id),
            branch_id INTEGER REFERENCES branch(id),
            punch_time TIMESTAMP WITH TIME ZONE NOT NULL,
            punch_type VARCHAR(16) NOT NULL DEFAULT 'AUTO',
            verify_mode VARCHAR(24) NOT NULL DEFAULT 'FINGERPRINT',
            source VARCHAR(24) NOT NULL DEFAULT 'DEVICE_PUSH',
            raw_payload TEXT,
            created_by INTEGER REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_attendance_punch_logs_employee_id ON attendance_punch_logs (employee_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_attendance_punch_logs_biometric_user_id ON attendance_punch_logs (biometric_user_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_attendance_punch_logs_device_id ON attendance_punch_logs (device_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_attendance_punch_logs_branch_id ON attendance_punch_logs (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_attendance_punch_logs_punch_time ON attendance_punch_logs (punch_time);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_attendance_punch_logs_created_at ON attendance_punch_logs (created_at);")

    # ------------------------------------------------------------------
    # 6. Inventory tables (app/models/inventory.py)
    # ------------------------------------------------------------------
    op.execute("""
        CREATE TABLE IF NOT EXISTS inventory_batches (
            id SERIAL PRIMARY KEY,
            batch_code VARCHAR(40) NOT NULL UNIQUE,
            item_type VARCHAR(30) NOT NULL,
            custom_item_name VARCHAR(150),
            custom_unit_label VARCHAR(40),
            sticker_size VARCHAR(20) NOT NULL DEFAULT 'standard',
            quantity INTEGER NOT NULL,
            units_per_pack INTEGER NOT NULL DEFAULT 100,
            lot_number VARCHAR(80),
            supplier_name VARCHAR(150),
            expiry_date DATE,
            unit_cost NUMERIC(12, 2),
            notes TEXT,
            created_by INTEGER NOT NULL REFERENCES "user"(id),
            created_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_batches_batch_code ON inventory_batches (batch_code);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_batches_item_type ON inventory_batches (item_type);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS inventory_bundles (
            id SERIAL PRIMARY KEY,
            bundle_code VARCHAR(40) NOT NULL UNIQUE,
            to_branch_id INTEGER NOT NULL REFERENCES branch(id),
            item_type VARCHAR(30) NOT NULL,
            quantity INTEGER NOT NULL,
            notes TEXT,
            dispatched_by INTEGER NOT NULL REFERENCES "user"(id),
            dispatched_at TIMESTAMP WITH TIME ZONE NOT NULL
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_bundles_bundle_code ON inventory_bundles (bundle_code);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_bundles_to_branch_id ON inventory_bundles (to_branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_bundles_item_type ON inventory_bundles (item_type);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS inventory_units (
            id SERIAL PRIMARY KEY,
            unit_code VARCHAR(16) NOT NULL UNIQUE,
            item_type VARCHAR(30) NOT NULL,
            custom_item_name VARCHAR(150),
            custom_unit_label VARCHAR(40),
            sticker_size VARCHAR(20) NOT NULL DEFAULT 'standard',
            units_per_pack INTEGER NOT NULL DEFAULT 100,
            batch_id INTEGER NOT NULL REFERENCES inventory_batches(id),
            bundle_id INTEGER REFERENCES inventory_bundles(id),
            branch_id INTEGER REFERENCES branch(id),
            status VARCHAR(30) NOT NULL DEFAULT 'InCentralStore',
            lot_number VARCHAR(80),
            expiry_date DATE,
            created_at TIMESTAMP WITH TIME ZONE NOT NULL,
            dispatched_at TIMESTAMP WITH TIME ZONE,
            issued_at TIMESTAMP WITH TIME ZONE,
            issued_to_user_id INTEGER REFERENCES "user"(id)
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_units_unit_code ON inventory_units (unit_code);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_units_item_type ON inventory_units (item_type);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_units_batch_id ON inventory_units (batch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_units_bundle_id ON inventory_units (bundle_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_units_branch_id ON inventory_units (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_units_status ON inventory_units (status);")

    op.execute("""
        CREATE TABLE IF NOT EXISTS inventory_out_requests (
            id SERIAL PRIMARY KEY,
            unit_id INTEGER NOT NULL REFERENCES inventory_units(id),
            unit_code VARCHAR(16) NOT NULL,
            item_type VARCHAR(30) NOT NULL,
            custom_item_name VARCHAR(150),
            units_per_pack INTEGER NOT NULL DEFAULT 100,
            branch_id INTEGER NOT NULL REFERENCES branch(id),
            requested_by INTEGER NOT NULL REFERENCES "user"(id),
            requested_at TIMESTAMP WITH TIME ZONE NOT NULL,
            technician_note TEXT,
            status VARCHAR(20) NOT NULL DEFAULT 'Pending',
            film_txn_id INTEGER,
            reversal_film_txn_id INTEGER,
            reviewed_by INTEGER REFERENCES "user"(id),
            reviewed_at TIMESTAMP WITH TIME ZONE,
            admin_note TEXT
        );
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_out_requests_unit_id ON inventory_out_requests (unit_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_out_requests_unit_code ON inventory_out_requests (unit_code);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_out_requests_item_type ON inventory_out_requests (item_type);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_out_requests_branch_id ON inventory_out_requests (branch_id);")
    op.execute("CREATE INDEX IF NOT EXISTS ix_inventory_out_requests_status ON inventory_out_requests (status);")


def downgrade():
    # Drop new tables in reverse dependency order
    op.execute("DROP TABLE IF EXISTS inventory_out_requests;")
    op.execute("DROP TABLE IF EXISTS inventory_units;")
    op.execute("DROP TABLE IF EXISTS inventory_bundles;")
    op.execute("DROP TABLE IF EXISTS inventory_batches;")

    op.execute("DROP TABLE IF EXISTS attendance_punch_logs;")
    op.execute("DROP TABLE IF EXISTS biometric_devices;")
    op.execute("DROP TABLE IF EXISTS employee_overtime_logs;")
    op.execute("DROP TABLE IF EXISTS payroll_issuance_items;")
    op.execute("DROP TABLE IF EXISTS payroll_issuances;")
    op.execute("DROP TABLE IF EXISTS salary_increment_logs;")
    op.execute("DROP TABLE IF EXISTS employees;")

    op.execute("DROP TABLE IF EXISTS admin_financial_entries;")
    op.execute("DROP TABLE IF EXISTS daily_branch_reconciliations;")
    op.execute("DROP TABLE IF EXISTS expense_audit_logs;")

    op.execute("DROP TABLE IF EXISTS deleted_booking_logs;")
    op.execute("DROP TABLE IF EXISTS discount_review_requests;")
    op.execute("DROP TABLE IF EXISTS doctor_message_approvals;")
    op.execute("DROP TABLE IF EXISTS refund_approval_requests;")
    op.execute("DROP TABLE IF EXISTS inter_branch_settlements;")
    op.execute("DROP TABLE IF EXISTS film_issue_logs;")

    # Drop added columns from existing tables
    op.execute("ALTER TABLE test_registration DROP COLUMN IF EXISTS max_discounted_price;")

    op.execute("""
        ALTER TABLE expenses
        DROP COLUMN IF EXISTS payroll_issuance_id,
        DROP COLUMN IF EXISTS overtime_hours,
        DROP COLUMN IF EXISTS employee_expense_type,
        DROP COLUMN IF EXISTS employee_id,
        DROP COLUMN IF EXISTS receipt_photo_url;
    """)

    op.execute("""
        ALTER TABLE booking_refund_logs
        DROP COLUMN IF EXISTS approval_source,
        DROP COLUMN IF EXISTS due_amount,
        DROP COLUMN IF EXISTS discount_amount,
        DROP COLUMN IF EXISTS total_amount,
        DROP COLUMN IF EXISTS referred_dr_name,
        DROP COLUMN IF EXISTS booking_created_by_name,
        DROP COLUMN IF EXISTS booking_created_at,
        DROP COLUMN IF EXISTS dest_booking_id,
        DROP COLUMN IF EXISTS origin_booking_id,
        DROP COLUMN IF EXISTS dest_branch_id,
        DROP COLUMN IF EXISTS origin_branch_id,
        DROP COLUMN IF EXISTS is_transferred,
        DROP COLUMN IF EXISTS linked_branch_id,
        DROP COLUMN IF EXISTS linked_booking_id;
    """)

    op.execute("""
        ALTER TABLE test_booking
        DROP COLUMN IF EXISTS tech_done_by,
        DROP COLUMN IF EXISTS tech_done_at,
        DROP COLUMN IF EXISTS tech_work_status,
        DROP COLUMN IF EXISTS queued_by,
        DROP COLUMN IF EXISTS queued_at,
        DROP COLUMN IF EXISTS is_queued;
    """)
