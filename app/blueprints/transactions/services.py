import datetime, os, time, uuid
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import cast, String
from werkzeug.utils import secure_filename
from app.extensions import db
from app.models import Expense_head, Branch, User
from app.models.expenses import Expenses, PaymentTransaction, ExpenseAuditLog
from app.utils.timezone import to_local

ALLOWED_PAYMENT_METHODS = {"Cash", "Card", "Online", "Other"}
ALLOWED_RECEIPT_MIME_TYPES = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/heic": ".heic",
    "image/heif": ".heif",
}
ALLOWED_RECEIPT_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".heif"}
MAX_RECEIPT_BYTES = 10 * 1024 * 1024  # 10 MB


def _format_expense(exp, branch_name=None, created_by_name=None, expense_head_name=None):
    return {
        "id": exp.id,
        "branch": branch_name or "-",
        "expense_head": expense_head_name or "-",
        "expense_head_id": exp.expense_head_id,
        "employee_id": exp.employee_id,
        "employee_expense_type": getattr(exp, "employee_expense_type", None),
        "overtime_hours": getattr(exp, "overtime_hours", None),
        "amount": exp.amount,
        "description": exp.description or "-",
        "is_deleted": exp.is_deleted,
        "ref_no": exp.ref_no or "-",
        "payment_method": exp.payment_method or "Cash",
        "paid_to": exp.paid_to or "-",
        "receipt_photo_url": exp.receipt_photo_url or None,
        "created_by": created_by_name or "-",
        "approved_by": exp.approved_by or created_by_name or "-",
        "updated_by": exp.updated_by,
        "created_at": exp.created_at,
        "updated_at": exp.updated_at,
    }


def _resolve_head_name(head_id):
    if not head_id:
        return None
    h = db.session.get(Expense_head, int(head_id))
    return h.name if h else None


def _log_expense_audit(exp, action, actor_id=None, actor_role=None, details=None, head_name=None, photo_url=None):
    """Appends an immutable ExpenseAuditLog entry inside the active transaction."""
    resolved_head = head_name or _resolve_head_name(exp.expense_head_id)
    entry = ExpenseAuditLog(
        expense_id=exp.id,
        branch_id=exp.branch_id,
        action=action,
        actor_id=int(actor_id) if actor_id is not None and str(actor_id).isdigit() else None,
        actor_role=(str(actor_role).strip() if actor_role else None),
        expense_head_name=resolved_head,
        amount=int(round(float(exp.amount or 0))),
        paid_to=(exp.paid_to or None),
        payment_method=(exp.payment_method or None),
        description=(exp.description or None),
        photo_url=photo_url if photo_url is not None else exp.receipt_photo_url,
        details=details,
        created_at=datetime.datetime.now(datetime.timezone.utc),
    )
    db.session.add(entry)
    return entry


def upload_expense_photo_to_r2(file_storage, branch_id):
    """Validates an uploaded/captured receipt image and stores it on Cloudflare R2."""
    if not file_storage or not getattr(file_storage, "filename", ""):
        raise ValueError("No photo file provided.")

    safe_name = secure_filename(file_storage.filename) or "receipt.jpg"
    ext = os.path.splitext(safe_name)[1].lower()
    content_type = (file_storage.mimetype or "").lower().strip()

    if content_type not in ALLOWED_RECEIPT_MIME_TYPES:
        if ext in ALLOWED_RECEIPT_EXTS:
            ext_to_mime = {
                ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg",
                ".png": "image/png",
                ".webp": "image/webp",
                ".gif": "image/gif",
                ".heic": "image/heic",
                ".heif": "image/heif",
            }
            content_type = ext_to_mime[ext]
        else:
            raise ValueError("Unsupported file type. Please upload a JPG, PNG, WEBP, or HEIC image.")

    if not ext or ext not in ALLOWED_RECEIPT_EXTS:
        ext = ALLOWED_RECEIPT_MIME_TYPES.get(content_type, ".jpg")

    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise ValueError("Uploaded photo is empty.")
    if len(raw_bytes) > MAX_RECEIPT_BYTES:
        raise ValueError("Photo exceeds the 10 MB limit. Please capture or upload a smaller image.")

    from app.blueprints.uploads.services import get_r2_client

    s3 = get_r2_client()
    bucket = os.environ.get("R2_BUCKET_NAME")
    public_domain = (os.environ.get("R2_PUBLIC_DOMAIN") or "").rstrip("/")
    if not bucket or not public_domain:
        raise EnvironmentError("Cloudflare R2 bucket or public domain is not configured.")

    file_key = f"expense_receipts/branch_{branch_id}/{uuid.uuid4().hex}{ext}"
    s3.put_object(
        Bucket=bucket,
        Key=file_key,
        Body=raw_bytes,
        ContentType=content_type,
    )
    return f"{public_domain}/{file_key}"


def _is_salary_advance_head(expense_head_id, branch_id=None):
    from app.utils.expense_head_mapping import is_expense_head_for_role
    return is_expense_head_for_role(expense_head_id, "salary_advance", branch_id=branch_id)


def _is_overtime_head(expense_head_id, branch_id=None):
    from app.utils.expense_head_mapping import is_expense_head_for_role
    return is_expense_head_for_role(expense_head_id, "overtime", branch_id=branch_id)


