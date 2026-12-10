import calendar
import json
import uuid
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy.orm import aliased

from app.extensions import db
from app.utils.timezone import to_local
from app.models.branch import Branch
from app.models.user import User
from app.models.expenses import Expenses, PaymentTransaction
from app.models.expense_head import Expense_head
from app.models.financials import AdminFinancialEntry
from app.models.payroll import (
    Employee,
    SalaryIncrementLog,
    PayrollIssuance,
    PayrollIssuanceItem,
    EmployeeOvertimeLog,
)
from sqlalchemy import or_, func


LOCAL_TZ = ZoneInfo("Asia/Karachi")


def _short_branch(name, fallback="Branch"):
    if not name:
        return fallback
    return name.replace(" Branch", "").strip()


def _suggest_salary_period():
    """
    Because salaries are typically paid around the 4th-5th for the previous month,
    if today is day 1..12 we suggest the previous month (e.g. on Dec 5 -> 'November 2026');
    otherwise we suggest the current month. Admin can always edit the label freely.
    """
    now_loc = datetime.now(LOCAL_TZ)
    today = now_loc.date()
    if today.day <= 12:
        prev_last = today.replace(day=1) - timedelta(days=1)
        return prev_last.strftime("%Y-%m"), prev_last.strftime("%B %Y")
    return today.strftime("%Y-%m"), today.strftime("%B %Y")


def _fetch_unsettled_advances_by_employee():
    """
    Returns dict[employee_id] -> (list_of_advance_dicts, list_of_expense_orm_objects)
    for ALL non-deleted Employee Salary Advances that have NOT yet been deducted
    in any issued salary payout (payroll_issuance_id IS NULL).
    """
    CreatorU = aliased(User)
    rows = (
        db.session.query(
            Expenses,
            CreatorU.name.label("issued_by_name"),
            Branch.branch_name.label("exp_branch_name"),
        )
        .outerjoin(CreatorU, CreatorU.id == Expenses.created_by)
        .outerjoin(Branch, Branch.id == Expenses.branch_id)
        .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
        .filter(
            Expenses.is_deleted == False,
            Expenses.employee_id.isnot(None),
            Expenses.payroll_issuance_id.is_(None),
            or_(Expenses.employee_expense_type.is_(None), Expenses.employee_expense_type == "ADVANCE"),
            ~func.lower(func.coalesce(Expense_head.name, "")).like("%overtime%"),
        )
        .order_by(Expenses.created_at.asc(), Expenses.id.asc())
        .all()
    )

    adv_dict_map = {}
    adv_orm_map = {}
    for exp, issued_by_nm, exp_bname in rows:
        adv_dict_map.setdefault(exp.employee_id, []).append({
            "expense_id": exp.id,
            "amount": round(float(exp.amount or 0), 2),
            "date_time": to_local(exp.created_at, "%d-%b-%Y %I:%M %p") if exp.created_at else "-",
            "date_only": to_local(exp.created_at, "%d-%b-%Y") if exp.created_at else "-",
            "time_only": to_local(exp.created_at, "%I:%M %p") if exp.created_at else "",
            "issued_by": issued_by_nm or "Counter Staff",
            "approved_by": exp.approved_by or "",
            "branch_name": _short_branch(exp_bname, f"Branch #{exp.branch_id}"),
            "payment_method": exp.payment_method or "Cash",
            "description": (exp.description or "").strip(),
            "ref_no": (exp.ref_no or "").strip(),
        })
        adv_orm_map.setdefault(exp.employee_id, []).append(exp)
    return adv_dict_map, adv_orm_map


def _fetch_cycle_overtime_by_employee():
    """
    Returns:
      - accrued_dict_map[emp_id]: unsettled PAYROLL_ACCRUED overtime entries (ADDED to dispatchable salary)
      - accrued_orm_map[emp_id]: ORM objects to stamp when payroll is issued
      - cash_ot_map[emp_id]: recent (last 31 days) CASH_EXPENSE overtime entries (informational only — already paid in cash!)
    """
    CreatorU = aliased(User)
    cutoff_31d = datetime.now(timezone.utc) - timedelta(days=31)
    rows = (
        db.session.query(
            EmployeeOvertimeLog,
            CreatorU.name.label("created_by_name"),
            Branch.branch_name.label("ot_branch_name"),
        )
        .outerjoin(CreatorU, CreatorU.id == EmployeeOvertimeLog.created_by)
        .outerjoin(Branch, Branch.id == EmployeeOvertimeLog.branch_id)
        .filter(
            EmployeeOvertimeLog.is_deleted == False,
            or_(
                (
                    (EmployeeOvertimeLog.payout_mode == "PAYROLL_ACCRUED")
                    & (EmployeeOvertimeLog.payroll_issuance_id.is_(None))
                    & (EmployeeOvertimeLog.approval_status == "APPROVED")
                ),
                (
                    (EmployeeOvertimeLog.payout_mode == "CASH_EXPENSE")
                    & (EmployeeOvertimeLog.created_at >= cutoff_31d)
                    & (EmployeeOvertimeLog.approval_status != "REJECTED")
                ),
            ),
        )
        .order_by(EmployeeOvertimeLog.work_date.asc(), EmployeeOvertimeLog.id.asc())
        .all()
    )

    accrued_dict_map = {}
    accrued_orm_map = {}
    cash_ot_map = {}
    for ot, by_nm, br_nm in rows:
        item = {
            "ot_id": ot.id,
            "work_date": ot.work_date.strftime("%d-%b-%Y") if ot.work_date else "-",
            "hours": round(float(ot.hours), 4) if ot.hours is not None else None,
            "hourly_rate": round(float(ot.hourly_rate_used or 0), 2),
            "amount": round(float(ot.amount or 0), 2),
            "calculation_mode": ot.calculation_mode or "AUTO",
            "payout_mode": ot.payout_mode,
            "formula": ot.formula_snapshot or "",
            "reason": (ot.reason or "").strip(),
            "logged_by": by_nm or "Staff",
            "branch_name": _short_branch(br_nm, f"Branch #{ot.branch_id}"),
        }
        if ot.payout_mode == "PAYROLL_ACCRUED" and ot.payroll_issuance_id is None:
            accrued_dict_map.setdefault(ot.employee_id, []).append(item)
            accrued_orm_map.setdefault(ot.employee_id, []).append(ot)
        elif ot.payout_mode == "CASH_EXPENSE":
            cash_ot_map.setdefault(ot.employee_id, []).append(item)

    return accrued_dict_map, accrued_orm_map, cash_ot_map


