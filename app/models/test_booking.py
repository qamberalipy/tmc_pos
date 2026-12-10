from app.extensions import db
from datetime import datetime, timezone

class TestBooking(db.Model):
    __tablename__ = "test_booking"

    id = db.Column(db.Integer, primary_key=True)
    mr_no = db.Column(db.String(225))
    patient_name = db.Column(db.String(225), nullable=False)
    gender = db.Column(
        db.Enum("Male", "Female", "Other", name="gender_enum"),
        nullable=False
    )
    age = db.Column(db.Integer)
    age_unit = db.Column(db.String(10), default="Years")  # "Years" | "Months" | "Days"
    contact_no = db.Column(db.String(15), nullable=False)
    technician_comments = db.Column(db.Text)
    referred_dr = db.Column(db.Integer)
    referred_non_dr = db.Column(db.Integer)
    give_share_to = db.Column(db.Integer, default=None)
    branch_id = db.Column(db.Integer, nullable=False)
    total_no_of_films_used = db.Column(db.Integer, default=0)
    discount_type = db.Column(
        db.Enum("None", "Amount", "Percentage", name="discount_enum"),
        default="None"
    )
    discount_value = db.Column(db.Numeric(10, 2), default=0)
    total_amount = db.Column(db.Numeric(10, 2), nullable=True)

    net_receivable = db.Column(db.Numeric(10, 2), nullable=False)

    payment_type = db.Column(
        db.Enum("Cash", "Card", "Online", "Other", name="payment_enum"),
        default="Cash"
    )

    paid_amount = db.Column(db.Numeric(10, 2), default=0)
    due_date = db.Column(db.Date)
    due_amount = db.Column(db.Numeric(10, 2), default=0)
    is_transferred_in = db.Column(db.Boolean, default=False)
    is_transferred_out = db.Column(db.Boolean, default=False)
    transferred_to_branch_id = db.Column(db.Integer, nullable=True)
    transferred_to_booking_id = db.Column(db.Integer, nullable=True)
    transferred_from_branch_id = db.Column(db.Integer, nullable=True)
    transferred_from_booking_id = db.Column(db.Integer, nullable=True)
    transferred_cash_held = db.Column(db.Numeric(10, 2), default=0.0)
    transfer_reason = db.Column(db.Text, nullable=True)
    transferred_at = db.Column(db.DateTime(timezone=True), nullable=True)
    transferred_by = db.Column(db.Integer, nullable=True)
    is_appointment = db.Column(db.Boolean, default=False)
    is_queued = db.Column(db.Boolean, default=True, nullable=False)
    queued_at = db.Column(db.DateTime(timezone=True), nullable=True)
    queued_by = db.Column(db.Integer, nullable=True)
    tech_work_status = db.Column(db.String(20), default="Preparing", nullable=False, index=True)  # "Preparing" | "Done"
    tech_done_at = db.Column(db.DateTime(timezone=True), nullable=True)
    tech_done_by = db.Column(db.Integer, nullable=True)
    create_by = db.Column(db.Integer, nullable=False)
    create_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    update_by = db.Column(db.Integer)
    update_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    @property
    def display_id(self):
        """Canonical patient-facing Booking ID: matches original branch bill for transferred-in cases."""
        if self.is_transferred_in and self.transferred_from_booking_id:
            return self.transferred_from_booking_id
        return self.id

class TestFilmUsage(db.Model):
    __tablename__ = "test_film_usage"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False)
    films_required = db.Column(db.Integer, default=0)
    films_used = db.Column(db.Integer, nullable=False)
    last_edited_old_value = db.Column(db.Integer, nullable=True)
    usage_type = db.Column(db.Enum('Normal', 'Extra', 'Repeat', 'Error', name='usage_type_enum'), nullable=False)
    reason = db.Column(db.String(255))  
    used_by = db.Column(db.Integer, nullable=False)
    used_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    branch_id = db.Column(db.Integer, nullable=False)
    last_edited_by = db.Column(db.Integer, nullable=True)
    last_edited_at = db.Column(db.DateTime, nullable=True)


