import calendar
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy.orm import aliased

from app.extensions import db
from app.helper import get_lab_date_bounds
from app.utils.timezone import to_local
from app.models.branch import Branch
from app.models.user import User
from app.models.expenses import Expenses, PaymentTransaction
from app.models.expense_head import Expense_head
from app.models.financials import DailyBranchReconciliation, AdminFinancialEntry


LOCAL_TZ = ZoneInfo("Asia/Karachi")


def _utc_to_lab_date(dt_utc):
    """Maps a UTC datetime to its TMC lab-day date (08:00 local -> 04:00+1 local)."""
    if not dt_utc:
        return None
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    loc = dt_utc.astimezone(LOCAL_TZ)
    if loc.hour < 4:
        return (loc - timedelta(days=1)).date()
    return loc.date()


def _short_branch(name, fallback="Branch"):
    if not name:
        return fallback
    return name.replace(" Branch", "").strip()


def _parse_month(month_str):
    """Parses 'YYYY-MM' into (year, month, first_date, last_date, month_str)."""
    if month_str and len(month_str.strip()) == 7:
        try:
            parts = month_str.strip().split("-")
            y, m = int(parts[0]), int(parts[1])
            if 2000 <= y <= 2100 and 1 <= m <= 12:
                last_dom = calendar.monthrange(y, m)[1]
                return y, m, date(y, m, 1), date(y, m, last_dom), f"{y:04d}-{m:02d}"
        except Exception:
            pass
    # Default: current local lab date's month
    now_loc = datetime.now(LOCAL_TZ)
    lab_today = (now_loc - timedelta(days=1)).date() if now_loc.hour < 8 else now_loc.date()
    y, m = lab_today.year, lab_today.month
    last_dom = calendar.monthrange(y, m)[1]
    return y, m, date(y, m, 1), date(y, m, last_dom), f"{y:04d}-{m:02d}"


def _parse_date_range(from_date_str=None, to_date_str=None, month_str=None):
    """
    Parses optional YYYY-MM-DD from/to dates, falling back to _parse_month(month_str).
    Returns (first_day, last_day, norm_month, period_label, is_custom_range).
    """
    def _parse_ymd(val):
        if not val or not str(val).strip():
            return None
        s = str(val).strip()
        for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(s, fmt).date()
            except ValueError:
                continue
        return None

    d_from = _parse_ymd(from_date_str)
    d_to = _parse_ymd(to_date_str)
    if d_from or d_to:
        if d_from and d_to:
            if d_from > d_to:
                d_from, d_to = d_to, d_from
        elif d_from:
            d_to = d_from
        else:
            d_from = d_to
        if d_from == d_to:
            p_lbl = d_from.strftime("%d-%b-%Y")
        else:
            p_lbl = f"{d_from.strftime('%d-%b-%Y')} to {d_to.strftime('%d-%b-%Y')}"
        return d_from, d_to, d_from.strftime("%Y-%m"), p_lbl, True

    _, _, first_day, last_day, norm_month = _parse_month(month_str)
    return first_day, last_day, norm_month, first_day.strftime("%B %Y"), False