def _is_system_managed_expense_head(expense_head_id, branch_id=None):
    from app.utils.expense_head_mapping import is_expense_head_for_role
    return (
        is_expense_head_for_role(expense_head_id, "refund", branch_id=branch_id)
        or is_expense_head_for_role(expense_head_id, "referred_share", branch_id=branch_id)
    )


def get_branch_active_employees_for_advance(branch_id, user_role=None):
    """Returns active employees strictly belonging to the staff's current branch with transparent OT rates (base salary hidden from staff)."""
    try:
        from app.models.payroll import Employee
        from app.utils.expense_head_mapping import resolve_system_expense_head_id

        mapped_adv_id = resolve_system_expense_head_id("salary_advance", branch_id=branch_id)
        mapped_ot_id = resolve_system_expense_head_id("overtime", branch_id=branch_id)

        adv_heads = Expense_head.query.filter(
            Expense_head.name.ilike("%advance%"),
            ~Expense_head.name.ilike("%overtime%"),
        ).all()
        adv_head_ids = [h.id for h in adv_heads]
        if mapped_adv_id and mapped_adv_id not in adv_head_ids:
            adv_head_ids.insert(0, mapped_adv_id)

        ot_heads = Expense_head.query.filter(Expense_head.name.ilike("%overtime%")).all()
        ot_head_ids = [h.id for h in ot_heads]
        if mapped_ot_id and mapped_ot_id not in ot_head_ids:
            ot_head_ids.insert(0, mapped_ot_id)

        emps = (
            Employee.query
            .filter_by(branch_id=int(branch_id), is_active=True)
            .order_by(Employee.name.asc())
            .all()
        ) if branch_id else []
        is_admin = (str(user_role or "").lower() == "admin")
        emp_payload = []
        for e in emps:
            rate_info = e.get_overtime_rate_info()
            emp_payload.append({
                "id": e.id,
                "name": e.name,
                "designation": e.designation or "",
                "daily_working_hours": rate_info["daily_working_hours"],
                "working_days_per_month": rate_info["working_days_per_month"],
                "overtime_multiplier": rate_info["overtime_multiplier"],
                "base_hourly_rate": rate_info["base_hourly_rate"],
                "hourly_ot_rate": rate_info["hourly_rate"],
                "is_custom_ot_rate": rate_info["is_custom"],
                "shift_timing": e.shift_timing or "",
                "ot_formula": rate_info["formula_admin"] if is_admin else rate_info["formula_staff"],
            })
        return {
            "advance_expense_head_id": mapped_adv_id or (adv_head_ids[0] if adv_head_ids else None),
            "advance_expense_head_ids": adv_head_ids,
            "overtime_expense_head_id": mapped_ot_id or (ot_head_ids[0] if ot_head_ids else None),
            "overtime_expense_head_ids": ot_head_ids,
            "employees": emp_payload,
        }, 200
    except Exception as e:
        return {"error": str(e)}, 500

