from datetime import datetime, timezone
from app.extensions import db


class DailyBranchReconciliation(db.Model):
    """
    Admin-only daily cash envelope reconciliation per branch per lab date.
    Preserves system-calculated figures intact while storing editable shortage/overage
    adjustments, notes, and envelope receipt confirmation.
    """
    __tablename__ = "daily_branch_reconciliations"
    __table_args__ = (
        db.UniqueConstraint("branch_id", "lab_date", name="uq_daily_branch_recon_branch_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    lab_date = db.Column(db.Date, nullable=False, index=True)

    # Signed adjustment in Rs.: negative = unreported shortage, positive = overage
    adjustment_amount = db.Column(db.Float, default=0.0, nullable=False)
    actual_envelope_cash = db.Column(db.Float, nullable=True)
    adjustment_note = db.Column(db.Text, nullable=True)

    envelope_received = db.Column(db.Boolean, default=False, nullable=False)
    envelope_received_at = db.Column(db.DateTime(timezone=True), nullable=True)
    envelope_received_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    updated_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class AdminFinancialEntry(db.Model):
    """
    Admin-only Head Office / Executive Expenses & Cash-In entries for Monthly P&L.
    Kept cleanly separate from counter shift drawers so branch shift sheets stay untouched.
    """
    __tablename__ = "admin_financial_entries"

    id = db.Column(db.Integer, primary_key=True)
    entry_date = db.Column(db.Date, nullable=False, index=True)
    entry_type = db.Column(db.String(20), nullable=False, index=True)  # "EXPENSE" or "CASH_IN"
    category = db.Column(db.String(100), nullable=False)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=True, index=True)  # None = Head Office / All
    payment_method = db.Column(db.String(30), default="Cash", nullable=False)
    amount = db.Column(db.Float, nullable=False)
    description = db.Column(db.Text, nullable=True)

    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    updated_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    is_deleted = db.Column(db.Boolean, default=False, nullable=False, index=True)
