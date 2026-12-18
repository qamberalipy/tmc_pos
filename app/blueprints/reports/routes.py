import os
import logging
from flask import Response, redirect, render_template, request, jsonify, session, url_for
from sqlalchemy.exc import OperationalError
from . import reports_bp
from app.blueprints.reports import services as report_services
from app.decorators import login_required, require_authenticated_blueprint
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from app.models.user import User
from app.models.branch import Branch
from app.models.shift import ShiftSession
from app.models.test_booking import TestBooking
from app.models.test_registration import Test_registration
from app.utils.timezone import to_local
from app.utils.email import send_email_async, build_assignment_email
from app.extensions import db

logger = logging.getLogger(__name__)

reports_bp.before_request(require_authenticated_blueprint)


def _staff_report_due_blocked(report_data):
    """Server-side safeguard: Staff cannot view/download a report while patient dues remain."""
    if session.get("user_role") != "staff" or not isinstance(report_data, dict):
        return False
    booking_id = report_data.get("booking_id")
    if not booking_id:
        return False
    try:
        bk = TestBooking.query.get(int(booking_id))
        return bool(bk and float(bk.due_amount or 0) > 0.009)
    except Exception:
        return False

@reports_bp.route('/view/test-report')
@login_required
def view_daily_reports():
    branch_id = session.get("branch_id")
    staff_members = User.query.filter_by(branch_id=branch_id).all()
    return render_template('daily_report.html', staff_members=staff_members)

# --- NEW HELPERS FOR TIME BOUNDS ---
def get_lab_day_bounds(date_str, branch_id):
    """Calculates the 8:00 AM to 4:00 AM bounds based on the Branch Timezone"""
    branch = Branch.query.get(branch_id)
    tz_string = branch.timezone if branch and branch.timezone else 'Asia/Karachi'
    
    try:
        local_tz = ZoneInfo(tz_string)
    except Exception:
        local_tz = ZoneInfo('Asia/Karachi') # Fallback

    base_date = datetime.strptime(date_str, "%Y-%m-%d")
    
    # 8:00 AM Local Time
    start_local = base_date.replace(hour=8, minute=0, second=0, tzinfo=local_tz)
    # 4:00 AM Local Time (Next Day)
    end_local = start_local + timedelta(hours=20)
    
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)

def get_shift_time_ranges(shift_ids_str):
    """Returns a list of (start_utc, end_utc) tuples for selected shifts"""
    if not shift_ids_str:
        return []
    
    shift_ids = [int(sid) for sid in shift_ids_str.split(',') if sid.strip()]
    shifts = ShiftSession.query.filter(ShiftSession.id.in_(shift_ids)).all()
    
    ranges = []
    for s in shifts:
        # If shift is currently open, end boundary is current UTC time
        end_time = s.end_time if s.end_time else datetime.now(timezone.utc)
        ranges.append((s.start_time, end_time))
    return ranges


# --- UPDATED 5 APIs ---

@reports_bp.route("/daily-report/expenses", methods=["GET"])
def api_expenses():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")
    shift_ids_str = request.args.get("shift_ids") 
    user_id = request.args.get("user_id")

    if not branch_id or not date_str:
        return jsonify({"error": "Missing params"}), 400

    try:
        start_utc, end_utc = get_lab_day_bounds(date_str, branch_id)
        shift_ranges = get_shift_time_ranges(shift_ids_str)
        
        result = report_services.get_expenses_report(
            branch_id, start_utc, end_utc, shift_ranges, user_id
        )
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@reports_bp.route("/daily-report/films", methods=["GET"])
def api_films_report():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")
    shift_ids_str = request.args.get("shift_ids") 
    user_id = request.args.get("user_id")

    if not branch_id or not date_str:
        return jsonify({"error": "Missing params"}), 400

    try:
        start_utc, end_utc = get_lab_day_bounds(date_str, branch_id)
        shift_ranges = get_shift_time_ranges(shift_ids_str)
        
        result = report_services.get_daily_films_report(
            branch_id, start_utc, end_utc, shift_ranges, user_id
        )
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@reports_bp.route("/daily-report/dues", methods=["GET"])
def api_dues_report():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")
    shift_ids_str = request.args.get("shift_ids") 
    user_id = request.args.get("user_id")

    if not branch_id or not date_str:
        return jsonify({"error": "Missing params"}), 400

    try:
        start_utc, end_utc = get_lab_day_bounds(date_str, branch_id)
        shift_ranges = get_shift_time_ranges(shift_ids_str)
        
        result = report_services.get_due_clearance_report(
            branch_id, start_utc, end_utc, shift_ranges, user_id
        )
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@reports_bp.route("/daily-report/summary", methods=["GET"])
def api_daily_summary():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")
    shift_ids_str = request.args.get("shift_ids") 
    user_id = request.args.get("user_id")

    if not branch_id or not date_str:
        return jsonify({"error": "Missing params"}), 400

    try:
        start_utc, end_utc = get_lab_day_bounds(date_str, branch_id)
        shift_ranges = get_shift_time_ranges(shift_ids_str)
        
        result = report_services.get_daily_summary(
            branch_id, start_utc, end_utc, shift_ranges, user_id
        )
        return jsonify(result), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@reports_bp.route("/daily-report/test-report", methods=["GET"])
