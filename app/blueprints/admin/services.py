from venv import logger
from datetime import datetime, timedelta, timezone
from app.extensions import db
from app.models import Branch, Role, User, Department, TestBooking, TestBookingDetails, Referred, Test_registration
from app.models.referred import ReferralShare
from app.models.expenses import Expenses
from sqlalchemy import cast, Integer, func
from sqlalchemy.exc import SQLAlchemyError
from app.utils.timezone import to_local

def create_branch(data):
    branch = Branch(
        branch_name=data.get('branch_name'),
        contact_number=data.get('contact_number'),
        additional_contact_number=data.get('additional_contact_number'),
        address=data.get('address'),
        description=data.get('description'),
        created_by=data.get('created_by')  # assuming this is a user.id
    )
    db.session.add(branch)
    db.session.commit()
    return {"message": "Branch created successfully", "id": branch.id}

# 2. Update Branch
def update_branch(branch_id, data):
    branch = Branch.query.get(branch_id)
    if not branch:
        return {"error": "Branch not found"}

    branch.branch_name = data.get('branch_name', branch.branch_name)
    branch.contact_number = data.get('contact_number', branch.contact_number)
    branch.additional_contact_number = data.get('additional_contact_number', branch.additional_contact_number)
    branch.address = data.get('address', branch.address)
    branch.description = data.get('description', branch.description)
    branch.updated_by = data.get('updated_by', branch.updated_by)

    db.session.commit()
    return {"message": "Branch updated successfully"}

# 3. Get All Branches

def get_all_branches():
    try:
        # Cast branch.created_by to Integer to match user.id
        results = db.session.query(
            Branch, 
            User.name.label('created_by_name')
        ).join(
            User, 
            User.id == cast(Branch.created_by, Integer) # Use cast here
        ).all()

        return [
            {
                "id": b.Branch.id,
                "branch_name": b.Branch.branch_name,
                "contact_number": b.Branch.contact_number,
                "additional_contact_number": b.Branch.additional_contact_number,
                "address": b.Branch.address,
                "description": b.Branch.description,
                "created_by": b.created_by_name,
                "is_active": b.Branch.is_active
            }
            for b in results
        ]
    except Exception as e:
        print(f"Error: {str(e)}")
        raise e

# 4. Get Branch by ID
def get_branch_by_id(branch_id):
    try:
        branch = (
            db.session.query(
                Branch.id,
                Branch.branch_name,
                Branch.contact_number,
                Branch.additional_contact_number,
                Branch.address,
                Branch.description,
                User.name.label("created_by_name"),
                Branch.is_active,
                Branch.created_at
            )
            .outerjoin(User, User.id == cast(Branch.created_by, Integer))
            .filter(Branch.id == branch_id)
            .first()
        )
    except SQLAlchemyError as e:
        logger.error(f"SQL error in get_branch_by_id for branch {branch_id}. Bad data in Branch.created_by? Error: {e}")
        db.session.rollback()
        # Fallback without the User join
        branch = (
            db.session.query(
                Branch.id,
                Branch.branch_name,
                Branch.contact_number,
                Branch.additional_contact_number,
                Branch.address,
                Branch.description,
                Branch.is_active,
                Branch.created_at,
                Branch.created_by
            )
            .filter(Branch.id == branch_id)
            .first()
        )
        if not branch:
            return {"error": "Branch not found"}
            
        return {
            "id": branch.id,
            "branch_name": branch.branch_name,
            "contact_number": branch.contact_number,
            "additional_contact_number": branch.additional_contact_number,
            "address": branch.address,
            "description": branch.description,
            "created_by": f"Invalid ID: {branch.created_by}",
            "is_active": branch.is_active,
            "created_at": branch.created_at
        }

    if not branch:
        return {"error": "Branch not found"}

    return {
        "id": branch.id,
        "branch_name": branch.branch_name,
        "contact_number": branch.contact_number,
        "additional_contact_number": branch.additional_contact_number,
        "address": branch.address,
        "description": branch.description,
        "created_by": branch.created_by_name,
        "is_active": branch.is_active,
        "created_at": branch.created_at
    }

# 5. Activate / Deactivate Branch
def toggle_branch_status(branch_id, is_active):
    branch = Branch.query.get(branch_id)
    if not branch:
        return {"error": "Branch not found"}

    branch.is_active = bool(is_active)
    db.session.commit()

    return {
        "message": f"Branch {'activated' if branch.is_active else 'deactivated'} successfully",
        "is_active": branch.is_active
    }

def get_all_branches_service():
    try:
        branches = Branch.query.filter(Branch.is_active == True).all()
        return [
            {
                "id": branch.id,
                "name": branch.branch_name
            }
            for branch in branches
        ]
    except SQLAlchemyError as e:
        print(f"Database error while fetching branches: {str(e)}")
        raise
    except Exception as e:
        print(f"Unexpected error in get_all_branches_service: {str(e)}")
        raise


def get_all_roles_service():
    try:
        roles = Role.query.all()
        return [
            {
                "id": role.id,
                "name": role.role
            }
            for role in roles
        ]
    except SQLAlchemyError as e:
        print(f"Database error while fetching roles: {str(e)}")
        raise
    except Exception as e:
        print(f"Unexpected error in get_all_roles_service: {str(e)}")
        raise

def get_all_department_service():
    try:
        departments = Department.query.all()
        return [
            {
                "id": department.id,
                "name": department.name
            }
            for department in departments
        ]
    except SQLAlchemyError as e:
        print(f"Database error while fetching departments: {str(e)}")
        raise
    except Exception as e:
        print(f"Unexpected error in get_all_departments_service: {str(e)}")
        raise


