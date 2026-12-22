import io
import os
import re
from flask import session
from sqlalchemy import func, cast, Date, desc, Integer, and_, String, or_
from app.extensions import db
from app.models import TestBookingDetails
from decimal import Decimal
from datetime import datetime, date, time, timezone, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import aliased
from app.models.test_booking import TestFilmUsage, TestBooking, FilmInventoryTransaction, BookingTransferLog
from app.models.test_registration import Test_registration, CATEGORY_CHOICES
from app.models.doctor_reporting_details import DoctorReportingdetails, DoctorReportData
from app.models.user import User
from app.models.role import Role
from app.models.shift import ShiftSession
from app.models.expenses import Expenses
from app.models.branch import Branch
from collections import defaultdict
from app.models.expense_head import Expense_head
from app.helper import get_lab_date_bounds
from app.models.referred import Referred
from werkzeug.exceptions import BadRequest, NotFound
from app.models.expenses import PaymentTransaction
from app.models.doctor_category_rate import DoctorCategoryRate
from app.utils.timezone import to_local

def _to_float(value):
    if value is None:
        return 0.0
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except Exception:
        return 0.0

def get_expenses_report(branch_id: int, start_utc, end_utc, shift_ranges=None, user_id=None):
    try:
        q = (
            db.session.query(
                Expenses.expense_head_id.label("head_id"),
                Expense_head.name.label("head_name"),
                func.sum(Expenses.amount).label("total_amount")
            )
            .join(Expense_head, Expenses.expense_head_id == Expense_head.id)
            .filter(
                Expenses.branch_id == branch_id,
                Expenses.is_deleted == False
            )
        )

        if shift_ranges:
            shift_conditions = [and_(Expenses.created_at >= s, Expenses.created_at <= e) for s, e in shift_ranges]
            q = q.filter(or_(*shift_conditions))
            if user_id:
                q = q.filter(Expenses.created_by == user_id)
        else:
            q = q.filter(Expenses.created_at >= start_utc, Expenses.created_at <= end_utc)

        rows = q.group_by(Expenses.expense_head_id, Expense_head.name).all()

        return [
            {
                "head_id": r.head_id,
                "head_name": r.head_name,
                "total_amount": _to_float(r.total_amount)
            }
            for r in rows
        ]
    except SQLAlchemyError as e:
        raise e


def get_daily_films_report(branch_id: int, start_utc, end_utc, shift_ranges=None, user_id=None):
    try:
        # 1. Opening Stock (Before bounds)
        period_start = min([r[0] for r in shift_ranges]) if shift_ranges else start_utc
        
        before_query = (
            db.session.query(
                FilmInventoryTransaction.transaction_type,
                func.sum(FilmInventoryTransaction.quantity)
            )
            .filter(FilmInventoryTransaction.transaction_date < period_start)
            .filter(FilmInventoryTransaction.branch_id == branch_id)
            .group_by(FilmInventoryTransaction.transaction_type)
        )
        before_data = before_query.all()
        total_in_before = sum(q for t, q in before_data if t == "IN") or 0
        total_out_before = sum(q for t, q in before_data if t == "OUT") or 0
        film_start = total_in_before - total_out_before

        # 2. Today's Activity queries
        day_query = db.session.query(
            FilmInventoryTransaction.transaction_type,
            func.sum(FilmInventoryTransaction.quantity)
        ).filter(FilmInventoryTransaction.branch_id == branch_id)

        user_usage_query = db.session.query(func.sum(FilmInventoryTransaction.quantity)).filter(
            FilmInventoryTransaction.branch_id == branch_id,
            FilmInventoryTransaction.transaction_type == "OUT"
        )

        # Apply Time Bounds
        if shift_ranges:
            shift_conditions = [and_(FilmInventoryTransaction.transaction_date >= s, FilmInventoryTransaction.transaction_date <= e) for s, e in shift_ranges]
            day_query = day_query.filter(or_(*shift_conditions))
            user_usage_query = user_usage_query.filter(or_(*shift_conditions))
            if user_id:
                user_usage_query = user_usage_query.filter(FilmInventoryTransaction.handled_by == user_id)
        else:
            day_query = day_query.filter(FilmInventoryTransaction.transaction_date >= start_utc, FilmInventoryTransaction.transaction_date <= end_utc)
            user_usage_query = user_usage_query.filter(FilmInventoryTransaction.transaction_date >= start_utc, FilmInventoryTransaction.transaction_date <= end_utc)

        # Get results
        day_data_branch = day_query.group_by(FilmInventoryTransaction.transaction_type).all()
        in_today_branch = sum(q for t, q in day_data_branch if t == "IN") or 0
        out_today_branch = sum(q for t, q in day_data_branch if t == "OUT") or 0
        
        film_closing = film_start + in_today_branch - out_today_branch

        # User Usage Display
        displayed_usage = out_today_branch
        if user_id and shift_ranges:
            user_usage = user_usage_query.scalar() or 0
            displayed_usage = user_usage

        return {
            "film_start": int(film_start),
            "film_closing": int(film_closing),
            "film_use": int(displayed_usage),
            "film_added": int(in_today_branch) 
        }

    except Exception as e:
        print(f"Error in films report: {str(e)}")
        raise e
    

def get_daily_test_report(branch_id, start_utc, end_utc, shift_ranges=None, user_id=None, filters=None):
    try:
        query = (
            db.session.query(
                Test_registration.test_name,
                func.count(TestBookingDetails.id).label("total_count"),
                func.sum(TestBookingDetails.amount).label("total_amount")
            )
            .join(TestBooking, TestBookingDetails.booking_id == TestBooking.id)
            .join(Test_registration, TestBookingDetails.test_id == Test_registration.id)
            .filter(
                TestBooking.branch_id == branch_id,
                or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out == None)
            )
        )

        if filters and filters.get('category'):
            query = query.filter(Test_registration.category == filters['category'])

        if shift_ranges:
            shift_conditions = [and_(TestBooking.create_at >= s, TestBooking.create_at <= e) for s, e in shift_ranges]
            query = query.filter(or_(*shift_conditions))
            if user_id:
                query = query.filter(TestBooking.create_by == user_id)
        else:
            query = query.filter(TestBooking.create_at >= start_utc, TestBooking.create_at <= end_utc)

        rows = query.group_by(Test_registration.test_name).all()

        return [
            {
                "test_name": r.test_name,
                "count": r.total_count,
                "amount": _to_float(r.total_amount)
            }
            for r in rows
        ]
    except Exception as e:
        print(f"Error in daily test report: {str(e)}")
        raise e


def get_daily_summary(branch_id, start_utc, end_utc, shift_ranges=None, user_id=None):
    try:
        # 1. Update query to group by BOTH direction and transaction_type
        query = db.session.query(
            PaymentTransaction.direction,
            PaymentTransaction.transaction_type,
            func.sum(PaymentTransaction.amount).label("total")
        ).filter(PaymentTransaction.branch_id == branch_id)

        if shift_ranges:
            shift_conditions = [and_(PaymentTransaction.payment_date >= s, PaymentTransaction.payment_date <= e) for s, e in shift_ranges]
            query = query.filter(or_(*shift_conditions))
            if user_id:
                query = query.filter(PaymentTransaction.created_by == user_id)
        else:
            query = query.filter(PaymentTransaction.payment_date >= start_utc, PaymentTransaction.payment_date <= end_utc)

        results = query.group_by(PaymentTransaction.direction, PaymentTransaction.transaction_type).all()
        
        # 2. Add new granular keys for the frontend
        summary = {
            "regular_income": 0.0,          # Money from native tests & dues
            "transferred_held_cash": 0.0,   # Money kept from Transferred-Out cases
            "total_income": 0.0,            # Combined Total IN cash
            "total_expense": 0.0,           # Combined Total OUT cash
            "net_cash": 0.0                 # Exact Physical Drawer Balance
        }

        # 3. Safely map the cash buckets
        for direction, trans_type, total in results:
            val = _to_float(total)
            if direction == 'IN':
                if trans_type == 'TransferOut_Held':
                    summary["transferred_held_cash"] += val
                else:
                    summary["regular_income"] += val
                    
                summary["total_income"] += val
            elif direction == 'OUT':
                summary["total_expense"] += val
                
        summary["net_cash"] = summary["total_income"] - summary["total_expense"]
        
        return summary
    except Exception as e:
        print(f"Error in daily summary: {str(e)}")
        raise e


def get_due_clearance_report(branch_id, start_utc, end_utc, shift_ranges=None, user_id=None):
    try:
        query = (
            db.session.query(
                PaymentTransaction.amount,
                PaymentTransaction.payment_type,
                PaymentTransaction.payment_date,  
                TestBooking.patient_name,
                TestBooking.mr_no,
                User.name.label("collected_by")
            )
            .join(TestBooking, PaymentTransaction.booking_id == TestBooking.id)
            .join(User, PaymentTransaction.created_by == User.id)
            .filter(
                PaymentTransaction.branch_id == branch_id,
                PaymentTransaction.transaction_type == 'DueClearance'
            )
        )

        if shift_ranges:
            shift_conditions = [and_(PaymentTransaction.payment_date >= s, PaymentTransaction.payment_date <= e) for s, e in shift_ranges]
            query = query.filter(or_(*shift_conditions))
            if user_id:
                query = query.filter(PaymentTransaction.created_by == user_id)
        else:
            query = query.filter(PaymentTransaction.payment_date >= start_utc, PaymentTransaction.payment_date <= end_utc)

        # Get user's local timezone for display mapping (assuming frontend wants to see PKT format on receipt display)
        # Note: Frontend handles UTC to Local mapping best, but we'll leave strftime formatted here
        rows = query.all()

        return [
            {
                "patient_name": r.patient_name,
                "mr_no": r.mr_no,
                "amount": _to_float(r.amount),
                "type": r.payment_type,
                "time": to_local(r.payment_date, "%Y-%m-%d %I:%M:%S %p"),
                "collected_by": r.collected_by
            }
            for r in rows
        ]
    except Exception as e:
        print(f"Error in due clearance report: {str(e)}")
        raise e
  
def assign_bookings_to_doctor(bookings_payload, doctor_id, assigned_by, branch_id):
  
    doctor_id_str = str(doctor_id)
    target_booking_ids = [str(item['booking_id']) for item in bookings_payload]
    existing_records = db.session.query(
        DoctorReportingdetails.booking_id, 
        DoctorReportingdetails.test_id
    ).filter(
        DoctorReportingdetails.doctor_id == doctor_id_str,
        DoctorReportingdetails.is_active.is_(True),
        DoctorReportingdetails.status.in_(["Pending", "Reported"]),
        DoctorReportingdetails.booking_id.in_(target_booking_ids)
    ).all()

    # 3. Create a set of (booking_id, test_id) tuples for fast lookup
    # e.g., {('13', 2), ('13', 5), ('14', 23)}
    existing_combinations = {(row.booking_id, row.test_id) for row in existing_records}

    assigned_count = 0
    newly_assigned_pairs = []

    # 4. Nested Loop: Booking -> Test IDs
    from app.models.test_booking_details import TestBookingDetails
    from sqlalchemy import or_
    for item in bookings_payload:
        b_id = str(item['booking_id'])
        t_ids = item.get('test_ids', []) # Get list, default to empty

        for t_id in t_ids:
            # Ensure t_id is an integer
            t_id_int = int(t_id)

            # Enforce pending-only rule: skip tests whose film is already issued
            detail = TestBookingDetails.query.filter(
                TestBookingDetails.booking_id == int(b_id),
                or_(TestBookingDetails.test_id == t_id_int, TestBookingDetails.id == t_id_int),
            ).first()
            if detail and detail.film_issued:
                continue

            # Check if this specific Booking+Test combination exists
            if (b_id, t_id_int) not in existing_combinations:
                new_record = DoctorReportingdetails(
                    booking_id=b_id,
                    test_id=t_id_int,  # Saving the specific Test ID
                    doctor_id=doctor_id_str,
                    branch_id=branch_id,
                    assign_by=assigned_by,
                    status="Pending"
                )
                db.session.add(new_record)
                assigned_count += 1
                newly_assigned_pairs.append((b_id, t_id_int))
                
                # Update our local set so we don't add the same one twice in this loop
                existing_combinations.add((b_id, t_id_int))

    # 5. Commit
    if assigned_count > 0:
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            print(f"Error committing to DB: {e}")
            raise e

    return assigned_count, newly_assigned_pairs

