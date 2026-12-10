import re
from datetime import datetime, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import func, or_
from sqlalchemy.orm import aliased

from app.extensions import db
from app.models.branch import Branch
from app.models.user import User
from app.models.test_booking import FilmInventoryTransaction
from app.models.inventory import (
    INVENTORY_ITEM_META,
    VALID_ITEM_TYPES,
    InventoryBatch,
    InventoryBundle,
    InventoryUnit,
    InventoryOutRequest,
)

LOCAL_TZ = ZoneInfo("Asia/Karachi")


def to_local(dt, fmt="%d-%m-%Y %I:%M:%S %p"):
    """Converts a UTC/naive datetime into formatted Asia/Karachi local time."""
    if not dt:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL_TZ).strftime(fmt)


def parse_unit_code(raw_code):
    """Normalizes QR payload ('TMC-INV:100001'), '#100001', or '100001' -> '100001'."""
    if not raw_code:
        return ""
    s = str(raw_code).strip().upper()
    if "TMC-INV:" in s:
        s = s.split("TMC-INV:", 1)[1].strip()
    s = s.lstrip("#").strip()
    m = re.search(r"\d+", s)
    return m.group(0) if m else s


def _short_branch(name, fallback="—"):
    if not name:
        return fallback
    return name.replace(" Branch", "").strip()


def _resolve_item_display(item_type, custom_item_name=None, custom_unit_label=None):
    """Returns (item_label, short_label, pack_noun, sub_unit) handling MISC custom items cleanly."""
    meta = INVENTORY_ITEM_META.get(item_type, {})
    if item_type == "MISC" and custom_item_name and str(custom_item_name).strip():
        cname = str(custom_item_name).strip()
        short_nm = cname if len(cname) <= 26 else (cname[:25].rstrip() + "…")
        u_lbl = str(custom_unit_label or "").strip() or "Unit"
        return cname, short_nm, u_lbl, u_lbl
    return (
        meta.get("label", item_type),
        meta.get("short_label", meta.get("label", item_type)),
        meta.get("pack_noun", "Unit"),
        meta.get("sub_unit", "Units"),
    )


def _allocate_4digit_unit_codes(qty):
    """Allocates `qty` unique 4-digit unit codes (1001–9999), ignoring legacy 6-digit codes."""
    rows = db.session.query(InventoryUnit.unit_code).all()
    used_4 = set()
    max_4 = 1000
    for (uc,) in rows:
        if uc and str(uc).isdigit():
            n = int(uc)
            if 1000 <= n <= 9999:
                used_4.add(n)
                if n > max_4:
                    max_4 = n

    allocated = []
    candidate = max_4 + 1
    if candidate > 9999:
        candidate = 1001

    checked = 0
    while len(allocated) < qty and checked < 9000:
        if candidate not in used_4:
            allocated.append(f"{candidate:04d}")
            used_4.add(candidate)
        candidate += 1
        if candidate > 9999:
            candidate = 1001
        checked += 1

    if len(allocated) < qty:
        raise ValueError("Not enough unused 4-digit inventory IDs available (1001–9999).")
    return allocated


def create_inventory_batch_service(
    item_type,
    quantity,
    admin_user_id,
    units_per_pack=None,
    lot_number=None,
    supplier_name=None,
    expiry_date_str=None,
    unit_cost=None,
    notes=None,
    custom_item_name=None,
    custom_unit_label=None,
    sticker_size=None,
):
    """Admin adds a stock-in batch to Central Store and generates unique 4-digit IDs + QR units."""
    try:
        item_type = str(item_type or "").strip().upper()
        if item_type not in VALID_ITEM_TYPES:
            return {"error": f"Invalid item type. Must be one of: {', '.join(VALID_ITEM_TYPES)}"}, 400

        try:
            qty = int(quantity)
        except (TypeError, ValueError):
            return {"error": "Quantity must be a valid positive integer."}, 400
        if qty < 1 or qty > 500:
            return {"error": "Quantity must be between 1 and 500 per batch."}, 400

        clean_custom_name = (str(custom_item_name).strip() or None) if custom_item_name else None
        clean_custom_unit = (str(custom_unit_label).strip() or None) if custom_unit_label else None
        if item_type == "MISC":
            if not clean_custom_name:
                return {"error": "Please enter a custom item name for Misc inventory (e.g. Ultrasound Gel, IV Cannula)."}, 400
            clean_custom_name = clean_custom_name[:150]
            if clean_custom_unit:
                clean_custom_unit = clean_custom_unit[:40]
        else:
            clean_custom_name = None
            clean_custom_unit = None

        raw_size = str(sticker_size or "").strip().lower()
        if raw_size in ("standard", "mini"):
            resolved_size = raw_size
        elif item_type == "MRI_CONTRAST":
            resolved_size = "mini"
        else:
            resolved_size = "standard"

        meta = INVENTORY_ITEM_META[item_type]
        if units_per_pack is not None and str(units_per_pack).strip() != "":
            try:
                upp = int(units_per_pack)
                if upp < 1 or upp > 10000:
                    return {"error": "Units per pack/vial must be between 1 and 10,000."}, 400
            except (TypeError, ValueError):
                return {"error": "Invalid units per pack value."}, 400
        else:
            upp = meta["default_units_per_pack"]

        exp_date = None
        if expiry_date_str and str(expiry_date_str).strip():
            try:
                exp_date = datetime.strptime(str(expiry_date_str).strip(), "%Y-%m-%d").date()
            except ValueError:
                return {"error": "Expiry date must be YYYY-MM-DD."}, 400

        cost_dec = None
        if unit_cost is not None and str(unit_cost).strip() != "":
            try:
                cost_dec = Decimal(str(unit_cost))
                if cost_dec < 0:
                    return {"error": "Unit cost cannot be negative."}, 400
            except Exception:
                return {"error": "Invalid unit cost."}, 400

        try:
            created_codes = _allocate_4digit_unit_codes(qty)
        except ValueError as ve:
            return {"error": str(ve)}, 400

        now_utc = datetime.now(timezone.utc)
        next_batch_num = (db.session.query(func.max(InventoryBatch.id)).scalar() or 0) + 1
        batch_code = f"BATCH-{next_batch_num:04d}"

        batch = InventoryBatch(
            batch_code=batch_code,
            item_type=item_type,
            custom_item_name=clean_custom_name,
            custom_unit_label=clean_custom_unit,
            sticker_size=resolved_size,
            quantity=qty,
            units_per_pack=upp,
            lot_number=(str(lot_number).strip() or None) if lot_number else None,
            supplier_name=(str(supplier_name).strip() or None) if supplier_name else None,
            expiry_date=exp_date,
            unit_cost=cost_dec,
            notes=(str(notes).strip() or None) if notes else None,
            created_by=admin_user_id,
            created_at=now_utc,
        )
        db.session.add(batch)
        db.session.flush()

        for uc in created_codes:
            u = InventoryUnit(
                unit_code=uc,
                item_type=item_type,
                custom_item_name=clean_custom_name,
                custom_unit_label=clean_custom_unit,
                sticker_size=resolved_size,
                units_per_pack=upp,
                batch_id=batch.id,
                bundle_id=None,
                branch_id=None,
                status="InCentralStore",
                lot_number=batch.lot_number,
                expiry_date=exp_date,
                created_at=now_utc,
            )
            db.session.add(u)

        db.session.commit()

        disp_label, _, disp_noun, _ = _resolve_item_display(item_type, clean_custom_name, clean_custom_unit)
        range_str = f"#{created_codes[0]} – #{created_codes[-1]}" if len(created_codes) > 1 else f"#{created_codes[0]}"
        default_mode = "mini" if resolved_size == "mini" else "a4"
        return {
            "message": f"Added {qty} {disp_noun}(s) of {disp_label} to Central Store ({range_str}).",
            "batch_id": batch.id,
            "batch_code": batch.batch_code,
            "item_type": item_type,
            "item_label": disp_label,
            "sticker_size": resolved_size,
            "default_print_mode": default_mode,
            "quantity": qty,
            "units_per_pack": upp,
            "unit_codes": created_codes,
        }, 201
    except Exception as e:
        db.session.rollback()
        print("Error in create_inventory_batch_service:", e)
        return {"error": str(e)}, 500