def test_report_api():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")
    shift_ids_str = request.args.get("shift_ids") 
    user_id = request.args.get("user_id")

    if not branch_id or not date_str:
        return jsonify({"error": "Missing params"}), 400
    
    try:
        start_utc, end_utc = get_lab_day_bounds(date_str, branch_id)
        shift_ranges = get_shift_time_ranges(shift_ids_str)
        
        data = report_services.get_daily_test_report(
            branch_id, start_utc, end_utc, shift_ranges, user_id
        )
        return jsonify(data), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@reports_bp.route("/pending_cases", methods=["POST", "GET"])
@login_required
def view_pending_cases():
    try:
        return render_template("doctor_pending_cases.html")
    except Exception as e:
        print(f"Error in pending_cases: {str(e)}")
        return render_template("error.html", message="An error occurred while loading pending cases.")

@reports_bp.route("/reported_cases", methods=["POST", "GET"])
@login_required
def view_reported_cases():
    try:
        return render_template("doctor_reported_cases.html")
    except Exception as e:
        print(f"Error in reported_cases: {str(e)}")
        return render_template("error.html", message="An error occurred while loading pending cases.")

@reports_bp.route("/doctor-portal", methods=["GET"])
@login_required
def view_doctor_portal():
    return render_template("doctor_portal.html")
    
