from datetime import datetime, timezone
from app.extensions import db


class Employee(db.Model):
    """Master employee roster with branch assignment and current base monthly salary."""
    __tablename__ = "employees"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(225), nullable=False)
    designation = db.Column(db.String(150), nullable=True)
    phone = db.Column(db.String(50), nullable=True)
    cnic = db.Column(db.String(40), nullable=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    base_salary = db.Column(db.Float, nullable=False, default=0.0)
    daily_working_hours = db.Column(db.Float, nullable=False, default=8.0)
    working_days_per_month = db.Column(db.Integer, nullable=False, default=30)
    overtime_multiplier = db.Column(db.Float, nullable=False, default=1.5)
    custom_overtime_rate = db.Column(db.Float, nullable=True)  # Optional fixed Rs./hr override
    shift_timing = db.Column(db.String(80), nullable=True)     # e.g. "09:00 AM - 05:00 PM"
    biometric_user_id = db.Column(db.String(64), nullable=True, index=True)
    joining_date = db.Column(db.Date, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    notes = db.Column(db.Text, nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def get_overtime_rate_info(self):
        """Compute authoritative hourly OT rate and transparent formulas (Admin & Staff-safe)."""
        days = max(1, int(self.working_days_per_month or 30))
        hrs = max(0.5, float(self.daily_working_hours or 8.0))
        mult = max(0.1, float(self.overtime_multiplier if self.overtime_multiplier is not None else 1.5))
        sal = float(self.base_salary or 0.0)
        base_hourly = round((sal / days / hrs), 2) if sal > 0 else 0.0

        if self.custom_overtime_rate is not None and float(self.custom_overtime_rate) > 0:
            rate = round(float(self.custom_overtime_rate), 2)
            return {
                "base_hourly_rate": base_hourly,
                "hourly_rate": rate,
                "is_custom": True,
                "daily_working_hours": hrs,
                "working_days_per_month": days,
                "overtime_multiplier": mult,
                "formula_admin": f"Fixed Custom OT Rate = Rs. {rate:,.2f}/hr",
                "formula_staff": f"Fixed OT Rate: Rs. {rate:,.2f}/hr",
            }

        rate = round(base_hourly * mult, 2)
        if abs(mult - 1.5) < 0.001:
            f_admin = f"Overtime 1.5x: Rs. {sal:,.0f} ÷ {days}d ÷ {hrs:g}h = Rs. {base_hourly:,.2f}/hr × 1.5 = Rs. {rate:,.2f}/hr"
            f_staff = f"Overtime 1.5x (Time-and-a-half): Rs. {base_hourly:,.2f}/hr × 1.5 = Rs. {rate:,.2f}/hr"
        elif mult != 1.0:
            f_admin = f"Overtime {mult:g}x: Rs. {sal:,.0f} ÷ {days}d ÷ {hrs:g}h = Rs. {base_hourly:,.2f}/hr × {mult:g} = Rs. {rate:,.2f}/hr"
            f_staff = f"Overtime {mult:g}x: Rs. {base_hourly:,.2f}/hr × {mult:g} = Rs. {rate:,.2f}/hr"
        else:
            f_admin = f"Rs. {sal:,.0f} ÷ {days}d ÷ {hrs:g}h = Rs. {rate:,.2f}/hr"
            f_staff = f"Hourly Rate: Rs. {rate:,.2f}/hr ({hrs:g}h/day)"
        return {
            "base_hourly_rate": base_hourly,
            "hourly_rate": rate,
            "is_custom": False,
            "daily_working_hours": hrs,
            "working_days_per_month": days,
            "overtime_multiplier": mult,
            "formula_admin": f_admin,
            "formula_staff": f_staff,
        }


class SalaryIncrementLog(db.Model):
    """Audit log of every individual or joint salary increment (percentage or fixed amount)."""
    __tablename__ = "salary_increment_logs"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    batch_key = db.Column(db.String(64), nullable=True, index=True)
    scope = db.Column(db.String(20), nullable=False, default="INDIVIDUAL")  # INDIVIDUAL | BRANCH | ALL
    increment_mode = db.Column(db.String(20), nullable=False)  # PERCENT | AMOUNT
    increment_value = db.Column(db.Float, nullable=False)
    previous_salary = db.Column(db.Float, nullable=False)
    delta_amount = db.Column(db.Float, nullable=False)
    new_salary = db.Column(db.Float, nullable=False)
    effective_date = db.Column(db.Date, nullable=False)
    note = db.Column(db.Text, nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True)


class PayrollIssuance(db.Model):
    """
    Records monthly salary issuance grouped per branch.
    Links directly to the AdminFinancialEntry created in Financials (Net Dispatchable Salary only,
    so counter advances already recorded as Branch Expenses are never double-counted).
    """
    __tablename__ = "payroll_issuances"

    id = db.Column(db.Integer, primary_key=True)
    payroll_month = db.Column(db.String(7), nullable=False, index=True)  # YYYY-MM (optional label e.g. 2026-11)
    cycle_label = db.Column(db.String(120), nullable=True)               # e.g. "November 2026"
    cycle_start_at = db.Column(db.DateTime(timezone=True), nullable=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    employees_count = db.Column(db.Integer, nullable=False, default=0)
    gross_salary_total = db.Column(db.Float, nullable=False, default=0.0)
    overtime_added_total = db.Column(db.Float, nullable=False, default=0.0)
    advances_deducted_total = db.Column(db.Float, nullable=False, default=0.0)
    net_dispatchable_total = db.Column(db.Float, nullable=False, default=0.0)
    payment_method = db.Column(db.String(50), nullable=False, default="Cash")
    admin_financial_entry_id = db.Column(db.Integer, db.ForeignKey("admin_financial_entries.id"), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="ISSUED", index=True)  # ISSUED | REVERSED
    notes = db.Column(db.Text, nullable=True)

    issued_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    issued_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    reversed_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    reversed_at = db.Column(db.DateTime(timezone=True), nullable=True)


class PayrollIssuanceItem(db.Model):
    """Frozen per-employee payroll breakdown captured at the moment a branch's monthly payroll is issued."""
    __tablename__ = "payroll_issuance_items"

    id = db.Column(db.Integer, primary_key=True)
    issuance_id = db.Column(db.Integer, db.ForeignKey("payroll_issuances.id"), nullable=False, index=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    employee_name = db.Column(db.String(225), nullable=False)
    designation = db.Column(db.String(150), nullable=True)
    branch_id = db.Column(db.Integer, nullable=False)
    original_salary = db.Column(db.Float, nullable=False, default=0.0)
    overtime_total = db.Column(db.Float, nullable=False, default=0.0)
    overtime_snapshot_json = db.Column(db.Text, nullable=True)   # JSON list of itemized accrued OT paid in this cycle
    advances_total = db.Column(db.Float, nullable=False, default=0.0)
    advances_snapshot_json = db.Column(db.Text, nullable=True)   # JSON list of itemized advances
    dispatchable_salary = db.Column(db.Float, nullable=False, default=0.0)


class EmployeeOvertimeLog(db.Model):
    """
    Authoritative log for BOTH overtime payout modes:
    - CASH_EXPENSE: Paid same-day from branch counter cash drawer (linked to expenses.id, NEVER deducted from salary).
    - PAYROLL_ACCRUED: Accrued to be ADDED (+) to month-end dispatchable salary (stamped with payroll_issuance_id on payout).
    """
    __tablename__ = "employee_overtime_logs"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    work_date = db.Column(db.Date, nullable=False, index=True)
    payout_mode = db.Column(db.String(20), nullable=False, default="PAYROLL_ACCRUED", index=True)  # CASH_EXPENSE | PAYROLL_ACCRUED
    calculation_mode = db.Column(db.String(20), nullable=False, default="AUTO")  # AUTO | MANUAL
    hours = db.Column(db.Float, nullable=True)
    hourly_rate_used = db.Column(db.Float, nullable=False, default=0.0)
    calculated_amount = db.Column(db.Float, nullable=False, default=0.0)
    amount = db.Column(db.Float, nullable=False, default=0.0)
    formula_snapshot = db.Column(db.Text, nullable=True)
    reason = db.Column(db.Text, nullable=True)

    expense_id = db.Column(db.Integer, nullable=True, index=True)
    payroll_issuance_id = db.Column(db.Integer, nullable=True, index=True)
    approval_status = db.Column(db.String(20), nullable=False, default="APPROVED", index=True)  # PENDING | APPROVED | REJECTED
    reviewed_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    review_note = db.Column(db.Text, nullable=True)
    is_deleted = db.Column(db.Boolean, nullable=False, default=False, index=True)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True)


class BiometricDevice(db.Model):
    """Registered biometric attendance machines (ZKTeco, Hikvision, Anviz, or local bridge)."""
    __tablename__ = "biometric_devices"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    device_serial = db.Column(db.String(120), nullable=True, unique=True)
    device_model = db.Column(db.String(120), nullable=True)
    ip_address = db.Column(db.String(64), nullable=True)
    port = db.Column(db.Integer, nullable=False, default=4370)
    api_key = db.Column(db.String(96), nullable=False, unique=True, index=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    last_sync_at = db.Column(db.DateTime(timezone=True), nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class AttendancePunchLog(db.Model):
    """Raw & manual biometric attendance punches for employees."""
    __tablename__ = "attendance_punch_logs"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id"), nullable=True, index=True)
    biometric_user_id = db.Column(db.String(64), nullable=True, index=True)
    device_id = db.Column(db.Integer, db.ForeignKey("biometric_devices.id"), nullable=True, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=True, index=True)
    punch_time = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    punch_type = db.Column(db.String(16), nullable=False, default="AUTO")  # IN | OUT | AUTO
    verify_mode = db.Column(db.String(24), nullable=False, default="FINGERPRINT")  # FINGERPRINT | FACE | CARD | PIN | MANUAL
    source = db.Column(db.String(24), nullable=False, default="DEVICE_PUSH")  # DEVICE_PUSH | MANUAL
    raw_payload = db.Column(db.Text, nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False, index=True)
