"""
app/utils/notification_flows.py

Central registry and PostgreSQL-backed ON/OFF toggle helper for all active
Email and WhatsApp notification flows in TMC Diagnostic Center.
"""
import logging
import os
from sqlalchemy import text

from app.extensions import db
from app.utils.timezone import to_local

logger = logging.getLogger(__name__)

NOTIFICATION_FLOWS = [
    # --- EMAIL FLOWS ---
    {
        "flow_number": 1,
        "key": "email_staff_assign_radiologist",
        "channel": "email",
        "name": "Flow 1: Staff Assignment to Radiologist",
        "trigger": "Staff / Admin assigns test(s) to a reporting radiologist (POST /reports/assign_tests)",
        "recipients": "Assigned Radiologist (To) + Active Admins (CC)",
        "description": (
            "Sends a formatted HTML case assignment email with booking IDs, MR numbers, "
            "patient names, assigned tests, and a direct link to Pending Cases."
        ),
        "default_enabled": True,
    },
    {
        "flow_number": 2,
        "key": "email_refund_completed_alert",
        "channel": "email",
        "name": "Flow 2: Refund Completed Alert",
        "trigger": "Booking refund is processed (process_booking_refund)",
        "recipients": "Active Admins + Authorizing Admin",
        "description": (
            "Sends an immediate refund audit alert with booking details, refund amount, "
            "payout method, initiator, and authorizing admin."
        ),
        "default_enabled": True,
    },
    {
        "flow_number": 3,
        "key": "email_refund_approval_request",
        "channel": "email",
        "name": "Flow 3: Remote Refund Approval Request",
        "trigger": "Staff submits a remote refund request for Admin approval (create_refund_request)",
        "recipients": "Active Admins",
        "description": (
            "Alerts Admins that a new refund approval request (REQ-#) is awaiting review "
            "in the Approvals console."
        ),
        "default_enabled": True,
    },
    {
        "flow_number": 4,
        "key": "email_referral_share_issued",
        "channel": "email",
        "name": "Flow 4: Referral Share Issued Alert",
        "trigger": "Referral share payout is issued (_notify_admins_referral_share_issued)",
        "recipients": "Active Admins only",
        "description": (
            "Notifies Admins whenever a referral share payment is issued, including "
            "provider name, amount, issuer, and branch."
        ),
        "default_enabled": True,
    },
    # --- WHATSAPP FLOWS ---
    {
        "flow_number": 5,
        "key": "whatsapp_referral_new_booking",
        "channel": "whatsapp",
        "name": "Flow 5: Referring Doctor Thank-You (New Booking)",
        "trigger": "New booking created with a referring doctor (_dispatch_referral_doctor_booking_whatsapp)",
        "recipients": "Referring Doctor (queued into Admin Approvals)",
        "description": (
            "Generates and queues a WhatsApp thank-you message to the referring doctor "
            "for Admin approval."
        ),
        "default_enabled": True,
    },
    {
        "flow_number": 6,
        "key": "whatsapp_referral_updated",
        "channel": "whatsapp",
        "name": "Flow 6: Referring Doctor Notice (Referral Updated)",
        "trigger": "Referring doctor updated/assigned during referral share update (_dispatch_referral_change_whatsapp)",
        "recipients": "Referring Doctor (queued into Admin Approvals)",
        "description": (
            "Generates and queues a WhatsApp notification to the newly assigned referring "
            "doctor for Admin approval."
        ),
        "default_enabled": True,
    },
    {
        "flow_number": 7,
        "key": "whatsapp_approval_dispatch",
        "channel": "whatsapp",
        "name": "Flow 7: Admin Approval WhatsApp Dispatch",
        "trigger": "Admin approves & sends a queued referring-doctor WhatsApp message (approve_doctor_message)",
        "recipients": "Referring Doctor (live OpenWA delivery)",
        "description": (
            "Controls live OpenWA delivery when Admin clicks Approve & Send (single or bulk) "
            "in Approvals. When OFF, sending is blocked with a clear notice."
        ),
        "default_enabled": True,
    },
    # --- SCHEDULED EMAIL FLOWS ---
    {
        "flow_number": 8,
        "key": "email_tech_pending_1130pm",
        "channel": "email",
        "name": "Flow 8: Pending Technician Patients Alert (11:30 PM)",
        "trigger": "Daily at 11:30 PM (Asia/Karachi) if any scan patient is still Waiting at Technician Drive",
        "recipients": "All Active Admins",
        "description": (
            "Checks all branches at 11:30 PM and emails Admins a branch-wise list of any "
            "Screening / Full Study / Contrast patients still pending at the technician end."
        ),
        "default_enabled": True,
    },
    {
        "flow_number": 9,
        "key": "email_daily_closing_sheet_1am",
        "channel": "email",
        "name": "Flow 9: Automated Daily Closing Sheet (1:00 AM)",
        "trigger": "Daily at 1:00 AM (Asia/Karachi) for the current Lab Day (08:00–04:00)",
        "recipients": "All Active Admins",
        "description": (
            "Automatically emails the full Day Closing Sheet financial & clinical summary "
            "(income, expenses, drawer handover, MRI breakdown, transfers, appointments) for each branch to Admins at 1:00 AM."
        ),
        "default_enabled": True,
    },
]

