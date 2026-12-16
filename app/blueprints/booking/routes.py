from flask import redirect, render_template,request,jsonify,session, url_for
from . import booking_bp
from app.blueprints.booking import services as booking_services
from app.decorators import login_required
from app.extensions import db
from datetime import datetime, timedelta,timezone

@booking_bp.route('/view/test-booking')
@login_required
def view_test_booking():
    try:
        return render_template('test_booking.html')
    except Exception as e:
        print(f"Error in view_test_booking: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route('/view/view-booking')
@login_required
def view_view_booking():
    try:
        return render_template('view_booking.html')
    except Exception as e:
        print(f"Error in view_view_booking: {str(e)}")
        return redirect(url_for('main.error_page'))
@booking_bp.route('/view/films-audit')
@login_required
def view_films_usage():
    try:
        return render_template('films_usage.html')
    except Exception as e:
        print(f"Error in view_films_usage: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route('/view/films-inventory-audit')
@login_required
def view_films_inventory_audit():
    try:
        return render_template('films_inventory.html')
    except Exception as e:
        print(f"Error in view_films_inventory_audit: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route('/view/film-usage-log')
@login_required
def view_film_usage_log():
    try:
        return render_template('film_usage_log.html')
    except Exception as e:
        print(f"Error in view_film_usage_log: {str(e)}")
        return redirect(url_for('main.error_page'))
@booking_bp.route('/view/booking-result')
@login_required
def view_booking_result():
    try:
        return render_template('view_booking_result.html')
    except Exception as e:
        print(f"Error in view_booking_result: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route("/receipts")
@login_required
def views_receipt():

    return render_template('receipt.html')
    
@booking_bp.route('/transfer/<int:booking_id>')
@login_required
def transfer_booking_page(booking_id):
    try:
        # We pass the booking_id to the template so JS can use it to fetch data
        return render_template('transfer_booking.html', booking_id=booking_id)
    except Exception as e:
        print(f"Error in transfer_booking_page: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route('/create/', methods=['POST'])
def create_booking():
    data = request.get_json()
    data['create_by'] = session.get('user_id')
    data['branch_id'] = session.get('branch_id')
    data['creator_role'] = session.get('user_role')
    try:
        result = booking_services.create_test_booking(data)
        if isinstance(result, tuple):
            body, status = result
            return jsonify(body), status
        return jsonify(result), 201
    
    except Exception as e:
        print(f"Error in create_booking: {str(e)}")
        return jsonify({"error": "Failed to create booking"}), 400
    
@booking_bp.route("/receipt/<int:booking_id>")
@login_required
def view_receipt(booking_id):
    try:
        data, status = booking_services.get_booking_details(booking_id)

        if status != 200:
            # handle gracefully
            return render_template("error.html", message=data.get("error", "Unknown error")), status
        print("Receipt Data:", data)
        return render_template("receipt.html", booking=data)

    except Exception as e:
        print(f"Error in view_receipt: {str(e)}")
        return redirect(url_for("main.error_page"))

@booking_bp.route('/print-sticker/<int:booking_id>')
@login_required
def print_sticker(booking_id):
    try:
        booking, status = booking_services.get_booking_details(booking_id)
        if status != 200:
            return render_template("error.html", message=booking.get("error", "Booking not found")), status
        return render_template('sticker.html', booking=booking)
    except Exception as e:
        print(f"Error in print_sticker: {str(e)}")
        return redirect(url_for("main.error_page"))

@booking_bp.route("/test-booking", methods=["GET"])
@login_required
def get_all_test_bookings():
    role = (session.get("user_role") or session.get("role") or "").lower()
    branch_id = session.get("branch_id")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    booking_types = request.args.get("types") or request.args.get("booking_types")
    if role != 'admin':
        # Calculate date 40 days ago
        limit_date_obj = datetime.now(timezone.utc) - timedelta(days=40)
        limit_date_str = limit_date_obj.strftime('%Y-%m-%d')

        # If User requests a date older than limit, or no date provided, force the limit
        if not from_date or from_date < limit_date_str:
            from_date = limit_date_str

    result, status = booking_services.get_all_test_bookings(branch_id, from_date, to_date, booking_types)
    return jsonify(result), status

@booking_bp.route("/test-booking/<int:booking_id>", methods=["GET"])
def get_test_booking(booking_id):
    try:
        print("Fetching booking details for ID:", booking_id)
        result, status = booking_services.get_booking_details(booking_id)
        print("Single Booking Data:", result)
        return jsonify(result), status
    except Exception as e:
        print(f"Error in get_test_booking: {str(e)}")
        return jsonify({"error": "Failed to fetch booking details"}), 400

@booking_bp.route("/view_dues", methods=["GET"])
@login_required
def view_dues():
    try:
        return render_template('view_dues.html')
    except Exception as e:
        print(f"Error in view_dues: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route("/dues", methods=["GET"])
def get_branch_dues():
    branch_id = session.get("branch_id")
    to_date = request.args.get("to_date")
    from_date = request.args.get("from_date")
    status = request.args.get("status", "unpaid") # Default to 'unpaid' if missing
    
    result, status_code = booking_services.get_dues_list(branch_id, from_date, to_date, status)
    return jsonify(result), status_code

@booking_bp.route("/clear-due/<int:booking_id>", methods=["POST"])
def clear_booking_due_api(booking_id):
 
    
    user_id = session.get("user_id")
    if not user_id:
        return jsonify({"error": "Unauthorized access. Please login."}), 401

    # 2. Get Payload
    data = request.get_json()
    if not data:
        return jsonify({"error": "Request body is missing"}), 400

    amount_to_pay = data.get("amount")
    payment_type = data.get("payment_type")

    # 3. Basic Validation
    if amount_to_pay is None:
        return jsonify({"error": "Amount is required"}), 400
    
    if not payment_type:
        return jsonify({"error": "Payment type is required"}), 400
    
    result, status = booking_services.clear_booking_due(
        booking_id=booking_id,
        amount_to_pay=amount_to_pay,
        payment_type=payment_type,
        user_id=user_id,
        collecting_branch_id=session.get("branch_id")
    )

    return jsonify(result), status

@booking_bp.route("/convert-appointment/<int:booking_id>", methods=["POST"])
@login_required
def convert_appointment(booking_id):
    """Legacy endpoint kept for backward compat — funnels through the shared dispatcher."""
    result, status = booking_services.convert_booking(
        booking_id=booking_id,
        target_type="normal",
        user_id=session.get("user_id"),
        branch_id=session.get("branch_id")
    )
    return jsonify(result), status


@booking_bp.route("/convert/<int:booking_id>", methods=["POST"])
@booking_bp.route("/convert_booking/<int:booking_id>", methods=["POST"])
@booking_bp.route("/convert_booking", methods=["POST"])
@login_required
def convert_booking_api(booking_id=None):
    """
    Unified conversion endpoint.

    Body (JSON):
      booking_id       : int  (required if not in URL path)
      target_type      : "normal" | "appointment" | "transfer"
      reason           : str  (required for transfers)
      target_branch_id : int  (required for transfers)
      due_amount       : float (optional, only for transfers; defaults to 0)

    Returns 403 if booking is_transferred_in == True (terminal state).
    """
    user_id   = session.get("user_id")
    branch_id = session.get("branch_id")

    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.get_json() or {}
    if not booking_id:
        booking_id = data.get("booking_id")

    if not booking_id:
        return jsonify({"error": "booking_id is required"}), 400

    target_type      = data.get("target_type")
    target_branch_id = data.get("target_branch_id")
    reason           = data.get("reason")
    due_amount       = data.get("due_amount", 0)

    if not target_type:
        return jsonify({"error": "target_type is required"}), 400

    result, status = booking_services.convert_booking(
        booking_id=booking_id,
        target_type=target_type,
        user_id=user_id,
        branch_id=branch_id,
        target_branch_id=target_branch_id,
        reason=reason,
        due_amount=due_amount
    )
    return jsonify(result), status


# Add this route to your file
@booking_bp.route("/receipt/due/<int:transaction_id>")
@login_required
def view_due_receipt(transaction_id):
    try:
        data, status = booking_services.get_due_receipt_details(transaction_id)

        if status != 200:
            return render_template("error_page.html", message=data.get("error", "Unknown error")), status
        
        return render_template("due_receipt.html", receipt=data)

    except Exception as e:
        print(f"Error in view_due_receipt: {str(e)}")
        return redirect(url_for("main.error_page"))

@booking_bp.route("/comments/<int:booking_id>", methods=["GET"])
def get_booking_comments(booking_id):
    data, status = booking_services.get_booking_details(booking_id)  # unpack tuple
    # print("Booking Comments Data:", data, status)

    if status != 200:
        return jsonify(data), status

    comments = data.get("technician_comments", {"comments": []})
    return jsonify(comments), 200

@booking_bp.route("/comments/<int:booking_id>", methods=["POST"])
def add_booking_comment(booking_id):
    data = request.get_json()
    print("working data:",data)
    result, status = booking_services.add_booking_comment(booking_id, data)
    print("Add Comment Response:", result, status)
    return jsonify(result), status

@booking_bp.route("/films/", methods=["POST"])
def edit_film_usage():
    data = request.get_json()
    edited_by = session.get("user_id")

    result, status = booking_services.edit_film_usage_by_booking(
        data.get("booking_id"),
        data.get("test_id"),
        data.get("films_under_test"),
        data.get("total_new_films_used"),
        data.get("usage_type"),
        edited_by,
        data.get("reason")
    )

    print("Edit Film Usage Response:", result, status)
    return jsonify(result), status

@booking_bp.route("/inventory/", methods=["POST"])
@login_required
def create_inventory():
    data = request.get_json(silent=True) or {}

    try:
        quantity = int(data.get("quantity"))
    except (TypeError, ValueError):
        return jsonify({"message": "Quantity must be a positive integer."}), 400

    if quantity <= 0:
        return jsonify({"message": "Quantity must be a positive integer."}), 400

    transaction_type = str(data.get("transaction_type") or "").strip().upper()
    if transaction_type not in ("IN", "OUT", "ADJUST"):
        return jsonify({"message": "Invalid transaction_type. Must be IN, OUT, or ADJUST."}), 400

    branch_id = session.get("branch_id")
    reason = str(data.get("reason") or "").strip()

    result = booking_services.inventory_transaction(
        quantity=quantity,
        transaction_type=transaction_type,
        handled_by=session.get("user_id"),
        branch_id=branch_id,
        reason=reason
    )

    if not result.id:
        return jsonify({"message": "Failed to create inventory transaction"}), 400

    print("Inventory Adjustment Response:", result)
    db.session.commit()
    new_balance = booking_services.get_current_film_balance(branch_id) if branch_id is not None else None
    return jsonify({
        "message": f"{quantity} film(s) recorded successfully.",
        "balance": new_balance,
    }), 201

@booking_bp.route("/inventory/summary", methods=["GET"])
def inventory_summary():
    try:
        from_date = request.args.get("from_date")
        to_date = request.args.get("to_date")
        branch_id = session.get("branch_id")

        result = booking_services.get_inventory_summary(
            from_date, to_date, branch_id
        )

        return jsonify(result), 200

    except Exception as e:
        print("Error:", e)
        return jsonify({"message": "Failed to fetch summary"}), 500

@booking_bp.route("/films-audit/data", methods=["GET"])
def fetch_films_audit_data():
    try:
        branch_id = session.get("branch_id")
        from_date = request.args.get("from_date")
        to_date = request.args.get("to_date")
       
        result, status = booking_services.get_films_audit(
            branch_id=branch_id,
            from_date=from_date,
            to_date=to_date
        )

        return jsonify(result), status

    except Exception as e:
        print("Error in fetch_films_audit_data:", str(e))
        return jsonify({"error": "Something went wrong"}), 500


@booking_bp.route("/get-film-inventory-report", methods=["GET"])
def get_inventory_report():
    branch_id = session.get("branch_id")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    print("Fetching films audit data for:", branch_id, from_date, to_date)
    result, status = booking_services.get_film_inventory_report(
        branch_id=branch_id,
        from_date=from_date,
        to_date=to_date
    )
    return jsonify(result), status

@booking_bp.route("/get-films-by-booking/<int:booking_id>", methods=["GET"])
def get_films_by_booking(booking_id):
    result, status = booking_services.get_test_details_booking(booking_id=booking_id)
    return jsonify(result), status

@booking_bp.route("/update-film-status", methods=["POST"])
def update_film_status():
    data = request.get_json()
    
    # Extract data from request
    booking_id = data.get("booking_id")
    test_id = data.get("test_id")
    film_issued = data.get("film_issued")

    # Simple validation
    if booking_id is None or test_id is None:
        return jsonify({"error": "Missing required fields"}), 400

    # Call the service function
    result, status = booking_services.update_test_film_status(
        booking_id=booking_id, 
        test_id=test_id, 
        film_issued=film_issued,
        user_id=session.get("user_id"),
        branch_id=session.get("branch_id")
    )
    
    return jsonify(result), status

@booking_bp.route("/film-issue-history/<int:booking_id>", methods=["GET"])
@login_required
def get_film_issue_history_route(booking_id):
    result, status = booking_services.get_film_issue_history(booking_id=booking_id)
    return jsonify(result), status

@booking_bp.route("/api/all-film-activity-log", methods=["GET"])
@login_required
def api_all_film_activity_log():
    branch_id = session.get("branch_id")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    result, status = booking_services.get_all_film_activity_log(
        branch_id=branch_id,
        from_date=from_date,
        to_date=to_date
    )
    return jsonify(result), status

@booking_bp.route("/dues/clearance-log", methods=["GET"])
@login_required
def api_due_clearance_log():
    branch_id = session.get("branch_id")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    result, status = booking_services.get_due_clearance_log(
        branch_id=branch_id,
        from_date=from_date,
        to_date=to_date
    )
    return jsonify(result), status


@booking_bp.route('/referral-shares/list', methods=['GET'])
def list_referral_shares():
    
    filters = {
        "branch_id": session.get('branch_id'), # Enforce session branch
        "referred_id": request.args.get('referred_id'),
        "from_date": request.args.get('from_date'),
        "to_date": request.args.get('to_date'),
        "is_paid": request.args.get('is_paid')
    }
    
    response, status = booking_services.get_referral_shares_service(filters)
    print("Referral Shares List Response:", response)
    return jsonify(response), status

@booking_bp.route('/referral-shares/<int:share_id>/toggle-payment', methods=['POST'])
def toggle_payment_route(share_id):
    user_id = session.get('user_id')
    branch_id = session.get('branch_id')
    
    # Get the optional description from the frontend
    data = request.get_json() or {}
    custom_desc = data.get('description') 

    # Pass it to the service
    response, status = booking_services.toggle_share_payment_service(
        share_id, user_id, branch_id, custom_desc
    )
    return jsonify(response), status

@booking_bp.route('/referral-shares/<int:share_id>', methods=['PUT'])
def update_share_route(share_id):
    data = request.get_json()
    new_amount = data.get('amount')
    user_id = session.get('user_id')
    
    if new_amount is None:
        return jsonify({"error": "Amount is required"}), 400

    response, status = booking_services.update_share_amount_service(share_id, new_amount, user_id)
    return jsonify(response), status

@booking_bp.route("/update-share-provider", methods=["POST"])
@login_required
def update_share_provider():
    if (session.get("user_role") or "").lower() != "admin":
        return jsonify({"error": "Only Admin can change the referral share provider."}), 403
    data = request.get_json()
    user_id = session.get("user_id")
    
    booking_id = data.get("booking_id")
    new_referred_id = data.get("new_referred_id")

    if not booking_id:
        return jsonify({"error": "Booking ID is required"}), 400

    result, status = booking_services.update_booking_share_provider(
        booking_id, new_referred_id, user_id
    )
    return jsonify(result), status


@booking_bp.route("/issue-share/<int:booking_id>", methods=["POST"])
@login_required
def api_issue_booking_share(booking_id):
    user_id = session.get("user_id")
    branch_id = session.get("branch_id")
    data = request.get_json() or {}
    share_amount = data.get("share_amount")
    provider_id = data.get("provider_id")
    custom_desc = data.get("description")

    result, status = booking_services.issue_booking_referral_share(
        booking_id=booking_id,
        share_amount=share_amount,
        user_id=user_id,
        branch_id=branch_id,
        provider_id=provider_id,
        custom_description=custom_desc,
        actor_role=session.get("user_role")
    )
    return jsonify(result), status

@booking_bp.route("/search-patient", methods=["GET"])
def search_patient_api():
    term = request.args.get("term", "").strip()
    branch_id = session.get("branch_id")
    
    result, status = booking_services.search_patient_service(term, branch_id)
    return jsonify(result), status

@booking_bp.route("/refund/<int:booking_id>", methods=["POST"])
def refund_booking_route(booking_id):
    user_id = session.get("user_id")
    branch_id = session.get("branch_id")

    data = request.get_json() or {}
    reason = (data.get("reason") or "").strip()
    admin_password = (data.get("admin_password") or "").strip()
    admin_id = data.get("admin_id")
    refund_method = (data.get("refund_method") or "Cash").strip()

    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    if not reason:
        return jsonify({"error": "Reason is required to process refund."}), 400

    # Unified single-page flow:
    # - If Admin PIN/password is provided and valid -> process refund instantly.
    # - If Admin PIN is blank OR invalid -> submit as Pending Remote Approval Request to Admin Portal.
    if admin_password:
        result, status = booking_services.process_refund_service(
            booking_id=booking_id,
            user_id=user_id,
            branch_id=branch_id,
            refund_reason=reason,
            admin_password=admin_password,
            admin_id=admin_id,
            refund_method=refund_method
        )
        if status == 200:
            result["mode"] = "instant"
            return jsonify(result), 200
        if status != 401:
            return jsonify(result), status

        # PIN did not match -> fall back to remote approval request for Admin Portal
        req_res, req_status = booking_services.create_refund_approval_request_service(
            booking_id=booking_id,
            user_id=user_id,
            branch_id=branch_id,
            reason=reason,
            pin_mismatch=True,
            refund_method=refund_method
        )
        if req_status == 201:
            req_res["mode"] = "remote_request"
            req_res["pin_mismatch"] = True
            req_res["message"] = (
                f"Admin PIN was not matched — submitted as Remote Refund Request REQ-{req_res.get('request_id')} "
                f"to the Admin Portal for approval."
            )
            return jsonify(req_res), 202
        return jsonify(req_res), req_status

    # PIN left blank -> create remote approval request directly
    req_res, req_status = booking_services.create_refund_approval_request_service(
        booking_id=booking_id,
        user_id=user_id,
        branch_id=branch_id,
        reason=reason,
        refund_method=refund_method
    )
    if req_status == 201:
        req_res["mode"] = "remote_request"
        req_res["pin_mismatch"] = False
    return jsonify(req_res), req_status

@booking_bp.route("/api/active-admins", methods=["GET"])
@login_required
def get_active_admins_list():
    try:
        from app.models.user import User
        from app.models.role import Role
        admins = db.session.query(User.id, User.name, User.email).filter(
            or_(
                User.role_id == 1,
                User.role_id == db.session.query(Role.id).filter(Role.role == 'admin').scalar_subquery()
            ),
            User.is_active == True
        ).all()
        return jsonify([{"id": a.id, "name": a.name, "email": a.email} for a in admins]), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@booking_bp.route("/transfer-rebook", methods=["POST"])
@login_required
def transfer_booking_rebook_route():
    data = request.get_json() or {}

    old_booking_id = data.get("booking_id")
    target_branch_id = data.get("target_branch_id")
    due_amount = data.get("due_amount", 0)
    reason = data.get("reason", "")
    assigned_to = data.get("assigned_to")  # optional doctor assignment

    user_id = session.get("user_id")
    current_branch_id = session.get("branch_id")

    if not all([old_booking_id, target_branch_id]):
        return jsonify({"error": "booking_id and target_branch_id are required"}), 400
    if not reason:
        return jsonify({"error": "Transfer reason is required"}), 400

    result, status = booking_services.convert_booking(
        booking_id=old_booking_id,
        target_type="transfer",
        user_id=user_id,
        branch_id=current_branch_id,
        target_branch_id=target_branch_id,
        reason=reason,
        due_amount=due_amount,
        assigned_to=assigned_to
    )
    return jsonify(result), status


@booking_bp.route("/recall-transfer/<int:booking_id>", methods=["POST"])
@login_required
def recall_transfer_route(booking_id):
    user_id = session.get("user_id")
    branch_id = session.get("branch_id")
    data = request.get_json() or {}
    reason = (data.get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "Reason is required to recall or send back a transferred booking."}), 400

    result, status = booking_services.recall_transferred_booking_service(
        booking_id=booking_id,
        reason=reason,
        user_id=user_id,
        acting_branch_id=branch_id,
        actor_role=session.get("user_role"),
    )
    return jsonify(result), status


@booking_bp.route("/api/admin/edit-patient/<int:booking_id>", methods=["POST"])
@login_required
def admin_edit_patient_route(booking_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Admin access required."}), 403
    data = request.get_json() or {}
    result, status = booking_services.admin_edit_booking_patient_info_service(
        booking_id=booking_id,
        data=data,
        admin_user_id=session.get("user_id")
    )
    return jsonify(result), status

@booking_bp.route("/details/<int:booking_id>", methods=["GET"])
@login_required
def get_booking_details_api(booking_id):
    result, status = booking_services.get_single_booking_details(booking_id)
    return jsonify(result), status


@booking_bp.route("/transfers")
@login_required
def view_transfer_history():
    try:
        return render_template('transfer_history.html')
    except Exception as e:
        print(f"Error in view_transfer_history: {str(e)}")
        return redirect(url_for('main.error_page'))


@booking_bp.route("/transfers/data", methods=["GET"])
@login_required
def api_get_transfer_history():
    user_role = session.get("user_role", "")
    if user_role == "admin":
        branch_id = request.args.get("branch_id")
    else:
        branch_id = session.get("branch_id")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    search_term = request.args.get("search")
    
    result, status = booking_services.get_transfer_history_service(branch_id, user_role, from_date, to_date, search_term=search_term)
    return jsonify(result), status


@booking_bp.route("/add-to-queue/<int:booking_id>", methods=["POST"])
@login_required
def api_add_transferred_to_queue(booking_id):
    """Moves a pending transferred-in booking into active View Bookings & Technician Drive."""
    user_id = session.get("user_id")
    user_role = session.get("user_role", "")
    branch_id = session.get("branch_id")
    result, status = booking_services.add_transferred_booking_to_queue_service(
        booking_id=booking_id,
        user_id=user_id,
        user_role=user_role,
        branch_id=branch_id,
    )
    return jsonify(result), status


@booking_bp.route("/appointments-transfers", methods=["GET"])
@login_required
def view_appointments_transfers():
    """Renders the Appointments & Transfers list page."""
    try:
        from app.models.branch import Branch
        branches = Branch.query.all()
        session_branch = None
        if session.get("branch_id"):
            session_branch = Branch.query.get(session.get("branch_id"))
        session_branch_name = session_branch.branch_name if session_branch else "Current Branch"

        return render_template(
            "appointments_transfers.html",
            branches=branches,
            session_branch_name=session_branch_name
        )
    except Exception as e:
        print(f"Error in view_appointments_transfers: {str(e)}")
        return redirect(url_for("main.error_page"))


@booking_bp.route("/appointments-transfers/data", methods=["GET"])
@login_required
def api_get_appointments_transfers():
    """Returns JSON list for appointments and transfers."""
    user_role = session.get("user_role", "")
    if user_role == "admin":
        branch_id = request.args.get("branch_id")
    else:
        branch_id = session.get("branch_id")

    filter_type = request.args.get("type", "All")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    search_term = request.args.get("search")

    result, status = booking_services.get_appointments_and_transfers_service(
        branch_id=branch_id,
        user_role=user_role,
        filter_type=filter_type,
        from_date=from_date,
        to_date=to_date,
        search_term=search_term
    )
    return jsonify(result), status


# TECHNICIAN DASHBOARD & MEDIA DRIVE ROUTES

@booking_bp.route('/view/technician-drive')
@login_required
def view_technician_drive():
    try:
        return render_template('technician_drive.html') # Create this template in your frontend
    except Exception as e:
        print(f"Error in view_technician_drive: {str(e)}")
        return redirect(url_for('main.error_page'))

@booking_bp.route("/technician-drive/list", methods=["GET"])
@login_required
def api_get_technician_drive_list():
    from zoneinfo import ZoneInfo
    branch_id = session.get("branch_id")
    user_role = (session.get("user_role") or "").lower()
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    search_term = request.args.get("search", "").strip()
    deep_link_id = request.args.get("booking_id", type=int)

    if user_role in ("techician", "staff"):
        if search_term or deep_link_id:
            # Searching any patient ID / name bypasses the 3-day window completely
            from_date = None
            to_date = None
        else:
            # Default technician & staff worklist strictly shows last 3 days
            today_local = datetime.now(ZoneInfo("Asia/Karachi")).date()
            from_date = (today_local - timedelta(days=2)).strftime("%Y-%m-%d")
            to_date = today_local.strftime("%Y-%m-%d")
    elif not from_date and not search_term and not deep_link_id:
        limit_date_obj = datetime.now(timezone.utc) - timedelta(days=40)
        from_date = limit_date_obj.strftime('%Y-%m-%d')

    result, status = booking_services.get_technician_dashboard_list(
        branch_id, from_date, to_date, search_term, deep_link_id
    )
    return jsonify(result), status


@booking_bp.route('/technician-media/<int:booking_id>', methods=['GET'])
@login_required
def api_get_booking_media(booking_id):
    branch_id = session.get("branch_id")
    
    result, status = booking_services.get_booking_media_list(booking_id, branch_id)
    return jsonify(result), status


@booking_bp.route('/technician-media/<int:booking_id>', methods=['POST'])
@login_required
def api_add_booking_media(booking_id):
    branch_id = session.get("branch_id")
    user_id = session.get("user_id")
    
    data = request.get_json()
    required_fields = ['file_url', 'file_name', 'file_mime_type', 'file_size_bytes']
    
    if not data or not all(field in data for field in required_fields):
        return jsonify({"error": "Missing required media details"}), 400

    result, status = booking_services.save_booking_media(
        booking_id, branch_id, data, user_id
    )
    return jsonify(result), status


@booking_bp.route('/technician-media/<int:media_id>', methods=['DELETE'])
@login_required
def api_delete_booking_media(media_id):
    branch_id = session.get("branch_id")
    
    result, status = booking_services.delete_booking_media(media_id, branch_id)
    return jsonify(result), status

@booking_bp.route('/api/v1/bookings/<int:booking_id>/chat', methods=['GET'])
@login_required
def api_get_chat_history(booking_id):
    """Fetch paginated chat messages for the WhatsApp UI"""
    page = request.args.get('page', 1, type=int)
    limit = request.args.get('limit', 20, type=int)
    
    result, status = booking_services.get_paginated_chat_history(booking_id, page, limit)
    return jsonify(result), status

@booking_bp.route('/api/v1/bookings/<int:booking_id>/chat', methods=['POST'])
@login_required
def api_post_chat_message(booking_id):
    """Post a new message and register auto-uploaded media metadata"""
    user_id = session.get("user_id")
    data = request.get_json()
    
    message_text = data.get('message', '').strip()
    media_payloads = data.get('media', []) # Array of dictionaries from frontend
    mark_done = bool(data.get('mark_done', True))
    
    if not message_text and not media_payloads:
        return jsonify({"error": "Cannot send an empty message"}), 400

    result, status = booking_services.add_chat_message(
        booking_id=booking_id, 
        user_id=user_id, 
        message_text=message_text,
        media_payloads=media_payloads,
        mark_done=mark_done,
    )
    return jsonify(result), status


@booking_bp.route('/api/v1/bookings/<int:booking_id>/tech-status', methods=['PATCH'])
@login_required
def api_update_tech_work_status(booking_id):
    """Toggle a booking between Preparing and Done on Technician Portal."""
    data = request.get_json(silent=True) or {}
    result, status = booking_services.update_technician_work_status_service(
        booking_id=booking_id,
        new_status=data.get("status"),
        user_id=session.get("user_id"),
        user_role=session.get("user_role"),
        branch_id=session.get("branch_id"),
    )
    return jsonify(result), status

@booking_bp.route("/full-details/<int:booking_id>", methods=["GET"])
@login_required
def get_full_booking_details_api(booking_id):
    """Full booking details for the read-only modal."""
    user_role = session.get("user_role", "")
    branch_id = session.get("branch_id")
    result, status = booking_services.get_full_booking_details(booking_id, user_role, branch_id)
    return jsonify(result), status


@booking_bp.route("/print-day-details")
@login_required
def print_day_booking_details():
    """Printable page for all bookings of a date range (opens in new tab, auto-triggers print)."""
    try:
        user_role = session.get("user_role", "")
        branch_id = session.get("branch_id")
        date_str = request.args.get("date")
        from_date = request.args.get("from_date") or date_str
        to_date = request.args.get("to_date") or date_str

        data_list = booking_services.get_day_full_booking_details(branch_id, from_date, to_date, user_role)
        display_date = from_date if from_date == to_date else f"{from_date} to {to_date}" if from_date and to_date else "Today"
        return render_template("day_booking_details_print.html", bookings=data_list, print_date=display_date)
    except Exception as e:
        print(f"Error in print_day_booking_details: {str(e)}")
        return redirect(url_for("booking.view_view_booking"))


@booking_bp.route("/print-details/<int:booking_id>")
@login_required
def print_booking_details(booking_id):
    """Printable page for full booking details (opens in new tab, auto-triggers print)."""
    try:
        user_role = session.get("user_role", "")
        branch_id = session.get("branch_id")
        data, status = booking_services.get_full_booking_details(booking_id, user_role, branch_id)
        if status != 200:
            return render_template("error_page.html", message=data.get("error", "Booking not found")), status
        return render_template("booking_details_print.html", d=data)
    except Exception as e:
        print(f"Error in print_booking_details: {str(e)}")
        return redirect(url_for("main.error_page"))


@booking_bp.route('/view/case-statuses')
@login_required
def view_case_statuses():
    # Only Admin users are authorized to access the Case Status Directory
    if session.get("user_role") != "admin":
        return redirect(url_for("admin.view_staff_dashboard"))
    from app.models.branch import Branch
    branches = Branch.query.order_by(Branch.id.asc()).all()
    initial_status = request.args.get('status', 'all')
    return render_template('case_statuses.html', initial_status=initial_status, branches=branches)

@booking_bp.route('/view/case-statuses/refunded')
@login_required
def view_case_statuses_refunded():
    # Only Admin users are authorized to access the Case Status Directory
    if session.get("user_role") != "admin":
        return redirect(url_for("admin.view_staff_dashboard"))
    from app.models.branch import Branch
    branches = Branch.query.order_by(Branch.id.asc()).all()
    return render_template('case_statuses.html', initial_status='refunded', branches=branches)

@booking_bp.route('/api/case-statuses', methods=['GET'])
@login_required
def api_case_statuses():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403

    # Multi-branch filter: if branch_ids is empty/omitted -> ALL branches
    branch_ids_param = (request.args.get('branch_ids') or '').strip()
    branch_ids = []
    if branch_ids_param and branch_ids_param.lower() != 'all':
        for part in branch_ids_param.split(','):
            part = part.strip()
            if part.isdigit():
                branch_ids.append(int(part))

    from_date = request.args.get('from_date')
    to_date = request.args.get('to_date')
    status_filter = request.args.get('status', 'all')
    search_query = request.args.get('q') or request.args.get('search')

    result, status_code = booking_services.get_master_case_statuses(
        branch_ids=branch_ids if branch_ids else None,
        from_date=from_date,
        to_date=to_date,
        status_filter=status_filter,
        search_query=search_query
    )
    return jsonify(result), status_code


@booking_bp.route("/refund-request/<int:booking_id>", methods=["POST"])
@login_required
def create_refund_request_route(booking_id):
    user_id = session.get("user_id")
    branch_id = session.get("branch_id")
    data = request.get_json() or {}
    reason = (data.get("reason") or "").strip()
    refund_method = (data.get("refund_method") or "Cash").strip()
    if not reason:
        return jsonify({"error": "Reason is required to request a refund."}), 400

    result, status = booking_services.create_refund_approval_request_service(
        booking_id=booking_id,
        user_id=user_id,
        branch_id=branch_id,
        reason=reason,
        refund_method=refund_method
    )
    return jsonify(result), status


@booking_bp.route("/api/refund-history", methods=["GET"])
@login_required
def api_get_branch_refund_history():
    branch_id = session.get("branch_id")
    user_role = session.get("user_role", "")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    search_query = request.args.get("q")
    scope = request.args.get("scope", "branch")

    result, status = booking_services.get_branch_refund_history_service(
        branch_id=branch_id,
        user_role=user_role,
        from_date=from_date,
        to_date=to_date,
        search_query=search_query,
        scope=scope
    )
    return jsonify(result), status


@booking_bp.route("/api/refund-requests/notifications", methods=["GET"])
@login_required
def api_get_refund_request_notifications():
    branch_id = session.get("branch_id")
    user_role = session.get("user_role", "")
    result, status = booking_services.get_recent_refund_notifications_service(
        branch_id=branch_id,
        user_role=user_role
    )
    return jsonify(result), status


@booking_bp.route("/api/incoming-transfers/notifications", methods=["GET"])
@login_required
def api_get_incoming_transfer_notifications():
    branch_id = session.get("branch_id")
    result, status = booking_services.get_incoming_transfer_notifications_service(
        branch_id=branch_id
    )
    return jsonify(result), status


@booking_bp.route("/api/films/low-balance-alert", methods=["GET"])
@login_required
def api_get_low_film_balance_alert():
    result, status = booking_services.get_low_film_balance_alerts_service(
        user_role=session.get("user_role", ""),
        branch_id=session.get("branch_id"),
        threshold=5,
    )
    return jsonify(result), status


@booking_bp.route("/api/referral-shares/history", methods=["GET"])
@login_required
def api_get_referral_share_history():
    branch_id = session.get("branch_id")
    user_role = session.get("user_role", "")
    from_date = request.args.get("from_date")
    to_date = request.args.get("to_date")
    search_query = request.args.get("q")
    scope = request.args.get("scope", "branch")

    result, status = booking_services.get_referral_share_history_service(
        branch_id=branch_id,
        user_role=user_role,
        from_date=from_date,
        to_date=to_date,
        search_query=search_query,
        scope=scope
    )
    return jsonify(result), status


@booking_bp.route("/api/inventory/wipe", methods=["POST"])
@login_required
def api_wipe_film_inventory_audit():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized: Only Admin can wipe Film Inventory Audit data."}), 403
    data = request.get_json(silent=True) or {}
    password = data.get("password") or ""
    scope = (data.get("scope") or "branch").strip().lower()
    branch_id = session.get("branch_id")
    res, code = booking_services.wipe_film_inventory_audit_service(
        admin_user_id=session.get("user_id"),
        password=password,
        branch_id=branch_id,
        scope=scope
    )
    return jsonify(res), code


@booking_bp.route("/admin-delete/<int:booking_id>", methods=["POST", "DELETE"])
@login_required
def admin_quiet_delete_booking_route(booking_id):
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized: Only Admin can permanently delete bookings."}), 403
    data = request.get_json(silent=True) or {}
    reason = (data.get("reason") or "").strip()
    if not reason:
        return jsonify({"error": "A reason for deletion is required."}), 400
    result, status = booking_services.admin_quiet_delete_booking_service(
        booking_id=booking_id,
        admin_user_id=session.get("user_id"),
        reason=reason
    )
    return jsonify(result), status


@booking_bp.route("/api/deleted-bookings", methods=["GET"])
@login_required
def api_get_deleted_bookings():
    if session.get("user_role") != "admin":
        return jsonify({"error": "Unauthorized"}), 403
    branch_ids_param = (request.args.get("branch_ids") or "").strip()
    branch_ids = []
    if branch_ids_param and branch_ids_param.lower() != "all":
        for part in branch_ids_param.split(","):
            part = part.strip()
            if part.isdigit():
                branch_ids.append(int(part))
    result, status = booking_services.get_deleted_bookings_log_service(
        branch_ids=branch_ids if branch_ids else None,
        from_date=request.args.get("from_date"),
        to_date=request.args.get("to_date"),
        search_query=request.args.get("q")
    )
    return jsonify(result), status


@booking_bp.route("/api/cash-summary", methods=["GET"])
@login_required
def api_booking_period_cash_summary():
    result, status = booking_services.get_booking_period_cash_summary_service(
        branch_id=session.get("branch_id"),
        from_date=request.args.get("from_date"),
        to_date=request.args.get("to_date"),
    )
    return jsonify(result), status