def get_doctor_assigned_reports_service(branch_id=None, status=None, from_date=None, to_date=None, date_by="assigned"):
    try:
        # --- 1. NEW LOGIC: Use Shift Bounds ---
        start_utc = None
        end_utc = None

        if from_date and to_date:
            # Use the helper function to get precise UTC bounds for the 8 AM - 4 AM shift
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id)
        elif from_date or to_date:
            return {"status": "error", "message": "Both from_date and to_date are required for date filtering."}

        # --- 2. Setup Aliases ---
        DoctorUser = aliased(User)   # Alias for "Assign To"
        AssignerUser = aliased(User) # Alias for "Assign By"

        # --- 3. Build Base Query ---
        query = db.session.query(
            DoctorReportingdetails.booking_id,
            DoctorReportingdetails.test_id,
            Test_registration.test_name.label("test_name"),
            DoctorReportingdetails.status,
            DoctorUser.name.label("doctor_name"),    
            AssignerUser.name.label("assign_by"),    
            DoctorReportingdetails.report_at.label("assigned_at"),
            DoctorReportingdetails.report_details_id,
            DoctorReportingdetails.id.label("reported_id"),
            DoctorReportData.created_at.label("reported_created_at"),
            DoctorReportData.report_file_url.label("report_file_url"),
            DoctorReportData.report_file_name.label("report_file_name"),
            
            # Patient Details
            TestBooking.due_amount.label("booking_balance"),
            TestBooking.patient_name,
            TestBooking.age,
            TestBooking.gender,
            TestBooking.contact_no,
            TestBooking.is_transferred_in,
            TestBooking.transferred_from_booking_id
        ).join(
            Test_registration, DoctorReportingdetails.test_id == Test_registration.id
        ).join(
            TestBooking, TestBooking.id == cast(DoctorReportingdetails.booking_id, Integer)
        ).join(
            DoctorUser, cast(DoctorReportingdetails.doctor_id, Integer) == DoctorUser.id
        ).outerjoin(
            AssignerUser, DoctorReportingdetails.assign_by == AssignerUser.id
        ).outerjoin(
            DoctorReportData, DoctorReportData.id == DoctorReportingdetails.report_details_id
        )

        # --- 4. Filters ---
        if branch_id:
            query = query.filter(DoctorReportingdetails.branch_id == branch_id)

        if status:
            if isinstance(status, (list, tuple)):
                query = query.filter(DoctorReportingdetails.status.in_(status))
            else:
                query = query.filter(DoctorReportingdetails.status == status)

        # --- APPLY UTC BOUNDS HERE ---
        if date_by == "reported":
            query = query.filter(DoctorReportingdetails.status == "Reported")
            if start_utc and end_utc:
                query = query.filter(DoctorReportData.created_at.between(start_utc, end_utc))
            results = query.order_by(DoctorReportData.created_at.desc()).all()
        else:
            if start_utc and end_utc:
                query = query.filter(DoctorReportingdetails.report_at.between(start_utc, end_utc))
            results = query.order_by(DoctorReportingdetails.report_at.desc()).all()

        response_data = []
        for row in results:
            disp_bid = row.transferred_from_booking_id if (row.is_transferred_in and row.transferred_from_booking_id) else row.booking_id
            response_data.append({
                "booking_id": row.booking_id,
                "display_booking_id": disp_bid,
                "is_transferred_in": bool(row.is_transferred_in),
                "test_id": row.test_id,
                "test_name": row.test_name,
                "status": row.status,
                "assign_to": row.doctor_name,
                "assign_by": row.assign_by if row.assign_by else "System",
                "assigned_at": to_local(row.assigned_at, '%Y-%m-%d %I:%M:%S %p') if row.assigned_at else None,
                "reported_at": to_local(row.reported_created_at, '%d-%b-%Y %I:%M %p') if row.reported_created_at else None,
                "report_file_url": row.report_file_url,
                "report_file_name": row.report_file_name,
                "report_details_id": row.report_details_id,
                "id": row.reported_id,
                
                # Pass Data to Frontend
                "balance": float(row.booking_balance or 0),
                "patient_name": row.patient_name,
                "age": row.age,
                "gender": row.gender,
                "contact_no": row.contact_no
            })

        return response_data, 200

    except Exception as e:
        print(f"Error fetching assigned reports: {str(e)}")
        return {
            "status": "error",
            "message": str(e)
        }
# --- NEW FUNCTION TO DELETE ASSIGNMENT ---
def delete_doctor_assignment(assignment_id):
    try:
        record = DoctorReportingdetails.query.get(assignment_id)
        if not record:
            return {"error": "Assignment not found"}, 404
        
        # Optional: Prevent deleting if already reported (Uncomment if needed)
        # if record.status == 'Reported':
        #     return {"error": "Cannot delete a reported assignment"}, 400

        db.session.delete(record)
        db.session.commit()
        return {"message": "Assignment request deleted successfully"}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500    
def _get_booking_zip_files_map(booking_ids):
    """Return {booking_id_int: [{'url': ..., 'name': ...}]} for ZIP/archive attachments."""
    if not booking_ids:
        return {}
    from app.models.test_booking import TechnicianBookingMedia
    clean_ids = []
    for bid in booking_ids:
        try:
            clean_ids.append(int(bid))
        except (TypeError, ValueError):
            pass
    if not clean_ids:
        return {}

    rows = (
        TechnicianBookingMedia.query
        .filter(TechnicianBookingMedia.booking_id.in_(clean_ids))
        .order_by(TechnicianBookingMedia.uploaded_at.desc(), TechnicianBookingMedia.id.desc())
        .all()
    )
    zip_map = {}
    for m in rows:
        fname = (m.file_name or "").lower()
        fmime = (m.file_mime_type or "").lower()
        is_archive = (
            fname.endswith((".zip", ".rar", ".7z", ".tar", ".gz"))
            or any(k in fmime for k in ("zip", "rar", "7z", "compressed"))
        )
        if is_archive and m.file_url:
            zip_map.setdefault(int(m.booking_id), []).append({
                "url": m.file_url,
                "name": m.file_name or "scan.zip",
            })
    return zip_map


def get_doctor_pending_bookings(doctor_id):
    doctor_id_str = str(doctor_id)
    results = (
        db.session.query(
            DoctorReportingdetails,
            TestBooking,
            User,
            Test_registration.test_name,  # Select the specific test name
            Referred.name.label("referred_by")
        )
        .join(TestBooking, TestBooking.id == cast(DoctorReportingdetails.booking_id, Integer))
        .join(User, User.id == DoctorReportingdetails.assign_by)
        .join(Test_registration, Test_registration.id == DoctorReportingdetails.test_id) # Direct Link
        .outerjoin(Referred, and_(Referred.id == TestBooking.referred_dr, Referred.is_doctor == True))
        .filter(
            DoctorReportingdetails.doctor_id == doctor_id_str,
            DoctorReportingdetails.is_active.is_(True),
            DoctorReportingdetails.status == "Pending"
        )
        .order_by(DoctorReportingdetails.report_at.desc())
        .all()
    )

    zip_map = _get_booking_zip_files_map([dr_detail.booking_id for dr_detail, _, _, _, _ in results])
    output = []
    seen_pending_pairs = set()
    
    # Unpack the 5 items returned by the query
    for dr_detail, booking, user, test_name, referred_by in results:
        pair_key = (str(dr_detail.booking_id), int(dr_detail.test_id))
        if pair_key in seen_pending_pairs:
            continue
        seen_pending_pairs.add(pair_key)
        b_int = int(dr_detail.booking_id) if str(dr_detail.booking_id).isdigit() else None
        output.append({
            "reporting_id": dr_detail.id,
            "booking_id": dr_detail.booking_id,
            "display_booking_id": booking.display_id,
            "is_transferred_in": bool(booking.is_transferred_in),
            "status": dr_detail.status,
            "assigned_by": user.name,
            "assigned_at": to_local(dr_detail.report_at, "%Y-%m-%d %H:%M:%S") if dr_detail.report_at else None,
            "assigned_at_display": to_local(dr_detail.report_at, "%d-%b-%Y %I:%M %p") if dr_detail.report_at else None,
            "scan_date": to_local(booking.tech_done_at or booking.create_at, "%d-%b-%Y") if (booking.tech_done_at or booking.create_at) else "",
            "patient_name": booking.patient_name,
            "mr_no": booking.mr_no,
            "contact_no": booking.contact_no or "",
            "age": booking.age,
            "age_unit": booking.age_unit or "Years",
            "gender": booking.gender,
            "technician_comments": booking.technician_comments,
            "zip_files": zip_map.get(b_int, []) if b_int is not None else [],
            "test_name": test_name, # The specific name for this assigned row
            "test_id": dr_detail.test_id,
            "referred_by": referred_by or "Self"
        })

    return output

def get_doctor_reported_bookings(doctor_id):
    doctor_id_str = str(doctor_id)

    records = (
        db.session.query(DoctorReportData,DoctorReportingdetails,Test_registration,User,TestBooking)
        .join(DoctorReportingdetails,DoctorReportingdetails.report_details_id == DoctorReportData.id)
        .join(Test_registration, Test_registration.id == cast(DoctorReportData.test_id, Integer))
        .join(User,User.id == DoctorReportingdetails.assign_by)
        .outerjoin(TestBooking, TestBooking.id == cast(DoctorReportingdetails.booking_id, Integer))
        .filter(DoctorReportingdetails.doctor_id == doctor_id_str,DoctorReportingdetails.status == "Reported",DoctorReportingdetails.is_active.is_(True))
        .all()
    )

    zip_map = _get_booking_zip_files_map([details.booking_id for _, details, _, _, _ in records])
    result = []

    for report, details, test, user, booking in records:
        b_int = int(details.booking_id) if str(details.booking_id).isdigit() else None

        result.append({
            "booking_id": details.booking_id,
            "display_booking_id": booking.display_id if booking else details.booking_id,
            "is_transferred_in": bool(booking.is_transferred_in) if booking else False,
            "status": details.status,
            "report_details_id": details.report_details_id,

            "patient_name": report.patient_name,
            "contact_no": (booking.contact_no if booking else "") or "",
            "gender": report.gender,
            "age": report.age,
            "age_unit": "Years",  # DoctorReportData doesn't store age_unit; default safe

            "assigned_by": user.name if hasattr(user, "name") else None,
            "assigned_at": to_local(details.report_at, "%Y-%m-%d %H:%M:%S") if details.report_at else None,
            "assigned_at_display": to_local(details.report_at, "%d-%b-%Y %I:%M %p") if details.report_at else None,
            "reported_at": to_local(report.created_at, "%Y-%m-%d %H:%M:%S") if report.created_at else None,
            "reported_at_display": to_local(report.created_at, "%d-%b-%Y %I:%M %p") if report.created_at else None,
            "scan_date": to_local(booking.tech_done_at or booking.create_at, "%d-%b-%Y") if (booking and (booking.tech_done_at or booking.create_at)) else "",
            "reporting_date": to_local(report.created_at, "%d-%b-%Y") if report.created_at else "",
            "zip_files": zip_map.get(b_int, []) if b_int is not None else [],

            "tests": {
                "test_id": test.id,
                "test_name": test.test_name
            }
        })

    return result

def decline_doctor_assignment(reporting_id, doctor_id):
    try:
        doctor_id_str = str(doctor_id)
        
        # 1. Find the specific assignment record
        record = DoctorReportingdetails.query.filter_by(
            id=reporting_id, 
            doctor_id=doctor_id_str,
            status="Pending"
        ).first()

        if not record:
            return False

        # 2. Update status
        record.status = "Declined"
        
        # 3. Commit
        db.session.commit()
        return True

    except Exception as e:
        db.session.rollback()
        raise e

def validate_required(data, fields):
    missing = [f for f in fields if not data.get(f)]
    if missing:
        raise BadRequest(f"Missing required fields: {', '.join(missing)}")

# ... (imports)

# 1. Update save_doctor_report
def save_doctor_report(data, user_id):

    # Required fields
    validate_required(data, [
        "booking_id", "doctor_id",
        "patient_name", "gender",
        "age", "test_id"
    ])

    booking_id = data["booking_id"]
    doctor_id = data["doctor_id"]

    dr_details = DoctorReportingdetails.query.filter(
        DoctorReportingdetails.booking_id == booking_id,
        DoctorReportingdetails.doctor_id == doctor_id,
        DoctorReportingdetails.is_active.is_(True)
    ).first()

    if not dr_details:
        raise NotFound("No active doctor reporting record found.")

    now = datetime.now(timezone.utc)

    report = DoctorReportData(
        patient_name=data["patient_name"],
        gender=data["gender"],
        age=data["age"],
        referred_doctor=data.get("referred_doctor"),
        test_id=data["test_id"],
        booking_id=booking_id,
        clinical_info=data.get("clinical_info"),
        scanning_protocols=data.get("scanning_protocols"),
        findings=data.get("findings"),
        incidental_findings=data.get("incidental_findings"), # <--- NEW
        conclusion=data.get("conclusion"),
        created_by=user_id,
        updated_by=user_id,
        created_at=now,
        updated_at=now
    )

    db.session.add(report)
    db.session.flush()

    # Update reporting details
    dr_details.status = "Reported"
    dr_details.report_details_id = report.id
    dr_details.report_at = now
    dr_details.assign_by = user_id

    db.session.commit()

    return {
        "message": "Report saved successfully.",
        "report_id": report.id
    }