class FilmInventoryTransaction(db.Model):
    __tablename__ = "film_inventory_transactions"

    id = db.Column(db.Integer, primary_key=True)
    transaction_date = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    transaction_type = db.Column(db.Enum('IN', 'OUT', 'ADJUST', name='trans_type_enum'),nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    booking_id = db.Column(db.Integer, nullable=True)
    reason = db.Column(db.String(255))
    handled_by = db.Column(db.Integer, nullable=False)
    branch_id = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class BookingTransferLog(db.Model):
    __tablename__ = "booking_transfer_logs"

    id = db.Column(db.Integer, primary_key=True)
    new_booking_id = db.Column(db.Integer, nullable=True) # ID of new booking at Branch B
    old_booking_id = db.Column(db.Integer) # Kept as integer since original record is deleted
    
    from_branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False)
    to_branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False)
    
    transferred_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    transferred_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    patient_name = db.Column(db.String(225))
    mr_no = db.Column(db.String(225))
    transferred_cash_held = db.Column(db.Numeric(10,2), default=0.0)
    reason = db.Column(db.Text, nullable=True)

class BookingConversionLog(db.Model):
    """
    Unified audit log for every booking lifecycle conversion.
    Covers: Appointment→Normal, Normal→Appointment, Normal→Transfer, Appointment→Transfer.
    Transfer conversions are terminal; once a booking has is_transferred_in=True it cannot
    be converted again (enforced at the service layer, not here).
    """
    __tablename__ = "booking_conversion_log"

    id = db.Column(db.Integer, primary_key=True)

    # The booking_id of the booking being converted.
    # For transfer conversions this is the OLD booking id (which is deleted afterward).
    booking_id = db.Column(db.Integer, nullable=False)
    mr_no = db.Column(db.String(225), nullable=True)

    # Conversion direction string — one of:
    # "appointment_to_normal", "normal_to_appointment",
    # "normal_to_transfer", "appointment_to_transfer"
    from_type = db.Column(db.String(50), nullable=False)
    to_type   = db.Column(db.String(50), nullable=False)

    # For transfers: new booking ID created at target branch (null for in-place conversions)
    new_booking_id = db.Column(db.Integer, nullable=True)

    # Film inventory delta (+n means films returned to inventory, -n means films consumed).
    # 0 for conversions that don't touch inventory.
    films_delta = db.Column(db.Integer, default=0)

    # Cash held/moved during a transfer (always 0 for in-place conversions)
    cash_held_amount = db.Column(db.Numeric(10, 2), default=0)

    reason = db.Column(db.Text, nullable=True)
    converted_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class TechnicianBookingMedia(db.Model):
    __tablename__ = "technician_booking_media"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey('test_booking.id'), nullable=False)
    
    # Cloudflare R2 Storage Pointers
    file_url = db.Column(db.String(1024), nullable=False)
    file_name = db.Column(db.String(255), nullable=False)
    file_mime_type = db.Column(db.String(100), nullable=False)
    
    # MUST be BigInteger to support 3GB+ files
    file_size_bytes = db.Column(db.BigInteger, nullable=False)
    
    # Audit & Tracking
    uploaded_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    uploaded_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    # Soft Delete for compliance (don't hard-delete medical records)
    is_active = db.Column(db.Boolean, default=True)

    # Relationship (Optional but helpful for ORM querying)
    booking = db.relationship('TestBooking', backref=db.backref('technician_media', cascade='all, delete', lazy=True))
    chat_log_id = db.Column(db.Integer, db.ForeignKey('technician_chat_log.id'), nullable=True)

