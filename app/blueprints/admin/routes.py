from flask import redirect, render_template, request, jsonify, session, url_for, flash
from . import admin_bp
from app.blueprints.admin import services as admin_services
from app.decorators import login_required
from app.security_audit import log_security_event


@admin_bp.before_request
def enforce_admin_blueprint_roles():
    """Default-deny non-admin access across /admin/* except explicitly shared endpoints."""
    if request.endpoint and request.endpoint.endswith('.static'):
        return
    if request.endpoint == 'admin.api_attendance_device_push':
        return

    is_api = (
        request.path.startswith('/admin/api/')
        or '/api/' in request.path
        or request.path.endswith('/summary')
        or request.path.endswith('/list')
        or request.is_json
        or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('Accept', '')
    )

    if 'user_id' not in session:
        if is_api:
            return jsonify({"error": "authentication_required", "message": "Please sign in."}), 401
        return redirect(url_for('main.login'))

    role = session.get('user_role')
    shared_lookup_endpoints = {
        'admin.get_all_branches_list',
        'admin.get_all_roles',
        'admin.get_all_departments',
    }
    staff_endpoints = {
        'admin.view_staff_dashboard',
        'admin.staff_dashboard_summary',
    }

    if request.endpoint in shared_lookup_endpoints:
        return
    if request.endpoint in staff_endpoints and role in {'admin', 'staff'}:
        return
    if role == 'admin':
        return

    log_security_event("role_denied", {"blueprint": "admin", "endpoint": request.endpoint})
    if is_api:
        return jsonify({"error": "forbidden", "message": "Admin privileges required."}), 403
    flash('You do not have permission to access that page.', 'danger')
    return jsonify({"error": "forbidden", "message": "Admin privileges required."}), 403
# @admin_bp.route('/')
# def dashboard():
#     return render_template('admin/dashboard.html')

@admin_bp.route('/admin/branch')
@login_required
def view_branch():
    try:
        return render_template('branch.html')
    except Exception as e:
        print(f"Error in view_branch: {str(e)}")
        return redirect(url_for('main.error_page'))
    
@admin_bp.route('/admin/dashboard')
@login_required
def view_admin_dashboard():
    try:
        return render_template('admin_dashboard.html')
    except Exception as e:
        print(f"Error in dashboard: {str(e)}")
        return redirect(url_for('main.error_page'))
    
@admin_bp.route('/staff/dashboard')
@login_required
def view_staff_dashboard():
    try:
        return render_template('staff_dashboard.html')
    except Exception as e:
        print(f"Error in view_staff_dashboard: {str(e)}")
        return redirect(url_for('main.error_page'))

@admin_bp.route('/staff/dashboard/summary')
@login_required
def staff_dashboard_summary():
    branch_id = session.get('branch_id')
    data = admin_services.get_staff_dashboard_summary(branch_id)
    return jsonify(data), 200

@admin_bp.route('/switch-branch', methods=['POST'])
@login_required
def switch_branch():
    """Update the current session's branch context for Admin users."""
    data = request.get_json()
    if not data:
        return jsonify({"error": "Missing request body"}), 400
        
    new_branch_id = data.get('branch_id')
    
    if not new_branch_id:
        return jsonify({"error": "Branch ID is required"}), 400
    
    # Update the session branch_id context
    session['branch_id'] = new_branch_id
    return jsonify({"message": f"Context switched to branch {new_branch_id}"}), 200

@admin_bp.route('/create/branch', methods=['POST'])
def create_branch():
    data = request.get_json()
    data['created_by'] = session.get('user_id')
    result = admin_services.create_branch(data)
    return jsonify(result), 201

@admin_bp.route('/branch/<int:branch_id>', methods=['PUT'])
def update_branch(branch_id):
    data = request.get_json()
    data['updated_by'] = session.get('user_id')
    result = admin_services.update_branch(branch_id, data)
    return jsonify(result), 200

