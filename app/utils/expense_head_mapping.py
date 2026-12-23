"""Configurable Admin mapping of portal system roles to Expense_head IDs.

Roles supported:
  - referred_share : Referral Share / Commission payouts
  - refund         : Patient Refund expenses
  - salary_advance : Employee Salary Advance (linked to Salaries Disbursal)
  - overtime       : Employee Overtime payouts
"""

import threading
import time
from sqlalchemy import or_, text
from app.extensions import db

SYSTEM_HEAD_ROLES = {
    "referred_share": {
        "key": "referred_share",
        "label": "Referred Share / Commission",
        "badge_class": "bg-primary-subtle text-primary border border-primary-subtle",
        "default_name": "Referred Share",
        "patterns": ("%referred share%", "%referral share%", "%commission%"),
    },
    "refund": {
        "key": "refund",
        "label": "Patient Refund",
        "badge_class": "bg-danger-subtle text-danger border border-danger-subtle",
        "default_name": "Refund",
        "patterns": ("%refund%",),
    },
    "salary_advance": {
        "key": "salary_advance",
        "label": "Employee Salary Advance",
        "badge_class": "bg-warning-subtle text-dark border border-warning-subtle",
        "default_name": "Salary Advance",
        "patterns": ("%salary advance%", "%advance%"),
    },
    "overtime": {
        "key": "overtime",
        "label": "Employee Overtime",
        "badge_class": "bg-info-subtle text-dark border border-info-subtle",
        "default_name": "Employee Overtime",
        "patterns": ("%overtime%",),
    },
}

_TABLE_READY = False
_CACHE_TTL_SECONDS = 30.0
_CACHE_LOCK = threading.Lock()
_MAP_CACHE = {}  # branch_key (int) -> (expires_monotonic, dict[role_key -> int])


def _ensure_table():
    global _TABLE_READY
    if _TABLE_READY:
        return
    with _CACHE_LOCK:
        if _TABLE_READY:
            return
        with db.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS system_expense_head_mappings (
                        branch_id INTEGER NOT NULL DEFAULT 0,
                        role_key VARCHAR(40) NOT NULL,
                        expense_head_id INTEGER NOT NULL REFERENCES expense_head(id) ON DELETE CASCADE,
                        updated_by INTEGER NULL,
                        updated_at TIMESTAMPTZ NULL,
                        PRIMARY KEY (branch_id, role_key)
                    )
                    """
                )
            )
        _TABLE_READY = True


def _invalidate_cache(branch_id=None):
    with _CACHE_LOCK:
        if branch_id is None:
            _MAP_CACHE.clear()
        else:
            _MAP_CACHE.pop(int(branch_id), None)
            _MAP_CACHE.pop(0, None)


def _load_branch_mappings_raw(branch_id):
    b_key = int(branch_id) if branch_id else 0
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _MAP_CACHE.get(b_key)
        if cached and now < cached[0]:
            return dict(cached[1])

    result = {}
    try:
        _ensure_table()
        with db.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT branch_id, role_key, expense_head_id
                    FROM system_expense_head_mappings
                    WHERE branch_id IN (:bid, 0)
                    """
                ),
                {"bid": b_key},
            ).fetchall()
        # Apply global (0) first, then branch-specific overrides
        global_map = {}
        branch_map = {}
        for r_bid, r_key, r_hid in rows:
            if r_key in SYSTEM_HEAD_ROLES and r_hid:
                if int(r_bid) == 0:
                    global_map[r_key] = int(r_hid)
                else:
                    branch_map[r_key] = int(r_hid)
        result = {**global_map, **branch_map}
    except Exception:
        result = {}

    with _CACHE_LOCK:
        _MAP_CACHE[b_key] = (now + _CACHE_TTL_SECONDS, result)
    return dict(result)


def get_mapped_head_ids_for_role(role_key, branch_ids=None):
    """Return all explicitly mapped Expense_head IDs for role_key across global + branch_ids."""
    if role_key not in SYSTEM_HEAD_ROLES:
        return set()
    try:
        _ensure_table()
        with db.engine.connect() as conn:
            if branch_ids:
                clean_bids = sorted({int(b) for b in branch_ids if b is not None} | {0})
                placeholders = ", ".join(f":b{i}" for i in range(len(clean_bids)))
                params = {f"b{i}": val for i, val in enumerate(clean_bids)}
                params["rk"] = role_key
                rows = conn.execute(
                    text(
                        f"""
                        SELECT DISTINCT expense_head_id
                        FROM system_expense_head_mappings
                        WHERE role_key = :rk AND branch_id IN ({placeholders})
                        """
                    ),
                    params,
                ).fetchall()
            else:
                rows = conn.execute(
                    text(
                        """
                        SELECT DISTINCT expense_head_id
                        FROM system_expense_head_mappings
                        WHERE role_key = :rk
                        """
                    ),
                    {"rk": role_key},
                ).fetchall()
        return {int(r[0]) for r in rows if r and r[0] is not None}
    except Exception:
        return set()