class BookingRefundLog(db.Model):
    __tablename__ = "booking_refund_logs"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    mr_no = db.Column(db.String(225), nullable=True)
    patient_name = db.Column(db.String(225), nullable=False)
    contact_no = db.Column(db.String(20), nullable=True)
    branch_id = db.Column(db.Integer, nullable=False, index=True)  # Refunding (acting) branch
    refund_amount = db.Column(db.Numeric(10, 2), default=0.0)
    reason = db.Column(db.Text, nullable=True)
    tests_summary = db.Column(db.Text, nullable=True)
    approved_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    initiated_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)

    # Cross-branch & original booking snapshot (for displaying refunded entries on View Bookings across both branches)
    linked_booking_id = db.Column(db.Integer, nullable=True, index=True)
    linked_branch_id = db.Column(db.Integer, nullable=True, index=True)
    is_transferred = db.Column(db.Boolean, default=False)
    origin_branch_id = db.Column(db.Integer, nullable=True)
    dest_branch_id = db.Column(db.Integer, nullable=True)
    origin_booking_id = db.Column(db.Integer, nullable=True)
    dest_booking_id = db.Column(db.Integer, nullable=True)
    booking_created_at = db.Column(db.DateTime(timezone=True), nullable=True)
    booking_created_by_name = db.Column(db.String(225), nullable=True)
    referred_dr_name = db.Column(db.String(225), nullable=True)
    total_amount = db.Column(db.Float, nullable=True)
    discount_amount = db.Column(db.Float, nullable=True)
    due_amount = db.Column(db.Float, nullable=True)
    approval_source = db.Column(db.String(50), nullable=True)


class FilmIssueLog(db.Model):
    __tablename__ = "film_issue_logs"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    test_id = db.Column(db.Integer, nullable=False)
    test_name = db.Column(db.String(255), nullable=True)
    action = db.Column(db.String(30), nullable=False)  # "Issued" or "Unticked"
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class InterBranchSettlement(db.Model):
    __tablename__ = "inter_branch_settlements"

    id = db.Column(db.Integer, primary_key=True)
    entry_type = db.Column(db.String(40), nullable=False, index=True)  # "CrossBranchRefund" or "TransferHeldCash"
    booking_id = db.Column(db.Integer, nullable=True, index=True)
    mr_no = db.Column(db.String(100), nullable=True)
    patient_name = db.Column(db.String(225), nullable=True)
    from_branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False, index=True)  # Branch that OWES
    to_branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False, index=True)    # Branch that IS OWED
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    status = db.Column(db.String(20), default="Pending", nullable=False, index=True)  # Pending / Settled / Cancelled
    description = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    settled_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    settled_at = db.Column(db.DateTime(timezone=True), nullable=True)
    settlement_method = db.Column(db.String(50), nullable=True)
    settlement_note = db.Column(db.Text, nullable=True)


class RefundApprovalRequest(db.Model):
    __tablename__ = "refund_approval_requests"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    linked_booking_id = db.Column(db.Integer, nullable=True, index=True)
    mr_no = db.Column(db.String(100), nullable=True)
    patient_name = db.Column(db.String(225), nullable=True)
    contact_no = db.Column(db.String(30), nullable=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=False, index=True)  # Acting branch whose drawer pays out
    refund_amount = db.Column(db.Numeric(10, 2), nullable=False)
    cash_breakdown = db.Column(db.Text, nullable=True)
    tests_summary = db.Column(db.Text, nullable=True)
    reason = db.Column(db.Text, nullable=False)
    requested_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    requested_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    status = db.Column(db.String(20), default="Pending", nullable=False, index=True)  # Pending / Approved / Rejected / Cancelled
    reviewed_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    admin_note = db.Column(db.Text, nullable=True)
    processed_refund_log_id = db.Column(db.Integer, nullable=True)


