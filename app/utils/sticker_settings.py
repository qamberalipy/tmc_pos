"""Centralized admin settings for Patient Sticker and Day Closing Sticker sizes."""

import time
from sqlalchemy import text
from app.extensions import db

DEFAULT_STICKER_SIZE = "4x5"
_TABLE_READY = False
_CACHE_TTL_SECONDS = 30.0
_CACHE_DATA = None
_CACHE_EXPIRES_AT = 0.0

STICKER_SIZES = {
    "4x6": {
        "code": "4x6",
        "label": '4" H × 6" W',
        "width_in": 6.0,
        "height_in": 4.0,
    },
    "4x5": {
        "code": "4x5",
        "label": '4" H × 5" W',
        "width_in": 5.0,
        "height_in": 4.0,
    },
    "4x4": {
        "code": "4x4",
        "label": '4" H × 4" W',
        "width_in": 4.0,
        "height_in": 4.0,
    },
}


def _ensure_table():
    """Create the sticker_size_settings table and default row once per worker."""
    global _TABLE_READY
    if _TABLE_READY:
        return
    db.session.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS sticker_size_settings (
                id INTEGER PRIMARY KEY DEFAULT 1,
                patient_sticker_size VARCHAR(16) NOT NULL DEFAULT '4x5',
                day_closing_sticker_size VARCHAR(16) NOT NULL DEFAULT '4x5',
                updated_by INTEGER NULL,
                updated_at TIMESTAMPTZ NULL
            )
            """
        )
    )
    db.session.execute(
        text(
            """
            INSERT INTO sticker_size_settings (id, patient_sticker_size, day_closing_sticker_size)
            VALUES (1, :default_size, :default_size)
            ON CONFLICT (id) DO NOTHING
            """
        ),
        {"default_size": DEFAULT_STICKER_SIZE},
    )
    db.session.commit()
    _TABLE_READY = True


def _normalize_size(code):
    val = str(code or "").strip().lower()
    return val if val in STICKER_SIZES else DEFAULT_STICKER_SIZE


def get_sticker_size_settings(force_refresh=False):
    """Return current sticker size settings and resolved dimensions (with 30s TTL cache)."""
    global _CACHE_DATA, _CACHE_EXPIRES_AT
    now = time.monotonic()
    if not force_refresh and _CACHE_DATA is not None and now < _CACHE_EXPIRES_AT:
        return dict(_CACHE_DATA)

    try:
        _ensure_table()
        row = db.session.execute(
            text(
                """
                SELECT patient_sticker_size, day_closing_sticker_size, updated_by, updated_at
                FROM sticker_size_settings
                WHERE id = 1
                """
            )
        ).fetchone()
        patient_code = _normalize_size(row[0] if row else DEFAULT_STICKER_SIZE)
        day_closing_code = _normalize_size(row[1] if row else DEFAULT_STICKER_SIZE)
        updated_by = row[2] if row else None
        updated_at = row[3].isoformat() if (row and row[3]) else None
    except Exception:
        db.session.rollback()
        patient_code = DEFAULT_STICKER_SIZE
        day_closing_code = DEFAULT_STICKER_SIZE
        updated_by = None
        updated_at = None

    result = {
        "patient_sticker_size": patient_code,
        "day_closing_sticker_size": day_closing_code,
        "patient": STICKER_SIZES[patient_code],
        "day_closing": STICKER_SIZES[day_closing_code],
        "options": list(STICKER_SIZES.values()),
        "updated_by": updated_by,
        "updated_at": updated_at,
    }
    _CACHE_DATA = result
    _CACHE_EXPIRES_AT = now + _CACHE_TTL_SECONDS
    return dict(result)


def save_sticker_size_settings(patient_size, day_closing_size, user_id=None):
    """Validate and persist centralized sticker size settings, invalidating cache."""
    global _CACHE_DATA, _CACHE_EXPIRES_AT
    p_code = str(patient_size or "").strip().lower()
    d_code = str(day_closing_size or "").strip().lower()
    if p_code not in STICKER_SIZES:
        raise ValueError(f"Invalid patient sticker size: {patient_size}")
    if d_code not in STICKER_SIZES:
        raise ValueError(f"Invalid day closing sticker size: {day_closing_size}")

    _ensure_table()
    db.session.execute(
        text(
            """
            INSERT INTO sticker_size_settings (
                id, patient_sticker_size, day_closing_sticker_size, updated_by, updated_at
            )
            VALUES (1, :p_size, :d_size, :uid, NOW())
            ON CONFLICT (id) DO UPDATE SET
                patient_sticker_size = EXCLUDED.patient_sticker_size,
                day_closing_sticker_size = EXCLUDED.day_closing_sticker_size,
                updated_by = EXCLUDED.updated_by,
                updated_at = NOW()
            """
        ),
        {"p_size": p_code, "d_size": d_code, "uid": user_id},
    )
    db.session.commit()
    _CACHE_DATA = None
    _CACHE_EXPIRES_AT = 0.0
    return get_sticker_size_settings(force_refresh=True)