# 2. Update get_doctor_report_by_id
def get_doctor_report_by_id(report_id):
    # ... (Keep the query logic the same) ...
    report = (
        db.session.query(DoctorReportData, Test_registration.test_name, DoctorReportingdetails.report_at, User, TestBooking)
        .join(Test_registration, Test_registration.id == DoctorReportData.test_id)
        .join(DoctorReportingdetails, and_(DoctorReportingdetails.report_details_id == DoctorReportData.id, DoctorReportingdetails.is_active.is_(True)))
        .join(User, User.id == cast(DoctorReportingdetails.doctor_id, Integer))
        .outerjoin(TestBooking, TestBooking.id == cast(DoctorReportData.booking_id, Integer))
        .filter(DoctorReportData.id == report_id)
        .first()
    )

    if not report:
        raise NotFound("Report not found.")

    # Unpack the results
    report_obj, test_name, assigned_at, doctor_user, booking_obj = report

    return {
        "id": report_obj.id,
        "patient_name": report_obj.patient_name,
        "gender": report_obj.gender,
        "age": report_obj.age,
        "referred_doctor": report_obj.referred_doctor,

        "test_id": report_obj.test_id,
        "test_name": test_name,

        "booking_id": report_obj.booking_id,
        "display_booking_id": booking_obj.display_id if booking_obj else report_obj.booking_id,
        
        # Text fields
        "clinical_info": report_obj.clinical_info,
        "scanning_protocols": report_obj.scanning_protocols,
        "findings": report_obj.findings,
        "incidental_findings": report_obj.incidental_findings, 
        "conclusion": report_obj.conclusion,

        # --- ADD THESE 4 NEW LINES FOR FILE SUPPORT ---
        "report_file_url": getattr(report_obj, 'report_file_url', None),
        "report_file_name": getattr(report_obj, 'report_file_name', None),
        "file_mime_type": getattr(report_obj, 'file_mime_type', None),
        "file_size_bytes": getattr(report_obj, 'file_size_bytes', None),
        # ----------------------------------------------

        # Tracking fields
        "assigned_at": to_local(assigned_at, "%Y-%m-%d %H:%M:%S") if assigned_at else None,
        "reported_at": to_local(report_obj.created_at, "%Y-%m-%d %H:%M:%S") if report_obj.created_at else None,
        "reporting_date_formatted": to_local(report_obj.created_at, "%d-%m-%Y") if report_obj.created_at else "-",
        "examination_date_formatted": (
            to_local(booking_obj.tech_done_at or booking_obj.create_at, "%d-%m-%Y")
            if booking_obj and (booking_obj.tech_done_at or booking_obj.create_at)
            else (to_local(assigned_at, "%d-%m-%Y") if assigned_at else "-")
        ),

        "created_by": report_obj.created_by,
        "updated_by": report_obj.updated_by,
        "created_at": to_local(report_obj.created_at, "%Y-%m-%d %H:%M:%S") if report_obj.created_at else None,
        "updated_at": to_local(report_obj.updated_at, "%Y-%m-%d %H:%M:%S") if report_obj.updated_at else None,
        "doctor_signature": doctor_user.signature_data if hasattr(doctor_user, 'signature_data') else None
    }


def update_doctor_report(report_id, data, user_id):

    # Fetch existing report
    report = DoctorReportData.query.get(report_id)
    if not report:
        raise NotFound("Report not found.")

    # Allowed fields for update (updated list)
    update_fields = {
        "patient_name",
        "gender",
        "age",
        "referred_doctor",
        "test_id",
        "clinical_info",
        "scanning_protocols",
        "findings",
        "incidental_findings",  # <--- Add this comma
        "conclusion"
    }

    # Apply provided fields
    for field in update_fields:
        if field in data:
            setattr(report, field, data[field])

    now = datetime.now(timezone.utc)
    report.updated_by = user_id
    report.updated_at = now

    # Update timestamp on doctor reporting details
    dr_details = DoctorReportingdetails.query.filter_by(
        report_details_id=report_id
    ).first()

    if dr_details:
        dr_details.report_at = now

    db.session.commit()

    return {
        "message": "Report updated successfully.",
        "report_id": report_id
    }

def get_radiologist_performance_data(doctor_id, start_date_str=None, end_date_str=None):
    from_date = datetime.strptime(start_date_str, "%Y-%m-%d")
    to_date = datetime.strptime(end_date_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)

    query = db.session.query(
        func.date(DoctorReportingdetails.report_at).label('report_date'),
        User.name.label('radiologist_name'),
        Test_registration.category,
        DoctorReportingdetails.status,
        TestBookingDetails.no_of_films,
        # Per-radiologist, per-category rate from DoctorCategoryRate
        db.session.query(DoctorCategoryRate.rate)
            .filter(
                DoctorCategoryRate.doctor_id == cast(DoctorReportingdetails.doctor_id, Integer),
                DoctorCategoryRate.category == Test_registration.category
            )
            .correlate(DoctorReportingdetails, Test_registration)
            .scalar_subquery()
            .label("report_charges")
    ).select_from(DoctorReportingdetails)\
    .join(User, cast(User.id, String) == DoctorReportingdetails.doctor_id)\
    .join(Test_registration, Test_registration.id == DoctorReportingdetails.test_id)\
    .outerjoin(TestBookingDetails, 
        (cast(TestBookingDetails.booking_id, String) == DoctorReportingdetails.booking_id) & 
        (TestBookingDetails.test_id == DoctorReportingdetails.test_id)
    ).filter(
        DoctorReportingdetails.doctor_id == str(doctor_id), 
        DoctorReportingdetails.report_at >= from_date,
        DoctorReportingdetails.report_at <= to_date
    )

    results = query.all()

    # --- Python Data Aggregation (Pivot Logic) ---
    grouped_data = {}

    for row in results:
        date_str = str(row.report_date)
        doctor = row.radiologist_name
        category = row.category if row.category in CATEGORY_CHOICES else "Other"

        key = (date_str, doctor)

        if key not in grouped_data:
            grouped_data[key] = {
                "date": date_str,
                "radiologist_name": doctor,
                "tests_counts": {"Contrast": 0, "Full Study": 0, "Screening": 0, "Other": 0},
                "total_tests": 0,
                "reports_made": 0,
                "films_issued": 0,
                "total_revenue": 0.0,
                "rate_missing": False
            }

        # Count the category
        grouped_data[key]["tests_counts"][category] += 1
        grouped_data[key]["total_tests"] += 1

        if row.status == "Reported":
            grouped_data[key]["reports_made"] += 1
            if row.report_charges is None:
                # Rate row absent in DoctorCategoryRate — flag for frontend warning
                grouped_data[key]["rate_missing"] = True
            else:
                # Charge accrues only for completed reports, at that report's category rate
                grouped_data[key]["total_revenue"] += float(row.report_charges)

        if row.no_of_films:
            grouped_data[key]["films_issued"] += row.no_of_films

    final_report = []
    sorted_keys = sorted(grouped_data.keys(), key=lambda x: x[0])

    for index, key in enumerate(sorted_keys, 1):
        data = grouped_data[key]
        
        # Create a breakdown string with prices if needed, or just counts
        # Current logic just sends counts: {"MRI": 2, "CT": 1}
        
        final_report.append({
            "s_no": index,
            "date": data["date"],
            "radiologist_name": data["radiologist_name"],
            "test_breakdown": dict(data["tests_counts"]),
            "total_tests": data["total_tests"],
            "reports_made": data["reports_made"],
            "films_issued": data["films_issued"],
            "report_charges": round(data["total_revenue"], 2),
            "rate_missing": data["rate_missing"]
        })

    return final_report

def save_doctor_report(data, user_id):
    """Creates a new report record from either an in-portal rich-text report or an uploaded R2 file."""
    is_rich_text = (data.get("report_mode") == "rich_text") or bool(data.get("report_html"))

    if is_rich_text:
        required_fields = ["booking_id", "doctor_id", "patient_name", "gender", "age", "test_id", "report_html"]
    else:
        required_fields = ["booking_id", "doctor_id", "patient_name", "gender", "age", "test_id", "report_file_url", "report_file_name"]

    missing = [f for f in required_fields if not data.get(f)]
    if missing:
        raise BadRequest(f"Missing required fields: {', '.join(missing)}")

    booking_id = data["booking_id"]
    doctor_id = data["doctor_id"]
    test_id_int = int(data["test_id"])

    # 2. Verify Assignment (match exact test_id first for multi-test bookings)
    dr_details = DoctorReportingdetails.query.filter(
        DoctorReportingdetails.booking_id == str(booking_id),
        DoctorReportingdetails.doctor_id == str(doctor_id),
        DoctorReportingdetails.test_id == test_id_int,
        DoctorReportingdetails.is_active.is_(True),
        DoctorReportingdetails.status == "Pending"
    ).first()
    if not dr_details:
        dr_details = DoctorReportingdetails.query.filter(
            DoctorReportingdetails.booking_id == str(booking_id),
            DoctorReportingdetails.doctor_id == str(doctor_id),
            DoctorReportingdetails.is_active.is_(True),
            DoctorReportingdetails.status == "Pending"
        ).first()

    if not dr_details:
        raise NotFound("No active pending assignment found for this booking and doctor.")

    now = datetime.now(timezone.utc)

    clean_html = None
    disclaimer_flag = None
    if is_rich_text:
        clean_html = sanitize_report_html(data.get("report_html") or "")
        if not re.sub(r"<[^>]+>", "", clean_html).strip():
            raise BadRequest("Report text cannot be empty.")
        disclaimer_flag = _encode_rich_flags(
            bool(data.get("show_screening_disclaimer")),
            bool(data.get("show_auto_header", True)),
            bool(data.get("show_signature", True)),
        )

    # 3. Save Report Data
    report = DoctorReportData(
        patient_name=data["patient_name"],
        gender=data["gender"],
        age=int(data["age"]),
        referred_doctor=data.get("referred_doctor"),
        test_id=test_id_int,
        booking_id=str(booking_id),

        # Cloud Media Fields (None for in-portal rich-text reports)
        report_file_url=None if is_rich_text else data["report_file_url"],
        report_file_name=None if is_rich_text else data["report_file_name"],
        file_mime_type="text/html" if is_rich_text else data.get("file_mime_type"),
        file_size_bytes=len(clean_html.encode("utf-8")) if is_rich_text else data.get("file_size_bytes"),

        # Text / Rich HTML fields
        clinical_info=data.get("clinical_info"),
        scanning_protocols=disclaimer_flag if is_rich_text else data.get("scanning_protocols"),
        findings=clean_html if is_rich_text else data.get("findings"),
        conclusion=data.get("conclusion"),

        created_by=user_id,
        updated_by=user_id,
        created_at=now,
        updated_at=now
    )

    db.session.add(report)
    db.session.flush()  # Get report.id

    # 4. Update Assignment Status
    dr_details.status = "Reported"
    dr_details.report_details_id = report.id
    dr_details.report_at = now
    dr_details.assign_by = user_id

    db.session.commit()

    return {
        "message": "Report saved successfully.",
        "report_id": report.id,
        "file_url": report.report_file_url
    }

def update_doctor_report(report_id, data, user_id):
    """Updates an existing report (either rich-text HTML or replacement cloud file)."""
    report = DoctorReportData.query.get(report_id)
    if not report:
        raise NotFound("Report not found.")

    is_rich_text = (data.get("report_mode") == "rich_text") or ("report_html" in data and data.get("report_html") is not None)
    if is_rich_text:
        clean_html = sanitize_report_html(data.get("report_html") or "")
        if not re.sub(r"<[^>]+>", "", clean_html).strip():
            raise BadRequest("Report text cannot be empty.")
        report.findings = clean_html
        report.file_mime_type = "text/html"
        report.file_size_bytes = len(clean_html.encode("utf-8"))
        report.report_file_url = None
        report.report_file_name = None
        if "show_screening_disclaimer" in data or "show_auto_header" in data or "show_signature" in data:
            cur_flags = {x.strip() for x in (report.scanning_protocols or "").split(",") if x.strip()}
            disc = bool(data["show_screening_disclaimer"]) if "show_screening_disclaimer" in data else ("screening_disclaimer" in cur_flags)
            auto_hdr = bool(data["show_auto_header"]) if "show_auto_header" in data else ("no_auto_header" not in cur_flags)
            sig_on = bool(data["show_signature"]) if "show_signature" in data else ("no_signature" not in cur_flags)
            report.scanning_protocols = _encode_rich_flags(disc, auto_hdr, sig_on)
    else:
        updateable_fields = {
            "patient_name", "gender", "age", "referred_doctor",
            "clinical_info", "findings", "conclusion",
            "report_file_url", "report_file_name", "file_mime_type", "file_size_bytes"
        }
        for field in updateable_fields:
            if field in data:
                setattr(report, field, data[field])

    now = datetime.now(timezone.utc)
    report.updated_by = user_id
    report.updated_at = now

    db.session.commit()

    return {"message": "Report updated successfully.", "report_id": report_id}


