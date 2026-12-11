import json
import secrets
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.extensions import db
from app.models.branch import Branch
from app.models.payroll import AttendancePunchLog, BiometricDevice, Employee
from app.utils.timezone import to_local

_SCHEMA_READY = False
LOCAL_TZ = ZoneInfo("Asia/Karachi")


def ensure_attendance_schema():
    """Idempotently ensure biometric columns & tables exist in Postgres."""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    try:
        db.session.execute(
            text("ALTER TABLE employees ADD COLUMN IF NOT EXISTS biometric_user_id VARCHAR(64)")
        )
        db.session.execute(
            text("CREATE INDEX IF NOT EXISTS ix_employees_biometric_user_id ON employees (biometric_user_id)")
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
    db.create_all()
    _SCHEMA_READY = True


def _parse_local_date(date_str):
    if date_str:
        try:
            return datetime.strptime(str(date_str).strip(), "%Y-%m-%d").date()
        except ValueError:
            pass
    now_local = datetime.now(LOCAL_TZ)
    return now_local.date()


def _parse_punch_datetime(raw_dt):
    if not raw_dt:
        return datetime.now(timezone.utc)
    if isinstance(raw_dt, datetime):
        dt = raw_dt
    else:
        s = str(raw_dt).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LOCAL_TZ)
    return dt.astimezone(timezone.utc)


