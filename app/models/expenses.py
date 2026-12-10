from app.extensions import db
from datetime import datetime, timezone

class Expenses(db.Model):
    __tablename__ = "expenses"

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(db.Integer, nullable=False)
    expense_head_id = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    description = db.Column(db.Text)
    is_deleted = db.Column(db.Boolean, default=False)

    ref_no = db.Column(db.String(50))
    payment_method = db.Column(
        db.Enum("Cash", "Card", "Online", "Other", name="payment_enum"),
        default="Cash"
    )
    paid_to = db.Column(db.String(225))
    approved_by = db.Column(db.String(150), nullable=True)
    receipt_photo_url = db.Column(db.Text, nullable=True)
    employee_id = db.Column(db.Integer, nullable=True, index=True)
    employee_expense_type = db.Column(db.String(20), nullable=True, index=True)  # 'ADVANCE' | 'OVERTIME' | None
    overtime_hours = db.Column(db.Float, nullable=True)
    payroll_issuance_id = db.Column(db.Integer, nullable=True, index=True)

    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    created_by = db.Column(db.Integer)
    updated_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    updated_by = db.Column(db.Integer)


class ExpenseAuditLog(db.Model):
    """Immutable audit trail for every expense create, update, delete, restore, and photo change."""
    __tablename__ = "expense_audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    expense_id = db.Column(db.Integer, nullable=False, index=True)
    branch_id = db.Column(db.Integer, nullable=False, index=True)
    action = db.Column(db.String(30), nullable=False, index=True)  # CREATED, UPDATED, DELETED, RESTORED, PHOTO_ATTACHED, PHOTO_REMOVED
    actor_id = db.Column(db.Integer, nullable=True, index=True)
    actor_role = db.Column(db.String(30), nullable=True)

    expense_head_name = db.Column(db.String(150), nullable=True)
    amount = db.Column(db.Integer, nullable=True)
    paid_to = db.Column(db.String(225), nullable=True)
    payment_method = db.Column(db.String(30), nullable=True)
    description = db.Column(db.Text, nullable=True)
    photo_url = db.Column(db.Text, nullable=True)
    details = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)

class PaymentTransaction(db.Model):
    __tablename__ = "payment_transactions"

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(db.Integer, nullable=False, index=True) 
    booking_id = db.Column(db.Integer, nullable=True, index=True) 
    expense_id = db.Column(db.Integer, nullable=True, index=True) 
    amount = db.Column(db.Numeric(10, 2), nullable=False) #
    direction = db.Column(db.Enum("IN", "OUT", name="direction_enum"), nullable=False) #
    payment_date = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True) #
    payment_type = db.Column(db.Enum("Cash", "Card", "Online", "Other", name="payment_enum")) # 
    transaction_type = db.Column(db.Enum("Initial", "DueClearance", "Expense","TransferOut_Held", name="trans_type")) #
    created_by = db.Column(db.Integer) #