# ---------------------------------------------------------------------------
# Monthly Commission Sheet
# ---------------------------------------------------------------------------
def get_monthly_commission_sheet(branch_id, month_str):
    """
    Return commission-sheet rows for a given branch and calendar month.

    Parameters
    ----------
    branch_id : int
    month_str : str  – "YYYY-MM"  (e.g. "2026-07")

    Returns
    -------
    (list[dict], int)  –  (rows, http_status_code)

    Row keys
    --------
    s_no, date, patient_name, ref_by_dr, investigations,
    charges, grand_total, cut_incentive
    """
    try:
        # ── 1. Parse month boundaries ─────────────────────────────────────
        try:
            month_start = datetime.strptime(month_str, "%Y-%m")
        except (ValueError, TypeError):
            return {"error": "Invalid month format. Use YYYY-MM."}, 400

        # Calendar-month end: first second of the *next* month, exclusive
        if month_start.month == 12:
            month_end = month_start.replace(year=month_start.year + 1, month=1, day=1)
        else:
            month_end = month_start.replace(month=month_start.month + 1, day=1)

        # ── 2. Alias Referred twice: once for referred_dr, once for referred_non_dr ──
        ReferredDr    = aliased(Referred)
        ReferredNonDr = aliased(Referred)

        from app.models.referred import ReferralShare  # local import to avoid circular deps

        # ── 3. Main query ─────────────────────────────────────────────────
        rows = (
            db.session.query(
                TestBooking,
                ReferredDr.name.label("ref_dr_name"),
                ReferredNonDr.name.label("ref_non_dr_name"),
                ReferralShare.share_amount.label("cut_incentive"),
            )
            .outerjoin(
                ReferredDr,
                and_(
                    TestBooking.referred_dr != None,       # noqa: E711
                    ReferredDr.id == TestBooking.referred_dr,
                )
            )
            .outerjoin(
                ReferredNonDr,
                and_(
                    TestBooking.referred_dr == None,       # noqa: E711
                    ReferredNonDr.id == TestBooking.referred_non_dr,
                )
            )
            .outerjoin(
                ReferralShare,
                ReferralShare.booking_id == TestBooking.id,
            )
            .filter(
                TestBooking.branch_id == int(branch_id),
                TestBooking.create_at >= month_start,
                TestBooking.create_at < month_end,
            )
            .order_by(TestBooking.create_at.asc())
            .all()
        )

        # ── 4. Build output rows ──────────────────────────────────────────
        data = []
        for idx, (booking, ref_dr_name, ref_non_dr_name, cut_incentive) in enumerate(rows, start=1):
            # 4a. Investigations: fetch test names via TestBookingDetails
            try:
                test_names = [
                    t[0]
                    for t in db.session.query(Test_registration.test_name)
                    .join(
                        TestBookingDetails,
                        Test_registration.id == TestBookingDetails.test_id,
                    )
                    .filter(TestBookingDetails.booking_id == booking.id)
                    .all()
                ]
            except Exception:
                test_names = []

            investigations = " / ".join(test_names) if test_names else ""

            # 4b. Referring doctor name: prefer referred_dr, fallback to referred_non_dr
            ref_by_dr = ref_dr_name or ref_non_dr_name or ""

            # 4c. Cut incentive: blank string when 0 or null
            if cut_incentive and float(cut_incentive) != 0:
                cut_incentive_val = float(cut_incentive)
            else:
                cut_incentive_val = ""

            net = _to_float(booking.net_receivable)

            data.append({
                "s_no":          idx,
                "date":          to_local(booking.create_at, "%d-%b-%Y")
                                 if booking.create_at else "",
                "patient_name":  booking.patient_name or "",
                "ref_by_dr":     ref_by_dr,
                "investigations": investigations,
                "charges":       net,
                "grand_total":   net,
                "cut_incentive": cut_incentive_val,
            })

        return data, 200

    except Exception as exc:
        print(f"Error in monthly_commission_sheet: {str(exc)}")
        return {"error": str(exc)}, 500


def get_doctor_reporting_logs(doctor_id, start_date_str=None, end_date_str=None):
    """
    Category-pivoted doctor reporting log (mirrors get_radiologist_performance_data).
    Returns one row per day with counts broken down by CATEGORY_CHOICES
    (Contrast, Full Study, Screening, Other) plus summary totals.
    """
    from_date = datetime.strptime(start_date_str, "%Y-%m-%d")
    to_date = datetime.strptime(end_date_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)

    # 1. Assigned cases pivoted by category
    query = db.session.query(
        func.date(DoctorReportingdetails.report_at).label('report_date'),
        User.name.label('radiologist_name'),
        Test_registration.category,
        DoctorReportingdetails.status,
        TestBookingDetails.no_of_films
    ).select_from(DoctorReportingdetails)\
    .join(User, cast(User.id, String) == DoctorReportingdetails.doctor_id)\
    .join(Test_registration, Test_registration.id == DoctorReportingdetails.test_id)\
    .outerjoin(TestBookingDetails,
        (cast(TestBookingDetails.booking_id, String) == DoctorReportingdetails.booking_id) &
        (TestBookingDetails.test_id == DoctorReportingdetails.test_id)
    ).filter(
        DoctorReportingdetails.doctor_id == str(doctor_id),
        DoctorReportingdetails.report_at >= from_date,
        DoctorReportingdetails.report_at <= to_date
    )
    results = query.all()

    grouped = {}
    for row in results:
        date_str = str(row.report_date)
        key = date_str
        if key not in grouped:
            grouped[key] = {
                "date": date_str,
                "radiologist_name": row.radiologist_name,
                "Contrast": 0,
                "Full Study": 0,
                "Screening": 0,
                "Other": 0,
                "total_case": 0,
                "films_issued": 0,
                "reports_made": 0,
                "not_sent": 0
            }
        cat = row.category if row.category in CATEGORY_CHOICES else "Other"
        grouped[key][cat] += 1
        grouped[key]["total_case"] += 1
        if row.no_of_films:
            grouped[key]["films_issued"] += row.no_of_films
        if row.status == "Reported":
            grouped[key]["reports_made"] += 1

    # 2. "Case Not Sent to Dr" = booking tests in this date range never assigned to ANY doctor
    not_sent_q = db.session.query(
        func.date(TestBooking.create_at).label('d'),
        func.count(TestBookingDetails.id)
    ).select_from(TestBookingDetails)\
    .join(TestBooking, TestBooking.id == TestBookingDetails.booking_id)\
    .outerjoin(DoctorReportingdetails,
        (DoctorReportingdetails.booking_id == cast(TestBooking.id, String)) &
        (DoctorReportingdetails.test_id == TestBookingDetails.test_id)
    ).filter(
        TestBooking.create_at >= from_date,
        TestBooking.create_at <= to_date,
        DoctorReportingdetails.id.is_(None)
    ).group_by(func.date(TestBooking.create_at)).all()

    not_sent_map = {str(d): c for d, c in not_sent_q}
    for key in grouped:
        grouped[key]["not_sent"] = not_sent_map.get(key, 0)

    final = []
    for i, key in enumerate(sorted(grouped.keys()), 1):
        d = grouped[key]
        d["s_no"] = i
        final.append(d)
    return final


def get_monthly_case_logs(branch_id, from_date_str, to_date_str, referred_dr_id=None, referred_non_dr_id=None):
    """
    Returns one row per booking (flat case sheet) filtered by date range and
    optional referred-doctor / referred-non-doctor.  Uses the double-alias
    Referred join pattern shared with the commission-sheet service.
    """
    from sqlalchemy.orm import aliased
    from app.models.test_booking import TestBooking

    ReferredDr = aliased(Referred)
    ReferredNonDr = aliased(Referred)

    from_date = datetime.strptime(from_date_str, "%Y-%m-%d")
    to_date = datetime.strptime(to_date_str, "%Y-%m-%d").replace(hour=23, minute=59, second=59)

    query = db.session.query(
        TestBooking.id.label("booking_id"),
        TestBooking.is_transferred_in,
        TestBooking.transferred_from_booking_id,
        TestBooking.create_at,
        TestBooking.patient_name,
        TestBooking.mr_no,
        ReferredDr.name.label("referred_dr_name"),
        ReferredNonDr.name.label("referred_non_dr_name"),
        TestBooking.net_receivable,
        TestBooking.discount_value,
        TestBooking.paid_amount,
        TestBooking.due_amount
    ).outerjoin(ReferredDr, and_(ReferredDr.id == TestBooking.referred_dr, ReferredDr.is_doctor == True))\
     .outerjoin(ReferredNonDr, ReferredNonDr.id == TestBooking.referred_non_dr)\
     .filter(
         TestBooking.branch_id == branch_id,
         TestBooking.create_at >= from_date,
         TestBooking.create_at <= to_date
     )

    if referred_dr_id:
        query = query.filter(TestBooking.referred_dr == referred_dr_id)
    if referred_non_dr_id:
        query = query.filter(TestBooking.referred_non_dr == referred_non_dr_id)

    query = query.order_by(TestBooking.create_at.desc())
    rows = query.all()

    tests_by_booking = {}
    booking_ids = [r.booking_id for r in rows]
    if booking_ids:
        from app.models.test_booking_details import TestBookingDetails
        from app.models.test_registration import Test_registration
        test_rows = (
            db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
            .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
            .filter(TestBookingDetails.booking_id.in_(booking_ids))
            .all()
        )
        for b_id, t_name in test_rows:
            if t_name:
                tests_by_booking.setdefault(b_id, []).append(t_name)

    return [{
        "s_no": i,
        "booking_id": r.booking_id,
        "display_booking_id": r.transferred_from_booking_id if (r.is_transferred_in and r.transferred_from_booking_id) else r.booking_id,
        "is_transferred_in": bool(r.is_transferred_in),
        "date": to_local(r.create_at, "%Y-%m-%d") if r.create_at else "",
        "patient_name": r.patient_name or "",
        "mr_no": r.mr_no or "",
        "tests": ", ".join(tests_by_booking.get(r.booking_id, [])) or "-",
        "referred_dr": r.referred_dr_name or "-",
        "referred_non_dr": r.referred_non_dr_name or "-",
        "charge": float(r.net_receivable or 0),
        "discount": float(r.discount_value or 0),
        "paid": float(r.paid_amount or 0),
        "due": float(r.due_amount or 0)
    } for i, r in enumerate(rows, 1)]


def format_closing_number(value, decimals=0):
    """Formats numeric values with thousands separators, safely handling None."""
    if value is None:
        return "-"
    try:
        val = float(value)
        if decimals > 0:
            return f"{val:,.{decimals}f}"
        return f"{int(round(val)):,}"
    except Exception:
        return str(value)