def get_monthly_financials_overview(month_str=None, branch_id=None):
    """
    Aggregates an entire month's daily branch cash-drawer figures, envelope
    reconciliations, Admin head-office ledger entries, consolidated P&L statement,
    and chart analytics in just 4 lean SQL queries (zero N+1).
    """
    try:
        y, m, first_day, last_day, norm_month = _parse_month(month_str)
        first_str = first_day.strftime("%Y-%m-%d")
        last_str = last_day.strftime("%Y-%m-%d")
        month_label = first_day.strftime("%B %Y")

        filter_bid = None
        if branch_id and str(branch_id).strip().isdigit():
            filter_bid = int(branch_id)

        start_utc, end_utc = get_lab_date_bounds(first_str, last_str, filter_bid or 1)

        # Load all active branches dynamically (automatically adapts when Garden/Civil/etc. exist)
        all_branches = Branch.query.order_by(Branch.id.asc()).all()
        branch_map = {b.id: b.branch_name for b in all_branches}
        branch_short_map = {b.id: _short_branch(b.branch_name, f"Branch #{b.id}") for b in all_branches}
        branches_payload = [
            {
                "id": b.id,
                "name": b.branch_name,
                "short_name": _short_branch(b.branch_name, f"Branch #{b.id}"),
                "is_active": bool(b.is_active),
            }
            for b in all_branches
            if b.is_active
        ]

        # Buckets keyed by (date_str, branch_id)
        buckets = {}

        def _get_bucket(d_obj, b_id):
            key = (d_obj.strftime("%Y-%m-%d"), int(b_id))
            if key not in buckets:
                buckets[key] = {
                    "lab_date": key[0],
                    "date_obj": d_obj,
                    "branch_id": int(b_id),
                    "cash_revenue": 0.0,
                    "initial_cash_revenue": 0.0,
                    "due_clearance_cash": 0.0,
                    "held_amount": 0.0,
                    "non_cash_revenue": 0.0,
                    "card_revenue": 0.0,
                    "online_revenue": 0.0,
                    "cash_expenses": 0.0,
                    "non_cash_expenses": 0.0,
                }
            return buckets[key]

        # -----------------------------------------------------------------
        # QUERY 1: PaymentTransaction IN (Cash, Online/Card, Held Transfer Cash)
        # -----------------------------------------------------------------
        pt_q = db.session.query(
            PaymentTransaction.branch_id,
            PaymentTransaction.transaction_type,
            PaymentTransaction.payment_type,
            PaymentTransaction.amount,
            PaymentTransaction.payment_date,
        ).filter(
            PaymentTransaction.direction == "IN",
            PaymentTransaction.payment_date >= start_utc,
            PaymentTransaction.payment_date <= end_utc,
        )
        if filter_bid:
            pt_q = pt_q.filter(PaymentTransaction.branch_id == filter_bid)

        online_txn_count = 0
        card_txn_count = 0
        other_non_cash_txn_count = 0

        for b_id, txn_type, p_type, amt, p_dt in pt_q.all():
            if not b_id:
                continue
            ld = _utc_to_lab_date(p_dt)
            if not ld or ld < first_day or ld > last_day:
                continue
            val = float(amt or 0)
            if val == 0:
                continue
            bkt = _get_bucket(ld, b_id)
            t_norm = (txn_type or "Initial").strip()
            p_norm = (p_type or "Cash").strip().lower()

            if t_norm == "TransferOut_Held":
                bkt["held_amount"] += val

            if p_norm == "cash":
                bkt["cash_revenue"] += val
                if t_norm == "DueClearance":
                    bkt["due_clearance_cash"] += val
                elif t_norm != "TransferOut_Held":
                    bkt["initial_cash_revenue"] += val
            else:
                bkt["non_cash_revenue"] += val
                if p_norm == "card":
                    bkt["card_revenue"] += val
                    card_txn_count += 1
                elif p_norm == "online":
                    bkt["online_revenue"] += val
                    online_txn_count += 1
                else:
                    other_non_cash_txn_count += 1

        # -----------------------------------------------------------------
        # QUERY 2: Branch Expenses (Cash vs Non-Cash + Head & Category Split)
        # -----------------------------------------------------------------
        exp_q = (
            db.session.query(
                Expenses.branch_id,
                Expenses.amount,
                Expenses.payment_method,
                Expenses.created_at,
                Expense_head.name.label("head_name"),
            )
            .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
            .filter(
                Expenses.is_deleted == False,
                Expenses.created_at >= start_utc,
                Expenses.created_at <= end_utc,
            )
        )
        if filter_bid:
            exp_q = exp_q.filter(Expenses.branch_id == filter_bid)

        branch_exp_heads = {}
        branch_refunds_total = 0.0
        branch_refunds_count = 0
        branch_commissions_total = 0.0
        branch_commissions_count = 0
        branch_other_exp_heads = {}
        branch_other_exp_total = 0.0

        for b_id, amt, pm, c_dt, head_name in exp_q.all():
            if not b_id:
                continue
            ld = _utc_to_lab_date(c_dt)
            if not ld or ld < first_day or ld > last_day:
                continue
            val = float(amt or 0)
            if val == 0:
                continue
            bkt = _get_bucket(ld, b_id)
            pm_norm = (pm or "Cash").strip().lower()
            if pm_norm == "cash":
                bkt["cash_expenses"] += val
            else:
                bkt["non_cash_expenses"] += val

            h_label = (head_name or "General Expense").strip()
            h_low = h_label.lower()
            branch_exp_heads[h_label] = branch_exp_heads.get(h_label, 0.0) + val
            if "refund" in h_low:
                branch_refunds_total += val
                branch_refunds_count += 1
            elif "commission" in h_low or "referral" in h_low or "share" in h_low:
                branch_commissions_total += val
                branch_commissions_count += 1
            else:
                branch_other_exp_total += val
                branch_other_exp_heads[h_label] = branch_other_exp_heads.get(h_label, 0.0) + val

        # -----------------------------------------------------------------
        # QUERY 2b: Monthly Billing & Patient Discounts Memo (Informational)
        # -----------------------------------------------------------------
        from app.models.test_booking import TestBooking
        from sqlalchemy import func, or_
        bk_memo_q = db.session.query(
            func.count(TestBooking.id),
            func.coalesce(func.sum(TestBooking.total_amount), 0),
            func.coalesce(func.sum(TestBooking.discount_value), 0),
            func.coalesce(func.sum(TestBooking.due_amount), 0),
        ).filter(
            TestBooking.create_at >= start_utc,
            TestBooking.create_at <= end_utc,
            or_(TestBooking.is_transferred_in == False, TestBooking.is_transferred_in == None),
        )
        if filter_bid:
            bk_memo_q = bk_memo_q.filter(TestBooking.branch_id == filter_bid)
        bk_cnt, bk_gross_billed, bk_discounts, bk_open_dues = bk_memo_q.first() or (0, 0, 0, 0)

        # -----------------------------------------------------------------
        # QUERY 3: DailyBranchReconciliation (Adjustments & Envelope Checks)
        # -----------------------------------------------------------------
        EnvU = aliased(User)
        UpdU = aliased(User)
        rec_q = (
            db.session.query(
                DailyBranchReconciliation,
                EnvU.name.label("env_by_name"),
                UpdU.name.label("upd_by_name"),
            )
            .outerjoin(EnvU, EnvU.id == DailyBranchReconciliation.envelope_received_by)
            .outerjoin(UpdU, UpdU.id == DailyBranchReconciliation.updated_by)
            .filter(
                DailyBranchReconciliation.lab_date >= first_day,
                DailyBranchReconciliation.lab_date <= last_day,
            )
        )
        if filter_bid:
            rec_q = rec_q.filter(DailyBranchReconciliation.branch_id == filter_bid)

        recon_map = {}
        for rec, env_nm, upd_nm in rec_q.all():
            key = (rec.lab_date.strftime("%Y-%m-%d"), int(rec.branch_id))
            recon_map[key] = (rec, env_nm, upd_nm)
            # Include row if a manual adjustment or envelope check was already saved on that date
            if key not in buckets and (rec.adjustment_amount or rec.envelope_received or rec.adjustment_note):
                _get_bucket(rec.lab_date, rec.branch_id)

        # -----------------------------------------------------------------
        # Build Tab 1 Daily Rows + Totals + Per-Branch Breakdown
        # -----------------------------------------------------------------
        sorted_keys = sorted(buckets.keys(), key=lambda k: (k[0], -k[1]), reverse=True)

        daily_rows = []
        tot_cash_rev = 0.0
        tot_initial_cash_rev = 0.0
        tot_due_clear_cash = 0.0
        tot_held_amount = 0.0
        tot_non_cash_rev = 0.0
        tot_card_rev = 0.0
        tot_online_rev = 0.0
        tot_cash_exp = 0.0
        tot_non_cash_exp = 0.0
        tot_sys_net_cash = 0.0
        tot_adj = 0.0
        tot_overages = 0.0
        tot_shortages = 0.0
        tot_actual_net_cash = 0.0
        env_rcvd_cnt = 0
        env_pend_cnt = 0
        env_rcvd_cash = 0.0
        env_pend_cash = 0.0

        day_trend_map = {}
        branch_perf_map = {}

        for key in sorted_keys:
            bkt = buckets[key]
            b_id = bkt["branch_id"]
            d_obj = bkt["date_obj"]

            c_rev = round(bkt["cash_revenue"], 2)
            init_c_rev = round(bkt["initial_cash_revenue"], 2)
            due_c_rev = round(bkt["due_clearance_cash"], 2)
            held_amt = round(bkt["held_amount"], 2)
            nc_rev = round(bkt["non_cash_revenue"], 2)
            card_r = round(bkt["card_revenue"], 2)
            online_r = round(bkt["online_revenue"], 2)
            t_rev = round(c_rev + nc_rev, 2)
            c_exp = round(bkt["cash_expenses"], 2)
            nc_exp = round(bkt["non_cash_expenses"], 2)
            t_exp = round(c_exp + nc_exp, 2)

            # Skip completely zero rows unless a reconciliation exists
            rec_tuple = recon_map.get(key)
            if t_rev == 0 and t_exp == 0 and held_amt == 0 and not rec_tuple:
                continue

            sys_net_cash = round(c_rev - c_exp, 2)
            sys_net_all = round(t_rev - t_exp, 2)

            adj = 0.0
            adj_note = ""
            env_rcvd = False
            env_at = None
            env_by = None
            upd_by = None
            upd_at = None
            if rec_tuple:
                rec, env_nm, upd_nm = rec_tuple
                adj = round(float(rec.adjustment_amount or 0.0), 2)
                adj_note = (rec.adjustment_note or "").strip()
                env_rcvd = bool(rec.envelope_received)
                env_at = to_local(rec.envelope_received_at, "%d-%m-%Y %I:%M:%S %p") if rec.envelope_received_at else None
                env_by = env_nm
                upd_by = upd_nm
                upd_at = to_local(rec.updated_at, "%d-%m-%Y %I:%M:%S %p") if rec.updated_at else None

            actual_net_cash = round(sys_net_cash + adj, 2)

            tot_cash_rev += c_rev
            tot_initial_cash_rev += init_c_rev
            tot_due_clear_cash += due_c_rev
            tot_held_amount += held_amt
            tot_non_cash_rev += nc_rev
            tot_card_rev += card_r
            tot_online_rev += online_r
            tot_cash_exp += c_exp
            tot_non_cash_exp += nc_exp
            tot_sys_net_cash += sys_net_cash
            tot_adj += adj
            if adj > 0:
                tot_overages += adj
            elif adj < 0:
                tot_shortages += adj
            tot_actual_net_cash += actual_net_cash

            if env_rcvd:
                env_rcvd_cnt += 1
                env_rcvd_cash += actual_net_cash
            else:
                env_pend_cnt += 1
                env_pend_cash += actual_net_cash

            daily_rows.append({
                "lab_date": bkt["lab_date"],
                "date_label": d_obj.strftime("%d-%b-%Y"),
                "day_name": d_obj.strftime("%a"),
                "branch_id": b_id,
                "branch_name": branch_map.get(b_id, f"Branch #{b_id}"),
                "branch_short": branch_short_map.get(b_id, f"Branch #{b_id}"),
                "cash_revenue": c_rev,
                "non_cash_revenue": nc_rev,
                "online_revenue": online_r,
                "card_revenue": card_r,
                "held_amount": held_amt,
                "total_revenue": t_rev,
                "cash_expenses": c_exp,
                "non_cash_expenses": nc_exp,
                "total_expenses": t_exp,
                "system_net_cash": sys_net_cash,
                "system_net_all": sys_net_all,
                "adjustment_amount": adj,
                "actual_net_cash": actual_net_cash,
                "adjustment_note": adj_note,
                "envelope_received": env_rcvd,
                "envelope_received_at": env_at,
                "envelope_received_by": env_by,
                "updated_by": upd_by,
                "updated_at": upd_at,
            })

            # Analytics: daily trend bucket
            dt_ent = day_trend_map.setdefault(bkt["lab_date"], {
                "date": bkt["lab_date"],
                "label": d_obj.strftime("%d %b"),
                "day_num": d_obj.day,
                "revenue": 0.0,
                "cash_revenue": 0.0,
                "online_revenue": 0.0,
                "expenses": 0.0,
                "net": 0.0,
            })
            dt_ent["revenue"] += t_rev
            dt_ent["cash_revenue"] += c_rev
            dt_ent["online_revenue"] += nc_rev
            dt_ent["expenses"] += t_exp
            dt_ent["net"] += (sys_net_all + adj)

            # Analytics: per-branch breakdown bucket
            bp = branch_perf_map.setdefault(b_id, {
                "branch_id": b_id,
                "branch_name": branch_short_map.get(b_id, f"Branch #{b_id}"),
                "cash_revenue": 0.0,
                "non_cash_revenue": 0.0,
                "held_amount": 0.0,
                "total_revenue": 0.0,
                "cash_expenses": 0.0,
                "non_cash_expenses": 0.0,
                "total_expenses": 0.0,
                "adjustments": 0.0,
                "actual_net_cash": 0.0,
                "net_profit": 0.0,
                "envelopes_received": 0,
                "envelopes_total": 0,
            })
            bp["cash_revenue"] += c_rev
            bp["non_cash_revenue"] += nc_rev
            bp["held_amount"] += held_amt
            bp["total_revenue"] += t_rev
            bp["cash_expenses"] += c_exp
            bp["non_cash_expenses"] += nc_exp
            bp["total_expenses"] += t_exp
            bp["adjustments"] += adj
            bp["actual_net_cash"] += actual_net_cash
            bp["net_profit"] += (sys_net_all + adj)
            bp["envelopes_total"] += 1
            if env_rcvd:
                bp["envelopes_received"] += 1

        # -----------------------------------------------------------------
        # QUERY 4: Admin Head-Office Financial Entries (Expenses & Cash-Ins)
        # -----------------------------------------------------------------
        AdmU = aliased(User)
        adm_q = (
            db.session.query(
                AdminFinancialEntry,
                AdmU.name.label("created_by_name"),
            )
            .outerjoin(AdmU, AdmU.id == AdminFinancialEntry.created_by)
            .filter(
                AdminFinancialEntry.is_deleted == False,
                AdminFinancialEntry.entry_date >= first_day,
                AdminFinancialEntry.entry_date <= last_day,
            )
        )
        if filter_bid:
            adm_q = adm_q.filter(AdminFinancialEntry.branch_id == filter_bid)

        adm_rows = adm_q.order_by(AdminFinancialEntry.entry_date.desc(), AdminFinancialEntry.id.desc()).all()

        admin_entries = []
        admin_exp_total = 0.0
        admin_exp_count = 0
        admin_cash_in_total = 0.0
        admin_cash_in_count = 0
        admin_exp_by_cat = {}
        admin_cash_in_by_cat = {}

        for entry, c_by_nm in adm_rows:
            amt = round(float(entry.amount or 0), 2)
            etype = (entry.entry_type or "EXPENSE").upper()
            cat = (entry.category or "General").strip()

            if etype == "CASH_IN":
                admin_cash_in_total += amt
                admin_cash_in_count += 1
                admin_cash_in_by_cat[cat] = admin_cash_in_by_cat.get(cat, 0.0) + amt
            else:
                admin_exp_total += amt
                admin_exp_count += 1
                admin_exp_by_cat[cat] = admin_exp_by_cat.get(cat, 0.0) + amt

            admin_entries.append({
                "id": entry.id,
                "entry_date": entry.entry_date.strftime("%Y-%m-%d"),
                "date_label": entry.entry_date.strftime("%d-%b-%Y"),
                "entry_type": etype,
                "category": cat,
                "branch_id": entry.branch_id,
                "branch_name": branch_short_map.get(entry.branch_id, "Head Office") if entry.branch_id else "Head Office (All)",
                "payment_method": entry.payment_method or "Cash",
                "amount": amt,
                "description": entry.description or "",
                "created_by": c_by_nm or "Admin",
                "created_at": to_local(entry.created_at, "%d-%m-%Y %I:%M:%S %p") if entry.created_at else "-",
            })

            # Include Admin entry in daily trend chart too
            d_str = entry.entry_date.strftime("%Y-%m-%d")
            dt_ent = day_trend_map.setdefault(d_str, {
                "date": d_str,
                "label": entry.entry_date.strftime("%d %b"),
                "day_num": entry.entry_date.day,
                "revenue": 0.0,
                "cash_revenue": 0.0,
                "online_revenue": 0.0,
                "expenses": 0.0,
                "net": 0.0,
            })
            if etype == "CASH_IN":
                dt_ent["revenue"] += amt
                dt_ent["net"] += amt
            else:
                dt_ent["expenses"] += amt
                dt_ent["net"] -= amt

        # -----------------------------------------------------------------
        # Consolidate Auditor-Grade Monthly P&L & Executive Analytics
        # -----------------------------------------------------------------
        branch_total_rev = round(tot_cash_rev + tot_non_cash_rev, 2)
        branch_total_exp = round(tot_cash_exp + tot_non_cash_exp, 2)
        net_patient_revenue = round(branch_total_rev - branch_refunds_total, 2)
        total_net_revenue = round(net_patient_revenue + tot_adj + admin_cash_in_total, 2)
        branch_op_expenses = round(branch_commissions_total + branch_other_exp_total, 2)
        total_operating_expenses = round(branch_op_expenses + admin_exp_total, 2)

        branch_operating_profit = round((branch_total_rev + tot_adj) - branch_total_exp, 2)
        gross_inflows = round(branch_total_rev + tot_adj + admin_cash_in_total, 2)
        total_expenditure = round(branch_total_exp + admin_exp_total, 2)
        net_profit = round(gross_inflows - total_expenditure, 2)
        profit_margin_pct = round((net_profit / gross_inflows) * 100.0, 1) if gross_inflows > 0 else 0.0
        operating_margin_pct = round((branch_operating_profit / branch_total_rev) * 100.0, 1) if branch_total_rev > 0 else 0.0
        expense_ratio_pct = round((total_expenditure / gross_inflows) * 100.0, 1) if gross_inflows > 0 else 0.0

        branch_heads_sorted = [
            {"name": k, "amount": round(v, 2)}
            for k, v in sorted(branch_exp_heads.items(), key=lambda kv: kv[1], reverse=True)
        ]
        branch_other_heads_sorted = [
            {"name": k, "amount": round(v, 2)}
            for k, v in sorted(branch_other_exp_heads.items(), key=lambda kv: kv[1], reverse=True)
        ]
        admin_cats_sorted = [
            {"category": k, "amount": round(v, 2)}
            for k, v in sorted(admin_exp_by_cat.items(), key=lambda kv: kv[1], reverse=True)
        ]
        admin_cash_in_cats_sorted = [
            {"category": k, "amount": round(v, 2)}
            for k, v in sorted(admin_cash_in_by_cat.items(), key=lambda kv: kv[1], reverse=True)
        ]

        # Merged top expense categories for Analytics doughnut/bar
        merged_exp_cats = {}
        for item in branch_heads_sorted:
            key_lbl = f"Branch: {item['name']}"
            merged_exp_cats[key_lbl] = merged_exp_cats.get(key_lbl, 0.0) + item["amount"]
        for item in admin_cats_sorted:
            key_lbl = f"HQ: {item['category']}"
            merged_exp_cats[key_lbl] = merged_exp_cats.get(key_lbl, 0.0) + item["amount"]

        total_exp_for_pct = sum(merged_exp_cats.values()) or 0.0
        top_exp_categories = [
            {
                "label": k,
                "amount": round(v, 2),
                "pct": round((v / total_exp_for_pct) * 100.0, 1) if total_exp_for_pct > 0 else 0.0,
            }
            for k, v in sorted(merged_exp_cats.items(), key=lambda kv: kv[1], reverse=True)[:8]
        ]

        # Daily trend with cumulative MTD net profit curve
        daily_trend = []
        running_net = 0.0
        best_day = None
        weekly_map = {
            1: {"week": 1, "label": "Week 1 (1-7)", "revenue": 0.0, "expenses": 0.0, "net": 0.0},
            2: {"week": 2, "label": "Week 2 (8-14)", "revenue": 0.0, "expenses": 0.0, "net": 0.0},
            3: {"week": 3, "label": "Week 3 (15-21)", "revenue": 0.0, "expenses": 0.0, "net": 0.0},
            4: {"week": 4, "label": "Week 4 (22-28)", "revenue": 0.0, "expenses": 0.0, "net": 0.0},
            5: {"week": 5, "label": "Week 5 (29+)", "revenue": 0.0, "expenses": 0.0, "net": 0.0},
        }
        for v in sorted(day_trend_map.values(), key=lambda x: x["date"]):
            rev_d = round(v["revenue"], 2)
            exp_d = round(v["expenses"], 2)
            net_d = round(v["net"], 2)
            running_net = round(running_net + net_d, 2)
            item = {
                "date": v["date"],
                "label": v["label"],
                "revenue": rev_d,
                "cash_revenue": round(v.get("cash_revenue", 0.0), 2),
                "online_revenue": round(v.get("online_revenue", 0.0), 2),
                "expenses": exp_d,
                "net": net_d,
                "cumulative_net": running_net,
            }
            daily_trend.append(item)
            if best_day is None or rev_d > best_day["revenue"]:
                best_day = {"label": v["label"], "revenue": rev_d, "net": net_d}

            d_num = int(v.get("day_num") or int(v["date"].split("-")[2]))
            w_idx = min(5, ((d_num - 1) // 7) + 1)
            weekly_map[w_idx]["revenue"] += rev_d
            weekly_map[w_idx]["expenses"] += exp_d
            weekly_map[w_idx]["net"] += net_d

        weekly_breakdown = []
        for wk in sorted(weekly_map.values(), key=lambda x: x["week"]):
            w_rev = round(wk["revenue"], 2)
            w_exp = round(wk["expenses"], 2)
            w_net = round(wk["net"], 2)
            if w_rev == 0 and w_exp == 0 and w_net == 0:
                continue
            weekly_breakdown.append({
                "label": wk["label"],
                "revenue": w_rev,
                "expenses": w_exp,
                "net": w_net,
                "margin_pct": round((w_net / w_rev) * 100.0, 1) if w_rev > 0 else 0.0,
            })

        branch_breakdown = []
        for bp in sorted(branch_perf_map.values(), key=lambda x: x["branch_id"]):
            bt_rev = round(bp["total_revenue"], 2)
            bt_net = round(bp["net_profit"], 2)
            branch_breakdown.append({
                **bp,
                "cash_revenue": round(bp["cash_revenue"], 2),
                "non_cash_revenue": round(bp["non_cash_revenue"], 2),
                "held_amount": round(bp["held_amount"], 2),
                "total_revenue": bt_rev,
                "cash_expenses": round(bp["cash_expenses"], 2),
                "non_cash_expenses": round(bp["non_cash_expenses"], 2),
                "total_expenses": round(bp["total_expenses"], 2),
                "adjustments": round(bp["adjustments"], 2),
                "actual_net_cash": round(bp["actual_net_cash"], 2),
                "net_profit": bt_net,
                "margin_pct": round((bt_net / bt_rev) * 100.0, 1) if bt_rev > 0 else 0.0,
            })

        # Owner Executive KPIs
        active_days = len(daily_trend)
        gross_billed_f = round(float(bk_gross_billed or 0), 2)
        discounts_f = round(float(bk_discounts or 0), 2)
        open_dues_f = round(float(bk_open_dues or 0), 2)
        bk_count_i = int(bk_cnt or 0)
        net_billable = max(0.0, gross_billed_f - discounts_f)
        other_non_cash_rev = round(max(0.0, tot_non_cash_rev - tot_online_rev - tot_card_rev), 2)
        online_payments_total_count = online_txn_count + card_txn_count + other_non_cash_txn_count

        owner_kpis = {
            "active_days": active_days,
            "avg_daily_revenue": round(gross_inflows / active_days, 2) if active_days > 0 else 0.0,
            "avg_daily_profit": round(net_profit / active_days, 2) if active_days > 0 else 0.0,
            "avg_ticket_size": round(net_billable / bk_count_i, 2) if bk_count_i > 0 else 0.0,
            "discount_rate_pct": round((discounts_f / gross_billed_f) * 100.0, 1) if gross_billed_f > 0 else 0.0,
            "collection_efficiency_pct": round(((net_billable - open_dues_f) / net_billable) * 100.0, 1) if net_billable > 0 else 0.0,
            "expense_ratio_pct": expense_ratio_pct,
            "online_share_pct": round((tot_non_cash_rev / branch_total_rev) * 100.0, 1) if branch_total_rev > 0 else 0.0,
            "best_day": best_day,
        }

        payment_mode_mix = [
            {"label": "Cash", "amount": round(tot_cash_rev, 2)},
            {"label": "Online Transfer", "amount": round(tot_online_rev, 2)},
            {"label": "Card", "amount": round(tot_card_rev, 2)},
        ]
        if other_non_cash_rev > 0:
            payment_mode_mix.append({"label": "Other Non-Cash", "amount": other_non_cash_rev})

        return {
            "month": norm_month,
            "month_label": month_label,
            "branch_id": filter_bid,
            "branches": branches_payload,
            "daily_rows": daily_rows,
            "daily_summary": {
                "cash_revenue": round(tot_cash_rev, 2),
                "non_cash_revenue": round(tot_non_cash_rev, 2),
                "online_revenue": round(tot_online_rev, 2),
                "card_revenue": round(tot_card_rev, 2),
                "online_payments_count": online_payments_total_count,
                "online_txn_count": online_txn_count,
                "card_txn_count": card_txn_count,
                "held_amount": round(tot_held_amount, 2),
                "total_revenue": branch_total_rev,
                "cash_expenses": round(tot_cash_exp, 2),
                "non_cash_expenses": round(tot_non_cash_exp, 2),
                "total_expenses": branch_total_exp,
                "system_net_cash": round(tot_sys_net_cash, 2),
                "total_adjustments": round(tot_adj, 2),
                "total_overages": round(tot_overages, 2),
                "total_shortages": round(tot_shortages, 2),
                "actual_net_cash": round(tot_actual_net_cash, 2),
                "envelopes_total": env_rcvd_cnt + env_pend_cnt,
                "envelopes_received_count": env_rcvd_cnt,
                "envelopes_pending_count": env_pend_cnt,
                "envelopes_received_cash": round(env_rcvd_cash, 2),
                "envelopes_pending_cash": round(env_pend_cash, 2),
            },
            "pnl": {
                "bookings_count": bk_count_i,
                "gross_billed_memo": gross_billed_f,
                "patient_discounts_memo": discounts_f,
                "open_dues_memo": open_dues_f,
                "branch_cash_revenue": round(tot_cash_rev, 2),
                "branch_initial_cash_revenue": round(tot_initial_cash_rev, 2),
                "branch_due_clearance_cash": round(tot_due_clear_cash, 2),
                "branch_held_amount": round(tot_held_amount, 2),
                "branch_non_cash_revenue": round(tot_non_cash_rev, 2),
                "branch_online_revenue": round(tot_online_rev, 2),
                "branch_card_revenue": round(tot_card_rev, 2),
                "branch_total_revenue": branch_total_rev,
                "net_patient_revenue": net_patient_revenue,
                "total_net_revenue": total_net_revenue,
                "envelope_adjustments_net": round(tot_adj, 2),
                "envelope_overages": round(tot_overages, 2),
                "envelope_shortages": round(tot_shortages, 2),
                "admin_cash_in_total": round(admin_cash_in_total, 2),
                "admin_cash_in_count": admin_cash_in_count,
                "admin_cash_in_by_category": admin_cash_in_cats_sorted,
                "gross_inflows": gross_inflows,
                "branch_cash_expenses": round(tot_cash_exp, 2),
                "branch_non_cash_expenses": round(tot_non_cash_exp, 2),
                "branch_total_expenses": branch_total_exp,
                "branch_refunds_total": round(branch_refunds_total, 2),
                "branch_refunds_count": branch_refunds_count,
                "branch_commissions_total": round(branch_commissions_total, 2),
                "branch_commissions_count": branch_commissions_count,
                "branch_other_expenses_total": round(branch_other_exp_total, 2),
                "branch_other_expenses_by_head": branch_other_heads_sorted,
                "branch_expenses_by_head": branch_heads_sorted,
                "branch_operating_expenses": branch_op_expenses,
                "total_operating_expenses": total_operating_expenses,
                "branch_operating_profit": branch_operating_profit,
                "operating_margin_pct": operating_margin_pct,
                "admin_expenses_total": round(admin_exp_total, 2),
                "admin_expenses_count": admin_exp_count,
                "admin_expenses_by_category": admin_cats_sorted,
                "total_expenditure": total_expenditure,
                "net_profit": net_profit,
                "profit_margin_pct": profit_margin_pct,
                "expense_ratio_pct": expense_ratio_pct,
            },
            "admin_entries": admin_entries,
            "analytics": {
                "daily_trend": daily_trend,
                "weekly_breakdown": weekly_breakdown,
                "branch_breakdown": branch_breakdown,
                "top_expense_categories": top_exp_categories,
                "payment_mode_mix": payment_mode_mix,
                "owner_kpis": owner_kpis,
            },
        }, 200
    except Exception as e:
        print("Error in get_monthly_financials_overview:", e)
        return {"error": str(e)}, 500


def upsert_daily_reconciliation(branch_id, lab_date_str, user_id, data):
    """Creates or updates shortage/overage adjustment and/or envelope received status for (branch, lab_date)."""
    try:
        if not branch_id or not lab_date_str:
            return {"error": "branch_id and lab_date are required."}, 400
        try:
            b_id = int(branch_id)
            ld = datetime.strptime(str(lab_date_str).strip(), "%Y-%m-%d").date()
        except Exception:
            return {"error": "Invalid branch_id or lab_date format (expected YYYY-MM-DD)."}, 400

        rec = DailyBranchReconciliation.query.filter_by(branch_id=b_id, lab_date=ld).first()
        now_utc = datetime.now(timezone.utc)
        if not rec:
            rec = DailyBranchReconciliation(branch_id=b_id, lab_date=ld)
            db.session.add(rec)

        if "adjustment_amount" in data and data["adjustment_amount"] is not None and str(data["adjustment_amount"]).strip() != "":
            try:
                rec.adjustment_amount = round(float(data["adjustment_amount"]), 2)
            except (TypeError, ValueError):
                return {"error": "Invalid adjustment amount."}, 400

        if "actual_envelope_cash" in data:
            raw_act = data["actual_envelope_cash"]
            if raw_act is None or str(raw_act).strip() == "":
                rec.actual_envelope_cash = None
            else:
                try:
                    rec.actual_envelope_cash = round(float(raw_act), 2)
                except (TypeError, ValueError):
                    return {"error": "Invalid actual envelope cash amount."}, 400

        if "adjustment_note" in data:
            rec.adjustment_note = str(data.get("adjustment_note") or "").strip() or None

        if "envelope_received" in data and data["envelope_received"] is not None:
            new_rcvd = bool(data["envelope_received"])
            if new_rcvd and not rec.envelope_received:
                rec.envelope_received = True
                rec.envelope_received_at = now_utc
                rec.envelope_received_by = user_id
            elif not new_rcvd:
                rec.envelope_received = False
                rec.envelope_received_at = None
                rec.envelope_received_by = None

        rec.updated_by = user_id
        rec.updated_at = now_utc
        db.session.commit()

        return {
            "message": "Daily reconciliation saved successfully.",
            "id": rec.id,
            "branch_id": rec.branch_id,
            "lab_date": rec.lab_date.strftime("%Y-%m-%d"),
            "adjustment_amount": rec.adjustment_amount,
            "adjustment_note": rec.adjustment_note or "",
            "envelope_received": rec.envelope_received,
            "envelope_received_at": to_local(rec.envelope_received_at, "%d-%m-%Y %I:%M:%S %p") if rec.envelope_received_at else None,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in upsert_daily_reconciliation:", e)
        return {"error": str(e)}, 500


def create_admin_financial_entry(data, user_id):
    try:
        entry_date_str = str(data.get("entry_date") or "").strip()
        entry_type = str(data.get("entry_type") or "").strip().upper()
        category = str(data.get("category") or "").strip()
        payment_method = str(data.get("payment_method") or "Cash").strip() or "Cash"
        description = str(data.get("description") or "").strip() or None

        if entry_type not in ("EXPENSE", "CASH_IN"):
            return {"error": "Entry type must be EXPENSE or CASH_IN."}, 400
        if not category:
            return {"error": "Category is required."}, 400
        try:
            ed = datetime.strptime(entry_date_str, "%Y-%m-%d").date()
        except Exception:
            return {"error": "Valid date (YYYY-MM-DD) is required."}, 400
        try:
            amt = round(float(data.get("amount")), 2)
        except (TypeError, ValueError):
            return {"error": "Valid amount is required."}, 400
        if amt <= 0:
            return {"error": "Amount must be greater than 0."}, 400

        raw_bid = data.get("branch_id")
        b_id = int(raw_bid) if raw_bid and str(raw_bid).strip().isdigit() else None

        row = AdminFinancialEntry(
            entry_date=ed,
            entry_type=entry_type,
            category=category,
            branch_id=b_id,
            payment_method=payment_method,
            amount=amt,
            description=description,
            created_by=user_id,
            updated_by=user_id,
        )
        db.session.add(row)
        db.session.commit()
        label = "Cash-In" if entry_type == "CASH_IN" else "Expense"
        return {"message": f"Admin {label} of Rs. {amt:,.0f} recorded successfully.", "id": row.id}, 201
    except Exception as e:
        db.session.rollback()
        print("Error in create_admin_financial_entry:", e)
        return {"error": str(e)}, 500


def update_admin_financial_entry(entry_id, data, user_id):
    try:
        row = AdminFinancialEntry.query.filter_by(id=entry_id, is_deleted=False).first()
        if not row:
            return {"error": "Financial entry not found."}, 404

        if "entry_date" in data and data["entry_date"]:
            try:
                row.entry_date = datetime.strptime(str(data["entry_date"]).strip(), "%Y-%m-%d").date()
            except Exception:
                return {"error": "Invalid date format."}, 400
        if "entry_type" in data and data["entry_type"]:
            et = str(data["entry_type"]).strip().upper()
            if et not in ("EXPENSE", "CASH_IN"):
                return {"error": "Invalid entry type."}, 400
            row.entry_type = et
        if "category" in data:
            cat = str(data["category"] or "").strip()
            if not cat:
                return {"error": "Category cannot be empty."}, 400
            row.category = cat
        if "amount" in data:
            try:
                amt = round(float(data["amount"]), 2)
            except (TypeError, ValueError):
                return {"error": "Invalid amount."}, 400
            if amt <= 0:
                return {"error": "Amount must be greater than 0."}, 400
            row.amount = amt
        if "branch_id" in data:
            raw_bid = data["branch_id"]
            row.branch_id = int(raw_bid) if raw_bid and str(raw_bid).strip().isdigit() else None
        if "payment_method" in data and data["payment_method"]:
            row.payment_method = str(data["payment_method"]).strip()
        if "description" in data:
            row.description = str(data["description"] or "").strip() or None

        row.updated_by = user_id
        row.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return {"message": "Financial entry updated successfully."}, 200
    except Exception as e:
        db.session.rollback()
        print("Error in update_admin_financial_entry:", e)
        return {"error": str(e)}, 500


def delete_admin_financial_entry(entry_id, user_id):
    try:
        row = AdminFinancialEntry.query.filter_by(id=entry_id, is_deleted=False).first()
        if not row:
            return {"error": "Financial entry not found."}, 404
        row.is_deleted = True
        row.updated_by = user_id
        row.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return {"message": "Financial entry deleted successfully."}, 200
    except Exception as e:
        db.session.rollback()
        print("Error in delete_admin_financial_entry:", e)
        return {"error": str(e)}, 500


def get_online_payment_transactions(month_str=None, branch_id=None, lab_date_str=None):
    """
    Returns exact booking-level details for every non-cash (Online / Card / Other)
    incoming payment transaction in the selected month (and optional branch / lab_date).
    Zero N+1 queries.
    """
    try:
        from app.models.test_booking import TestBooking, BookingRefundLog
        from app.models.test_booking_details import TestBookingDetails
        from app.models.test_registration import Test_registration

        y, m, first_day, last_day, norm_month = _parse_month(month_str)
        first_str = first_day.strftime("%Y-%m-%d")
        last_str = last_day.strftime("%Y-%m-%d")
        month_label = first_day.strftime("%B %Y")

        filter_bid = None
        if branch_id and str(branch_id).strip().isdigit():
            filter_bid = int(branch_id)

        target_lab_date = None
        if lab_date_str and str(lab_date_str).strip():
            try:
                target_lab_date = datetime.strptime(str(lab_date_str).strip(), "%Y-%m-%d").date()
            except Exception:
                target_lab_date = None

        start_utc, end_utc = get_lab_date_bounds(first_str, last_str, filter_bid or 1)

        all_branches = Branch.query.all()
        branch_map = {b.id: b.branch_name for b in all_branches}
        branch_short_map = {b.id: _short_branch(b.branch_name, f"Branch #{b.id}") for b in all_branches}

        CollectorU = aliased(User)
        BookingCreatorU = aliased(User)

        q = (
            db.session.query(
                PaymentTransaction,
                TestBooking,
                CollectorU.name.label("collected_by_name"),
                BookingCreatorU.name.label("booking_created_by_name"),
            )
            .outerjoin(TestBooking, TestBooking.id == PaymentTransaction.booking_id)
            .outerjoin(CollectorU, CollectorU.id == PaymentTransaction.created_by)
            .outerjoin(BookingCreatorU, BookingCreatorU.id == TestBooking.create_by)
            .filter(
                PaymentTransaction.direction == "IN",
                PaymentTransaction.payment_type != "Cash",
                PaymentTransaction.payment_date >= start_utc,
                PaymentTransaction.payment_date <= end_utc,
            )
            .order_by(PaymentTransaction.payment_date.desc(), PaymentTransaction.id.desc())
        )
        if filter_bid:
            q = q.filter(PaymentTransaction.branch_id == filter_bid)

        raw_rows = q.all()

        # Batch fetch tests for active bookings & refund log fallback for deleted/refunded bookings
        booking_ids = {pt.booking_id for pt, bk, _, _ in raw_rows if pt.booking_id}
        missing_booking_ids = {pt.booking_id for pt, bk, _, _ in raw_rows if pt.booking_id and bk is None}

        tests_by_booking = {}
        if booking_ids:
            t_rows = (
                db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(booking_ids))
                .all()
            )
            for bid, tname in t_rows:
                tests_by_booking.setdefault(bid, []).append(tname)

        refund_by_booking = {}
        if missing_booking_ids:
            r_rows = BookingRefundLog.query.filter(BookingRefundLog.booking_id.in_(missing_booking_ids)).all()
            for rlog in r_rows:
                refund_by_booking[rlog.booking_id] = rlog

        transactions = []
        total_amount = 0.0
        online_amount = 0.0
        online_count = 0
        card_amount = 0.0
        card_count = 0
        other_amount = 0.0
        other_count = 0
        by_branch = {}

        for pt, bk, coll_name, creator_name in raw_rows:
            ld = _utc_to_lab_date(pt.payment_date)
            if not ld or ld < first_day or ld > last_day:
                continue
            if target_lab_date and ld != target_lab_date:
                continue

            amt = round(float(pt.amount or 0), 2)
            if amt == 0:
                continue

            p_type = (pt.payment_type or "Online").strip()
            p_low = p_type.lower()
            total_amount += amt
            if p_low == "online":
                online_amount += amt
                online_count += 1
            elif p_low == "card":
                card_amount += amt
                card_count += 1
            else:
                other_amount += amt
                other_count += 1

            b_id = pt.branch_id
            b_full = branch_map.get(b_id, f"Branch #{b_id}")
            b_short = branch_short_map.get(b_id, f"Branch #{b_id}")
            bb = by_branch.setdefault(b_id, {"branch_id": b_id, "branch_name": b_short, "count": 0, "amount": 0.0})
            bb["count"] += 1
            bb["amount"] += amt

            is_refunded = False
            if bk is not None:
                mr_no = bk.mr_no or "-"
                patient_name = bk.patient_name or "-"
                contact_no = bk.contact_no or "-"
                tests_str = ", ".join(tests_by_booking.get(bk.id, [])) or "-"
                total_bill = round(float(bk.total_amount or 0), 2)
                discount_val = round(float(bk.discount_value or 0), 2)
                due_val = round(float(bk.due_amount or 0), 2)
                created_by_final = creator_name or coll_name or "Staff"
            elif pt.booking_id in refund_by_booking:
                rlog = refund_by_booking[pt.booking_id]
                is_refunded = True
                mr_no = rlog.mr_no or "-"
                patient_name = rlog.patient_name or "-"
                contact_no = rlog.contact_no or "-"
                tests_str = rlog.tests_summary or "-"
                total_bill = round(float(rlog.total_amount or 0), 2)
                discount_val = round(float(rlog.discount_amount or 0), 2)
                due_val = round(float(rlog.due_amount or 0), 2)
                created_by_final = rlog.booking_created_by_name or coll_name or "Staff"
            else:
                mr_no = "-"
                patient_name = "Booking Record Removed"
                contact_no = "-"
                tests_str = "-"
                total_bill = 0.0
                discount_val = 0.0
                due_val = 0.0
                created_by_final = coll_name or "Staff"

            txn_type_raw = (pt.transaction_type or "Initial").strip()
            txn_label_map = {
                "Initial": "Booking Payment",
                "DueClearance": "Due Clearance",
                "TransferOut_Held": "Transfer Held",
            }

            transactions.append({
                "transaction_id": pt.id,
                "lab_date": ld.strftime("%Y-%m-%d"),
                "date_label": ld.strftime("%d-%b-%Y"),
                "payment_time": to_local(pt.payment_date, "%d-%m-%Y %I:%M:%S %p") if pt.payment_date else "-",
                "branch_id": b_id,
                "branch_name": b_full,
                "branch_short": b_short,
                "booking_id": pt.booking_id,
                "display_booking_id": bk.display_id if bk is not None else pt.booking_id,
                "is_transferred_in": bool(bk.is_transferred_in) if bk is not None else False,
                "mr_no": mr_no,
                "patient_name": patient_name,
                "contact_no": contact_no,
                "tests_summary": tests_str,
                "payment_type": p_type,
                "transaction_type": txn_type_raw,
                "transaction_type_label": txn_label_map.get(txn_type_raw, txn_type_raw),
                "amount": amt,
                "total_amount": total_bill,
                "discount_amount": discount_val,
                "due_amount": due_val,
                "booking_created_by": created_by_final,
                "collected_by": coll_name or created_by_final,
                "is_refunded": is_refunded,
            })

        return {
            "month": norm_month,
            "month_label": month_label,
            "branch_id": filter_bid,
            "lab_date": target_lab_date.strftime("%Y-%m-%d") if target_lab_date else None,
            "summary": {
                "total_count": len(transactions),
                "total_amount": round(total_amount, 2),
                "online_amount": round(online_amount, 2),
                "online_count": online_count,
                "card_amount": round(card_amount, 2),
                "card_count": card_count,
                "other_amount": round(other_amount, 2),
                "other_count": other_count,
                "by_branch": [
                    {**x, "amount": round(x["amount"], 2)}
                    for x in sorted(by_branch.values(), key=lambda z: z["branch_id"])
                ],
            },
            "transactions": transactions,
        }, 200
    except Exception as e:
        print("Error in get_online_payment_transactions:", e)
        return {"error": str(e)}, 500


# =====================================================================
# ACCOUNTING STATEMENT (BANK-STYLE) & DOUBLE-ENTRY LEDGER (CASH-BASIS)
# =====================================================================
_CHART_OF_ACCOUNTS = [
    {"code": "1010", "name": "Cash-in-Hand (Physical Cash)", "type": "Asset", "normal": "DR"},
    {"code": "1020", "name": "Bank & Online Accounts", "type": "Asset", "normal": "DR"},
    {"code": "1100", "name": "Employee Advances Receivable", "type": "Asset", "normal": "DR"},
    {"code": "2010", "name": "Inter-Branch Held Cash (Liability)", "type": "Liability", "normal": "CR"},
    {"code": "4010", "name": "Diagnostic Revenue (Initial)", "type": "Revenue", "normal": "CR"},
    {"code": "4020", "name": "Due Clearance Collections", "type": "Revenue", "normal": "CR"},
    {"code": "4040", "name": "HQ Cash-Ins & Capital", "type": "Revenue", "normal": "CR"},
    {"code": "4050", "name": "Cash Drawer Overages", "type": "Revenue", "normal": "CR"},
    {"code": "4090", "name": "Less: Patient Refunds (Contra-Revenue)", "type": "Contra-Revenue", "normal": "DR"},
    {"code": "5010", "name": "Branch Operating Expenses", "type": "Expense", "normal": "DR"},
    {"code": "5020", "name": "Referral Commissions & Shares", "type": "Expense", "normal": "DR"},
    {"code": "5040", "name": "HQ Expenses & Payroll", "type": "Expense", "normal": "DR"},
    {"code": "5050", "name": "Cash Drawer Shortages", "type": "Expense", "normal": "DR"},
]
_COA_MAP = {a["code"]: a for a in _CHART_OF_ACCOUNTS}


def _build_running_statement(raw_statement, mode_norm="ALL", opening_balance=0.0):
    """Filters raw statement lines by account book and computes running balance from opening_balance."""
    if mode_norm != "ALL":
        filtered = [e for e in raw_statement if e["book"] == mode_norm]
    else:
        filtered = list(raw_statement)

    filtered.sort(key=lambda x: (x["lab_date"], x["sort_order"], x["sort_ts"], x["ref_no"]))

    running_bal = round(float(opening_balance or 0.0), 2)
    statement_debits = 0.0
    statement_credits = 0.0
    statement_rows = []
    for idx, row in enumerate(filtered, start=1):
        dr_amt = round(float(row.get("debit") or 0), 2)
        cr_amt = round(float(row.get("credit") or 0), 2)
        statement_debits += dr_amt
        statement_credits += cr_amt
        running_bal = round(running_bal + cr_amt - dr_amt, 2)
        dr_meta = _COA_MAP.get(row.get("dr_code"), {})
        cr_meta = _COA_MAP.get(row.get("cr_code"), {})
        statement_rows.append({
            "seq": idx,
            "lab_date": row["lab_date"],
            "date_label": row["date_label"],
            "time_label": row["time_label"],
            "ref_no": row["ref_no"],
            "source": row["source"],
            "branch_id": row["branch_id"],
            "branch_short": row["branch_short"],
            "book": row["book"],
            "payment_method": row["payment_method"],
            "category": row["category"],
            "particulars": row["particulars"],
            "recorded_by": row["recorded_by"],
            "debit_account": f"{row['dr_code']} {dr_meta.get('name', '')}".strip(),
            "credit_account": f"{row['cr_code']} {cr_meta.get('name', 'Patient Revenue Accounts')}".strip(),
            "debit": dr_amt,
            "credit": cr_amt,
            "running_balance": running_bal,
            "receipt_count": row.get("receipt_count", 1),
        })
    return (
        statement_rows,
        round(statement_debits, 2),
        round(statement_credits, 2),
        round(running_bal, 2),
    )


def _names_similar(name_a, name_b):
    """Detects exact or shared first-name / strong token overlap between two people names."""
    import re as _re_nm
    ta = _re_nm.sub(r"[^a-z0-9\s]", " ", str(name_a or "").lower()).split()
    tb = _re_nm.sub(r"[^a-z0-9\s]", " ", str(name_b or "").lower()).split()
    if not ta or not tb:
        return False
    if " ".join(ta) == " ".join(tb):
        return True
    return len(ta[0]) >= 4 and ta[0] == tb[0]


def _compute_prior_opening_balances(first_day, start_utc, filter_bid=None):
    """
    Computes actual cash-basis balances carried forward from all periods strictly
    before first_day / start_utc. Returns (opening_cash, opening_online, opening_combined).
    """
    from sqlalchemy import func, case, cast, String

    # 1. Prior PaymentTransaction IN (cast enum payment_type to String before lower())
    pt_type_s = func.lower(func.coalesce(cast(PaymentTransaction.payment_type, String), "Cash"))
    pt_cash_col = func.coalesce(func.sum(case((pt_type_s == "cash", PaymentTransaction.amount), else_=0)), 0)
    pt_onl_col = func.coalesce(func.sum(case((pt_type_s != "cash", PaymentTransaction.amount), else_=0)), 0)
    pt_q = db.session.query(pt_cash_col, pt_onl_col).filter(
        PaymentTransaction.direction == "IN",
        PaymentTransaction.payment_date < start_utc,
    )
    if filter_bid:
        pt_q = pt_q.filter(PaymentTransaction.branch_id == filter_bid)
    pt_cash_in, pt_onl_in = pt_q.first() or (0, 0)

    # 2. Prior Expenses OUT
    exp_pm_s = func.lower(func.coalesce(cast(Expenses.payment_method, String), "Cash"))
    exp_cash_col = func.coalesce(func.sum(case((exp_pm_s == "cash", Expenses.amount), else_=0)), 0)
    exp_onl_col = func.coalesce(func.sum(case((exp_pm_s != "cash", Expenses.amount), else_=0)), 0)
    exp_q = db.session.query(exp_cash_col, exp_onl_col).filter(
        Expenses.is_deleted == False,
        Expenses.created_at < start_utc,
    )
    if filter_bid:
        exp_q = exp_q.filter(Expenses.branch_id == filter_bid)
    exp_cash_out, exp_onl_out = exp_q.first() or (0, 0)

    # 3. Prior AdminFinancialEntry
    adm_et_s = func.upper(func.coalesce(cast(AdminFinancialEntry.entry_type, String), "EXPENSE"))
    adm_pm_s = func.lower(func.coalesce(cast(AdminFinancialEntry.payment_method, String), "Cash"))
    adm_cash_in_col = func.coalesce(func.sum(case(((adm_et_s == "CASH_IN") & (adm_pm_s == "cash"), AdminFinancialEntry.amount), else_=0)), 0)
    adm_cash_out_col = func.coalesce(func.sum(case(((adm_et_s != "CASH_IN") & (adm_pm_s == "cash"), AdminFinancialEntry.amount), else_=0)), 0)
    adm_onl_in_col = func.coalesce(func.sum(case(((adm_et_s == "CASH_IN") & (adm_pm_s != "cash"), AdminFinancialEntry.amount), else_=0)), 0)
    adm_onl_out_col = func.coalesce(func.sum(case(((adm_et_s != "CASH_IN") & (adm_pm_s != "cash"), AdminFinancialEntry.amount), else_=0)), 0)
    adm_q = db.session.query(adm_cash_in_col, adm_cash_out_col, adm_onl_in_col, adm_onl_out_col).filter(
        AdminFinancialEntry.is_deleted == False,
        AdminFinancialEntry.entry_date < first_day,
    )
    if filter_bid:
        adm_q = adm_q.filter(AdminFinancialEntry.branch_id == filter_bid)
    adm_c_in, adm_c_out, adm_o_in, adm_o_out = adm_q.first() or (0, 0, 0, 0)

    # 4. Prior DailyBranchReconciliation adjustments (Cash)
    rec_q = db.session.query(func.coalesce(func.sum(DailyBranchReconciliation.adjustment_amount), 0)).filter(
        DailyBranchReconciliation.lab_date < first_day,
    )
    if filter_bid:
        rec_q = rec_q.filter(DailyBranchReconciliation.branch_id == filter_bid)
    prior_adj = rec_q.scalar() or 0

    open_cash = round(float(pt_cash_in or 0) - float(exp_cash_out or 0) + float(adm_c_in or 0) - float(adm_c_out or 0) + float(prior_adj or 0), 2)
    open_online = round(float(pt_onl_in or 0) - float(exp_onl_out or 0) + float(adm_o_in or 0) - float(adm_o_out or 0), 2)
    open_combined = round(open_cash + open_online, 2)
    return open_cash, open_online, open_combined


def _compute_accounting_core(month_str=None, branch_id=None, account_mode="ALL", granularity="DAILY", from_date_str=None, to_date_str=None, opening_mode="CARRY_FORWARD"):
    """
    Core engine computing cash-basis statement lines, Trial Balance, T-Account Ledgers,
    Cash Custody, Inter-Branch Settlements, Audit Flags, and registers for a month or custom range.
    """
    from app.models.test_booking import TestBooking, BookingRefundLog, InterBranchSettlement
    from app.models.payroll import Employee, EmployeeOvertimeLog
    from sqlalchemy import or_

    first_day, last_day, norm_month, period_label, is_custom_range = _parse_date_range(
        from_date_str=from_date_str,
        to_date_str=to_date_str,
        month_str=month_str,
    )
    first_str = first_day.strftime("%Y-%m-%d")
    last_str = last_day.strftime("%Y-%m-%d")

    filter_bid = None
    if branch_id and str(branch_id).strip().isdigit():
        filter_bid = int(branch_id)

    mode_norm = (account_mode or "ALL").strip().upper()
    if mode_norm not in ("ALL", "CASH", "ONLINE"):
        mode_norm = "ALL"

    gran_norm = (granularity or "DAILY").strip().upper()
    if gran_norm not in ("DAILY", "DETAILED"):
        gran_norm = "DAILY"

    open_mode = (opening_mode or "CARRY_FORWARD").strip().upper()
    if open_mode not in ("CARRY_FORWARD", "ZERO"):
        open_mode = "CARRY_FORWARD"

    start_utc, end_utc = get_lab_date_bounds(first_str, last_str, filter_bid or 1)

    if open_mode == "CARRY_FORWARD":
        opening_cash, opening_online, opening_combined = _compute_prior_opening_balances(first_day, start_utc, filter_bid)
    else:
        opening_cash, opening_online, opening_combined = 0.0, 0.0, 0.0

    all_branches = Branch.query.order_by(Branch.id.asc()).all()
    branch_map = {b.id: b.branch_name for b in all_branches}
    branch_short_map = {b.id: _short_branch(b.branch_name, f"Branch #{b.id}") for b in all_branches}

    atomic_events = []  # Every cash-basis movement as balanced Dr/Cr posting
    daily_pt_bank_rollups = {}  # (lab_date, branch_id, book) -> rollup for Bank Statement DAILY mode
    daily_pt_ledger_rollups = {}  # (lab_date, branch_id, book, rev_code) -> rollup for T-Account DAILY mode
    branch_expenses_register = []
    hq_entries_register = []
    reconciliations_register = []

    # -----------------------------------------------------------------
    # 1. PaymentTransaction (IN) — Initial, DueClearance, TransferOut_Held
    # -----------------------------------------------------------------
    CollectorU = aliased(User)
    pt_q = (
        db.session.query(
            PaymentTransaction,
            TestBooking,
            CollectorU.name.label("collected_by_name"),
        )
        .outerjoin(TestBooking, TestBooking.id == PaymentTransaction.booking_id)
        .outerjoin(CollectorU, CollectorU.id == PaymentTransaction.created_by)
        .filter(
            PaymentTransaction.direction == "IN",
            PaymentTransaction.payment_date >= start_utc,
            PaymentTransaction.payment_date <= end_utc,
        )
        .order_by(PaymentTransaction.payment_date.asc(), PaymentTransaction.id.asc())
    )
    if filter_bid:
        pt_q = pt_q.filter(PaymentTransaction.branch_id == filter_bid)

    pt_rows = pt_q.all()
    missing_bids = {pt.booking_id for pt, bk, _ in pt_rows if pt.booking_id and bk is None}
    refund_map = {}
    if missing_bids:
        for rlog in BookingRefundLog.query.filter(BookingRefundLog.booking_id.in_(missing_bids)).all():
            refund_map[rlog.booking_id] = rlog

    for pt, bk, coll_name in pt_rows:
        if not pt.branch_id:
            continue
        ld = _utc_to_lab_date(pt.payment_date)
        if not ld or ld < first_day or ld > last_day:
            continue
        val = round(float(pt.amount or 0), 2)
        if val == 0:
            continue

        b_id = int(pt.branch_id)
        b_short = branch_short_map.get(b_id, f"Branch #{b_id}")
        p_type = (pt.payment_type or "Cash").strip() or "Cash"
        is_cash = p_type.lower() == "cash"
        book = "CASH" if is_cash else "ONLINE"
        asset_code = "1010" if is_cash else "1020"

        t_norm = (pt.transaction_type or "Initial").strip()
        if t_norm == "DueClearance":
            rev_code = "4020"
            cat_lbl = "Due Clearance"
            txn_tag = "Due Clearance"
        elif t_norm == "TransferOut_Held":
            rev_code = "2010"
            cat_lbl = "Transfer Held (Liability)"
            txn_tag = "Transfer Held"
        else:
            rev_code = "4010"
            cat_lbl = "Diagnostic Revenue"
            txn_tag = "Booking"

        disp_id = bk.display_id if bk is not None else None
        pat_name = bk.patient_name if bk is not None else None
        mr_no = bk.mr_no if bk is not None else None
        ref_id = disp_id or pt.booking_id
        rlog_flag = ""
        if bk is None and pt.booking_id in refund_map:
            rlog = refund_map[pt.booking_id]
            pat_name = rlog.patient_name
            mr_no = rlog.mr_no
            rlog_flag = " [Refunded]"

        part_parts = []
        if ref_id:
            part_parts.append(f"B#{ref_id}")
        if pat_name:
            part_parts.append(pat_name)
        if mr_no:
            part_parts.append(f"(MR {mr_no})")
        part_base = " - ".join(part_parts[:2]) if len(part_parts) >= 2 else (part_parts[0] if part_parts else "Patient Receipt")
        if len(part_parts) >= 3:
            part_base = f"{part_base} {part_parts[2]}"
        particulars = f"{part_base} [{txn_tag}]{rlog_flag}"

        dt_utc = pt.payment_date.replace(tzinfo=timezone.utc) if pt.payment_date and pt.payment_date.tzinfo is None else pt.payment_date
        ts_iso = dt_utc.isoformat() if dt_utc else ld.strftime("%Y-%m-%dT08:00:00+00:00")
        time_lbl = to_local(pt.payment_date, "%I:%M %p") if pt.payment_date else "-"

        abs_val = round(abs(val), 2)
        if val > 0:
            dr_code, cr_code = asset_code, rev_code
            credit_amt, debit_amt = abs_val, 0.0
        else:
            dr_code, cr_code = rev_code, asset_code
            credit_amt, debit_amt = 0.0, abs_val

        atomic_events.append({
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_obj": ld,
            "date_label": ld.strftime("%d-%b-%Y"),
            "time_label": time_lbl,
            "sort_ts": ts_iso,
            "sort_order": 1,
            "ref_no": f"PT-{pt.id}",
            "source": "PAYMENT_IN",
            "branch_id": b_id,
            "branch_short": b_short,
            "book": book,
            "payment_method": p_type,
            "category": cat_lbl,
            "txn_type": t_norm,
            "particulars": particulars,
            "recorded_by": coll_name or "Staff",
            "dr_code": dr_code,
            "cr_code": cr_code,
            "amount": abs_val,
            "debit": debit_amt,
            "credit": credit_amt,
            "receipt_count": 1,
        })

        # Accumulate Bank Statement daily rollup (lab_date, branch_id, book)
        bk_key = (ld.strftime("%Y-%m-%d"), b_id, book)
        bk_r = daily_pt_bank_rollups.setdefault(bk_key, {
            "date_obj": ld,
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_label": ld.strftime("%d-%b-%Y"),
            "branch_id": b_id,
            "branch_short": b_short,
            "book": book,
            "credit": 0.0,
            "debit": 0.0,
            "count": 0,
            "initial_cnt": 0,
            "due_cnt": 0,
            "held_cnt": 0,
            "modes": set(),
        })
        bk_r["credit"] += credit_amt
        bk_r["debit"] += debit_amt
        bk_r["count"] += 1
        bk_r["modes"].add(p_type)
        if t_norm == "DueClearance":
            bk_r["due_cnt"] += 1
        elif t_norm == "TransferOut_Held":
            bk_r["held_cnt"] += 1
        else:
            bk_r["initial_cnt"] += 1

        # Accumulate Double-Entry T-Account daily rollup (lab_date, branch_id, book, rev_code)
        lg_key = (ld.strftime("%Y-%m-%d"), b_id, book, rev_code)
        lg_r = daily_pt_ledger_rollups.setdefault(lg_key, {
            "date_obj": ld,
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_label": ld.strftime("%d-%b-%Y"),
            "branch_id": b_id,
            "branch_short": b_short,
            "book": book,
            "asset_code": asset_code,
            "rev_code": rev_code,
            "cat_lbl": cat_lbl,
            "net_in": 0.0,
            "count": 0,
            "modes": set(),
        })
        lg_r["net_in"] += val
        lg_r["count"] += 1
        lg_r["modes"].add(p_type)

    # -----------------------------------------------------------------
    # 2. Branch Expenses (Expenses join Expense_head)
    # -----------------------------------------------------------------
    ExpU = aliased(User)
    exp_q = (
        db.session.query(
            Expenses,
            Expense_head.name.label("head_name"),
            ExpU.name.label("created_by_name"),
        )
        .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
        .outerjoin(ExpU, ExpU.id == Expenses.created_by)
        .filter(
            Expenses.is_deleted == False,
            Expenses.created_at >= start_utc,
            Expenses.created_at <= end_utc,
        )
        .order_by(Expenses.created_at.asc(), Expenses.id.asc())
    )
    if filter_bid:
        exp_q = exp_q.filter(Expenses.branch_id == filter_bid)

    for exp, head_name, exp_by_name in exp_q.all():
        if not exp.branch_id:
            continue
        ld = _utc_to_lab_date(exp.created_at)
        if not ld or ld < first_day or ld > last_day:
            continue
        val = round(float(exp.amount or 0), 2)
        if val == 0:
            continue

        b_id = int(exp.branch_id)
        b_short = branch_short_map.get(b_id, f"Branch #{b_id}")
        pm = (exp.payment_method or "Cash").strip() or "Cash"
        is_cash = pm.lower() == "cash"
        book = "CASH" if is_cash else "ONLINE"
        asset_code = "1010" if is_cash else "1020"

        h_label = (head_name or "General Expense").strip()
        h_low = h_label.lower()
        emp_exp_type = (getattr(exp, "employee_expense_type", None) or "").strip().upper()
        if "refund" in h_low:
            exp_code = "4090"
        elif "advance" in h_low or emp_exp_type == "ADVANCE":
            exp_code = "1100"
        elif "commission" in h_low or "referral" in h_low or "share" in h_low:
            exp_code = "5020"
        else:
            exp_code = "5010"

        desc_bits = []
        if exp.paid_to:
            desc_bits.append(f"To: {str(exp.paid_to).strip()}")
        if exp.description:
            desc_bits.append(str(exp.description).strip())
        particulars = " | ".join(desc_bits) if desc_bits else h_label

        dt_utc = exp.created_at.replace(tzinfo=timezone.utc) if exp.created_at and exp.created_at.tzinfo is None else exp.created_at
        ts_iso = dt_utc.isoformat() if dt_utc else ld.strftime("%Y-%m-%dT12:00:00+00:00")
        time_lbl = to_local(exp.created_at, "%I:%M %p") if exp.created_at else "-"

        abs_val = round(abs(val), 2)
        if val > 0:
            dr_code, cr_code = exp_code, asset_code
            debit_amt, credit_amt = abs_val, 0.0
        else:
            dr_code, cr_code = asset_code, exp_code
            debit_amt, credit_amt = 0.0, abs_val

        atomic_events.append({
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_obj": ld,
            "date_label": ld.strftime("%d-%b-%Y"),
            "time_label": time_lbl,
            "sort_ts": ts_iso,
            "sort_order": 2,
            "ref_no": f"EXP-{exp.id}",
            "source": "BRANCH_EXPENSE",
            "branch_id": b_id,
            "branch_short": b_short,
            "book": book,
            "payment_method": pm,
            "category": h_label,
            "particulars": particulars,
            "recorded_by": exp_by_name or "Staff",
            "dr_code": dr_code,
            "cr_code": cr_code,
            "amount": abs_val,
            "debit": debit_amt,
            "credit": credit_amt,
            "receipt_count": 1,
        })

        branch_expenses_register.append({
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_label": ld.strftime("%d-%b-%Y"),
            "time_label": time_lbl,
            "ref_no": f"EXP-{exp.id}",
            "branch_id": b_id,
            "branch_short": b_short,
            "expense_head": h_label,
            "paid_to": (exp.paid_to or "-").strip() if exp.paid_to else "-",
            "payment_method": pm,
            "book": book,
            "description": (exp.description or "-").strip() if exp.description else "-",
            "recorded_by": exp_by_name or "Staff",
            "amount": val,
        })

    # -----------------------------------------------------------------
    # 3. Admin Head-Office Financial Entries (CASH_IN & EXPENSE)
    # -----------------------------------------------------------------
    AdmU = aliased(User)
    adm_q = (
        db.session.query(AdminFinancialEntry, AdmU.name.label("created_by_name"))
        .outerjoin(AdmU, AdmU.id == AdminFinancialEntry.created_by)
        .filter(
            AdminFinancialEntry.is_deleted == False,
            AdminFinancialEntry.entry_date >= first_day,
            AdminFinancialEntry.entry_date <= last_day,
        )
        .order_by(AdminFinancialEntry.entry_date.asc(), AdminFinancialEntry.id.asc())
    )
    if filter_bid:
        adm_q = adm_q.filter(AdminFinancialEntry.branch_id == filter_bid)

    for entry, c_by_nm in adm_q.all():
        amt = round(float(entry.amount or 0), 2)
        if amt == 0:
            continue
        ld = entry.entry_date
        etype = (entry.entry_type or "EXPENSE").upper()
        cat = (entry.category or "General").strip()
        pm = (entry.payment_method or "Cash").strip() or "Cash"
        is_cash = pm.lower() == "cash"
        book = "CASH" if is_cash else "ONLINE"
        asset_code = "1010" if is_cash else "1020"
        b_short = branch_short_map.get(entry.branch_id, f"Branch #{entry.branch_id}") if entry.branch_id else "Head Office"
        desc = (entry.description or "").strip() or cat

        if etype == "CASH_IN":
            dr_code, cr_code = asset_code, "4040"
            credit_amt, debit_amt = amt, 0.0
            ref_no = f"HQ-IN-{entry.id}"
            cat_lbl = f"HQ Cash-In: {cat}"
        else:
            dr_code, cr_code = "5040", asset_code
            credit_amt, debit_amt = 0.0, amt
            ref_no = f"HQ-EX-{entry.id}"
            cat_lbl = f"HQ Expense: {cat}"

        atomic_events.append({
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_obj": ld,
            "date_label": ld.strftime("%d-%b-%Y"),
            "time_label": "HQ Entry",
            "sort_ts": f"{ld.strftime('%Y-%m-%d')}T20:00:00+05:00",
            "sort_order": 3,
            "ref_no": ref_no,
            "source": "ADMIN_ENTRY",
            "branch_id": int(entry.branch_id) if entry.branch_id else 0,
            "branch_short": b_short,
            "book": book,
            "payment_method": pm,
            "category": cat_lbl,
            "raw_category": cat,
            "entry_type": etype,
            "particulars": desc,
            "recorded_by": c_by_nm or "Admin",
            "dr_code": dr_code,
            "cr_code": cr_code,
            "amount": amt,
            "debit": debit_amt,
            "credit": credit_amt,
            "receipt_count": 1,
        })

        hq_entries_register.append({
            "lab_date": ld.strftime("%Y-%m-%d"),
            "date_label": ld.strftime("%d-%b-%Y"),
            "ref_no": ref_no,
            "entry_type": "Cash-In" if etype == "CASH_IN" else "Expense",
            "entry_type_code": etype,
            "category": cat,
            "branch_id": entry.branch_id,
            "branch_name": b_short,
            "payment_method": pm,
            "book": book,
            "description": (entry.description or "-").strip() if entry.description else "-",
            "recorded_by": c_by_nm or "Admin",
            "amount": amt,
        })

    # -----------------------------------------------------------------
    # 4. DailyBranchReconciliation (Shortage / Overage Adjustments)
    # -----------------------------------------------------------------
    EnvU = aliased(User)
    RecU = aliased(User)
    rec_q = (
        db.session.query(
            DailyBranchReconciliation,
            EnvU.name.label("env_by_name"),
            RecU.name.label("upd_by_name"),
        )
        .outerjoin(EnvU, EnvU.id == DailyBranchReconciliation.envelope_received_by)
        .outerjoin(RecU, RecU.id == DailyBranchReconciliation.updated_by)
        .filter(
            DailyBranchReconciliation.lab_date >= first_day,
            DailyBranchReconciliation.lab_date <= last_day,
        )
        .order_by(DailyBranchReconciliation.lab_date.asc(), DailyBranchReconciliation.id.asc())
    )
    if filter_bid:
        rec_q = rec_q.filter(DailyBranchReconciliation.branch_id == filter_bid)

    rec_lookup = {}
    for rec, env_nm, upd_nm in rec_q.all():
        ld_str = rec.lab_date.strftime("%Y-%m-%d")
        b_id = int(rec.branch_id)
        rec_lookup[(ld_str, b_id)] = (rec, env_nm, upd_nm)

        adj = round(float(rec.adjustment_amount or 0), 2)
        if abs(adj) < 0.005:
            continue
        b_short = branch_short_map.get(b_id, f"Branch #{b_id}")
        abs_adj = round(abs(adj), 2)
        note = (rec.adjustment_note or "").strip()

        if adj > 0:
            dr_code, cr_code = "1010", "4050"
            credit_amt, debit_amt = abs_adj, 0.0
            cat_lbl = "Drawer Overage"
            part = f"Envelope Overage Reconciliation ({note})" if note else "Envelope Overage Reconciliation"
        else:
            dr_code, cr_code = "5050", "1010"
            credit_amt, debit_amt = 0.0, abs_adj
            cat_lbl = "Drawer Shortage"
            part = f"Envelope Shortage Reconciliation ({note})" if note else "Envelope Shortage Reconciliation"

        atomic_events.append({
            "lab_date": ld_str,
            "date_obj": rec.lab_date,
            "date_label": rec.lab_date.strftime("%d-%b-%Y"),
            "time_label": "Close of Day",
            "sort_ts": f"{ld_str}T23:59:00+05:00",
            "sort_order": 4,
            "ref_no": f"ADJ-{rec.id}",
            "source": "RECONCILIATION",
            "branch_id": b_id,
            "branch_short": b_short,
            "book": "CASH",
            "payment_method": "Cash",
            "category": cat_lbl,
            "particulars": part,
            "recorded_by": upd_nm or "Admin",
            "dr_code": dr_code,
            "cr_code": cr_code,
            "amount": abs_adj,
            "debit": debit_amt,
            "credit": credit_amt,
            "receipt_count": 1,
        })

    # Build daily branch envelope register for all days with branch drawer activity or reconciliation
    drawer_days = {}
    for e in atomic_events:
        if e["source"] in ("PAYMENT_IN", "BRANCH_EXPENSE") and e["branch_id"]:
            dkey = (e["lab_date"], e["branch_id"])
            dd = drawer_days.setdefault(dkey, {"cash_in": 0.0, "cash_out": 0.0, "online_in": 0.0, "date_label": e["date_label"], "branch_short": e["branch_short"]})
            if e["book"] == "CASH":
                dd["cash_in"] += e["credit"]
                dd["cash_out"] += e["debit"]
            else:
                dd["online_in"] += e["credit"]
    for (ld_str, b_id), (rec, env_nm, upd_nm) in rec_lookup.items():
        if (ld_str, b_id) not in drawer_days and (rec.adjustment_amount or rec.envelope_received or rec.adjustment_note):
            drawer_days[(ld_str, b_id)] = {
                "cash_in": 0.0,
                "cash_out": 0.0,
                "online_in": 0.0,
                "date_label": rec.lab_date.strftime("%d-%b-%Y"),
                "branch_short": branch_short_map.get(b_id, f"Branch #{b_id}"),
            }

    for (ld_str, b_id) in sorted(drawer_days.keys()):
        dd = drawer_days[(ld_str, b_id)]
        rec_tuple = rec_lookup.get((ld_str, b_id))
        rec_obj, env_nm, _ = rec_tuple if rec_tuple else (None, None, None)
        sys_net = round(dd["cash_in"] - dd["cash_out"], 2)
        adj = round(float(rec_obj.adjustment_amount or 0), 2) if rec_obj else 0.0
        act_net = round(sys_net + adj, 2)
        env_rcvd = bool(rec_obj.envelope_received) if rec_obj else False
        custody_status = (
            "Branch Float / Top-Up"
            if act_net < -0.005
            else ("Handed In to HQ" if env_rcvd else "Pending at Branch")
        )
        reconciliations_register.append({
            "lab_date": ld_str,
            "date_label": dd["date_label"],
            "branch_id": b_id,
            "branch_short": dd["branch_short"],
            "cash_in": round(dd["cash_in"], 2),
            "cash_out": round(dd["cash_out"], 2),
            "system_net_cash": sys_net,
            "adjustment_amount": adj,
            "actual_net_cash": act_net,
            "online_in": round(dd["online_in"], 2),
            "adjustment_note": (rec_obj.adjustment_note or "-") if rec_obj and rec_obj.adjustment_note else "-",
            "custody_status": custody_status,
            "envelope_received": env_rcvd,
            "envelope_received_at": to_local(rec_obj.envelope_received_at, "%d-%b-%Y %I:%M %p") if rec_obj and rec_obj.envelope_received_at else "-",
            "envelope_received_by": env_nm or ("Admin" if env_rcvd else "-"),
        })

    # -----------------------------------------------------------------
    # 5. Summary Totals (Opening Carried/Zero + Period Flows = Closing)
    # -----------------------------------------------------------------
    cash_in = round(sum(e["credit"] for e in atomic_events if e["book"] == "CASH"), 2)
    cash_out = round(sum(e["debit"] for e in atomic_events if e["book"] == "CASH"), 2)
    cash_period_net = round(cash_in - cash_out, 2)
    cash_closing = round(opening_cash + cash_period_net, 2)

    online_in = round(sum(e["credit"] for e in atomic_events if e["book"] == "ONLINE"), 2)
    online_out = round(sum(e["debit"] for e in atomic_events if e["book"] == "ONLINE"), 2)
    online_period_net = round(online_in - online_out, 2)
    online_closing = round(opening_online + online_period_net, 2)

    combined_in = round(cash_in + online_in, 2)
    combined_out = round(cash_out + online_out, 2)
    combined_period_net = round(combined_in - combined_out, 2)
    combined_closing = round(opening_combined + combined_period_net, 2)

    stmt_opening_bal = (
        opening_cash if mode_norm == "CASH"
        else (opening_online if mode_norm == "ONLINE" else opening_combined)
    )

    # -----------------------------------------------------------------
    # 6. Build Bank-Style Running Statement (DAILY vs DETAILED)
    # -----------------------------------------------------------------
    if gran_norm == "DAILY":
        raw_statement = [e for e in atomic_events if e["source"] != "PAYMENT_IN"]
        for _, r in daily_pt_bank_rollups.items():
            modes_list = sorted(r["modes"])
            mode_str = "/".join(modes_list) if modes_list else ("Cash" if r["book"] == "CASH" else "Online")
            sub_tags = []
            if r["initial_cnt"]:
                sub_tags.append(f"{r['initial_cnt']} Booking")
            if r["due_cnt"]:
                sub_tags.append(f"{r['due_cnt']} Due Clear")
            if r["held_cnt"]:
                sub_tags.append(f"{r['held_cnt']} Transfer Held")
            tag_str = f" ({', '.join(sub_tags)})" if sub_tags else ""
            book_word = "Cash" if r["book"] == "CASH" else "Bank/Online"
            particulars = f"Daily {book_word} Collections - {r['count']} receipt{'s' if r['count'] != 1 else ''}{tag_str}"
            asset_code = "1010" if r["book"] == "CASH" else "1020"
            raw_statement.append({
                "lab_date": r["lab_date"],
                "date_obj": r["date_obj"],
                "date_label": r["date_label"],
                "time_label": "Day Total",
                "sort_ts": f"{r['lab_date']}T08:00:00+05:00",
                "sort_order": 1,
                "ref_no": f"DAY-{r['date_obj'].strftime('%d%b').upper()}-B{r['branch_id']}-{'C' if r['book'] == 'CASH' else 'B'}",
                "source": "DAILY_COLLECTION",
                "branch_id": r["branch_id"],
                "branch_short": r["branch_short"],
                "book": r["book"],
                "payment_method": mode_str,
                "category": "Patient Collections",
                "particulars": particulars,
                "recorded_by": "Counter Summary",
                "dr_code": asset_code,
                "cr_code": "4010+",
                "debit": round(r["debit"], 2),
                "credit": round(r["credit"], 2),
                "receipt_count": r["count"],
            })
    else:
        raw_statement = list(atomic_events)

    statement_rows, statement_debits, statement_credits, running_bal = _build_running_statement(
        raw_statement, mode_norm, opening_balance=stmt_opening_bal
    )

    # -----------------------------------------------------------------
    # 7. Double-Entry Trial Balance & Per-Account Ledgers (T-Accounts)
    # -----------------------------------------------------------------
    acct_totals = {a["code"]: {"dr": 0.0, "cr": 0.0, "count": 0} for a in _CHART_OF_ACCOUNTS}
    for e in atomic_events:
        amt = e["amount"]
        d_c = e["dr_code"]
        c_c = e["cr_code"]
        if d_c in acct_totals:
            acct_totals[d_c]["dr"] += amt
            acct_totals[d_c]["count"] += 1
        if c_c in acct_totals:
            acct_totals[c_c]["cr"] += amt
            acct_totals[c_c]["count"] += 1

    if gran_norm == "DAILY":
        ledger_postings = [e for e in atomic_events if e["source"] != "PAYMENT_IN"]
        for _, r in daily_pt_ledger_rollups.items():
            net_in = round(r["net_in"], 2)
            if net_in == 0:
                continue
            abs_in = round(abs(net_in), 2)
            dr_code = r["asset_code"] if net_in > 0 else r["rev_code"]
            cr_code = r["rev_code"] if net_in > 0 else r["asset_code"]
            modes_list = sorted(r["modes"])
            mode_str = "/".join(modes_list) if modes_list else ("Cash" if r["book"] == "CASH" else "Online")
            ledger_postings.append({
                "lab_date": r["lab_date"],
                "date_label": r["date_label"],
                "sort_order": 1,
                "sort_ts": f"{r['lab_date']}T08:00:00+05:00",
                "ref_no": f"DAY-{r['date_obj'].strftime('%d%b').upper()}-B{r['branch_id']}-{r['rev_code']}-{'C' if r['book'] == 'CASH' else 'B'}",
                "branch_short": r["branch_short"],
                "payment_method": mode_str,
                "particulars": f"Daily {r['cat_lbl']} ({r['count']} receipt{'s' if r['count'] != 1 else ''})",
                "recorded_by": "Counter Summary",
                "dr_code": dr_code,
                "cr_code": cr_code,
                "amount": abs_in,
            })
    else:
        ledger_postings = list(atomic_events)

    ledger_postings.sort(key=lambda x: (x["lab_date"], x["sort_order"], x["sort_ts"], x["ref_no"]))

    trial_accounts = []
    account_ledgers = {}
    tb_total_debit = 0.0
    tb_total_credit = 0.0

    for meta in _CHART_OF_ACCOUNTS:
        code = meta["code"]
        tot = acct_totals[code]
        t_dr = round(tot["dr"], 2)
        t_cr = round(tot["cr"], 2)
        tb_total_debit += t_dr
        tb_total_credit += t_cr

        if code not in ("1010", "1020") and t_dr == 0 and t_cr == 0:
            continue

        if meta["normal"] == "DR":
            net = round(t_dr - t_cr, 2)
            closing_side = "Dr" if net >= 0 else "Cr"
            closing_bal = round(abs(net), 2)
        else:
            net_cr = round(t_cr - t_dr, 2)
            closing_side = "Cr" if net_cr >= 0 else "Dr"
            closing_bal = round(abs(net_cr), 2)

        trial_accounts.append({
            "code": code,
            "name": meta["name"],
            "type": meta["type"],
            "normal": meta["normal"],
            "total_debit": t_dr,
            "total_credit": t_cr,
            "closing_balance": closing_bal,
            "closing_side": closing_side,
            "txn_count": tot["count"],
        })

        acct_open_bal = 0.0
        if code == "1010":
            acct_open_bal = opening_cash
        elif code == "1020":
            acct_open_bal = opening_online

        lines = []
        acc_bal = round(acct_open_bal, 2)
        for p_row in ledger_postings:
            if p_row["dr_code"] != code and p_row["cr_code"] != code:
                continue
            is_dr = (p_row["dr_code"] == code)
            dr_v = round(p_row["amount"], 2) if is_dr else 0.0
            cr_v = round(p_row["amount"], 2) if not is_dr else 0.0
            contra_code = p_row["cr_code"] if is_dr else p_row["dr_code"]
            contra_name = _COA_MAP.get(contra_code, {}).get("name", contra_code)

            if meta["normal"] == "DR":
                acc_bal = round(acc_bal + dr_v - cr_v, 2)
                r_side = "Dr" if acc_bal >= 0 else "Cr"
            else:
                acc_bal = round(acc_bal + cr_v - dr_v, 2)
                r_side = "Cr" if acc_bal >= 0 else "Dr"

            lines.append({
                "lab_date": p_row["lab_date"],
                "date_label": p_row["date_label"],
                "ref_no": p_row["ref_no"],
                "branch_short": p_row["branch_short"],
                "contra_code": contra_code,
                "contra_account": f"{contra_code} - {contra_name}",
                "particulars": p_row["particulars"],
                "payment_method": p_row["payment_method"],
                "debit": dr_v,
                "credit": cr_v,
                "running_balance": round(abs(acc_bal), 2),
                "running_signed": acc_bal,
                "running_side": r_side,
            })

        if code in ("1010", "1020"):
            t_close_bal = round(abs(acc_bal), 2)
            t_close_side = "Dr" if acc_bal >= 0 else "Cr"
        else:
            t_close_bal = closing_bal
            t_close_side = closing_side

        account_ledgers[code] = {
            "code": code,
            "name": meta["name"],
            "type": meta["type"],
            "normal": meta["normal"],
            "opening_balance": round(acct_open_bal, 2),
            "total_debit": t_dr,
            "total_credit": t_cr,
            "closing_balance": t_close_bal,
            "closing_side": t_close_side,
            "entries": lines,
        }

    tb_total_debit = round(tb_total_debit, 2)
    tb_total_credit = round(tb_total_credit, 2)

    # -----------------------------------------------------------------
    # 8. Cash Custody (Envelopes Received at HQ vs Pending at Branches)
    # -----------------------------------------------------------------
    env_rcvd_rows = [r for r in reconciliations_register if r["envelope_received"]]
    env_pend_rows = [r for r in reconciliations_register if not r["envelope_received"]]
    env_pend_cash = round(sum(r["actual_net_cash"] for r in env_pend_rows), 2)
    env_pend_pos_cash = round(sum(r["actual_net_cash"] for r in env_pend_rows if r["actual_net_cash"] > 0), 2)
    env_deficit_rows = [r for r in reconciliations_register if r["actual_net_cash"] < -0.005]
    env_deficit_cash = round(sum(r["actual_net_cash"] for r in env_deficit_rows), 2)
    pend_dates = [datetime.strptime(r["lab_date"], "%Y-%m-%d").date() for r in env_pend_rows if r["actual_net_cash"] > 0]
    oldest_pending_days = max(0, (last_day - min(pend_dates)).days) if pend_dates else 0
    cash_custody = {
        "envelopes_total": len(reconciliations_register),
        "envelopes_received_count": len(env_rcvd_rows),
        "envelopes_pending_count": len(env_pend_rows),
        "envelopes_received_cash": round(sum(r["actual_net_cash"] for r in env_rcvd_rows), 2),
        "envelopes_pending_cash": env_pend_cash,
        "envelopes_pending_positive_cash": env_pend_pos_cash,
        "envelopes_deficit_cash": env_deficit_cash,
        "envelopes_deficit_count": len(env_deficit_rows),
        "hq_implied_vault_cash": round(cash_closing - env_pend_cash, 2),
        "oldest_pending_days": oldest_pending_days,
        "pending_envelopes": [
            {
                "lab_date": r["lab_date"],
                "date_label": r["date_label"],
                "branch_short": r["branch_short"],
                "actual_net_cash": r["actual_net_cash"],
                "custody_status": r["custody_status"],
            }
            for r in sorted(env_pend_rows, key=lambda x: (x["lab_date"], x["branch_id"]), reverse=True)
        ],
    }

    # -----------------------------------------------------------------
    # 9. Inter-Branch Receivables & Payables (Who Owes Whom)
    # -----------------------------------------------------------------
    ib_q = InterBranchSettlement.query.filter(
        or_(
            InterBranchSettlement.status == "Pending",
            (InterBranchSettlement.status == "Settled") & (InterBranchSettlement.created_at >= start_utc) & (InterBranchSettlement.created_at <= end_utc),
        )
    )
    if filter_bid:
        ib_q = ib_q.filter(
            or_(
                InterBranchSettlement.from_branch_id == filter_bid,
                InterBranchSettlement.to_branch_id == filter_bid,
            )
        )
    ib_rows = ib_q.order_by(InterBranchSettlement.created_at.desc(), InterBranchSettlement.id.desc()).all()

    ib_pending_total = 0.0
    ib_refunds_total = 0.0
    ib_held_total = 0.0
    ib_pending_count = 0
    pairwise_map = {}
    ib_items = []
    for st in ib_rows:
        amt = round(float(st.amount or 0), 2)
        from_nm = branch_short_map.get(st.from_branch_id, f"Branch #{st.from_branch_id}")
        to_nm = branch_short_map.get(st.to_branch_id, f"Branch #{st.to_branch_id}")
        etype_lbl = "Cross-Branch Refund" if st.entry_type == "CrossBranchRefund" else "Transfer Held Cash"
        if st.status == "Pending":
            ib_pending_total += amt
            ib_pending_count += 1
            if st.entry_type == "CrossBranchRefund":
                ib_refunds_total += amt
            else:
                ib_held_total += amt
            pkey = (st.from_branch_id, st.to_branch_id)
            pw_ent = pairwise_map.setdefault(pkey, {
                "from_branch_id": st.from_branch_id,
                "from_branch": from_nm,
                "to_branch_id": st.to_branch_id,
                "to_branch": to_nm,
                "amount": 0.0,
                "count": 0,
            })
            pw_ent["amount"] += amt
            pw_ent["count"] += 1

        ib_items.append({
            "id": st.id,
            "date_label": to_local(st.created_at, "%d-%b-%Y") if st.created_at else "-",
            "entry_type": etype_lbl,
            "booking_ref": f"B#{st.booking_id}" if st.booking_id else "-",
            "patient_name": st.patient_name or "-",
            "mr_no": st.mr_no or "-",
            "from_branch": from_nm,
            "to_branch": to_nm,
            "amount": amt,
            "status": st.status,
            "description": (st.description or "-").strip(),
        })

    # Net opposite-direction pairs (A->B vs B->A) into a single net balance
    netted_map = {}
    for v in pairwise_map.values():
        a, b = v["from_branch_id"], v["to_branch_id"]
        rev = pairwise_map.get((b, a))
        if rev is None:
            netted_map[(a, b)] = dict(v)
        elif (a, b) not in netted_map and (b, a) not in netted_map:
            diff = round(v["amount"] - rev["amount"], 2)
            base = dict(v if diff >= 0 else rev)
            base["amount"] = abs(diff)
            base["count"] = v["count"] + rev["count"]
            if base["amount"] > 0.005:
                netted_map[(base["from_branch_id"], base["to_branch_id"])] = base
    pairwise_map = netted_map
    ib_net_total = round(sum(x["amount"] for x in pairwise_map.values()), 2)

    inter_branch_summary = {
        "net_total": ib_net_total,
        "pending_count": ib_pending_count,
        "pending_total": round(ib_pending_total, 2),
        "pending_refunds_total": round(ib_refunds_total, 2),
        "pending_transfer_held_total": round(ib_held_total, 2),
        "pairwise_balances": [
            {**v, "amount": round(v["amount"], 2)}
            for v in sorted(pairwise_map.values(), key=lambda x: x["amount"], reverse=True)
        ],
        "items": ib_items,
    }

    # -----------------------------------------------------------------
    # 10. Audit Controls & Segregation-of-Duties Flags
    # -----------------------------------------------------------------
    audit_flags = []
    if cash_closing < -0.005:
        audit_flags.append({
            "severity": "high",
            "category": "Negative Cash Balance",
            "ref_no": "ACCT-1010",
            "date_label": last_day.strftime("%d-%b-%Y"),
            "branch_short": branch_short_map.get(filter_bid, "Consolidated") if filter_bid else "Consolidated",
            "amount": cash_closing,
            "detail": f"Cash-in-Hand (1010) shows {cash_closing:,.0f}. Opening cash or Owner Cash-In funding source has not been recorded for cash outflows.",
        })

    for exp_item in branch_expenses_register:
        if exp_item["paid_to"] and exp_item["paid_to"] != "-" and _names_similar(exp_item["paid_to"], exp_item["recorded_by"]):
            audit_flags.append({
                "severity": "warning",
                "category": "Self / Similar-Name Payment",
                "ref_no": exp_item["ref_no"],
                "date_label": exp_item["date_label"],
                "branch_short": exp_item["branch_short"],
                "amount": exp_item["amount"],
                "detail": f"{exp_item['expense_head']} recorded by '{exp_item['recorded_by']}' with Paid To '{exp_item['paid_to']}'. Recommend independent secondary review.",
            })

    # Self-approved refunds in period
    InitU = aliased(User)
    AppU = aliased(User)
    sref_q = (
        db.session.query(BookingRefundLog, InitU.name.label("init_nm"), AppU.name.label("app_nm"))
        .outerjoin(InitU, InitU.id == BookingRefundLog.initiated_by_user_id)
        .outerjoin(AppU, AppU.id == BookingRefundLog.approved_by_user_id)
        .filter(
            BookingRefundLog.created_at >= start_utc,
            BookingRefundLog.created_at <= end_utc,
            BookingRefundLog.initiated_by_user_id != None,
            BookingRefundLog.approved_by_user_id != None,
            BookingRefundLog.initiated_by_user_id == BookingRefundLog.approved_by_user_id,
        )
    )
    if filter_bid:
        sref_q = sref_q.filter(BookingRefundLog.branch_id == filter_bid)
    for rlog, init_nm, app_nm in sref_q.all():
        audit_flags.append({
            "severity": "warning",
            "category": "Self-Approved Refund",
            "ref_no": f"REF-{rlog.id}",
            "date_label": to_local(rlog.created_at, "%d-%b-%Y") if rlog.created_at else "-",
            "branch_short": branch_short_map.get(rlog.branch_id, f"Branch #{rlog.branch_id}"),
            "amount": round(float(rlog.refund_amount or 0), 2),
            "detail": f"Refund for B#{rlog.booking_id} ({rlog.patient_name or '-'}) was both initiated and approved by {app_nm or init_nm or 'same user'}.",
        })

    # Self-approved overtime in period
    OtCreU = aliased(User)
    ot_q = (
        db.session.query(EmployeeOvertimeLog, Employee.name.label("emp_nm"), OtCreU.name.label("cre_nm"))
        .outerjoin(Employee, Employee.id == EmployeeOvertimeLog.employee_id)
        .outerjoin(OtCreU, OtCreU.id == EmployeeOvertimeLog.created_by)
        .filter(
            EmployeeOvertimeLog.is_deleted == False,
            EmployeeOvertimeLog.work_date >= first_day,
            EmployeeOvertimeLog.work_date <= last_day,
            EmployeeOvertimeLog.created_by != None,
            EmployeeOvertimeLog.reviewed_by != None,
            EmployeeOvertimeLog.created_by == EmployeeOvertimeLog.reviewed_by,
        )
    )
    if filter_bid:
        ot_q = ot_q.filter(EmployeeOvertimeLog.branch_id == filter_bid)
    for ot_obj, emp_nm, cre_nm in ot_q.all():
        audit_flags.append({
            "severity": "warning",
            "category": "Self-Reviewed Overtime",
            "ref_no": f"OT-{ot_obj.id}",
            "date_label": ot_obj.work_date.strftime("%d-%b-%Y") if ot_obj.work_date else "-",
            "branch_short": branch_short_map.get(ot_obj.branch_id, f"Branch #{ot_obj.branch_id}"),
            "amount": round(float(ot_obj.amount or 0), 2),
            "detail": f"Overtime for {emp_nm or 'Employee'} was both logged and reviewed by {cre_nm or 'same user'}.",
        })

    if cash_custody["envelopes_pending_count"] > 0:
        old_days = int(cash_custody.get("oldest_pending_days") or 0)
        env_sev = "warning" if old_days >= 3 else "info"
        age_txt = f" (oldest: {old_days}d)" if old_days > 0 else ""
        audit_flags.append({
            "severity": env_sev,
            "category": "Uncollected Cash Envelopes",
            "ref_no": "ENV-PENDING",
            "date_label": last_day.strftime("%d-%b-%Y"),
            "branch_short": branch_short_map.get(filter_bid, "All Branches") if filter_bid else "All Branches",
            "amount": cash_custody["envelopes_pending_cash"],
            "detail": f"{cash_custody['envelopes_pending_count']} daily cash envelope(s) totaling Rs. {cash_custody['envelopes_pending_cash']:,.0f} not yet marked received at HQ{age_txt}.",
        })

    # Duplicate Same-Day Payroll check
    payroll_buckets = {}
    for ev in atomic_events:
        if ev["source"] == "ADMIN_ENTRY" and ev.get("entry_type") != "CASH_IN":
            txt_p = f"{ev.get('category') or ''} {ev.get('particulars') or ''}".lower()
            if "salary" in txt_p or "payroll" in txt_p:
                pkey = (ev["date_label"], round(float(ev["debit"] or 0), 2))
                payroll_buckets.setdefault(pkey, []).append(ev)
    for (pdate, pamt), pgrp in payroll_buckets.items():
        if len(pgrp) >= 2 and pamt > 0:
            refs = ", ".join(x["ref_no"] for x in pgrp)
            audit_flags.append({
                "severity": "warning",
                "category": "Duplicate Same-Day Payroll",
                "ref_no": pgrp[0]["ref_no"],
                "date_label": pdate,
                "branch_short": pgrp[0]["branch_short"],
                "amount": round(pamt * len(pgrp), 2),
                "detail": f"{len(pgrp)} identical payroll payouts of Rs. {pamt:,.0f} recorded on {pdate} ({refs}). Verify intended month attribution.",
            })

    # Large Cash Payout check when bank funds are available
    if online_closing >= 50000:
        for ev in atomic_events:
            if ev["source"] == "ADMIN_ENTRY" and ev.get("entry_type") != "CASH_IN" and ev["book"] == "CASH" and float(ev["debit"] or 0) >= 50000:
                audit_flags.append({
                    "severity": "info",
                    "category": "Large Cash Payout",
                    "ref_no": ev["ref_no"],
                    "date_label": ev["date_label"],
                    "branch_short": ev["branch_short"],
                    "amount": round(float(ev["debit"] or 0), 2),
                    "detail": f"Rs. {float(ev['debit'] or 0):,.0f} paid in physical Cash while Bank balance held Rs. {online_closing:,.0f}. Consider bank transfer for large payouts.",
                })

    # Voided / Deleted Vouchers Register (explains voucher ID gaps)
    voided_vouchers = []
    del_exp_q = (
        db.session.query(Expenses, Expense_head.name.label("head_name"))
        .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
        .filter(
            Expenses.is_deleted == True,
            Expenses.created_at >= start_utc,
            Expenses.created_at <= end_utc,
        )
    )
    if filter_bid:
        del_exp_q = del_exp_q.filter(Expenses.branch_id == filter_bid)
    for dexp, dhead in del_exp_q.order_by(Expenses.id.asc()).all():
        d_ld = _utc_to_lab_date(dexp.created_at)
        voided_vouchers.append({
            "ref_no": f"EXP-{dexp.id}",
            "date_label": d_ld.strftime("%d-%b-%Y") if d_ld else "-",
            "branch_short": branch_short_map.get(dexp.branch_id, f"Branch #{dexp.branch_id}"),
            "category": dhead or "Branch Expense",
            "amount": round(float(dexp.amount or 0), 2),
            "detail": (dexp.description or dexp.paid_to or "Deleted / Voided").strip(),
        })

    del_hq_q = AdminFinancialEntry.query.filter(
        AdminFinancialEntry.is_deleted == True,
        AdminFinancialEntry.entry_date >= first_day,
        AdminFinancialEntry.entry_date <= last_day,
    )
    if filter_bid:
        del_hq_q = del_hq_q.filter(AdminFinancialEntry.branch_id == filter_bid)
    for dhq in del_hq_q.order_by(AdminFinancialEntry.id.asc()).all():
        voided_vouchers.append({
            "ref_no": f"HQ-{dhq.id}",
            "date_label": dhq.entry_date.strftime("%d-%b-%Y") if dhq.entry_date else "-",
            "branch_short": branch_short_map.get(dhq.branch_id, f"Branch #{dhq.branch_id}") if dhq.branch_id else "Head Office",
            "category": dhq.category or "HQ Entry",
            "amount": round(float(dhq.amount or 0), 2),
            "detail": (dhq.description or "Deleted / Voided").strip(),
        })

    ledger_payload = {
        "month": norm_month,
        "month_label": period_label,
        "period_label": period_label,
        "from_date": first_str,
        "to_date": last_str,
        "is_custom_range": is_custom_range,
        "branch_id": filter_bid,
        "account_mode": mode_norm,
        "granularity": gran_norm,
        "opening_mode": open_mode,
        "opening_balance": stmt_opening_bal,
        "summary": {
            "opening_balance": stmt_opening_bal,
            "opening_cash": opening_cash,
            "opening_online": opening_online,
            "opening_combined": opening_combined,
            "cash_in": cash_in,
            "cash_out": cash_out,
            "cash_period_net": cash_period_net,
            "cash_closing": cash_closing,
            "online_in": online_in,
            "online_out": online_out,
            "online_period_net": online_period_net,
            "online_closing": online_closing,
            "combined_in": combined_in,
            "combined_out": combined_out,
            "combined_period_net": combined_period_net,
            "combined_closing": combined_closing,
            "negative_cash_warning": cash_closing < -0.005,
            "statement_opening_balance": stmt_opening_bal,
            "statement_total_debits": statement_debits,
            "statement_total_credits": statement_credits,
            "statement_closing_balance": running_bal,
            "statement_row_count": len(statement_rows),
            "atomic_event_count": len(atomic_events),
        },
        "statement_rows": statement_rows,
        "trial_balance": {
            "accounts": trial_accounts,
            "total_debit": tb_total_debit,
            "total_credit": tb_total_credit,
            "is_balanced": abs(tb_total_debit - tb_total_credit) < 0.01,
        },
        "account_ledgers": account_ledgers,
        "cash_custody": cash_custody,
        "inter_branch_summary": inter_branch_summary,
        "audit_flags": audit_flags,
        "voided_vouchers": voided_vouchers,
    }

    extras = {
        "first_day": first_day,
        "last_day": last_day,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "filter_bid": filter_bid,
        "branch_map": branch_map,
        "branch_short_map": branch_short_map,
        "atomic_events": atomic_events,
        "raw_statement": raw_statement,
        "branch_expenses_register": branch_expenses_register,
        "hq_entries_register": hq_entries_register,
        "reconciliations_register": reconciliations_register,
    }
    return ledger_payload, extras


def get_financial_accounting_ledger(month_str=None, branch_id=None, account_mode="ALL", granularity="DAILY", from_date_str=None, to_date_str=None, opening_mode="CARRY_FORWARD"):
    """
    Returns an auditor-grade Cash-Basis Bank-Style Running Statement and balanced
    Double-Entry Trial Balance + Per-Account T-Account Ledgers, Cash Custody,
    Inter-Branch Settlements, and Audit Control Flags for the selected scope.
    """
    try:
        ledger_payload, _ = _compute_accounting_core(
            month_str=month_str,
            branch_id=branch_id,
            account_mode=account_mode,
            granularity=granularity,
            from_date_str=from_date_str,
            to_date_str=to_date_str,
            opening_mode=opening_mode,
        )
        return ledger_payload, 200
    except Exception as e:
        print("Error in get_financial_accounting_ledger:", e)
        return {"error": str(e)}, 500


def get_total_accounting_report(month_str=None, branch_id=None, from_date_str=None, to_date_str=None, granularity="DAILY", opening_mode="CARRY_FORWARD"):
    """
    Builds the Complete Chartered-Accountant / Auditor Accounting Binder for the selected
    date range (or month) & branch scope in a single unified response.
    """
    try:
        from app.models.test_booking import TestBooking, BookingRefundLog
        from app.models.test_booking_details import TestBookingDetails
        from app.models.test_registration import Test_registration
        from sqlalchemy import func, or_

        combined_ledger, ex = _compute_accounting_core(
            month_str=month_str,
            branch_id=branch_id,
            account_mode="ALL",
            granularity=granularity,
            from_date_str=from_date_str,
            to_date_str=to_date_str,
            opening_mode=opening_mode,
        )

        first_day = ex["first_day"]
        last_day = ex["last_day"]
        start_utc = ex["start_utc"]
        end_utc = ex["end_utc"]
        filter_bid = ex["filter_bid"]
        branch_map = ex["branch_map"]
        branch_short_map = ex["branch_short_map"]
        atomic_events = ex["atomic_events"]
        raw_statement = ex["raw_statement"]
        s_sum = combined_ledger["summary"]

        # 1. Dedicated Cash Book (1010) and Bank Book (1020) starting from real Opening Balances
        cash_rows, cash_dr, cash_cr, cash_close = _build_running_statement(
            raw_statement, "CASH", opening_balance=s_sum["opening_cash"]
        )
        bank_rows, bank_dr, bank_cr, bank_close = _build_running_statement(
            raw_statement, "ONLINE", opening_balance=s_sum["opening_online"]
        )

        # 2. Billing & Receivables Memo for exact window
        bk_memo_q = db.session.query(
            func.count(TestBooking.id),
            func.coalesce(func.sum(TestBooking.total_amount), 0),
            func.coalesce(func.sum(TestBooking.discount_value), 0),
            func.coalesce(func.sum(TestBooking.due_amount), 0),
        ).filter(
            TestBooking.create_at >= start_utc,
            TestBooking.create_at <= end_utc,
            or_(TestBooking.is_transferred_in == False, TestBooking.is_transferred_in == None),
        )
        if filter_bid:
            bk_memo_q = bk_memo_q.filter(TestBooking.branch_id == filter_bid)
        bk_cnt, bk_gross, bk_disc, bk_dues = bk_memo_q.first() or (0, 0, 0, 0)
        bk_cnt_i = int(bk_cnt or 0)
        gross_billed_f = round(float(bk_gross or 0), 2)
        discounts_f = round(float(bk_disc or 0), 2)
        open_dues_f = round(float(bk_dues or 0), 2)
        net_billable = round(max(0.0, gross_billed_f - discounts_f), 2)
        billing_memo = {
            "bookings_count": bk_cnt_i,
            "gross_billed": gross_billed_f,
            "patient_discounts": discounts_f,
            "net_billable": net_billable,
            "open_dues": open_dues_f,
            "discount_rate_pct": round((discounts_f / gross_billed_f) * 100.0, 1) if gross_billed_f > 0 else 0.0,
            "collection_efficiency_pct": round(((net_billable - open_dues_f) / net_billable) * 100.0, 1) if net_billable > 0 else 0.0,
            "avg_ticket_size": round(net_billable / bk_cnt_i, 2) if bk_cnt_i > 0 else 0.0,
        }

        # 3. Cash-Basis Income Statement (P&L) & Branch-Wise Breakdown & Expense Schedule
        inc = {
            "initial_cash": 0.0, "initial_online": 0.0,
            "due_clearance_cash": 0.0, "due_clearance_online": 0.0,
            "transfer_held_cash": 0.0, "transfer_held_online": 0.0,
            "hq_cash_in_cash": 0.0, "hq_cash_in_online": 0.0,
            "drawer_overages": 0.0,
            "branch_op_expenses": 0.0, "referral_commissions": 0.0, "patient_refunds": 0.0,
            "employee_advances": 0.0,
            "branch_cash_expenses": 0.0, "branch_online_expenses": 0.0,
            "hq_expenses_cash": 0.0, "hq_expenses_online": 0.0,
            "drawer_shortages": 0.0,
        }

        branch_perf = {}
        for br_id, br_short in branch_short_map.items():
            if filter_bid and br_id != filter_bid:
                continue
            branch_perf[br_id] = {
                "branch_id": br_id,
                "branch_name": br_short,
                "cash_in": 0.0,
                "online_in": 0.0,
                "total_in": 0.0,
                "cash_out": 0.0,
                "online_out": 0.0,
                "total_out": 0.0,
                "adjustments": 0.0,
                "net_cash": 0.0,
                "net_online": 0.0,
                "combined_net": 0.0,
                "envelopes_received": 0,
                "envelopes_total": 0,
            }

        if not filter_bid:
            branch_perf[0] = {
                "branch_id": 0, "branch_name": "Head Office",
                "cash_in": 0.0, "online_in": 0.0, "total_in": 0.0,
                "cash_out": 0.0, "online_out": 0.0, "total_out": 0.0,
                "adjustments": 0.0, "net_cash": 0.0, "net_online": 0.0,
                "combined_net": 0.0, "envelopes_received": 0, "envelopes_total": 0,
            }

        exp_sched_map = {}  # (scope_type, cat_name) -> {scope_type, category, count, cash_amount, online_amount, total_amount}

        for e in atomic_events:
            net_cash_delta = round(float(e["credit"]) - float(e["debit"]), 2)
            b_id = e["branch_id"] or (0 if 0 in branch_perf else None)
            is_cash = (e["book"] == "CASH")

            if b_id is not None and b_id in branch_perf:
                bp = branch_perf[b_id]
                if e["source"] == "RECONCILIATION":
                    bp["adjustments"] += net_cash_delta
                    bp["net_cash"] += net_cash_delta
                else:
                    if is_cash:
                        bp["cash_in"] += e["credit"]
                        bp["cash_out"] += e["debit"]
                        bp["net_cash"] += net_cash_delta
                    else:
                        bp["online_in"] += e["credit"]
                        bp["online_out"] += e["debit"]
                        bp["net_online"] += net_cash_delta

            if e["source"] == "PAYMENT_IN":
                txn_t = e.get("txn_type", "Initial")
                if txn_t == "DueClearance":
                    inc["due_clearance_cash" if is_cash else "due_clearance_online"] += net_cash_delta
                elif txn_t == "TransferOut_Held":
                    inc["transfer_held_cash" if is_cash else "transfer_held_online"] += net_cash_delta
                else:
                    inc["initial_cash" if is_cash else "initial_online"] += net_cash_delta
            elif e["source"] == "BRANCH_EXPENSE":
                out_amt = round(float(e["debit"]) - float(e["credit"]), 2)
                inc["branch_cash_expenses" if is_cash else "branch_online_expenses"] += out_amt
                if e["dr_code"] == "4090":
                    inc["patient_refunds"] += out_amt
                elif e["dr_code"] == "1100":
                    inc["employee_advances"] += out_amt
                elif e["dr_code"] == "5020":
                    inc["referral_commissions"] += out_amt
                else:
                    inc["branch_op_expenses"] += out_amt
                ekey = (e.get("branch_short") or "Branch", e["category"])
                es = exp_sched_map.setdefault(ekey, {"scope_type": e.get("branch_short") or "Branch", "category": e["category"], "count": 0, "cash_amount": 0.0, "online_amount": 0.0, "total_amount": 0.0})
                es["count"] += 1
                if is_cash:
                    es["cash_amount"] += out_amt
                else:
                    es["online_amount"] += out_amt
                es["total_amount"] += out_amt
            elif e["source"] == "ADMIN_ENTRY":
                if e.get("entry_type") == "CASH_IN":
                    inc["hq_cash_in_cash" if is_cash else "hq_cash_in_online"] += net_cash_delta
                else:
                    out_amt = round(float(e["debit"]) - float(e["credit"]), 2)
                    inc["hq_expenses_cash" if is_cash else "hq_expenses_online"] += out_amt
                    rcat = e.get("raw_category") or e["category"]
                    scope_lbl = e.get("branch_short") or "Head Office"
                    ekey = (scope_lbl, rcat)
                    es = exp_sched_map.setdefault(ekey, {"scope_type": scope_lbl, "category": rcat, "count": 0, "cash_amount": 0.0, "online_amount": 0.0, "total_amount": 0.0})
                    es["count"] += 1
                    if is_cash:
                        es["cash_amount"] += out_amt
                    else:
                        es["online_amount"] += out_amt
                    es["total_amount"] += out_amt
            elif e["source"] == "RECONCILIATION":
                if net_cash_delta >= 0:
                    inc["drawer_overages"] += net_cash_delta
                else:
                    inc["drawer_shortages"] += abs(net_cash_delta)

        for rrec in ex["reconciliations_register"]:
            bp = branch_perf.get(rrec["branch_id"])
            if bp:
                bp["envelopes_total"] += 1
                if rrec["envelope_received"]:
                    bp["envelopes_received"] += 1

        branch_summary = []
        for bp in sorted(branch_perf.values(), key=lambda x: x["branch_id"]):
            t_in = round(bp["cash_in"] + bp["online_in"], 2)
            t_out = round(bp["cash_out"] + bp["online_out"], 2)
            comb_net = round(bp["net_cash"] + bp["net_online"], 2)
            if t_in == 0 and t_out == 0 and bp["adjustments"] == 0 and bp["envelopes_total"] == 0:
                continue
            branch_summary.append({
                "branch_id": bp["branch_id"],
                "branch_name": bp["branch_name"],
                "cash_in": round(bp["cash_in"], 2),
                "online_in": round(bp["online_in"], 2),
                "total_in": t_in,
                "cash_out": round(bp["cash_out"], 2),
                "online_out": round(bp["online_out"], 2),
                "total_out": t_out,
                "adjustments": round(bp["adjustments"], 2),
                "net_cash": round(bp["net_cash"], 2),
                "net_online": round(bp["net_online"], 2),
                "combined_net": comb_net,
                "envelopes_received": bp["envelopes_received"],
                "envelopes_total": bp["envelopes_total"],
            })

        branch_total_rev = round(
            inc["initial_cash"] + inc["initial_online"]
            + inc["due_clearance_cash"] + inc["due_clearance_online"]
            + inc["transfer_held_cash"] + inc["transfer_held_online"],
            2,
        )
        hq_cash_in_total = round(inc["hq_cash_in_cash"] + inc["hq_cash_in_online"], 2)
        gross_receipts = round(branch_total_rev + hq_cash_in_total + inc["drawer_overages"], 2)

        branch_total_exp = round(inc["branch_cash_expenses"] + inc["branch_online_expenses"], 2)
        hq_expenses_total = round(inc["hq_expenses_cash"] + inc["hq_expenses_online"], 2)
        gross_payments = round(branch_total_exp + hq_expenses_total + inc["drawer_shortages"], 2)

        net_surplus = round(gross_receipts - gross_payments, 2)
        period_booking_receipts = round(
            inc["initial_cash"] + inc["initial_online"]
            + inc["due_clearance_cash"] + inc["due_clearance_online"],
            2,
        )
        billing_memo["period_booking_receipts"] = period_booking_receipts
        billing_memo["period_cash_collection_pct"] = round((period_booking_receipts / net_billable) * 100.0, 1) if net_billable > 0 else 0.0

        income_statement = {
            **{k: round(v, 2) for k, v in inc.items()},
            "branch_total_revenue": branch_total_rev,
            "hq_cash_in_total": hq_cash_in_total,
            "gross_receipts": gross_receipts,
            "branch_total_expenses": branch_total_exp,
            "hq_expenses_total": hq_expenses_total,
            "gross_payments": gross_payments,
            "net_surplus_deficit": net_surplus,
            "profit_margin_pct": round((net_surplus / gross_receipts) * 100.0, 1) if gross_receipts > 0 else 0.0,
            "expense_ratio_pct": round((gross_payments / gross_receipts) * 100.0, 1) if gross_receipts > 0 else 0.0,
        }

        sched_total = sum(v["total_amount"] for v in exp_sched_map.values())
        expense_schedule = [
            {
                "scope_type": v["scope_type"],
                "category": v["category"],
                "count": v["count"],
                "cash_amount": round(v["cash_amount"], 2),
                "online_amount": round(v["online_amount"], 2),
                "total_amount": round(v["total_amount"], 2),
                "pct_of_total": round((v["total_amount"] / sched_total) * 100.0, 1) if sched_total > 0 else 0.0,
            }
            for v in sorted(exp_sched_map.values(), key=lambda x: x["total_amount"], reverse=True)
        ]

        # 4. Non-Cash (Online / Card) Patient Receipts Audit Register for exact window
        CollectorU = aliased(User)
        CreatorU = aliased(User)
        op_q = (
            db.session.query(
                PaymentTransaction,
                TestBooking,
                CollectorU.name.label("collected_by_name"),
                CreatorU.name.label("booking_created_by_name"),
            )
            .outerjoin(TestBooking, TestBooking.id == PaymentTransaction.booking_id)
            .outerjoin(CollectorU, CollectorU.id == PaymentTransaction.created_by)
            .outerjoin(CreatorU, CreatorU.id == TestBooking.create_by)
            .filter(
                PaymentTransaction.direction == "IN",
                PaymentTransaction.payment_type != "Cash",
                PaymentTransaction.payment_date >= start_utc,
                PaymentTransaction.payment_date <= end_utc,
            )
            .order_by(PaymentTransaction.payment_date.asc(), PaymentTransaction.id.asc())
        )
        if filter_bid:
            op_q = op_q.filter(PaymentTransaction.branch_id == filter_bid)
        op_raw = op_q.all()
        op_bids = {pt.booking_id for pt, bk, _, _ in op_raw if pt.booking_id}
        op_missing_bids = {pt.booking_id for pt, bk, _, _ in op_raw if pt.booking_id and bk is None}

        tests_by_bk = {}
        if op_bids:
            for bid, tname in (
                db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(op_bids))
                .all()
            ):
                tests_by_bk.setdefault(bid, []).append(tname)

        op_refund_map = {}
        if op_missing_bids:
            for rlog in BookingRefundLog.query.filter(BookingRefundLog.booking_id.in_(op_missing_bids)).all():
                op_refund_map[rlog.booking_id] = rlog

        online_receipts_register = []
        for pt, bk, coll_nm, cre_nm in op_raw:
            ld = _utc_to_lab_date(pt.payment_date)
            if not ld or ld < first_day or ld > last_day:
                continue
            amt = round(float(pt.amount or 0), 2)
            if amt == 0:
                continue
            if bk is not None:
                disp_id = bk.display_id or bk.id
                pat_nm = bk.patient_name or "-"
                mr = bk.mr_no or "-"
                tests_s = ", ".join(tests_by_bk.get(bk.id, [])) or "-"
                created_by_s = cre_nm or coll_nm or "Staff"
                is_ref = False
            elif pt.booking_id in op_refund_map:
                rlog = op_refund_map[pt.booking_id]
                disp_id = pt.booking_id
                pat_nm = rlog.patient_name or "-"
                mr = rlog.mr_no or "-"
                tests_s = rlog.tests_summary or "-"
                created_by_s = rlog.booking_created_by_name or coll_nm or "Staff"
                is_ref = True
            else:
                disp_id = pt.booking_id
                pat_nm = "Booking Record Removed"
                mr = "-"
                tests_s = "-"
                created_by_s = coll_nm or "Staff"
                is_ref = False

            online_receipts_register.append({
                "date_label": ld.strftime("%d-%b-%Y"),
                "payment_time": to_local(pt.payment_date, "%d-%b-%Y %I:%M %p") if pt.payment_date else "-",
                "ref_no": f"PT-{pt.id}",
                "booking_ref": f"#{disp_id}" if disp_id else "-",
                "mr_no": mr,
                "patient_name": pat_nm,
                "tests_summary": tests_s,
                "branch_short": branch_short_map.get(pt.branch_id, f"Branch #{pt.branch_id}"),
                "payment_type": pt.payment_type or "Online",
                "transaction_type": pt.transaction_type or "Initial",
                "collected_by": coll_nm or created_by_s,
                "amount": amt,
                "is_refunded": is_ref,
            })

        return {
            "month": combined_ledger["month"],
            "period_label": combined_ledger["period_label"],
            "from_date": combined_ledger["from_date"],
            "to_date": combined_ledger["to_date"],
            "is_custom_range": combined_ledger["is_custom_range"],
            "opening_mode": combined_ledger["opening_mode"],
            "branch_id": filter_bid,
            "branch_label": branch_map.get(filter_bid, f"Branch #{filter_bid}") if filter_bid else "All Branches (Consolidated)",
            "granularity": combined_ledger["granularity"],
            "summary": combined_ledger["summary"],
            "income_statement": income_statement,
            "billing_memo": billing_memo,
            "branch_summary": branch_summary,
            "trial_balance": combined_ledger["trial_balance"],
            "expense_schedule": expense_schedule,
            "cash_custody": combined_ledger["cash_custody"],
            "inter_branch_summary": combined_ledger["inter_branch_summary"],
            "audit_flags": combined_ledger["audit_flags"],
            "voided_vouchers": combined_ledger.get("voided_vouchers", []),
            "cash_book": {
                "opening_balance": s_sum["opening_cash"],
                "total_debits": cash_dr,
                "total_credits": cash_cr,
                "closing_balance": cash_close,
                "rows": cash_rows,
            },
            "bank_book": {
                "opening_balance": s_sum["opening_online"],
                "total_debits": bank_dr,
                "total_credits": bank_cr,
                "closing_balance": bank_close,
                "rows": bank_rows,
            },
            "combined_statement": {
                "opening_balance": s_sum["opening_combined"],
                "total_debits": combined_ledger["summary"]["statement_total_debits"],
                "total_credits": combined_ledger["summary"]["statement_total_credits"],
                "closing_balance": combined_ledger["summary"]["statement_closing_balance"],
                "rows": combined_ledger["statement_rows"],
            },
            "branch_expenses_register": ex["branch_expenses_register"],
            "hq_entries_register": ex["hq_entries_register"],
            "reconciliations_register": ex["reconciliations_register"],
            "online_receipts_register": online_receipts_register,
            "account_ledgers": combined_ledger["account_ledgers"],
        }, 200
    except Exception as e:
        print("Error in get_total_accounting_report:", e)
        return {"error": str(e)}, 500