def get_attendance_overview(branch_id=None, date_str=None):
    """Return registered biometric devices, daily employee attendance, and recent punches."""
    ensure_attendance_schema()
    target_date = _parse_local_date(date_str)

    day_start_local = datetime.combine(target_date, datetime.min.time(), tzinfo=LOCAL_TZ)
    day_end_local = day_start_local + timedelta(days=1)
    day_start_utc = day_start_local.astimezone(timezone.utc)
    day_end_utc = day_end_local.astimezone(timezone.utc)

    branches_map = {b.id: b.branch_name for b in Branch.query.all()}

    dev_q = BiometricDevice.query
    if branch_id and str(branch_id).strip().isdigit():
        dev_q = dev_q.filter(BiometricDevice.branch_id == int(branch_id))
    devices = dev_q.order_by(BiometricDevice.id.asc()).all()
    device_map = {d.id: d.name for d in devices}

    emp_q = Employee.query.filter(Employee.is_active.is_(True))
    if branch_id and str(branch_id).strip().isdigit():
        emp_q = emp_q.filter(Employee.branch_id == int(branch_id))
    employees = emp_q.order_by(Employee.branch_id.asc(), Employee.name.asc()).all()

    punch_q = AttendancePunchLog.query.filter(
        AttendancePunchLog.punch_time >= day_start_utc,
        AttendancePunchLog.punch_time < day_end_utc,
    )
    if branch_id and str(branch_id).strip().isdigit():
        punch_q = punch_q.filter(AttendancePunchLog.branch_id == int(branch_id))
    day_punches = punch_q.order_by(AttendancePunchLog.punch_time.asc()).all()

    punches_by_emp = {}
    for p in day_punches:
        if p.employee_id:
            punches_by_emp.setdefault(p.employee_id, []).append(p)

    daily_attendance = []
    present_count = 0
    absent_count = 0
    for emp in employees:
        emp_punches = punches_by_emp.get(emp.id, [])
        check_in_dt = emp_punches[0].punch_time if emp_punches else None
        check_out_dt = emp_punches[-1].punch_time if len(emp_punches) > 1 else None
        worked_hours = None
        if check_in_dt and check_out_dt and check_out_dt > check_in_dt:
            worked_hours = round((check_out_dt - check_in_dt).total_seconds() / 3600.0, 2)

        if not emp_punches:
            status = "Absent"
            absent_count += 1
        elif len(emp_punches) == 1:
            status = "Single Punch"
            present_count += 1
        else:
            status = "Present"
            present_count += 1

        daily_attendance.append({
            "employee_id": emp.id,
            "name": emp.name,
            "designation": emp.designation or "-",
            "branch_id": emp.branch_id,
            "branch_name": branches_map.get(emp.branch_id, f"Branch #{emp.branch_id}"),
            "biometric_user_id": emp.biometric_user_id or "",
            "shift_timing": emp.shift_timing or "-",
            "check_in": to_local(check_in_dt, "%I:%M %p") if check_in_dt else None,
            "check_out": to_local(check_out_dt, "%I:%M %p") if check_out_dt else None,
            "worked_hours": worked_hours,
            "punch_count": len(emp_punches),
            "status": status,
        })

    recent_q = AttendancePunchLog.query
    if branch_id and str(branch_id).strip().isdigit():
        recent_q = recent_q.filter(AttendancePunchLog.branch_id == int(branch_id))
    recent_rows = recent_q.order_by(AttendancePunchLog.punch_time.desc()).limit(50).all()

    emp_name_map = {e.id: e.name for e in Employee.query.all()}
    recent_punches = []
    for p in recent_rows:
        recent_punches.append({
            "id": p.id,
            "employee_id": p.employee_id,
            "employee_name": emp_name_map.get(p.employee_id) or "Unmapped Badge",
            "biometric_user_id": p.biometric_user_id or "-",
            "device_name": device_map.get(p.device_id) or ("Manual Entry" if p.source == "MANUAL" else "Device"),
            "branch_name": branches_map.get(p.branch_id, "-"),
            "punch_time": to_local(p.punch_time, "%d-%b-%Y %I:%M:%S %p"),
            "punch_type": p.punch_type,
            "verify_mode": p.verify_mode,
            "source": p.source,
        })

    serialized_devices = []
    active_devices = 0
    for d in devices:
        if d.is_active:
            active_devices += 1
        serialized_devices.append({
            "id": d.id,
            "name": d.name,
            "branch_id": d.branch_id,
            "branch_name": branches_map.get(d.branch_id, f"Branch #{d.branch_id}"),
            "device_serial": d.device_serial or "",
            "device_model": d.device_model or "",
            "ip_address": d.ip_address or "",
            "port": d.port or 4370,
            "api_key": d.api_key,
            "is_active": bool(d.is_active),
            "last_sync_at": to_local(d.last_sync_at, "%d-%b-%Y %I:%M %p") if d.last_sync_at else "Never",
        })

    return {
        "date": target_date.isoformat(),
        "summary": {
            "total_employees": len(employees),
            "present": present_count,
            "absent": absent_count,
            "devices_active": active_devices,
            "devices_total": len(devices),
        },
        "devices": serialized_devices,
        "daily_attendance": daily_attendance,
        "recent_punches": recent_punches,
    }, 200


def create_biometric_device(data, user_id):
    ensure_attendance_schema()
    name = (data.get("name") or "").strip()
    branch_id = data.get("branch_id")
    if not name:
        return {"error": "Machine name is required."}, 400
    if not branch_id or not str(branch_id).strip().isdigit():
        return {"error": "Valid branch is required."}, 400

    serial = (data.get("device_serial") or "").strip() or None
    if serial and BiometricDevice.query.filter_by(device_serial=serial).first():
        return {"error": "A machine with this serial number already exists."}, 400

    try:
        port = int(data.get("port") or 4370)
    except (TypeError, ValueError):
        port = 4370

    device = BiometricDevice(
        name=name,
        branch_id=int(branch_id),
        device_serial=serial,
        device_model=(data.get("device_model") or "").strip() or None,
        ip_address=(data.get("ip_address") or "").strip() or None,
        port=port,
        api_key="tmc_bio_" + secrets.token_hex(20),
        is_active=True,
        created_by=user_id,
    )
    db.session.add(device)
    db.session.commit()
    return {"message": "Biometric machine registered.", "device_id": device.id, "api_key": device.api_key}, 201