def build_closing_sheet_data(branch_id: int, date_str: str, shift_ids_str=None, user_id=None, sheet_type='day'):
    """
    Builds a complete, self-contained data dictionary for:
      - Day End Sheet (2-page A4)
      - Shift End Sheet (1-page A4)
      - Cash Envelope Sticker (5x4 in)
    Guarantees no N+1 per-row queries, strict branch-scoping, and mathematical
    consistency between summary totals and breakdown rows.
    """
    if not branch_id:
        branch_id = session.get("branch_id")
    if branch_id:
        try:
            branch_id = int(branch_id)
        except (ValueError, TypeError):
            branch_id = None
    if not branch_id:
        first_b = Branch.query.first()
        branch_id = first_b.id if first_b else 1

    if user_id:
        try:
            user_id = int(user_id)
        except (ValueError, TypeError):
            user_id = None

    branch = db.session.get(Branch, branch_id) if branch_id else None
    branch_name = branch.branch_name if branch and branch.branch_name else "TMC Diagnostic Center"
    tz_string = branch.timezone if branch and branch.timezone else 'Asia/Karachi'

    try:
        local_tz = ZoneInfo(tz_string)
    except Exception:
        local_tz = ZoneInfo('Asia/Karachi')

    date_obj = datetime.strptime(date_str, "%Y-%m-%d")
    day_name = date_obj.strftime("%A")
    date_formatted = date_obj.strftime("%d %B %Y")
    date_short = date_obj.strftime("%d %b %Y")

    start_utc, end_utc = get_lab_date_bounds(date_str, date_str, branch_id)

    # 1. Shifts parsing
    shift_ranges = []
    shifts = []
    shift_label = "All Day (08:00 – 04:00+1)"
    am_pm = "AM"
    if shift_ids_str:
        s_ids = [int(s) for s in str(shift_ids_str).split(',') if s.strip()]
        if s_ids:
            shifts = ShiftSession.query.filter(ShiftSession.id.in_(s_ids)).all()
            for s in shifts:
                e_time = s.end_time if s.end_time else datetime.now(timezone.utc)
                shift_ranges.append((s.start_time, e_time))
            if shifts:
                first_shift = shifts[0]
                s_start_local = to_local(first_shift.start_time)
                am_pm = "AM" if (s_start_local and s_start_local.hour < 12) else "PM"
                s_end_local = to_local(first_shift.end_time) if first_shift.end_time else None
                start_str = s_start_local.strftime("%I:%M %p").lstrip("0") if s_start_local else "8:00 AM"
                end_str = s_end_local.strftime("%I:%M %p").lstrip("0") if s_end_local else "Active"
                shift_label = f"{'Morning' if am_pm == 'AM' else 'Evening'} ({start_str} – {end_str})"

    # Doc Ref format
    if sheet_type == 'shift':
        doc_ref = f"TMC-SFT-{date_str}-{am_pm}"
    else:
        doc_ref = f"TMC-DAY-{date_str}"

    # Current user / printed by
    cur_user_id = session.get("user_id") or user_id
    if cur_user_id:
        try:
            cur_user_id = int(cur_user_id)
        except (ValueError, TypeError):
            cur_user_id = None
    cur_user_name = session.get("user_name") or "Staff"
    cur_user = db.session.get(User, cur_user_id) if cur_user_id else None
    if cur_user:
        cur_user_name = cur_user.name

    # Helper: Apply time bounds
    def _apply_time(q, col):
        if shift_ranges:
            conds = [and_(col >= s, col <= e) for s, e in shift_ranges]
            return q.filter(or_(*conds))
        return q.filter(col >= start_utc, col <= end_utc)

    # 2. Financial Collections (PaymentTransaction)
    pt_query = db.session.query(
        PaymentTransaction.direction,
        PaymentTransaction.transaction_type,
        PaymentTransaction.payment_type,
        func.sum(PaymentTransaction.amount).label("total")
    ).filter(PaymentTransaction.branch_id == branch_id)

    pt_query = _apply_time(pt_query, PaymentTransaction.payment_date)
    if user_id:
        pt_query = pt_query.filter(PaymentTransaction.created_by == user_id)

    pt_results = pt_query.group_by(
        PaymentTransaction.direction,
        PaymentTransaction.transaction_type,
        PaymentTransaction.payment_type
    ).all()

    cash_income = 0.0
    card_income = 0.0
    online_income = 0.0
    other_income = 0.0
    regular_income = 0.0
    transferred_held_cash = 0.0
    total_income = 0.0
    db_out_expenses = 0.0

    for direction, trans_type, p_type, total in pt_results:
        val = _to_float(total)
        if direction == 'IN':
            if trans_type == 'TransferOut_Held':
                transferred_held_cash += val
            else:
                regular_income += val
            total_income += val

            p_norm = (p_type or 'Cash').strip().capitalize()
            if p_norm == 'Cash':
                cash_income += val
            elif p_norm == 'Card':
                card_income += val
            elif p_norm == 'Online':
                online_income += val
            else:
                other_income += val
        elif direction == 'OUT':
            db_out_expenses += val

    # 3. Expenses Breakdown (Individual items with description, Cash vs Non-Cash) & Patient Discounts / Refunds
    exp_query = db.session.query(
        Expenses.id.label("exp_id"),
        Expense_head.name.label("head_name"),
        Expenses.payment_method.label("payment_method"),
        Expenses.amount.label("amount"),
        Expenses.description.label("description"),
        Expenses.paid_to.label("paid_to"),
        Expenses.created_at.label("created_at"),
    ).join(Expense_head, Expenses.expense_head_id == Expense_head.id)\
     .filter(Expenses.branch_id == branch_id, Expenses.is_deleted == False)

    exp_query = _apply_time(exp_query, Expenses.created_at)
    if user_id:
        exp_query = exp_query.filter(Expenses.created_by == user_id)

    exp_rows = exp_query.order_by(Expenses.amount.desc(), Expenses.id.desc()).all()

    # Batch-load linked ReferralShare rows so each referred patient appears as a separate row with Booking ID
    shares_by_exp = defaultdict(list)
    exp_ids = [r.exp_id for r in exp_rows if r.exp_id]
    if exp_ids:
        from app.models.referred import ReferralShare
        rs_rows = (
            db.session.query(
                ReferralShare.expense_id,
                ReferralShare.booking_id,
                ReferralShare.share_amount,
                TestBooking.is_transferred_in,
                TestBooking.transferred_from_booking_id,
                TestBooking.patient_name,
                Referred.name.label("provider_name"),
            )
            .outerjoin(TestBooking, TestBooking.id == ReferralShare.booking_id)
            .outerjoin(Referred, Referred.id == ReferralShare.referred_id)
            .filter(ReferralShare.expense_id.in_(exp_ids))
            .order_by(ReferralShare.id.asc())
            .all()
        )
        for sh in rs_rows:
            shares_by_exp[sh.expense_id].append(sh)

    # Patient Discounts from TestBooking (non-cash billing reduction; excluded from cash expenses)
    disc_query = db.session.query(func.sum(TestBooking.discount_value)).filter(
        TestBooking.branch_id == branch_id,
        or_(TestBooking.is_transferred_in == False, TestBooking.is_transferred_in == None)
    )
    disc_query = _apply_time(disc_query, TestBooking.create_at)
    if user_id:
        disc_query = disc_query.filter(TestBooking.create_by == user_id)
    patient_discounts = _to_float(disc_query.scalar())

    refunds_amt = 0.0
    cash_refunds_amt = 0.0
    refunds_count = 0
    cash_expenses_paid = 0.0
    non_cash_expenses_paid = 0.0
    expense_items = []

    for r in exp_rows:
        h_name = r.head_name or "Expense"
        amt = _to_float(r.amount)
        pm_norm = (r.payment_method or "Cash").strip()
        is_cash_exp = (pm_norm.lower() == "cash")
        desc_txt = (r.description or r.paid_to or "").strip()
        exp_time = to_local(r.created_at, "%I:%M %p").lstrip("0") if r.created_at else ""

        if is_cash_exp:
            cash_expenses_paid += amt
        else:
            non_cash_expenses_paid += amt

        if "refund" in h_name.lower():
            refunds_amt += amt
            refunds_count += 1
            if is_cash_exp:
                cash_refunds_amt += amt
            disp_name = "Patient Refunds" if is_cash_exp else f"Patient Refunds ({pm_norm})"
        else:
            disp_name = h_name if is_cash_exp else f"{h_name} ({pm_norm})"

        linked_shares = shares_by_exp.get(r.exp_id)
        if linked_shares:
            for sh in linked_shares:
                disp_bid = (
                    sh.transferred_from_booking_id
                    if (sh.is_transferred_in and sh.transferred_from_booking_id)
                    else sh.booking_id
                )
                patient_part = f" ({sh.patient_name})" if sh.patient_name else ""
                prov_part = f" — {sh.provider_name}" if sh.provider_name else ""
                sh_amt = amt if len(linked_shares) == 1 else _to_float(sh.share_amount)
                expense_items.append({
                    "name": disp_name,
                    "description": f"Booking #{disp_bid}{patient_part}{prov_part}",
                    "amount": sh_amt,
                    "payment_method": pm_norm,
                    "is_cash": is_cash_exp,
                    "time": exp_time
                })
        else:
            expense_items.append({
                "name": disp_name,
                "description": desc_txt,
                "amount": amt,
                "payment_method": pm_norm,
                "is_cash": is_cash_exp,
                "time": exp_time
            })

    # Total actual expenses paid out (Cash + Non-Cash; never inflated by non-cash billing discounts)
    total_expense = round(cash_expenses_paid + non_cash_expenses_paid, 2)

    # Signed physical drawer balance (negative value honestly flags shortfall/top-up needed after a large refund)
    net_cash = round(cash_income - cash_expenses_paid, 2)

    # 3b. Month-End Inter-Branch Settlement Memo (with per-partner breakdown & cross-branch refund split)
    inter_branch_owed_today = 0.0
    inter_branch_receivable_today = 0.0
    cross_refund_receivable_today = 0.0
    partner_buckets = {}
    try:
        from app.models.test_booking import InterBranchSettlement
        all_br_names = {
            b.id: (b.branch_name or f"Branch #{b.id}").replace(" Branch", "").strip()
            for b in Branch.query.all()
        }
        ibs_q = db.session.query(
            InterBranchSettlement.from_branch_id,
            InterBranchSettlement.to_branch_id,
            InterBranchSettlement.entry_type,
            InterBranchSettlement.amount
        ).filter(
            InterBranchSettlement.status != "Cancelled",
            or_(
                InterBranchSettlement.from_branch_id == branch_id,
                InterBranchSettlement.to_branch_id == branch_id
            )
        )
        ibs_q = _apply_time(ibs_q, InterBranchSettlement.created_at)
        for fb_id, tb_id, e_type, ibs_amt in ibs_q.all():
            v_amt = _to_float(ibs_amt)
            if fb_id == branch_id:
                inter_branch_owed_today += v_amt
                p_id = tb_id
                p_entry = partner_buckets.setdefault(p_id, {
                    "branch_name": all_br_names.get(p_id, f"Branch #{p_id}"),
                    "owed": 0.0,
                    "receivable": 0.0
                })
                p_entry["owed"] += v_amt
            elif tb_id == branch_id:
                inter_branch_receivable_today += v_amt
                if e_type == "CrossBranchRefund":
                    cross_refund_receivable_today += v_amt
                p_id = fb_id
                p_entry = partner_buckets.setdefault(p_id, {
                    "branch_name": all_br_names.get(p_id, f"Branch #{p_id}"),
                    "owed": 0.0,
                    "receivable": 0.0
                })
                p_entry["receivable"] += v_amt
    except Exception as _ibs_e:
        print("Inter-branch memo skipped:", _ibs_e)

    by_partner_list = []
    for p_entry in partner_buckets.values():
        net_p = round(p_entry["receivable"] - p_entry["owed"], 2)
        by_partner_list.append({
            "branch_name": p_entry["branch_name"],
            "owed": round(p_entry["owed"], 2),
            "receivable": round(p_entry["receivable"], 2),
            "net": net_p
        })
    by_partner_list.sort(key=lambda x: abs(x["net"]), reverse=True)

    inter_branch_memo = {
        "owed_today": round(inter_branch_owed_today, 2),
        "receivable_today": round(inter_branch_receivable_today, 2),
        "cross_refund_receivable": round(cross_refund_receivable_today, 2),
        "net_today": round(inter_branch_receivable_today - inter_branch_owed_today, 2),
        "by_partner": by_partner_list
    }

    # 4. Appointments (Box 01)
    appt_query = db.session.query(
        TestBooking.id,
        TestBooking.patient_name,
        TestBooking.paid_amount
    ).filter(
        TestBooking.branch_id == branch_id,
        TestBooking.is_appointment == True,
        TestBooking.is_transferred_in == False
    )
    appt_query = _apply_time(appt_query, TestBooking.create_at)
    if user_id:
        appt_query = appt_query.filter(TestBooking.create_by == user_id)
    appt_rows = appt_query.order_by(TestBooking.id.asc()).all()
    appt_tests_map = defaultdict(list)
    if appt_rows:
        appt_bids = [r.id for r in appt_rows]
        appt_test_rows = (
            db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
            .join(Test_registration, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id.in_(appt_bids))
            .all()
        )
        for abid, tname in appt_test_rows:
            if tname:
                appt_tests_map[abid].append(tname)

    appointments_data = {
        "given": len(appt_rows),
        "advance_collected": sum(_to_float(r.paid_amount) for r in appt_rows),
        "booking_ids": [f"#{r.id}" for r in appt_rows],
        "items": [
            {
                "id": r.id,
                "patient_name": r.patient_name or "Patient",
                "tests": ", ".join(appt_tests_map.get(r.id, []))
            }
            for r in appt_rows
        ],
    }

    # 5. Branch Transfers (Box 02)
    xfer_out_query = db.session.query(
        BookingTransferLog.old_booking_id,
        BookingTransferLog.patient_name,
        BookingTransferLog.transferred_cash_held
    ).filter(BookingTransferLog.from_branch_id == branch_id)
    xfer_out_query = _apply_time(xfer_out_query, BookingTransferLog.transferred_at)
    if user_id:
        xfer_out_query = xfer_out_query.filter(BookingTransferLog.transferred_by_user_id == user_id)
    xfer_out_rows = xfer_out_query.order_by(BookingTransferLog.id.asc()).all()
    xfer_out_cases = len(xfer_out_rows)
    xfer_out_cash = sum(_to_float(r.transferred_cash_held) for r in xfer_out_rows)
    sent_out_items = [
        {
            "booking_id": r.old_booking_id,
            "patient_name": r.patient_name or "Patient",
            "cash_held": _to_float(r.transferred_cash_held),
        }
        for r in xfer_out_rows
    ]

    xfer_in_q = db.session.query(
        TestBooking.id,
        TestBooking.transferred_from_booking_id,
        TestBooking.is_transferred_in,
        TestBooking.patient_name
    ).filter(
        TestBooking.branch_id == branch_id,
        TestBooking.is_transferred_in == True
    )
    xfer_in_q = _apply_time(xfer_in_q, TestBooking.create_at)
    if user_id:
        xfer_in_q = xfer_in_q.filter(TestBooking.create_by == user_id)
    xfer_in_rows = xfer_in_q.order_by(TestBooking.id.asc()).all()
    xfer_in_cases = len(xfer_in_rows)
    received_in_items = [
        {
            "booking_id": r.transferred_from_booking_id or r.id,
            "patient_name": r.patient_name or "Patient",
        }
        for r in xfer_in_rows
    ]

    # Transferred-in cash collected physically at THIS branch (DueClearance / IN payments on transferred-in bookings)
    xfer_in_cash_q = db.session.query(func.coalesce(func.sum(PaymentTransaction.amount), 0)).join(
        TestBooking, PaymentTransaction.booking_id == TestBooking.id
    ).filter(
        PaymentTransaction.branch_id == branch_id,
        PaymentTransaction.direction == 'IN',
        TestBooking.is_transferred_in == True
    )
    xfer_in_cash_q = _apply_time(xfer_in_cash_q, PaymentTransaction.payment_date)
    if user_id:
        xfer_in_cash_q = xfer_in_cash_q.filter(PaymentTransaction.created_by == user_id)
    xfer_in_cash = xfer_in_cash_q.scalar() or 0

    # Cash held at Origin branches for cases transferred IN to this branch during this period
    xfer_in_origin_q = db.session.query(func.coalesce(func.sum(BookingTransferLog.transferred_cash_held), 0)).filter(
        BookingTransferLog.to_branch_id == branch_id
    )
    xfer_in_origin_q = _apply_time(xfer_in_origin_q, BookingTransferLog.transferred_at)
    xfer_in_origin_held = _to_float(xfer_in_origin_q.scalar())

    transfers_data = {
        "transferred_out_cases": xfer_out_cases or 0,
        "transferred_out_cash": _to_float(xfer_out_cash),
        "transferred_in_cases": xfer_in_cases or 0,
        "transferred_in_cash": _to_float(xfer_in_cash),
        "transferred_in_origin_held": xfer_in_origin_held,
        "sent_out_items": sent_out_items,
        "received_in_items": received_in_items,
    }

    # 6. MRI Breakdown & Other Category Tests (After-Discount Price) (Box 03 & Box 04)
    test_query = db.session.query(
        TestBooking.id.label("booking_id"),
        TestBooking.total_amount.label("bk_total"),
        TestBooking.net_receivable.label("bk_net"),
        TestBooking.paid_amount.label("bk_paid"),
        Test_registration.category,
        Test_registration.test_name,
        TestBookingDetails.amount.label("detail_amount"),
        TestBookingDetails.discount_amount.label("detail_discount")
    ).join(Test_registration, TestBookingDetails.test_id == Test_registration.id)\
     .join(TestBooking, TestBookingDetails.booking_id == TestBooking.id)\
     .filter(TestBooking.branch_id == branch_id, or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out == None))

    test_query = _apply_time(test_query, TestBooking.create_at)
    if user_id:
        test_query = test_query.filter(TestBooking.create_by == user_id)

    raw_detail_rows = test_query.all()
    by_booking = defaultdict(list)
    for dr in raw_detail_rows:
        by_booking[dr.booking_id].append(dr)

    mri_screening = {"cases": 0, "amount": 0.0}
    mri_full_study = {"cases": 0, "amount": 0.0}
    mri_contrast = {"cases": 0, "amount": 0.0}
    other_tests_agg = defaultdict(lambda: {"count": 0, "amount": 0.0})

    for bk_id, dlist in by_booking.items():
        n_tests = len(dlist)
        gross_sum = sum(_to_float(d.detail_amount) for d in dlist)
        bk_net = _to_float(dlist[0].bk_net)
        bk_paid = _to_float(dlist[0].bk_paid)
        has_explicit_disc = any(_to_float(d.detail_discount) > 0 for d in dlist) or abs(gross_sum - bk_net) < 0.01
        sum_exact_net = sum(max(0.0, _to_float(x.detail_amount) - _to_float(x.detail_discount)) for x in dlist)

        for d in dlist:
            d_amt = _to_float(d.detail_amount)
            d_disc = _to_float(d.detail_discount)
            if has_explicit_disc:
                net_share = max(0.0, round(d_amt - d_disc, 2))
                paid_ratio = (net_share / sum_exact_net) if sum_exact_net > 0 else (1.0 / n_tests)
                collected_share = round(bk_paid * paid_ratio, 2)
            else:
                ratio = (d_amt / gross_sum) if gross_sum > 0 else (1.0 / n_tests)
                collected_share = round(bk_paid * ratio, 2)
                net_share = round(bk_net * ratio, 2)
            cat_norm = (d.category or "Other").strip()

            if cat_norm == "Screening":
                mri_screening["cases"] += 1
                mri_screening["amount"] += net_share
            elif cat_norm == "Full Study":
                mri_full_study["cases"] += 1
                mri_full_study["amount"] += net_share
            elif cat_norm == "Contrast":
                mri_contrast["cases"] += 1
                mri_contrast["amount"] += net_share
            else:
                key = (cat_norm, d.test_name or "Test")
                other_tests_agg[key]["count"] += 1
                other_tests_agg[key]["amount"] += net_share

    mri_screening["amount"] = round(mri_screening["amount"], 2)
    mri_full_study["amount"] = round(mri_full_study["amount"], 2)
    mri_contrast["amount"] = round(mri_contrast["amount"], 2)

    other_tests_list = [
        {
            "category": cat_k,
            "test_name": t_k,
            "count": v["count"],
            "amount": round(v["amount"], 2)
        }
        for (cat_k, t_k), v in other_tests_agg.items()
    ]
    other_tests_total_cnt = sum(x["count"] for x in other_tests_list)
    other_tests_total_amt = round(sum(x["amount"] for x in other_tests_list), 2)

    other_tests_list.sort(key=lambda x: x["amount"], reverse=True)

    mri_total = {
        "cases": mri_screening["cases"] + mri_full_study["cases"] + mri_contrast["cases"],
        "amount": mri_screening["amount"] + mri_full_study["amount"] + mri_contrast["amount"]
    }

    # 7. Referring Doctors & Non-Doctors (Box 06 on Page 1 & Top 5 on Page 2)
    ReferredDr = aliased(Referred)
    ReferredNonDr = aliased(Referred)

    ref_query = db.session.query(
        TestBooking.id,
        TestBooking.net_receivable,
        TestBooking.paid_amount,
        ReferredDr.name.label("dr_name"),
        ReferredNonDr.name.label("non_dr_name")
    ).outerjoin(ReferredDr, and_(ReferredDr.id == TestBooking.referred_dr, ReferredDr.is_doctor == True))\
     .outerjoin(ReferredNonDr, ReferredNonDr.id == TestBooking.referred_non_dr)\
     .filter(TestBooking.branch_id == branch_id, or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out == None))

    ref_query = _apply_time(ref_query, TestBooking.create_at)
    if user_id:
        ref_query = ref_query.filter(TestBooking.create_by == user_id)

    ref_bookings = ref_query.all()

    doctors_map = defaultdict(lambda: {"pts": 0, "amount": 0.0})
    non_doctors_map = defaultdict(lambda: {"pts": 0, "amount": 0.0})

    for b in ref_bookings:
        amt = _to_float(b.net_receivable) if b.net_receivable is not None else _to_float(b.paid_amount)
        if b.dr_name:
            doctors_map[b.dr_name]["pts"] += 1
            doctors_map[b.dr_name]["amount"] += amt
        elif b.non_dr_name:
            non_doctors_map[b.non_dr_name]["pts"] += 1
            non_doctors_map[b.non_dr_name]["amount"] += amt
        else:
            non_doctors_map["Self Walk-in"]["pts"] += 1
            non_doctors_map["Self Walk-in"]["amount"] += amt

    all_referrals = []
    for d_name, d_data in doctors_map.items():
        all_referrals.append({
            "name": d_name,
            "badge": "Ref",
            "pts": d_data["pts"],
            "amount": d_data["amount"]
        })
    for nd_name, nd_data in non_doctors_map.items():
        all_referrals.append({
            "name": nd_name,
            "badge": "Non",
            "pts": nd_data["pts"],
            "amount": nd_data["amount"]
        })

    all_referrals.sort(key=lambda x: x["amount"], reverse=True)
    total_ref_pts = sum(x["pts"] for x in all_referrals)
    total_ref_amt = sum(x["amount"] for x in all_referrals)

    top_doctors_sorted = sorted(doctors_map.items(), key=lambda x: x[1]["amount"], reverse=True)[:5]
    top_doctors = [
        {"rank": i, "name": name, "pts": data["pts"], "amount": data["amount"]}
        for i, (name, data) in enumerate(top_doctors_sorted, 1)
    ]
    top_doctors_total = {
        "pts": sum(d["pts"] for d in top_doctors),
        "amount": sum(d["amount"] for d in top_doctors)
    }

    top_non_doctors_sorted = sorted(non_doctors_map.items(), key=lambda x: x[1]["amount"], reverse=True)[:5]
    top_non_doctors = [
        {"rank": i, "name": name, "pts": data["pts"], "amount": data["amount"]}
        for i, (name, data) in enumerate(top_non_doctors_sorted, 1)
    ]
    top_non_doctors_total = {
        "pts": sum(nd["pts"] for nd in top_non_doctors),
        "amount": sum(nd["amount"] for nd in top_non_doctors)
    }

    # 8. Radiologist Reporting Log (Box 07 on Page 2 & Box 06 in Shift Sheet)
    rad_query = db.session.query(
        User.id.label("doctor_id"),
        User.name.label("doctor_name"),
        User.branch_id.label("doctor_branch_id"),
        Test_registration.category,
        func.count(DoctorReportingdetails.id).label("assigned_count")
    ).select_from(DoctorReportingdetails)\
     .join(User, cast(User.id, String) == DoctorReportingdetails.doctor_id)\
     .join(Test_registration, Test_registration.id == DoctorReportingdetails.test_id)\
     .join(TestBooking, cast(TestBooking.id, String) == DoctorReportingdetails.booking_id)\
     .filter(TestBooking.branch_id == branch_id)

    rad_query = _apply_time(rad_query, DoctorReportingdetails.report_at)

    rad_rows = rad_query.group_by(
        User.id, User.name, User.branch_id, Test_registration.category
    ).all()

    rad_map = {}
    for doc_id, doc_name, doc_branch, cat, count in rad_rows:
        if doc_id not in rad_map:
            rad_map[doc_id] = {
                "name": doc_name,
                "badge": "In-hs" if doc_branch == branch_id else "Tele",
                "screening": 0,
                "full_study": 0,
                "contrast": 0,
                "other": 0,
                "total": 0
            }
        c = int(count or 0)
        cat_norm = (cat or "Other").strip()
        if cat_norm == "Screening":
            rad_map[doc_id]["screening"] += c
        elif cat_norm == "Full Study":
            rad_map[doc_id]["full_study"] += c
        elif cat_norm == "Contrast":
            rad_map[doc_id]["contrast"] += c
        else:
            rad_map[doc_id]["other"] += c
        rad_map[doc_id]["total"] += c

    radiologists_list = list(rad_map.values())
    radiologists_list.sort(key=lambda x: x["total"], reverse=True)

    total_assigned = {
        "screening": sum(r["screening"] for r in radiologists_list),
        "full_study": sum(r["full_study"] for r in radiologists_list),
        "contrast": sum(r["contrast"] for r in radiologists_list),
        "other": sum(r["other"] for r in radiologists_list),
        "total": sum(r["total"] for r in radiologists_list)
    }

    unassigned = {
        "screening": max(0, mri_screening["cases"] - total_assigned["screening"]),
        "full_study": max(0, mri_full_study["cases"] - total_assigned["full_study"]),
        "contrast": max(0, mri_contrast["cases"] - total_assigned["contrast"]),
        "other": max(0, other_tests_total_cnt - total_assigned["other"]),
    }
    unassigned["total"] = unassigned["screening"] + unassigned["full_study"] + unassigned["contrast"] + unassigned["other"]

    # 9. Complete Inventory (Box 08 on Page 2)
    films_data = get_daily_films_report(branch_id, start_utc, end_utc, shift_ranges, user_id)

    from app.models.inventory import InventoryOutRequest
    film_in_query = db.session.query(
        FilmInventoryTransaction.transaction_date,
        FilmInventoryTransaction.reason,
        User.name.label("scanner_name"),
        InventoryOutRequest.unit_code.label("unit_code"),
        InventoryOutRequest.status.label("req_status")
    ).join(User, FilmInventoryTransaction.handled_by == User.id)\
     .outerjoin(InventoryOutRequest, InventoryOutRequest.film_txn_id == FilmInventoryTransaction.id)\
     .filter(
         FilmInventoryTransaction.branch_id == branch_id,
         FilmInventoryTransaction.transaction_type == 'IN'
     )
    film_in_query = _apply_time(film_in_query, FilmInventoryTransaction.transaction_date)
    film_in_rows = film_in_query.order_by(FilmInventoryTransaction.transaction_date.asc()).all()

    scanned_parts = []
    for f_row in film_in_rows:
        if f_row.req_status == "Rejected" or "rejected" in (f_row.reason or "").lower():
            continue
        code_suffix = f" (#{f_row.unit_code})" if f_row.unit_code else ""
        if f_row.transaction_date:
            t_str = to_local(f_row.transaction_date, "%I:%M %p").lstrip("0")
            scanned_parts.append(f"{t_str} · {f_row.scanner_name}{code_suffix}")
        else:
            scanned_parts.append(f"{f_row.scanner_name}{code_suffix}")
    scanned_by_text = ", ".join(scanned_parts) if scanned_parts else "—"

    contrast_data = None
    try:
        prev_start_utc = start_utc - timedelta(days=1)
        prev_end_utc = end_utc - timedelta(days=1)
        contrast_yesterday = (
            db.session.query(func.count(InventoryOutRequest.id))
            .filter(
                InventoryOutRequest.branch_id == branch_id,
                InventoryOutRequest.item_type == "MRI_CONTRAST",
                InventoryOutRequest.status != "Rejected",
                InventoryOutRequest.requested_at >= prev_start_utc,
                InventoryOutRequest.requested_at <= prev_end_utc,
            )
            .scalar()
            or 0
        )
        contrast_today_q = (
            db.session.query(
                InventoryOutRequest.requested_at,
                InventoryOutRequest.unit_code,
                User.name.label("scanner_name"),
            )
            .join(User, InventoryOutRequest.requested_by == User.id)
            .filter(
                InventoryOutRequest.branch_id == branch_id,
                InventoryOutRequest.item_type == "MRI_CONTRAST",
                InventoryOutRequest.status != "Rejected",
            )
        )
        contrast_today_q = _apply_time(contrast_today_q, InventoryOutRequest.requested_at)
        contrast_today_rows = contrast_today_q.order_by(InventoryOutRequest.requested_at.asc()).all()
        contrast_today = len(contrast_today_rows)
        contrast_parts = []
        for c_ts, c_code, c_nm in contrast_today_rows:
            c_t = to_local(c_ts, "%I:%M %p").lstrip("0") if c_ts else ""
            c_lbl = f"{c_t} · {c_nm}" if c_t else c_nm
            if c_code:
                c_lbl += f" (#{c_code})"
            contrast_parts.append(c_lbl)
        contrast_scanned_by = ", ".join(contrast_parts) if contrast_parts else "—"
        contrast_used = int(mri_contrast["cases"] or 0)
        contrast_net = contrast_today - contrast_used
        contrast_data = {
            "yesterday": int(contrast_yesterday),
            "today": int(contrast_today),
            "scanned_by": contrast_scanned_by,
            "used": contrast_used,
            "net": contrast_net,
            "net_display": f"+{contrast_net}" if contrast_net > 0 else str(contrast_net),
        }
    except Exception as _con_e:
        print("Contrast inventory summary skipped:", _con_e)
        contrast_data = None

    # 10. Working Staff (Box 09 on Page 2)
    staff_query = db.session.query(
        ShiftSession,
        User.name.label("staff_name"),
        Role.role.label("role_name")
    ).join(User, ShiftSession.user_id == User.id)\
     .outerjoin(Role, User.role_id == Role.id)\
     .filter(
         ShiftSession.branch_id == branch_id,
         ShiftSession.start_time <= end_utc,
         or_(ShiftSession.end_time >= start_utc, ShiftSession.end_time.is_(None))
     )
    staff_rows = staff_query.order_by(ShiftSession.start_time.asc()).all()

    tech_cases_map = defaultdict(int)
    tech_cases_query = db.session.query(
        TestBooking.create_by,
        func.count(TestBooking.id)
    ).filter(TestBooking.branch_id == branch_id)
    tech_cases_query = _apply_time(tech_cases_query, TestBooking.create_at)
    for u_id, c in tech_cases_query.group_by(TestBooking.create_by).all():
        tech_cases_map[u_id] = c

    working_staff_list = []
    for s_sess, s_name, r_name in staff_rows:
        r_name_clean = (r_name or "Staff").strip().lower()
        if r_name_clean == 'techician':
            display_role = "Tech"
        elif r_name_clean == 'staff':
            display_role = "Counter"
        elif r_name_clean == 'doctor':
            display_role = "Doctor"
        elif r_name_clean == 'admin':
            display_role = "Admin"
        else:
            display_role = r_name or "Staff"

        in_local = to_local(s_sess.start_time)
        in_time_str = in_local.strftime("%I:%M %p").lstrip("0") if in_local else "8:00 AM"

        is_active = (s_sess.status == 'Open' or s_sess.end_time is None)
        if is_active:
            out_time_str = "Act"
            now_utc = datetime.now(timezone.utc)
            duration_delta = now_utc - s_sess.start_time
        else:
            out_local = to_local(s_sess.end_time)
            out_time_str = out_local.strftime("%I:%M %p").lstrip("0") if out_local else "3:00 PM"
            duration_delta = s_sess.end_time - s_sess.start_time

        hours = int(duration_delta.total_seconds() // 3600)
        minutes = int((duration_delta.total_seconds() % 3600) // 60)
        dur_str = f"{hours}h" + (f"{minutes}" if minutes > 0 else "")

        tech_count = tech_cases_map.get(s_sess.user_id) if display_role == "Tech" else None

        working_staff_list.append({
            "name": s_name,
            "role": display_role,
            "tech_count": tech_count,
            "in_time": in_time_str,
            "out_time": out_time_str,
            "is_active": is_active,
            "duration": dur_str
        })

    # 10a. Technician Attendance & Waiting Times (Box 09a + First/Last Box on Page 2)
    def _fmt_wait_words(avg_sec):
        if avg_sec is None:
            return "No attended patients today"
        total_s = max(0, int(round(avg_sec)))
        hrs, rem = divmod(total_s, 3600)
        mins, secs = divmod(rem, 60)
        if hrs > 0:
            return f"{hrs} hr{'s' if hrs != 1 else ''} {mins} min{'s' if mins != 1 else ''}"
        if mins > 0:
            return f"{mins} min{'s' if mins != 1 else ''}" + (f" {secs} sec{'s' if secs != 1 else ''}" if secs > 0 else "")
        return f"{secs} sec{'s' if secs != 1 else ''}"

    branch_tech_rows = (
        db.session.query(User.id, User.name)
        .join(Role, User.role_id == Role.id)
        .filter(
            func.lower(Role.role) == "techician",
            User.branch_id == branch_id,
            or_(User.is_active == True, User.is_active.is_(None)),
        )
        .order_by(User.id.asc())
        .all()
    )
    tech_name_by_id = {int(uid): (uname or f"Tech #{uid}") for uid, uname in branch_tech_rows}

    attended_q = (
        db.session.query(
            TestBooking.id,
            TestBooking.patient_name,
            TestBooking.create_at,
            TestBooking.tech_done_at,
            TestBooking.tech_done_by,
        )
        .filter(
            TestBooking.branch_id == branch_id,
            TestBooking.tech_work_status == "Done",
            TestBooking.tech_done_at.isnot(None),
            TestBooking.tech_done_at >= start_utc,
            TestBooking.tech_done_at < end_utc,
            or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out.is_(None)),
        )
        .order_by(TestBooking.tech_done_at.asc())
    )
    attended_rows = attended_q.all()

    missing_tech_ids = {
        int(r.tech_done_by)
        for r in attended_rows
        if r.tech_done_by is not None and int(r.tech_done_by) not in tech_name_by_id
    }
    if missing_tech_ids:
        for uid, uname in db.session.query(User.id, User.name).filter(User.id.in_(missing_tech_ids)).all():
            tech_name_by_id[int(uid)] = uname or f"Tech #{uid}"

    tech_attended_counts = {uid: 0 for uid in tech_name_by_id.keys()}
    wait_seconds_list = []
    for r in attended_rows:
        if r.tech_done_by is not None:
            tid = int(r.tech_done_by)
            tech_attended_counts[tid] = tech_attended_counts.get(tid, 0) + 1
        if r.create_at and r.tech_done_at:
            c_dt = r.create_at if r.create_at.tzinfo else r.create_at.replace(tzinfo=timezone.utc)
            d_dt = r.tech_done_at if r.tech_done_at.tzinfo else r.tech_done_at.replace(tzinfo=timezone.utc)
            diff_s = (d_dt - c_dt).total_seconds()
            if 0 <= diff_s <= 86400:
                wait_seconds_list.append(diff_s)

    tech_list_rows = [
        {
            "tech_id": uid,
            "name": tech_name_by_id.get(uid, f"Tech #{uid}"),
            "attended_count": tech_attended_counts.get(uid, 0),
        }
        for uid in sorted(tech_attended_counts.keys(), key=lambda x: (-tech_attended_counts.get(x, 0), x))
    ]
    avg_wait_sec = (sum(wait_seconds_list) / len(wait_seconds_list)) if wait_seconds_list else None

    def _build_edge_patient(row):
        if not row:
            return None
        t_local = to_local(row.tech_done_at)
        t_str = t_local.strftime("%I:%M %p").lstrip("0") if t_local else "—"
        tid = int(row.tech_done_by) if row.tech_done_by is not None else None
        tname = tech_name_by_id.get(tid, f"Tech #{tid}") if tid is not None else "Unassigned"
        return {
            "booking_id": row.id,
            "patient_name": row.patient_name or "Patient",
            "attended_time": t_str,
            "tech_id": tid,
            "tech_name": tname,
        }

    technician_attendance = {
        "technicians": tech_list_rows,
        "total_attended": len(attended_rows),
        "avg_wait_text": _fmt_wait_words(avg_wait_sec),
        "wait_sample_count": len(wait_seconds_list),
        "first_patient": _build_edge_patient(attended_rows[0]) if attended_rows else None,
        "last_patient": _build_edge_patient(attended_rows[-1]) if attended_rows else None,
    }

    # 11. Activity Summary (for Shift Sheet Box 05 & Sticker)
    activity_summary = [
        {"category": "Contrast", "cases": mri_contrast["cases"], "amount": mri_contrast["amount"]},
        {"category": "Screening", "cases": mri_screening["cases"], "amount": mri_screening["amount"]},
        {"category": "Full Study", "cases": mri_full_study["cases"], "amount": mri_full_study["amount"]},
        {"category": "Other Tests", "cases": other_tests_total_cnt, "amount": other_tests_total_amt}
    ]

    # 12. Cash Reconciliation & Dues Created Today (for Day End Sheet & Sticker)
    dues_created_q = db.session.query(func.coalesce(func.sum(TestBooking.due_amount), 0)).filter(
        TestBooking.branch_id == branch_id,
        or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out.is_(None)),
        TestBooking.due_amount > 0,
    )
    dues_created_q = _apply_time(dues_created_q, TestBooking.create_at)
    dues_created_today = round(_to_float(dues_created_q.scalar() or 0.0), 2)

    prior_due_clr_q = (
        db.session.query(func.coalesce(func.sum(PaymentTransaction.amount), 0))
        .join(TestBooking, PaymentTransaction.booking_id == TestBooking.id)
        .filter(
            PaymentTransaction.branch_id == branch_id,
            PaymentTransaction.direction == "IN",
            PaymentTransaction.transaction_type == "DueClearance",
            TestBooking.create_at < start_utc,
        )
    )
    prior_due_clr_q = _apply_time(prior_due_clr_q, PaymentTransaction.payment_date)
    prior_day_due_clearance = round(_to_float(prior_due_clr_q.scalar() or 0.0), 2)

    cash_expenses_ex_refunds = round(max(0.0, cash_expenses_paid - cash_refunds_amt), 2)
    expected_drawer = round(cash_income - cash_expenses_paid, 2)

    reconciliation = {
        "cash_collections": round(cash_income, 2),
        "cash_expenses": cash_expenses_ex_refunds,
        "cash_refunds": round(cash_refunds_amt, 2),
        "non_cash_expenses": round(non_cash_expenses_paid, 2),
        "expected_drawer": expected_drawer,
        "counted_cash": expected_drawer,
        "variance": 0.0
    }

    # Assembling final dictionary
    return {
        "meta": {
            "branch_id": branch_id,
            "branch_name": branch_name,
            "day_name": day_name,
            "date_formatted": date_formatted,
            "date_short": date_short,
            "date_str": date_str,
            "doc_ref": doc_ref,
            "printed_by": cur_user_name,
            "printed_by_id": cur_user_id or "—",
            "sheet_type": "Shift Closing" if sheet_type == 'shift' else "Daily Closing",
            "shift_label": shift_label,
            "supervisor_name": "Supervisor"
        },
        "summary": {
            "regular_income": regular_income,
            "transferred_held_cash": transferred_held_cash,
            "total_income": total_income,
            "cash_income": cash_income,
            "card_income": card_income,
            "online_income": online_income,
            "other_income": other_income,
            "total_expense": total_expense,
            "dues_created_today": dues_created_today,
            "prior_day_due_clearance": prior_day_due_clearance,
            "net_cash": net_cash,
            "total_handover": net_cash
        },
        "appointments": appointments_data,
        "transfers": transfers_data,
        "mri": {
            "screening": mri_screening,
            "full_study": mri_full_study,
            "contrast": mri_contrast,
            "total": mri_total
        },
        "other_tests": {
            "rows": other_tests_list,
            "items": other_tests_list,
            "total_count": other_tests_total_cnt,
            "total_amount": other_tests_total_amt
        },
        "expenses": {
            "rows": expense_items,
            "items": expense_items,
            "total_amount": total_expense,
            "cash_amount": round(cash_expenses_paid, 2),
            "non_cash_amount": round(non_cash_expenses_paid, 2),
            "patient_discounts": round(patient_discounts, 2),
            "refund_count": refunds_count,
            "refund_amount": round(refunds_amt, 2)
        },
        "inter_branch": inter_branch_memo,
        "referrals": {
            "all": all_referrals,
            "total_pts": total_ref_pts,
            "total_amount": total_ref_amt,
            "top_doctors": top_doctors,
            "top_doctors_total": top_doctors_total,
            "top_non_doctors": top_non_doctors,
            "top_non_doctors_total": top_non_doctors_total
        },
        "radiologists": {
            "rows": radiologists_list,
            "items": radiologists_list,
            "total_assigned": total_assigned,
            "unassigned": unassigned
        },
        "inventory": {
            "films": {
                "opening": films_data.get("film_start", 0),
                "new_packet": films_data.get("film_added", 0),
                "scanned_by": scanned_by_text,
                "used": films_data.get("film_use", 0),
                "closing": films_data.get("film_closing", 0)
            },
            "contrast": contrast_data
        },
        "working_staff": working_staff_list,
        "technician_attendance": technician_attendance,
        "activity_summary": activity_summary,
        "reconciliation": reconciliation,
        "fn": {
            "num": format_closing_number,
            "curr": lambda v: format_closing_number(v, decimals=2)
        }
    }