@reports_bp.route("/assign-bookings", methods=["POST"])
def assign_bookings():
    data = request.get_json()
    
    # Matches the new frontend payload key: "bookings"
    bookings_payload = data.get("bookings") 
    doctor_id = data.get("doctor_id")
    
    user_id = session.get("user_id")
    branch_id = session.get("branch_id")

    print("Assign Bookings Data:", data)

    if not bookings_payload or not doctor_id:
        return jsonify({"error": "bookings data and doctor_id are required"}), 400

    try:
        # Server-side guard: filter out or reject appointments
        booking_ids = []
        for item in bookings_payload:
            try:
                booking_ids.append(int(item.get("booking_id")))
            except (ValueError, TypeError):
                pass

        skipped_appointments = []
        valid_payload = bookings_payload
        if booking_ids:
            appt_rows = db.session.query(TestBooking.id).filter(
                TestBooking.id.in_(booking_ids),
                TestBooking.is_appointment == True
            ).all()
            appt_id_set = {str(row[0]) for row in appt_rows}
            if appt_id_set:
                skipped_appointments = list(appt_id_set)
                valid_payload = [item for item in bookings_payload if str(item.get("booking_id")) not in appt_id_set]

        if not valid_payload:
            return jsonify({
                "error": "Appointments cannot be assigned to a doctor. Please convert to a normal booking first."
            }), 400

        # Pass the list of objects to the service (retry once on transient Neon SSL EOF drop)
        last_op_err = None
        for attempt in range(2):
            try:
                result_count, newly_assigned_pairs = report_services.assign_bookings_to_doctor(
                    bookings_payload=valid_payload,
                    doctor_id=doctor_id,
                    assigned_by=user_id,
                    branch_id=branch_id
                )
                last_op_err = None
                break
            except OperationalError as oe:
                last_op_err = oe
                db.session.rollback()
                db.engine.dispose()
                if attempt == 0:
                    continue
        if last_op_err is not None:
            return jsonify({"error": "Database connection dropped briefly. Please click Assign Now again."}), 503

        # Trigger asynchronous Gmail notification if any new tests were assigned
        if result_count > 0 and newly_assigned_pairs:
            try:
                doctor = db.session.query(User).filter(User.id == int(doctor_id)).first()
                doctor_email = (doctor.email or "").strip() if doctor else ""

                if not doctor_email:
                    logger.warning(
                        "Skipping assignment email: Doctor %s has no email address configured.",
                        doctor_id
                    )
                else:
                    doctor_name = doctor.name if doctor else f"Doctor #{doctor_id}"

                    # Active admin emails for CC, excluding the assigned doctor if they are an admin
                    active_admins = db.session.query(User).filter(
                        User.role_id == 1,
                        User.is_active == True
                    ).all()
                    cc_emails = [
                        u.email.strip() for u in active_admins
                        if u.email and u.email.strip() and u.email.strip().lower() != doctor_email.lower()
                    ]

                    # Branch name
                    current_branch = db.session.query(Branch).filter(Branch.id == branch_id).first()
                    branch_name = current_branch.branch_name if current_branch else f"Branch #{branch_id}"

                    # Assigned by user name
                    assigned_by_name = session.get("user_name")
                    if not assigned_by_name:
                        staff_user = db.session.query(User).filter(User.id == user_id).first()
                        assigned_by_name = staff_user.name if staff_user else f"User #{user_id}"

                    # Formatted local assignment time (Asia/Karachi, PKT)
                    assigned_at_str = to_local(datetime.now(timezone.utc), "%d %b %Y, %I:%M:%S %p")

                    # Fetch booking and test names for the newly assigned pairs
                    assigned_booking_ids = {int(b_id) for b_id, _ in newly_assigned_pairs}
                    assigned_test_ids = {int(t_id) for _, t_id in newly_assigned_pairs}

                    bookings_map = {
                        b.id: b for b in db.session.query(TestBooking).filter(
                            TestBooking.id.in_(assigned_booking_ids)
                        ).all()
                    }
                    tests_map = {
                        t.id: t.test_name for t in db.session.query(Test_registration).filter(
                            Test_registration.id.in_(assigned_test_ids)
                        ).all()
                    }

                    case_items = []
                    for b_id_str, t_id in newly_assigned_pairs:
                        b_id_int = int(b_id_str)
                        b_row = bookings_map.get(b_id_int)
                        case_items.append({
                            "booking_id": b_id_str,
                            "mr_no": b_row.mr_no if b_row and b_row.mr_no else "-",
                            "patient_name": b_row.patient_name if b_row and b_row.patient_name else "-",
                            "test_name": tests_map.get(t_id, f"Test #{t_id}"),
                        })

                    from app.utils.notification_flows import is_flow_enabled
                    if not is_flow_enabled("email_staff_assign_radiologist"):
                        logger.info("[Flow Disabled] Skipping email_staff_assign_radiologist for Dr. %s", doctor_name)
                    else:
                        base_url = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")
                        if not base_url:
                            base_url = request.host_url.rstrip("/")
                        pending_cases_url = f"{base_url}/reports/pending_cases"

                        email_subject = f"New Cases Assigned – Dr. {doctor_name} ({len(case_items)} Tests)"
                        html_body, text_body = build_assignment_email(
                            doctor_name=doctor_name,
                            assigned_by_name=assigned_by_name,
                            branch_name=branch_name,
                            assigned_at_str=assigned_at_str,
                            items=case_items,
                            pending_cases_url=pending_cases_url,
                        )

                        send_email_async(
                            to=doctor_email,
                            subject=email_subject,
                            html_body=html_body,
                            text_body=text_body,
                            cc=cc_emails,
                        )
            except Exception as email_err:
                # Never fail the assignment response if email notification encounters an issue
                logger.error("Error triggering assignment email notification: %s", email_err, exc_info=True)
        
        msg = f"{result_count} tests assigned successfully"
        if result_count == 0:
            msg = "No new tests were assigned (all selected tests were already assigned)."
        if skipped_appointments:
            msg += f" ({len(skipped_appointments)} appointment booking(s) skipped)"

        return jsonify({
            "message": msg, 
            "assigned_count": result_count,
            "skipped_appointments": skipped_appointments
        }), 200

    except Exception as e:
        print(f"Error in assign_bookings: {str(e)}")
        # In production, avoid sending str(e) directly to client for security, use generic message
        return jsonify({"error": "Internal server error", "detail": str(e)}), 500