def _fallback_head_by_name(role_key, branch_id=None):
    from app.models.expense_head import Expense_head

    meta = SYSTEM_HEAD_ROLES.get(role_key)
    if not meta:
        return None
    patterns = meta["patterns"]
    cond = or_(*[Expense_head.name.ilike(p) for p in patterns])

    q = Expense_head.query.filter(cond)
    if role_key == "salary_advance":
        q = q.filter(~Expense_head.name.ilike("%overtime%"))

    head = None
    if branch_id:
        head = q.filter(Expense_head.branch_id == int(branch_id)).order_by(Expense_head.id.asc()).first()
    if not head:
        head = q.order_by(Expense_head.id.asc()).first()
    return head


def resolve_system_expense_head_id(role_key, branch_id=None, create_if_missing=False):
    """Return the configured Expense_head.id for role_key (Admin mapping -> name fallback -> optional create)."""
    from app.models.expense_head import Expense_head

    if role_key not in SYSTEM_HEAD_ROLES:
        return None

    mapped = _load_branch_mappings_raw(branch_id)
    mapped_id = mapped.get(role_key)
    if mapped_id:
        head = db.session.get(Expense_head, int(mapped_id))
        if head:
            return head.id

    head = _fallback_head_by_name(role_key, branch_id=branch_id)
    if head:
        return head.id

    if create_if_missing:
        meta = SYSTEM_HEAD_ROLES[role_key]
        head = Expense_head(
            name=meta["default_name"],
            branch_id=int(branch_id) if branch_id else None,
            is_active=True,
        )
        db.session.add(head)
        db.session.flush()
        return head.id
    return None


def is_expense_head_for_role(expense_head_id, role_key, branch_id=None):
    """True if expense_head_id is mapped to role_key (or matches its name fallback)."""
    from app.models.expense_head import Expense_head

    if not expense_head_id or role_key not in SYSTEM_HEAD_ROLES:
        return False
    hid = int(expense_head_id)

    mapped = _load_branch_mappings_raw(branch_id)
    if mapped.get(role_key) == hid:
        return True
    # If explicitly mapped to a DIFFERENT role in this branch, don't cross-match
    for other_k, other_id in mapped.items():
        if other_k != role_key and other_id == hid:
            return False

    head = db.session.get(Expense_head, hid)
    if not head:
        return False
    hn = (head.name or "").strip().lower()
    if role_key == "salary_advance":
        return ("advance" in hn) and ("overtime" not in hn)
    if role_key == "overtime":
        return "overtime" in hn
    if role_key == "refund":
        return "refund" in hn
    if role_key == "referred_share":
        return any(k in hn for k in ("referred share", "referral share", "commission"))
    return False


def get_all_system_head_mappings(branch_id=None):
    """Return explicit & resolved mappings for Admin UI."""
    b_key = int(branch_id) if branch_id else 0
    explicit = _load_branch_mappings_raw(b_key)
    resolved = {}
    for r_key in SYSTEM_HEAD_ROLES:
        resolved[r_key] = resolve_system_expense_head_id(r_key, branch_id=branch_id, create_if_missing=False)
    return {
        "branch_id": b_key,
        "explicit": explicit,
        "resolved": resolved,
        "roles": list(SYSTEM_HEAD_ROLES.values()),
    }


def save_system_head_mappings(branch_id, mappings_dict, user_id=None):
    """Persist Admin-selected Expense_head IDs per system role for a branch (or 0 for global)."""
    from app.models.expense_head import Expense_head

    b_key = int(branch_id) if branch_id else 0
    _ensure_table()

    for r_key in SYSTEM_HEAD_ROLES:
        if r_key not in mappings_dict:
            continue
        raw_val = mappings_dict.get(r_key)
        if raw_val in (None, "", 0, "0"):
            db.session.execute(
                text(
                    """
                    DELETE FROM system_expense_head_mappings
                    WHERE branch_id = :bid AND role_key = :rk
                    """
                ),
                {"bid": b_key, "rk": r_key},
            )
            continue

        try:
            hid = int(raw_val)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid expense_head_id for {r_key}: {raw_val}")

        head = db.session.get(Expense_head, hid)
        if not head:
            raise ValueError(f"Expense head #{hid} does not exist.")

        db.session.execute(
            text(
                """
                INSERT INTO system_expense_head_mappings (branch_id, role_key, expense_head_id, updated_by, updated_at)
                VALUES (:bid, :rk, :hid, :uid, NOW())
                ON CONFLICT (branch_id, role_key) DO UPDATE SET
                    expense_head_id = EXCLUDED.expense_head_id,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = NOW()
                """
            ),
            {"bid": b_key, "rk": r_key, "hid": hid, "uid": user_id},
        )

    db.session.commit()
    _invalidate_cache(b_key)
    return get_all_system_head_mappings(branch_id=branch_id)