def create_expense(data):
    """Creates an expense and an associated 'OUT' payment transaction."""
    try:
        # Required fields validation
        required_fields = ["Branch_id", "created_by", "expense_head_id", "amount"]
        if not all(data.get(field) for field in required_fields):
            return {"error": "Missing required fields: Branch_id, created_by, expense_head_id, amount"}, 400
        if not (data.get("approved_by") or "").strip():
            return {"error": "Approved By is required."}, 400

        # Validate amount
        try:
            amount = float(data["amount"])
        except (TypeError, ValueError):
            return {"error": "Amount must be a valid number"}, 400

        payment_method = data.get("payment_method", "Cash")
        if payment_method not in ALLOWED_PAYMENT_METHODS:
            return {"error": f"Invalid payment method. Allowed: {ALLOWED_PAYMENT_METHODS}"}, 400

        branch_id_int = int(data["Branch_id"])
        head_id_int = int(data["expense_head_id"])
        if str(data.get("actor_role") or "").strip().lower() == "staff" and _is_system_managed_expense_head(head_id_int, branch_id=branch_id_int):
            return {"error": "Refund and Referral Share expenses are system-managed and cannot be added manually by staff."}, 403
        employee_id_int = None
        emp_exp_type = None
        ot_hours_val = None
        ot_meta = None
        paid_to_val = (data.get("paid_to") or "").strip()
        desc_val = (data.get("description") or "").strip()

        if _is_salary_advance_head(head_id_int, branch_id=branch_id_int):
            from app.models.payroll import Employee
            raw_emp_id = data.get("employee_id")
            if not raw_emp_id or not str(raw_emp_id).strip().isdigit():
                return {"error": "Please select an employee for Employee Salary Advance."}, 400
            emp = db.session.get(Employee, int(raw_emp_id))
            if not emp or not emp.is_active:
                return {"error": "Selected employee was not found or is inactive."}, 404
            if int(emp.branch_id) != branch_id_int:
                return {"error": "You can only issue salary advances to employees of your own branch."}, 403
            employee_id_int = emp.id
            emp_exp_type = "ADVANCE"
            if not paid_to_val:
                paid_to_val = emp.name

        elif _is_overtime_head(head_id_int, branch_id=branch_id_int):
            from app.models.payroll import Employee
            from zoneinfo import ZoneInfo
            raw_emp_id = data.get("employee_id")
            if not raw_emp_id or not str(raw_emp_id).strip().isdigit():
                return {"error": "Please select an employee for Employee Overtime."}, 400
            emp = db.session.get(Employee, int(raw_emp_id))
            if not emp or not emp.is_active:
                return {"error": "Selected employee was not found or is inactive."}, 404
            if int(emp.branch_id) != branch_id_int:
                return {"error": "You can only pay overtime to employees of your own branch."}, 403
            employee_id_int = emp.id
            emp_exp_type = "OVERTIME"
            if not paid_to_val:
                paid_to_val = emp.name

            raw_hrs = data.get("overtime_hours")
            if raw_hrs is not None and str(raw_hrs).strip() != "":
                try:
                    ot_hours_val = round(float(raw_hrs), 4)
                    if ot_hours_val < 0:
                        return {"error": "Overtime hours cannot be negative."}, 400
                except (TypeError, ValueError):
                    return {"error": "Overtime hours must be a valid number."}, 400

            rate_info = emp.get_overtime_rate_info()
            calc_amt = round(rate_info["hourly_rate"] * (ot_hours_val or 0.0), 0) if ot_hours_val else 0.0
            calc_mode = str(data.get("overtime_calc_mode") or "AUTO").strip().upper()
            if calc_mode not in ("AUTO", "MANUAL"):
                calc_mode = "MANUAL" if (not ot_hours_val or abs(amount - calc_amt) > 1.0) else "AUTO"
            if calc_mode == "AUTO" and ot_hours_val and calc_amt > 0 and amount <= 0:
                amount = calc_amt

            formula_snap = rate_info["formula_admin"]
            if ot_hours_val:
                formula_snap += f" × {ot_hours_val:g} OT hrs = Rs. {calc_amt:,.0f}"
                if abs(amount - calc_amt) > 0.5:
                    formula_snap += f" (Manual override: Rs. {amount:,.0f})"
            else:
                formula_snap += f" (Manual flat OT: Rs. {amount:,.0f})"

            if not desc_val:
                desc_val = f"Overtime ({ot_hours_val:g} hrs)" if ot_hours_val else "Overtime payout"

            now_local_ot = datetime.datetime.now(ZoneInfo("Asia/Karachi"))
            lab_work_date = (now_local_ot - datetime.timedelta(days=1)).date() if now_local_ot.hour < 8 else now_local_ot.date()
            ot_meta = {
                "emp_id": emp.id,
                "branch_id": branch_id_int,
                "work_date": lab_work_date,
                "calc_mode": calc_mode,
                "hours": ot_hours_val,
                "rate": rate_info["hourly_rate"],
                "calc_amt": calc_amt,
                "amount": amount,
                "formula": formula_snap,
                "reason": desc_val,
            }

        # Start Atomic Transaction
        with db.session.begin_nested():
            # 1. Create the Expense record
            exp = Expenses(
                branch_id=int(data["Branch_id"]),
                expense_head_id=head_id_int,
                employee_id=employee_id_int,
                employee_expense_type=emp_exp_type,
                overtime_hours=ot_hours_val,
                amount=amount,
                description=desc_val or data.get("description"),
                is_deleted=False,
                ref_no=data.get("ref_no"),
                payment_method=payment_method,
                paid_to=paid_to_val,
                approved_by=data.get("approved_by") or data.get("approved_by_name"),
                created_by=int(data["created_by"]),
                updated_by=int(data.get("created_by"))
            )
            db.session.add(exp)
            db.session.flush() # Generates exp.id for the next step

            ot_approval_status = "APPROVED" if str(data.get("actor_role") or "").lower() == "admin" else "PENDING"
            if ot_meta:
                from app.models.payroll import EmployeeOvertimeLog
                db.session.add(EmployeeOvertimeLog(
                    employee_id=ot_meta["emp_id"],
                    branch_id=ot_meta["branch_id"],
                    work_date=ot_meta["work_date"],
                    payout_mode="CASH_EXPENSE",
                    calculation_mode=ot_meta["calc_mode"],
                    hours=ot_meta["hours"],
                    hourly_rate_used=ot_meta["rate"],
                    calculated_amount=ot_meta["calc_amt"],
                    amount=ot_meta["amount"],
                    formula_snapshot=ot_meta["formula"],
                    reason=ot_meta["reason"],
                    expense_id=exp.id,
                    approval_status=ot_approval_status,
                    created_by=exp.created_by,
                ))

            # 2. Create the PaymentTransaction record
            transaction = PaymentTransaction(
                branch_id=exp.branch_id,
                expense_id=exp.id,
                amount=exp.amount,
                direction="OUT",
                payment_type=payment_method,
                transaction_type="Expense",
                created_by=exp.created_by,
                payment_date=datetime.datetime.now(datetime.timezone.utc)
            )
            db.session.add(transaction)

            # 3. Record immutable audit log
            _log_expense_audit(
                exp,
                action="CREATED",
                actor_id=exp.created_by,
                actor_role=data.get("actor_role"),
                details=f"Recorded expense of Rs. {int(round(float(exp.amount or 0))):,} ({payment_method})",
            )

        db.session.commit()
        review_sent = bool(ot_meta and ot_approval_status == "PENDING")
        msg = (
            f"Overtime cash expense of Rs. {int(round(amount)):,} recorded. Reviewal has been sent to Admin."
            if review_sent
            else "Expense created and transaction recorded successfully"
        )
        return {
            "message": msg,
            "id": exp.id,
            "review_sent_to_admin": review_sent,
        }, 201

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        return {"error": str(e)}, 500