@reports_bp.route("/decline-assignment", methods=["POST"])
def decline_assignment_route():
    data = request.get_json()
    reporting_id = data.get("reporting_id")
    doctor_id = session.get("user_id") 

    if not reporting_id:
        return jsonify({"error": "Reporting ID is required"}), 400

    try:
        success = report_services.decline_doctor_assignment(reporting_id, doctor_id)
        
        if success:
            return jsonify({"message": "Assignment declined"}), 200
        else:
            return jsonify({"error": "Record not found or access denied"}), 404

    except Exception as e:
        print(f"Error declining assignment: {e}")
        return jsonify({"error": str(e)}), 500

@reports_bp.route("/bookings/pendingcase", methods=["GET"])
def get_doctor_pending_bookings():
    try:
        doctor_id = session.get("user_id")
        print("Doctor ID",doctor_id)
        result = report_services.get_doctor_pending_bookings(doctor_id=doctor_id)
        return jsonify(result), 200
    except Exception as e:
        print(f"Error in get_doctor_pending_bookings: {str(e)}")
        return jsonify({"error": "Internal server error", "detail": str(e)}), 500

@reports_bp.route("/bookings/reportedcase", methods=["GET"])
def get_doctor_reported_bookings():
    try:
        doctor_id = session.get("user_id")
        print("Doctor ID",doctor_id)
        result = report_services.get_doctor_reported_bookings(doctor_id=doctor_id)
        return jsonify(result), 200
    except Exception as e:
        print(f"Error in get_doctor_reported_bookings: {str(e)}")
        return jsonify({"error": "Internal server error", "detail": str(e)}), 500
    
@reports_bp.route("/checking", methods=["GET"])
def checking_route():
    try:
        return render_template("check_report.html")
    except Exception as e:
        print(f"Error in checking_route: {str(e)}")
        return jsonify({"error": "Internal server error", "detail": str(e)}), 500

# @reports_bp.route("/save-report", methods=["POST"])
# def save_report():
#     try:
#         data = request.get_json(force=True)
#         user_id = session.get("user_id")
#         result=report_services.save_doctor_report(data, user_id)
#         return jsonify(result), 200
    
#     except Exception as e:
#         print(e)
#         return jsonify({"error": str(e)}), 400
    
@reports_bp.route("/get-report-data/<int:report_id>", methods=["GET"])
def get_report_data(report_id):
    try:
        result = report_services.get_doctor_report_by_id(report_id)
        return jsonify(result), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 400

# @reports_bp.route("/update-report/<int:report_id>", methods=["PUT"])
# def update_report(report_id):
#     try:
#         data = request.get_json(force=True)
#         user_id = session.get("user_id")
#         result = report_services.update_doctor_report(report_id, data, user_id)
#         return jsonify(result), 200

#     except Exception as e:
#         return jsonify({"error": str(e)}), 400
    
@reports_bp.route("/view-patient-report/<int:report_id>", methods=["GET"])
@login_required
def view_patient_report(report_id):
    try:
        result = report_services.get_doctor_report_by_id(report_id)
        if _staff_report_due_blocked(result):
            return render_template("error.html", message="Cannot print or view report. Please clear patient dues first."), 403
        return render_template("view_patient_report.html", report=result)
    except Exception as e:
        print(f"Error in view_patient_report: {str(e)}")
        return render_template("error.html", message="An error occurred while loading the report.")