FLOW_MAP = {f["key"]: f for f in NOTIFICATION_FLOWS}

_table_ready = False


def _ensure_table() -> None:
    """Idempotently create the notification_flow_settings table if missing."""
    global _table_ready
    if _table_ready:
        return
    try:
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS notification_flow_settings (
                        flow_key VARCHAR(100) PRIMARY KEY,
                        is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                        updated_by INTEGER NULL,
                        updated_by_name VARCHAR(120) NULL,
                        updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
            )
        _table_ready = True
    except Exception as exc:
        logger.warning("Failed to ensure notification_flow_settings table: %s", exc)
        raise


def is_flow_enabled(flow_key: str) -> bool:
    """
    Check if a notification flow is enabled.
    Uses an isolated engine connection so it never commits/rolls back the caller's db.session.
    Fail-open (returns True) on unexpected DB errors so clinical/booking routes never crash.
    """
    default_val = bool(FLOW_MAP.get(flow_key, {}).get("default_enabled", True))
    try:
        _ensure_table()
        with db.engine.connect() as conn:
            row = conn.execute(
                text("SELECT is_enabled FROM notification_flow_settings WHERE flow_key = :k"),
                {"k": flow_key},
            ).fetchone()
        if row is not None:
            return bool(row[0])
        return default_val
    except Exception as exc:
        logger.warning("is_flow_enabled(%s) fallback to %s due to error: %s", flow_key, default_val, exc)
        return default_val


def get_all_flows_status() -> dict:
    """Return all registered notification flows with current toggle state + env health."""
    db_rows = {}
    try:
        _ensure_table()
        with db.engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT flow_key, is_enabled, updated_by, updated_by_name, updated_at "
                    "FROM notification_flow_settings"
                )
            ).fetchall()
        for r in rows:
            db_rows[r[0]] = {
                "is_enabled": bool(r[1]),
                "updated_by": r[2],
                "updated_by_name": r[3],
                "updated_at": r[4],
            }
    except Exception as exc:
        logger.warning("Error reading notification_flow_settings: %s", exc)

    flows_out = []
    for flow in NOTIFICATION_FLOWS:
        key = flow["key"]
        saved = db_rows.get(key)
        is_enabled = saved["is_enabled"] if saved is not None else bool(flow.get("default_enabled", True))
        updated_at_str = None
        if saved and saved.get("updated_at"):
            try:
                updated_at_str = to_local(saved["updated_at"], "%d %b %Y, %I:%M %p")
            except Exception:
                updated_at_str = str(saved["updated_at"])

        flows_out.append({
            "flow_number": flow["flow_number"],
            "key": key,
            "channel": flow["channel"],
            "name": flow["name"],
            "trigger": flow["trigger"],
            "recipients": flow["recipients"],
            "description": flow["description"],
            "is_enabled": is_enabled,
            "updated_by": saved.get("updated_by") if saved else None,
            "updated_by_name": saved.get("updated_by_name") if saved else None,
            "updated_at": updated_at_str,
        })

    sender_email = (os.getenv("GMAIL_SENDER_EMAIL") or "").strip()
    sender_pw = (os.getenv("GMAIL_APP_PASSWORD") or "").strip()
    config = {
        "email_configured": bool(sender_email and sender_pw),
        "email_sender": sender_email,
        "whatsapp_env_enabled": (os.getenv("WHATSAPP_ENABLED") or "true").strip().lower() == "true",
        "whatsapp_url": (os.getenv("OPENWA_URL") or "https://wa.tmcdiagnostics.com").strip(),
    }

    return {"flows": flows_out, "config": config}


def set_flow_enabled(flow_key: str, enabled: bool, user_id=None, user_name=None) -> tuple[dict, int]:
    """Persist an ON/OFF toggle for a registered notification flow."""
    if flow_key not in FLOW_MAP:
        return {"error": f"Unknown flow key: {flow_key}"}, 404

    try:
        _ensure_table()
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO notification_flow_settings (flow_key, is_enabled, updated_by, updated_by_name, updated_at)
                    VALUES (:k, :enabled, :uid, :uname, NOW())
                    ON CONFLICT (flow_key) DO UPDATE SET
                        is_enabled = EXCLUDED.is_enabled,
                        updated_by = EXCLUDED.updated_by,
                        updated_by_name = EXCLUDED.updated_by_name,
                        updated_at = NOW()
                    """
                ),
                {
                    "k": flow_key,
                    "enabled": bool(enabled),
                    "uid": user_id,
                    "uname": (user_name or "").strip() or None,
                },
            )

        status_data = get_all_flows_status()
        updated_flow = next((f for f in status_data["flows"] if f["key"] == flow_key), None)
        state_label = "enabled" if enabled else "disabled"
        return {
            "message": f"{FLOW_MAP[flow_key]['name']} has been {state_label}.",
            "flow": updated_flow,
        }, 200
    except Exception as exc:
        logger.error("Error updating notification flow '%s': %s", flow_key, exc, exc_info=True)
        return {"error": f"Failed to update flow setting: {exc}"}, 500