@admin_bp.route('/branches', methods=['GET'])
def get_all_branches():
    result = admin_services.get_all_branches()
    return jsonify(result), 200

@admin_bp.route('/branch/<int:branch_id>', methods=['GET'])
def get_branch_by_id(branch_id):
    result = admin_services.get_branch_by_id(branch_id)
    return jsonify(result), 200

@admin_bp.route('/branches/<int:branch_id>/toggle', methods=['POST'])
def toggle_branch_status(branch_id):
    data = request.get_json()  # expects {"is_active": true/false}
    result = admin_services.toggle_branch_status(branch_id, data.get('is_active'))
    return jsonify(result), 200

@admin_bp.route('/branch/list', methods=['GET'])
def get_all_branches_list():
    try:
        data = admin_services.get_all_branches_service()
        return jsonify(data), 200
    except Exception as e:
        print(f"Error fetching branches: {str(e)}")
        return jsonify({"status": "error", "message": "Something went wrong"}), 500

@admin_bp.route('/role/list', methods=['GET'])
def get_all_roles():
    try:
        data = admin_services.get_all_roles_service()
        return jsonify(data), 200
    except Exception as e:
        print(f"Error fetching roles: {str(e)}")
        return jsonify({"status": "error", "message": "Something went wrong"}), 500

@admin_bp.route('/department/list', methods=['GET'])
def get_all_departments():
    try:
        data = admin_services.get_all_department_service()
        return jsonify(data), 200
    except Exception as e:
        print(f"Error fetching departments: {str(e)}")
        return jsonify({"status": "error", "message": "Something went wrong"}), 500

@admin_bp.route("/dashboard/summary", methods=["GET"])
@login_required
def dashboard_summary():
    return jsonify(admin_services.get_dashboard_summary(session.get("branch_id"))), 200


@admin_bp.route("/api/approvals/pending-count", methods=["GET"])
@login_required
def api_global_pending_approvals_count():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    return jsonify(admin_services.get_global_pending_approvals_count()), 200


@admin_bp.route("/api/staff-shifts", methods=["GET"])
@login_required
def api_admin_staff_shifts():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    date_str = request.args.get("date")
    scope = request.args.get("scope", "branch")
    data = admin_services.get_staff_shifts_log_service(
        date_str=date_str,
        branch_id=session.get("branch_id"),
        scope=scope,
    )
    return jsonify(data), 200


@admin_bp.route("/api/tech-stats", methods=["GET"])
@login_required
def api_admin_tech_stats():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = admin_services.get_tech_queue_stats_service(
        date_str=request.args.get("date"),
        branch_id=session.get("branch_id"),
        scope=request.args.get("scope", "branch"),
    )
    return jsonify(data), 200


# =========================================================
# ADMIN SPOTLIGHT — DAY IN FOCUS (Admin Only)
# =========================================================
@admin_bp.route('/spotlight')
@login_required
def view_spotlight():
    if session.get("user_role") != "admin":
        return redirect(url_for("admin.view_staff_dashboard"))
    return render_template('spotlight.html')


@admin_bp.route('/api/spotlight/day', methods=['GET'])
@login_required
def api_spotlight_day():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin.spotlight_services import get_spotlight_day_data
    date_str = request.args.get("date")
    branch_id = request.args.get("branch_id", "all")
    try:
        data = get_spotlight_day_data(date_str=date_str, branch_id=branch_id)
        return jsonify(data), 200
    except Exception as e:
        print(f"Error in api_spotlight_day: {str(e)}")
        return jsonify({"error": str(e)}), 500


# =========================================================
# ADMIN APPROVALS & INTER-BRANCH SETTLEMENTS (Admin Only)
# =========================================================
@admin_bp.route('/approvals')
@login_required
def view_approvals():
    if session.get("user_role") != "admin":
        return redirect(url_for("admin.view_staff_dashboard"))
    from app.models.branch import Branch
    branches = Branch.query.order_by(Branch.id.asc()).all()
    return render_template('approvals.html', branches=branches)