def toggle_biometric_device(device_id, is_active=None):
    ensure_attendance_schema()
    dev = db.session.get(BiometricDevice, int(device_id))
    if not dev:
        return {"error": "Machine not found."}, 404
    dev.is_active = (not dev.is_active) if is_active is None else bool(is_active)
    db.session.commit()
    return {"message": "Machine status updated.", "is_active": dev.is_active}, 200


def delete_biometric_device(device_id):
    ensure_attendance_schema()
    dev = db.session.get(BiometricDevice, int(device_id))
    if not dev:
        return {"error": "Machine not found."}, 404
    db.session.delete(dev)
    db.session.commit()
    return {"message": "Machine removed."}, 200


def update_employee_biometric_id(emp_id, biometric_user_id, user_id):
    ensure_attendance_schema()
    emp = db.session.get(Employee, int(emp_id))
    if not emp:
        return {"error": "Employee not found."}, 404
    bio_id = (biometric_user_id or "").strip() or None
    emp.biometric_user_id = bio_id
    emp.updated_by = user_id
    db.session.commit()
    return {"message": "Biometric badge ID saved.", "biometric_user_id": bio_id or ""}, 200


def record_punch(data, user_id=None, device=None):
    ensure_attendance_schema()
    emp_id = data.get("employee_id")
    bio_id = (data.get("biometric_user_id") or "").strip() or None

    emp = None
    if emp_id and str(emp_id).strip().isdigit():
        emp = db.session.get(Employee, int(emp_id))
    elif bio_id:
        q = Employee.query.filter(Employee.biometric_user_id == bio_id)
        if device:
            q = q.filter(Employee.branch_id == device.branch_id)
        emp = q.first() or Employee.query.filter(Employee.biometric_user_id == bio_id).first()

    if not emp and not bio_id:
        return {"error": "Provide employee_id or biometric_user_id."}, 400

    try:
        punch_dt = _parse_punch_datetime(data.get("punch_time"))
    except ValueError:
        return {"error": "Invalid punch_time format. Use ISO format (YYYY-MM-DDTHH:MM)."}, 400

    punch_type = str(data.get("punch_type") or "AUTO").strip().upper()
    if punch_type not in ("IN", "OUT", "AUTO"):
        punch_type = "AUTO"

    verify_mode = str(data.get("verify_mode") or ("FINGERPRINT" if device else "MANUAL")).strip().upper()
    branch_id = (emp.branch_id if emp else None) or (device.branch_id if device else None)

    log = AttendancePunchLog(
        employee_id=emp.id if emp else None,
        biometric_user_id=bio_id or (emp.biometric_user_id if emp else None),
        device_id=device.id if device else None,
        branch_id=branch_id,
        punch_time=punch_dt,
        punch_type=punch_type,
        verify_mode=verify_mode,
        source="DEVICE_PUSH" if device else "MANUAL",
        raw_payload=json.dumps(data, default=str) if device else None,
        created_by=user_id,
    )
    db.session.add(log)
    if device:
        device.last_sync_at = datetime.now(timezone.utc)
    db.session.commit()
    return {"message": "Attendance punch recorded.", "punch_id": log.id}, 201


def ingest_device_webhook(api_key, payload):
    ensure_attendance_schema()
    if not api_key:
        return {"error": "Missing X-Device-Key header."}, 401
    device = BiometricDevice.query.filter_by(api_key=str(api_key).strip(), is_active=True).first()
    if not device:
        return {"error": "Invalid or inactive biometric machine key."}, 401

    items = payload.get("punches") if isinstance(payload, dict) and isinstance(payload.get("punches"), list) else [payload]
    ingested = 0
    errors = []
    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f"Item {idx}: invalid object")
            continue
        res, code = record_punch(item, user_id=None, device=device)
        if code in (200, 201):
            ingested += 1
        else:
            errors.append(f"Item {idx}: {res.get('error')}")
    return {"message": f"Ingested {ingested} punch(es).", "ingested": ingested, "errors": errors}, 200
