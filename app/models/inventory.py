from datetime import datetime, timezone
from app.extensions import db


INVENTORY_ITEM_META = {
    "MRI_FILM": {
        "code": "MRI_FILM",
        "label": "MRI Films",
        "short_label": "MRI Film",
        "pack_noun": "Packet",
        "default_units_per_pack": 100,
        "sub_unit": "Sheets",
        "credits_mri_printer": True,
        "badge_class": "bg-primary",
    },
    "XRAY_FILM": {
        "code": "XRAY_FILM",
        "label": "X-Ray Films",
        "short_label": "X-Ray Film",
        "pack_noun": "Packet",
        "default_units_per_pack": 100,
        "sub_unit": "Sheets",
        "credits_mri_printer": False,
        "badge_class": "bg-info text-dark",
    },
    "MRI_CONTRAST": {
        "code": "MRI_CONTRAST",
        "label": "MRI Contrast (20ml)",
        "short_label": "Contrast 20ml",
        "pack_noun": "Vial",
        "default_units_per_pack": 20,
        "sub_unit": "ml",
        "credits_mri_printer": False,
        "badge_class": "bg-purple text-white",
    },
    "MISC": {
        "code": "MISC",
        "label": "Misc / Custom Item",
        "short_label": "Misc Item",
        "pack_noun": "Item",
        "default_units_per_pack": 1,
        "sub_unit": "Unit",
        "credits_mri_printer": False,
        "badge_class": "bg-dark text-white",
    },
}

VALID_ITEM_TYPES = tuple(INVENTORY_ITEM_META.keys())
VALID_UNIT_STATUSES = ("InCentralStore", "InBranchStore", "PendingApproval", "Issued", "Damaged")


class InventoryBatch(db.Model):
    """Central Store stock-in batch added by Admin (creates N individual InventoryUnit rows)."""
    __tablename__ = "inventory_batches"

    id = db.Column(db.Integer, primary_key=True)
    batch_code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    item_type = db.Column(db.String(30), nullable=False, index=True)
    custom_item_name = db.Column(db.String(150), nullable=True)
    custom_unit_label = db.Column(db.String(40), nullable=True)
    sticker_size = db.Column(db.String(20), nullable=False, default="standard")  # standard | mini
    quantity = db.Column(db.Integer, nullable=False)
    units_per_pack = db.Column(db.Integer, nullable=False, default=100)
    lot_number = db.Column(db.String(80), nullable=True)
    supplier_name = db.Column(db.String(150), nullable=True)
    expiry_date = db.Column(db.Date, nullable=True)
    unit_cost = db.Column(db.Numeric(12, 2), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class InventoryBundle(db.Model):
    """Legacy table kept for historical records."""
    __tablename__ = "inventory_bundles"

    id = db.Column(db.Integer, primary_key=True)
    bundle_code = db.Column(db.String(40), unique=True, nullable=False, index=True)
    to_branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    item_type = db.Column(db.String(30), nullable=False, index=True)
    quantity = db.Column(db.Integer, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    dispatched_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    dispatched_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)


class InventoryUnit(db.Model):
    """Individually tracked MRI Film Packet, X-Ray Film Packet, MRI Contrast 20ml Vial, or Misc Tagged Item."""
    __tablename__ = "inventory_units"

    id = db.Column(db.Integer, primary_key=True)
    unit_code = db.Column(db.String(16), unique=True, nullable=False, index=True)  # 4-digit e.g. "1001"
    item_type = db.Column(db.String(30), nullable=False, index=True)
    custom_item_name = db.Column(db.String(150), nullable=True)
    custom_unit_label = db.Column(db.String(40), nullable=True)
    sticker_size = db.Column(db.String(20), nullable=False, default="standard")  # standard | mini
    units_per_pack = db.Column(db.Integer, nullable=False, default=100)
    batch_id = db.Column(db.Integer, db.ForeignKey("inventory_batches.id"), nullable=False, index=True)
    bundle_id = db.Column(db.Integer, db.ForeignKey("inventory_bundles.id"), nullable=True, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=True, index=True)  # NULL = Central Store; stamped when scanned
    status = db.Column(db.String(30), nullable=False, default="InCentralStore", index=True)
    lot_number = db.Column(db.String(80), nullable=True)
    expiry_date = db.Column(db.Date, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    dispatched_at = db.Column(db.DateTime(timezone=True), nullable=True)
    issued_at = db.Column(db.DateTime(timezone=True), nullable=True)
    issued_to_user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)

    @property
    def qr_payload(self):
        return f"TMC-INV:{self.unit_code}"


class InventoryOutRequest(db.Model):
    """Technician scan-out request routed to Admin Approvals."""
    __tablename__ = "inventory_out_requests"

    id = db.Column(db.Integer, primary_key=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("inventory_units.id"), nullable=False, index=True)
    unit_code = db.Column(db.String(16), nullable=False, index=True)
    item_type = db.Column(db.String(30), nullable=False, index=True)
    custom_item_name = db.Column(db.String(150), nullable=True)
    units_per_pack = db.Column(db.Integer, nullable=False, default=100)
    branch_id = db.Column(db.Integer, db.ForeignKey("branch.id"), nullable=False, index=True)
    requested_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    requested_at = db.Column(db.DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    technician_note = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Pending", index=True)  # Pending | Approved | Rejected
    film_txn_id = db.Column(db.Integer, nullable=True)           # Linked FilmInventoryTransaction (+100 IN) for MRI_FILM
    reversal_film_txn_id = db.Column(db.Integer, nullable=True)  # Linked reversal ADJUST (-100) if Admin rejects MRI_FILM
    reviewed_by = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    admin_note = db.Column(db.Text, nullable=True)
