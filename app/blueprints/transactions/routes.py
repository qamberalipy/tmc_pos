from flask import redirect, render_template,request,jsonify,session, url_for
from . import transaction_bp
from app.blueprints.transactions import services as transactions_services
from app.decorators import login_required, require_authenticated_blueprint

transaction_bp.before_request(require_authenticated_blueprint)
from app.models.branch import Branch
from app.models.expense_head import Expense_head


@transaction_bp.route('/view_expenses')
@login_required
def view_expenses():
    branches = Branch.query.order_by(Branch.id.asc()).all()
    return render_template('view_expenses.html', branches=branches)

@transaction_bp.route("/expenses/view_referral_share")
@login_required
def view_referral_share():
    return render_template("referral_shares.html")

@transaction_bp.route("/expenses", methods=["POST"])
@login_required
def create_expense():
    data = request.get_json() or {}

    # Pull from session when available (model uses strings)
    uid = session.get("user_id")
    bid = session.get("branch_id")
    if uid is not None:
        data["created_by"] = str(uid)
    if bid is not None:
        data["Branch_id"] = str(bid)
    data["actor_role"] = session.get("user_role")

    result, status = transactions_services.create_expense(data)
    return jsonify(result), status


@transaction_bp.route("/expenses", methods=["GET"])
@login_required
def fetch_expenses():
    role = (session.get("user_role") or session.get("role") or "").lower()
    branch_id = None if (role == "admin" and request.args.get("all_branches") == "1") else session.get("branch_id")
    branch_id_str = None if branch_id is None else str(branch_id)

    # --- NEW: Get Params ---
    from_date = request.args.get('from_date')
    to_date = request.args.get('to_date')
    expense_head_id = request.args.get('expense_head_id')

    # Pass them to service
    result, status = transactions_services.get_all_expenses(branch_id_str, from_date, to_date, expense_head_id=expense_head_id)
    return jsonify(result), status


@transaction_bp.route("/expenses/<int:expense_id>", methods=["GET"])
@login_required
def get_expense_by_id(expense_id):
    result, status = transactions_services.get_expense_by_id(expense_id)
    return jsonify(result), status


@transaction_bp.route("/expenses/<int:expense_id>", methods=["PUT"])
@login_required
def update_expense(expense_id):
    data = request.get_json() or {}
    uid = session.get("user_id")
    if uid is not None:
        data["updated_by"] = str(uid)
    data["actor_role"] = session.get("user_role")

    result, status = transactions_services.update_expense(expense_id, data)
    return jsonify(result), status


@transaction_bp.route("/expenses/<int:expense_id>/deleted", methods=["PATCH"])
@login_required
def toggle_expense_deleted(expense_id):
    data = request.get_json() or {}
    if "is_deleted" not in data:
        return jsonify({"error": "is_deleted is required"}), 400
    result, status = transactions_services.toggle_expense_deleted(
        expense_id,
        data.get("is_deleted"),
        actor_id=session.get("user_id"),
        actor_role=session.get("user_role"),
        reason=data.get("reason"),
    )
    return jsonify(result), status


@transaction_bp.route("/expenses/<int:expense_id>/photo", methods=["POST"])
@login_required
def upload_expense_photo(expense_id):
    file_storage = request.files.get("photo")
    result, status = transactions_services.attach_expense_photo_service(
        expense_id=expense_id,
        file_storage=file_storage,
        actor_id=session.get("user_id"),
        actor_role=session.get("user_role"),
        user_branch_id=session.get("branch_id"),
    )
    return jsonify(result), status


@transaction_bp.route("/expenses/<int:expense_id>/photo", methods=["DELETE"])
@login_required
def delete_expense_photo(expense_id):
    result, status = transactions_services.remove_expense_photo_service(
        expense_id=expense_id,
        actor_id=session.get("user_id"),
        actor_role=session.get("user_role"),
        user_branch_id=session.get("branch_id"),
    )
    return jsonify(result), status


@transaction_bp.route("/api/expense-history", methods=["GET"])
@login_required
def api_expense_history():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Admin access required."}), 403
    result, status = transactions_services.get_expense_audit_history_service(
        branch_id=request.args.get("branch_id"),
        action_filter=request.args.get("action", "all"),
        from_date=request.args.get("from_date"),
        to_date=request.args.get("to_date"),
        search_query=request.args.get("search"),
    )
    return jsonify(result), status


@transaction_bp.route('/monthly-expense-log', methods=['GET'])
@login_required
def view_monthly_expense_log():
    is_admin = (session.get("user_role") == "admin")
    branches = Branch.query.order_by(Branch.id.asc()).all() if is_admin else []
    expense_heads = (
        Expense_head.query
        .filter(Expense_head.is_active == True)
        .order_by(Expense_head.name.asc())
        .all()
    )
    return render_template(
        'monthly_expense_log.html',
        is_admin=is_admin,
        branches=branches,
        expense_heads=expense_heads,
        current_branch_id=session.get("branch_id"),
    )


@transaction_bp.route('/monthly-expense-log/data', methods=['GET'])
@login_required
def api_monthly_expense_log():
    is_admin = (session.get("user_role") == "admin")
    month = (request.args.get('month') or '').strip()
    expense_head_raw = (request.args.get('expense_head_id') or '').strip()

    expense_head_id = None
    if expense_head_raw and expense_head_raw.lower() != 'all':
        try:
            expense_head_id = int(expense_head_raw)
        except ValueError:
            return jsonify({"error": "Invalid expense_head_id parameter"}), 400

    if is_admin:
        branch_raw = (request.args.get('branch_id') or '').strip()
        if not branch_raw or branch_raw.lower() == 'all':
            branch_id = None
        else:
            try:
                branch_id = int(branch_raw)
            except ValueError:
                return jsonify({"error": "Invalid branch_id parameter"}), 400
    else:
        branch_id = session.get('branch_id')

    if expense_head_id is None and not month:
        return jsonify({"error": "month parameter is required (YYYY-MM)"}), 400

    data = transactions_services.get_monthly_expense_log(
        branch_id,
        month_str=month or None,
        expense_head_id=expense_head_id,
    )
    return jsonify(data), 200


@transaction_bp.route('/api/branch-employees', methods=['GET'])
@login_required
def api_get_branch_employees():
    branch_id = session.get('branch_id')
    user_role = session.get('user_role')
    res, status = transactions_services.get_branch_active_employees_for_advance(branch_id, user_role=user_role)
    return jsonify(res), status


@transaction_bp.route('/api/overtime-request', methods=['POST'])
@login_required
def api_submit_month_end_overtime_request():
    data = request.get_json() or {}
    data["branch_id"] = session.get("branch_id")
    data["created_by"] = session.get("user_id")
    data["actor_role"] = session.get("user_role")
    res, status = transactions_services.create_month_end_overtime_request(data)
    return jsonify(res), status