def create_month_end_overtime_request(data):
    """
    Staff (or Admin) submits a Month-End Overtime Request (no cash expense created!).
    Calculates the 1.5x Time-and-a-Half amount automatically and sends to Admin Approvals.
    """
    try:
        from app.models.payroll import Employee, EmployeeOvertimeLog
        from zoneinfo import ZoneInfo

        branch_id = data.get("branch_id")
        created_by = data.get("created_by")
        raw_emp_id = data.get("employee_id")
        if not raw_emp_id or not str(raw_emp_id).strip().isdigit():
            return {"error": "Please select an employee."}, 400
        emp = db.session.get(Employee, int(raw_emp_id))
        if not emp or not emp.is_active:
            return {"error": "Selected employee not found or inactive."}, 404
        if branch_id and str(data.get("actor_role") or "").lower() != "admin" and int(emp.branch_id) != int(branch_id):
            return {"error": "You can only request overtime for employees of your own branch."}, 403

        raw_hrs = data.get("hours")
        try:
            ot_hours = round(float(raw_hrs), 4)
        except (TypeError, ValueError):
            return {"error": "Please enter valid overtime duration (hours & minutes)."}, 400
        if ot_hours <= 0 or ot_hours > 24:
            return {"error": "Overtime duration must be greater than 0 minutes (up to 24 hours)."}, 400

        rate_info = emp.get_overtime_rate_info()
        hourly_rate = rate_info["hourly_rate"]
        calc_amt = round(hourly_rate * ot_hours, 0)
        reason = (data.get("reason") or "").strip() or f"Month-end overtime request ({ot_hours:g} hrs)"

        formula_snap = f"{rate_info['formula_admin']} × {ot_hours:g} OT hrs = Rs. {calc_amt:,.0f}"
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        now_local = datetime.datetime.now(ZoneInfo("Asia/Karachi"))
        work_date = (now_local - datetime.timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()
        is_admin = str(data.get("actor_role") or "").lower() == "admin"

        ot_log = EmployeeOvertimeLog(
            employee_id=emp.id,
            branch_id=emp.branch_id,
            work_date=work_date,
            payout_mode="PAYROLL_ACCRUED",
            calculation_mode="AUTO",
            hours=ot_hours,
            hourly_rate_used=hourly_rate,
            calculated_amount=calc_amt,
            amount=calc_amt,
            formula_snapshot=formula_snap,
            reason=reason,
            expense_id=None,
            approval_status="APPROVED" if is_admin else "PENDING",
            created_by=int(created_by) if created_by and str(created_by).isdigit() else None,
            created_at=now_utc,
        )
        db.session.add(ot_log)
        db.session.commit()

        msg = (
            f"Month-end overtime ({ot_hours:g} hrs = Rs. {calc_amt:,.0f}) for {emp.name} added to payroll."
            if is_admin
            else f"Month-end overtime request ({ot_hours:g} hrs) for {emp.name} has been sent to Admin for review & approval!"
        )
        return {
            "message": msg,
            "id": ot_log.id,
            "review_sent_to_admin": not is_admin,
        }, 201
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def update_expense(expense_id, data):
    """Updates an expense and synchronizes the associated payment transaction."""
    try:
        exp = Expenses.query.get(expense_id)
        if not exp:
            return {"error": "Expense not found"}, 404
        if getattr(exp, "payroll_issuance_id", None):
            return {"error": "This salary advance has already been deducted in an issued payroll and cannot be modified."}, 400

        # Snapshot before edit for audit diff
        old_snap = {
            "head_id": exp.expense_head_id,
            "head_name": _resolve_head_name(exp.expense_head_id) or "-",
            "amount": int(round(float(exp.amount or 0))),
            "payment_method": exp.payment_method or "Cash",
            "paid_to": (exp.paid_to or "").strip(),
            "approved_by": (exp.approved_by or "").strip(),
            "ref_no": (exp.ref_no or "").strip(),
            "description": (exp.description or "").strip(),
        }

        # Update Descriptive Fields
        if "description" in data: exp.description = data.get("description")
        if "ref_no" in data: exp.ref_no = data.get("ref_no")
        if "paid_to" in data: exp.paid_to = data.get("paid_to")
        if "approved_by" in data: exp.approved_by = data.get("approved_by")
        if "updated_by" in data: exp.updated_by = int(data["updated_by"])
        if "expense_head_id" in data and data.get("expense_head_id"):
            exp.expense_head_id = int(data["expense_head_id"])

        if _is_salary_advance_head(exp.expense_head_id):
            from app.models.payroll import Employee
            raw_emp_id = data.get("employee_id", exp.employee_id)
            if not raw_emp_id or not str(raw_emp_id).strip().isdigit():
                return {"error": "Please select an employee for Employee Salary Advance."}, 400
            emp = db.session.get(Employee, int(raw_emp_id))
            if not emp:
                return {"error": "Selected employee not found."}, 404
            if int(emp.branch_id) != int(exp.branch_id):
                return {"error": "Employee must belong to the expense's branch."}, 403
            exp.employee_id = emp.id
            exp.employee_expense_type = "ADVANCE"
            exp.overtime_hours = None
            if not (exp.paid_to or "").strip():
                exp.paid_to = emp.name
        elif _is_overtime_head(exp.expense_head_id):
            from app.models.payroll import Employee, EmployeeOvertimeLog
            raw_emp_id = data.get("employee_id", exp.employee_id)
            if not raw_emp_id or not str(raw_emp_id).strip().isdigit():
                return {"error": "Please select an employee for Employee Overtime."}, 400
            emp = db.session.get(Employee, int(raw_emp_id))
            if not emp:
                return {"error": "Selected employee not found."}, 404
            if int(emp.branch_id) != int(exp.branch_id):
                return {"error": "Employee must belong to the expense's branch."}, 403
            exp.employee_id = emp.id
            exp.employee_expense_type = "OVERTIME"
            if "overtime_hours" in data:
                raw_h = data.get("overtime_hours")
                exp.overtime_hours = round(float(raw_h), 2) if (raw_h is not None and str(raw_h).strip() != "") else None
            if not (exp.paid_to or "").strip():
                exp.paid_to = emp.name
            linked_ot = EmployeeOvertimeLog.query.filter_by(expense_id=exp.id).first()
            if linked_ot:
                linked_ot.employee_id = emp.id
                linked_ot.hours = exp.overtime_hours
                if "amount" in data:
                    try:
                        linked_ot.amount = float(data["amount"])
                    except (TypeError, ValueError):
                        pass
                if "description" in data:
                    linked_ot.reason = (data.get("description") or "").strip()
        else:
            exp.employee_id = None
            exp.employee_expense_type = None
            exp.overtime_hours = None

        # Update Financial Fields and Sync
        if "amount" in data:
            try:
                exp.amount = float(data["amount"])
            except (TypeError, ValueError):
                return {"error": "Amount must be a valid number"}, 400

        if "payment_method" in data:
            if data["payment_method"] not in ALLOWED_PAYMENT_METHODS:
                return {"error": "Invalid payment method"}, 400
            exp.payment_method = data["payment_method"]

        # SYNC with PaymentTransaction
        trans = PaymentTransaction.query.filter_by(expense_id=expense_id).first()
        if trans:
            if "amount" in data: trans.amount = exp.amount
            if "payment_method" in data: trans.payment_type = exp.payment_method
            # Sync branch if it was updated
            if "Branch_id" in data: 
                exp.branch_id = int(data["Branch_id"])
                trans.branch_id = exp.branch_id

        # Compute exact human-readable change diff for audit trail
        changes = []
        new_head_name = _resolve_head_name(exp.expense_head_id) or "-"
        if exp.expense_head_id != old_snap["head_id"]:
            changes.append(f"Head: {old_snap['head_name']} → {new_head_name}")
        new_amt = int(round(float(exp.amount or 0)))
        if new_amt != old_snap["amount"]:
            changes.append(f"Amount: Rs. {old_snap['amount']:,} → Rs. {new_amt:,}")
        if (exp.payment_method or "Cash") != old_snap["payment_method"]:
            changes.append(f"Method: {old_snap['payment_method']} → {exp.payment_method}")
        if (exp.paid_to or "").strip() != old_snap["paid_to"]:
            changes.append(f"Paid To: '{old_snap['paid_to'] or '-'}' → '{(exp.paid_to or '').strip() or '-'}'")
        if (exp.approved_by or "").strip() != old_snap["approved_by"]:
            changes.append(f"Approved By: '{old_snap['approved_by'] or '-'}' → '{(exp.approved_by or '').strip() or '-'}'")
        if (exp.ref_no or "").strip() != old_snap["ref_no"]:
            changes.append(f"Ref No: '{old_snap['ref_no'] or '-'}' → '{(exp.ref_no or '').strip() or '-'}'")
        if (exp.description or "").strip() != old_snap["description"]:
            changes.append("Description updated")

        _log_expense_audit(
            exp,
            action="UPDATED",
            actor_id=data.get("updated_by"),
            actor_role=data.get("actor_role"),
            head_name=new_head_name,
            details="; ".join(changes) if changes else "Expense updated (no field changes)",
        )

        db.session.commit()
        return {"message": "Expense and transaction updated successfully"}, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500


def toggle_expense_deleted(expense_id, is_deleted, actor_id=None, actor_role=None, reason=None):
    """Soft deletes/restores an expense, syncs PaymentTransaction, and logs immutable audit trail."""
    try:
        exp = Expenses.query.get(expense_id)
        if not exp:
            return {"error": "Expense not found"}, 404
        if getattr(exp, "payroll_issuance_id", None):
            return {"error": "This salary advance has already been deducted in an issued payroll and cannot be modified."}, 400

        exp.is_deleted = bool(is_deleted)
        if actor_id is not None and str(actor_id).isdigit():
            exp.updated_by = int(actor_id)

        # Financial Integrity Sync
        from app.models.payroll import EmployeeOvertimeLog
        linked_ot = EmployeeOvertimeLog.query.filter_by(expense_id=expense_id).first()
        if linked_ot:
            linked_ot.is_deleted = bool(exp.is_deleted)

        if exp.is_deleted:
            # Remove from transaction table so it doesn't affect financial reports
            PaymentTransaction.query.filter_by(expense_id=expense_id).delete()
        else:
            # Re-create transaction if restored (avoid duplicate if already present)
            existing_trans = PaymentTransaction.query.filter_by(expense_id=expense_id).first()
            if not existing_trans:
                restored_trans = PaymentTransaction(
                    branch_id=exp.branch_id,
                    expense_id=exp.id,
                    amount=exp.amount,
                    direction="OUT",
                    payment_type=exp.payment_method,
                    transaction_type="Expense",
                    created_by=exp.updated_by or exp.created_by,
                    payment_date=exp.created_at or datetime.datetime.now(datetime.timezone.utc)
                )
                db.session.add(restored_trans)

        clean_reason = (str(reason).strip() if reason else "")
        if exp.is_deleted:
            detail_msg = f"Deleted expense of Rs. {int(round(float(exp.amount or 0))):,}"
            if clean_reason:
                detail_msg += f" — Reason: {clean_reason}"
        else:
            detail_msg = f"Restored expense of Rs. {int(round(float(exp.amount or 0))):,}"

        _log_expense_audit(
            exp,
            action="DELETED" if exp.is_deleted else "RESTORED",
            actor_id=actor_id,
            actor_role=actor_role,
            details=detail_msg,
        )

        db.session.commit()
        state = "deleted" if exp.is_deleted else "restored"
        return {"message": f"Expense {state} successfully"}, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500


def attach_expense_photo_service(expense_id, file_storage, actor_id=None, actor_role=None, user_branch_id=None):
    """Uploads a receipt photo to Cloudflare R2, links it to the expense, and records an audit entry."""
    try:
        exp = Expenses.query.get(expense_id)
        if not exp:
            return {"error": "Expense not found."}, 404
        if (actor_role or "").lower() != "admin" and user_branch_id and int(exp.branch_id) != int(user_branch_id):
            return {"error": "You can only attach photos to expenses of your own branch."}, 403

        had_photo = bool(exp.receipt_photo_url)
        photo_url = upload_expense_photo_to_r2(file_storage, exp.branch_id)

        exp.receipt_photo_url = photo_url
        if actor_id is not None and str(actor_id).isdigit():
            exp.updated_by = int(actor_id)
        db.session.add(exp)

        _log_expense_audit(
            exp,
            action="PHOTO_ATTACHED",
            actor_id=actor_id,
            actor_role=actor_role,
            photo_url=photo_url,
            details="Receipt photo replaced" if had_photo else "Receipt photo attached",
        )
        db.session.commit()
        return {
            "message": "Receipt photo attached successfully.",
            "expense_id": exp.id,
            "receipt_photo_url": photo_url,
        }, 200
    except ValueError as ve:
        return {"error": str(ve)}, 400
    except Exception as e:
        db.session.rollback()
        print("Error in attach_expense_photo_service:", e)
        return {"error": str(e)}, 500


def remove_expense_photo_service(expense_id, actor_id=None, actor_role=None, user_branch_id=None):
    """Detaches receipt photo URL from an expense and logs PHOTO_REMOVED."""
    try:
        exp = Expenses.query.get(expense_id)
        if not exp:
            return {"error": "Expense not found."}, 404
        if (actor_role or "").lower() != "admin" and user_branch_id and int(exp.branch_id) != int(user_branch_id):
            return {"error": "You can only modify expenses of your own branch."}, 403
        if not exp.receipt_photo_url:
            return {"message": "No photo attached to this expense."}, 200

        old_url = exp.receipt_photo_url
        exp.receipt_photo_url = None
        if actor_id is not None and str(actor_id).isdigit():
            exp.updated_by = int(actor_id)
        db.session.add(exp)

        _log_expense_audit(
            exp,
            action="PHOTO_REMOVED",
            actor_id=actor_id,
            actor_role=actor_role,
            photo_url=old_url,
            details="Receipt photo removed from expense",
        )
        db.session.commit()
        return {"message": "Receipt photo removed.", "expense_id": exp.id}, 200
    except Exception as e:
        db.session.rollback()
        print("Error in remove_expense_photo_service:", e)
        return {"error": str(e)}, 500


def get_expense_audit_history_service(branch_id=None, action_filter="all", from_date=None, to_date=None, search_query=None):
    """Admin-only chronological audit history of all expense actions (create, edit, delete, restore, photo)."""
    try:
        from zoneinfo import ZoneInfo
        local_tz = ZoneInfo("Asia/Karachi")

        q = (
            db.session.query(
                ExpenseAuditLog,
                User.name.label("actor_name"),
                Branch.branch_name.label("branch_name"),
                Expenses.is_deleted.label("current_is_deleted"),
                Expenses.receipt_photo_url.label("current_photo_url"),
            )
            .outerjoin(User, User.id == ExpenseAuditLog.actor_id)
            .outerjoin(Branch, Branch.id == ExpenseAuditLog.branch_id)
            .outerjoin(Expenses, Expenses.id == ExpenseAuditLog.expense_id)
        )

        if branch_id and str(branch_id).isdigit():
            q = q.filter(ExpenseAuditLog.branch_id == int(branch_id))

        if from_date:
            try:
                f_dt = datetime.datetime.strptime(from_date, "%Y-%m-%d").replace(hour=0, minute=0, second=0, tzinfo=local_tz)
                q = q.filter(ExpenseAuditLog.created_at >= f_dt.astimezone(datetime.timezone.utc))
            except ValueError:
                pass
        if to_date:
            try:
                t_dt = datetime.datetime.strptime(to_date, "%Y-%m-%d").replace(hour=23, minute=59, second=59, tzinfo=local_tz)
                q = q.filter(ExpenseAuditLog.created_at <= t_dt.astimezone(datetime.timezone.utc))
            except ValueError:
                pass

        rows = q.order_by(ExpenseAuditLog.created_at.desc(), ExpenseAuditLog.id.desc()).limit(500).all()

        all_items = []
        for log, actor_name, branch_name, current_is_deleted, current_photo_url in rows:
            br_short = (branch_name or f"Branch #{log.branch_id}").replace(" Branch", "")
            all_items.append({
                "id": log.id,
                "expense_id": log.expense_id,
                "branch_id": log.branch_id,
                "branch_name": br_short,
                "action": log.action,
                "actor_name": actor_name or "System",
                "actor_role": log.actor_role or "",
                "expense_head": log.expense_head_name or "-",
                "amount": int(log.amount or 0),
                "paid_to": log.paid_to or "-",
                "payment_method": log.payment_method or "Cash",
                "description": log.description or "",
                "photo_url": log.photo_url or current_photo_url or None,
                "details": log.details or "",
                "current_is_deleted": bool(current_is_deleted) if current_is_deleted is not None else False,
                "created_at": to_local(log.created_at, "%d-%b-%Y %I:%M:%S %p") if log.created_at else "-",
            })

        counts = {
            "all": len(all_items),
            "created": sum(1 for x in all_items if x["action"] == "CREATED"),
            "updated": sum(1 for x in all_items if x["action"] == "UPDATED"),
            "deleted": sum(1 for x in all_items if x["action"] == "DELETED"),
            "restored": sum(1 for x in all_items if x["action"] == "RESTORED"),
            "photo": sum(1 for x in all_items if x["action"] in ("PHOTO_ATTACHED", "PHOTO_REMOVED")),
        }

        filtered = all_items
        af = (action_filter or "all").strip().upper()
        if af and af != "ALL":
            if af == "PHOTO":
                filtered = [x for x in filtered if x["action"] in ("PHOTO_ATTACHED", "PHOTO_REMOVED")]
            else:
                filtered = [x for x in filtered if x["action"] == af]

        if search_query and search_query.strip():
            ql = search_query.strip().lower()
            filtered = [
                x for x in filtered
                if ql in f"#{x['expense_id']} {x['branch_name']} {x['actor_name']} {x['expense_head']} {x['paid_to']} {x['description']} {x['details']} {x['action']}".lower()
            ]

        return {"items": filtered, "counts": counts}, 200
    except Exception as e:
        print("Error in get_expense_audit_history_service:", e)
        return {"error": str(e)}, 500


def get_all_expenses(branch_id_str=None, from_date=None, to_date=None, expense_head_id=None):
    try:
        # 1. Date Validation & Setup
        start_dt = None
        end_dt = None

        if from_date and to_date:
            try:
                # Parse strings to date objects
                from_date_obj = datetime.datetime.strptime(from_date, "%Y-%m-%d").date()
                to_date_obj   = datetime.datetime.strptime(to_date, "%Y-%m-%d").date()
            except ValueError:
                # Start/End date must be YYYY-MM-DD
                return {"error": "Date format must be YYYY-MM-DD."}, 400

            if from_date_obj > to_date_obj:
                return {"error": "from_date cannot be greater than to_date."}, 400

            # Create timestamps: Start of Day (00:00:00) -> End of Day (23:59:59)
            start_dt = datetime.datetime.combine(from_date_obj, datetime.time.min)
            end_dt   = datetime.datetime.combine(to_date_obj, datetime.time.max)

        elif from_date or to_date:
            # If only one date is provided, raise error
            return {"error": "Both from_date and to_date are required for date filtering."}, 400

        # 2. Base Query
        query = (
            db.session.query(
                Expenses,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name"),
                Expense_head.name.label("expense_head_name")
            )
            .outerjoin(Branch, Branch.id == Expenses.branch_id)
            .outerjoin(User, User.id == Expenses.created_by)
            .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
            .filter(Expenses.is_deleted == False)
        )

        # 3. Apply Filters
        if branch_id_str:
            query = query.filter(Expenses.branch_id == int(branch_id_str))

        if expense_head_id:
            query = query.filter(Expenses.expense_head_id == int(expense_head_id))

        if start_dt and end_dt:
            query = query.filter(
                Expenses.created_at >= start_dt, 
                Expenses.created_at <= end_dt
            )

        # 4. Execute & Format
        results = query.order_by(Expenses.created_at.desc()).all()

        return [
            _format_expense(e, branch_name, created_by_name, expense_head_name)
            for e, branch_name, created_by_name, expense_head_name in results
        ], 200

    except SQLAlchemyError as e:
        db.session.rollback()
        print(f"Database Error: {str(e)}")
        return {"error": str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        print(f"General Error: {str(e)}")
        return {"error": str(e)}, 500
# Get One by ID (joined)
def get_expense_by_id(expense_id):
    try:
        result = (
            db.session.query(
                Expenses,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name"),
                Expense_head.name.label("expense_head_name")
            )
            .outerjoin(Branch, Branch.id == Expenses.branch_id)
            .outerjoin(User, User.id == Expenses.created_by)
            .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
            .filter(Expenses.id == expense_id)
            .first()
        )
        if not result:
            return {"error": "Expense not found"}, 404

        e, branch_name, created_by_name, expense_head_name = result
        return _format_expense(e, branch_name, created_by_name, expense_head_name), 200
    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500


def get_monthly_expense_log(branch_id, month_str=None, expense_head_id=None):
    """Build an expense log: either monthly report or all-dates report for a selected Expense Head."""
    from calendar import monthrange
    from zoneinfo import ZoneInfo
    from app.helper import get_lab_date_bounds

    branch_label = (
        "All Branches (Consolidated)"
        if branch_id is None
        else (db.session.query(Branch.branch_name).filter(Branch.id == branch_id).scalar() or f"Branch #{branch_id}")
    )

    q = (
        db.session.query(
            Expenses,
            Expense_head.name.label("head_name"),
            User.name.label("created_by_name"),
            Branch.branch_name.label("branch_name"),
        )
        .join(Expense_head, Expense_head.id == Expenses.expense_head_id)
        .outerjoin(User, User.id == Expenses.created_by)
        .outerjoin(Branch, Branch.id == Expenses.branch_id)
        .filter(Expenses.is_deleted == False)
    )

    if branch_id is not None:
        q = q.filter(Expenses.branch_id == branch_id)

    all_dates = expense_head_id is not None
    selected_head_name = None

    if all_dates:
        q = q.filter(Expenses.expense_head_id == expense_head_id)
        selected_head_name = (
            db.session.query(Expense_head.name)
            .filter(Expense_head.id == expense_head_id)
            .scalar()
            or f"Head #{expense_head_id}"
        )
    else:
        year, mon = map(int, month_str.split("-"))
        first_day = f"{year:04d}-{mon:02d}-01"
        last_day = f"{year:04d}-{mon:02d}-{monthrange(year, mon)[1]:02d}"
        start_dt, end_dt = get_lab_date_bounds(first_day, last_day, branch_id)
        q = q.filter(Expenses.created_at >= start_dt, Expenses.created_at <= end_dt)

    order_expr = Expenses.created_at.desc() if all_dates else Expenses.created_at.asc()
    rows = q.order_by(order_expr).all()

    local_tz = ZoneInfo("Asia/Karachi")
    days = {}
    head_summary = {}
    branch_summary = {}
    grand_total = 0.0

    for e, head_name, created_by_name, row_branch_name in rows:
        dt = e.created_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        local_dt = dt.astimezone(local_tz)
        lab_dt = local_dt.date() - datetime.timedelta(days=1) if local_dt.hour < 4 else local_dt.date()
        d = lab_dt.strftime("%Y-%m-%d")
        t_str = local_dt.strftime("%I:%M:%S %p")

        amt = float(e.amount or 0)
        b_name = row_branch_name or "-"
        b_short = b_name.replace(" Branch", "") if b_name != "-" else "-"

        days.setdefault(d, {"rows": [], "total": 0.0})
        days[d]["rows"].append({
            "id": e.id,
            "ref_no": f"EXP-{e.id}",
            "date": d,
            "branch": b_name,
            "branch_short": b_short,
            "expense_head": head_name,
            "detail": e.description or "-",
            "amount": amt,
            "payment_method": e.payment_method or "Cash",
            "paid_to": e.paid_to or "-",
            "created_by": f"{created_by_name or 'System'} @ {t_str}",
            "approved_by": (e.approved_by or "").strip() or "-",
            "authorized_by": (e.approved_by or "").strip() or "-",
        })
        days[d]["total"] += amt

        head_summary.setdefault(head_name, {"head_id": e.expense_head_id, "count": 0, "total": 0.0})
        head_summary[head_name]["count"] += 1
        head_summary[head_name]["total"] += amt

        branch_summary.setdefault(b_name, {"count": 0, "total": 0.0})
        branch_summary[b_name]["count"] += 1
        branch_summary[b_name]["total"] += amt

        grand_total += amt

    active_days = len(days) or 1

    head_breakdown = [
        {
            "head_id": v["head_id"],
            "head": h,
            "count": v["count"],
            "total": v["total"],
            "pct": round(v["total"] / grand_total * 100, 1) if grand_total else 0,
            "avg": round(v["total"] / active_days, 2),
        }
        for h, v in head_summary.items()
    ]

    branch_breakdown = [
        {
            "branch": b,
            "count": v["count"],
            "total": v["total"],
            "pct": round(v["total"] / grand_total * 100, 1) if grand_total else 0,
        }
        for b, v in sorted(branch_summary.items(), key=lambda x: -x[1]["total"])
    ] if branch_id is None else []

    sorted_days = [
        {"date": d, "rows": v["rows"], "total": v["total"]}
        for d, v in sorted(days.items(), reverse=all_dates)
    ]

    date_range_label = None
    if all_dates:
        if days:
            earliest = min(days.keys())
            latest = max(days.keys())
            date_range_label = f"All Dates ({earliest})" if earliest == latest else f"All Dates ({earliest} to {latest})"
        else:
            date_range_label = "All Dates"

    return {
        "branch": branch_label,
        "branch_id": branch_id,
        "is_consolidated": branch_id is None,
        "all_dates": all_dates,
        "expense_head_id": expense_head_id,
        "expense_head_name": selected_head_name,
        "month": month_str,
        "date_range_label": date_range_label,
        "total_expenses": grand_total,
        "daily_average": round(grand_total / active_days, 2),
        "total_transactions": len(rows),
        "active_days": active_days,
        "head_breakdown": head_breakdown,
        "branch_breakdown": branch_breakdown,
        "days": sorted_days,
    }
