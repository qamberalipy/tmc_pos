"""
app/utils/scheduled_emails.py

Zero-dependency, multi-worker-safe scheduled Admin email jobs:
1. 11:30 PM (Asia/Karachi): Alert Admins if any scan patient is still Waiting at Technician Drive.
2. 1:00 AM (Asia/Karachi): Send each branch's Daily Closing Sheet digest to Admins.
"""
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, text

from app.extensions import db

logger = logging.getLogger(__name__)

PKT_TZ = ZoneInfo("Asia/Karachi")
_scheduler_lock = threading.Lock()
_scheduler_started = False
_runs_table_ready = False


def _ensure_runs_table() -> None:
    global _runs_table_ready
    if _runs_table_ready:
        return
    with db.engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS scheduled_email_runs (
                    job_key VARCHAR(80) NOT NULL,
                    lab_date DATE NOT NULL,
                    branch_id INTEGER NOT NULL DEFAULT 0,
                    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    PRIMARY KEY (job_key, lab_date, branch_id)
                )
                """
            )
        )
    _runs_table_ready = True


def _claim_run(job_key: str, lab_date, branch_id: int = 0) -> bool:
    """Atomically claim a scheduled run across all Gunicorn workers."""
    _ensure_runs_table()
    with db.engine.begin() as conn:
        row = conn.execute(
            text(
                """
                INSERT INTO scheduled_email_runs (job_key, lab_date, branch_id)
                VALUES (:jk, :ld, :bid)
                ON CONFLICT (job_key, lab_date, branch_id) DO NOTHING
                RETURNING job_key
                """
            ),
            {"jk": job_key, "ld": lab_date, "bid": int(branch_id or 0)},
        ).fetchone()
    return row is not None


def _release_run(job_key: str, lab_date, branch_id: int = 0) -> None:
    """Release a claim if SMTP sending failed so it can retry cleanly."""
    try:
        _ensure_runs_table()
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM scheduled_email_runs "
                    "WHERE job_key = :jk AND lab_date = :ld AND branch_id = :bid"
                ),
                {"jk": job_key, "ld": lab_date, "bid": int(branch_id or 0)},
            )
    except Exception as exc:
        logger.warning("Failed to release scheduled_email_runs claim: %s", exc)


def _get_active_admin_emails() -> list[str]:
    from app.models.role import Role
    from app.models.user import User

    admins = (
        db.session.query(User)
        .filter(
            or_(
                User.role_id == 1,
                User.role_id == db.session.query(Role.id).filter(Role.role == "admin").scalar_subquery(),
            ),
            User.is_active.is_(True),
        )
        .all()
    )
    return sorted({a.email.strip() for a in admins if a.email and "@" in a.email})


def run_pending_technician_alert(app, lab_date=None, force: bool = False) -> dict:
    """
    Checks all branches for scan patients still Waiting at Technician Drive for `lab_date`.
    If >= 1 patient is pending, sends an email to active Admins.
    """
    with app.app_context():
        from app.helper import get_lab_date_bounds
        from app.models.branch import Branch
        from app.models.test_booking import TestBooking
        from app.models.test_booking_details import TestBookingDetails
        from app.models.test_registration import Test_registration
        from app.models.user import User
        from app.utils.email import build_pending_technician_email, send_email
        from app.utils.notification_flows import is_flow_enabled
        from app.utils.timezone import to_local

        if not force and not is_flow_enabled("email_tech_pending_1130pm"):
            return {"sent": False, "reason": "flow_disabled"}

        if lab_date is None:
            now_local = datetime.now(PKT_TZ)
            lab_date = (now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()

        lab_date_str = lab_date.strftime("%Y-%m-%d")
        lab_date_label = lab_date.strftime("%d %b %Y")

        branches = Branch.query.order_by(Branch.id.asc()).all()
        branch_groups = []
        total_pending = 0

        for br in branches:
            start_utc, end_utc = get_lab_date_bounds(lab_date_str, lab_date_str, br.id)
            effective_ts = func.coalesce(TestBooking.queued_at, TestBooking.create_at)
            allowed_cat_exists = (
                db.session.query(TestBookingDetails.id)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(
                    TestBookingDetails.booking_id == TestBooking.id,
                    func.lower(func.trim(Test_registration.category)).in_(("screening", "full study", "contrast")),
                )
                .exists()
            )
            rows = (
                db.session.query(TestBooking, User.name.label("booked_by_name"))
                .outerjoin(User, User.id == TestBooking.create_by)
                .filter(
                    TestBooking.branch_id == br.id,
                    or_(TestBooking.is_appointment == False, TestBooking.is_appointment.is_(None)),
                    or_(TestBooking.is_queued == True, TestBooking.is_queued.is_(None)),
                    or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out.is_(None)),
                    or_(TestBooking.tech_work_status.is_(None), ~TestBooking.tech_work_status.in_(("Done", "Attended"))),
                    allowed_cat_exists,
                    and_(effective_ts >= start_utc, effective_ts <= end_utc),
                )
                .order_by(effective_ts.asc())
                .all()
            )
            if not rows:
                continue

            bk_ids = [b.id for b, _ in rows]
            tests_map = {}
            test_rows = (
                db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(bk_ids))
                .all()
            )
            for bid, tname in test_rows:
                tests_map.setdefault(bid, []).append(tname)

            items = []
            for b, booked_by_name in rows:
                disp_id = (
                    b.transferred_from_booking_id
                    if (b.is_transferred_in and b.transferred_from_booking_id)
                    else b.id
                )
                items.append({
                    "booking_id": b.id,
                    "display_booking_id": disp_id,
                    "mr_no": b.mr_no or "-",
                    "patient_name": b.patient_name or "Patient",
                    "tests_summary": ", ".join(tests_map.get(b.id, [])) or "MRI / Scan",
                    "booked_time": to_local(b.create_at, "%d-%b %I:%M %p") if b.create_at else "-",
                    "booked_by": booked_by_name or "Staff",
                })

            total_pending += len(items)
            branch_groups.append({"branch_name": br.branch_name, "items": items})

        if total_pending == 0:
            return {"sent": False, "reason": "no_pending_patients", "pending_count": 0}

        admin_emails = _get_active_admin_emails()
        if not admin_emails:
            return {"sent": False, "reason": "no_admin_emails", "pending_count": total_pending}

        if not force and not _claim_run("tech_pending_1130pm", lab_date, 0):
            return {"sent": False, "reason": "already_sent"}

        base_url = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")
        drive_url = f"{base_url}/booking/view/technician-drive" if base_url else None

        html_body, text_body = build_pending_technician_email(
            lab_date_label=lab_date_label,
            branch_groups=branch_groups,
            total_pending=total_pending,
            drive_url=drive_url,
        )
        subject = f"Pending Technician Patients ({total_pending}) – {lab_date_label}"
        ok = send_email(to=admin_emails, subject=subject, html_body=html_body, text_body=text_body)
        if not ok and not force:
            _release_run("tech_pending_1130pm", lab_date, 0)
        return {"sent": bool(ok), "pending_count": total_pending, "recipients": admin_emails}


def run_daily_closing_sheet_email(app, lab_date=None, force: bool = False) -> dict:
    """
    Automatically builds and emails each branch's Day Closing Sheet digest for `lab_date`
    to all active Admins at 1:00 AM.
    """
    with app.app_context():
        from flask import session as flask_session
        from app.blueprints.reports.services import build_closing_sheet_data
        from app.models.branch import Branch
        from app.utils.email import build_daily_closing_sheet_email, send_email
        from app.utils.notification_flows import is_flow_enabled

        if not force and not is_flow_enabled("email_daily_closing_sheet_1am"):
            return {"sent": False, "reason": "flow_disabled"}

        if lab_date is None:
            now_local = datetime.now(PKT_TZ)
            lab_date = (now_local - timedelta(days=1)).date()

        lab_date_str = lab_date.strftime("%Y-%m-%d")
        admin_emails = _get_active_admin_emails()
        if not admin_emails:
            return {"sent": False, "reason": "no_admin_emails"}

        base_url = (os.getenv("APP_BASE_URL") or "").strip().rstrip("/")
        sheet_url = f"{base_url}/reports/day-sheet?date={lab_date_str}" if base_url else None

        branches = Branch.query.order_by(Branch.id.asc()).all()
        sent_branches = []

        for br in branches:
            if not force and not _claim_run("daily_closing_1am", lab_date, br.id):
                continue

            with app.test_request_context():
                flask_session["user_name"] = "Automated Scheduler"
                flask_session["branch_id"] = br.id
                sheet_data = build_closing_sheet_data(
                    branch_id=br.id,
                    date_str=lab_date_str,
                    user_id=None,
                    sheet_type="day",
                )

            html_body, text_body = build_daily_closing_sheet_email(sheet_data, sheet_url=sheet_url)
            date_lbl = (sheet_data.get("meta") or {}).get("date_formatted") or lab_date_str
            subject = f"Daily Closing Sheet – {br.branch_name} ({date_lbl})"
            ok = send_email(to=admin_emails, subject=subject, html_body=html_body, text_body=text_body)
            if ok:
                sent_branches.append(br.branch_name)
            elif not force:
                _release_run("daily_closing_1am", lab_date, br.id)

        return {"sent": bool(sent_branches), "branches": sent_branches, "lab_date": lab_date_str}


def _scheduler_loop(app) -> None:
    while True:
        try:
            now_local = datetime.now(PKT_TZ)
            # 11:30 PM -> 11:45 PM PKT: Pending Technician Patients Alert
            if now_local.hour == 23 and 30 <= now_local.minute <= 45:
                run_pending_technician_alert(app, lab_date=now_local.date())
            # 1:00 AM -> 1:15 AM PKT: Automated Daily Closing Sheet for the ending Lab Day
            if now_local.hour == 1 and 0 <= now_local.minute <= 15:
                run_daily_closing_sheet_email(app, lab_date=(now_local - timedelta(days=1)).date())
        except Exception as exc:
            logger.warning("Scheduled email loop error: %s", exc)
        time.sleep(45)


def start_email_scheduler(app) -> None:
    """Start the background daemon scheduler once per worker process."""
    global _scheduler_started
    if os.getenv("DISABLE_EMAIL_SCHEDULER", "").strip().lower() == "true":
        return
    # Skip when running Flask/Alembic CLI or one-off python -c commands
    argv0 = " ".join(sys.argv).lower()
    if any(tok in argv0 for tok in ("flask db", "alembic")):
        return

    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True
        t = threading.Thread(target=_scheduler_loop, args=(app,), name="tmc-email-scheduler", daemon=True)
        t.start()
