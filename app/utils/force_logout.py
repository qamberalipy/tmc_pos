"""
app/utils/force_logout.py

PostgreSQL-backed Force Logout & 10-minute login lockout helper.
Works across all Gunicorn workers: immediately invalidates active sessions
on their next request, closes open shifts, and blocks re-login for 10 minutes.
"""
from datetime import datetime, timedelta, timezone
import time
from sqlalchemy import text
from app.extensions import db

_TABLE_READY = False
_CACHE_TTL_SECONDS = 5.0
# Maps int(user_id) -> (expires_monotonic, forced_at_dt_or_None, locked_until_dt_or_None)
_FORCE_LOGOUT_CACHE = {}


def _ensure_table():
    global _TABLE_READY
    if _TABLE_READY:
        return
    db.session.execute(text("""
        CREATE TABLE IF NOT EXISTS user_force_logouts (
            user_id INTEGER PRIMARY KEY REFERENCES "user"(id) ON DELETE CASCADE,
            forced_at TIMESTAMPTZ NOT NULL,
            locked_until TIMESTAMPTZ NOT NULL,
            forced_by INTEGER NULL,
            reason TEXT NULL
        )
    """))
    db.session.commit()
    _TABLE_READY = True


def _parse_utc(val):
    if not val:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _fmt_remaining(seconds):
    sec = max(1, int(seconds))
    mins, rem = divmod(sec, 60)
    if mins > 0:
        return f"{mins}m {rem:02d}s"
    return f"{rem}s"


def force_logout_user(target_user_id, admin_user_id=None, lock_minutes=10, reason=None):
    """Force-logout a user immediately, close open shifts, and lock login for `lock_minutes`."""
    _ensure_table()
    now_utc = datetime.now(timezone.utc)
    locked_until = now_utc + timedelta(minutes=lock_minutes)

    db.session.execute(text("""
        INSERT INTO user_force_logouts (user_id, forced_at, locked_until, forced_by, reason)
        VALUES (:uid, :forced_at, :locked_until, :forced_by, :reason)
        ON CONFLICT (user_id) DO UPDATE SET
            forced_at = EXCLUDED.forced_at,
            locked_until = EXCLUDED.locked_until,
            forced_by = EXCLUDED.forced_by,
            reason = EXCLUDED.reason
    """), {
        "uid": int(target_user_id),
        "forced_at": now_utc,
        "locked_until": locked_until,
        "forced_by": int(admin_user_id) if admin_user_id else None,
        "reason": (reason or "").strip() or "Force logged out by Admin",
    })

    from app.models.shift import ShiftSession
    open_shifts = ShiftSession.query.filter_by(user_id=int(target_user_id), status="Open").all()
    closed_count = 0
    for sh in open_shifts:
        sh.status = "Closed"
        sh.end_time = now_utc
        db.session.add(sh)
        closed_count += 1

    db.session.commit()
    _FORCE_LOGOUT_CACHE[int(target_user_id)] = (
        time.monotonic() + _CACHE_TTL_SECONDS,
        now_utc,
        locked_until,
    )
    return {
        "user_id": int(target_user_id),
        "forced_at": now_utc.isoformat(),
        "locked_until": locked_until.isoformat(),
        "lock_minutes": int(lock_minutes),
        "closed_shifts": closed_count,
    }


def is_session_invalidated(user_id, login_at_iso):
    """Return (True, message) if the user's current session was invalidated by Admin force-logout."""
    if not user_id:
        return False, ""
    try:
        uid = int(user_id)
        now_mono = time.monotonic()
        cached = _FORCE_LOGOUT_CACHE.get(uid)
        if cached and now_mono < cached[0]:
            forced_at, locked_until = cached[1], cached[2]
        else:
            _ensure_table()
            row = db.session.execute(text("""
                SELECT forced_at, locked_until
                FROM user_force_logouts
                WHERE user_id = :uid
            """), {"uid": uid}).mappings().first()
            forced_at = _parse_utc(row["forced_at"]) if row else None
            locked_until = _parse_utc(row["locked_until"]) if row else None
            _FORCE_LOGOUT_CACHE[uid] = (now_mono + _CACHE_TTL_SECONDS, forced_at, locked_until)
            if len(_FORCE_LOGOUT_CACHE) > 500:
                _FORCE_LOGOUT_CACHE.clear()

        if forced_at is None and locked_until is None:
            return False, ""

        now_utc = datetime.now(timezone.utc)
        if locked_until and now_utc < locked_until:
            rem = _fmt_remaining((locked_until - now_utc).total_seconds())
            return True, f"You have been force-logged out by an Administrator. You can log in again in {rem}."

        login_dt = _parse_utc(login_at_iso)
        if forced_at and (login_dt is None or login_dt < forced_at):
            return True, "Your session was terminated by an Administrator. Please sign in again."

        return False, ""
    except Exception:
        return False, ""


def get_login_lockout_remaining(user_id):
    """Return remaining lockout seconds (> 0) if user is currently blocked from logging in, else 0."""
    if not user_id:
        return 0
    try:
        _ensure_table()
        row = db.session.execute(text("""
            SELECT locked_until
            FROM user_force_logouts
            WHERE user_id = :uid
        """), {"uid": int(user_id)}).mappings().first()
        if not row or not row["locked_until"]:
            return 0
        now_utc = datetime.now(timezone.utc)
        locked_until = _parse_utc(row["locked_until"])
        if locked_until and now_utc < locked_until:
            return max(1, int((locked_until - now_utc).total_seconds()))
        return 0
    except Exception:
        return 0
