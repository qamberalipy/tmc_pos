import re
from urllib.parse import quote_plus
from sqlalchemy import or_, func, cast, String
from app.extensions import db
from app.models.branch import Branch
from app.models.test_booking import TestBooking, BookingRefundLog, DeletedBookingLog
from app.models.expenses import Expenses
from app.models.expense_head import Expense_head
from app.models.financials import AdminFinancialEntry
from app.models.payroll import Employee
from app.models.user import User
from app.models.role import Role
from app.models.referred import Referred
from app.models.test_registration import Test_registration
from app.models.inventory import InventoryUnit, InventoryBatch, INVENTORY_ITEM_META


def _norm_digits(col):
    """Strip common separators from phone/MR columns for flexible SQL matching."""
    return func.replace(
        func.replace(
            func.replace(func.coalesce(col, ""), " ", ""),
            "-",
            "",
        ),
        "+",
        "",
    )


def admin_global_search(query_str):
    """
    Cross-branch omni-search across bookings, refunds, deleted entries, expenses,
    HQ ledger entries, employees/users, referred doctors/agents, tests, and inventory.
    """
    q = (query_str or "").strip()
    if not q:
        return {"query": "", "total": 0, "groups": []}

    branches = Branch.query.all()
    branch_map = {b.id: b.branch_name for b in branches}

    def short_br(bid):
        if bid is None:
            return "All"
        name = branch_map.get(bid)
        if not name:
            return f"Branch #{bid}"
        return name.replace(" Branch", "")

    q_lower = q.lower()
    m_bk = re.match(r"^bk[-\s#]*(\d+)$", q_lower)
    m_ref = re.match(r"^ref[-\s#]*(\d+)$", q_lower)
    m_exp = re.match(r"^exp[-\s#]*(\d+)$", q_lower)
    m_hq = re.match(r"^hq[-\s#]*(\d+)$", q_lower)

    bk_id = int(m_bk.group(1)) if m_bk else None
    ref_id = int(m_ref.group(1)) if m_ref else None
    exp_id = int(m_exp.group(1)) if m_exp else None
    hq_id = int(m_hq.group(1)) if m_hq else None

    stripped_num = q.lstrip("#").strip()
    pure_num = int(stripped_num) if stripped_num.isdigit() and len(stripped_num) <= 9 else None
    digits_only = re.sub(r"\D+", "", q)
    like_pat = f"%{q}%"

    group_map = {}

    # 1. Bookings (TestBooking)
    try:
        bk_filters = [
            TestBooking.patient_name.ilike(like_pat),
            TestBooking.mr_no.ilike(like_pat),
            TestBooking.contact_no.ilike(like_pat),
            TestBooking.technician_comments.ilike(like_pat),
        ]
        target_bk_id = bk_id if bk_id is not None else pure_num
        if target_bk_id is not None:
            bk_filters.append(TestBooking.id == target_bk_id)
            bk_filters.append(TestBooking.transferred_from_booking_id == target_bk_id)
        if len(digits_only) >= 4:
            bk_filters.append(_norm_digits(TestBooking.contact_no).ilike(f"%{digits_only}%"))
            bk_filters.append(_norm_digits(TestBooking.mr_no).ilike(f"%{digits_only}%"))

        raw_bookings = (
            TestBooking.query
            .filter(or_(*bk_filters))
            .order_by(TestBooking.id.desc())
            .limit(20)
            .all()
        )
        # Prefer performing/non-transferred-out rows when deduplicating by display_id
        dedup_bk = {}
        for b in raw_bookings:
            did = b.display_id
            prev = dedup_bk.get(did)
            if prev is None or (prev.is_transferred_out and not b.is_transferred_out):
                dedup_bk[did] = b

        bk_items = []
        for b in list(dedup_bk.values())[:6]:
            due_val = float(b.due_amount or 0)
            if b.is_appointment and not b.is_queued:
                meta = "Appointment"
            elif due_val > 0.01:
                meta = f"Due Rs. {due_val:,.0f}"
            else:
                meta = "Paid"
            bk_items.append({
                "badge": f"BK-{b.display_id}",
                "badge_cls": "primary",
                "title": b.patient_name,
                "subtitle": f"MR: {b.mr_no or '-'} • {b.contact_no or '-'} • Rs. {float(b.net_receivable or 0):,.0f}",
                "branch": short_br(b.branch_id),
                "meta": meta,
                "url": f"/booking/view/case-statuses?q=BK-{b.display_id}",
            })
        if bk_items:
            group_map["bookings"] = {"key": "bookings", "label": "Bookings", "icon": "bi-clipboard2-pulse", "items": bk_items}
    except Exception as exc:
        print(f"Global search error [bookings]: {exc}")

    # 2. Refunded Cases (BookingRefundLog)
    try:
        ref_filters = [
            BookingRefundLog.patient_name.ilike(like_pat),
            BookingRefundLog.mr_no.ilike(like_pat),
            BookingRefundLog.contact_no.ilike(like_pat),
            BookingRefundLog.reason.ilike(like_pat),
            BookingRefundLog.tests_summary.ilike(like_pat),
        ]
        if ref_id is not None:
            ref_filters.append(BookingRefundLog.id == ref_id)
        if bk_id is not None:
            ref_filters.append(BookingRefundLog.booking_id == bk_id)
        if pure_num is not None:
            ref_filters.append(BookingRefundLog.id == pure_num)
            ref_filters.append(BookingRefundLog.booking_id == pure_num)
        if len(digits_only) >= 4:
            ref_filters.append(_norm_digits(BookingRefundLog.contact_no).ilike(f"%{digits_only}%"))
            ref_filters.append(_norm_digits(BookingRefundLog.mr_no).ilike(f"%{digits_only}%"))

        ref_rows = (
            BookingRefundLog.query
            .filter(or_(*ref_filters))
            .order_by(BookingRefundLog.id.desc())
            .limit(6)
            .all()
        )
        ref_items = [{
            "badge": f"REF-{r.id}",
            "badge_cls": "danger",
            "title": r.patient_name,
            "subtitle": f"Booking #{r.booking_id} • Rs. {float(r.refund_amount or 0):,.0f} • {(r.reason or 'Refunded')[:55]}",
            "branch": short_br(r.branch_id),
            "meta": "Refunded",
            "url": f"/booking/view/case-statuses?q=REF-{r.id}&status=refunded",
        } for r in ref_rows]
        if ref_items:
            group_map["refunds"] = {"key": "refunds", "label": "Refunded Cases", "icon": "bi-arrow-counterclockwise", "items": ref_items}
    except Exception as exc:
        print(f"Global search error [refunds]: {exc}")

    # 3. Deleted Bookings (DeletedBookingLog)
    try:
        del_filters = [
            DeletedBookingLog.patient_name.ilike(like_pat),
            DeletedBookingLog.mr_no.ilike(like_pat),
            DeletedBookingLog.contact_no.ilike(like_pat),
            DeletedBookingLog.reason.ilike(like_pat),
            DeletedBookingLog.tests_summary.ilike(like_pat),
        ]
        target_del_bk = bk_id if bk_id is not None else pure_num
        if target_del_bk is not None:
            del_filters.append(DeletedBookingLog.booking_id == target_del_bk)
            del_filters.append(DeletedBookingLog.linked_booking_id == target_del_bk)
        if len(digits_only) >= 4:
            del_filters.append(_norm_digits(DeletedBookingLog.contact_no).ilike(f"%{digits_only}%"))

        del_rows = (
            DeletedBookingLog.query
            .filter(or_(*del_filters))
            .order_by(DeletedBookingLog.id.desc())
            .limit(6)
            .all()
        )
        del_items = [{
            "badge": f"DEL-#{d.booking_id}",
            "badge_cls": "dark",
            "title": d.patient_name,
            "subtitle": f"MR: {d.mr_no or '-'} • {(d.reason or 'Deleted')[:55]}",
            "branch": short_br(d.branch_id),
            "meta": "Deleted",
            "url": f"/booking/view/case-statuses?deleted_q={d.booking_id}",
        } for d in del_rows]
        if del_items:
            group_map["deleted"] = {"key": "deleted", "label": "Deleted Bookings", "icon": "bi-trash3", "items": del_items}
    except Exception as exc:
        print(f"Global search error [deleted]: {exc}")

    # 4. Branch Expenses (Expenses + Expense_head)
    try:
        exp_filters = [
            Expenses.paid_to.ilike(like_pat),
            Expenses.description.ilike(like_pat),
            Expenses.ref_no.ilike(like_pat),
            Expenses.approved_by.ilike(like_pat),
            Expense_head.name.ilike(like_pat),
        ]
        target_exp = exp_id if exp_id is not None else pure_num
        if target_exp is not None:
            exp_filters.append(Expenses.id == target_exp)

        exp_rows = (
            db.session.query(Expenses, Expense_head.name.label("head_name"))
            .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
            .filter(Expenses.is_deleted == False, or_(*exp_filters))
            .order_by(Expenses.id.desc())
            .limit(6)
            .all()
        )
        exp_items = [{
            "badge": f"EXP-{e.id}",
            "badge_cls": "warning",
            "title": f"{head_name or 'Expense'} — Rs. {float(e.amount or 0):,.0f}",
            "subtitle": f"Paid To: {e.paid_to or '-'} • {(e.description or '-')[:55]}",
            "branch": short_br(e.branch_id),
            "meta": e.payment_method or "Cash",
            "url": f"/transactions/monthly-expense-log?expense_head_id={e.expense_head_id}&branch_id={e.branch_id}&highlight=EXP-{e.id}",
        } for e, head_name in exp_rows]
        if exp_items:
            group_map["expenses"] = {"key": "expenses", "label": "Branch Expenses", "icon": "bi-wallet2", "items": exp_items}
    except Exception as exc:
        print(f"Global search error [expenses]: {exc}")

    # 5. HQ Financial Entries (AdminFinancialEntry)
    try:
        hq_filters = [
            AdminFinancialEntry.category.ilike(like_pat),
            AdminFinancialEntry.description.ilike(like_pat),
            cast(AdminFinancialEntry.payment_method, String).ilike(like_pat),
        ]
        target_hq = hq_id if hq_id is not None else pure_num
        if target_hq is not None:
            hq_filters.append(AdminFinancialEntry.id == target_hq)

        hq_rows = (
            AdminFinancialEntry.query
            .filter(AdminFinancialEntry.is_deleted == False, or_(*hq_filters))
            .order_by(AdminFinancialEntry.id.desc())
            .limit(6)
            .all()
        )
        hq_items = [{
            "badge": f"HQ-{h.id}",
            "badge_cls": "success" if h.entry_type == "CASH_IN" else "secondary",
            "title": f"{h.category} — Rs. {float(h.amount or 0):,.0f}",
            "subtitle": f"{h.entry_type} • {h.entry_date.strftime('%d-%b-%Y') if h.entry_date else ''} • {(h.description or '-')[:50]}",
            "branch": short_br(h.branch_id) if h.branch_id else "Head Office",
            "meta": h.payment_method or "Cash",
            "url": f"/admin/financials?tab=accounting&q=HQ-{h.id}&date={h.entry_date.strftime('%Y-%m-%d') if h.entry_date else ''}",
        } for h in hq_rows]
        if hq_items:
            group_map["hq_entries"] = {"key": "hq_entries", "label": "HQ Financial Entries", "icon": "bi-bank", "items": hq_items}
    except Exception as exc:
        print(f"Global search error [hq_entries]: {exc}")

    # 6. Employees & Portal Users
    people_items = []
    try:
        emp_filters = [
            Employee.name.ilike(like_pat),
            Employee.phone.ilike(like_pat),
            Employee.cnic.ilike(like_pat),
            Employee.designation.ilike(like_pat),
        ]
        if len(digits_only) >= 4:
            emp_filters.append(_norm_digits(Employee.phone).ilike(f"%{digits_only}%"))
            emp_filters.append(_norm_digits(Employee.cnic).ilike(f"%{digits_only}%"))

        emp_rows = (
            Employee.query
            .filter(or_(*emp_filters))
            .order_by(Employee.is_active.desc(), Employee.name.asc())
            .limit(4)
            .all()
        )
        for emp in emp_rows:
            people_items.append({
                "badge": "EMP",
                "badge_cls": "info",
                "title": emp.name,
                "subtitle": f"{emp.designation or 'Employee'} • {emp.phone or '-'} • Rs. {float(emp.base_salary or 0):,.0f}",
                "branch": short_br(emp.branch_id),
                "meta": "Active" if emp.is_active else "Inactive",
                "url": f"/admin/payroll?q={quote_plus(emp.name)}",
            })
    except Exception as exc:
        print(f"Global search error [employees]: {exc}")

    try:
        user_rows = (
            db.session.query(User, Role.role.label("role_name"))
            .outerjoin(Role, Role.id == User.role_id)
            .filter(or_(User.name.ilike(like_pat), User.email.ilike(like_pat)))
            .order_by(User.is_active.desc(), User.name.asc())
            .limit(4)
            .all()
        )
        for u, role_name in user_rows:
            people_items.append({
                "badge": (role_name or "USER").upper(),
                "badge_cls": "secondary",
                "title": u.name,
                "subtitle": f"{u.email} • Portal Account",
                "branch": short_br(u.branch_id) if u.branch_id else "All",
                "meta": "Active" if u.is_active else "Inactive",
                "url": f"/users/view?q={quote_plus(u.name)}",
            })
    except Exception as exc:
        print(f"Global search error [users]: {exc}")

    if people_items:
        group_map["people"] = {"key": "people", "label": "Employees & Users", "icon": "bi-people", "items": people_items[:6]}

    # 7. Referred Doctors & Non-Doctors
    try:
        refd_filters = [
            Referred.name.ilike(like_pat),
            Referred.contact_no.ilike(like_pat),
            Referred.location.ilike(like_pat),
            Referred.specialization.ilike(like_pat),
        ]
        if len(digits_only) >= 4:
            refd_filters.append(_norm_digits(Referred.contact_no).ilike(f"%{digits_only}%"))

        refd_rows = (
            Referred.query
            .filter(or_(*refd_filters))
            .order_by(Referred.is_active.desc(), Referred.name.asc())
            .limit(6)
            .all()
        )
        refd_items = [{
            "badge": "Ref Dr" if r.is_doctor else "Non-Dr",
            "badge_cls": "primary" if r.is_doctor else "info",
            "title": r.name,
            "subtitle": f"{r.contact_no or '-'} • {r.location or '-'} • {r.specialization or '-'}",
            "branch": "Directory",
            "meta": "Active" if r.is_active else "Inactive",
            "url": f"/registrations/referred-registration?q={quote_plus(r.name)}",
        } for r in refd_rows]
        if refd_items:
            group_map["referred"] = {"key": "referred", "label": "Referred Doctors & Agents", "icon": "bi-person-vcard", "items": refd_items}
    except Exception as exc:
        print(f"Global search error [referred]: {exc}")

    # 8. Tests Catalog & Inventory Units
    catalog_items = []
    try:
        test_rows = (
            Test_registration.query
            .filter(or_(Test_registration.test_name.ilike(like_pat), Test_registration.category.ilike(like_pat)))
            .order_by(Test_registration.is_active.desc(), Test_registration.test_name.asc())
            .limit(4)
            .all()
        )
        for t in test_rows:
            catalog_items.append({
                "badge": "TEST",
                "badge_cls": "success",
                "title": t.test_name,
                "subtitle": f"{t.category or 'Other'} • Rs. {float(t.charges or 0):,.0f}",
                "branch": "Catalog",
                "meta": "Active" if t.is_active else "Inactive",
                "url": f"/registrations/view-test?q={quote_plus(t.test_name)}",
            })
    except Exception as exc:
        print(f"Global search error [tests]: {exc}")

    try:
        inv_q = q.replace("TMC-INV:", "").replace("tmc-inv:", "").lstrip("#").strip() or q
        inv_like = f"%{inv_q}%"
        inv_rows = (
            db.session.query(InventoryUnit, InventoryBatch.batch_code.label("batch_code"))
            .outerjoin(InventoryBatch, InventoryBatch.id == InventoryUnit.batch_id)
            .filter(or_(
                InventoryUnit.unit_code.ilike(inv_like),
                InventoryUnit.custom_item_name.ilike(inv_like),
                InventoryUnit.lot_number.ilike(inv_like),
                InventoryBatch.batch_code.ilike(inv_like),
            ))
            .order_by(InventoryUnit.id.desc())
            .limit(4)
            .all()
        )
        for u, batch_code in inv_rows:
            item_meta = INVENTORY_ITEM_META.get(u.item_type, {})
            item_label = u.custom_item_name or item_meta.get("label") or u.item_type
            catalog_items.append({
                "badge": f"#{u.unit_code}",
                "badge_cls": "dark",
                "title": item_label,
                "subtitle": f"Batch: {batch_code or '-'} • Status: {u.status}",
                "branch": short_br(u.branch_id) if u.branch_id else "Central Store",
                "meta": u.status,
                "url": f"/inventory/admin?q={quote_plus(u.unit_code)}",
            })
    except Exception as exc:
        print(f"Global search error [inventory]: {exc}")

    if catalog_items:
        group_map["catalog_inventory"] = {"key": "catalog_inventory", "label": "Tests & Inventory", "icon": "bi-box-seam", "items": catalog_items[:6]}

    # Smart priority ordering
    if ref_id is not None:
        order = ["refunds", "bookings", "deleted", "expenses", "hq_entries", "people", "referred", "catalog_inventory"]
    elif exp_id is not None:
        order = ["expenses", "hq_entries", "bookings", "refunds", "deleted", "people", "referred", "catalog_inventory"]
    elif hq_id is not None:
        order = ["hq_entries", "expenses", "bookings", "refunds", "deleted", "people", "referred", "catalog_inventory"]
    else:
        order = ["bookings", "refunds", "expenses", "hq_entries", "people", "referred", "deleted", "catalog_inventory"]

    groups = [group_map[k] for k in order if k in group_map]
    total = sum(len(g["items"]) for g in groups)
    return {"query": q, "total": total, "groups": groups}