# ---------------------------------------------------------------------------
# In-Portal Rich-Text Report Sanitizer & Word (.docx) Export (Admin Only)
# ---------------------------------------------------------------------------
from html import escape as _html_escape
from html.parser import HTMLParser as _HTMLParser

_ALLOWED_TAGS = {
    "p", "br", "div", "b", "strong", "i", "em", "u", "s",
    "h1", "h2", "h3", "h4", "ul", "ol", "li",
    "table", "thead", "tbody", "tr", "th", "td", "span",
}
_VOID_TAGS = {"br"}
_DROP_CONTENT_TAGS = {"script", "style", "xml", "iframe", "object", "embed", "meta", "link", "head"}
_SAFE_CSS_PROPS = {"text-align", "font-weight", "font-style", "text-decoration"}


class _ReportHTMLSanitizer(_HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._drop_depth = 0

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            self._drop_depth += 1
            return
        if self._drop_depth > 0 or t not in _ALLOWED_TAGS:
            return
        attr_str = ""
        for k, v in attrs:
            if k and k.lower() == "style" and v:
                kept = []
                for decl in v.split(";"):
                    if ":" not in decl:
                        continue
                    prop, val = decl.split(":", 1)
                    prop_l = prop.strip().lower()
                    val_s = val.strip()
                    if prop_l in _SAFE_CSS_PROPS and val_s and not any(bad in val_s.lower() for bad in ("expression", "javascript", "url(")):
                        kept.append(f"{prop_l}:{val_s}")
                if kept:
                    attr_str += f' style="{_html_escape(";".join(kept), quote=True)}"'
        if t in _VOID_TAGS:
            self.out.append(f"<{t}>")
        else:
            self.out.append(f"<{t}{attr_str}>")

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in _DROP_CONTENT_TAGS:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth > 0 or t not in _ALLOWED_TAGS or t in _VOID_TAGS:
            return
        self.out.append(f"</{t}>")

    def handle_data(self, data):
        if self._drop_depth == 0:
            # Collapse raw HTML source newlines/tabs (e.g. Word 70-col wrapping) into single spaces
            normalized = re.sub(r"[\r\n\t]+", " ", data)
            normalized = re.sub(r" {2,}", " ", normalized)
            self.out.append(_html_escape(normalized, quote=False))


def _encode_rich_flags(show_screening_disclaimer: bool, show_auto_header: bool, show_signature: bool = True) -> str | None:
    flags = []
    if show_screening_disclaimer:
        flags.append("screening_disclaimer")
    if not show_auto_header:
        flags.append("no_auto_header")
    if not show_signature:
        flags.append("no_signature")
    return ",".join(flags) if flags else None


def sanitize_report_html(raw_html: str) -> str:
    """Clean pasted Word/editor HTML: keep formatting & clean spacing, strip scripts, mso-* junk & yellow highlights."""
    cleaned = re.sub(r"<!--\[if[\s\S]*?<!\[endif\]-->", "", str(raw_html or ""), flags=re.IGNORECASE)
    cleaned = re.sub(r"<!--[\s\S]*?-->", "", cleaned)
    parser = _ReportHTMLSanitizer()
    parser.feed(cleaned)
    parser.close()
    res = "".join(parser.out).strip()
    # Preserve blank <p></p> or <div></div> as <p><br></p>
    res = re.sub(r"<(p|div)(\s[^>]*)?>(\s|&nbsp;|\u00a0)*</\1>", r"<\1\2><br></\1>", res, flags=re.IGNORECASE)
    # Remove blank lines immediately after a short section heading ending with ':' (e.g. Conclusion:, Incidental findings:)
    res = re.sub(
        r"(<(?:p|div|h[1-4])(?:\s[^>]*)?>(?:(?!<\/(?:p|div|h[1-4])>).){1,120}?:\s*(?:</(?:b|strong|u|i|em|span)>\s*)*</(?:p|div|h[1-4])>)\s*(?:<(?:p|div)><br></(?:p|div)>\s*)+",
        r"\1",
        res,
        flags=re.IGNORECASE,
    )
    # Collapse consecutive blank paragraphs to at most 1 blank line
    res = re.sub(r"(?:<(p|div)><br></\1>\s*){2,}", r"<\1><br></\1>", res, flags=re.IGNORECASE)
    # Strip leading & trailing blank paragraphs so Word trailing Enters never push signature to Page 2
    res = re.sub(r"^(?:<(?:p|div)><br></(?:p|div)>\s*)+", "", res, flags=re.IGNORECASE)
    res = re.sub(r"(?:\s*<(?:p|div)><br></(?:p|div)>)+$", "", res, flags=re.IGNORECASE)
    return res.strip()


class _DocxHTMLBuilder(_HTMLParser):
    """Minimal HTML -> python-docx paragraph/list/table renderer."""

    def __init__(self, doc):
        super().__init__(convert_charrefs=True)
        self.doc = doc
        self.cur_p = None
        self.bold = 0
        self.italic = 0
        self.underline = 0
        self.list_stack = []
        self.in_table = False
        self.table_rows = []
        self.cur_row = None
        self.cur_cell_parts = None

    def _ensure_p(self):
        if self.cur_p is None:
            style = None
            if self.list_stack:
                style = "List Number" if self.list_stack[-1] == "ol" else "List Bullet"
            self.cur_p = self.doc.add_paragraph(style=style)
            self.cur_p.paragraph_format.space_before = self._pt(0)
            self.cur_p.paragraph_format.space_after = self._pt(1.5)
            self.cur_p.paragraph_format.line_spacing = 1.15
        return self.cur_p

    @staticmethod
    def _pt(val):
        from docx.shared import Pt
        return Pt(val)

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t in ("b", "strong"):
            self.bold += 1
        elif t in ("i", "em"):
            self.italic += 1
        elif t == "u":
            self.underline += 1
        elif t == "h1" or t in ("h2", "h3", "h4"):
            self.cur_p = self.doc.add_paragraph()
            self.cur_p.paragraph_format.space_before = self._pt(10)
            self.cur_p.paragraph_format.space_after = self._pt(2)
            self.bold += 1
        elif t in ("ul", "ol"):
            self.cur_p = None
            self.list_stack.append(t)
        elif t == "li":
            self.cur_p = None
            self._ensure_p()
        elif t in ("p", "div"):
            if not self.in_table:
                self.cur_p = None
        elif t == "br":
            if self.in_table and self.cur_cell_parts is not None:
                self.cur_cell_parts.append("\n")
            elif self.cur_p is not None:
                self.cur_p.add_run().add_break()
            else:
                # Blank line paragraph
                self._ensure_p()
                self.cur_p = None
        elif t == "table":
            self.cur_p = None
            self.in_table = True
            self.table_rows = []
        elif t == "tr" and self.in_table:
            self.cur_row = []
        elif t in ("td", "th") and self.in_table and self.cur_row is not None:
            self.cur_cell_parts = []

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("b", "strong"):
            self.bold = max(0, self.bold - 1)
        elif t in ("i", "em"):
            self.italic = max(0, self.italic - 1)
        elif t == "u":
            self.underline = max(0, self.underline - 1)
        elif t in ("h1", "h2", "h3", "h4"):
            self.bold = max(0, self.bold - 1)
            self.cur_p = None
        elif t in ("ul", "ol"):
            if self.list_stack:
                self.list_stack.pop()
            self.cur_p = None
        elif t in ("p", "div", "li"):
            if not self.in_table:
                self.cur_p = None
        elif t in ("td", "th") and self.in_table and self.cur_row is not None:
            self.cur_row.append("".join(self.cur_cell_parts or []).strip())
            self.cur_cell_parts = None
        elif t == "tr" and self.in_table and self.cur_row is not None:
            if self.cur_row:
                self.table_rows.append(self.cur_row)
            self.cur_row = None
        elif t == "table" and self.in_table:
            self.in_table = False
            if self.table_rows:
                cols = max(len(r) for r in self.table_rows)
                tbl = self.doc.add_table(rows=len(self.table_rows), cols=cols)
                tbl.style = "Table Grid"
                for ri, rvals in enumerate(self.table_rows):
                    for ci, val in enumerate(rvals):
                        tbl.cell(ri, ci).text = val
            self.table_rows = []

    def handle_data(self, data):
        if self.in_table and self.cur_cell_parts is not None:
            self.cur_cell_parts.append(data)
            return
        if not data or (not data.strip() and self.cur_p is None):
            return
        p = self._ensure_p()
        run = p.add_run(data)
        run.font.name = "Arial MT"
        run.font.size = self._pt(9.6)
        if self.bold > 0:
            run.bold = True
        if self.italic > 0:
            run.italic = True
        if self.underline > 0:
            run.underline = True


def build_patient_report_docx(report_id: int) -> tuple[bytes, str]:
    """Generate a Word (.docx) version of a patient report matching TMC A4 letterhead margins."""
    from docx import Document
    from docx.shared import Inches, Mm, Pt
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from werkzeug.utils import secure_filename

    r = get_doctor_report_by_id(report_id)
    if r.get("report_file_url"):
        raise BadRequest("This report was uploaded as a cloud file rather than typed/pasted text.")

    doc = Document()
    sec = doc.sections[0]
    sec.page_width = Mm(210)
    sec.page_height = Mm(297)
    sec.top_margin = Inches(2.5)
    sec.bottom_margin = Mm(26)
    sec.left_margin = Mm(14)
    sec.right_margin = Mm(14)

    proto_flags = {x.strip() for x in (r.get("scanning_protocols") or "").split(",") if x.strip()}
    show_auto_hdr = "no_auto_header" not in proto_flags

    if show_auto_hdr:
        # 2-column Patient Header Table
        rep_date = r.get("reporting_date_formatted") or (r["reported_at"].split(" ")[0] if r.get("reported_at") else "-")
        exam_date = r.get("examination_date_formatted") or (r["assigned_at"].split(" ")[0] if r.get("assigned_at") else "-")
        hdr_rows = [
            ("I.D #:", str(r.get("display_booking_id") or r.get("booking_id") or "-"), "Reporting Date:", rep_date),
            ("Patient Name:", str(r.get("patient_name") or "-"), "Examination Date:", exam_date),
            ("Age / Sex:", f"{r.get('age', '-')} Y / {str(r.get('gender') or '-').upper()}", "Referred By:", str(r.get("referred_doctor") or "Self")),
        ]
        tbl = doc.add_table(rows=len(hdr_rows), cols=4)
        widths = [Mm(30), Mm(61), Mm(34), Mm(57)]
        for ri, (l1, v1, l2, v2) in enumerate(hdr_rows):
            cells = tbl.rows[ri].cells
            vals = [(l1, True), (v1, False), (l2, True), (v2, False)]
            for ci, (txt, is_lbl) in enumerate(vals):
                cells[ci].width = widths[ci]
                p = cells[ci].paragraphs[0]
                p.paragraph_format.space_before = Pt(1)
                p.paragraph_format.space_after = Pt(2)
                run = p.add_run(txt)
                run.font.name = "Arial MT"
                run.font.size = Pt(9.5)
                run.bold = True
                if ri == len(hdr_rows) - 1:
                    tcPr = cells[ci]._tc.get_or_add_tcPr()
                    tcBorders = OxmlElement("w:tcBorders")
                    bottom = OxmlElement("w:bottom")
                    bottom.set(qn("w:val"), "single")
                    bottom.set(qn("w:sz"), "12")
                    bottom.set(qn("w:color"), "000000")
                    tcBorders.append(bottom)
                    tcPr.append(tcBorders)

    # Screening Disclaimer Box (immediately after Patient Details line)
    if "screening_disclaimer" in proto_flags:
        dtbl = doc.add_table(rows=1, cols=1)
        dtbl.style = "Table Grid"
        dp = dtbl.cell(0, 0).paragraphs[0]
        dp.paragraph_format.space_before = Pt(2)
        dp.paragraph_format.space_after = Pt(2)
        drun = dp.add_run(
            "This is a limited study conducted on the advice of the referring physician to rule out any gross pathology. "
            "Further information if required may be available from a complete study of the region in question."
        )
        drun.font.name = "Arial MT"
        drun.font.size = Pt(8.5)
        drun.italic = True

    if show_auto_hdr:
        # Test Title (after Screening box, with 1-line space after)
        tp = doc.add_paragraph()
        tp.paragraph_format.space_before = Pt(10)
        tp.paragraph_format.space_after = Pt(12)
        trun = tp.add_run(str(r.get("test_name") or "REPORT").upper())
        trun.font.name = "Arial MT"
        trun.font.size = Pt(10)
        trun.bold = True
        trun.underline = True

    # Report Body (rich HTML or legacy structured fields)
    if r.get("file_mime_type") == "text/html":
        builder = _DocxHTMLBuilder(doc)
        builder.feed(r.get("findings") or "")
        builder.close()
    else:
        for lbl, key in [
            ("Clinical Information:", "clinical_info"),
            ("Scanning Protocol:", "scanning_protocols"),
            ("Findings:", "findings"),
            ("Incidental Findings:", "incidental_findings"),
            ("Conclusion:", "conclusion"),
        ]:
            val = r.get(key)
            if not val:
                continue
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            lr = p.add_run(lbl + "\n")
            lr.font.name = "Arial"
            lr.font.size = Pt(9.6)
            lr.bold = True
            lr.underline = True
            vr = p.add_run(str(val))
            vr.font.name = "Arial"
            vr.font.size = Pt(9.6)
            if key == "conclusion":
                vr.bold = True

    # Signature Block (when enabled)
    if "no_signature" not in proto_flags:
        sig = r.get("doctor_signature") or {}
        sp = doc.add_paragraph()
        sp.paragraph_format.space_before = Pt(18)
        sp.paragraph_format.space_after = Pt(2)
        s1 = sp.add_run("Electronically signed by\n")
        s1.font.name = "Arial MT"
        s1.font.size = Pt(9)
        s1.italic = True
        s2 = sp.add_run(f"{sig.get('name') or 'RADIOLOGIST'}\n")
        s2.font.name = "Arial MT"
        s2.font.size = Pt(9.6)
        s2.bold = True
        degs = sig.get("degrees") or ""
        ttl = sig.get("title") or ""
        s3 = sp.add_run("\n".join(x for x in (degs, ttl) if x))
        s3.font.name = "Arial MT"
        s3.font.size = Pt(9)

    buf = io.BytesIO()
    doc.save(buf)
    safe_pat = secure_filename(r.get("patient_name") or "Patient") or "Patient"
    disp_bid = r.get("display_booking_id") or r.get("booking_id") or report_id
    return buf.getvalue(), f"Report_B{disp_bid}_{safe_pat}.docx"