def dispatch_bundle_to_branch_service(
    to_branch_id,
    admin_user_id,
    item_type=None,
    quantity=None,
    unit_codes=None,
    notes=None,
):
    """
    Admin dispatches a bundle/batch of units from Central Store -> Branch Store.
    Supports either:
      - FIFO count dispatch: (item_type, quantity)
      - Explicit unit dispatch: unit_codes=[...]
    """
    try:
        try:
            target_bid = int(to_branch_id)
        except (TypeError, ValueError):
            return {"error": "Please select a valid destination branch."}, 400

        branch = Branch.query.get(target_bid)
        if not branch:
            return {"error": "Destination branch not found."}, 404

        now_utc = datetime.now(timezone.utc)
        selected_units = []

        if unit_codes and isinstance(unit_codes, list) and len(unit_codes) > 0:
            norm_codes = [parse_unit_code(c) for c in unit_codes if parse_unit_code(c)]
            if not norm_codes:
                return {"error": "No valid unit IDs provided."}, 400

            selected_units = (
                InventoryUnit.query.filter(
                    InventoryUnit.unit_code.in_(norm_codes),
                    InventoryUnit.status == "InCentralStore",
                )
                .with_for_update()
                .all()
            )
            if len(selected_units) != len(set(norm_codes)):
                found = {u.unit_code for u in selected_units}
                missing = [c for c in set(norm_codes) if c not in found]
                return {"error": f"These IDs are not available in Central Store: {', '.join(sorted(missing))}"}, 400

            item_types_found = {u.item_type for u in selected_units}
            resolved_type = next(iter(item_types_found)) if len(item_types_found) == 1 else "MIXED"
        else:
            item_type = str(item_type or "").strip().upper()
            if item_type not in VALID_ITEM_TYPES:
                return {"error": "Please select a valid item type."}, 400
            try:
                qty = int(quantity)
            except (TypeError, ValueError):
                return {"error": "Quantity must be a positive integer."}, 400
            if qty < 1:
                return {"error": "Quantity must be at least 1."}, 400

            selected_units = (
                InventoryUnit.query.filter(
                    InventoryUnit.item_type == item_type,
                    InventoryUnit.status == "InCentralStore",
                )
                .order_by(InventoryUnit.expiry_date.asc().nullslast(), InventoryUnit.id.asc())
                .limit(qty)
                .with_for_update()
                .all()
            )
            if len(selected_units) < qty:
                return {
                    "error": f"Only {len(selected_units)} {INVENTORY_ITEM_META[item_type]['pack_noun']}(s) available in Central Store (requested {qty})."
                }, 400
            resolved_type = item_type

        next_bnd_num = (db.session.query(func.max(InventoryBundle.id)).scalar() or 0) + 1
        bundle_code = f"BND-{next_bnd_num:04d}"

        bundle = InventoryBundle(
            bundle_code=bundle_code,
            to_branch_id=target_bid,
            item_type=resolved_type,
            quantity=len(selected_units),
            notes=(str(notes).strip() or None) if notes else None,
            dispatched_by=admin_user_id,
            dispatched_at=now_utc,
        )
        db.session.add(bundle)
        db.session.flush()

        dispatched_codes = []
        for u in selected_units:
            u.status = "InBranchStore"
            u.branch_id = target_bid
            u.bundle_id = bundle.id
            u.dispatched_at = now_utc
            db.session.add(u)
            dispatched_codes.append(u.unit_code)

        db.session.commit()

        return {
            "message": f"Dispatched {len(selected_units)} unit(s) ({bundle_code}) to {_short_branch(branch.branch_name)}.",
            "bundle_id": bundle.id,
            "bundle_code": bundle_code,
            "to_branch_name": branch.branch_name,
            "quantity": len(selected_units),
            "unit_codes": dispatched_codes,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in dispatch_bundle_to_branch_service:", e)
        return {"error": str(e)}, 500


def return_unit_to_central_service(unit_id, admin_user_id):
    """Admin returns an unconsumed InBranchStore unit back to Central Store."""
    try:
        u = InventoryUnit.query.filter_by(id=unit_id).with_for_update().first()
        if not u:
            return {"error": "Inventory unit not found."}, 404
        if u.status != "InBranchStore":
            return {"error": f"Cannot return unit #{u.unit_code} because its status is '{u.status}'."}, 400

        u.status = "InCentralStore"
        u.branch_id = None
        u.bundle_id = None
        u.dispatched_at = None
        db.session.add(u)
        db.session.commit()
        return {"message": f"Unit #{u.unit_code} returned to Central Store."}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def lookup_unit_for_scan_service(raw_code, user_role, branch_id):
    """
    Looks up a unit by QR payload or 4-digit ID and returns scan eligibility.
    Central-Store-Only workflow:
      - Any InCentralStore (or legacy InBranchStore) unit can be scanned by ANY branch.
      - Displays the scanning user's branch name as the branch where stock will be logged.
    """
    try:
        code = parse_unit_code(raw_code)
        if not code:
            return {"error": "Please scan a QR code or enter a 4-digit ID."}, 400

        u = InventoryUnit.query.filter_by(unit_code=code).first()
        if not u:
            return {"error": f"No inventory item found with ID #{code}."}, 404

        meta = INVENTORY_ITEM_META.get(u.item_type, {})
        item_label, short_label, pack_noun, sub_unit = _resolve_item_display(
            u.item_type, u.custom_item_name, u.custom_unit_label
        )

        scanner_br = Branch.query.get(int(branch_id)) if branch_id else None
        unit_br = Branch.query.get(u.branch_id) if u.branch_id else None

        can_request = True
        block_reason = None

        if u.status in ("InCentralStore", "InBranchStore"):
            if not scanner_br and not unit_br:
                can_request = False
                block_reason = "No active branch selected in your session. Please select a branch first."
        elif u.status == "PendingApproval":
            can_request = False
            where_txt = f" at {_short_branch(unit_br.branch_name)}" if unit_br else ""
            block_reason = f"This item was already scanned{where_txt} and is awaiting Admin approval."
        elif u.status == "Issued":
            can_request = False
            where_txt = f" at {_short_branch(unit_br.branch_name)}" if unit_br else ""
            block_reason = f"This item has already been issued and consumed{where_txt}."
        elif u.status == "Damaged":
            can_request = False
            block_reason = "This item is marked Damaged / Unavailable."
        else:
            can_request = False
            block_reason = f"This item is currently unavailable (status: {u.status})."

        if can_request:
            display_br = scanner_br or unit_br
            display_branch_id = display_br.id if display_br else None
            display_branch_name = display_br.branch_name if display_br else "Central Store"
        else:
            display_branch_id = u.branch_id
            display_branch_name = unit_br.branch_name if unit_br else "Central Store"

        return {
            "unit_id": u.id,
            "unit_code": u.unit_code,
            "qr_payload": u.qr_payload,
            "item_type": u.item_type,
            "item_label": item_label,
            "short_label": short_label,
            "custom_item_name": u.custom_item_name or "",
            "pack_noun": pack_noun,
            "units_per_pack": u.units_per_pack,
            "sub_unit": sub_unit,
            "sticker_size": u.sticker_size or "standard",
            "credits_mri_printer": bool(meta.get("credits_mri_printer", False)),
            "lot_number": u.lot_number or "—",
            "expiry_date": u.expiry_date.strftime("%d-%b-%Y") if u.expiry_date else "—",
            "status": u.status,
            "branch_id": display_branch_id,
            "branch_name": display_branch_name,
            "can_request_out": can_request,
            "block_reason": block_reason,
        }, 200
    except Exception as e:
        print("Error in lookup_unit_for_scan_service:", e)
        return {"error": str(e)}, 500


def submit_inventory_out_request_service(raw_code, user_id, user_role, branch_id, technician_note=None):
    """
    Technician (or Admin) scans QR or enters 4-digit ID to take stock at their branch:
      - Row-locked for idempotency (blocks duplicate scan submissions)
      - Accepts any InCentralStore (or legacy InBranchStore) unit
      - Stamps the scanning user's branch onto the unit & creates InventoryOutRequest for Admin Approvals
      - For MRI_FILM ONLY: IMMEDIATELY adds +units_per_pack (100) films to the scanning branch's
        FilmInventoryTransaction so MRI scans never stall waiting for Admin approval.
    """
    try:
        code = parse_unit_code(raw_code)
        if not code:
            return {"error": "Please scan a QR code or enter a 4-digit ID."}, 400

        u = InventoryUnit.query.filter_by(unit_code=code).with_for_update().first()
        if not u:
            return {"error": f"No inventory item found with ID #{code}."}, 404

        if u.status not in ("InCentralStore", "InBranchStore"):
            msg_map = {
                "PendingApproval": f"Unit #{code} is already pending Admin approval.",
                "Issued": f"Unit #{code} has already been issued.",
                "Damaged": f"Unit #{code} is marked Damaged.",
            }
            return {"error": msg_map.get(u.status, f"Unit #{code} is not available (status: {u.status}).")}, 409

        # Attribute scan to the scanning user's active branch
        target_branch_id = None
        if branch_id is not None and str(branch_id).isdigit():
            target_branch_id = int(branch_id)
        elif u.branch_id:
            target_branch_id = u.branch_id

        if not target_branch_id:
            return {"error": "No active branch found for your account. Please select a branch first."}, 400

        target_branch = Branch.query.get(target_branch_id)
        if not target_branch:
            return {"error": "Target branch not found."}, 404

        now_utc = datetime.now(timezone.utc)
        meta = INVENTORY_ITEM_META.get(u.item_type, {})
        item_label, _, _, _ = _resolve_item_display(u.item_type, u.custom_item_name, u.custom_unit_label)

        # Immediately credit MRI Film sheets (+100) to the scanning branch's printer ledger
        film_txn_id = None
        films_added = 0
        if meta.get("credits_mri_printer"):
            films_added = int(u.units_per_pack or 100)
            film_txn = FilmInventoryTransaction(
                transaction_type="IN",
                quantity=films_added,
                booking_id=None,
                reason=f"MRI Film Packet #{u.unit_code} (Pending Admin Approval)",
                handled_by=user_id,
                branch_id=target_branch_id,
                transaction_date=now_utc,
                created_at=now_utc,
            )
            db.session.add(film_txn)
            db.session.flush()
            film_txn_id = film_txn.id

        u.branch_id = target_branch_id
        u.status = "PendingApproval"
        u.issued_to_user_id = user_id
        db.session.add(u)

        req = InventoryOutRequest(
            unit_id=u.id,
            unit_code=u.unit_code,
            item_type=u.item_type,
            custom_item_name=u.custom_item_name,
            units_per_pack=u.units_per_pack,
            branch_id=target_branch_id,
            requested_by=user_id,
            requested_at=now_utc,
            technician_note=(str(technician_note).strip() or None) if technician_note else None,
            status="Pending",
            film_txn_id=film_txn_id,
        )
        db.session.add(req)
        db.session.commit()

        branch_short_nm = _short_branch(target_branch.branch_name, f"Branch #{target_branch_id}")
        extra_msg = (
            f" +{films_added} MRI films have been added to {branch_short_nm} printer immediately."
            if films_added > 0
            else ""
        )
        return {
            "message": f"{item_label} #{u.unit_code} logged to {branch_short_nm} and sent for Admin approval.{extra_msg}",
            "request_id": req.id,
            "unit_code": u.unit_code,
            "item_type": u.item_type,
            "item_label": item_label,
            "branch_id": target_branch_id,
            "branch_name": target_branch.branch_name,
            "films_added_immediately": films_added,
            "status": "Pending",
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in submit_inventory_out_request_service:", e)
        return {"error": str(e)}, 500


def get_inventory_out_requests_service(status_filter="Pending", branch_id=None, item_type=None, search_query=None):
    """Returns Inventory Out approval requests for Admin Approvals tab (zero N+1)."""
    try:
        branch_map = {br.id: _short_branch(br.branch_name, f"Branch #{br.id}") for br in Branch.query.all()}
        ReqU = aliased(User)
        RevU = aliased(User)

        q = (
            db.session.query(
                InventoryOutRequest,
                InventoryUnit.lot_number,
                InventoryUnit.expiry_date,
                InventoryUnit.custom_item_name.label("unit_custom_name"),
                InventoryUnit.custom_unit_label.label("unit_custom_label"),
                ReqU.name.label("req_by_name"),
                RevU.name.label("rev_by_name"),
            )
            .outerjoin(InventoryUnit, InventoryUnit.id == InventoryOutRequest.unit_id)
            .outerjoin(ReqU, ReqU.id == InventoryOutRequest.requested_by)
            .outerjoin(RevU, RevU.id == InventoryOutRequest.reviewed_by)
        )
        if branch_id and str(branch_id).isdigit():
            q = q.filter(InventoryOutRequest.branch_id == int(branch_id))
        if item_type and str(item_type).upper() in VALID_ITEM_TYPES:
            q = q.filter(InventoryOutRequest.item_type == str(item_type).upper())

        rows = q.order_by(InventoryOutRequest.requested_at.desc()).limit(300).all()

        all_items = []
        for r, lot_no, exp_dt, u_cname, u_ulbl, req_nm, rev_nm in rows:
            meta = INVENTORY_ITEM_META.get(r.item_type, {})
            item_label, _, pack_noun, sub_unit = _resolve_item_display(
                r.item_type, r.custom_item_name or u_cname, u_ulbl
            )
            all_items.append({
                "id": r.id,
                "ref": f"INV-{r.id}",
                "unit_id": r.unit_id,
                "unit_code": r.unit_code,
                "item_type": r.item_type,
                "item_label": item_label,
                "custom_item_name": r.custom_item_name or u_cname or "",
                "pack_noun": pack_noun,
                "units_per_pack": r.units_per_pack,
                "sub_unit": sub_unit,
                "credits_mri_printer": bool(meta.get("credits_mri_printer", False)),
                "lot_number": lot_no or "—",
                "expiry_date": exp_dt.strftime("%d-%b-%Y") if exp_dt else "—",
                "branch_id": r.branch_id,
                "branch_name": branch_map.get(r.branch_id, f"Branch #{r.branch_id}"),
                "requested_by": req_nm or "Technician",
                "requested_at": to_local(r.requested_at, "%d-%m-%Y %I:%M:%S %p") if r.requested_at else "—",
                "technician_note": r.technician_note or "",
                "status": r.status,
                "film_txn_id": r.film_txn_id,
                "reversal_film_txn_id": r.reversal_film_txn_id,
                "reviewed_by": rev_nm,
                "reviewed_at": to_local(r.reviewed_at, "%d-%m-%Y %I:%M:%S %p") if r.reviewed_at else None,
                "admin_note": r.admin_note or "",
            })

        counts = {
            "pending": sum(1 for x in all_items if x["status"] == "Pending"),
            "approved": sum(1 for x in all_items if x["status"] == "Approved"),
            "rejected": sum(1 for x in all_items if x["status"] == "Rejected"),
            "all": len(all_items),
        }

        filtered = all_items
        if status_filter and status_filter.lower() != "all":
            filtered = [x for x in filtered if x["status"].lower() == status_filter.lower()]
        if search_query and search_query.strip():
            ql = search_query.strip().lower()
            filtered = [
                x for x in filtered
                if ql in f"{x['ref']} {x['unit_code']} {x['item_label']} {x['branch_name']} {x['requested_by']} {x['technician_note']} {x['lot_number']} {x['status']}".lower()
            ]

        return {"items": filtered, "counts": counts}, 200
    except Exception as e:
        print("Error in get_inventory_out_requests_service:", e)
        return {"error": str(e)}, 500


def approve_inventory_out_request_service(request_id, admin_user_id, admin_note=""):
    """Admin approves & formally issues a scanned inventory item."""
    try:
        req = InventoryOutRequest.query.filter_by(id=request_id).with_for_update().first()
        if not req:
            return {"error": "Inventory out request not found."}, 404
        if req.status != "Pending":
            return {"error": f"Request INV-{req.id} is already '{req.status}'."}, 409

        u = InventoryUnit.query.filter_by(id=req.unit_id).with_for_update().first()
        if not u:
            return {"error": "Linked inventory unit not found."}, 404

        now_utc = datetime.now(timezone.utc)
        req.status = "Approved"
        req.reviewed_by = admin_user_id
        req.reviewed_at = now_utc
        req.admin_note = (str(admin_note).strip() or None) if admin_note else None
        db.session.add(req)

        u.status = "Issued"
        u.branch_id = req.branch_id
        u.issued_at = now_utc
        u.issued_to_user_id = req.requested_by
        db.session.add(u)

        # Update linked MRI film ledger description (no duplicate film addition)
        if req.film_txn_id:
            ft = FilmInventoryTransaction.query.get(req.film_txn_id)
            if ft:
                ft.reason = f"MRI Film Packet #{req.unit_code} (Approved & Issued)"
                db.session.add(ft)

        db.session.commit()
        item_label, _, _, _ = _resolve_item_display(req.item_type, req.custom_item_name or u.custom_item_name, u.custom_unit_label)
        return {
            "message": f"Approved & issued {item_label} #{req.unit_code}.",
            "request_id": req.id,
            "unit_code": req.unit_code,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in approve_inventory_out_request_service:", e)
        return {"error": str(e)}, 500


def reject_inventory_out_request_service(request_id, admin_user_id, admin_note=""):
    """
    Admin rejects a scanned inventory item:
      - Returns unit cleanly to Central Store (InCentralStore, branch_id=None) so any branch can scan it again.
      - For MRI_FILM: atomically reverses the +100 films via ADJUST (-100) in FilmInventoryTransaction.
    """
    try:
        req = InventoryOutRequest.query.filter_by(id=request_id).with_for_update().first()
        if not req:
            return {"error": "Inventory out request not found."}, 404
        if req.status != "Pending":
            return {"error": f"Request INV-{req.id} is already '{req.status}'."}, 409

        u = InventoryUnit.query.filter_by(id=req.unit_id).with_for_update().first()
        if not u:
            return {"error": "Linked inventory unit not found."}, 404

        now_utc = datetime.now(timezone.utc)
        films_reversed = 0

        if req.item_type == "MRI_FILM" and req.film_txn_id and not req.reversal_film_txn_id:
            films_reversed = int(req.units_per_pack or 100)
            rev_txn = FilmInventoryTransaction(
                transaction_type="ADJUST",
                quantity=-films_reversed,
                booking_id=None,
                reason=f"Reversal: Rejected MRI Film Packet #{req.unit_code}",
                handled_by=admin_user_id,
                branch_id=req.branch_id,
                transaction_date=now_utc,
                created_at=now_utc,
            )
            db.session.add(rev_txn)
            db.session.flush()
            req.reversal_film_txn_id = rev_txn.id

            orig_ft = FilmInventoryTransaction.query.get(req.film_txn_id)
            if orig_ft:
                orig_ft.reason = f"MRI Film Packet #{req.unit_code} (Rejected & Reversed)"
                db.session.add(orig_ft)

        req.status = "Rejected"
        req.reviewed_by = admin_user_id
        req.reviewed_at = now_utc
        req.admin_note = (str(admin_note).strip() or None) if admin_note else None
        db.session.add(req)

        u.status = "InCentralStore"
        u.branch_id = None
        u.bundle_id = None
        u.issued_to_user_id = None
        db.session.add(u)

        db.session.commit()

        rev_note = f" Reversed -{films_reversed} films from branch printer." if films_reversed > 0 else ""
        return {
            "message": f"Rejected #{req.unit_code} and returned to Central Store.{rev_note}",
            "request_id": req.id,
            "unit_code": req.unit_code,
            "films_reversed": films_reversed,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in reject_inventory_out_request_service:", e)
        return {"error": str(e)}, 500


def get_inventory_overview_service(branch_id=None, item_type=None, status_filter=None, search_query=None):
    """Comprehensive Admin Inventory dashboard payload (Central Store + Branch Usage + Batches + Units)."""
    try:
        branches = Branch.query.order_by(Branch.id.asc()).all()
        branch_short = {b.id: _short_branch(b.branch_name, f"Branch #{b.id}") for b in branches}

        # Aggregate counts by (branch_id, item_type, status) in ONE query
        agg_rows = (
            db.session.query(
                InventoryUnit.branch_id,
                InventoryUnit.item_type,
                InventoryUnit.status,
                func.count(InventoryUnit.id),
            )
            .group_by(InventoryUnit.branch_id, InventoryUnit.item_type, InventoryUnit.status)
            .all()
        )

        central_counts = {k: 0 for k in VALID_ITEM_TYPES}
        branch_matrix = {
            b.id: {
                "branch_id": b.id,
                "branch_name": b.branch_name,
                "branch_short": branch_short[b.id],
                "pending": {k: 0 for k in VALID_ITEM_TYPES},
                "issued": {k: 0 for k in VALID_ITEM_TYPES},
            }
            for b in branches
        }

        total_pending_approvals = 0
        for bid, itype, st, cnt in agg_rows:
            if itype not in VALID_ITEM_TYPES:
                continue
            # Central-Store-Only model: any unconsumed stock (InCentralStore or legacy InBranchStore) counts as Central Store available
            if st in ("InCentralStore", "InBranchStore"):
                central_counts[itype] += cnt
            elif bid in branch_matrix:
                if st == "PendingApproval":
                    branch_matrix[bid]["pending"][itype] += cnt
                    total_pending_approvals += cnt
                elif st == "Issued":
                    branch_matrix[bid]["issued"][itype] += cnt

        # Recent 50 batches with live unit status counts
        batch_rows = (
            db.session.query(InventoryBatch, User.name.label("creator_name"))
            .outerjoin(User, User.id == InventoryBatch.created_by)
            .order_by(InventoryBatch.id.desc())
            .limit(50)
            .all()
        )
        batch_ids = [b.id for b, _ in batch_rows]
        batch_unit_stats = {}
        batch_code_ranges = {}
        if batch_ids:
            for bid_b, st_b, cnt_b in (
                db.session.query(InventoryUnit.batch_id, InventoryUnit.status, func.count(InventoryUnit.id))
                .filter(InventoryUnit.batch_id.in_(batch_ids))
                .group_by(InventoryUnit.batch_id, InventoryUnit.status)
                .all()
            ):
                batch_unit_stats.setdefault(bid_b, {})[st_b] = cnt_b
            # Fetch min/max unit_code ordered by unit id so numeric order is accurate
            unit_code_rows = (
                db.session.query(InventoryUnit.batch_id, InventoryUnit.unit_code)
                .filter(InventoryUnit.batch_id.in_(batch_ids))
                .order_by(InventoryUnit.id.asc())
                .all()
            )
            by_batch = {}
            for bid_b, uc in unit_code_rows:
                by_batch.setdefault(bid_b, []).append(uc)
            for bid_b, codes in by_batch.items():
                batch_code_ranges[bid_b] = f"#{codes[0]} – #{codes[-1]}" if len(codes) > 1 else f"#{codes[0]}"

        batches_out = []
        for b, cname in batch_rows:
            item_label, _, pack_noun, sub_unit = _resolve_item_display(
                b.item_type, b.custom_item_name, b.custom_unit_label
            )
            st_map = batch_unit_stats.get(b.id, {})
            stk_sz = b.sticker_size or ("mini" if b.item_type == "MRI_CONTRAST" else "standard")
            batches_out.append({
                "id": b.id,
                "batch_code": b.batch_code,
                "item_type": b.item_type,
                "item_label": item_label,
                "custom_item_name": b.custom_item_name or "",
                "custom_unit_label": b.custom_unit_label or "",
                "sticker_size": stk_sz,
                "default_print_mode": "mini" if stk_sz == "mini" else "a4",
                "pack_noun": pack_noun,
                "quantity": b.quantity,
                "units_per_pack": b.units_per_pack,
                "sub_unit": sub_unit,
                "code_range": batch_code_ranges.get(b.id, "—"),
                "lot_number": b.lot_number or "—",
                "supplier_name": b.supplier_name or "—",
                "expiry_date": b.expiry_date.strftime("%d-%b-%Y") if b.expiry_date else "—",
                "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None,
                "notes": b.notes or "",
                "created_by": cname or "Admin",
                "created_at": to_local(b.created_at, "%d-%b-%Y %I:%M %p") if b.created_at else "—",
                "in_central": st_map.get("InCentralStore", 0) + st_map.get("InBranchStore", 0),
                "pending": st_map.get("PendingApproval", 0),
                "issued": st_map.get("Issued", 0),
            })

        # Filtered individual units ledger (latest 300)
        IssuedU = aliased(User)
        uq = (
            db.session.query(
                InventoryUnit,
                InventoryBatch.batch_code,
                IssuedU.name.label("issued_to_name"),
            )
            .outerjoin(InventoryBatch, InventoryBatch.id == InventoryUnit.batch_id)
            .outerjoin(IssuedU, IssuedU.id == InventoryUnit.issued_to_user_id)
        )
        if branch_id and str(branch_id).lower() == "central":
            uq = uq.filter(InventoryUnit.status.in_(("InCentralStore", "InBranchStore")))
        elif branch_id and str(branch_id).isdigit():
            uq = uq.filter(
                InventoryUnit.branch_id == int(branch_id),
                InventoryUnit.status.in_(("PendingApproval", "Issued")),
            )
        if item_type and str(item_type).upper() in VALID_ITEM_TYPES:
            uq = uq.filter(InventoryUnit.item_type == str(item_type).upper())
        if status_filter and status_filter.lower() != "all":
            if status_filter == "InCentralStore":
                uq = uq.filter(InventoryUnit.status.in_(("InCentralStore", "InBranchStore")))
            else:
                uq = uq.filter(InventoryUnit.status == status_filter)
        if search_query and search_query.strip():
            raw_s = search_query.strip()
            s_like = f"%{raw_s}%"
            code_clean = parse_unit_code(raw_s)
            conds = [
                InventoryUnit.unit_code.ilike(s_like),
                InventoryUnit.lot_number.ilike(s_like),
                InventoryUnit.custom_item_name.ilike(s_like),
                InventoryBatch.batch_code.ilike(s_like),
                IssuedU.name.ilike(s_like),
            ]
            if code_clean:
                conds.append(InventoryUnit.unit_code == code_clean)
            uq = uq.filter(or_(*conds))

        unit_rows = uq.order_by(InventoryUnit.id.desc()).limit(300).all()
        units_out = []
        for u, bcode, iss_nm in unit_rows:
            item_label, _, pack_noun, sub_unit = _resolve_item_display(
                u.item_type, u.custom_item_name, u.custom_unit_label
            )
            stk_sz = u.sticker_size or ("mini" if u.item_type == "MRI_CONTRAST" else "standard")
            is_unconsumed = u.status in ("InCentralStore", "InBranchStore")
            loc_label = "Central Store" if is_unconsumed else (branch_short.get(u.branch_id, "Central Store") if u.branch_id else "Central Store")
            units_out.append({
                "id": u.id,
                "unit_code": u.unit_code,
                "qr_payload": u.qr_payload,
                "item_type": u.item_type,
                "item_label": item_label,
                "custom_item_name": u.custom_item_name or "",
                "sticker_size": stk_sz,
                "default_print_mode": "mini" if stk_sz == "mini" else "a4",
                "pack_noun": pack_noun,
                "units_per_pack": u.units_per_pack,
                "sub_unit": sub_unit,
                "batch_id": u.batch_id,
                "batch_code": bcode or "—",
                "branch_id": None if is_unconsumed else u.branch_id,
                "branch_name": loc_label,
                "status": "InCentralStore" if is_unconsumed else u.status,
                "lot_number": u.lot_number or "—",
                "expiry_date": u.expiry_date.strftime("%d-%b-%Y") if u.expiry_date else "—",
                "issued_to": iss_nm or "—",
                "created_at": to_local(u.created_at, "%d-%b-%Y %I:%M %p") if u.created_at else "—",
                "issued_at": to_local(u.issued_at, "%d-%b-%Y %I:%M %p") if u.issued_at else "—",
            })

        return {
            "central_counts": central_counts,
            "branch_matrix": list(branch_matrix.values()),
            "pending_approvals_count": total_pending_approvals,
            "batches": batches_out,
            "units": units_out,
            "item_meta": INVENTORY_ITEM_META,
        }, 200
    except Exception as e:
        print("Error in get_inventory_overview_service:", e)
        return {"error": str(e)}, 500


def get_technician_scan_summary_service(user_id, branch_id):
    """Returns branch scan-out summary (pending & issued counts) + recent 30 requests."""
    try:
        br = Branch.query.get(branch_id) if branch_id else None
        branch_pending = {k: 0 for k in VALID_ITEM_TYPES}
        branch_issued = {k: 0 for k in VALID_ITEM_TYPES}
        central_available = {k: 0 for k in VALID_ITEM_TYPES}

        for itype, cnt in (
            db.session.query(InventoryUnit.item_type, func.count(InventoryUnit.id))
            .filter(InventoryUnit.status.in_(("InCentralStore", "InBranchStore")))
            .group_by(InventoryUnit.item_type)
            .all()
        ):
            if itype in central_available:
                central_available[itype] = cnt

        if branch_id:
            for itype, st, cnt in (
                db.session.query(InventoryUnit.item_type, InventoryUnit.status, func.count(InventoryUnit.id))
                .filter(
                    InventoryUnit.branch_id == int(branch_id),
                    InventoryUnit.status.in_(("PendingApproval", "Issued")),
                )
                .group_by(InventoryUnit.item_type, InventoryUnit.status)
                .all()
            ):
                if itype not in VALID_ITEM_TYPES:
                    continue
                if st == "PendingApproval":
                    branch_pending[itype] = cnt
                elif st == "Issued":
                    branch_issued[itype] = cnt

        RevU = aliased(User)
        req_q = (
            db.session.query(
                InventoryOutRequest,
                InventoryUnit.custom_item_name.label("u_cname"),
                InventoryUnit.custom_unit_label.label("u_ulbl"),
                RevU.name.label("rev_name"),
            )
            .outerjoin(InventoryUnit, InventoryUnit.id == InventoryOutRequest.unit_id)
            .outerjoin(RevU, RevU.id == InventoryOutRequest.reviewed_by)
        )
        if branch_id:
            req_q = req_q.filter(InventoryOutRequest.branch_id == int(branch_id))
        else:
            req_q = req_q.filter(InventoryOutRequest.requested_by == user_id)

        req_rows = req_q.order_by(InventoryOutRequest.requested_at.desc()).limit(30).all()
        recent = []
        for r, u_cname, u_ulbl, rev_nm in req_rows:
            meta = INVENTORY_ITEM_META.get(r.item_type, {})
            item_label, _, _, sub_unit = _resolve_item_display(
                r.item_type, r.custom_item_name or u_cname, u_ulbl
            )
            recent.append({
                "id": r.id,
                "ref": f"INV-{r.id}",
                "unit_code": r.unit_code,
                "item_type": r.item_type,
                "item_label": item_label,
                "units_per_pack": r.units_per_pack,
                "sub_unit": sub_unit,
                "credits_mri_printer": bool(meta.get("credits_mri_printer", False)),
                "status": r.status,
                "technician_note": r.technician_note or "",
                "admin_note": r.admin_note or "",
                "requested_at": to_local(r.requested_at, "%d-%b-%Y %I:%M %p") if r.requested_at else "—",
                "reviewed_by": rev_nm,
                "reviewed_at": to_local(r.reviewed_at, "%d-%b-%Y %I:%M %p") if r.reviewed_at else None,
            })

        return {
            "branch_name": br.branch_name if br else "Assigned Branch",
            "branch_pending": branch_pending,
            "branch_issued": branch_issued,
            "central_available": central_available,
            "recent_requests": recent,
        }, 200
    except Exception as e:
        print("Error in get_technician_scan_summary_service:", e)
        return {"error": str(e)}, 500


def get_units_for_stickers_service(batch_id=None, bundle_id=None, unit_codes_csv=None):
    """Returns ordered unit sticker payloads for printable A4 Standard, Mini Vial, or Thermal stickers."""
    try:
        q = db.session.query(InventoryUnit, InventoryBatch.batch_code).outerjoin(
            InventoryBatch, InventoryBatch.id == InventoryUnit.batch_id
        )
        title = "Inventory QR Stickers"
        if batch_id and str(batch_id).isdigit():
            q = q.filter(InventoryUnit.batch_id == int(batch_id))
            b = InventoryBatch.query.get(int(batch_id))
            if b:
                lbl, _, _, _ = _resolve_item_display(b.item_type, b.custom_item_name, b.custom_unit_label)
                title = f"Stickers — {b.batch_code} ({lbl})"
        elif bundle_id and str(bundle_id).isdigit():
            q = q.filter(InventoryUnit.bundle_id == int(bundle_id))
            bnd = InventoryBundle.query.get(int(bundle_id))
            if bnd:
                title = f"Stickers — {bnd.bundle_code}"
        elif unit_codes_csv:
            codes = [parse_unit_code(c) for c in str(unit_codes_csv).split(",") if parse_unit_code(c)]
            if not codes:
                return {"error": "No valid unit IDs specified."}, 400
            q = q.filter(InventoryUnit.unit_code.in_(codes))
            title = f"Stickers ({len(codes)} item(s))"
        else:
            return {"error": "Specify batch_id or codes."}, 400

        rows = q.order_by(InventoryUnit.id.asc()).all()
        stickers = []
        mini_count = 0
        for u, bcode in rows:
            item_label, short_label, pack_noun, sub_unit = _resolve_item_display(
                u.item_type, u.custom_item_name, u.custom_unit_label
            )
            stk_sz = u.sticker_size or ("mini" if u.item_type == "MRI_CONTRAST" else "standard")
            if stk_sz == "mini":
                mini_count += 1
            stickers.append({
                "unit_code": u.unit_code,
                "qr_payload": u.qr_payload,
                "item_type": u.item_type,
                "item_label": item_label,
                "short_label": short_label,
                "pack_noun": pack_noun,
                "units_per_pack": u.units_per_pack,
                "sub_unit": sub_unit,
                "sticker_size": stk_sz,
                "batch_code": bcode or "—",
                "lot_number": u.lot_number or "",
                "expiry_date": u.expiry_date.strftime("%d-%b-%Y") if u.expiry_date else "",
            })

        default_mode = "mini" if (stickers and mini_count >= (len(stickers) / 2)) else "a4"
        return {"title": title, "stickers": stickers, "default_mode": default_mode}, 200
    except Exception as e:
        print("Error in get_units_for_stickers_service:", e)
        return {"error": str(e)}, 500


def _delete_units_core(units):
    """
    Deletes the given InventoryUnit rows along with any linked InventoryOutRequest
    and FilmInventoryTransaction rows, then updates/cleans up affected InventoryBatches.
    Returns (deleted_count, reversed_films_total).
    """
    if not units:
        return 0, 0

    unit_ids = [u.id for u in units]
    affected_batch_ids = {u.batch_id for u in units if u.batch_id}

    reqs = InventoryOutRequest.query.filter(InventoryOutRequest.unit_id.in_(unit_ids)).all()
    film_txn_ids_to_delete = set()
    reversed_films_total = 0
    for r in reqs:
        if r.film_txn_id:
            film_txn_ids_to_delete.add(r.film_txn_id)
            if not r.reversal_film_txn_id and r.item_type == "MRI_FILM":
                reversed_films_total += int(r.units_per_pack or 0)
        if r.reversal_film_txn_id:
            film_txn_ids_to_delete.add(r.reversal_film_txn_id)

    if film_txn_ids_to_delete:
        FilmInventoryTransaction.query.filter(
            FilmInventoryTransaction.id.in_(list(film_txn_ids_to_delete))
        ).delete(synchronize_session=False)

    if reqs:
        InventoryOutRequest.query.filter(
            InventoryOutRequest.unit_id.in_(unit_ids)
        ).delete(synchronize_session=False)

    InventoryUnit.query.filter(InventoryUnit.id.in_(unit_ids)).delete(synchronize_session=False)
    db.session.flush()

    for bid in affected_batch_ids:
        rem = db.session.query(func.count(InventoryUnit.id)).filter(InventoryUnit.batch_id == bid).scalar() or 0
        batch = InventoryBatch.query.get(bid)
        if batch:
            if rem == 0:
                db.session.delete(batch)
            else:
                batch.quantity = rem
                db.session.add(batch)

    return len(unit_ids), reversed_films_total


def delete_inventory_unit_service(unit_id, admin_user_id):
    """Admin permanently deletes a single inventory unit (and cleans up linked requests/printer txns)."""
    try:
        u = InventoryUnit.query.filter_by(id=unit_id).with_for_update().first()
        if not u:
            return {"error": "Inventory unit not found."}, 404
        code = u.unit_code
        deleted_cnt, rev_films = _delete_units_core([u])
        db.session.commit()
        extra = f" Removed +{rev_films} MRI films from branch printer ledger." if rev_films > 0 else ""
        return {
            "message": f"Deleted inventory unit #{code}.{extra}",
            "deleted_count": deleted_cnt,
            "reversed_films": rev_films,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in delete_inventory_unit_service:", e)
        return {"error": str(e)}, 500


def bulk_delete_inventory_units_service(unit_ids=None, unit_codes=None, admin_user_id=None):
    """Admin deletes multiple selected inventory units at once."""
    try:
        q = InventoryUnit.query
        if unit_ids and isinstance(unit_ids, list):
            clean_ids = [int(x) for x in unit_ids if str(x).isdigit()]
            if not clean_ids:
                return {"error": "No valid unit IDs provided."}, 400
            units = q.filter(InventoryUnit.id.in_(clean_ids)).with_for_update().all()
        elif unit_codes and isinstance(unit_codes, list):
            clean_codes = [parse_unit_code(c) for c in unit_codes if parse_unit_code(c)]
            if not clean_codes:
                return {"error": "No valid unit codes provided."}, 400
            units = q.filter(InventoryUnit.unit_code.in_(clean_codes)).with_for_update().all()
        else:
            return {"error": "Please select at least one inventory entry to delete."}, 400

        if not units:
            return {"error": "No matching inventory units found."}, 404

        deleted_cnt, rev_films = _delete_units_core(units)
        db.session.commit()
        extra = f" Removed {rev_films} MRI film sheet credit(s) from printer ledger." if rev_films > 0 else ""
        return {
            "message": f"Deleted {deleted_cnt} inventory entry(s).{extra}",
            "deleted_count": deleted_cnt,
            "reversed_films": rev_films,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in bulk_delete_inventory_units_service:", e)
        return {"error": str(e)}, 500


def delete_inventory_batch_service(batch_id, admin_user_id):
    """Admin deletes an entire stock-in batch and all its inventory units."""
    try:
        batch = InventoryBatch.query.filter_by(id=batch_id).with_for_update().first()
        if not batch:
            return {"error": "Inventory batch not found."}, 404
        bcode = batch.batch_code
        units = InventoryUnit.query.filter_by(batch_id=batch.id).with_for_update().all()
        deleted_cnt, rev_films = _delete_units_core(units)
        # If batch had 0 units already, ensure it is deleted too
        still = InventoryBatch.query.get(batch_id)
        if still:
            db.session.delete(still)
        db.session.commit()
        extra = f" Removed {rev_films} MRI film sheet credit(s) from printer ledger." if rev_films > 0 else ""
        return {
            "message": f"Deleted batch {bcode} ({deleted_cnt} unit(s)).{extra}",
            "deleted_count": deleted_cnt,
            "reversed_films": rev_films,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in delete_inventory_batch_service:", e)
        return {"error": str(e)}, 500


def get_branch_breakdown_service(
    branch_id=None,
    item_type=None,
    status_filter=None,
    from_date=None,
    to_date=None,
    search_query=None,
):
    """
    Filterable Branch Usage Breakdown (powers sliding branch tabs + PDF export).
    Supports: branch_id ('all' or int), item_type, status ('all'|'PendingApproval'|'Issued'),
    Lab-Day date bounds (from_date..to_date, 08:00 -> 04:00+1), and search text.
    """
    try:
        from app.helper import get_lab_date_bounds

        branches = Branch.query.order_by(Branch.id.asc()).all()
        branch_map = {b.id: b.branch_name for b in branches}
        branch_short = {b.id: _short_branch(b.branch_name, f"Branch #{b.id}") for b in branches}

        start_utc, end_utc = None, None
        if from_date and to_date:
            start_utc, end_utc = get_lab_date_bounds(
                from_date,
                to_date,
                int(branch_id) if (branch_id and str(branch_id).isdigit()) else None,
            )
        elif from_date:
            start_utc, end_utc = get_lab_date_bounds(
                from_date,
                from_date,
                int(branch_id) if (branch_id and str(branch_id).isdigit()) else None,
            )
        elif to_date:
            start_utc, end_utc = get_lab_date_bounds(
                to_date,
                to_date,
                int(branch_id) if (branch_id and str(branch_id).isdigit()) else None,
            )

        # Fetch all branch-attributed units (PendingApproval or Issued) with latest request timestamp & scanner name
        IssuedU = aliased(User)
        latest_req_subq = (
            db.session.query(
                InventoryOutRequest.unit_id.label("u_id"),
                func.max(InventoryOutRequest.id).label("max_req_id"),
            )
            .filter(InventoryOutRequest.status.in_(("Pending", "Approved")))
            .group_by(InventoryOutRequest.unit_id)
            .subquery()
        )
        ReqU = aliased(User)

        q = (
            db.session.query(
                InventoryUnit,
                InventoryBatch.batch_code,
                InventoryOutRequest.requested_at,
                InventoryOutRequest.technician_note,
                InventoryOutRequest.id.label("req_id"),
                ReqU.name.label("req_user_name"),
                IssuedU.name.label("issued_user_name"),
            )
            .outerjoin(InventoryBatch, InventoryBatch.id == InventoryUnit.batch_id)
            .outerjoin(latest_req_subq, latest_req_subq.c.u_id == InventoryUnit.id)
            .outerjoin(InventoryOutRequest, InventoryOutRequest.id == latest_req_subq.c.max_req_id)
            .outerjoin(ReqU, ReqU.id == InventoryOutRequest.requested_by)
            .outerjoin(IssuedU, IssuedU.id == InventoryUnit.issued_to_user_id)
            .filter(
                InventoryUnit.branch_id.isnot(None),
                InventoryUnit.status.in_(("PendingApproval", "Issued")),
            )
        )

        if item_type and str(item_type).upper() in VALID_ITEM_TYPES:
            q = q.filter(InventoryUnit.item_type == str(item_type).upper())

        if status_filter and status_filter.lower() in ("pendingapproval", "pending"):
            q = q.filter(InventoryUnit.status == "PendingApproval")
        elif status_filter and status_filter.lower() in ("issued", "approved"):
            q = q.filter(InventoryUnit.status == "Issued")

        rows = q.order_by(InventoryUnit.id.desc()).all()

        def _empty_bucket():
            d = {k: 0 for k in VALID_ITEM_TYPES}
            d["TOTAL"] = 0
            return d

        # Build summary for ALL branches (so branch pill counts always reflect active date/item/status/search filters!)
        summary_by_branch = {
            b.id: {
                "branch_id": b.id,
                "branch_name": b.branch_name,
                "branch_short": branch_short[b.id],
                "pending": _empty_bucket(),
                "issued": _empty_bucket(),
                "total": _empty_bucket(),
            }
            for b in branches
        }

        selected_bid = int(branch_id) if (branch_id and str(branch_id).isdigit()) else None
        q_lower = (search_query or "").strip().lower()

        filtered_items = []
        for u, bcode, req_at, tech_note, req_id, req_unm, iss_unm in rows:
            if u.item_type not in VALID_ITEM_TYPES or u.branch_id not in summary_by_branch:
                continue

            event_dt = req_at or u.issued_at or u.created_at
            if event_dt and event_dt.tzinfo is None:
                event_dt = event_dt.replace(tzinfo=timezone.utc)

            if start_utc and end_utc:
                if not event_dt or event_dt < start_utc or event_dt > end_utc:
                    continue

            item_label, _, pack_noun, sub_unit = _resolve_item_display(
                u.item_type, u.custom_item_name, u.custom_unit_label
            )
            br_short = branch_short.get(u.branch_id, f"Branch #{u.branch_id}")
            scanned_by = req_unm or iss_unm or "Technician"

            if q_lower:
                hay = f"#{u.unit_code} {u.unit_code} {item_label} {br_short} {scanned_by} {u.lot_number or ''} {bcode or ''} {tech_note or ''}".lower()
                if q_lower not in hay:
                    continue

            # Tally into branch counts (across all branches for pill badges)
            bs = summary_by_branch[u.branch_id]
            if u.status == "PendingApproval":
                bs["pending"][u.item_type] += 1
                bs["pending"]["TOTAL"] += 1
            elif u.status == "Issued":
                bs["issued"][u.item_type] += 1
                bs["issued"]["TOTAL"] += 1
            bs["total"][u.item_type] += 1
            bs["total"]["TOTAL"] += 1

            # Include in itemized ledger if matches selected branch (or All Branches)
            if selected_bid is None or u.branch_id == selected_bid:
                filtered_items.append({
                    "id": u.id,
                    "unit_code": u.unit_code,
                    "item_type": u.item_type,
                    "item_label": item_label,
                    "pack_noun": pack_noun,
                    "units_per_pack": u.units_per_pack,
                    "sub_unit": sub_unit,
                    "branch_id": u.branch_id,
                    "branch_name": br_short,
                    "status": u.status,
                    "batch_code": bcode or "—",
                    "lot_number": u.lot_number or "—",
                    "scanned_by": scanned_by,
                    "scanned_at": to_local(event_dt, "%d-%b-%Y %I:%M %p") if event_dt else "—",
                    "event_ts": event_dt.timestamp() if event_dt else 0,
                    "technician_note": tech_note or "",
                })

        # Sort itemized list newest scanned first
        filtered_items.sort(key=lambda x: x["event_ts"], reverse=True)

        all_branch_rows = list(summary_by_branch.values())
        visible_branch_rows = (
            [r for r in all_branch_rows if r["branch_id"] == selected_bid]
            if selected_bid is not None
            else all_branch_rows
        )

        grand_pending = _empty_bucket()
        grand_issued = _empty_bucket()
        grand_total = _empty_bucket()
        for r in visible_branch_rows:
            for k in list(VALID_ITEM_TYPES) + ["TOTAL"]:
                grand_pending[k] += r["pending"][k]
                grand_issued[k] += r["issued"][k]
                grand_total[k] += r["total"][k]

        all_branches_total = sum(r["total"]["TOTAL"] for r in all_branch_rows)

        return {
            "selected_branch_id": selected_bid,
            "selected_branch_name": branch_short.get(selected_bid, "All Branches") if selected_bid else "All Branches",
            "branch_pills": [
                {
                    "branch_id": r["branch_id"],
                    "branch_short": r["branch_short"],
                    "total_count": r["total"]["TOTAL"],
                }
                for r in all_branch_rows
            ],
            "all_branches_total": all_branches_total,
            "branches": visible_branch_rows,
            "grand_totals": {
                "pending": grand_pending,
                "issued": grand_issued,
                "total": grand_total,
            },
            "items": filtered_items[:500],
            "total_items_count": len(filtered_items),
        }, 200
    except Exception as e:
        print("Error in get_branch_breakdown_service:", e)
        return {"error": str(e)}, 500
