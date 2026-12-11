from flask import render_template, request, jsonify, session, redirect, url_for
from app.decorators import login_required
from app.models.branch import Branch
from app.models.inventory import INVENTORY_ITEM_META
from . import inventory_bp
from . import services as inv_services


def _is_admin():
    return session.get("user_role") == "admin"


def _can_scan():
    return session.get("user_role") in ("techician", "admin")


# =========================================================
# ADMIN INVENTORY MANAGEMENT PAGE & APIS
# =========================================================

@inventory_bp.route("/admin", methods=["GET"])
@login_required
def view_admin_inventory():
    if not _is_admin():
        return redirect(url_for("inventory.view_technician_scan"))
    branches = Branch.query.order_by(Branch.id.asc()).all()
    return render_template("inventory_admin.html", branches=branches, item_meta=INVENTORY_ITEM_META)


@inventory_bp.route("/api/overview", methods=["GET"])
@login_required
def api_inventory_overview():
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    data, status = inv_services.get_inventory_overview_service(
        branch_id=request.args.get("branch_id"),
        item_type=request.args.get("item_type"),
        status_filter=request.args.get("status"),
        search_query=request.args.get("search"),
    )
    return jsonify(data), status


@inventory_bp.route("/api/batches", methods=["POST"])
@login_required
def api_create_batch():
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    body = request.get_json(silent=True) or {}
    data, status = inv_services.create_inventory_batch_service(
        item_type=body.get("item_type"),
        quantity=body.get("quantity"),
        admin_user_id=session.get("user_id"),
        units_per_pack=body.get("units_per_pack"),
        lot_number=body.get("lot_number"),
        supplier_name=body.get("supplier_name"),
        expiry_date_str=body.get("expiry_date"),
        unit_cost=body.get("unit_cost"),
        notes=body.get("notes"),
        custom_item_name=body.get("custom_item_name"),
        custom_unit_label=body.get("custom_unit_label"),
        sticker_size=body.get("sticker_size"),
    )
    return jsonify(data), status


@inventory_bp.route("/api/batches/<int:batch_id>", methods=["DELETE"])
@login_required
def api_delete_batch(batch_id):
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    data, status = inv_services.delete_inventory_batch_service(batch_id, session.get("user_id"))
    return jsonify(data), status


@inventory_bp.route("/api/units/<int:unit_id>", methods=["DELETE"])
@login_required
def api_delete_unit(unit_id):
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    data, status = inv_services.delete_inventory_unit_service(unit_id, session.get("user_id"))
    return jsonify(data), status


@inventory_bp.route("/api/units/bulk-delete", methods=["POST"])
@login_required
def api_bulk_delete_units():
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    body = request.get_json(silent=True) or {}
    data, status = inv_services.bulk_delete_inventory_units_service(
        unit_ids=body.get("unit_ids"),
        unit_codes=body.get("unit_codes"),
        admin_user_id=session.get("user_id"),
    )
    return jsonify(data), status


@inventory_bp.route("/api/branch-breakdown", methods=["GET"])
@login_required
def api_branch_breakdown():
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    data, status = inv_services.get_branch_breakdown_service(
        branch_id=request.args.get("branch_id"),
        item_type=request.args.get("item_type"),
        status_filter=request.args.get("status"),
        from_date=request.args.get("from_date"),
        to_date=request.args.get("to_date"),
        search_query=request.args.get("search"),
    )
    return jsonify(data), status


@inventory_bp.route("/stickers", methods=["GET"])
@login_required
def view_inventory_stickers():
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    data, status = inv_services.get_units_for_stickers_service(
        batch_id=request.args.get("batch_id"),
        bundle_id=request.args.get("bundle_id"),
        unit_codes_csv=request.args.get("codes"),
    )
    if status != 200:
        return render_template("error.html", message=data.get("error", "Unable to load stickers")), status
    req_mode = (request.args.get("mode") or "").strip().lower()
    if req_mode in ("a4", "mini", "thermal", "thermal_mini"):
        mode = req_mode
    else:
        mode = data.get("default_mode", "a4")
    return render_template(
        "inventory_stickers.html",
        title=data["title"],
        stickers=data["stickers"],
        initial_mode=mode,
    )


# =========================================================
# TECHNICIAN SCAN & TAKE INVENTORY PAGE & APIS
# =========================================================

@inventory_bp.route("/scan", methods=["GET"])
@login_required
def view_technician_scan():
    if not _can_scan():
        return redirect(url_for("admin.view_staff_dashboard"))
    branch = Branch.query.get(session.get("branch_id")) if session.get("branch_id") else None
    return render_template(
        "inventory_scan.html",
        branch_name=branch.branch_name if branch else "Assigned Branch",
        item_meta=INVENTORY_ITEM_META,
    )


@inventory_bp.route("/api/scan/summary", methods=["GET"])
@login_required
def api_technician_scan_summary():
    if not _can_scan():
        return jsonify({"error": "Technician or Admin access required."}), 403
    data, status = inv_services.get_technician_scan_summary_service(
        user_id=session.get("user_id"),
        branch_id=session.get("branch_id"),
    )
    return jsonify(data), status


@inventory_bp.route("/api/scan/lookup", methods=["GET"])
@login_required
def api_scan_lookup():
    if not _can_scan():
        return jsonify({"error": "Technician or Admin access required."}), 403
    code = request.args.get("code", "")
    data, status = inv_services.lookup_unit_for_scan_service(
        raw_code=code,
        user_role=session.get("user_role", ""),
        branch_id=session.get("branch_id"),
    )
    return jsonify(data), status


@inventory_bp.route("/api/scan/submit", methods=["POST"])
@login_required
def api_scan_submit():
    if not _can_scan():
        return jsonify({"error": "Technician or Admin access required."}), 403
    body = request.get_json(silent=True) or {}
    data, status = inv_services.submit_inventory_out_request_service(
        raw_code=body.get("code"),
        user_id=session.get("user_id"),
        user_role=session.get("user_role", ""),
        branch_id=session.get("branch_id"),
        technician_note=body.get("note"),
    )
    return jsonify(data), status


# =========================================================
# ADMIN INVENTORY-OUT APPROVAL APIS (used by /admin/approvals)
# =========================================================

@inventory_bp.route("/api/out-requests", methods=["GET"])
@login_required
def api_get_out_requests():
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    data, status = inv_services.get_inventory_out_requests_service(
        status_filter=request.args.get("status", "Pending"),
        branch_id=request.args.get("branch_id"),
        item_type=request.args.get("item_type"),
        search_query=request.args.get("search"),
    )
    return jsonify(data), status


@inventory_bp.route("/api/out-requests/<int:request_id>/approve", methods=["POST"])
@login_required
def api_approve_out_request(request_id):
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    body = request.get_json(silent=True) or {}
    data, status = inv_services.approve_inventory_out_request_service(
        request_id=request_id,
        admin_user_id=session.get("user_id"),
        admin_note=body.get("admin_note", ""),
    )
    return jsonify(data), status


@inventory_bp.route("/api/out-requests/<int:request_id>/reject", methods=["POST"])
@login_required
def api_reject_out_request(request_id):
    if not _is_admin():
        return jsonify({"error": "Admin access required."}), 403
    body = request.get_json(silent=True) or {}
    data, status = inv_services.reject_inventory_out_request_service(
        request_id=request_id,
        admin_user_id=session.get("user_id"),
        admin_note=body.get("admin_note", ""),
    )
    return jsonify(data), status