def get_dashboard_summary(branch_id):
    """Ultra-fast single-roundtrip Admin dashboard summary via consolidated PostgreSQL CTEs."""
    from sqlalchemy import text
    from zoneinfo import ZoneInfo

    from app.shift_guard import close_stale_shifts
    close_stale_shifts()

    now_utc = datetime.now(timezone.utc)
    local_tz = ZoneInfo("Asia/Karachi")
    now_local = now_utc.astimezone(local_tz)
    # Lab day: before 08:00 local counts as previous lab day
    lab_today = (now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()
    lab_yesterday = lab_today - timedelta(days=1)
    month_start_date = lab_today.replace(day=1)

    start_today_utc = datetime(lab_today.year, lab_today.month, lab_today.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
    end_today_utc = start_today_utc + timedelta(hours=20)
    start_yest_utc = start_today_utc - timedelta(days=1)
    end_yest_utc = start_yest_utc + timedelta(hours=20)
    start_month_utc = datetime(month_start_date.year, month_start_date.month, month_start_date.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
    trend_start_date = now_utc.date() - timedelta(days=13)

    sql = text("""
        WITH br AS (
            SELECT branch_name FROM branch WHERE id = :branch_id LIMIT 1
        ),
        bk_agg AS (
            SELECT
                COUNT(*) FILTER (
                    WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
                      AND create_at >= :start_today AND create_at <= :end_today
                ) AS todays_bookings,
                COUNT(*) FILTER (
                    WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
                      AND create_at >= :start_yest AND create_at <= :end_yest
                ) AS yesterdays_bookings,
                COUNT(*) FILTER (
                    WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
                      AND create_at >= :start_month
                ) AS month_bookings_count,
                COUNT(*) FILTER (
                    WHERE is_appointment IS TRUE
                      AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
                      AND create_at >= :start_today AND create_at <= :end_today
                ) AS today_appointments,
                COUNT(*) FILTER (
                    WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
                      AND (is_appointment IS FALSE OR is_appointment IS NULL)
                      AND COALESCE(queued_at, create_at) >= :start_today
                      AND COALESCE(queued_at, create_at) <= :end_today
                ) AS tech_total_today,
                COUNT(*) FILTER (
                    WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
                      AND (is_appointment IS FALSE OR is_appointment IS NULL)
                      AND COALESCE(queued_at, create_at) >= :start_today
                      AND COALESCE(queued_at, create_at) <= :end_today
                      AND COALESCE(tech_work_status, '') IN ('Done', 'Attended')
                ) AS tech_attended_today
            FROM test_booking
            WHERE branch_id = :branch_id
        ),
        pay_agg AS (
            SELECT
                COALESCE(SUM(amount) FILTER (WHERE payment_date >= :start_today AND payment_date <= :end_today), 0) AS todays_collection,
                COALESCE(SUM(amount) FILTER (WHERE payment_date >= :start_yest AND payment_date <= :end_yest), 0) AS yesterdays_collection,
                COALESCE(SUM(amount) FILTER (WHERE payment_date >= :start_month), 0) AS month_collection
            FROM payment_transactions
            WHERE branch_id = :branch_id AND direction = 'IN'
        ),
        due_agg AS (
            SELECT
                COALESCE(SUM(CASE WHEN tb.due_amount > 0 THEN tb.due_amount ELSE 0 END), 0)
                + COALESCE(SUM(CASE WHEN tb.is_transferred_out IS TRUE AND dest.due_amount > 0 THEN dest.due_amount ELSE 0 END), 0) AS total_due,
                COUNT(*) FILTER (
                    WHERE tb.due_amount > 0 OR (tb.is_transferred_out IS TRUE AND dest.due_amount > 0)
                ) AS due_cases_count
            FROM test_booking tb
            LEFT JOIN test_booking dest ON dest.id = tb.transferred_to_booking_id
            WHERE tb.branch_id = :branch_id
        ),
        exp_agg AS (
            SELECT
                COALESCE(SUM(amount), 0) AS month_expenses,
                COALESCE(SUM(amount) FILTER (WHERE created_at >= :start_today AND created_at <= :end_today), 0) AS todays_expenses
            FROM expenses
            WHERE branch_id = :branch_id AND is_deleted IS FALSE AND created_at >= :month_start_date
        ),
        film_agg AS (
            SELECT
                COALESCE(SUM(CASE WHEN transaction_type IN ('IN', 'ADJUST') THEN quantity ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN transaction_type = 'OUT' THEN quantity ELSE 0 END), 0) AS films_balance
            FROM film_inventory_transactions
            WHERE branch_id = :branch_id
        ),
        shift_agg AS (
            SELECT COUNT(*) AS active_shifts_count
            FROM shift_sessions
            WHERE branch_id = :branch_id AND status = 'Open'
        ),
        appr_agg AS (
            SELECT
                (SELECT COUNT(*) FROM refund_approval_requests WHERE status = 'Pending') AS pending_refunds,
                (SELECT COUNT(*) FROM inventory_out_requests WHERE status = 'Pending') AS pending_inventory,
                (SELECT COUNT(*) FROM inter_branch_settlements WHERE status = 'Pending') AS pending_settlements
        ),
        trend_pay AS (
            SELECT DATE(payment_date) AS d, COALESCE(SUM(amount), 0) AS amount
            FROM payment_transactions
            WHERE branch_id = :branch_id AND direction = 'IN' AND payment_date >= :trend_start_date
            GROUP BY DATE(payment_date)
        ),
        trend_bk AS (
            SELECT DATE(create_at) AS d, COUNT(*) AS cnt
            FROM test_booking
            WHERE branch_id = :branch_id
              AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
              AND create_at >= :trend_start_date
            GROUP BY DATE(create_at)
        ),
        trend_json AS (
            SELECT COALESCE(json_agg(
                json_build_object(
                    'date', TO_CHAR(tp.d, 'YYYY-MM-DD'),
                    'amount', tp.amount::float,
                    'bookings', COALESCE(tb.cnt, 0)
                ) ORDER BY tp.d
            ), '[]'::json) AS arr
            FROM trend_pay tp
            LEFT JOIN trend_bk tb ON tb.d = tp.d
        ),
        trend_month_pay AS (
            SELECT DATE(payment_date AT TIME ZONE 'Asia/Karachi') AS d, COALESCE(SUM(amount), 0) AS amount
            FROM payment_transactions
            WHERE branch_id = :branch_id AND direction = 'IN' AND payment_date >= :start_month
            GROUP BY DATE(payment_date AT TIME ZONE 'Asia/Karachi')
        ),
        trend_month_bk AS (
            SELECT DATE(create_at AT TIME ZONE 'Asia/Karachi') AS d, COUNT(*) AS cnt
            FROM test_booking
            WHERE branch_id = :branch_id
              AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
              AND create_at >= :start_month
            GROUP BY DATE(create_at AT TIME ZONE 'Asia/Karachi')
        ),
        trend_month_json AS (
            SELECT COALESCE(json_agg(
                json_build_object(
                    'date', TO_CHAR(COALESCE(tp.d, tb.d), 'YYYY-MM-DD'),
                    'amount', COALESCE(tp.amount, 0)::float,
                    'bookings', COALESCE(tb.cnt, 0)
                ) ORDER BY COALESCE(tp.d, tb.d)
            ), '[]'::json) AS arr
            FROM trend_month_pay tp
            FULL OUTER JOIN trend_month_bk tb ON tb.d = tp.d
        ),
        trend_today_pay AS (
            SELECT DATE_TRUNC('hour', payment_date AT TIME ZONE 'Asia/Karachi') AS h, COALESCE(SUM(amount), 0) AS amount
            FROM payment_transactions
            WHERE branch_id = :branch_id AND direction = 'IN'
              AND payment_date >= :start_today AND payment_date <= :end_today
            GROUP BY DATE_TRUNC('hour', payment_date AT TIME ZONE 'Asia/Karachi')
        ),
        trend_today_bk AS (
            SELECT DATE_TRUNC('hour', create_at AT TIME ZONE 'Asia/Karachi') AS h, COUNT(*) AS cnt
            FROM test_booking
            WHERE branch_id = :branch_id
              AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
              AND create_at >= :start_today AND create_at <= :end_today
            GROUP BY DATE_TRUNC('hour', create_at AT TIME ZONE 'Asia/Karachi')
        ),
        trend_today_json AS (
            SELECT COALESCE(json_agg(
                json_build_object(
                    'date', TO_CHAR(COALESCE(tp.h, tb.h), 'HH12 AM'),
                    'amount', COALESCE(tp.amount, 0)::float,
                    'bookings', COALESCE(tb.cnt, 0)
                ) ORDER BY COALESCE(tp.h, tb.h)
            ), '[]'::json) AS arr
            FROM trend_today_pay tp
            FULL OUTER JOIN trend_today_bk tb ON tb.h = tp.h
        ),
        cat_rows AS (
            SELECT COALESCE(tr.category, 'Other') AS label, COUNT(tbd.id) AS cnt
            FROM test_booking_details tbd
            JOIN test_registration tr ON tr.id = tbd.test_id
            JOIN test_booking tb ON tb.id = tbd.booking_id
            WHERE tb.branch_id = :branch_id
              AND (tb.is_transferred_out IS FALSE OR tb.is_transferred_out IS NULL)
              AND tb.create_at >= :month_start_date
            GROUP BY COALESCE(tr.category, 'Other')
            ORDER BY cnt DESC
        ),
        cat_json AS (
            SELECT COALESCE(json_agg(json_build_object('label', label, 'count', cnt)), '[]'::json) AS arr
            FROM cat_rows
        ),
        cat_today_rows AS (
            SELECT COALESCE(tr.category, 'Other') AS label, COUNT(tbd.id) AS cnt
            FROM test_booking_details tbd
            JOIN test_registration tr ON tr.id = tbd.test_id
            JOIN test_booking tb ON tb.id = tbd.booking_id
            WHERE tb.branch_id = :branch_id
              AND (tb.is_transferred_out IS FALSE OR tb.is_transferred_out IS NULL)
              AND tb.create_at >= :start_today AND tb.create_at <= :end_today
            GROUP BY COALESCE(tr.category, 'Other')
            ORDER BY cnt DESC
        ),
        cat_today_json AS (
            SELECT COALESCE(json_agg(json_build_object('label', label, 'count', cnt)), '[]'::json) AS arr
            FROM cat_today_rows
        ),
        doc_rows AS (
            SELECT r.name AS name, COUNT(rs.id) AS cnt
            FROM referral_share rs
            JOIN referred r ON r.id = rs.referred_id
            JOIN test_booking tb ON tb.id = rs.booking_id
            WHERE tb.branch_id = :branch_id AND tb.create_at >= :month_start_date
            GROUP BY r.name
            ORDER BY cnt DESC
            LIMIT 5
        ),
        doc_json AS (
            SELECT COALESCE(json_agg(json_build_object('name', name, 'count', cnt)), '[]'::json) AS arr
            FROM doc_rows
        ),
        doc_today_rows AS (
            SELECT r.name AS name, COUNT(rs.id) AS cnt
            FROM referral_share rs
            JOIN referred r ON r.id = rs.referred_id
            JOIN test_booking tb ON tb.id = rs.booking_id
            WHERE tb.branch_id = :branch_id
              AND tb.create_at >= :start_today AND tb.create_at <= :end_today
            GROUP BY r.name
            ORDER BY cnt DESC
            LIMIT 5
        ),
        doc_today_json AS (
            SELECT COALESCE(json_agg(json_build_object('name', name, 'count', cnt)), '[]'::json) AS arr
            FROM doc_today_rows
        ),
        rec_rows AS (
            SELECT
                tb.id,
                CASE WHEN tb.is_transferred_in IS TRUE AND tb.transferred_from_booking_id IS NOT NULL
                     THEN tb.transferred_from_booking_id ELSE tb.id END AS display_id,
                tb.mr_no,
                tb.patient_name,
                COALESCE(tb.net_receivable, 0)::float AS net_receivable,
                COALESCE(tb.paid_amount, 0)::float AS paid_amount,
                COALESCE(tb.due_amount, 0)::float AS due_amount,
                tb.create_at,
                COALESCE(tb.is_transferred_in, FALSE) AS is_transferred_in,
                COALESCE(tb.is_transferred_out, FALSE) AS is_transferred_out,
                (SELECT COUNT(*) FROM test_booking_details tbd WHERE tbd.booking_id = tb.id) AS tests_count
            FROM test_booking tb
            WHERE tb.branch_id = :branch_id
            ORDER BY tb.create_at DESC
            LIMIT 8
        ),
        rec_json AS (
            SELECT COALESCE(json_agg(
                json_build_object(
                    'booking_id', display_id,
                    'mr_no', COALESCE(mr_no, ''),
                    'patient', patient_name,
                    'amount', net_receivable,
                    'paid_amount', paid_amount,
                    'due_amount', due_amount,
                    'tests_count', tests_count,
                    'create_at_iso', create_at,
                    'is_transferred_in', is_transferred_in,
                    'is_transferred_out', is_transferred_out,
                    'status', CASE WHEN due_amount = 0 THEN 'Paid' ELSE 'Due' END
                ) ORDER BY create_at DESC
            ), '[]'::json) AS arr
            FROM rec_rows
        ),
        rec_today_rows AS (
            SELECT
                tb.id,
                CASE WHEN tb.is_transferred_in IS TRUE AND tb.transferred_from_booking_id IS NOT NULL
                     THEN tb.transferred_from_booking_id ELSE tb.id END AS display_id,
                tb.mr_no,
                tb.patient_name,
                COALESCE(tb.net_receivable, 0)::float AS net_receivable,
                COALESCE(tb.paid_amount, 0)::float AS paid_amount,
                COALESCE(tb.due_amount, 0)::float AS due_amount,
                tb.create_at,
                COALESCE(tb.is_transferred_in, FALSE) AS is_transferred_in,
                COALESCE(tb.is_transferred_out, FALSE) AS is_transferred_out,
                (SELECT COUNT(*) FROM test_booking_details tbd WHERE tbd.booking_id = tb.id) AS tests_count
            FROM test_booking tb
            WHERE tb.branch_id = :branch_id
              AND tb.create_at >= :start_today AND tb.create_at <= :end_today
            ORDER BY tb.create_at DESC
            LIMIT 8
        ),
        rec_today_json AS (
            SELECT COALESCE(json_agg(
                json_build_object(
                    'booking_id', display_id,
                    'mr_no', COALESCE(mr_no, ''),
                    'patient', patient_name,
                    'amount', net_receivable,
                    'paid_amount', paid_amount,
                    'due_amount', due_amount,
                    'tests_count', tests_count,
                    'create_at_iso', create_at,
                    'is_transferred_in', is_transferred_in,
                    'is_transferred_out', is_transferred_out,
                    'status', CASE WHEN due_amount = 0 THEN 'Paid' ELSE 'Due' END
                ) ORDER BY create_at DESC
            ), '[]'::json) AS arr
            FROM rec_today_rows
        )
        SELECT
            COALESCE((SELECT branch_name FROM br), 'All Branches') AS branch_name,
            bk.todays_bookings,
            bk.yesterdays_bookings,
            bk.month_bookings_count,
            bk.today_appointments,
            bk.tech_total_today,
            bk.tech_attended_today,
            pay.todays_collection::float AS todays_collection,
            pay.yesterdays_collection::float AS yesterdays_collection,
            pay.month_collection::float AS month_collection,
            due.total_due::float AS total_due,
            due.due_cases_count,
            exp.month_expenses::float AS month_expenses,
            exp.todays_expenses::float AS todays_expenses,
            flm.films_balance,
            shf.active_shifts_count,
            app.pending_refunds,
            app.pending_inventory,
            app.pending_settlements,
            trd.arr AS trend_arr,
            trdm.arr AS trend_month_arr,
            trdt.arr AS trend_today_arr,
            cat.arr AS cat_arr,
            catt.arr AS cat_today_arr,
            doc.arr AS doc_arr,
            doct.arr AS doc_today_arr,
            rec.arr AS rec_arr,
            rect.arr AS rec_today_arr
        FROM bk_agg bk, pay_agg pay, due_agg due, exp_agg exp, film_agg flm,
             shift_agg shf, appr_agg app, trend_json trd, trend_month_json trdm,
             trend_today_json trdt, cat_json cat, cat_today_json catt, doc_json doc,
             doc_today_json doct, rec_json rec, rec_today_json rect
    """)

    row = db.session.execute(sql, {
        "branch_id": branch_id,
        "start_today": start_today_utc,
        "end_today": end_today_utc,
        "start_yest": start_yest_utc,
        "end_yest": end_yest_utc,
        "start_month": start_month_utc,
        "month_start_date": month_start_date,
        "trend_start_date": trend_start_date,
    }).mappings().first()

    todays_bookings = int(row["todays_bookings"] or 0)
    yesterdays_bookings = int(row["yesterdays_bookings"] or 0)
    month_bookings_count = int(row["month_bookings_count"] or 0)
    today_appointments = int(row["today_appointments"] or 0)
    tech_total_today = int(row["tech_total_today"] or 0)
    tech_attended_today = int(row["tech_attended_today"] or 0)
    tech_waiting_today = max(0, tech_total_today - tech_attended_today)

    todays_col_f = float(row["todays_collection"] or 0)
    yest_col_f = float(row["yesterdays_collection"] or 0)
    month_col_f = float(row["month_collection"] or 0)
    month_exp_f = float(row["month_expenses"] or 0)
    todays_exp_f = float(row["todays_expenses"] or 0)
    total_due = float(row["total_due"] or 0)
    due_cases_count = int(row["due_cases_count"] or 0)
    films_balance = int(row["films_balance"] or 0)
    active_shifts_count = int(row["active_shifts_count"] or 0)
    pending_refunds = int(row["pending_refunds"] or 0)
    pending_inventory = int(row["pending_inventory"] or 0)
    pending_settlements = int(row["pending_settlements"] or 0)

    trend_list = list(row["trend_arr"] or [])
    total_14d = sum(float(item.get("amount") or 0) for item in trend_list)
    avg_14d = round(total_14d / len(trend_list), 2) if trend_list else 0.0
    peak_day = max(trend_list, key=lambda x: float(x.get("amount") or 0)) if trend_list else None

    def _format_recent_list(raw_items):
        out_list = []
        for item in raw_items:
            dt_val = None
            iso_s = item.get("create_at_iso")
            if iso_s:
                try:
                    dt_val = datetime.fromisoformat(str(iso_s).replace("Z", "+00:00"))
                except Exception:
                    dt_val = None
            out_list.append({
                "booking_id": item.get("booking_id"),
                "mr_no": item.get("mr_no", ""),
                "patient": item.get("patient", ""),
                "amount": float(item.get("amount") or 0),
                "paid_amount": float(item.get("paid_amount") or 0),
                "due_amount": float(item.get("due_amount") or 0),
                "tests_count": int(item.get("tests_count") or 0),
                "date": to_local(dt_val, "%d-%b-%Y") if dt_val else "",
                "time": to_local(dt_val, "%I:%M %p") if dt_val else "",
                "is_transferred_in": bool(item.get("is_transferred_in")),
                "is_transferred_out": bool(item.get("is_transferred_out")),
                "status": item.get("status", "Paid"),
            })
        return out_list

    recent_formatted = _format_recent_list(list(row["rec_arr"] or []))
    recent_today_formatted = _format_recent_list(list(row["rec_today_arr"] or []))

    collection_delta_pct = None
    if yest_col_f > 0:
        collection_delta_pct = round(((todays_col_f - yest_col_f) / yest_col_f) * 100.0, 1)
    elif todays_col_f > 0:
        collection_delta_pct = 100.0

    expense_ratio_pct = round((month_exp_f / month_col_f) * 100.0, 1) if month_col_f > 0 else 0.0
    today_expense_ratio_pct = round((todays_exp_f / todays_col_f) * 100.0, 1) if todays_col_f > 0 else 0.0
    avg_ticket_today = round(todays_col_f / todays_bookings, 2) if todays_bookings > 0 else 0.0

    # All pending approval & review requests across all 6 queues (top 3 for card preview, all_items for Quick Action dropdown)
    preview_items = []
    all_pending_items = []
    pending_discounts = 0
    pending_overtime = 0
    pending_doctor_msgs = 0
    try:
        from app.models.test_booking import (
            RefundApprovalRequest,
            InterBranchSettlement,
            DiscountReviewRequest,
            DoctorMessageApproval,
        )
        from app.models.inventory import InventoryOutRequest
        from app.models.payroll import EmployeeOvertimeLog, Employee
        from app.models.branch import Branch

        br_map = {b.id: b.branch_name for b in Branch.query.all()}

        pending_discounts = DiscountReviewRequest.query.filter_by(status="Pending").count()
        pending_overtime = EmployeeOvertimeLog.query.filter(
            EmployeeOvertimeLog.approval_status == "PENDING",
            EmployeeOvertimeLog.is_deleted == False,
        ).count()
        pending_doctor_msgs = DoctorMessageApproval.query.filter_by(status="Pending").count()

        for r in (
            RefundApprovalRequest.query.filter_by(status="Pending")
            .order_by(RefundApprovalRequest.requested_at.desc())
            .limit(50)
            .all()
        ):
            br_short = (br_map.get(r.branch_id) or f"Br {r.branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            all_pending_items.append({
                "id": r.id,
                "type": "Refund",
                "label": f"#{r.booking_id} {r.patient_name or 'Patient'}",
                "detail": f"{br_short} • {(r.reason or 'Refund request')[:90]}",
                "meta": f"Rs. {float(r.refund_amount or 0):,.0f}",
                "ts": r.requested_at.isoformat() if r.requested_at else "",
                "time": to_local(r.requested_at, "%d %b, %I:%M %p") if r.requested_at else "",
            })

        for inv in (
            InventoryOutRequest.query.filter_by(status="Pending")
            .order_by(InventoryOutRequest.requested_at.desc())
            .limit(50)
            .all()
        ):
            item_lbl = inv.custom_item_name or inv.item_type or "Item"
            br_short = (br_map.get(inv.branch_id) or f"Br {inv.branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            all_pending_items.append({
                "id": inv.id,
                "type": "Inventory",
                "label": f"#{inv.unit_code} {item_lbl}",
                "detail": f"{br_short} • {(getattr(inv, 'note', None) or 'Inventory out request')[:90]}",
                "meta": f"{inv.units_per_pack}u",
                "ts": inv.requested_at.isoformat() if inv.requested_at else "",
                "time": to_local(inv.requested_at, "%d %b, %I:%M %p") if inv.requested_at else "",
            })

        for st in (
            InterBranchSettlement.query.filter_by(status="Pending")
            .order_by(InterBranchSettlement.created_at.desc())
            .limit(50)
            .all()
        ):
            fb = (br_map.get(st.from_branch_id) or f"Br {st.from_branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            tb = (br_map.get(st.to_branch_id) or f"Br {st.to_branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            all_pending_items.append({
                "id": st.id,
                "type": "Settlement",
                "label": f"{fb} -> {tb}",
                "detail": (st.description or f"Booking #{st.booking_id or '-'} • {st.patient_name or ''}").strip(" •")[:95],
                "meta": f"Rs. {float(st.amount or 0):,.0f}",
                "ts": st.created_at.isoformat() if st.created_at else "",
                "time": to_local(st.created_at, "%d %b, %I:%M %p") if st.created_at else "",
            })

        for dr in (
            DiscountReviewRequest.query.filter_by(status="Pending")
            .order_by(DiscountReviewRequest.created_at.desc())
            .limit(50)
            .all()
        ):
            br_short = (br_map.get(dr.branch_id) or f"Br {dr.branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            all_pending_items.append({
                "id": dr.id,
                "type": "Discount",
                "label": f"#{dr.booking_id} {dr.patient_name or 'Patient'}",
                "detail": f"{br_short} • Disc Rs. {float(dr.actual_discount_amount or 0):,.0f} (Max Rs. {float(dr.max_allowed_discount or 0):,.0f})",
                "meta": f"+Rs. {float(dr.excess_discount_amount or 0):,.0f} excess",
                "ts": dr.created_at.isoformat() if dr.created_at else "",
                "time": to_local(dr.created_at, "%d %b, %I:%M %p") if dr.created_at else "",
            })

        for ot, emp_nm in (
            db.session.query(EmployeeOvertimeLog, Employee.name)
            .outerjoin(Employee, Employee.id == EmployeeOvertimeLog.employee_id)
            .filter(
                EmployeeOvertimeLog.approval_status == "PENDING",
                EmployeeOvertimeLog.is_deleted == False,
            )
            .order_by(EmployeeOvertimeLog.created_at.desc())
            .limit(50)
            .all()
        ):
            br_short = (br_map.get(ot.branch_id) or f"Br {ot.branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            mode_lbl = "Cash Paid" if ot.payout_mode == "CASH_EXPENSE" else "Payroll"
            all_pending_items.append({
                "id": ot.id,
                "type": "Overtime",
                "label": f"{emp_nm or 'Employee'} ({mode_lbl})",
                "detail": f"{br_short} • {(ot.reason or 'Overtime review')[:85]}",
                "meta": f"Rs. {float(ot.amount or 0):,.0f}",
                "ts": ot.created_at.isoformat() if ot.created_at else "",
                "time": to_local(ot.created_at, "%d %b, %I:%M %p") if ot.created_at else "",
            })

        for dm in (
            DoctorMessageApproval.query.filter_by(status="Pending")
            .order_by(DoctorMessageApproval.created_at.desc())
            .limit(50)
            .all()
        ):
            br_short = (br_map.get(dm.branch_id) or f"Br {dm.branch_id}").replace(" Branch", "").replace(" BRANCH", "")
            all_pending_items.append({
                "id": dm.id,
                "type": "WhatsApp",
                "label": f"Dr. {dm.doctor_name or 'Doctor'} • #{dm.booking_id}",
                "detail": f"{br_short} • {dm.patient_name or 'Patient'} ({dm.trigger_type or 'New Booking'})",
                "meta": dm.doctor_phone or dm.normalized_phone or "",
                "ts": dm.created_at.isoformat() if dm.created_at else "",
                "time": to_local(dm.created_at, "%d %b, %I:%M %p") if dm.created_at else "",
            })

        all_pending_items.sort(key=lambda x: x.get("ts") or "", reverse=True)
        preview_items = all_pending_items[:3]
    except Exception as _prev_err:
        print("Pending approvals preview skipped:", _prev_err)

    return {
        "branch_name": row["branch_name"],
        "lab_day_label": lab_today.strftime("%d %b %Y"),
        "synced_at": to_local(now_utc, "%I:%M:%S %p"),
        "todays_bookings": todays_bookings,
        "yesterdays_bookings": yesterdays_bookings,
        "bookings_delta": todays_bookings - yesterdays_bookings,
        "month_bookings_count": month_bookings_count,
        "today_appointments": today_appointments,
        "todays_collection": todays_col_f,
        "yesterdays_collection": yest_col_f,
        "collection_delta_pct": collection_delta_pct,
        "avg_ticket_today": avg_ticket_today,
        "month_collection": month_col_f,
        "month_net_cash": round(month_col_f - month_exp_f, 2),
        "total_due": total_due,
        "due_cases_count": due_cases_count,
        "month_expenses": month_exp_f,
        "todays_expenses": todays_exp_f,
        "expense_ratio_pct": expense_ratio_pct,
        "today_expense_ratio_pct": today_expense_ratio_pct,
        "today_net_cash": round(todays_col_f - todays_exp_f, 2),
        "films_balance": films_balance,
        "active_shifts_count": active_shifts_count,
        "tech_queue": {
            "attended": tech_attended_today,
            "waiting": tech_waiting_today,
            "total": tech_total_today,
        },
        "pending_approvals": {
            "refund_requests": pending_refunds,
            "inventory_out": pending_inventory,
            "settlements": pending_settlements,
            "discount_reviews": pending_discounts,
            "overtime_reviews": pending_overtime,
            "doctor_messages": pending_doctor_msgs,
            "total": pending_refunds + pending_inventory + pending_settlements + pending_discounts + pending_overtime + pending_doctor_msgs,
            "items": preview_items,
            "all_items": all_pending_items,
        },
        "trend": trend_list,
        "trend_month": list(row["trend_month_arr"] or []),
        "trend_today": list(row["trend_today_arr"] or []),
        "trend_summary": {
            "total_14d": round(total_14d, 2),
            "avg_14d": avg_14d,
            "peak_day": peak_day,
        },
        "categories": list(row["cat_arr"] or []),
        "categories_today": list(row["cat_today_arr"] or []),
        "top_doctors": list(row["doc_arr"] or []),
        "top_doctors_today": list(row["doc_today_arr"] or []),
        "recent_bookings": recent_formatted,
        "recent_bookings_today": recent_today_formatted,
    }


def get_global_pending_approvals_count():
    """Single-query count of all pending approvals & reviews across ALL branches (for Admin top masthead)."""
    from sqlalchemy import text
    row = db.session.execute(text("""
        SELECT
            (SELECT COUNT(*) FROM refund_approval_requests WHERE status = 'Pending') AS refund_requests,
            (SELECT COUNT(*) FROM inventory_out_requests WHERE status = 'Pending') AS inventory_out,
            (SELECT COUNT(*) FROM inter_branch_settlements WHERE status = 'Pending') AS settlements,
            (SELECT COUNT(*) FROM discount_review_requests WHERE status = 'Pending') AS discount_reviews,
            (SELECT COUNT(*) FROM employee_overtime_logs WHERE approval_status = 'PENDING' AND is_deleted = FALSE) AS overtime_reviews,
            (SELECT COUNT(*) FROM doctor_message_approvals WHERE status = 'Pending') AS doctor_messages
    """)).mappings().first()
    r = int(row["refund_requests"] or 0)
    i = int(row["inventory_out"] or 0)
    s = int(row["settlements"] or 0)
    d = int(row["discount_reviews"] or 0)
    o = int(row["overtime_reviews"] or 0)
    m = int(row["doctor_messages"] or 0)
    return {
        "refund_requests": r,
        "inventory_out": i,
        "settlements": s,
        "discount_reviews": d,
        "overtime_reviews": o,
        "doctor_messages": m,
        "total": r + i + s + d + o + m,
    }


def _fmt_duration(seconds):
    total_sec = max(0, int(seconds or 0))
    hrs, rem = divmod(total_sec, 3600)
    mins, _ = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}h {mins:02d}m"
    return f"{mins}m"


def get_staff_shifts_log_service(date_str=None, branch_id=None, scope="branch"):
    """Admin-only staff shift attendance log for any date (today or past days)."""
    from sqlalchemy import text
    from zoneinfo import ZoneInfo
    from app.shift_guard import close_stale_shifts

    close_stale_shifts()

    now_utc = datetime.now(timezone.utc)
    local_tz = ZoneInfo("Asia/Karachi")
    now_local = now_utc.astimezone(local_tz)
    lab_today = (now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()

    if date_str:
        try:
            target_date = datetime.strptime(str(date_str).strip(), "%Y-%m-%d").date()
        except ValueError:
            target_date = lab_today
    else:
        target_date = lab_today

    is_today = (target_date == lab_today)
    start_utc = datetime(target_date.year, target_date.month, target_date.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
    end_utc = start_utc + timedelta(hours=20)

    filter_branch = (scope != "all" and branch_id is not None)

    sql = text("""
        SELECT
            s.id AS shift_id,
            s.user_id,
            s.branch_id,
            s.start_time,
            s.end_time,
            s.status::text AS status,
            COALESCE(u.name, 'Unknown Staff') AS staff_name,
            COALESCE(u.email, '') AS staff_email,
            COALESCE(b.branch_name, 'Branch #' || s.branch_id::text) AS branch_name
        FROM shift_sessions s
        LEFT JOIN "user" u ON u.id = s.user_id
        LEFT JOIN branch b ON b.id = s.branch_id
        WHERE (:filter_branch = FALSE OR s.branch_id = :branch_id)
          AND (
              (s.start_time >= :start_utc AND s.start_time <= :end_utc)
              OR (:is_today = TRUE AND s.status = 'Open')
          )
        ORDER BY (CASE WHEN s.status = 'Open' THEN 0 ELSE 1 END), s.start_time DESC
    """)

    rows = db.session.execute(sql, {
        "filter_branch": filter_branch,
        "branch_id": branch_id,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "is_today": is_today,
    }).mappings().all()

    shifts = []
    staff_map = {}
    active_now = 0
    signed_out_count = 0
    total_seconds_all = 0

    for r in rows:
        st_dt = r["start_time"]
        en_dt = r["end_time"]
        is_open = (r["status"] == "Open")
        if is_open:
            active_now += 1
        else:
            signed_out_count += 1

        if st_dt and st_dt.tzinfo is None:
            st_dt = st_dt.replace(tzinfo=timezone.utc)
        if en_dt and en_dt.tzinfo is None:
            en_dt = en_dt.replace(tzinfo=timezone.utc)

        eff_end = now_utc if (is_open or en_dt is None) else en_dt
        dur_sec = int(max(0, (eff_end - st_dt).total_seconds())) if st_dt else 0
        total_seconds_all += dur_sec

        uid = r["user_id"]
        if uid not in staff_map:
            staff_map[uid] = {
                "user_id": uid,
                "staff_name": r["staff_name"],
                "staff_email": r["staff_email"],
                "branch_name": r["branch_name"],
                "total_seconds": 0,
                "sessions_count": 0,
                "is_active": False,
            }
        staff_map[uid]["total_seconds"] += dur_sec
        staff_map[uid]["sessions_count"] += 1
        if is_open:
            staff_map[uid]["is_active"] = True

        shifts.append({
            "shift_id": r["shift_id"],
            "user_id": uid,
            "staff_name": r["staff_name"],
            "staff_email": r["staff_email"],
            "branch_id": r["branch_id"],
            "branch_name": r["branch_name"],
            "status": r["status"],
            "is_active": is_open,
            "signed_in_time": to_local(st_dt, "%I:%M:%S %p") if st_dt else "—",
            "signed_in_date": to_local(st_dt, "%d %b %Y") if st_dt else "—",
            "signed_out_time": to_local(en_dt, "%I:%M:%S %p") if (not is_open and en_dt) else None,
            "signed_out_date": to_local(en_dt, "%d %b %Y") if (not is_open and en_dt) else None,
            "duration_seconds": dur_sec,
            "duration_label": _fmt_duration(dur_sec),
        })

    staff_totals = []
    for entry in sorted(staff_map.values(), key=lambda x: (0 if x["is_active"] else 1, -x["total_seconds"])):
        entry["total_duration_label"] = _fmt_duration(entry["total_seconds"])
        staff_totals.append(entry)

    # Also annotate each shift row with that staff member's total duration for the day
    for s in shifts:
        s["staff_day_total"] = staff_map[s["user_id"]]["total_duration_label"]

    return {
        "selected_date": target_date.strftime("%Y-%m-%d"),
        "selected_date_label": target_date.strftime("%d %b %Y"),
        "today_date": lab_today.strftime("%Y-%m-%d"),
        "is_today": is_today,
        "scope": "all" if not filter_branch else "branch",
        "summary": {
            "active_now": active_now,
            "signed_out": signed_out_count,
            "unique_staff": len(staff_map),
            "total_shifts": len(shifts),
            "total_hours_label": _fmt_duration(total_seconds_all),
        },
        "shifts": shifts,
        "staff_totals": staff_totals,
    }


def get_tech_queue_stats_service(date_str=None, branch_id=None, scope="branch"):
    """
    Returns technician performance, 14-day trend, and per-patient waiting-time
    analytics for a lab day (08:00 AM -> 04:00 AM+1 Asia/Karachi).
    """
    from zoneinfo import ZoneInfo
    from collections import defaultdict
    from sqlalchemy import text, or_
    from app.models.test_booking import TestBooking
    from app.models.test_booking_details import TestBookingDetails
    from app.models.test_registration import Test_registration
    from app.models.user import User
    from app.models.branch import Branch

    now_utc = datetime.now(timezone.utc)
    local_tz = ZoneInfo("Asia/Karachi")
    now_local = now_utc.astimezone(local_tz)
    lab_today = (now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()

    if date_str:
        try:
            target_date = datetime.strptime(str(date_str).strip(), "%Y-%m-%d").date()
        except ValueError:
            target_date = lab_today
    else:
        target_date = lab_today

    is_today = (target_date == lab_today)
    start_utc = datetime(target_date.year, target_date.month, target_date.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
    end_utc = start_utc + timedelta(hours=20)

    filter_branch = (scope != "all" and branch_id is not None)
    clean_bid = int(branch_id) if branch_id is not None else 0

    q = (
        db.session.query(
            TestBooking,
            Branch.branch_name.label("branch_name"),
            User.name.label("tech_name"),
        )
        .outerjoin(Branch, Branch.id == TestBooking.branch_id)
        .outerjoin(User, User.id == TestBooking.tech_done_by)
        .filter(
            TestBooking.create_at >= start_utc,
            TestBooking.create_at <= end_utc,
            or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out == None),
            or_(TestBooking.is_appointment == False, TestBooking.is_appointment == None),
        )
    )
    if filter_branch:
        q = q.filter(TestBooking.branch_id == clean_bid)

    rows = q.order_by(TestBooking.create_at.desc()).all()

    bids = [bk.id for bk, _, _ in rows]
    tests_map = defaultdict(list)
    if bids:
        t_rows = (
            db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
            .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
            .filter(TestBookingDetails.booking_id.in_(bids))
            .all()
        )
        for bid, tname in t_rows:
            if tname:
                tests_map[bid].append(tname)

    def _fmt_wait(sec):
        if sec is None:
            return "—"
        s = max(0, int(round(sec)))
        mins = s // 60
        if mins < 1:
            return "<1m"
        hrs, rem_m = divmod(mins, 60)
        if hrs > 0:
            return f"{hrs}h {rem_m:02d}m"
        return f"{mins}m"

    def _wait_level(sec):
        if sec is None:
            return "muted"
        mins = sec / 60.0
        if mins <= 20:
            return "ok"
        if mins <= 45:
            return "warn"
        return "high"

    patients = []
    tech_buckets = {}
    attended_waits = []
    all_waits = []

    for bk, br_name, tech_nm in rows:
        is_attended = (getattr(bk, "tech_work_status", "") in ("Done", "Attended"))
        anchor = getattr(bk, "queued_at", None) or bk.create_at
        if anchor and anchor.tzinfo is None:
            anchor = anchor.replace(tzinfo=timezone.utc)
        done_dt = getattr(bk, "tech_done_at", None)
        if done_dt and done_dt.tzinfo is None:
            done_dt = done_dt.replace(tzinfo=timezone.utc)

        wait_sec = None
        if is_attended and done_dt and anchor:
            wait_sec = max(0.0, (done_dt - anchor).total_seconds())
            attended_waits.append(wait_sec)
            all_waits.append(wait_sec)
        elif not is_attended and is_today and anchor:
            wait_sec = max(0.0, (now_utc - anchor).total_seconds())
            all_waits.append(wait_sec)

        b_short = (br_name or f"Branch #{bk.branch_id}").replace(" Branch", "").strip()
        t_list = tests_map.get(bk.id, [])
        patients.append({
            "booking_id": bk.display_id,
            "raw_booking_id": bk.id,
            "mr_no": bk.mr_no or "—",
            "patient_name": bk.patient_name or "Patient",
            "branch_name": b_short,
            "tests": ", ".join(t_list) if t_list else "Diagnostic Test",
            "status": "Attended" if is_attended else "Waiting",
            "queued_at": to_local(anchor, "%I:%M %p").lstrip("0") if anchor else "—",
            "attended_at": to_local(done_dt, "%I:%M %p").lstrip("0") if (is_attended and done_dt) else None,
            "tech_name": tech_nm or ("Technician" if is_attended else "—"),
            "wait_sec": int(wait_sec) if wait_sec is not None else None,
            "wait_mins": round(wait_sec / 60.0, 1) if wait_sec is not None else None,
            "wait_label": _fmt_wait(wait_sec),
            "wait_level": _wait_level(wait_sec),
        })

        if is_attended:
            t_key = (bk.tech_done_by or 0, tech_nm or "Technician", b_short)
            tb = tech_buckets.setdefault(t_key, {
                "tech_name": tech_nm or "Technician",
                "branch_name": b_short,
                "attended_count": 0,
                "waits": [],
                "timestamps": [],
            })
            tb["attended_count"] += 1
            if wait_sec is not None:
                tb["waits"].append(wait_sec)
            if done_dt:
                tb["timestamps"].append(done_dt)

    total_cases = len(patients)
    attended_count = sum(1 for p in patients if p["status"] == "Attended")
    waiting_count = total_cases - attended_count

    by_technician = []
    for tb in tech_buckets.values():
        w_list = tb["waits"]
        ts_list = sorted(tb["timestamps"])
        avg_s = (sum(w_list) / len(w_list)) if w_list else None
        by_technician.append({
            "tech_name": tb["tech_name"],
            "branch_name": tb["branch_name"],
            "attended_count": tb["attended_count"],
            "share_pct": round((tb["attended_count"] / attended_count) * 100.0, 1) if attended_count > 0 else 0.0,
            "avg_wait_mins": round(avg_s / 60.0, 1) if avg_s is not None else None,
            "avg_wait_label": _fmt_wait(avg_s),
            "min_wait_label": _fmt_wait(min(w_list)) if w_list else "—",
            "max_wait_label": _fmt_wait(max(w_list)) if w_list else "—",
            "first_time": to_local(ts_list[0], "%I:%M %p").lstrip("0") if ts_list else "—",
            "last_time": to_local(ts_list[-1], "%I:%M %p").lstrip("0") if ts_list else "—",
        })
    by_technician.sort(key=lambda x: (-x["attended_count"], x["tech_name"]))

    # Sort patients: Waiting (longest wait first), then Attended (most recent first)
    waiting_pts = sorted([p for p in patients if p["status"] == "Waiting"], key=lambda p: -(p["wait_sec"] or 0))
    attended_pts = [p for p in patients if p["status"] == "Attended"]
    patients_sorted = waiting_pts + attended_pts

    avg_wait_sec = (sum(attended_waits) / len(attended_waits)) if attended_waits else ((sum(all_waits) / len(all_waits)) if all_waits else None)
    max_wait_sec = max(all_waits) if all_waits else None

    # 14-day trend ending on target_date
    trend_start_date = target_date - timedelta(days=13)
    trend_start_utc = datetime(trend_start_date.year, trend_start_date.month, trend_start_date.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
    trend_rows = db.session.execute(text("""
        WITH days AS (
            SELECT generate_series(CAST(:d_start AS DATE), CAST(:d_end AS DATE), INTERVAL '1 day')::date AS ld
        ),
        agg AS (
            SELECT
                ((tb.create_at AT TIME ZONE 'Asia/Karachi') - INTERVAL '8 hours')::date AS ld,
                COUNT(*) FILTER (WHERE COALESCE(tb.tech_work_status, '') IN ('Done', 'Attended')) AS attended,
                COUNT(*) FILTER (WHERE COALESCE(tb.tech_work_status, '') NOT IN ('Done', 'Attended')) AS waiting,
                AVG(
                    EXTRACT(EPOCH FROM (tb.tech_done_at - COALESCE(tb.queued_at, tb.create_at))) / 60.0
                ) FILTER (
                    WHERE COALESCE(tb.tech_work_status, '') IN ('Done', 'Attended')
                      AND tb.tech_done_at IS NOT NULL
                      AND tb.tech_done_at >= COALESCE(tb.queued_at, tb.create_at)
                ) AS avg_wait_mins
            FROM test_booking tb
            WHERE tb.create_at >= :t_start AND tb.create_at <= :t_end
              AND (tb.is_transferred_out IS FALSE OR tb.is_transferred_out IS NULL)
              AND (tb.is_appointment IS FALSE OR tb.is_appointment IS NULL)
              AND (:filter_branch = FALSE OR tb.branch_id = :bid)
            GROUP BY 1
        )
        SELECT
            d.ld,
            COALESCE(a.attended, 0) AS attended,
            COALESCE(a.waiting, 0) AS waiting,
            ROUND(COALESCE(a.avg_wait_mins, 0)::numeric, 1)::float AS avg_wait_mins
        FROM days d
        LEFT JOIN agg a ON a.ld = d.ld
        ORDER BY d.ld ASC
    """), {
        "d_start": trend_start_date.strftime("%Y-%m-%d"),
        "d_end": target_date.strftime("%Y-%m-%d"),
        "t_start": trend_start_utc,
        "t_end": end_utc,
        "filter_branch": filter_branch,
        "bid": clean_bid,
    }).mappings().all()

    trend_14d = [
        {
            "date": r["ld"].strftime("%Y-%m-%d"),
            "label": r["ld"].strftime("%d %b"),
            "attended": int(r["attended"] or 0),
            "waiting": int(r["waiting"] or 0),
            "avg_wait_mins": float(r["avg_wait_mins"] or 0),
        }
        for r in trend_rows
    ]

    return {
        "selected_date": target_date.strftime("%Y-%m-%d"),
        "selected_date_label": target_date.strftime("%d %b %Y"),
        "today_date": lab_today.strftime("%Y-%m-%d"),
        "is_today": is_today,
        "scope": "all" if not filter_branch else "branch",
        "summary": {
            "total": total_cases,
            "attended": attended_count,
            "waiting": waiting_count,
            "avg_wait_mins": round(avg_wait_sec / 60.0, 1) if avg_wait_sec is not None else None,
            "avg_wait_label": _fmt_wait(avg_wait_sec),
            "max_wait_label": _fmt_wait(max_wait_sec),
        },
        "by_technician": by_technician,
        "trend_14d": trend_14d,
        "patients": patients_sorted,
    }


def get_staff_dashboard_summary(branch_id):
    """Lightweight summary for the Staff Dashboard."""
    import datetime
    from app.blueprints.transactions import services as transaction_services
    from app.blueprints.booking import services as booking_services

    today = datetime.datetime.now(timezone.utc).date()
    today_str = str(today)

    # --- Outstanding dues (all-time unpaid, including transferred-out cases with destination due, capped to 15) ---
    from app.models.user import User
    from app.models.branch import Branch
    from sqlalchemy.orm import aliased
    from sqlalchemy import or_, and_

    DestBooking = aliased(TestBooking)
    branch_map = {br.id: br.branch_name for br in Branch.query.all()}

    outstanding_dues = (
        db.session.query(
            TestBooking.id,
            TestBooking.mr_no,
            TestBooking.patient_name,
            TestBooking.due_amount,
            TestBooking.create_at,
            TestBooking.branch_id,
            TestBooking.is_transferred_out,
            TestBooking.is_transferred_in,
            TestBooking.transferred_from_booking_id,
            TestBooking.transferred_to_branch_id,
            TestBooking.transferred_from_branch_id,
            DestBooking.due_amount.label("dest_due_amount"),
            User.name.label("created_by_name")
        )
        .outerjoin(User, User.id == TestBooking.create_by)
        .outerjoin(DestBooking, DestBooking.id == TestBooking.transferred_to_booking_id)
        .filter(
            TestBooking.branch_id == branch_id,
            or_(
                TestBooking.due_amount > 0,
                and_(TestBooking.is_transferred_out == True, DestBooking.due_amount > 0)
            )
        )
        .order_by(TestBooking.create_at.desc())
        .limit(20)
        .all()
    )

    dues_data = []
    for b in outstanding_dues:
        if len(dues_data) >= 10:
            break
        is_tr_out = bool(b.is_transferred_out)
        is_tr_in = bool(b.is_transferred_in)
        eff_due = float(b.dest_due_amount or 0) if (is_tr_out and b.dest_due_amount is not None) else float(b.due_amount or 0)
        if eff_due <= 0:
            continue
        # Original booking branch: if transferred in, it was booked at transferred_from_branch_id
        orig_branch_id = b.transferred_from_branch_id if (is_tr_in and b.transferred_from_branch_id) else b.branch_id
        booking_branch_name = branch_map.get(orig_branch_id, f"Branch #{orig_branch_id}")

        dues_data.append({
            "booking_id": b.id,
            "display_booking_id": b.transferred_from_booking_id if (is_tr_in and b.transferred_from_booking_id) else b.id,
            "mr_no": b.mr_no,
            "patient_name": b.patient_name,
            "due_amount": eff_due,
            "date": to_local(b.create_at, "%d-%m-%Y") if b.create_at else None,
            "time": to_local(b.create_at, "%I:%M:%S %p") if b.create_at else None,
            "created_by": b.created_by_name or "Staff",
            "booking_branch": booking_branch_name,
            "is_transferred_out": is_tr_out,
            "is_transferred_in": is_tr_in,
            "to_branch_name": branch_map.get(b.transferred_to_branch_id) if b.transferred_to_branch_id else None,
            "from_branch_name": branch_map.get(b.transferred_from_branch_id) if b.transferred_from_branch_id else None,
            "created_at_full": to_local(b.create_at, "%d-%m-%Y %I:%M:%S %p") if b.create_at else None
        })

    # --- Today's expenses (reuse transaction service) ---
    expenses_result, _status = transaction_services.get_all_expenses(
        branch_id_str=str(branch_id),
        from_date=today_str,
        to_date=today_str
    )
    if isinstance(expenses_result, list):
        today_expense_total = sum(float(e.get("amount", 0)) for e in expenses_result)
    else:
        today_expense_total = 0.0

    # --- Films balance (all-time balance from inventory ledger) ---
    films_balance = 0
    last_packet_date = None
    last_packet = None
    last_film_usage = None
    try:
        films_balance = booking_services.get_current_film_balance(branch_id)
        import re as _re
        from app.models.test_booking import FilmInventoryTransaction, TestFilmUsage
        from app.models.inventory import InventoryOutRequest
        last_in_row = (
            db.session.query(
                FilmInventoryTransaction,
                User.name.label("handler_name"),
                InventoryOutRequest.unit_code.label("req_unit_code"),
            )
            .outerjoin(User, User.id == FilmInventoryTransaction.handled_by)
            .outerjoin(InventoryOutRequest, InventoryOutRequest.film_txn_id == FilmInventoryTransaction.id)
            .filter(
                FilmInventoryTransaction.branch_id == branch_id,
                FilmInventoryTransaction.transaction_type == "IN",
            )
            .order_by(FilmInventoryTransaction.transaction_date.desc(), FilmInventoryTransaction.id.desc())
            .first()
        )
        if last_in_row:
            tx, handler_name, req_unit_code = last_in_row
            pkt_code = req_unit_code
            if not pkt_code and tx.reason:
                m = _re.search(r"#(\d+)", tx.reason)
                if m:
                    pkt_code = m.group(1)
            if tx.transaction_date:
                last_packet_date = to_local(tx.transaction_date, "%Y-%m-%d")
                last_packet = {
                    "date": to_local(tx.transaction_date, "%d-%b-%Y"),
                    "time": to_local(tx.transaction_date, "%I:%M %p"),
                    "inserted_by": (handler_name or "").strip() or "Staff",
                    "packet_id": pkt_code,
                    "quantity": int(tx.quantity or 0),
                }
        TechUser = aliased(User)
        last_use_row = (
            db.session.query(
                TestFilmUsage.films_used,
                TestBooking.patient_name,
                TechUser.name.label("tech_name"),
            )
            .join(TestBooking, TestBooking.id == TestFilmUsage.booking_id)
            .outerjoin(TechUser, TechUser.id == TestBooking.tech_done_by)
            .filter(TestFilmUsage.branch_id == branch_id)
            .order_by(TestFilmUsage.used_at.desc(), TestFilmUsage.id.desc())
            .first()
        )
        if last_use_row:
            last_film_usage = {
                "patient_name": last_use_row.patient_name or "Unknown",
                "films_used": int(last_use_row.films_used or 0),
                "tech_name": (last_use_row.tech_name or "Not Attended Yet").strip(),
            }
    except Exception:
        films_balance = 0

    # --- Recent bookings today (latest 5, direct query) ---
    recent_rows = db.session.query(
        TestBooking.id,
        TestBooking.is_transferred_in,
        TestBooking.transferred_from_booking_id,
        TestBooking.mr_no,
        TestBooking.patient_name,
        TestBooking.net_receivable,
        TestBooking.due_amount,
        TestBooking.create_at,
    ).filter(
        TestBooking.branch_id == branch_id,
        func.date(TestBooking.create_at) == today
    ).order_by(TestBooking.create_at.desc()).limit(5).all()

    recent_bookings = [
        {
            "booking_id": b.id,
            "display_booking_id": b.transferred_from_booking_id if (b.is_transferred_in and b.transferred_from_booking_id) else b.id,
            "mr_no": b.mr_no,
            "patient_name": b.patient_name,
            "net_amount": float(b.net_receivable or 0),
            "due_amount": float(b.due_amount or 0),
            "status": "Paid" if (b.due_amount or 0) == 0 else "Due",
            "date": to_local(b.create_at, "%d-%b %I:%M:%S %p") if b.create_at else None,
        }
        for b in recent_rows
    ]

    # --- Recent results (bookings sent to doctor, latest 5) ---
    from app.models.doctor_reporting_details import DoctorReportingdetails
    reported_ids_select = db.select(
        db.cast(DoctorReportingdetails.booking_id, db.Integer)
    ).where(DoctorReportingdetails.is_active == True)

    result_rows = db.session.query(
        TestBooking.id,
        TestBooking.is_transferred_in,
        TestBooking.transferred_from_booking_id,
        TestBooking.mr_no,
        TestBooking.patient_name,
        TestBooking.update_at,
    ).filter(
        TestBooking.branch_id == branch_id,
        TestBooking.id.in_(reported_ids_select)
    ).order_by(TestBooking.update_at.desc()).limit(5).all()

    recent_results = [
        {
            "booking_id": b.id,
            "display_booking_id": b.transferred_from_booking_id if (b.is_transferred_in and b.transferred_from_booking_id) else b.id,
            "mr_no": b.mr_no,
            "patient_name": b.patient_name,
            "updated_at": to_local(b.update_at, "%d-%b %I:%M:%S %p") if b.update_at else None,
        }
        for b in result_rows
    ]

    # --- Branch Transfers (Latest 5 Transferred In + Latest 5 Transferred Out) ---
    from app.models.test_booking import BookingTransferLog
    from app.models.test_booking_details import TestBookingDetails
    from app.models.test_registration import Test_registration

    def _short_br(bid):
        nm = branch_map.get(bid) or (f"Branch #{bid}" if bid else "—")
        return nm.replace(" Branch", "").strip()

    tr_in_rows = (
        db.session.query(TestBooking, User.name.label("tr_by_name"))
        .outerjoin(User, User.id == TestBooking.create_by)
        .filter(
            TestBooking.branch_id == branch_id,
            TestBooking.is_transferred_in == True,
        )
        .order_by(TestBooking.is_queued.asc(), TestBooking.create_at.desc())
        .limit(5)
        .all()
    )

    DestBkOut = aliased(TestBooking)
    tr_out_rows = (
        db.session.query(
            BookingTransferLog,
            User.name.label("tr_by_name"),
            DestBkOut.is_queued.label("dest_is_queued"),
            DestBkOut.due_amount.label("dest_due_amount"),
        )
        .outerjoin(User, User.id == BookingTransferLog.transferred_by_user_id)
        .outerjoin(DestBkOut, DestBkOut.id == BookingTransferLog.new_booking_id)
        .filter(BookingTransferLog.from_branch_id == branch_id)
        .order_by(BookingTransferLog.transferred_at.desc())
        .limit(5)
        .all()
    )

    # Batch-fetch test names for both transfer lists (zero N+1)
    tr_bk_ids = set()
    for bk, _ in tr_in_rows:
        tr_bk_ids.add(bk.id)
    for tl, _, _, _ in tr_out_rows:
        if tl.new_booking_id:
            tr_bk_ids.add(tl.new_booking_id)
        if tl.old_booking_id:
            tr_bk_ids.add(tl.old_booking_id)

    tr_tests_map = {}
    if tr_bk_ids:
        t_det_rows = (
            db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
            .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
            .filter(TestBookingDetails.booking_id.in_(list(tr_bk_ids)))
            .all()
        )
        for bid_t, tnm in t_det_rows:
            tr_tests_map.setdefault(bid_t, []).append(tnm)

    transfers_in = []
    for bk, tr_by in tr_in_rows:
        is_q = bool(True if getattr(bk, "is_queued", True) is None else bk.is_queued)
        tests_str = ", ".join(tr_tests_map.get(bk.id, [])) or "Diagnostic Test"
        transfers_in.append({
            "booking_id": bk.id,
            "display_booking_id": bk.display_id,
            "patient_name": bk.patient_name or "—",
            "mr_no": bk.mr_no or "—",
            "from_branch": _short_br(bk.transferred_from_branch_id),
            "tests_summary": tests_str,
            "due_amount": float(bk.due_amount or 0),
            "paid_amount": float(bk.paid_amount or 0),
            "is_queued": is_q,
            "transferred_by": tr_by or "Staff",
            "date_time": to_local(bk.create_at, "%d-%b %I:%M %p") if bk.create_at else "—",
        })

    transfers_out = []
    for tl, tr_by, dest_is_q, dest_due in tr_out_rows:
        tests_list = tr_tests_map.get(tl.new_booking_id) or tr_tests_map.get(tl.old_booking_id) or []
        transfers_out.append({
            "booking_id": tl.new_booking_id or tl.old_booking_id,
            "display_booking_id": tl.old_booking_id or tl.new_booking_id,
            "patient_name": tl.patient_name or "—",
            "mr_no": tl.mr_no or "—",
            "to_branch": _short_br(tl.to_branch_id),
            "tests_summary": ", ".join(tests_list) or "Diagnostic Test",
            "cash_held": float(tl.transferred_cash_held or 0),
            "dest_due": float(dest_due or 0) if dest_due is not None else 0.0,
            "dest_is_queued": bool(True if dest_is_q is None else dest_is_q),
            "transferred_by": tr_by or "Staff",
            "date_time": to_local(tl.transferred_at, "%d-%b %I:%M %p") if tl.transferred_at else "—",
        })

    return {
        "dues": dues_data,
        "transfers_in": transfers_in,
        "transfers_out": transfers_out,
        "today_expense_total": today_expense_total,
        "today_expenses": expenses_result if isinstance(expenses_result, list) else [],
        "films_balance": films_balance,
        "last_packet_date": last_packet_date,
        "last_packet": last_packet,
        "last_film_usage": last_film_usage,
        "recent_bookings": recent_bookings,
        "recent_results": recent_results,
    }


# =========================================================
# ADMIN APPROVALS & INTER-BRANCH SETTLEMENT SERVICES
# =========================================================
def get_inter_branch_settlements(status_filter="Pending", entry_type="all", branch_id=None, from_date=None, to_date=None, search_query=None):
    """
    Returns Inter-Branch Settlement Ledger entries enriched with full human-readable
    context (tests performed, total bill, cash split, who booked & when, who transferred
    or refunded & when, clean staff reason, and plain-English explanation of why the
    branch owes this amount), plus net pairwise balances and KPIs.
    """
    try:
        import re
        from app.models.test_booking import (
            InterBranchSettlement,
            TestBooking,
            BookingTransferLog,
            BookingRefundLog,
        )
        from app.models.test_booking_details import TestBookingDetails
        from app.models.test_registration import Test_registration
        from app.models.branch import Branch
        from app.models.user import User
        from app.helper import get_lab_date_bounds
        from sqlalchemy.orm import aliased
        from sqlalchemy import or_

        branch_map = {br.id: br.branch_name for br in Branch.query.all()}
        def short_br(bid):
            nm = branch_map.get(bid) or f"Branch #{bid}"
            return nm.replace(" Branch", "").strip()

        def clean_reason_text(raw_text):
            if not raw_text:
                return ""
            txt = str(raw_text).strip()
            # Extract after "Reason:" if present
            m = re.search(r"Reason:\s*(.+)$", txt, flags=re.IGNORECASE)
            if m:
                txt = m.group(1).strip()
            # Strip noisy internal suffixes like "(Due carried forward: 0)" or "[Full refund ...]"
            txt = re.sub(r"\s*\(Due carried forward:[^)]*\)", "", txt, flags=re.IGNORECASE).strip()
            txt = re.sub(r"\s*\[Full refund[^\]]*\]", "", txt, flags=re.IGNORECASE).strip()
            txt = re.sub(r"\s*\[Approved Remotely[^\]]*\]", "", txt, flags=re.IGNORECASE).strip()
            return txt.strip(" .-")

        CreatorU = aliased(User)
        SettlerU = aliased(User)

        base_q = (
            db.session.query(
                InterBranchSettlement,
                CreatorU.name.label("created_by_name"),
                SettlerU.name.label("settled_by_name")
            )
            .outerjoin(CreatorU, CreatorU.id == InterBranchSettlement.created_by)
            .outerjoin(SettlerU, SettlerU.id == InterBranchSettlement.settled_by)
        )

        if from_date and to_date:
            s_utc, e_utc = get_lab_date_bounds(from_date, to_date, int(branch_id) if branch_id and str(branch_id).isdigit() else 1)
            base_q = base_q.filter(InterBranchSettlement.created_at >= s_utc, InterBranchSettlement.created_at <= e_utc)

        if branch_id and str(branch_id).isdigit():
            b_int = int(branch_id)
            base_q = base_q.filter(
                or_(
                    InterBranchSettlement.from_branch_id == b_int,
                    InterBranchSettlement.to_branch_id == b_int
                )
            )

        all_rows = base_q.order_by(InterBranchSettlement.created_at.desc()).all()

        # --- Batch-load related bookings, transfer logs, refund logs, tests, and users (zero N+1) ---
        seed_bids = list({s_obj.booking_id for s_obj, _, _ in all_rows if s_obj.booking_id})
        bookings_map = {}
        tlogs_by_bid = {}
        refund_logs_by_bid = {}
        tests_by_bid = {}
        user_ids = set()

        if seed_bids:
            # 1. Primary bookings
            for bk in TestBooking.query.filter(TestBooking.id.in_(seed_bids)).all():
                bookings_map[bk.id] = bk

            # 2. Transfer logs touching any seed booking
            tlogs = BookingTransferLog.query.filter(
                or_(
                    BookingTransferLog.old_booking_id.in_(seed_bids),
                    BookingTransferLog.new_booking_id.in_(seed_bids),
                )
            ).all()
            extra_bids = set()
            for tl in tlogs:
                if tl.old_booking_id:
                    tlogs_by_bid[tl.old_booking_id] = tl
                    if tl.old_booking_id not in bookings_map:
                        extra_bids.add(tl.old_booking_id)
                if tl.new_booking_id:
                    tlogs_by_bid[tl.new_booking_id] = tl
                    if tl.new_booking_id not in bookings_map:
                        extra_bids.add(tl.new_booking_id)
                if tl.transferred_by_user_id:
                    user_ids.add(tl.transferred_by_user_id)

            for bk in list(bookings_map.values()):
                if bk.transferred_to_booking_id and bk.transferred_to_booking_id not in bookings_map:
                    extra_bids.add(bk.transferred_to_booking_id)
                if bk.transferred_from_booking_id and bk.transferred_from_booking_id not in bookings_map:
                    extra_bids.add(bk.transferred_from_booking_id)

            if extra_bids:
                for bk in TestBooking.query.filter(TestBooking.id.in_(list(extra_bids))).all():
                    bookings_map[bk.id] = bk

            # 3. Refund logs (for CrossBranchRefund where booking was deleted)
            for rl in BookingRefundLog.query.filter(BookingRefundLog.booking_id.in_(seed_bids)).all():
                refund_logs_by_bid[rl.booking_id] = rl
                if rl.initiated_by_user_id:
                    user_ids.add(rl.initiated_by_user_id)
                if rl.approved_by_user_id:
                    user_ids.add(rl.approved_by_user_id)

            # 4. Collect all booking IDs for test names + user IDs
            all_b_ids = list(bookings_map.keys())
            for bk in bookings_map.values():
                if bk.create_by:
                    user_ids.add(bk.create_by)
                if bk.transferred_by:
                    user_ids.add(bk.transferred_by)

            if all_b_ids:
                t_rows = (
                    db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
                    .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                    .filter(TestBookingDetails.booking_id.in_(all_b_ids))
                    .all()
                )
                for bid_v, tname in t_rows:
                    tests_by_bid.setdefault(bid_v, []).append(tname)

        users_map = {}
        if user_ids:
            users_map = {u.id: u.name for u in User.query.filter(User.id.in_(list(user_ids))).all()}

        # --- Format enriched settlement items ---
        all_items = []
        for s_obj, c_name, st_name in all_rows:
            from_nm = short_br(s_obj.from_branch_id)
            to_nm = short_br(s_obj.to_branch_id)
            amt = float(s_obj.amount or 0)
            bid = s_obj.booking_id
            bk = bookings_map.get(bid) if bid else None
            tl = tlogs_by_bid.get(bid) if bid else None
            rl = refund_logs_by_bid.get(bid) if bid else None

            # Resolve origin & destination booking pair
            orig_bk = None
            dest_bk = None
            if bk:
                if bk.is_transferred_out:
                    orig_bk = bk
                    dest_bk = bookings_map.get(bk.transferred_to_booking_id) if bk.transferred_to_booking_id else None
                elif bk.is_transferred_in:
                    dest_bk = bk
                    orig_bk = bookings_map.get(bk.transferred_from_booking_id) if bk.transferred_from_booking_id else None
                else:
                    orig_bk = bk
            if not dest_bk and tl and tl.new_booking_id:
                dest_bk = bookings_map.get(tl.new_booking_id)
            if not orig_bk and tl and tl.old_booking_id:
                orig_bk = bookings_map.get(tl.old_booking_id)

            # Canonical patient-facing Case reference (original Booking ID)
            old_id = (orig_bk.id if orig_bk else None) or (tl.old_booking_id if tl else None) or bid
            new_id = (dest_bk.id if dest_bk else None) or (tl.new_booking_id if tl else None)
            if old_id:
                case_ref = f"#{old_id}"
            elif bid:
                case_ref = f"#{bid}"
            else:
                case_ref = "—"

            # Tests summary
            t_list = (
                tests_by_bid.get(dest_bk.id if dest_bk else None)
                or tests_by_bid.get(orig_bk.id if orig_bk else None)
                or tests_by_bid.get(bid)
                or []
            )
            tests_summary = ", ".join(t_list) if t_list else (rl.tests_summary if rl and rl.tests_summary else "—")

            # Financial context (Total Bill, Dest Cash Collected)
            ref_bk = dest_bk or orig_bk
            total_bill = float(ref_bk.net_receivable or 0) if ref_bk else (float(rl.refund_amount or 0) if rl else amt)
            dest_paid_total = float(dest_bk.paid_amount or 0) if dest_bk else 0.0
            dest_cash_collected = max(0.0, round(dest_paid_total - amt, 2)) if (dest_bk and s_obj.entry_type == "TransferHeldCash") else 0.0
            dest_due = float(dest_bk.due_amount or 0) if dest_bk else 0.0

            # Who & When: Original Booking vs Event (Transfer / Due Clearance / Refund)
            booked_src = orig_bk or dest_bk
            booked_at = to_local(booked_src.create_at, "%d-%m-%Y %I:%M:%S %p") if (booked_src and booked_src.create_at) else None
            booked_by = users_map.get(booked_src.create_by) if (booked_src and booked_src.create_by) else None
            booked_branch = short_br(booked_src.branch_id) if (booked_src and booked_src.branch_id) else from_nm

            raw_desc = s_obj.description or ""
            is_origin_due = "due cleared at origin" in raw_desc.lower()

            if s_obj.entry_type == "CrossBranchRefund":
                event_label = "Refunded"
                event_at = to_local(rl.created_at if rl and rl.created_at else s_obj.created_at, "%d-%m-%Y %I:%M:%S %p")
                event_by = (users_map.get(rl.initiated_by_user_id) if rl and rl.initiated_by_user_id else None) or c_name or "Staff"
                approved_by = users_map.get(rl.approved_by_user_id) if (rl and rl.approved_by_user_id) else c_name
                staff_reason = clean_reason_text(rl.reason if rl and rl.reason else raw_desc)
                why_headline = f"{to_nm} refunded cash still held at {from_nm}"
                why_story = (
                    f"{to_nm} handed back the patient's refund from its physical drawer (approved by {approved_by or 'Admin'}), "
                    f"including Rs. {amt:,.0f} that was originally collected and still sits in {from_nm}'s drawer."
                )
            elif is_origin_due:
                event_label = "Due Cleared at Origin"
                event_at = to_local(s_obj.created_at, "%d-%m-%Y %I:%M:%S %p") if s_obj.created_at else "—"
                event_by = c_name or "Staff"
                staff_reason = clean_reason_text((orig_bk.transfer_reason if orig_bk and orig_bk.transfer_reason else None) or (tl.reason if tl and tl.reason else None) or raw_desc)
                why_headline = f"Due collected at {from_nm} for scan done at {to_nm}"
                why_story = (
                    f"Patient paid Rs. {amt:,.0f} remaining due at {from_nm} for a scan performed at {to_nm}. "
                    f"Because {from_nm} holds that cash while {to_nm} did the scan, {from_nm} owes {to_nm} Rs. {amt:,.0f}."
                )
            else:
                event_label = "Transferred"
                tr_dt = (tl.transferred_at if tl and tl.transferred_at else None) or (orig_bk.transferred_at if orig_bk and orig_bk.transferred_at else None) or s_obj.created_at
                event_at = to_local(tr_dt, "%d-%m-%Y %I:%M:%S %p") if tr_dt else "—"
                tr_uid = (tl.transferred_by_user_id if tl and tl.transferred_by_user_id else None) or (orig_bk.transferred_by if orig_bk and orig_bk.transferred_by else None)
                event_by = (users_map.get(tr_uid) if tr_uid else None) or c_name or booked_by or "Staff"
                staff_reason = clean_reason_text((orig_bk.transfer_reason if orig_bk and orig_bk.transfer_reason else None) or (tl.reason if tl and tl.reason else None) or raw_desc)
                why_headline = f"Scan performed at {to_nm}, cash held at {from_nm}"
                if dest_cash_collected > 0:
                    why_story = (
                        f"Total bill Rs. {total_bill:,.0f}: patient paid Rs. {amt:,.0f} at {from_nm}, then was transferred to {to_nm} "
                        f"(which performed the scan and collected the remaining Rs. {dest_cash_collected:,.0f}). "
                        f"{from_nm} still holds the Rs. {amt:,.0f} cash."
                    )
                elif dest_due > 0:
                    why_story = (
                        f"Total bill Rs. {total_bill:,.0f}: patient paid Rs. {amt:,.0f} at {from_nm} (Rs. {dest_due:,.0f} still due at {to_nm}), "
                        f"then was transferred to {to_nm} for the scan while {from_nm} kept the Rs. {amt:,.0f} cash."
                    )
                else:
                    why_story = (
                        f"Patient paid Rs. {amt:,.0f} at {from_nm} when booked, then was transferred to {to_nm} to perform the scan. "
                        f"Because {from_nm} kept the physical cash, {from_nm} owes {to_nm} Rs. {amt:,.0f}."
                    )

            all_items.append({
                "id": s_obj.id,
                "ref": f"IBS-{s_obj.id}",
                "entry_type": s_obj.entry_type,
                "entry_type_label": "Cross-Branch Refund" if s_obj.entry_type == "CrossBranchRefund" else "Transferred Scan (Held Cash)",
                "booking_id": bid,
                "case_ref": case_ref,
                "mr_no": s_obj.mr_no or (ref_bk.mr_no if ref_bk else "—") or "—",
                "patient_name": s_obj.patient_name or (ref_bk.patient_name if ref_bk else "Patient"),
                "tests_summary": tests_summary,
                "total_bill": total_bill,
                "dest_cash_collected": dest_cash_collected,
                "dest_due": dest_due,
                "from_branch_id": s_obj.from_branch_id,
                "from_branch_name": from_nm,
                "to_branch_id": s_obj.to_branch_id,
                "to_branch_name": to_nm,
                "amount": amt,
                "status": s_obj.status,
                "description": raw_desc or "—",
                "why_headline": why_headline,
                "why_story": why_story,
                "staff_reason": staff_reason or "Not specified",
                "booked_at": booked_at,
                "booked_by": booked_by,
                "booked_branch": booked_branch,
                "event_label": event_label,
                "event_at": event_at,
                "event_by": event_by,
                "created_by": event_by,
                "created_at": event_at,
                "date_only": to_local(s_obj.created_at, "%d-%m-%Y") if s_obj.created_at else "—",
                "settled_by": st_name or None,
                "settled_at": to_local(s_obj.settled_at, "%d-%m-%Y %I:%M:%S %p") if s_obj.settled_at else None,
                "settlement_method": s_obj.settlement_method or None,
                "settlement_note": s_obj.settlement_note or None
            })

        # Compute Net Pairwise Settlement Balances across ALL Pending items
        pair_buckets = {}
        for it in all_items:
            if it["status"] != "Pending":
                continue
            if entry_type and entry_type != "all" and it["entry_type"] != entry_type:
                continue
            a, b = it["from_branch_id"], it["to_branch_id"]
            key = (min(a, b), max(a, b))
            if key not in pair_buckets:
                pair_buckets[key] = {
                    "b1": key[0],
                    "b2": key[1],
                    "b1_owes_b2": 0.0,
                    "b2_owes_b1": 0.0,
                    "refund_component": 0.0,
                    "held_component": 0.0,
                    "pending_count": 0
                }
            pb = pair_buckets[key]
            pb["pending_count"] += 1
            if a == key[0]:
                pb["b1_owes_b2"] += it["amount"]
            else:
                pb["b2_owes_b1"] += it["amount"]
            if it["entry_type"] == "CrossBranchRefund":
                pb["refund_component"] += it["amount"]
            else:
                pb["held_component"] += it["amount"]

        pair_summaries = []
        for key, pb in pair_buckets.items():
            net = round(pb["b1_owes_b2"] - pb["b2_owes_b1"], 2)
            if net >= 0:
                debtor_id, creditor_id, net_amt = pb["b1"], pb["b2"], net
            else:
                debtor_id, creditor_id, net_amt = pb["b2"], pb["b1"], abs(net)
            pair_summaries.append({
                "pair_key": f"{key[0]}-{key[1]}",
                "from_branch_id": debtor_id,
                "from_branch_name": short_br(debtor_id),
                "to_branch_id": creditor_id,
                "to_branch_name": short_br(creditor_id),
                "net_amount": net_amt,
                "gross_refund": round(pb["refund_component"], 2),
                "gross_held": round(pb["held_component"], 2),
                "pending_count": pb["pending_count"]
            })
        pair_summaries.sort(key=lambda x: x["net_amount"], reverse=True)

        # KPIs
        kpis = {
            "pending_refund_total": round(sum(i["amount"] for i in all_items if i["status"] == "Pending" and i["entry_type"] == "CrossBranchRefund"), 2),
            "pending_held_total": round(sum(i["amount"] for i in all_items if i["status"] == "Pending" and i["entry_type"] == "TransferHeldCash"), 2),
            "pending_grand_total": round(sum(i["amount"] for i in all_items if i["status"] == "Pending"), 2),
            "settled_total": round(sum(i["amount"] for i in all_items if i["status"] == "Settled"), 2)
        }
        counts = {
            "pending": sum(1 for i in all_items if i["status"] == "Pending"),
            "settled": sum(1 for i in all_items if i["status"] == "Settled"),
            "cancelled": sum(1 for i in all_items if i["status"] == "Cancelled"),
            "all": len(all_items)
        }

        # Apply filters for table rows
        filtered = all_items
        if status_filter and status_filter.lower() != "all":
            filtered = [i for i in filtered if i["status"].lower() == status_filter.lower()]
        if entry_type and entry_type != "all":
            filtered = [i for i in filtered if i["entry_type"] == entry_type]
        if search_query and search_query.strip():
            ql = search_query.strip().lower()
            filtered = [
                i for i in filtered
                if ql in f"{i['ref']} {i['booking_id']} {i['case_ref']} {i['patient_name']} {i['mr_no']} {i['tests_summary']} {i['from_branch_name']} {i['to_branch_name']} {i['entry_type_label']} {i['why_story']} {i['staff_reason']} {i['booked_by'] or ''} {i['event_by'] or ''} {i['settled_by'] or ''}".lower()
            ]

        return {
            "items": filtered,
            "pair_summaries": pair_summaries,
            "kpis": kpis,
            "counts": counts
        }, 200
    except Exception as e:
        print(f"Error in get_inter_branch_settlements: {str(e)}")
        return {"error": str(e)}, 500

def settle_inter_branch_entry(settlement_id, admin_user_id, settlement_method="Head Office Adjustment", settlement_note=""):
    try:
        from app.models.test_booking import InterBranchSettlement
        entry = InterBranchSettlement.query.get(settlement_id)
        if not entry:
            return {"error": "Settlement entry not found"}, 404
        if entry.status == "Settled":
            return {"error": "Entry is already settled"}, 400

        entry.status = "Settled"
        entry.settled_by = admin_user_id
        entry.settled_at = datetime.now(timezone.utc)
        entry.settlement_method = (settlement_method or "Head Office Adjustment").strip()
        entry.settlement_note = (settlement_note or "").strip() or None
        db.session.add(entry)
        db.session.commit()

        return {"message": f"Settlement IBS-{entry.id} (Rs. {float(entry.amount):,.0f}) approved & marked as Settled!"}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def settle_inter_branch_pair(from_branch_id, to_branch_id, admin_user_id, settlement_method="Head Office Adjustment", settlement_note="", entry_type="all"):
    try:
        from app.models.test_booking import InterBranchSettlement
        from sqlalchemy import or_, and_

        q = InterBranchSettlement.query.filter(
            InterBranchSettlement.status == "Pending",
            or_(
                and_(InterBranchSettlement.from_branch_id == from_branch_id, InterBranchSettlement.to_branch_id == to_branch_id),
                and_(InterBranchSettlement.from_branch_id == to_branch_id, InterBranchSettlement.to_branch_id == from_branch_id)
            )
        )
        if entry_type and entry_type != "all":
            q = q.filter(InterBranchSettlement.entry_type == entry_type)

        entries = q.all()
        if not entries:
            return {"error": "No pending entries found between these branches."}, 404

        now_utc = datetime.now(timezone.utc)
        for ent in entries:
            ent.status = "Settled"
            ent.settled_by = admin_user_id
            ent.settled_at = now_utc
            ent.settlement_method = (settlement_method or "Head Office Adjustment").strip()
            ent.settlement_note = (settlement_note or "").strip() or "Bulk pair settlement"
            db.session.add(ent)

        db.session.commit()
        return {"message": f"Approved & settled {len(entries)} inter-branch entry(ies) between selected branches!"}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def reopen_inter_branch_entry(settlement_id, admin_user_id):
    try:
        from app.models.test_booking import InterBranchSettlement
        entry = InterBranchSettlement.query.get(settlement_id)
        if not entry:
            return {"error": "Settlement entry not found"}, 404
        entry.status = "Pending"
        entry.settled_by = None
        entry.settled_at = None
        entry.settlement_method = None
        entry.settlement_note = None
        db.session.add(entry)
        db.session.commit()
        return {"message": f"Settlement IBS-{entry.id} reopened as Pending."}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def get_admin_refund_approvals(branch_id=None, from_date=None, to_date=None, search_query=None):
    try:
        from app.models.test_booking import BookingRefundLog
        from app.models.branch import Branch
        from app.models.user import User
        from app.helper import get_lab_date_bounds
        from sqlalchemy.orm import aliased

        branch_map = {br.id: br.branch_name.replace(" Branch", "").strip() for br in Branch.query.all()}
        AppU = aliased(User)
        InitU = aliased(User)

        q = (
            db.session.query(
                BookingRefundLog,
                AppU.name.label("approver_name"),
                InitU.name.label("initiator_name")
            )
            .outerjoin(AppU, AppU.id == BookingRefundLog.approved_by_user_id)
            .outerjoin(InitU, InitU.id == BookingRefundLog.initiated_by_user_id)
        )
        if branch_id and str(branch_id).isdigit():
            q = q.filter(BookingRefundLog.branch_id == int(branch_id))
        if from_date and to_date:
            s_utc, e_utc = get_lab_date_bounds(from_date, to_date, int(branch_id) if branch_id and str(branch_id).isdigit() else 1)
            q = q.filter(BookingRefundLog.created_at >= s_utc, BookingRefundLog.created_at <= e_utc)

        rows = q.order_by(BookingRefundLog.created_at.desc()).limit(250).all()
        from app.models.test_booking import BookingTransferLog
        ref_bids = [r.booking_id for r, _, _ in rows if r.booking_id]
        tr_orig_map = {}
        if ref_bids:
            for tl in BookingTransferLog.query.filter(BookingTransferLog.new_booking_id.in_(ref_bids)).all():
                if tl.new_booking_id and tl.old_booking_id:
                    tr_orig_map[tl.new_booking_id] = tl.old_booking_id
        items = []
        total_refunded = 0.0
        for r, app_nm, init_nm in rows:
            amt = float(r.refund_amount or 0)
            disp_bid = tr_orig_map.get(r.booking_id, r.booking_id)
            entry = {
                "id": r.id,
                "ref": f"REF-{r.id}",
                "booking_id": r.booking_id,
                "display_booking_id": disp_bid,
                "mr_no": r.mr_no or "—",
                "patient_name": r.patient_name or "Patient",
                "branch_name": branch_map.get(r.branch_id, f"Branch #{r.branch_id}"),
                "refund_amount": amt,
                "tests_summary": r.tests_summary or "—",
                "reason": r.reason or "—",
                "approval_source": r.approval_source or "On-site PIN",
                "approved_by": "Pending Admin Review" if r.approval_source == "Pending Admin Review" else (f"{app_nm or 'Admin'} (Flagged)" if r.approval_source == "Admin Flagged" else (app_nm or "Admin")),
                "initiated_by": init_nm or "Staff",
                "datetime": to_local(r.created_at, "%d-%m-%Y %I:%M:%S %p") if r.created_at else "—"
            }
            if search_query and search_query.strip():
                ql = search_query.strip().lower()
                if ql not in f"{entry['ref']} {entry['booking_id']} {entry.get('display_booking_id', '')} {entry['patient_name']} {entry['mr_no']} {entry['branch_name']} {entry['reason']} {entry['approved_by']} {entry['initiated_by']}".lower():
                    continue
            total_refunded += amt
            items.append(entry)

        return {"items": items, "count": len(items), "total_refunded": round(total_refunded, 2)}, 200
    except Exception as e:
        print(f"Error in get_admin_refund_approvals: {str(e)}")
        return {"error": str(e)}, 500


def get_refund_approval_requests(status_filter="Pending", branch_id=None, search_query=None):
    """Returns Remote Refund Approval Requests for Admin review on /admin/approvals."""
    try:
        from app.models.test_booking import RefundApprovalRequest
        from app.models.branch import Branch
        from app.models.user import User
        from sqlalchemy.orm import aliased

        branch_map = {br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip() for br in Branch.query.all()}
        ReqU = aliased(User)
        RevU = aliased(User)

        q = (
            db.session.query(
                RefundApprovalRequest,
                ReqU.name.label("req_by_name"),
                RevU.name.label("rev_by_name")
            )
            .outerjoin(ReqU, ReqU.id == RefundApprovalRequest.requested_by)
            .outerjoin(RevU, RevU.id == RefundApprovalRequest.reviewed_by)
        )
        if branch_id and str(branch_id).isdigit():
            q = q.filter(RefundApprovalRequest.branch_id == int(branch_id))

        rows = q.order_by(RefundApprovalRequest.requested_at.desc()).limit(300).all()
        from app.models.test_booking import TestBooking, BookingTransferLog
        req_bids = [r.booking_id for r, _, _ in rows if r.booking_id]
        disp_map = {}
        if req_bids:
            for bk in TestBooking.query.filter(TestBooking.id.in_(req_bids)).all():
                disp_map[bk.id] = bk.display_id
            for tl in BookingTransferLog.query.filter(BookingTransferLog.new_booking_id.in_(req_bids)).all():
                if tl.new_booking_id and tl.old_booking_id and tl.new_booking_id not in disp_map:
                    disp_map[tl.new_booking_id] = tl.old_booking_id

        all_items = []
        for r, req_nm, rev_nm in rows:
            disp_bid = disp_map.get(r.booking_id, r.booking_id)
            all_items.append({
                "id": r.id,
                "ref": f"REQ-{r.id}",
                "booking_id": r.booking_id,
                "display_booking_id": disp_bid,
                "linked_booking_id": r.linked_booking_id,
                "mr_no": r.mr_no or "-",
                "patient_name": r.patient_name or "Patient",
                "contact_no": r.contact_no or "-",
                "branch_id": r.branch_id,
                "branch_name": branch_map.get(r.branch_id, f"Branch #{r.branch_id}"),
                "refund_amount": float(r.refund_amount or 0),
                "cash_breakdown": r.cash_breakdown,
                "tests_summary": r.tests_summary or "-",
                "reason": r.reason or "-",
                "requested_by": req_nm or "Staff",
                "requested_at": to_local(r.requested_at, "%d-%m-%Y %I:%M:%S %p") if r.requested_at else "-",
                "status": r.status,
                "reviewed_by": rev_nm,
                "reviewed_at": to_local(r.reviewed_at, "%d-%m-%Y %I:%M:%S %p") if r.reviewed_at else None,
                "admin_note": r.admin_note,
                "processed_refund_log_id": r.processed_refund_log_id,
                "already_refunded": bool(r.processed_refund_log_id)
            })

        counts = {
            "pending": sum(1 for i in all_items if i["status"] == "Pending"),
            "approved": sum(1 for i in all_items if i["status"] == "Approved"),
            "rejected": sum(1 for i in all_items if i["status"] == "Rejected"),
            "all": len(all_items)
        }
        pending_total = round(sum(i["refund_amount"] for i in all_items if i["status"] == "Pending"), 2)

        filtered = all_items
        if status_filter and status_filter.lower() != "all":
            filtered = [i for i in filtered if i["status"].lower() == status_filter.lower()]
        if search_query and search_query.strip():
            ql = search_query.strip().lower()
            filtered = [
                i for i in filtered
                if ql in f"{i['ref']} {i['booking_id']} {i.get('display_booking_id', '')} {i['patient_name']} {i['mr_no']} {i['branch_name']} {i['tests_summary']} {i['reason']} {i['requested_by']} {i['status']}".lower()
            ]

        return {
            "items": filtered,
            "counts": counts,
            "pending_total_amount": pending_total
        }, 200
    except Exception as e:
        print("Error in get_refund_approval_requests:", e)
        return {"error": str(e)}, 500


def approve_refund_request(request_id, admin_user_id, admin_note=""):
    """
    Admin remotely approves a Pending RefundApprovalRequest.
    Executes the real process_refund_service at req.branch_id (the physical counter branch),
    records Head #6 Refund Expense, logs BookingRefundLog, syncs InterBranchSettlement,
    and marks the request Approved.
    """
    try:
        from app.models.test_booking import RefundApprovalRequest
        from app.models.user import User
        from app.blueprints.booking import services as booking_services

        req = RefundApprovalRequest.query.get(request_id)
        if not req:
            return {"error": "Refund approval request not found."}, 404
        if req.status != "Pending":
            return {"error": f"Request REQ-{req.id} is already {req.status}."}, 400

        admin_user = User.query.get(admin_user_id)
        if not admin_user:
            return {"error": "Authorizing Admin account not found."}, 401

        if req.processed_refund_log_id:
            from app.models.test_booking import BookingRefundLog
            rlog = BookingRefundLog.query.get(req.processed_refund_log_id)
            if rlog:
                rlog.approved_by_user_id = admin_user.id
                rlog.approval_source = "Admin Reviewed"
                db.session.add(rlog)
            req.status = "Approved"
            req.reviewed_by = admin_user.id
            req.reviewed_at = datetime.now(timezone.utc)
            req.admin_note = (admin_note or "").strip() or "Reviewed & approved by Admin"
            db.session.add(req)
            db.session.commit()
            return {
                "message": f"Refund REQ-{req.id} (Booking #{req.booking_id}) reviewed and approved.",
                "refund_amount": float(req.refund_amount or 0),
                "refund_log_id": req.processed_refund_log_id
            }, 200

        raw_reason = (req.reason or "").strip()
        if "[refund method: online]" in raw_reason.lower():
            parsed_refund_method = "Online"
            clean_reason = raw_reason.replace("[Refund Method: Online]", "").replace("[refund method: online]", "").strip()
        else:
            parsed_refund_method = "Cash"
            clean_reason = raw_reason

        res, code = booking_services.process_refund_service(
            booking_id=req.booking_id,
            user_id=req.requested_by,
            branch_id=req.branch_id,
            refund_reason=clean_reason or raw_reason,
            remote_approved_admin=admin_user,
            approval_source="Remote Approval",
            skip_request_id=req.id,
            refund_method=parsed_refund_method
        )
        if code != 200:
            return res, code

        # Refresh request after process_refund_service commit and mark Approved
        req = RefundApprovalRequest.query.get(request_id)
        req.status = "Approved"
        req.reviewed_by = admin_user.id
        req.reviewed_at = datetime.now(timezone.utc)
        req.admin_note = (admin_note or "").strip() or "Approved remotely by Admin"
        req.processed_refund_log_id = res.get("refund_log_id")
        db.session.add(req)
        db.session.commit()

        return {
            "message": f"Request REQ-{req.id} approved remotely! {res.get('message', 'Refund processed.')}",
            "refund_amount": res.get("refund_amount"),
            "refund_log_id": res.get("refund_log_id")
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in approve_refund_request:", e)
        return {"error": str(e)}, 500


def reject_refund_request(request_id, admin_user_id, admin_note=""):
    """Admin rejects a Pending RefundApprovalRequest without cancelling the booking."""
    try:
        from app.models.test_booking import RefundApprovalRequest

        req = RefundApprovalRequest.query.get(request_id)
        if not req:
            return {"error": "Refund approval request not found."}, 404
        if req.status != "Pending":
            return {"error": f"Request REQ-{req.id} is already {req.status}."}, 400

        req.status = "Rejected"
        req.reviewed_by = admin_user_id
        req.reviewed_at = datetime.now(timezone.utc)

        if req.processed_refund_log_id:
            from app.models.test_booking import BookingRefundLog
            rlog = BookingRefundLog.query.get(req.processed_refund_log_id)
            if rlog:
                rlog.approved_by_user_id = admin_user_id
                rlog.approval_source = "Admin Flagged"
                db.session.add(rlog)
            req.admin_note = (admin_note or "").strip() or "Flagged by Admin during post-refund review"
            db.session.add(req)
            db.session.commit()
            return {"message": f"Refund REQ-{req.id} (Booking #{req.booking_id}) flagged by Admin for follow-up."}, 200

        req.admin_note = (admin_note or "").strip() or "Rejected by Admin"
        db.session.add(req)
        db.session.commit()

        return {"message": f"Refund request REQ-{req.id} rejected. Booking #{req.booking_id} remains active."}, 200
    except Exception as e:
        db.session.rollback()
        print("Error in reject_refund_request:", e)
        return {"error": str(e)}, 500


def _dm_day(r):
    return to_local(r.created_at, "%Y-%m-%d") if r.created_at else ""


def _dm_siblings(row):
    """All queued messages for the same doctor phone, same local day and same status (one bundle)."""
    from app.models.test_booking import DoctorMessageApproval
    cands = DoctorMessageApproval.query.filter(
        DoctorMessageApproval.normalized_phone == row.normalized_phone,
        DoctorMessageApproval.status == row.status,
    ).order_by(DoctorMessageApproval.created_at.asc()).all()
    day = _dm_day(row)
    sibs = [c for c in cands if _dm_day(c) == day]
    return sibs or [row]


def _dm_bundle_text(rows):
    """One combined thank-you message for all of a doctor's patients in a day."""
    from app.utils.whatsapp import get_whatsapp_template_settings, render_referral_whatsapp_message
    import re

    cfg = get_whatsapp_template_settings()
    doc = rows[0].doctor_name or "Doctor"
    if not bool(cfg.get("include_case_info")):
        return render_referral_whatsapp_message(doctor_name=doc, settings=cfg)

    d_disp = doc.strip() if doc else "Doctor"
    if not d_disp.lower().startswith("dr.") and not d_disp.lower().startswith("dr "):
        d_disp = f"Dr. {d_disp}"

    base_txt = str(cfg.get("template_body") or "")
    base_txt = base_txt.replace("{doctor_name}", d_disp).replace("{brand_name}", "TMC Diagnostic Center").replace("{branch_name}", "TMC Diagnostic Center").strip()
    case_lines = [f"*Cases Referred ({len(rows)}):*"]
    for i, r in enumerate(rows, 1):
        case_lines.append(f"{i}. {r.patient_name or 'Patient'} (MR: {r.mr_no or '-'}) - {r.tests_summary or 'Diagnostic Scan'}")
    case_block = "\n".join(case_lines)

    signoff_match = re.search(r"\n\n(?=Warm regards,|Regards,|Best regards,)", base_txt, re.IGNORECASE)
    if signoff_match:
        idx = signoff_match.start()
        return base_txt[:idx] + "\n\n" + case_block + base_txt[idx:]
    return base_txt + "\n\n" + case_block


def get_doctor_message_approvals(status_filter="Pending", branch_id=None, search_query=None, date_filter="all"):
    """Returns queued/reviewed referring-doctor WhatsApp thank-you messages for Admin approval."""
    try:
        from app.models.test_booking import DoctorMessageApproval
        from app.models.branch import Branch
        from app.models.user import User
        from sqlalchemy.orm import aliased
        from zoneinfo import ZoneInfo

        branch_map = {
            br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip()
            for br in Branch.query.all()
        }
        CreatorU = aliased(User)
        ReviewerU = aliased(User)

        q = (
            db.session.query(
                DoctorMessageApproval,
                CreatorU.name.label("created_by_name"),
                ReviewerU.name.label("reviewed_by_name"),
            )
            .outerjoin(CreatorU, CreatorU.id == DoctorMessageApproval.created_by)
            .outerjoin(ReviewerU, ReviewerU.id == DoctorMessageApproval.reviewed_by)
        )
        if branch_id and str(branch_id).isdigit():
            q = q.filter(DoctorMessageApproval.branch_id == int(branch_id))

        if str(date_filter or "").strip().lower() == "today":
            local_tz = ZoneInfo("Asia/Karachi")
            now_local = datetime.now(timezone.utc).astimezone(local_tz)
            lab_today = (now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()
            start_utc = datetime(lab_today.year, lab_today.month, lab_today.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
            end_utc = start_utc + timedelta(hours=20)
            q = q.filter(DoctorMessageApproval.created_at >= start_utc, DoctorMessageApproval.created_at <= end_utc)

        rows = q.order_by(DoctorMessageApproval.created_at.desc()).limit(300).all()
        from app.models.test_booking import TestBooking
        msg_bids = [r.booking_id for r, _, _ in rows if r.booking_id]
        msg_disp_map = {bk.id: bk.display_id for bk in TestBooking.query.filter(TestBooking.id.in_(msg_bids)).all()} if msg_bids else {}

        all_items = []
        bundles = {}
        for r, c_nm, rev_nm in rows:
            doc_disp = r.doctor_name or "Doctor"
            if not doc_disp.lower().startswith("dr"):
                doc_disp = f"Dr. {doc_disp}"
            all_items.append({
                "id": r.id,
                "ref": f"MSG-{r.id}",
                "booking_id": r.booking_id,
                "display_booking_id": msg_disp_map.get(r.booking_id, r.booking_id),
                "branch_id": r.branch_id,
                "branch_name": branch_map.get(r.branch_id, f"Branch #{r.branch_id}") if r.branch_id else "—",
                "mr_no": r.mr_no or "—",
                "patient_name": r.patient_name or "Patient",
                "tests_summary": r.tests_summary or "—",
                "doctor_name": doc_disp,
                "doctor_phone": r.doctor_phone or r.normalized_phone,
                "normalized_phone": r.normalized_phone,
                "trigger_type": r.trigger_type or "New Booking",
                "message_text": r.message_text or "",
                "status": r.status,
                "delivery_note": r.delivery_note,
                "created_by": c_nm or "Staff",
                "created_at": to_local(r.created_at, "%d-%m-%Y %I:%M:%S %p") if r.created_at else "—",
                "reviewed_by": rev_nm,
                "reviewed_at": to_local(r.reviewed_at, "%d-%m-%Y %I:%M:%S %p") if r.reviewed_at else None,
            })
            bundles.setdefault((r.normalized_phone, _dm_day(r), r.status), []).append((r, all_items[-1]))

        # Collapse same doctor + same day + same status into one bundled request
        collapsed = []
        for grp in bundles.values():
            leader = grp[0][1]
            leader["bundle_ids"] = [it["id"] for _, it in grp]
            leader["bundle_count"] = len(grp)
            leader["bundle_patients"] = [
                {"patient_name": it["patient_name"], "mr_no": it["mr_no"],
                 "display_booking_id": it["display_booking_id"], "tests_summary": it["tests_summary"],
                 "branch_name": it["branch_name"], "created_by": it["created_by"], "created_at": it["created_at"]}
                for _, it in grp
            ]
            if len(grp) > 1:
                leader["message_text"] = _dm_bundle_text([rr for rr, _ in reversed(grp)])
                leader["trigger_type"] = f"Bundled ({len(grp)} patients)"
            collapsed.append(leader)
        all_items = sorted(collapsed, key=lambda i: max(i["bundle_ids"]), reverse=True)

        counts = {
            "pending": sum(1 for i in all_items if i["status"] == "Pending"),
            "sent": sum(1 for i in all_items if i["status"] == "Sent"),
            "rejected": sum(1 for i in all_items if i["status"] == "Rejected"),
            "failed": sum(1 for i in all_items if i["status"] == "Failed"),
            "all": len(all_items),
        }

        filtered = all_items
        if status_filter and status_filter.lower() != "all":
            filtered = [i for i in filtered if i["status"].lower() == status_filter.lower()]
        if search_query and search_query.strip():
            ql = search_query.strip().lower()
            filtered = [
                i for i in filtered
                if ql in f"{i['ref']} {i['booking_id']} {i.get('display_booking_id', '')} {i['patient_name']} {i['mr_no']} {i['doctor_name']} {i['doctor_phone']} {i['branch_name']} {i['tests_summary']} {i['created_by']} {i['status']} {' '.join(p['patient_name'] + ' ' + str(p['mr_no']) for p in i['bundle_patients'])}".lower()
            ]

        return {"items": filtered, "counts": counts}, 200
    except Exception as e:
        print("Error in get_doctor_message_approvals:", e)
        return {"error": str(e)}, 500


def update_doctor_whatsapp_template(template_body, include_case_info, admin_user_id, apply_to_pending=True):
    """Save default WhatsApp template + case-info setting, optionally refreshing Pending messages."""
    try:
        from app.utils.whatsapp import save_whatsapp_template_settings, render_referral_whatsapp_message
        from app.models.test_booking import DoctorMessageApproval
        from app.models.branch import Branch

        saved = save_whatsapp_template_settings(
            template_body=template_body,
            include_case_info=bool(include_case_info),
            user_id=admin_user_id,
        )

        updated_pending = 0
        if apply_to_pending:
            br_map = {b.id: b.branch_name for b in Branch.query.all()}
            pending_rows = DoctorMessageApproval.query.filter_by(status="Pending").all()
            for row in pending_rows:
                b_name = br_map.get(row.branch_id, "TMC Diagnostic Center")
                b_date = to_local(row.created_at, "%d %b %Y") if row.created_at else ""
                row.message_text = render_referral_whatsapp_message(
                    doctor_name=row.doctor_name or "Doctor",
                    patient_name=row.patient_name or "Patient",
                    mr_no=row.mr_no or "—",
                    branch_name=b_name,
                    test_names=row.tests_summary or "Diagnostic Scan",
                    booking_date=b_date,
                    settings=saved,
                )
                db.session.add(row)
                updated_pending += 1
            db.session.commit()

        saved["updated_pending"] = updated_pending
        saved["message"] = (
            f"Default WhatsApp template saved! Updated {updated_pending} pending message(s)."
            if apply_to_pending
            else "Default WhatsApp template saved for future messages."
        )
        return saved, 200
    except Exception as e:
        db.session.rollback()
        print("Error in update_doctor_whatsapp_template:", e)
        return {"error": str(e)}, 500


def approve_doctor_message(msg_id, admin_user_id, custom_message=None):
    """Admin approves & dispatches a queued referring-doctor WhatsApp thank-you message."""
    try:
        from app.models.test_booking import DoctorMessageApproval
        from app.utils.whatsapp import send_whatsapp_message

        row = DoctorMessageApproval.query.get(msg_id)
        if not row:
            return {"error": "Message approval record not found."}, 404
        if row.status == "Sent":
            return {"error": f"Message MSG-{row.id} has already been sent."}, 400

        from app.utils.notification_flows import is_flow_enabled
        if not is_flow_enabled("whatsapp_approval_dispatch"):
            return {
                "error": "WhatsApp Approval Dispatch flow is currently turned OFF in Emails & WhatsApp settings. Enable it first to send."
            }, 400

        sibs = _dm_siblings(row)
        if row.id not in [x.id for x in sibs]:
            sibs.append(row)
        default_text = _dm_bundle_text(sibs) if len(sibs) > 1 else row.message_text
        final_text = (custom_message or "").strip() or default_text
        ok, detail = send_whatsapp_message(row.normalized_phone or row.doctor_phone, final_text)

        now_utc = datetime.now(timezone.utc)
        for x in sibs:
            x.message_text = final_text
            x.reviewed_by = admin_user_id
            x.reviewed_at = now_utc
            x.delivery_note = detail if x is row else f"Bundled with MSG-{row.id}: {detail}"
            x.status = "Sent" if ok else "Failed"
            db.session.add(x)
        db.session.commit()

        if ok:
            return {"message": f"WhatsApp message MSG-{row.id} sent to {row.doctor_name} ({row.doctor_phone})!", "status": "Sent"}, 200
        return {"error": f"WhatsApp delivery failed for MSG-{row.id}: {detail}. You can retry anytime.", "status": "Failed"}, 502
    except Exception as e:
        db.session.rollback()
        print("Error in approve_doctor_message:", e)
        return {"error": str(e)}, 500


def reject_doctor_message(msg_id, admin_user_id, note=""):
    """Admin skips/rejects a queued referring-doctor WhatsApp message without sending."""
    try:
        from app.models.test_booking import DoctorMessageApproval

        row = DoctorMessageApproval.query.get(msg_id)
        if not row:
            return {"error": "Message approval record not found."}, 404
        if row.status == "Sent":
            return {"error": f"Message MSG-{row.id} was already sent."}, 400

        for x in _dm_siblings(row):
            x.status = "Rejected"
            x.reviewed_by = admin_user_id
            x.reviewed_at = datetime.now(timezone.utc)
            x.delivery_note = (note or "").strip() or "Skipped by Admin"
            db.session.add(x)
        db.session.commit()
        return {"message": f"Message MSG-{row.id} for {row.doctor_name} marked as Not Sent (Skipped)."}, 200
    except Exception as e:
        db.session.rollback()
        print("Error in reject_doctor_message:", e)
        return {"error": str(e)}, 500


def bulk_doctor_messages_action(msg_ids, action, admin_user_id, note=""):
    """Bulk approve & send OR bulk skip/reject multiple queued doctor WhatsApp messages."""
    try:
        if not msg_ids or not isinstance(msg_ids, list):
            return {"error": "No messages selected."}, 400

        sent_cnt = 0
        failed_cnt = 0
        skipped_cnt = 0
        for mid in msg_ids:
            try:
                mid_int = int(mid)
            except (TypeError, ValueError):
                continue
            if action == "approve":
                _, code = approve_doctor_message(mid_int, admin_user_id)
                if code == 200:
                    sent_cnt += 1
                else:
                    failed_cnt += 1
            elif action == "reject":
                _, code = reject_doctor_message(mid_int, admin_user_id, note=note or "Bulk skipped by Admin")
                if code == 200:
                    skipped_cnt += 1

        if action == "approve":
            msg = f"Sent {sent_cnt} message(s)" + (f" ({failed_cnt} failed — see Failed filter to retry)." if failed_cnt else "!")
            return {"message": msg, "sent": sent_cnt, "failed": failed_cnt}, 200
        return {"message": f"Skipped {skipped_cnt} message(s) — not sent to doctors.", "skipped": skipped_cnt}, 200
    except Exception as e:
        return {"error": str(e)}, 500


def get_discount_review_requests(status_filter="Pending", branch_id=None, search_query=None):
    """Returns over-limit discount review cases flagged by non-Admin staff bookings."""
    try:
        import json as _json
        from app.models.test_booking import DiscountReviewRequest
        from app.models.branch import Branch
        from app.models.user import User
        from sqlalchemy.orm import aliased

        branch_map = {br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip() for br in Branch.query.all()}
        BookedU = aliased(User)
        RevU = aliased(User)

        q = (
            db.session.query(
                DiscountReviewRequest,
                BookedU.name.label("booked_by_name"),
                RevU.name.label("reviewed_by_name")
            )
            .outerjoin(BookedU, BookedU.id == DiscountReviewRequest.booked_by)
            .outerjoin(RevU, RevU.id == DiscountReviewRequest.reviewed_by)
        )
        if branch_id and str(branch_id).isdigit():
            q = q.filter(DiscountReviewRequest.branch_id == int(branch_id))

        rows = q.order_by(DiscountReviewRequest.created_at.desc()).limit(300).all()
        from app.models.test_booking import TestBooking
        disc_bids = [r.booking_id for r, _, _ in rows if r.booking_id]
        disc_disp_map = {bk.id: bk.display_id for bk in TestBooking.query.filter(TestBooking.id.in_(disc_bids)).all()} if disc_bids else {}

        all_items = []
        for r, booked_nm, rev_nm in rows:
            try:
                breakdown = _json.loads(r.tests_breakdown) if r.tests_breakdown else []
            except Exception:
                breakdown = []

            all_items.append({
                "id": r.id,
                "ref": f"DISC-{r.id}",
                "booking_id": r.booking_id,
                "display_booking_id": disc_disp_map.get(r.booking_id, r.booking_id),
                "branch_id": r.branch_id,
                "branch_name": branch_map.get(r.branch_id, f"Branch #{r.branch_id}") if r.branch_id else "-",
                "mr_no": r.mr_no or "-",
                "patient_name": r.patient_name or "Patient",
                "tests_summary": r.tests_summary or "-",
                "tests_breakdown": breakdown,
                "total_amount": round(float(r.total_amount or 0), 2),
                "allowed_floor_price": round(float(r.allowed_floor_price or 0), 2),
                "max_allowed_discount": round(float(r.max_allowed_discount or 0), 2),
                "discount_type": r.discount_type or "Amount",
                "discount_value": round(float(r.discount_value or 0), 2),
                "actual_discount_amount": round(float(r.actual_discount_amount or 0), 2),
                "net_amount": round(float(r.net_amount or 0), 2),
                "excess_discount_amount": round(float(r.excess_discount_amount or 0), 2),
                "booked_by": booked_nm or "Staff",
                "created_at": to_local(r.created_at, "%d-%m-%Y %I:%M:%S %p") if r.created_at else "-",
                "status": r.status,
                "reviewed_by": rev_nm,
                "reviewed_at": to_local(r.reviewed_at, "%d-%m-%Y %I:%M:%S %p") if r.reviewed_at else None,
                "admin_note": r.admin_note
            })

        counts = {
            "pending": sum(1 for x in all_items if x["status"] == "Pending"),
            "reviewed": sum(1 for x in all_items if x["status"] == "Reviewed"),
            "flagged": sum(1 for x in all_items if x["status"] == "Flagged"),
            "all": len(all_items)
        }
        total_excess_pending = round(sum(x["excess_discount_amount"] for x in all_items if x["status"] == "Pending"), 2)

        filtered = all_items
        if status_filter and status_filter != "all":
            filtered = [x for x in filtered if x["status"] == status_filter]
        if search_query and search_query.strip():
            ql = search_query.strip().lower()
            filtered = [
                x for x in filtered
                if ql in f"{x['ref']} {x['booking_id']} {x.get('display_booking_id', '')} {x['mr_no']} {x['patient_name']} {x['branch_name']} {x['tests_summary']} {x['booked_by']} {x['admin_note'] or ''}".lower()
            ]

        return {
            "items": filtered,
            "counts": counts,
            "total_excess_pending": total_excess_pending
        }, 200
    except Exception as e:
        print("Error in get_discount_review_requests:", e)
        return {"error": str(e)}, 500


def resolve_discount_review_request(review_id, admin_user_id, new_status, admin_note=""):
    """Admin marks an over-limit discount case as Reviewed (approved) or Flagged for follow-up."""
    try:
        from app.models.test_booking import DiscountReviewRequest

        if new_status not in ("Reviewed", "Flagged", "Pending"):
            return {"error": "Invalid review status."}, 400

        row = DiscountReviewRequest.query.get(review_id)
        if not row:
            return {"error": "Discount review record not found."}, 404

        row.status = new_status
        row.reviewed_by = admin_user_id
        row.reviewed_at = datetime.now(timezone.utc)
        if admin_note is not None:
            row.admin_note = str(admin_note).strip() or None
        db.session.add(row)
        db.session.commit()

        label = "approved & marked Reviewed" if new_status == "Reviewed" else ("flagged for follow-up" if new_status == "Flagged" else "reopened as Pending")
        return {"message": f"Discount review DISC-{row.id} (Booking #{row.booking_id}) {label}."}, 200
    except Exception as e:
        db.session.rollback()
        print("Error in resolve_discount_review_request:", e)
        return {"error": str(e)}, 500