def get_payroll_overview(branch_id=None, include_inactive=False):
    """
    Loads the Employees & Cycle-Based Payroll dashboard:
    - Current Open Salary Cycle (visually grouped by branch, with all unsettled advances since last payout)
    - Past Issued Payouts History (frozen snapshots, reprintable & reversible)
    - Visual Branch-Grouped Employees Directory
    - Salary Increment History
    """
    try:
        sug_month, sug_label = _suggest_salary_period()
        now_local = datetime.now(LOCAL_TZ)
        today_str = ((now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()).strftime("%Y-%m-%d")

        filter_bid = None
        if branch_id and str(branch_id).strip().isdigit():
            filter_bid = int(branch_id)

        active_branches = Branch.query.filter_by(is_active=True).order_by(Branch.id.asc()).all()
        branch_map = {b.id: b.branch_name for b in active_branches}
        branch_short_map = {b.id: _short_branch(b.branch_name, f"Branch #{b.id}") for b in active_branches}
        branches_payload = [
            {
                "id": b.id,
                "name": b.branch_name,
                "short_name": _short_branch(b.branch_name, f"Branch #{b.id}"),
            }
            for b in active_branches
        ]

        # 1. Employees
        emp_q = Employee.query
        if filter_bid:
            emp_q = emp_q.filter(Employee.branch_id == filter_bid)
        if not include_inactive:
            emp_q = emp_q.filter(Employee.is_active == True)
        all_emps = emp_q.order_by(Employee.branch_id.asc(), Employee.is_active.desc(), Employee.name.asc()).all()

        active_emp_q = Employee.query.filter(Employee.is_active == True)
        if filter_bid:
            active_emp_q = active_emp_q.filter(Employee.branch_id == filter_bid)
        active_emps = active_emp_q.order_by(Employee.branch_id.asc(), Employee.name.asc()).all()

        # 2. All currently unsettled advances & overtime
        adv_map, _ = _fetch_unsettled_advances_by_employee()
        ot_accrued_map, _, ot_cash_map = _fetch_cycle_overtime_by_employee()

        # 3. Past Issued Payroll History (newest first) + latest issued date per branch
        IssuerU = aliased(User)
        iss_q = (
            db.session.query(PayrollIssuance, IssuerU.name.label("issued_by_name"))
            .outerjoin(IssuerU, IssuerU.id == PayrollIssuance.issued_by)
            .filter(PayrollIssuance.status == "ISSUED")
            .order_by(PayrollIssuance.issued_at.desc(), PayrollIssuance.id.desc())
        )
        if filter_bid:
            iss_q = iss_q.filter(PayrollIssuance.branch_id == filter_bid)
        iss_rows = iss_q.limit(100).all()

        latest_issuance_by_branch = {}
        issued_history = []
        for iss, iss_nm in iss_rows:
            if iss.branch_id not in latest_issuance_by_branch:
                latest_issuance_by_branch[iss.branch_id] = (iss, iss_nm)
            issued_history.append({
                "id": iss.id,
                "payroll_month": iss.payroll_month,
                "cycle_label": iss.cycle_label or iss.payroll_month,
                "branch_id": iss.branch_id,
                "branch_name": branch_map.get(iss.branch_id, f"Branch #{iss.branch_id}"),
                "branch_short": branch_short_map.get(iss.branch_id, f"Branch #{iss.branch_id}"),
                "employees_count": iss.employees_count,
                "gross_salary_total": round(float(iss.gross_salary_total or 0), 2),
                "overtime_added_total": round(float(getattr(iss, "overtime_added_total", 0) or 0), 2),
                "advances_deducted_total": round(float(iss.advances_deducted_total or 0), 2),
                "net_dispatchable_total": round(float(iss.net_dispatchable_total or 0), 2),
                "payment_method": iss.payment_method or "Cash",
                "admin_financial_entry_id": iss.admin_financial_entry_id,
                "notes": iss.notes or "",
                "issued_by": iss_nm or "Admin",
                "issued_at": to_local(iss.issued_at, "%d-%b-%Y %I:%M %p") if iss.issued_at else "-",
                "cycle_start_at": to_local(iss.cycle_start_at, "%d-%b-%Y %I:%M %p") if iss.cycle_start_at else "First Cycle",
            })

        # Group active employees by branch for Current Open Cycle
        active_by_branch = {}
        for e in active_emps:
            active_by_branch.setdefault(e.branch_id, []).append(e)

        target_branches = [b for b in active_branches if (not filter_bid or b.id == filter_bid)]
        payroll_by_branch = []

        tot_employees = 0
        tot_gross = 0.0
        tot_ot_accrued = 0.0
        tot_ot_cash = 0.0
        tot_advances = 0.0
        tot_dispatchable = 0.0
        branches_with_staff = 0

        for b in target_branches:
            b_id = b.id
            b_live_emps = active_by_branch.get(b_id, [])
            if b_live_emps:
                branches_with_staff += 1

            last_tuple = latest_issuance_by_branch.get(b_id)
            last_issued_at = to_local(last_tuple[0].issued_at, "%d-%b-%Y %I:%M %p") if last_tuple else None
            last_cycle_label = (last_tuple[0].cycle_label or last_tuple[0].payroll_month) if last_tuple else None

            b_gross = 0.0
            b_ot_acc = 0.0
            b_ot_cash = 0.0
            b_adv = 0.0
            b_disp = 0.0
            b_emps_payload = []

            for e in b_live_emps:
                orig = round(float(e.base_salary or 0), 2)
                rate_info = e.get_overtime_rate_info()
                adv_list = adv_map.get(e.id, [])
                adv_tot = round(sum(a["amount"] for a in adv_list), 2)
                ot_acc_list = ot_accrued_map.get(e.id, [])
                ot_acc_tot = round(sum(x["amount"] for x in ot_acc_list), 2)
                ot_cash_list = ot_cash_map.get(e.id, [])
                ot_cash_tot = round(sum(x["amount"] for x in ot_cash_list), 2)

                disp = round(max(0.0, orig + ot_acc_tot - adv_tot), 2)
                excess_adv = round(max(0.0, adv_tot - (orig + ot_acc_tot)), 2)
                b_gross += orig
                b_ot_acc += ot_acc_tot
                b_ot_cash += ot_cash_tot
                b_adv += adv_tot
                b_disp += disp
                b_emps_payload.append({
                    "employee_id": e.id,
                    "name": e.name,
                    "designation": e.designation or "Staff",
                    "original_salary": orig,
                    "daily_working_hours": rate_info["daily_working_hours"],
                    "working_days_per_month": rate_info["working_days_per_month"],
                    "overtime_multiplier": rate_info["overtime_multiplier"],
                    "hourly_ot_rate": rate_info["hourly_rate"],
                    "ot_formula_admin": rate_info["formula_admin"],
                    "shift_timing": e.shift_timing or "",
                    "accrued_overtime": ot_acc_list,
                    "accrued_overtime_count": len(ot_acc_list),
                    "accrued_overtime_total": ot_acc_tot,
                    "cash_overtime": ot_cash_list,
                    "cash_overtime_count": len(ot_cash_list),
                    "cash_overtime_total": ot_cash_tot,
                    "advances": adv_list,
                    "advances_count": len(adv_list),
                    "advances_total": adv_tot,
                    "dispatchable_salary": disp,
                    "excess_advance": excess_adv,
                })

            payroll_by_branch.append({
                "branch_id": b_id,
                "branch_name": b.branch_name,
                "branch_short": branch_short_map.get(b_id, b.branch_name),
                "last_issued_at": last_issued_at,
                "last_cycle_label": last_cycle_label,
                "employees_count": len(b_emps_payload),
                "gross_total": round(b_gross, 2),
                "overtime_accrued_total": round(b_ot_acc, 2),
                "overtime_cash_total": round(b_ot_cash, 2),
                "advances_total": round(b_adv, 2),
                "dispatchable_total": round(b_disp, 2),
                "employees": b_emps_payload,
            })
            tot_employees += len(b_emps_payload)
            tot_gross += b_gross
            tot_ot_accrued += b_ot_acc
            tot_ot_cash += b_ot_cash
            tot_advances += b_adv
            tot_dispatchable += b_disp

        # Build Visual Branch-Grouped Directory (Tab 2)
        dir_map = {b.id: [] for b in target_branches}
        for e in all_emps:
            adv_list = adv_map.get(e.id, [])
            adv_tot = round(sum(a["amount"] for a in adv_list), 2)
            ot_acc_tot = round(sum(x["amount"] for x in ot_accrued_map.get(e.id, [])), 2)
            rate_info = e.get_overtime_rate_info()
            dir_map.setdefault(e.branch_id, []).append({
                "id": e.id,
                "name": e.name,
                "designation": e.designation or "",
                "phone": e.phone or "",
                "cnic": e.cnic or "",
                "branch_id": e.branch_id,
                "branch_name": branch_map.get(e.branch_id, f"Branch #{e.branch_id}"),
                "branch_short": branch_short_map.get(e.branch_id, f"Branch #{e.branch_id}"),
                "base_salary": round(float(e.base_salary or 0), 2),
                "daily_working_hours": rate_info["daily_working_hours"],
                "working_days_per_month": rate_info["working_days_per_month"],
                "overtime_multiplier": rate_info["overtime_multiplier"],
                "custom_overtime_rate": round(float(e.custom_overtime_rate), 2) if e.custom_overtime_rate else None,
                "hourly_ot_rate": rate_info["hourly_rate"],
                "ot_formula_admin": rate_info["formula_admin"],
                "shift_timing": e.shift_timing or "",
                "pending_advances": adv_tot,
                "pending_overtime": ot_acc_tot,
                "joining_date": e.joining_date.strftime("%Y-%m-%d") if e.joining_date else "",
                "joining_label": e.joining_date.strftime("%d-%b-%Y") if e.joining_date else "—",
                "is_active": bool(e.is_active),
                "notes": e.notes or "",
            })

        directory_by_branch = []
        for b in target_branches:
            b_list = dir_map.get(b.id, [])
            active_sal_sum = round(sum(x["base_salary"] for x in b_list if x["is_active"]), 2)
            active_cnt = sum(1 for x in b_list if x["is_active"])
            directory_by_branch.append({
                "branch_id": b.id,
                "branch_name": b.branch_name,
                "branch_short": branch_short_map.get(b.id, b.branch_name),
                "active_count": active_cnt,
                "total_count": len(b_list),
                "monthly_salary_total": active_sal_sum,
                "employees": b_list,
            })

        # 4. Salary Increment History
        IncU = aliased(User)
        inc_q = (
            db.session.query(
                SalaryIncrementLog,
                Employee.name.label("emp_name"),
                Employee.designation.label("emp_desig"),
                IncU.name.label("applied_by_name"),
            )
            .outerjoin(Employee, Employee.id == SalaryIncrementLog.employee_id)
            .outerjoin(IncU, IncU.id == SalaryIncrementLog.created_by)
        )
        if filter_bid:
            inc_q = inc_q.filter(SalaryIncrementLog.branch_id == filter_bid)
        inc_rows = inc_q.order_by(SalaryIncrementLog.created_at.desc(), SalaryIncrementLog.id.desc()).limit(200).all()

        increment_history = []
        for log, emp_nm, emp_desig, by_nm in inc_rows:
            increment_history.append({
                "id": log.id,
                "employee_id": log.employee_id,
                "employee_name": emp_nm or f"Employee #{log.employee_id}",
                "designation": emp_desig or "",
                "branch_id": log.branch_id,
                "branch_name": branch_short_map.get(log.branch_id, f"Branch #{log.branch_id}"),
                "scope": log.scope or "INDIVIDUAL",
                "increment_mode": log.increment_mode,
                "increment_value": round(float(log.increment_value or 0), 2),
                "previous_salary": round(float(log.previous_salary or 0), 2),
                "delta_amount": round(float(log.delta_amount or 0), 2),
                "new_salary": round(float(log.new_salary or 0), 2),
                "effective_date": log.effective_date.strftime("%d-%b-%Y") if log.effective_date else "-",
                "note": log.note or "",
                "applied_by": by_nm or "Admin",
                "created_at": to_local(log.created_at, "%d-%b-%Y %I:%M %p") if log.created_at else "-",
            })

        # 5. Unified Overtime Log History (Both Same-Day Cash & Month-End Accrued)
        OtU = aliased(User)
        ot_q = (
            db.session.query(
                EmployeeOvertimeLog,
                Employee.name.label("emp_name"),
                Employee.designation.label("emp_desig"),
                OtU.name.label("logged_by_name"),
            )
            .outerjoin(Employee, Employee.id == EmployeeOvertimeLog.employee_id)
            .outerjoin(OtU, OtU.id == EmployeeOvertimeLog.created_by)
            .filter(EmployeeOvertimeLog.is_deleted == False)
        )
        if filter_bid:
            ot_q = ot_q.filter(EmployeeOvertimeLog.branch_id == filter_bid)
        ot_rows = ot_q.order_by(EmployeeOvertimeLog.work_date.desc(), EmployeeOvertimeLog.id.desc()).limit(200).all()

        overtime_history = []
        pending_ot_count = 0
        for ot, emp_nm, emp_desig, by_nm in ot_rows:
            app_status = getattr(ot, "approval_status", "APPROVED") or "APPROVED"
            if app_status == "PENDING":
                pending_ot_count += 1
            overtime_history.append({
                "id": ot.id,
                "employee_id": ot.employee_id,
                "employee_name": emp_nm or f"Employee #{ot.employee_id}",
                "designation": emp_desig or "",
                "branch_id": ot.branch_id,
                "branch_name": branch_short_map.get(ot.branch_id, f"Branch #{ot.branch_id}"),
                "work_date": ot.work_date.strftime("%d-%b-%Y") if ot.work_date else "-",
                "payout_mode": ot.payout_mode,
                "calculation_mode": ot.calculation_mode,
                "approval_status": app_status,
                "hours": round(float(ot.hours), 4) if ot.hours is not None else None,
                "hourly_rate": round(float(ot.hourly_rate_used or 0), 2),
                "calculated_amount": round(float(ot.calculated_amount or 0), 2),
                "amount": round(float(ot.amount or 0), 2),
                "formula": ot.formula_snapshot or "",
                "reason": ot.reason or "",
                "review_note": getattr(ot, "review_note", None) or "",
                "expense_id": ot.expense_id,
                "payroll_issuance_id": ot.payroll_issuance_id,
                "is_settled": bool(ot.payroll_issuance_id),
                "logged_by": by_nm or "Admin",
                "created_at": to_local(ot.created_at, "%d-%b-%Y %I:%M %p") if ot.created_at else "-",
            })

        return {
            "suggested_month": sug_month,
            "suggested_cycle_label": sug_label,
            "today_str": today_str,
            "branch_id": filter_bid,
            "branches": branches_payload,
            "summary": {
                "total_employees": tot_employees,
                "total_gross_salary": round(tot_gross, 2),
                "total_accrued_overtime": round(tot_ot_accrued, 2),
                "total_cash_overtime": round(tot_ot_cash, 2),
                "total_advances": round(tot_advances, 2),
                "total_dispatchable": round(tot_dispatchable, 2),
                "branches_with_staff": branches_with_staff,
                "issued_history_count": len(issued_history),
                "overtime_history_count": len(overtime_history),
                "pending_overtime_count": pending_ot_count,
            },
            "payroll_by_branch": payroll_by_branch,
            "issued_history": issued_history,
            "directory_by_branch": directory_by_branch,
            "increment_history": increment_history,
            "overtime_history": overtime_history,
        }, 200
    except Exception as e:
        print("Error in get_payroll_overview:", e)
        return {"error": str(e)}, 500


def get_dispatch_sheet_data(branch_id=None, issuance_id=None):
    """
    Prepares data for the Printable Accountant Master Dispatch Sheet:
    - If issuance_id is provided -> renders that exact frozen historical issuance.
    - Otherwise -> renders the Current Open Salary Cycle (all unsettled advances since last payout).
    """
    try:
        if issuance_id and str(issuance_id).strip().isdigit():
            iss = db.session.get(PayrollIssuance, int(issuance_id))
            if not iss:
                return {"error": "Issuance record not found."}, 404
            b_obj = db.session.get(Branch, iss.branch_id)
            b_name = b_obj.branch_name if b_obj else f"Branch #{iss.branch_id}"
            b_short = _short_branch(b_name)
            issuer = db.session.get(User, iss.issued_by) if iss.issued_by else None

            items = PayrollIssuanceItem.query.filter_by(issuance_id=iss.id).order_by(PayrollIssuanceItem.id.asc()).all()
            emps_payload = []
            for fi in items:
                try:
                    adv_list = json.loads(fi.advances_snapshot_json or "[]")
                except Exception:
                    adv_list = []
                try:
                    ot_list = json.loads(getattr(fi, "overtime_snapshot_json", None) or "[]")
                except Exception:
                    ot_list = []
                ot_tot = round(float(getattr(fi, "overtime_total", 0) or 0), 2)
                emps_payload.append({
                    "employee_id": fi.employee_id,
                    "name": fi.employee_name,
                    "designation": fi.designation or "Staff",
                    "original_salary": round(float(fi.original_salary or 0), 2),
                    "accrued_overtime": ot_list,
                    "accrued_overtime_total": ot_tot,
                    "advances": adv_list,
                    "advances_total": round(float(fi.advances_total or 0), 2),
                    "dispatchable_salary": round(float(fi.dispatchable_salary or 0), 2),
                    "excess_advance": round(max(0.0, float(fi.advances_total or 0) - (float(fi.original_salary or 0) + ot_tot)), 2),
                })

            return {
                "mode": "ISSUED",
                "sheet_title": f"{iss.cycle_label or iss.payroll_month} (ISSUED PAYOUT)",
                "cycle_note": f"Issued on {to_local(iss.issued_at, '%d-%b-%Y %I:%M %p')} via {iss.payment_method} by {issuer.name if issuer else 'Admin'}",
                "summary": {
                    "total_employees": len(emps_payload),
                    "total_gross_salary": round(float(iss.gross_salary_total or 0), 2),
                    "total_accrued_overtime": round(float(getattr(iss, "overtime_added_total", 0) or 0), 2),
                    "total_advances": round(float(iss.advances_deducted_total or 0), 2),
                    "total_dispatchable": round(float(iss.net_dispatchable_total or 0), 2),
                },
                "payroll_by_branch": [{
                    "branch_id": iss.branch_id,
                    "branch_name": b_name,
                    "branch_short": b_short,
                    "is_issued": True,
                    "issued_at": to_local(iss.issued_at, "%d-%b-%Y %I:%M %p") if iss.issued_at else "-",
                    "payment_method": iss.payment_method or "Cash",
                    "last_issued_at": to_local(iss.cycle_start_at, "%d-%b-%Y %I:%M %p") if iss.cycle_start_at else None,
                    "employees_count": len(emps_payload),
                    "gross_total": round(float(iss.gross_salary_total or 0), 2),
                    "overtime_accrued_total": round(float(getattr(iss, "overtime_added_total", 0) or 0), 2),
                    "advances_total": round(float(iss.advances_deducted_total or 0), 2),
                    "dispatchable_total": round(float(iss.net_dispatchable_total or 0), 2),
                    "employees": emps_payload,
                }],
            }, 200

        # Otherwise: Current Open Cycle
        ov, code = get_payroll_overview(branch_id=branch_id)
        if code != 200:
            return ov, code
        return {
            "mode": "OPEN_CYCLE",
            "sheet_title": f"{ov['suggested_cycle_label']} — CURRENT OPEN SALARY CYCLE",
            "cycle_note": "Includes all unsettled counter salary advances taken since the previous salary issuance.",
            "summary": ov["summary"],
            "payroll_by_branch": [
                {**b, "is_issued": False}
                for b in ov["payroll_by_branch"]
            ],
        }, 200
    except Exception as e:
        return {"error": str(e)}, 500


def create_employee(data, user_id):
    try:
        name = (data.get("name") or "").strip()
        if not name:
            return {"error": "Employee name is required."}, 400
        raw_bid = data.get("branch_id")
        if not raw_bid or not str(raw_bid).strip().isdigit():
            return {"error": "Branch selection is required."}, 400
        branch_id = int(raw_bid)
        if not db.session.get(Branch, branch_id):
            return {"error": "Selected branch not found."}, 404

        try:
            salary = round(float(data.get("base_salary") or 0), 2)
        except (TypeError, ValueError):
            return {"error": "Valid monthly salary is required."}, 400
        if salary < 0:
            return {"error": "Salary cannot be negative."}, 400

        joining_dt = None
        if data.get("joining_date"):
            try:
                joining_dt = datetime.strptime(str(data["joining_date"]).strip(), "%Y-%m-%d").date()
            except Exception:
                return {"error": "Invalid joining date format."}, 400

        try:
            daily_hrs = float(data.get("daily_working_hours") or 8.0)
            if daily_hrs <= 0 or daily_hrs > 24:
                return {"error": "Daily working hours must be between 0.5 and 24."}, 400
        except (TypeError, ValueError):
            return {"error": "Invalid daily working hours."}, 400

        try:
            work_days = int(data.get("working_days_per_month") or 30)
            if work_days < 1 or work_days > 31:
                return {"error": "Working days per month must be between 1 and 31."}, 400
        except (TypeError, ValueError):
            return {"error": "Invalid working days per month."}, 400

        try:
            ot_mult = float(data.get("overtime_multiplier") or 1.5)
            if ot_mult <= 0 or ot_mult > 5:
                return {"error": "Overtime multiplier must be between 0.5 and 5."}, 400
        except (TypeError, ValueError):
            return {"error": "Invalid overtime multiplier."}, 400

        custom_ot_rate = None
        if data.get("custom_overtime_rate") is not None and str(data.get("custom_overtime_rate")).strip() != "":
            try:
                val_c = round(float(data.get("custom_overtime_rate")), 2)
                if val_c > 0:
                    custom_ot_rate = val_c
            except (TypeError, ValueError):
                return {"error": "Invalid custom overtime hourly rate."}, 400

        emp = Employee(
            name=name,
            designation=(data.get("designation") or "").strip() or None,
            phone=(data.get("phone") or "").strip() or None,
            cnic=(data.get("cnic") or "").strip() or None,
            branch_id=branch_id,
            base_salary=salary,
            daily_working_hours=daily_hrs,
            working_days_per_month=work_days,
            overtime_multiplier=ot_mult,
            custom_overtime_rate=custom_ot_rate,
            shift_timing=(data.get("shift_timing") or "").strip() or None,
            joining_date=joining_dt,
            notes=(data.get("notes") or "").strip() or None,
            is_active=True,
            created_by=user_id,
            updated_by=user_id,
        )
        db.session.add(emp)
        db.session.commit()
        return {"message": f"Employee '{emp.name}' added successfully (Rs. {salary:,.0f}/month).", "id": emp.id}, 201
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def update_employee(emp_id, data, user_id):
    try:
        emp = db.session.get(Employee, emp_id)
        if not emp:
            return {"error": "Employee not found."}, 404

        if "name" in data:
            nm = (data.get("name") or "").strip()
            if not nm:
                return {"error": "Employee name cannot be empty."}, 400
            emp.name = nm
        if "designation" in data:
            emp.designation = (data.get("designation") or "").strip() or None
        if "phone" in data:
            emp.phone = (data.get("phone") or "").strip() or None
        if "cnic" in data:
            emp.cnic = (data.get("cnic") or "").strip() or None
        if "notes" in data:
            emp.notes = (data.get("notes") or "").strip() or None
        if "branch_id" in data and str(data["branch_id"]).strip().isdigit():
            emp.branch_id = int(data["branch_id"])
        if "joining_date" in data:
            jd_raw = (data.get("joining_date") or "").strip()
            if jd_raw:
                try:
                    emp.joining_date = datetime.strptime(jd_raw, "%Y-%m-%d").date()
                except Exception:
                    return {"error": "Invalid joining date format."}, 400
            else:
                emp.joining_date = None
        if "is_active" in data and data["is_active"] is not None:
            emp.is_active = bool(data["is_active"])
        if "daily_working_hours" in data and str(data.get("daily_working_hours") or "").strip() != "":
            try:
                dh = float(data["daily_working_hours"])
                if dh <= 0 or dh > 24:
                    return {"error": "Daily working hours must be between 0.5 and 24."}, 400
                emp.daily_working_hours = dh
            except (TypeError, ValueError):
                return {"error": "Invalid daily working hours."}, 400
        if "working_days_per_month" in data and str(data.get("working_days_per_month") or "").strip() != "":
            try:
                wd = int(data["working_days_per_month"])
                if wd < 1 or wd > 31:
                    return {"error": "Working days per month must be between 1 and 31."}, 400
                emp.working_days_per_month = wd
            except (TypeError, ValueError):
                return {"error": "Invalid working days per month."}, 400
        if "overtime_multiplier" in data and str(data.get("overtime_multiplier") or "").strip() != "":
            try:
                om = float(data["overtime_multiplier"])
                if om <= 0 or om > 5:
                    return {"error": "Overtime multiplier must be between 0.5 and 5."}, 400
                emp.overtime_multiplier = om
            except (TypeError, ValueError):
                return {"error": "Invalid overtime multiplier."}, 400
        if "custom_overtime_rate" in data:
            raw_c = str(data.get("custom_overtime_rate") or "").strip()
            if raw_c == "":
                emp.custom_overtime_rate = None
            else:
                try:
                    vc = round(float(raw_c), 2)
                    emp.custom_overtime_rate = vc if vc > 0 else None
                except (TypeError, ValueError):
                    return {"error": "Invalid custom overtime rate."}, 400
        if "shift_timing" in data:
            emp.shift_timing = (data.get("shift_timing") or "").strip() or None

        if "base_salary" in data and data["base_salary"] is not None and str(data["base_salary"]).strip() != "":
            try:
                new_sal = round(float(data["base_salary"]), 2)
            except (TypeError, ValueError):
                return {"error": "Invalid salary value."}, 400
            if new_sal < 0:
                return {"error": "Salary cannot be negative."}, 400
            old_sal = round(float(emp.base_salary or 0), 2)
            if abs(new_sal - old_sal) > 0.009:
                emp.base_salary = new_sal
                db.session.add(SalaryIncrementLog(
                    employee_id=emp.id,
                    branch_id=emp.branch_id,
                    scope="INDIVIDUAL",
                    increment_mode="AMOUNT",
                    increment_value=round(new_sal - old_sal, 2),
                    previous_salary=old_sal,
                    delta_amount=round(new_sal - old_sal, 2),
                    new_salary=new_sal,
                    effective_date=datetime.now(LOCAL_TZ).date(),
                    note="Direct salary edit via Employee Profile",
                    created_by=user_id,
                ))

        emp.updated_by = user_id
        emp.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return {"message": f"Employee '{emp.name}' updated successfully."}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def apply_salary_increment(data, user_id):
    try:
        scope = (data.get("scope") or "INDIVIDUAL").strip().upper()
        mode = (data.get("increment_mode") or "PERCENT").strip().upper()
        if scope not in ("INDIVIDUAL", "BRANCH", "ALL", "SELECTED"):
            return {"error": "Invalid scope. Use INDIVIDUAL, BRANCH, ALL, or SELECTED."}, 400
        if mode not in ("PERCENT", "AMOUNT"):
            return {"error": "Increment mode must be PERCENT or AMOUNT."}, 400

        try:
            val = float(data.get("increment_value"))
        except (TypeError, ValueError):
            return {"error": "Valid increment value is required."}, 400
        if val == 0:
            return {"error": "Increment value cannot be 0."}, 400

        eff_date = datetime.now(LOCAL_TZ).date()
        if data.get("effective_date"):
            try:
                eff_date = datetime.strptime(str(data["effective_date"]).strip(), "%Y-%m-%d").date()
            except Exception:
                return {"error": "Invalid effective date format."}, 400

        note = (data.get("note") or "").strip() or None

        if scope == "INDIVIDUAL":
            raw_eid = data.get("employee_id")
            if not raw_eid or not str(raw_eid).strip().isdigit():
                return {"error": "Employee ID is required for individual increment."}, 400
            emp = db.session.get(Employee, int(raw_eid))
            if not emp:
                return {"error": "Employee not found."}, 404
            targets = [emp]
        elif scope == "BRANCH":
            raw_bid = data.get("branch_id")
            if not raw_bid or not str(raw_bid).strip().isdigit():
                return {"error": "Branch ID is required for branch increment."}, 400
            targets = Employee.query.filter_by(branch_id=int(raw_bid), is_active=True).all()
        elif scope == "SELECTED":
            raw_ids = data.get("employee_ids") or []
            clean_ids = [int(x) for x in raw_ids if str(x).strip().isdigit()]
            if not clean_ids:
                return {"error": "Select at least one employee."}, 400
            targets = Employee.query.filter(Employee.id.in_(clean_ids), Employee.is_active == True).all()
        else:
            targets = Employee.query.filter_by(is_active=True).all()

        if not targets:
            return {"error": "No active employees found for the selected scope."}, 400

        batch_key = str(uuid.uuid4())[:12] if len(targets) > 1 else None
        now_utc = datetime.now(timezone.utc)
        total_delta = 0.0

        for emp in targets:
            prev = round(float(emp.base_salary or 0), 2)
            if mode == "PERCENT":
                delta = round(prev * (val / 100.0), 0)
            else:
                delta = round(val, 2)
            new_sal = round(max(0.0, prev + delta), 2)
            actual_delta = round(new_sal - prev, 2)
            total_delta += actual_delta

            emp.base_salary = new_sal
            emp.updated_by = user_id
            emp.updated_at = now_utc

            db.session.add(SalaryIncrementLog(
                employee_id=emp.id,
                branch_id=emp.branch_id,
                batch_key=batch_key,
                scope=scope,
                increment_mode=mode,
                increment_value=round(val, 2),
                previous_salary=prev,
                delta_amount=actual_delta,
                new_salary=new_sal,
                effective_date=eff_date,
                note=note,
                created_by=user_id,
                created_at=now_utc,
            ))

        db.session.commit()
        mode_lbl = f"{val:g}%" if mode == "PERCENT" else f"Rs. {val:,.0f}"
        return {
            "message": f"Salary increment ({mode_lbl}) applied to {len(targets)} employee(s). Total monthly payroll change: +Rs. {total_delta:,.0f}.",
            "updated_count": len(targets),
            "total_delta": round(total_delta, 2),
        }, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def issue_monthly_payroll(data, user_id):
    """
    Issues salaries for the Current Open Cycle (all branches or a single branch):
    - Deducts ALL currently unsettled counter advances (payroll_issuance_id IS NULL) for each employee.
    - Stamps those advances with `payroll_issuance_id = issuance.id`, immediately starting a clean new cycle
      so any advance recorded AFTER this moment automatically rolls into the NEXT salary payout.
    - Records Net Dispatchable Salary ONLY as a per-branch AdminFinancialEntry ('Staff Salaries') in Financials.
    """
    try:
        sug_month, sug_label = _suggest_salary_period()
        raw_month = (data.get("month") or sug_month).strip()
        if len(raw_month) == 7:
            try:
                y, m = int(raw_month.split("-")[0]), int(raw_month.split("-")[1])
                norm_month = f"{y:04d}-{m:02d}"
                default_lbl = date(y, m, 1).strftime("%B %Y")
            except Exception:
                norm_month, default_lbl = sug_month, sug_label
        else:
            norm_month, default_lbl = sug_month, sug_label

        cycle_label = (data.get("cycle_label") or default_lbl).strip() or default_lbl

        filter_bid = None
        if data.get("branch_id") and str(data.get("branch_id")).strip().isdigit():
            filter_bid = int(data["branch_id"])

        payment_method = (data.get("payment_method") or "Cash").strip() or "Cash"
        notes = (data.get("notes") or "").strip() or None

        today_loc = datetime.now(LOCAL_TZ).date()
        cur_ym = f"{today_loc.year:04d}-{today_loc.month:02d}"
        if data.get("issue_date"):
            try:
                issue_date = datetime.strptime(str(data["issue_date"]).strip(), "%Y-%m-%d").date()
            except Exception:
                return {"error": "Invalid payment date format."}, 400
        elif norm_month < cur_ym:
            ny, nm = int(norm_month.split("-")[0]), int(norm_month.split("-")[1])
            issue_date = date(ny, nm, calendar.monthrange(ny, nm)[1])
        else:
            issue_date = today_loc

        target_branches_q = Branch.query.filter_by(is_active=True).order_by(Branch.id.asc())
        if filter_bid:
            target_branches_q = target_branches_q.filter_by(id=filter_bid)
        target_branches = target_branches_q.all()

        adv_dict_map, adv_orm_map = _fetch_unsettled_advances_by_employee()
        ot_acc_dict_map, ot_acc_orm_map, _ = _fetch_cycle_overtime_by_employee()
        now_utc = datetime.now(timezone.utc)

        issued_branches = []
        total_posted_to_financials = 0.0
        total_advances_settled = 0
        total_overtime_settled = 0

        for b in target_branches:
            emps = (
                Employee.query
                .filter_by(branch_id=b.id, is_active=True)
                .order_by(Employee.name.asc())
                .all()
            )
            if not emps:
                continue

            # Find previous issued timestamp for this branch (cycle_start_at)
            prev_iss = (
                PayrollIssuance.query
                .filter_by(branch_id=b.id, status="ISSUED")
                .order_by(PayrollIssuance.issued_at.desc(), PayrollIssuance.id.desc())
                .first()
            )
            cycle_start_at = prev_iss.issued_at if prev_iss else None

            b_short = _short_branch(b.branch_name, f"Branch #{b.id}")
            b_gross = 0.0
            b_ot_acc = 0.0
            b_adv = 0.0
            b_disp = 0.0
            item_rows = []
            expenses_to_stamp = []
            ot_logs_to_stamp = []

            for e in emps:
                orig = round(float(e.base_salary or 0), 2)
                adv_list = adv_dict_map.get(e.id, [])
                adv_orms = adv_orm_map.get(e.id, [])
                adv_tot = round(sum(a["amount"] for a in adv_list), 2)
                ot_list = ot_acc_dict_map.get(e.id, [])
                ot_orms = ot_acc_orm_map.get(e.id, [])
                ot_tot = round(sum(x["amount"] for x in ot_list), 2)
                disp = round(max(0.0, orig + ot_tot - adv_tot), 2)
                b_gross += orig
                b_ot_acc += ot_tot
                b_adv += adv_tot
                b_disp += disp
                item_rows.append((e, orig, ot_tot, ot_list, adv_tot, adv_list, disp))
                expenses_to_stamp.extend(adv_orms)
                ot_logs_to_stamp.extend(ot_orms)

            b_gross = round(b_gross, 2)
            b_ot_acc = round(b_ot_acc, 2)
            b_adv = round(b_adv, 2)
            b_disp = round(b_disp, 2)

            # Create AdminFinancialEntry in Financials (Net Dispatchable Salary ONLY, grouped per branch)
            fin_entry_id = None
            if b_disp > 0:
                ot_txt = f" + Overtime: Rs. {b_ot_acc:,.0f}" if b_ot_acc > 0 else ""
                desc_parts = [
                    f"Staff Salaries ({cycle_label}) — {b_short}: {len(emps)} employee(s)",
                    f"[Gross: Rs. {b_gross:,.0f}{ot_txt} - Advances: Rs. {b_adv:,.0f} = Net Dispatched: Rs. {b_disp:,.0f}]",
                ]
                if notes:
                    desc_parts.append(f"Note: {notes}")
                fin_entry = AdminFinancialEntry(
                    entry_date=issue_date,
                    entry_type="EXPENSE",
                    category="Staff Salaries",
                    branch_id=b.id,
                    payment_method=payment_method,
                    amount=b_disp,
                    description=" ".join(desc_parts),
                    created_by=user_id,
                    updated_by=user_id,
                    created_at=now_utc,
                    updated_at=now_utc,
                )
                db.session.add(fin_entry)
                db.session.flush()
                fin_entry_id = fin_entry.id
                total_posted_to_financials += b_disp

            issuance = PayrollIssuance(
                payroll_month=norm_month,
                cycle_label=cycle_label,
                cycle_start_at=cycle_start_at,
                branch_id=b.id,
                employees_count=len(emps),
                gross_salary_total=b_gross,
                overtime_added_total=b_ot_acc,
                advances_deducted_total=b_adv,
                net_dispatchable_total=b_disp,
                payment_method=payment_method,
                admin_financial_entry_id=fin_entry_id,
                status="ISSUED",
                notes=notes,
                issued_by=user_id,
                issued_at=now_utc,
            )
            db.session.add(issuance)
            db.session.flush()

            # Freeze per-employee items
            for e, orig, ot_tot, ot_list, adv_tot, adv_list, disp in item_rows:
                db.session.add(PayrollIssuanceItem(
                    issuance_id=issuance.id,
                    employee_id=e.id,
                    employee_name=e.name,
                    designation=e.designation or "",
                    branch_id=b.id,
                    original_salary=orig,
                    overtime_total=ot_tot,
                    overtime_snapshot_json=json.dumps(ot_list),
                    advances_total=adv_tot,
                    advances_snapshot_json=json.dumps(adv_list),
                    dispatchable_salary=disp,
                ))

            # Stamp all settled counter advances & accrued overtime -> immediately starts the NEW cycle!
            for exp_orm in expenses_to_stamp:
                exp_orm.payroll_issuance_id = issuance.id
                total_advances_settled += 1
            for ot_orm in ot_logs_to_stamp:
                ot_orm.payroll_issuance_id = issuance.id
                total_overtime_settled += 1

            issued_branches.append({
                "issuance_id": issuance.id,
                "branch_id": b.id,
                "branch_name": b_short,
                "employees_count": len(emps),
                "advances_settled": len(expenses_to_stamp),
                "overtime_settled": len(ot_logs_to_stamp),
                "net_dispatchable": b_disp,
                "admin_financial_entry_id": fin_entry_id,
            })

        if not issued_branches:
            return {"error": "No active employees found to issue salaries."}, 400

        db.session.commit()
        br_names = ", ".join(x["branch_name"] for x in issued_branches)
        return {
            "message": f"Salaries ({cycle_label}) issued for {br_names}! Net Rs. {total_posted_to_financials:,.0f} posted to Financials ({total_overtime_settled} OT entry & {total_advances_settled} advance(s) settled).",
            "issued_branches": issued_branches,
            "total_posted_to_financials": round(total_posted_to_financials, 2),
            "total_advances_settled": total_advances_settled,
            "total_overtime_settled": total_overtime_settled,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in issue_monthly_payroll:", e)
        return {"error": str(e)}, 500


def reverse_payroll_issuance(issuance_id, user_id):
    """
    Reverses a payroll issuance:
    - Marks issuance REVERSED.
    - Soft-deletes the linked AdminFinancialEntry in Financials.
    - Unstamps all linked advances (payroll_issuance_id = None) so they return to the Current Open Cycle.
    """
    try:
        iss = db.session.get(PayrollIssuance, issuance_id)
        if not iss or iss.status != "ISSUED":
            return {"error": "Issued payroll record not found."}, 404

        now_utc = datetime.now(timezone.utc)
        iss.status = "REVERSED"
        iss.reversed_by = user_id
        iss.reversed_at = now_utc

        # Unstamp advances & accrued overtime back to Open Cycle
        settled_advs = Expenses.query.filter_by(payroll_issuance_id=iss.id).all()
        for exp in settled_advs:
            exp.payroll_issuance_id = None
        settled_ots = EmployeeOvertimeLog.query.filter_by(payroll_issuance_id=iss.id).all()
        for ot in settled_ots:
            ot.payroll_issuance_id = None

        if iss.admin_financial_entry_id:
            fin_entry = db.session.get(AdminFinancialEntry, iss.admin_financial_entry_id)
            if fin_entry:
                fin_entry.is_deleted = True
                fin_entry.updated_by = user_id
                fin_entry.updated_at = now_utc

        db.session.commit()
        return {
            "message": f"Salary issuance ({iss.cycle_label or iss.payroll_month}) reversed, removed from Financials, and {len(settled_advs)} advance(s) & {len(settled_ots)} overtime entry(ies) restored to the Open Cycle."
        }, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def log_employee_overtime(data, user_id):
    """
    Admin logs overtime in EITHER payout mode:
    - PAYROLL_ACCRUED: Added (+) to the employee's current open salary cycle (paid at month-end).
    - CASH_EXPENSE: Immediately recorded as a branch 'Employee Overtime' cash expense + PaymentTransaction OUT.
    Supports BOTH AUTO (from working hours & salary/custom rate) and MANUAL override amounts.
    """
    try:
        raw_emp_id = data.get("employee_id")
        if not raw_emp_id or not str(raw_emp_id).strip().isdigit():
            return {"error": "Please select an employee."}, 400
        emp = db.session.get(Employee, int(raw_emp_id))
        if not emp or not emp.is_active:
            return {"error": "Employee not found or inactive."}, 404

        payout_mode = str(data.get("payout_mode") or "PAYROLL_ACCRUED").strip().upper()
        if payout_mode not in ("PAYROLL_ACCRUED", "CASH_EXPENSE"):
            return {"error": "Invalid payout mode."}, 400

        calc_mode = str(data.get("calculation_mode") or "AUTO").strip().upper()
        if calc_mode not in ("AUTO", "MANUAL"):
            calc_mode = "AUTO"

        now_local_ot = datetime.now(LOCAL_TZ)
        work_date = (now_local_ot - timedelta(days=1)).date() if now_local_ot.hour < 8 else now_local_ot.date()
        if data.get("work_date"):
            try:
                work_date = datetime.strptime(str(data["work_date"]).strip(), "%Y-%m-%d").date()
            except Exception:
                return {"error": "Invalid work date format."}, 400

        ot_hours = None
        if data.get("hours") is not None and str(data.get("hours")).strip() != "":
            try:
                ot_hours = round(float(data["hours"]), 4)
                if ot_hours < 0 or ot_hours > 24:
                    return {"error": "Overtime hours must be between 0 and 24."}, 400
            except (TypeError, ValueError):
                return {"error": "Invalid overtime hours."}, 400

        rate_info = emp.get_overtime_rate_info()
        hourly_rate = rate_info["hourly_rate"]
        calc_amount = round(hourly_rate * (ot_hours or 0.0), 0) if ot_hours else 0.0

        if calc_mode == "AUTO":
            if not ot_hours or ot_hours <= 0:
                return {"error": "Please enter overtime hours (> 0) for Auto calculation."}, 400
            final_amount = calc_amount
            if final_amount <= 0:
                return {"error": "Auto-calculated amount is Rs. 0. Please set the employee's Base Salary or Custom OT Rate, or switch to Manual amount."}, 400
        else:
            try:
                final_amount = round(float(data.get("amount") or 0), 2)
            except (TypeError, ValueError):
                return {"error": "Please enter a valid manual overtime amount."}, 400
            if final_amount <= 0:
                return {"error": "Overtime amount must be greater than Rs. 0."}, 400

        reason = (data.get("reason") or "").strip() or (f"Overtime ({ot_hours:g} hrs)" if ot_hours else "Overtime payout")

        formula_snap = rate_info["formula_admin"]
        if ot_hours:
            formula_snap += f" × {ot_hours:g} OT hrs = Rs. {calc_amount:,.0f}"
            if calc_mode == "MANUAL" and abs(final_amount - calc_amount) > 0.5:
                formula_snap += f" (Manual: Rs. {final_amount:,.0f})"
        else:
            formula_snap += f" (Manual flat OT: Rs. {final_amount:,.0f})"

        now_utc = datetime.now(timezone.utc)
        linked_exp_id = None

        if payout_mode == "CASH_EXPENSE":
            ot_head = Expense_head.query.filter(Expense_head.name.ilike("%overtime%")).first()
            if not ot_head:
                ot_head = Expense_head(name="Employee Overtime", is_active=True, branch_id=emp.branch_id)
                db.session.add(ot_head)
                db.session.flush()

            payment_method = str(data.get("payment_method") or "Cash").strip()
            if payment_method not in ("Cash", "Card", "Online", "Other"):
                payment_method = "Cash"

            exp = Expenses(
                branch_id=emp.branch_id,
                expense_head_id=ot_head.id,
                employee_id=emp.id,
                employee_expense_type="OVERTIME",
                overtime_hours=ot_hours,
                amount=int(round(final_amount)),
                description=f"{reason} [{formula_snap}]",
                is_deleted=False,
                payment_method=payment_method,
                paid_to=emp.name,
                approved_by="Admin",
                created_by=user_id,
                updated_by=user_id,
                created_at=now_utc,
                updated_at=now_utc,
            )
            db.session.add(exp)
            db.session.flush()
            linked_exp_id = exp.id

            db.session.add(PaymentTransaction(
                branch_id=emp.branch_id,
                expense_id=exp.id,
                amount=exp.amount,
                direction="OUT",
                payment_type=payment_method,
                transaction_type="Expense",
                created_by=user_id,
                payment_date=now_utc,
            ))

        ot_log = EmployeeOvertimeLog(
            employee_id=emp.id,
            branch_id=emp.branch_id,
            work_date=work_date,
            payout_mode=payout_mode,
            calculation_mode=calc_mode,
            hours=ot_hours,
            hourly_rate_used=hourly_rate,
            calculated_amount=calc_amount,
            amount=final_amount,
            formula_snapshot=formula_snap,
            reason=reason,
            expense_id=linked_exp_id,
            approval_status="APPROVED",
            reviewed_by=user_id,
            reviewed_at=now_utc,
            created_by=user_id,
            created_at=now_utc,
        )
        db.session.add(ot_log)
        db.session.commit()

        mode_msg = "paid as Branch Cash Expense" if payout_mode == "CASH_EXPENSE" else "added to Current Month Payroll (+ Salary)"
        return {
            "message": f"Overtime of Rs. {final_amount:,.0f} for {emp.name} {mode_msg}!",
            "id": ot_log.id,
            "expense_id": linked_exp_id,
        }, 201
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def delete_employee_overtime(ot_id, user_id):
    """Soft-deletes an unsettled overtime entry (and its linked cash expense if any)."""
    try:
        ot = db.session.get(EmployeeOvertimeLog, ot_id)
        if not ot or ot.is_deleted:
            return {"error": "Overtime record not found."}, 404
        if ot.payroll_issuance_id:
            return {"error": "This overtime entry has already been paid out in an issued payroll and cannot be deleted."}, 400

        ot.is_deleted = True
        if ot.expense_id:
            exp = db.session.get(Expenses, ot.expense_id)
            if exp and not exp.is_deleted:
                exp.is_deleted = True
                exp.updated_by = user_id
                PaymentTransaction.query.filter_by(expense_id=exp.id).delete()

        db.session.commit()
        return {"message": "Overtime entry deleted successfully."}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def get_overtime_review_requests(status_filter="PENDING", branch_id=None, search_query=None):
    """Returns Overtime Requests (Month-End Salary) & On-Spot Cash Reviewals for Admin Approvals."""
    try:
        CreatorU = aliased(User)
        ReviewerU = aliased(User)
        q = (
            db.session.query(
                EmployeeOvertimeLog,
                Employee.name.label("emp_name"),
                Employee.designation.label("emp_desig"),
                Branch.branch_name.label("branch_name"),
                CreatorU.name.label("submitted_by_name"),
                ReviewerU.name.label("reviewed_by_name"),
            )
            .outerjoin(Employee, Employee.id == EmployeeOvertimeLog.employee_id)
            .outerjoin(Branch, Branch.id == EmployeeOvertimeLog.branch_id)
            .outerjoin(CreatorU, CreatorU.id == EmployeeOvertimeLog.created_by)
            .outerjoin(ReviewerU, ReviewerU.id == EmployeeOvertimeLog.reviewed_by)
            .filter(EmployeeOvertimeLog.is_deleted == False)
        )

        st = str(status_filter or "PENDING").strip().upper()
        if st in ("PENDING", "APPROVED", "REJECTED"):
            q = q.filter(EmployeeOvertimeLog.approval_status == st)
        if branch_id and str(branch_id).strip().isdigit():
            q = q.filter(EmployeeOvertimeLog.branch_id == int(branch_id))

        rows = q.order_by(EmployeeOvertimeLog.created_at.desc(), EmployeeOvertimeLog.id.desc()).limit(250).all()

        # Also fetch live pending count across all branches for the tab badge
        pending_count = (
            EmployeeOvertimeLog.query
            .filter(EmployeeOvertimeLog.is_deleted == False, EmployeeOvertimeLog.approval_status == "PENDING")
            .count()
        )

        sq = (search_query or "").strip().lower()
        items = []
        for ot, emp_nm, emp_desig, br_nm, sub_nm, rev_nm in rows:
            emp_name = emp_nm or f"Employee #{ot.employee_id}"
            b_short = _short_branch(br_nm, f"Branch #{ot.branch_id}")
            if sq:
                hay = f"{emp_name} {emp_desig or ''} {b_short} {sub_nm or ''} {ot.reason or ''} {ot.payout_mode}".lower()
                if sq not in hay:
                    continue
            items.append({
                "id": ot.id,
                "employee_id": ot.employee_id,
                "employee_name": emp_name,
                "designation": emp_desig or "",
                "branch_id": ot.branch_id,
                "branch_name": b_short,
                "work_date": ot.work_date.strftime("%d-%b-%Y") if ot.work_date else "-",
                "payout_mode": ot.payout_mode,  # PAYROLL_ACCRUED | CASH_EXPENSE
                "calculation_mode": ot.calculation_mode or "AUTO",
                "approval_status": ot.approval_status or "APPROVED",
                "hours": round(float(ot.hours), 4) if ot.hours is not None else None,
                "hourly_rate": round(float(ot.hourly_rate_used or 0), 2),
                "calculated_amount": round(float(ot.calculated_amount or 0), 2),
                "amount": round(float(ot.amount or 0), 2),
                "formula": ot.formula_snapshot or "",
                "reason": ot.reason or "",
                "review_note": ot.review_note or "",
                "expense_id": ot.expense_id,
                "is_settled": bool(ot.payroll_issuance_id),
                "submitted_by": sub_nm or "Staff",
                "reviewed_by": rev_nm or "",
                "created_at": to_local(ot.created_at, "%d-%b-%Y %I:%M %p") if ot.created_at else "-",
                "reviewed_at": to_local(ot.reviewed_at, "%d-%b-%Y %I:%M %p") if ot.reviewed_at else "",
            })

        return {
            "items": items,
            "pending_count": pending_count,
        }, 200
    except Exception as e:
        return {"error": str(e)}, 500


def review_overtime_entry(ot_id, data, admin_user_id):
    """
    Admin approves or rejects a pending Overtime entry:
    - PAYROLL_ACCRUED (Month-End Request): Approve (with optional manual override_amount) adds to dispatchable salary; Reject leaves it out.
    - CASH_EXPENSE (On-Spot Cash Reviewal): Approve acknowledges the already-paid expense; Reject voids the expense & restores cash if void_expense=True.
    """
    try:
        ot = db.session.get(EmployeeOvertimeLog, ot_id)
        if not ot or ot.is_deleted:
            return {"error": "Overtime record not found."}, 404
        if ot.payroll_issuance_id:
            return {"error": "This overtime entry is already settled in an issued payroll."}, 400

        action = str(data.get("action") or "APPROVE").strip().upper()
        if action not in ("APPROVE", "REJECT"):
            return {"error": "Action must be APPROVE or REJECT."}, 400

        note = (data.get("review_note") or "").strip()
        now_utc = datetime.datetime.now(timezone.utc) if hasattr(datetime, "datetime") else datetime.now(timezone.utc)

        if action == "APPROVE":
            override_raw = data.get("override_amount")
            if ot.payout_mode == "PAYROLL_ACCRUED" and override_raw is not None and str(override_raw).strip() != "":
                try:
                    new_amt = round(float(override_raw), 2)
                except (TypeError, ValueError):
                    return {"error": "Invalid override amount."}, 400
                if new_amt <= 0:
                    return {"error": "Approved overtime amount must be greater than Rs. 0."}, 400
                if abs(new_amt - float(ot.calculated_amount or 0)) > 0.5:
                    ot.calculation_mode = "MANUAL"
                    ot.formula_snapshot = f"{ot.formula_snapshot or ''} [Admin Approved: Rs. {new_amt:,.0f}]".strip()
                ot.amount = new_amt

            ot.approval_status = "APPROVED"
            ot.reviewed_by = admin_user_id
            ot.reviewed_at = now_utc
            ot.review_note = note or None
            db.session.commit()

            msg = (
                f"Month-end overtime approved (Rs. {ot.amount:,.0f}) and added to current salary cycle!"
                if ot.payout_mode == "PAYROLL_ACCRUED"
                else f"On-spot cash overtime expense (Rs. {ot.amount:,.0f}) marked as Reviewed & Approved."
            )
            return {"message": msg, "approval_status": "APPROVED", "amount": ot.amount}, 200

        # REJECT
        ot.approval_status = "REJECTED"
        ot.reviewed_by = admin_user_id
        ot.reviewed_at = now_utc
        ot.review_note = note or "Rejected by Admin"

        void_exp = bool(data.get("void_expense", True))
        if ot.payout_mode == "CASH_EXPENSE" and ot.expense_id and void_exp:
            exp = db.session.get(Expenses, ot.expense_id)
            if exp and not exp.is_deleted:
                exp.is_deleted = True
                exp.updated_by = admin_user_id
                PaymentTransaction.query.filter_by(expense_id=exp.id).delete()

        db.session.commit()
        msg = (
            "On-spot cash overtime rejected and linked cash expense voided."
            if (ot.payout_mode == "CASH_EXPENSE" and ot.expense_id and void_exp)
            else "Overtime request rejected."
        )
        return {"message": msg, "approval_status": "REJECTED"}, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500