@admin_bp.route('/api/approvals/settlements', methods=['GET'])
@login_required
def api_get_settlements():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    status_filter = request.args.get('status', 'Pending')
    entry_type = request.args.get('entry_type', 'all')
    branch_id = request.args.get('branch_id')
    from_date = request.args.get('from_date')
    to_date = request.args.get('to_date')
    search_query = request.args.get('q')
    res, code = admin_services.get_inter_branch_settlements(
        status_filter=status_filter,
        entry_type=entry_type,
        branch_id=branch_id,
        from_date=from_date,
        to_date=to_date,
        search_query=search_query
    )
    return jsonify(res), code

@admin_bp.route('/api/approvals/settlements/<int:settlement_id>/settle', methods=['POST'])
@login_required
def api_settle_entry(settlement_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.settle_inter_branch_entry(
        settlement_id=settlement_id,
        admin_user_id=session.get("user_id"),
        settlement_method=data.get("settlement_method", "Head Office Adjustment"),
        settlement_note=data.get("settlement_note", "")
    )
    return jsonify(res), code

@admin_bp.route('/api/approvals/settlements/settle-pair', methods=['POST'])
@login_required
def api_settle_pair():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    from_b = data.get("from_branch_id")
    to_b = data.get("to_branch_id")
    if not from_b or not to_b:
        return jsonify({"error": "from_branch_id and to_branch_id are required"}), 400
    res, code = admin_services.settle_inter_branch_pair(
        from_branch_id=int(from_b),
        to_branch_id=int(to_b),
        admin_user_id=session.get("user_id"),
        settlement_method=data.get("settlement_method", "Head Office Adjustment"),
        settlement_note=data.get("settlement_note", ""),
        entry_type=data.get("entry_type", "all")
    )
    return jsonify(res), code

@admin_bp.route('/api/approvals/settlements/<int:settlement_id>/reopen', methods=['POST'])
@login_required
def api_reopen_entry(settlement_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    res, code = admin_services.reopen_inter_branch_entry(
        settlement_id=settlement_id,
        admin_user_id=session.get("user_id")
    )
    return jsonify(res), code

@admin_bp.route('/api/approvals/refunds', methods=['GET'])
@login_required
def api_get_refund_approvals():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    branch_id = request.args.get('branch_id')
    from_date = request.args.get('from_date')
    to_date = request.args.get('to_date')
    search_query = request.args.get('q')
    res, code = admin_services.get_admin_refund_approvals(
        branch_id=branch_id,
        from_date=from_date,
        to_date=to_date,
        search_query=search_query
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/refund-requests', methods=['GET'])
@login_required
def api_get_refund_requests():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    status_filter = request.args.get('status', 'Pending')
    branch_id = request.args.get('branch_id')
    search_query = request.args.get('q')
    res, code = admin_services.get_refund_approval_requests(
        status_filter=status_filter,
        branch_id=branch_id,
        search_query=search_query
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/refund-requests/<int:request_id>/approve', methods=['POST'])
@login_required
def api_approve_refund_request(request_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.approve_refund_request(
        request_id=request_id,
        admin_user_id=session.get("user_id"),
        admin_note=data.get("admin_note", "")
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/refund-requests/<int:request_id>/reject', methods=['POST'])
@login_required
def api_reject_refund_request(request_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.reject_refund_request(
        request_id=request_id,
        admin_user_id=session.get("user_id"),
        admin_note=data.get("admin_note", "")
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/doctor-messages', methods=['GET'])
@login_required
def api_get_doctor_messages():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    status_filter = request.args.get('status', 'Pending')
    branch_id = request.args.get('branch_id')
    search_query = request.args.get('q')
    date_filter = request.args.get('date_filter', 'all')
    res, code = admin_services.get_doctor_message_approvals(
        status_filter=status_filter,
        branch_id=branch_id,
        search_query=search_query,
        date_filter=date_filter,
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/doctor-messages/template', methods=['GET'])
@login_required
def api_get_doctor_message_template():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.utils.whatsapp import get_whatsapp_template_settings
    return jsonify(get_whatsapp_template_settings()), 200


@admin_bp.route('/api/approvals/doctor-messages/template', methods=['POST'])
@login_required
def api_save_doctor_message_template():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.update_doctor_whatsapp_template(
        template_body=data.get("template_body", ""),
        include_case_info=bool(data.get("include_case_info", False)),
        admin_user_id=session.get("user_id"),
        apply_to_pending=bool(data.get("apply_to_pending", True)),
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/doctor-messages/<int:msg_id>/approve', methods=['POST'])
@login_required
def api_approve_doctor_message(msg_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.approve_doctor_message(
        msg_id=msg_id,
        admin_user_id=session.get("user_id"),
        custom_message=data.get("message_text")
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/doctor-messages/<int:msg_id>/reject', methods=['POST'])
@login_required
def api_reject_doctor_message(msg_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.reject_doctor_message(
        msg_id=msg_id,
        admin_user_id=session.get("user_id"),
        note=data.get("note", "")
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/doctor-messages/bulk', methods=['POST'])
@login_required
def api_bulk_doctor_messages():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.bulk_doctor_messages_action(
        msg_ids=data.get("ids") or [],
        action=data.get("action", ""),
        admin_user_id=session.get("user_id"),
        note=data.get("note", "")
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/discount-reviews', methods=['GET'])
@login_required
def api_get_discount_reviews():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    status_filter = request.args.get('status', 'Pending')
    branch_id = request.args.get('branch_id')
    search_query = request.args.get('q')
    res, code = admin_services.get_discount_review_requests(
        status_filter=status_filter,
        branch_id=branch_id,
        search_query=search_query
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/discount-reviews/<int:review_id>/resolve', methods=['POST'])
@login_required
def api_resolve_discount_review(review_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json() or {}
    res, code = admin_services.resolve_discount_review_request(
        review_id=review_id,
        admin_user_id=session.get("user_id"),
        new_status=data.get("status", "Reviewed"),
        admin_note=data.get("admin_note", "")
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/overtime', methods=['GET'])
@login_required
def api_get_overtime_approvals():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.get_overtime_review_requests(
        status_filter=request.args.get("status", "PENDING"),
        branch_id=request.args.get("branch_id"),
        search_query=request.args.get("q"),
    )
    return jsonify(res), code


@admin_bp.route('/api/approvals/overtime/<int:ot_id>/review', methods=['POST'])
@login_required
def api_review_overtime_entry(ot_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    data = request.get_json() or {}
    res, code = payroll_services.review_overtime_entry(
        ot_id=ot_id,
        data=data,
        admin_user_id=session.get("user_id"),
    )
    return jsonify(res), code


# =============================================================
# FINANCIALS — STRICTLY ADMIN ONLY
# =============================================================
@admin_bp.route('/financials')
@login_required
def view_financials():
    if session.get("user_role") != "admin":
        return redirect(url_for('main.error_page'))
    from app.models.branch import Branch
    branches = Branch.query.filter_by(is_active=True).order_by(Branch.id.asc()).all()
    return render_template('financials.html', branches=branches)


@admin_bp.route('/api/financials/overview', methods=['GET'])
@login_required
def api_financials_overview():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    month_str = request.args.get('month')
    branch_id = request.args.get('branch_id')
    res, code = financials_services.get_monthly_financials_overview(
        month_str=month_str,
        branch_id=branch_id
    )
    return jsonify(res), code


@admin_bp.route('/api/financials/online-payments', methods=['GET'])
@login_required
def api_financials_online_payments():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    month_str = request.args.get('month')
    branch_id = request.args.get('branch_id')
    lab_date_str = request.args.get('lab_date')
    res, code = financials_services.get_online_payment_transactions(
        month_str=month_str,
        branch_id=branch_id,
        lab_date_str=lab_date_str
    )
    return jsonify(res), code


@admin_bp.route('/api/financials/accounting-ledger', methods=['GET'])
@login_required
def api_financials_accounting_ledger():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    res, code = financials_services.get_financial_accounting_ledger(
        month_str=request.args.get('month'),
        branch_id=request.args.get('branch_id'),
        account_mode=request.args.get('account_mode', 'ALL'),
        granularity=request.args.get('granularity', 'DAILY'),
        from_date_str=request.args.get('from_date'),
        to_date_str=request.args.get('to_date'),
        opening_mode=request.args.get('opening_mode', 'CARRY_FORWARD'),
    )
    return jsonify(res), code


@admin_bp.route('/api/financials/total-accounting-report', methods=['GET'])
@login_required
def api_financials_total_accounting_report():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    res, code = financials_services.get_total_accounting_report(
        month_str=request.args.get('month'),
        branch_id=request.args.get('branch_id'),
        from_date_str=request.args.get('from_date'),
        to_date_str=request.args.get('to_date'),
        granularity=request.args.get('granularity', 'DAILY'),
        opening_mode=request.args.get('opening_mode', 'CARRY_FORWARD'),
    )
    return jsonify(res), code


@admin_bp.route('/api/financials/reconcile', methods=['PUT', 'POST'])
@login_required
def api_financials_reconcile():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    data = request.get_json() or {}
    res, code = financials_services.upsert_daily_reconciliation(
        branch_id=data.get("branch_id"),
        lab_date_str=data.get("lab_date"),
        user_id=session.get("user_id"),
        data=data
    )
    return jsonify(res), code


@admin_bp.route('/api/financials/entries', methods=['POST'])
@login_required
def api_financials_create_entry():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    data = request.get_json() or {}
    res, code = financials_services.create_admin_financial_entry(data, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/financials/entries/<int:entry_id>', methods=['PUT'])
@login_required
def api_financials_update_entry(entry_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    data = request.get_json() or {}
    res, code = financials_services.update_admin_financial_entry(entry_id, data, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/financials/entries/<int:entry_id>', methods=['DELETE'])
@login_required
def api_financials_delete_entry(entry_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import financials_services
    res, code = financials_services.delete_admin_financial_entry(entry_id, session.get("user_id"))
    return jsonify(res), code


# =============================================================
# EMPLOYEES & PAYROLL — STRICTLY ADMIN ONLY
# =============================================================
@admin_bp.route('/payroll')
@login_required
def view_payroll():
    if session.get("user_role") != "admin":
        return redirect(url_for('main.error_page'))
    from app.models.branch import Branch
    branches = Branch.query.filter_by(is_active=True).order_by(Branch.id.asc()).all()
    return render_template('payroll.html', branches=branches)


@admin_bp.route('/payroll/dispatch-sheet')
@login_required
def view_payroll_dispatch_sheet():
    if session.get("user_role") != "admin":
        return redirect(url_for('main.error_page'))
    from app.blueprints.admin import payroll_services
    from app.utils.timezone import to_local
    from datetime import datetime, timezone
    branch_id = request.args.get('branch_id')
    issuance_id = request.args.get('issuance_id')
    data, code = payroll_services.get_dispatch_sheet_data(branch_id=branch_id, issuance_id=issuance_id)
    if code != 200:
        return redirect(url_for('admin.view_payroll'))
    return render_template(
        'payroll_dispatch_sheet.html',
        payroll=data,
        generated_at=to_local(datetime.now(timezone.utc), "%d-%b-%Y %I:%M:%S %p"),
        admin_name=session.get("user_name") or "Admin",
    )


@admin_bp.route('/api/payroll/overview', methods=['GET'])
@login_required
def api_payroll_overview():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.get_payroll_overview(
        branch_id=request.args.get('branch_id'),
        include_inactive=(request.args.get('include_inactive', 'false').lower() == 'true'),
    )
    return jsonify(res), code


@admin_bp.route('/api/payroll/employees', methods=['POST'])
@login_required
def api_payroll_create_employee():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.create_employee(request.get_json() or {}, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/employees/<int:emp_id>', methods=['PUT'])
@login_required
def api_payroll_update_employee(emp_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.update_employee(emp_id, request.get_json() or {}, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/increments', methods=['POST'])
@login_required
def api_payroll_apply_increment():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.apply_salary_increment(request.get_json() or {}, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/issue', methods=['POST'])
@login_required
def api_payroll_issue():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.issue_monthly_payroll(request.get_json() or {}, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/issuances/<int:issuance_id>/reverse', methods=['POST'])
@login_required
def api_payroll_reverse_issuance(issuance_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.reverse_payroll_issuance(issuance_id, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/overtime', methods=['POST'])
@login_required
def api_payroll_log_overtime():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.log_employee_overtime(request.get_json() or {}, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/overtime/<int:ot_id>', methods=['DELETE'])
@login_required
def api_payroll_delete_overtime(ot_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import payroll_services
    res, code = payroll_services.delete_employee_overtime(ot_id, session.get("user_id"))
    return jsonify(res), code


# =============================================================
# SYSTEM RESET / DANGER ZONE — STRICTLY ADMIN ONLY + PASSWORD
# =============================================================
@admin_bp.route('/api/system-reset/branch', methods=['POST'])
@login_required
def api_system_reset_branch():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized: Admin only."}), 403
    from app.blueprints.admin import system_reset_services
    data = request.get_json(silent=True) or {}
    res, code = system_reset_services.reset_branch_data_service(
        admin_user_id=session.get("user_id"),
        password=data.get("password") or "",
        branch_id=data.get("branch_id"),
    )
    return jsonify(res), code


@admin_bp.route('/api/system-reset/portal', methods=['POST'])
@login_required
def api_system_reset_portal():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized: Admin only."}), 403
    from app.blueprints.admin import system_reset_services
    data = request.get_json(silent=True) or {}
    res, code = system_reset_services.reset_entire_portal_service(
        admin_user_id=session.get("user_id"),
        password=data.get("password") or "",
        session_branch_id=session.get("branch_id"),
    )
    if code == 200 and res.get("keep_branch_id"):
        session["branch_id"] = res["keep_branch_id"]
    return jsonify(res), code


@admin_bp.route('/api/global-search', methods=['GET'])
@login_required
def api_admin_global_search():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Admin access required."}), 403
    from app.blueprints.admin.global_search_service import admin_global_search
    q = request.args.get("q", "")
    return jsonify(admin_global_search(q)), 200


# =============================================================
# BIOMETRIC ATTENDANCE MACHINE (PAYROLL MODULE)
# =============================================================
@admin_bp.route('/api/payroll/attendance/overview', methods=['GET'])
@login_required
def api_payroll_attendance_overview():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import attendance_services
    res, code = attendance_services.get_attendance_overview(
        branch_id=request.args.get("branch_id"),
        date_str=request.args.get("date"),
    )
    return jsonify(res), code


@admin_bp.route('/api/payroll/attendance/devices', methods=['POST'])
@login_required
def api_payroll_attendance_create_device():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import attendance_services
    res, code = attendance_services.create_biometric_device(request.get_json() or {}, session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/payroll/attendance/devices/<int:device_id>/toggle', methods=['POST'])
@login_required
def api_payroll_attendance_toggle_device(device_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import attendance_services
    res, code = attendance_services.toggle_biometric_device(device_id)
    return jsonify(res), code


@admin_bp.route('/api/payroll/attendance/devices/<int:device_id>', methods=['DELETE'])
@login_required
def api_payroll_attendance_delete_device(device_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import attendance_services
    res, code = attendance_services.delete_biometric_device(device_id)
    return jsonify(res), code


@admin_bp.route('/api/payroll/attendance/employees/<int:emp_id>/biometric-id', methods=['PUT'])
@login_required
def api_payroll_attendance_set_bio_id(emp_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import attendance_services
    data = request.get_json() or {}
    res, code = attendance_services.update_employee_biometric_id(
        emp_id, data.get("biometric_user_id"), session.get("user_id")
    )
    return jsonify(res), code


@admin_bp.route('/api/payroll/attendance/punches', methods=['POST'])
@login_required
def api_payroll_attendance_record_punch():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.blueprints.admin import attendance_services
    res, code = attendance_services.record_punch(request.get_json() or {}, user_id=session.get("user_id"))
    return jsonify(res), code


@admin_bp.route('/api/attendance/device-push', methods=['POST'])
def api_attendance_device_push():
    """Machine-to-portal webhook authenticated via X-Device-Key header (for ZKTeco/Hikvision bridges)."""
    from app.blueprints.admin import attendance_services
    api_key = request.headers.get("X-Device-Key") or ""
    res, code = attendance_services.ingest_device_webhook(api_key, request.get_json(silent=True) or {})
    return jsonify(res), code


@admin_bp.route('/manuals')
@login_required
def view_role_manuals():
    if session.get("user_role") != "admin":
        return redirect(url_for('main.error_page'))
    return render_template('role_manuals.html')


@admin_bp.route('/emails')
@login_required
def view_notification_flows():
    if session.get("user_role") != "admin":
        return redirect(url_for('main.error_page'))
    return redirect(url_for('admin.view_approvals') + '#tab-emails-whatsapp')


@admin_bp.route('/api/sticker-settings', methods=['GET'])
@login_required
def api_get_sticker_settings():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.utils.sticker_settings import get_sticker_size_settings
    return jsonify(get_sticker_size_settings()), 200


@admin_bp.route('/api/sticker-settings', methods=['POST'])
@login_required
def api_save_sticker_settings():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    data = request.get_json(silent=True) or {}
    patient_size = data.get("patient_sticker_size")
    day_closing_size = data.get("day_closing_sticker_size")
    from app.utils.sticker_settings import save_sticker_size_settings
    try:
        updated = save_sticker_size_settings(
            patient_size=patient_size,
            day_closing_size=day_closing_size,
            user_id=session.get("user_id"),
        )
        return jsonify({"success": True, **updated}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@admin_bp.route('/api/notification-flows', methods=['GET'])
@login_required
def api_get_notification_flows():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.utils.notification_flows import get_all_flows_status
    return jsonify(get_all_flows_status()), 200


@admin_bp.route('/api/notification-flows/<flow_key>/toggle', methods=['POST'])
@login_required
def api_toggle_notification_flow(flow_key):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    from app.utils.notification_flows import set_flow_enabled
    data = request.get_json(silent=True) or {}
    if "is_enabled" not in data:
        return jsonify({"error": "Missing 'is_enabled' boolean in request body."}), 400
    res, code = set_flow_enabled(
        flow_key=flow_key,
        enabled=bool(data.get("is_enabled")),
        user_id=session.get("user_id"),
        user_name=session.get("user_name"),
    )
    return jsonify(res), code


@admin_bp.route('/api/users/<int:user_id>/force-logout', methods=['POST'])
@login_required
def api_force_logout_user(user_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    if int(user_id) == int(session.get("user_id")):
        return jsonify({"error": "You cannot force-logout your own active Admin session."}), 400

    from app.models.user import User
    from app.utils.force_logout import force_logout_user

    target = User.query.get(user_id)
    if not target:
        return jsonify({"error": "User not found."}), 404

    data = request.get_json(silent=True) or {}
    res = force_logout_user(
        target_user_id=user_id,
        admin_user_id=session.get("user_id"),
        lock_minutes=10,
        reason=data.get("reason"),
    )
    res["message"] = f"{target.name} was force-logged out and blocked from logging in for 10 minutes."
    return jsonify(res), 200