@reports_bp.route("/download-patient-report-docx/<int:report_id>", methods=["GET"])
@login_required
def download_patient_report_docx(report_id):
    try:
        report_data = report_services.get_doctor_report_by_id(report_id)
        if _staff_report_due_blocked(report_data):
            return jsonify({"error": "Cannot download report. Please clear patient dues first."}), 403
        docx_bytes, filename = report_services.build_patient_report_docx(report_id)
        return Response(
            docx_bytes,
            mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        status = getattr(e, "code", 400) if isinstance(getattr(e, "code", None), int) else 400
        return jsonify({"error": getattr(e, "description", str(e))}), status
    

@reports_bp.route("/assigned-reports", methods=["GET"])
def get_doctor_assigned_reports():
    try:
        # 1. Extract Query Parameters
        # Use .get() for single values
        branch_id = session.get("branch_id")
        from_date = request.args.get("from_date")
        to_date = request.args.get("to_date")
        status = request.args.getlist("status")
        date_by = request.args.get("date_by", "assigned")
        if not status:
            status = None

       
        result = report_services.get_doctor_assigned_reports_service(
            branch_id=branch_id,
            status=status,
            from_date=from_date,
            to_date=to_date,
            date_by=date_by
        )

        if isinstance(result, tuple):
            return jsonify(result[0]), result[1]
        
        # If it's just a dict (the error case from service exception)
        return jsonify(result), 400

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@reports_bp.route('/assigned-reports/delete/<int:id>', methods=['DELETE'])
def delete_assignment_route(id):
    try:
        result, status_code = report_services.delete_doctor_assignment(id)
        return jsonify(result), status_code
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    
@reports_bp.route('/radiologist-logs', methods=['GET'])
def view_radiologist_logs():
    try:
        return render_template('radiologist_logs.html')
    except Exception as e:
        print(f"Error in view_radiologist_logs: {str(e)}")
        return render_template("error.html", message="An error occurred while loading the radiologist logs page.")

@reports_bp.route('/radiologist-logs/<int:doctor_id>', methods=['GET'])
def radiologist_report(doctor_id):
    try:
        start_date_str = request.args.get('start_date')
        end_date_str = request.args.get('end_date')
        report_data = report_services.get_radiologist_performance_data(doctor_id, start_date_str, end_date_str)
       
        print("Radiologist Report Data:", report_data)
        return jsonify({
            "status": "success",
            "meta": {
                "start_date": start_date_str,
                "end_date": end_date_str,
                "count": len(report_data)
            },
            "data": report_data
        }), 200

    except Exception as e:
        # Log the actual error in your server logs
        print(f"Error generating report: {str(e)}")
        return jsonify({"error": "Internal Server Error", "message": str(e)}), 500


@reports_bp.route('/doctor-reporting-logs', methods=['GET'])
def view_doctor_reporting_logs():
    try:
        return render_template('doctor_reporting_logs.html')
    except Exception as e:
        print(f"Error in view_doctor_reporting_logs: {str(e)}")
        return render_template("error.html", message="An error occurred while loading the doctor reporting logs page.")

@reports_bp.route('/doctor-reporting-logs/<int:doctor_id>', methods=['GET'])
def doctor_reporting_logs_data(doctor_id):
    try:
        start_date_str = request.args.get('start_date')
        end_date_str = request.args.get('end_date')
        data = report_services.get_doctor_reporting_logs(doctor_id, start_date_str, end_date_str)
        return jsonify({"status": "success", "data": data}), 200
    except Exception as e:
        print(f"Error generating doctor reporting logs: {str(e)}")
        return jsonify({"error": "Internal Server Error", "message": str(e)}), 500



@reports_bp.route("/api/save-report", methods=["POST"])
@login_required
def save_report():
    try:
        data = request.get_json() # Back to JSON, no request.files!
        user_id = session.get("user_id")
        for attempt in range(2):
            try:
                result = report_services.save_doctor_report(data, user_id)
                return jsonify(result), 200
            except OperationalError as oe:
                db.session.rollback()
                db.engine.dispose()
                if attempt == 0:
                    continue
                raise oe
    except Exception as e:
        print(f"Error in save_report: {str(e)}")
        return jsonify({"error": str(e)}), 400

@reports_bp.route("/api/update-report/<int:report_id>", methods=["PUT"])
@login_required
def update_report(report_id):
    try:
        data = request.get_json()
        user_id = session.get("user_id")
        
        result = report_services.update_doctor_report(report_id, data, user_id)
        return jsonify(result), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 400


# ---------------------------------------------------------------------------
# Monthly Commission Sheet
# ---------------------------------------------------------------------------

@reports_bp.route("/view/monthly-commission-sheet")
@login_required
def view_monthly_commission_sheet():
    """Render the Monthly Commission Sheet page with a month picker."""
    return render_template("monthly_commission_sheet.html")


@reports_bp.route("/monthly-commission-sheet/data", methods=["GET"])
@login_required
def api_monthly_commission_sheet():
    """
    GET /reports/monthly-commission-sheet/data?month=2026-07
    branch_id is taken from the session (same pattern used by all other APIs).
    """
    branch_id = session.get("branch_id")
    month_str = request.args.get("month")

    if not branch_id or not month_str:
        return jsonify({"error": "Missing required parameters: branch_id (session) or month"}), 400

    try:
        result, status = report_services.get_monthly_commission_sheet(branch_id, month_str)
        print(f"Result: {result}")
        return jsonify(result), status
    except Exception as exc:
        print(f"Error in monthly_commission_sheet: {str(exc)}")
        return jsonify({"error": str(exc)}), 500


@reports_bp.route('/monthly-case-logs', methods=['GET'])
@login_required
def view_monthly_case_logs():
    return render_template('monthly_case_logs.html')


@reports_bp.route('/monthly-case-logs/data', methods=['GET'])
@login_required
def api_monthly_case_logs():
    from_date = request.args.get('from_date')
    to_date = request.args.get('to_date')
    referred_dr_id = request.args.get('referred_dr_id')
    referred_non_dr_id = request.args.get('referred_non_dr_id')
    branch_id = session.get('branch_id')

    if not from_date or not to_date:
        return jsonify({"error": "from_date and to_date are required"}), 400

    try:
        data = report_services.get_monthly_case_logs(
            branch_id, from_date, to_date, referred_dr_id, referred_non_dr_id
        )
        return jsonify({"status": "success", "data": data}), 200
    except Exception as exc:
        print(f"Error in api_monthly_case_logs: {str(exc)}")
        return jsonify({"error": str(exc)}), 500


# =====================================================================
# DAILY CLOSING REPORT SHEETS (Day Sheet, Shift Sheet, Envelope Sticker)
# =====================================================================

@reports_bp.route("/day-sheet", methods=["GET"])
@reports_bp.route("/closing-sheet/day", methods=["GET"])
@login_required
def view_day_closing_sheet():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")

    if not date_str:
        today = datetime.now()
        date_str = today.strftime("%Y-%m-%d")

    data = report_services.build_closing_sheet_data(
        branch_id=branch_id,
        date_str=date_str,
        user_id=None,
        sheet_type="day"
    )
    return render_template("Day_End_Sheet.html", d=data, num=report_services.format_closing_number)


@reports_bp.route("/shift-sheet", methods=["GET"])
@reports_bp.route("/closing-sheet/shift", methods=["GET"])
@login_required
def view_shift_closing_sheet():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")
    shift_ids_str = request.args.get("shift_ids")
    user_id = request.args.get("user_id")

    if not date_str:
        today = datetime.now()
        date_str = today.strftime("%Y-%m-%d")

    data = report_services.build_closing_sheet_data(
        branch_id=branch_id,
        date_str=date_str,
        shift_ids_str=shift_ids_str,
        user_id=user_id,
        sheet_type="shift"
    )
    return render_template("Shift_End_Sheet.html", d=data, num=report_services.format_closing_number)


@reports_bp.route("/day-sticker", methods=["GET"])
@reports_bp.route("/closing-sheet/sticker", methods=["GET"])
@login_required
def view_day_closing_sticker():
    branch_id = session.get("branch_id")
    date_str = request.args.get("date")

    if not date_str:
        today = datetime.now()
        date_str = today.strftime("%Y-%m-%d")

    data = report_services.build_closing_sheet_data(
        branch_id=branch_id,
        date_str=date_str,
        shift_ids_str=None,
        user_id=None,
        sheet_type="sticker"
    )
    from app.utils.sticker_settings import get_sticker_size_settings
    sticker_cfg = get_sticker_size_settings()["day_closing"]
    return render_template("STICKER_Day_End.html", d=data, num=report_services.format_closing_number, sticker_cfg=sticker_cfg)