class DoctorMessageApproval(db.Model):
    __tablename__ = "doctor_message_approvals"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=True, index=True)
    mr_no = db.Column(db.String(100), nullable=True)
    patient_name = db.Column(db.String(225), nullable=True)
    tests_summary = db.Column(db.Text, nullable=True)
    referred_id = db.Column(db.Integer, nullable=True, index=True)
    doctor_name = db.Column(db.String(225), nullable=False)
    doctor_phone = db.Column(db.String(50), nullable=True)
    normalized_phone = db.Column(db.String(50), nullable=False)
    trigger_type = db.Column(db.String(40), default="New Booking", nullable=False)  # New Booking / Referral Updated
    message_text = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default="Pending", nullable=False, index=True)  # Pending / Sent / Rejected / Failed
    delivery_note = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)


class DiscountReviewRequest(db.Model):
    __tablename__ = "discount_review_requests"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey('branch.id'), nullable=True, index=True)
    mr_no = db.Column(db.String(100), nullable=True)
    patient_name = db.Column(db.String(225), nullable=True)
    tests_summary = db.Column(db.Text, nullable=True)
    tests_breakdown = db.Column(db.Text, nullable=True)  # JSON array of test floor details
    total_amount = db.Column(db.Float, nullable=False, default=0.0)
    allowed_floor_price = db.Column(db.Float, nullable=False, default=0.0)
    max_allowed_discount = db.Column(db.Float, nullable=False, default=0.0)
    discount_type = db.Column(db.String(30), nullable=True)
    discount_value = db.Column(db.Float, nullable=False, default=0.0)
    actual_discount_amount = db.Column(db.Float, nullable=False, default=0.0)
    net_amount = db.Column(db.Float, nullable=False, default=0.0)
    excess_discount_amount = db.Column(db.Float, nullable=False, default=0.0)
    booked_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    status = db.Column(db.String(20), default="Pending", nullable=False, index=True)  # Pending / Reviewed / Flagged
    reviewed_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    admin_note = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class DeletedBookingLog(db.Model):
    """
    Audit trail for Admin-only quiet booking deletions.
    When an Admin permanently deletes a booking from View Bookings, all linked
    financial transactions (cash/online payments, dues, referral shares/cuts)
    and film usage are quietly removed without creating a refund expense,
    while a complete snapshot is preserved here for All Case Statuses -> Deleted Entries.
    """
    __tablename__ = "deleted_booking_logs"

    id = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, nullable=False, index=True)
    linked_booking_id = db.Column(db.Integer, nullable=True)
    mr_no = db.Column(db.String(225), nullable=True)
    patient_name = db.Column(db.String(225), nullable=False)
    gender = db.Column(db.String(30), nullable=True)
    age = db.Column(db.Integer, nullable=True)
    age_unit = db.Column(db.String(20), nullable=True)
    contact_no = db.Column(db.String(30), nullable=True)

    branch_id = db.Column(db.Integer, nullable=False, index=True)
    branch_name = db.Column(db.String(225), nullable=True)
    tests_summary = db.Column(db.Text, nullable=True)
    referred_dr_name = db.Column(db.String(225), nullable=True)
    referred_non_dr_name = db.Column(db.String(225), nullable=True)

    total_amount = db.Column(db.Float, default=0.0)
    discount_amount = db.Column(db.Float, default=0.0)
    net_receivable = db.Column(db.Float, default=0.0)
    paid_amount = db.Column(db.Float, default=0.0)
    due_amount = db.Column(db.Float, default=0.0)
    payment_type = db.Column(db.String(50), nullable=True)

    removed_payments_total = db.Column(db.Float, default=0.0)
    removed_referral_share_total = db.Column(db.Float, default=0.0)
    removed_paid_share_total = db.Column(db.Float, default=0.0)

    is_transferred = db.Column(db.Boolean, default=False)
    transfer_info = db.Column(db.Text, nullable=True)

    booking_created_at = db.Column(db.DateTime(timezone=True), nullable=True)
    booking_created_by_name = db.Column(db.String(225), nullable=True)

    reason = db.Column(db.Text, nullable=False)
    deleted_by_user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    deleted_by_name = db.Column(db.String(225), nullable=True)
    deleted_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
