import json
import logging
from flask import session
from sqlalchemy import func, and_, cast, String,case,Date,or_, exists
from sqlalchemy.orm import aliased
from app.blueprints import booking
from app.blueprints.reports.services import _to_float
from app.extensions import db
from app.models import TestBookingDetails,User,Branch,Referred
from werkzeug.security import generate_password_hash
from sqlalchemy.exc import SQLAlchemyError,IntegrityError
from decimal import Decimal, InvalidOperation
from datetime import datetime, date, time, timezone
from werkzeug.exceptions import BadRequest
from app.helper import convert_to_utc
from app.helper import get_lab_date_bounds
from app.utils.timezone import to_local
from sqlalchemy.ext.mutable import MutableDict, MutableList
from app.models.test_booking import TestFilmUsage, TestBooking,FilmInventoryTransaction,BookingTransferLog,TechnicianBookingMedia,BookingConversionLog
from app.models.test_registration import Test_registration
from app.models.doctor_reporting_details import DoctorReportingdetails
from app.models.technician_chat_log import TechnicianChatLog
from app.models.expenses import Expenses
from app.models.referred import ReferralShare
from app.models.expenses import PaymentTransaction
from app.utils.whatsapp import (
    build_referral_booking_message,
    build_referral_change_message,
    normalize_phone,
    send_whatsapp_message,
    send_whatsapp_async,
)

logger = logging.getLogger(__name__)


def _dispatch_referral_doctor_booking_whatsapp(booking: TestBooking, test_details_list: list):
    """
    Safely build and dispatch WhatsApp referral notification in realtime for newly committed booking.
    Never raises an exception; failures must never affect booking flow.
    """
    try:
        if not booking.referred_dr:
            return

        from app.utils.notification_flows import is_flow_enabled
        if not is_flow_enabled("whatsapp_referral_new_booking"):
            print(f"[Flow Disabled] Skipping whatsapp_referral_new_booking for Booking #{booking.id}")
            return

        doctor = db.session.get(Referred, booking.referred_dr)
        if not doctor:
            msg = f"[WhatsApp Realtime] Skipped: Referred doctor #{booking.referred_dr} not found"
            logger.info(msg)
            print(msg)
            return

        raw_phone = doctor.contact_no
        if not raw_phone:
            msg = f"[WhatsApp Realtime] Skipped: Referred doctor '{doctor.name}' has no contact number"
            logger.info(msg)
            print(msg)
            return

        normalized = normalize_phone(raw_phone)
        if not normalized:
            msg = f"[WhatsApp Realtime] Skipped: Contact number '{raw_phone}' for doctor '{doctor.name}' failed normalization"
            logger.info(msg)
            print(msg)
            return

        # Fetch test names
        test_ids = [t.get("test_id") for t in (test_details_list or []) if t.get("test_id")]
        test_names = []
        if test_ids:
            reg_tests = Test_registration.query.filter(Test_registration.id.in_(test_ids)).all()
            name_map = {t.id: t.test_name for t in reg_tests}
            test_names = [name_map[tid] for tid in test_ids if tid in name_map]

        # Branch name
        branch = db.session.get(Branch, booking.branch_id) if booking.branch_id else None
        branch_name = branch.branch_name if branch and branch.branch_name else "TMC Diagnostic Center"

        # Booking date
        date_obj = to_local(booking.create_at) if booking.create_at else datetime.now()
        booking_date_str = date_obj.strftime("%d %b %Y")

        doctor_name = doctor.name or "Doctor"
        patient_name = booking.patient_name or "Patient"
        mr_no = booking.mr_no or "—"
        is_appointment = bool(booking.is_appointment)
        booking_id = booking.id

        message = build_referral_booking_message(
            doctor_name=doctor_name,
            patient_name=patient_name,
            mr_no=mr_no,
            branch_name=branch_name,
            test_names=test_names,
            booking_date=booking_date_str,
            is_appointment=is_appointment,
        )

        # Queue for Admin approval instead of auto-sending directly
        from app.models.test_booking import DoctorMessageApproval
        approval_row = DoctorMessageApproval(
            booking_id=booking_id,
            branch_id=booking.branch_id,
            mr_no=mr_no,
            patient_name=patient_name,
            tests_summary=", ".join(test_names) if test_names else "Diagnostic Scan",
            referred_id=doctor.id,
            doctor_name=doctor_name,
            doctor_phone=raw_phone,
            normalized_phone=normalized,
            trigger_type="New Booking",
            message_text=message,
            status="Pending",
            created_by=booking.create_by,
            created_at=datetime.now(timezone.utc),
        )
        db.session.add(approval_row)
        db.session.commit()
        print(f"[WhatsApp Approval] Queued doctor thank-you message #{approval_row.id} for '{doctor_name}' (Booking #{booking_id})")
    except Exception as exc:
        logger.warning("Error dispatching referral booking WhatsApp notification: %s", exc)
        print(f"[WhatsApp Realtime WARNING] Error dispatching referral booking WhatsApp notification: {exc}")


def _dispatch_referral_change_whatsapp(booking: TestBooking, doctor: Referred):
    """
    Safely build and dispatch WhatsApp referral change notification in realtime after commit.
    Never raises an exception; failures must never affect share update flow.
    """
    try:
        from app.utils.notification_flows import is_flow_enabled
        if not is_flow_enabled("whatsapp_referral_updated"):
            print(f"[Flow Disabled] Skipping whatsapp_referral_updated for Booking #{booking.id}")
            return

        raw_phone = doctor.contact_no
        if not raw_phone:
            msg = f"[WhatsApp Realtime] Skipped: Assigned doctor '{doctor.name}' has no contact number"
            logger.info(msg)
            print(msg)
            return

        normalized = normalize_phone(raw_phone)
        if not normalized:
            msg = f"[WhatsApp Realtime] Skipped: Contact number '{raw_phone}' for doctor '{doctor.name}' failed normalization"
            logger.info(msg)
            print(msg)
            return

        # Fetch test names for this booking
        test_rows = (
            db.session.query(Test_registration.test_name)
            .join(TestBookingDetails, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id == booking.id)
            .all()
        )
        test_names = [t[0] for t in test_rows if t[0]]

        # Branch name
        branch = db.session.get(Branch, booking.branch_id) if booking.branch_id else None
        branch_name = branch.branch_name if branch and branch.branch_name else "TMC Diagnostic Center"

        # Booking date
        date_obj = to_local(booking.create_at) if booking.create_at else datetime.now()
        booking_date_str = date_obj.strftime("%d %b %Y")

        doctor_name = doctor.name or "Doctor"
        patient_name = booking.patient_name or "Patient"
        mr_no = booking.mr_no or "—"
        is_appointment = bool(booking.is_appointment)
        booking_id = booking.id

        message = build_referral_change_message(
            doctor_name=doctor_name,
            patient_name=patient_name,
            mr_no=mr_no,
            branch_name=branch_name,
            test_names=test_names,
            booking_date=booking_date_str,
            is_appointment=is_appointment,
        )

        # Queue for Admin approval instead of auto-sending directly
        from app.models.test_booking import DoctorMessageApproval
        approval_row = DoctorMessageApproval(
            booking_id=booking_id,
            branch_id=booking.branch_id,
            mr_no=mr_no,
            patient_name=patient_name,
            tests_summary=", ".join(test_names) if test_names else "Diagnostic Scan",
            referred_id=doctor.id,
            doctor_name=doctor_name,
            doctor_phone=raw_phone,
            normalized_phone=normalized,
            trigger_type="Referral Updated",
            message_text=message,
            status="Pending",
            created_by=booking.update_by or booking.create_by,
            created_at=datetime.now(timezone.utc),
        )
        db.session.add(approval_row)
        db.session.commit()
        print(f"[WhatsApp Approval] Queued referral-change message #{approval_row.id} for '{doctor_name}' (Booking #{booking_id})")
    except Exception as exc:
        logger.warning("Error dispatching referral change WhatsApp notification: %s", exc)
        print(f"[WhatsApp Realtime WARNING] Error dispatching referral change WhatsApp notification: {exc}")



def _notify_admins_referral_share_issued(booking, share, provider, branch_id, user_id, description=None):
    """
    Send an asynchronous email to active Admins only when a referral share is issued/paid.
    Never raises an exception; failures must never affect share issuance.
    """
    try:
        from app.utils.notification_flows import is_flow_enabled
        if not is_flow_enabled("email_referral_share_issued"):
            print("[Flow Disabled] Skipping email_referral_share_issued")
            return

        from app.models.user import User
        from app.models.branch import Branch
        from app.utils.email import send_email_async, build_referral_share_issued_email
        from app.utils.timezone import to_local

        active_admins = User.query.filter(
            User.role_id == 1,
            User.is_active.is_(True),
        ).all()
        admin_emails = [
            u.email.strip()
            for u in active_admins
            if u.email and u.email.strip()
        ]
        if not admin_emails:
            logger.warning("Skipping referral share email: No active admin emails configured.")
            return

        branch = db.session.get(Branch, branch_id) if branch_id else None
        branch_name = branch.branch_name if branch and branch.branch_name else f"Branch #{branch_id}"

        issuer = db.session.get(User, user_id) if user_id else None
        issued_by_name = issuer.name if issuer and issuer.name else f"User #{user_id}"

        test_rows = (
            db.session.query(Test_registration.test_name)
            .join(TestBookingDetails, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id == booking.id)
            .all()
        ) if booking else []
        tests_summary = ", ".join([r[0] for r in test_rows if r[0]]) if test_rows else "-"

        provider_name = provider.name if provider and provider.name else "Referred Provider"
        disp_bid = (booking.display_id if booking else None) or (booking.id if booking else share.booking_id)
        mr_no = booking.mr_no if booking and booking.mr_no else "-"
        patient_name = booking.patient_name if booking and booking.patient_name else "-"
        issued_at_str = to_local(share.paid_at or datetime.now(timezone.utc), "%d %b %Y, %I:%M:%S %p")
        amt_float = float(share.share_amount or 0)

        html_body, text_body = build_referral_share_issued_email(
            booking_id=disp_bid,
            mr_no=mr_no,
            patient_name=patient_name,
            provider_name=provider_name,
            share_amount=amt_float,
            branch_name=branch_name,
            issued_by_name=issued_by_name,
            issued_at_str=issued_at_str,
            tests_summary=tests_summary,
            description=description or "",
        )

        subject = f"Referral Share Issued – Rs. {amt_float:,.0f} ({provider_name})"
        send_email_async(
            to=admin_emails,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
        )
    except Exception as exc:
        logger.warning("Error dispatching referral share admin email: %s", exc)


def to_decimal(value, field_name="Value"):
    if value is None:
        return Decimal("0.00")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} must be a valid number")

def _validate_booking_payload(data):
    """
    Validates booking creation payload before touching database or generating MR number.
    Returns None if valid, or an (error_dict, status_code) tuple if invalid.
    """
    tests = data.get("tests")
    if not tests or not isinstance(tests, list) or len(tests) == 0:
        return {"error": "At least one test is required to create a booking."}, 400

    for idx, test in enumerate(tests, start=1):
        if not isinstance(test, dict):
            return {"error": f"Test #{idx} is invalid."}, 400
        raw_amt = test.get("amount")
        try:
            amt = Decimal(str(raw_amt if raw_amt is not None and raw_amt != "" else 0))
        except (InvalidOperation, ValueError):
            return {"error": f"Test #{idx} has an invalid amount."}, 400
        if amt < Decimal("0"):
            return {"error": f"Test #{idx} amount cannot be negative."}, 400

    raw_net = data.get("net_receivable")
    raw_disc = data.get("discount_value")
    raw_total = data.get("total_amount")

    try:
        net_receivable = Decimal(str(raw_net if raw_net is not None and raw_net != "" else 0))
        discount_value = Decimal(str(raw_disc if raw_disc is not None and raw_disc != "" else 0))
        total_amount = Decimal(str(raw_total if raw_total is not None and raw_total != "" else net_receivable))
    except (InvalidOperation, ValueError):
        return {"error": "One or more financial fields contain an invalid number."}, 400

    if net_receivable < Decimal("0"):
        return {"error": "Net receivable cannot be negative."}, 400
    if discount_value < Decimal("0"):
        return {"error": "Discount value cannot be negative."}, 400
    if discount_value > total_amount and total_amount > Decimal("0"):
        return {"error": f"Discount ({discount_value}) exceeds total amount ({total_amount})."}, 400

    return None


def _evaluate_and_log_discount_review(booking, test_details_list, creator_role=None):
    """
    Evaluates whether a non-Admin staff booking discounted the net price below the
    configured max_discounted_price (minimum floor price) of the booked test(s).
    Booking is ALWAYS allowed; if breached, creates a Pending DiscountReviewRequest
    for Admin review and returns (True, review_info_dict).
    """
    try:
        if (creator_role or "").strip().lower() == "admin":
            return False, None

        test_ids = []
        for item in (test_details_list or []):
            tid = item.get("test_id")
            if tid is not None:
                try:
                    test_ids.append(int(tid))
                except (TypeError, ValueError):
                    pass
        if not test_ids:
            return False, None

        reg_tests = Test_registration.query.filter(Test_registration.id.in_(test_ids)).all()
        test_map = {t.id: t for t in reg_tests}

        has_any_floor = any(
            (test_map.get(tid) is not None and test_map[tid].max_discounted_price is not None)
            for tid in test_ids
        )
        if not has_any_floor:
            return False, None

        total_floor = 0.0
        breakdown = []
        test_names = []
        any_line_below_floor = False
        for item in (test_details_list or []):
            try:
                tid = int(item.get("test_id"))
            except (TypeError, ValueError):
                continue
            t_obj = test_map.get(tid)
            if not t_obj:
                continue
            qty = int(item.get("quantity") or 1)
            unit_charge = float(t_obj.charges or 0.0)
            line_gross = round(unit_charge * qty, 2)
            line_disc = min(line_gross, max(0.0, round(float(item.get("discount_amount") or 0.0), 2)))
            line_net = round(max(0.0, line_gross - line_disc), 2)
            if t_obj.max_discounted_price is not None:
                unit_floor = min(unit_charge, max(0.0, float(t_obj.max_discounted_price)))
                line_floor = round(unit_floor * qty, 2)
                allowed_disc = round(max(0.0, line_gross - line_floor), 2)
                if line_disc > 0 and line_net < (line_floor - 0.01):
                    any_line_below_floor = True
            else:
                unit_floor = None
                line_floor = line_gross
                allowed_disc = 0.0

            total_floor += line_floor
            test_names.append(t_obj.test_name)
            breakdown.append({
                "test_id": t_obj.id,
                "test_name": t_obj.test_name,
                "qty": qty,
                "unit_charge": unit_charge,
                "line_gross": line_gross,
                "line_discount": line_disc,
                "line_net": line_net,
                "max_discounted_price": unit_floor,
                "line_floor": line_floor,
                "allowed_discount": allowed_disc,
            })

        gross_total = round(float(booking.total_amount or 0.0), 2)
        allowed_floor_price = round(total_floor, 2)
        actual_net = round(float(booking.net_receivable or 0.0), 2)
        max_allowed_discount = round(max(0.0, gross_total - allowed_floor_price), 2)
        actual_discount = round(max(0.0, gross_total - actual_net), 2)
        excess_discount = round(allowed_floor_price - actual_net, 2)

        if actual_net >= (allowed_floor_price - 0.01) and not any_line_below_floor:
            return False, None

        from app.models.test_booking import DiscountReviewRequest
        review_row = DiscountReviewRequest(
            booking_id=booking.id,
            branch_id=booking.branch_id,
            mr_no=booking.mr_no,
            patient_name=booking.patient_name,
            tests_summary=", ".join(test_names) if test_names else "Diagnostic Test",
            tests_breakdown=json.dumps(breakdown),
            total_amount=gross_total,
            allowed_floor_price=allowed_floor_price,
            max_allowed_discount=max_allowed_discount,
            discount_type=booking.discount_type or "Amount",
            discount_value=float(booking.discount_value or 0.0),
            actual_discount_amount=actual_discount,
            net_amount=actual_net,
            excess_discount_amount=excess_discount,
            booked_by=booking.create_by,
            status="Pending",
            created_at=datetime.now(timezone.utc),
        )
        db.session.add(review_row)
        db.session.commit()

        return True, {
            "review_id": review_row.id,
            "booking_id": booking.id,
            "mr_no": booking.mr_no,
            "total_amount": gross_total,
            "allowed_floor_price": allowed_floor_price,
            "max_allowed_discount": max_allowed_discount,
            "actual_discount": actual_discount,
            "net_amount": actual_net,
            "excess_discount": excess_discount,
        }
    except Exception as exc:
        db.session.rollback()
        logger.warning("Error evaluating discount review for booking #%s: %s", getattr(booking, "id", None), exc)
        return False, None


def create_test_booking(data):
    # --- 0. Pre-write validation (before any DB write/flush or MR generation) ---
    val_error = _validate_booking_payload(data)
    if val_error:
        return val_error

    caller_mr_no = data.get("mr_no")
    max_retries = 3
    attempt = 0

    while attempt < max_retries:
        try:
            # --- 1. Generate MR No ---
            if caller_mr_no:
                current_mr_no = caller_mr_no
            else:
                current_mr_no = _generate_mr_no()

            # --- 2. Required fields validation ---
            required = ["patient_name", "gender", "contact_no", "branch_id", "net_receivable", "create_by"]
            missing = [f for f in required if data.get(f) is None or data.get(f) == ""]
            if missing:
                return {"error": f"Missing required fields: {', '.join(missing)}"}, 400

            # Convert decimals once
            net_receivable = to_decimal(data["net_receivable"], "net_receivable")
            discount_value = to_decimal(data.get("discount_value", 0), "discount_value")
            paid_amount = to_decimal(data.get("paid_amount", 0), "paid_amount")
            due_amount = to_decimal(data.get("due_amount", 0), "due_amount")
            total_amount = to_decimal(data.get("total_amount", net_receivable), "total_amount")

            # --- 3. Booking Object Creation ---
            booking = TestBooking(
                mr_no=current_mr_no,
                patient_name=data["patient_name"],
                gender=data["gender"],
                age=data.get("age"),
                age_unit=data.get("age_unit", "Years"),
                contact_no=data["contact_no"],
                referred_dr=data.get("referred_dr"),
                referred_non_dr=data.get("referred_non_dr"),
                give_share_to=data.get("give_share_to"),
                branch_id=data["branch_id"],
                discount_type=data.get("discount_type", "None"),
                discount_value=discount_value,
                total_amount=total_amount,
                net_receivable=net_receivable,
                payment_type=data.get("payment_type", "Cash"),
                paid_amount=paid_amount,
                due_amount=due_amount,
                create_by=data["create_by"],
                is_appointment=bool(data.get("is_appointment", False))
            )
            db.session.add(booking)
            db.session.flush()  # FLUSH to get the ID, but don't commit yet

            # --- 4. Share Record ---
            share_target_id = data.get('give_share_to') or data.get('referred_dr')
            if share_target_id:
                share_amount = to_decimal(data.get('share_amount', 0), "share_amount")
                new_share = ReferralShare(
                    booking_id=booking.id,
                    branch_id=data["branch_id"],
                    referred_id=int(share_target_id),
                    share_amount=share_amount,
                    is_paid=False,
                    created_by=data["create_by"]
                )
                db.session.add(new_share)

            # --- 5. Financial Transaction ---
            if paid_amount > 0:
                transaction = PaymentTransaction(
                    branch_id=booking.branch_id,
                    booking_id=booking.id,
                    amount=paid_amount,
                    direction="IN",
                    payment_type=booking.payment_type,
                    transaction_type="Initial",
                    created_by=data["create_by"],
                    payment_date=datetime.now(timezone.utc)
                )
                db.session.add(transaction)

            # --- 6. Test Details (Bulk Preparation) ---
            test_details_list = data.get('tests', [])
            details = []
            
            # --- NEW: Track Total Films ---
            total_initial_films = 0 
            
            for idx, test in enumerate(test_details_list, start=1):
                if not test.get("test_id"):
                    db.session.rollback()
                    return {"error": f"Test #{idx} missing test_id"}, 400
                
                reporting_date = None
                if test.get("reporting_date"):
                    try:
                        val = test["reporting_date"]
                        reporting_date = datetime.strptime(val, "%Y-%m-%d").date() if isinstance(val, str) else val
                    except ValueError:
                        pass 

                # --- NEW: Calculate Films ---
                films_count = int(test.get("no_of_films") or 0)
                total_initial_films += films_count

                line_amt = to_decimal(test.get("amount"), f"tests[{idx}].amount")
                raw_disc = to_decimal(test.get("discount_amount", 0) or 0, f"tests[{idx}].discount_amount")
                if raw_disc < Decimal("0"):
                    raw_disc = Decimal("0")
                if raw_disc > line_amt:
                    raw_disc = line_amt
                if len(data["tests"]) == 1 and raw_disc == Decimal("0") and booking.total_amount > booking.net_receivable:
                    raw_disc = min(line_amt, max(Decimal("0"), booking.total_amount - booking.net_receivable))

                details.append(TestBookingDetails(
                    booking_id=booking.id,
                    test_id=test["test_id"],
                    quantity=test.get("quantity", 1),
                    amount=line_amt,
                    discount_amount=raw_disc,
                    no_of_films=test.get("no_of_films"),
                    required_days=test.get("required_days"),
                    reporting_date=reporting_date,
                    sample_to_follow=test.get("sample_to_follow")
                ))

            if not details:
                db.session.rollback()
                return {"error": "At least one test is required to create a booking."}, 400
            db.session.add_all(details)
            
            # --- 7. Film Usage & Inventory Transaction (skip for appointments — deducted on conversion) ---
            if total_initial_films > 0 and not booking.is_appointment:
                # Calls the existing helper function to create Usage Record + Inventory Transaction
                add_film_usage(
                    booking_id=booking.id,
                    films_used=total_initial_films,
                    usage_type="Normal",
                    used_by=data["create_by"],
                    branch_id=data["branch_id"],
                    reason="Initial Booking"
                )
            
            # --- 8. Final Commit ---
            db.session.commit()

            # --- 8b. Evaluate Discount Floor Limit for Non-Admin Staff ---
            discount_review_triggered, discount_review_info = _evaluate_and_log_discount_review(
                booking, test_details_list, creator_role=data.get("creator_role")
            )

            # --- 9. Async WhatsApp Notification for Referred Doctor ---
            try:
                _dispatch_referral_doctor_booking_whatsapp(booking, test_details_list)
            except Exception as notify_err:
                logger.warning("WhatsApp booking notification trigger failed: %s", notify_err)
            
            resp_body = {
                "message": "Booking created successfully",
                "booking_id": booking.id,
                "mr_no": booking.mr_no, 
                "total_tests": len(test_details_list),
                "discount_review_triggered": discount_review_triggered,
            }
            if discount_review_triggered and discount_review_info:
                resp_body["discount_review_info"] = discount_review_info
            return resp_body, 201

        except IntegrityError:
            db.session.rollback()
            if caller_mr_no:
                return {"error": f"MR Number '{caller_mr_no}' already exists."}, 400
            attempt += 1
            if attempt < max_retries:
                print(f"MR No collision detected. Retrying... (Attempt {attempt})")
                continue 
            else:
                return {"error": "System busy (MR Generation collision). Please try again."}, 500

        except SQLAlchemyError as e:
            db.session.rollback()
            print("Database error:", str(e))
            return {"error": str(e.__dict__.get("orig", e))}, 500
        except Exception as e:
            db.session.rollback()
            print("General error:", str(e))
            return {"error": str(e)}, 400

def convert_appointment_to_booking(booking_id, converted_by):
    """
    Conversion #1: Appointment → Normal (in-place).
    Deducts films, writes conversion audit log.
    Blocked if booking is transferred-in (terminal state).
    """
    booking = TestBooking.query.get(booking_id)
    if not booking:
        return {"error": "Booking not found"}, 404
    if not booking.is_appointment:
        return {"error": "Booking is not an appointment or already converted"}, 400
    if booking.is_transferred_in:
        return {"error": "This booking was transferred in and cannot be converted"}, 403
    if booking.is_transferred_out:
        return {"error": "This appointment was transferred out to another branch and cannot be converted here."}, 403

    total_films = db.session.query(func.coalesce(func.sum(TestBookingDetails.no_of_films), 0)).filter(
        TestBookingDetails.booking_id == booking_id).scalar()

    booking.is_appointment = False
    booking.is_queued = True
    booking.queued_at = datetime.now(timezone.utc)
    booking.queued_by = converted_by
    db.session.flush()

    films_delta = 0
    if total_films and total_films > 0:
        add_film_usage(
            booking_id=booking_id,
            films_used=int(total_films),
            usage_type="Normal",
            used_by=converted_by,
            branch_id=booking.branch_id,
            reason="Converted from Appointment"
        )
        films_delta = -int(total_films)  # negative = inventory consumed

    # Write conversion audit log
    conv_log = BookingConversionLog(
        booking_id=booking_id,
        mr_no=booking.mr_no,
        from_type="appointment",
        to_type="normal",
        films_delta=films_delta,
        cash_held_amount=Decimal("0"),
        reason="Appointment converted to normal booking",
        converted_by_user_id=converted_by
    )
    db.session.add(conv_log)

    db.session.commit()
    return {"message": "Appointment converted to booking successfully", "booking_id": booking_id}, 200


def convert_normal_to_appointment(booking_id, converted_by):
    """
    Conversion #2: Normal → Appointment (in-place).
    Refunds any consumed films back to branch inventory, resets film state.
    Writes conversion audit log.

    BLOCKED if:
      - Any TestBookingDetails.film_issued == True  (films already physically issued)
      - DoctorReportingdetails exists for this booking (report already sent/assigned)
      - Booking is already an appointment
      - Booking is transferred-in (terminal state)
    """
    try:
        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404
        if booking.is_appointment:
            return {"error": "Booking is already an appointment"}, 400
        if booking.is_transferred_in:
            return {"error": "This booking was transferred in and cannot be converted"}, 403

        # Guard 1: any film physically issued?
        issued_count = db.session.query(func.count(TestBookingDetails.id)).filter(
            TestBookingDetails.booking_id == booking_id,
            TestBookingDetails.film_issued == True
        ).scalar() or 0
        if issued_count > 0:
            return {
                "error": f"{issued_count} test(s) have films marked as ISSUED. "
                         "Revert all film statuses to Pending before converting to Appointment."
            }, 400

        # Guard 2: doctor report already assigned?
        doctor_report_exists = db.session.query(DoctorReportingdetails.id).filter(
            DoctorReportingdetails.booking_id == str(booking_id),
            DoctorReportingdetails.is_active == True
        ).first()
        if doctor_report_exists:
            return {
                "error": "This booking has already been sent to a doctor for reporting. "
                         "Remove the doctor assignment before converting to Appointment."
            }, 400

        # --- Refund films back to inventory ---
        film_usages = TestFilmUsage.query.filter_by(booking_id=booking_id).all()
        total_films_refunded = 0
        for usage in film_usages:
            total_films_refunded += usage.films_used
            # Create inventory IN transaction (returns films to shelf)
            inventory_transaction(
                quantity=usage.films_used,
                transaction_type="IN",
                handled_by=converted_by,
                branch_id=booking.branch_id,
                booking_id=booking_id,
                reason=f"Refund: Normal→Appointment conversion for MR {booking.mr_no}"
            )
            db.session.delete(usage)

        # Also zero out inventory OUT transactions linked to this booking
        # (detach from booking so the balance ledger doesn't double-count)
        old_out_txns = FilmInventoryTransaction.query.filter_by(
            booking_id=booking_id,
            transaction_type="OUT"
        ).all()
        for txn in old_out_txns:
            txn.booking_id = None
            db.session.add(txn)

        # Reset film counters on booking and detail rows
        booking.total_no_of_films_used = 0
        db.session.add(booking)

        details = TestBookingDetails.query.filter_by(booking_id=booking_id).all()
        for d in details:
            d.film_issued = False
            db.session.add(d)

        # --- Flip booking type ---
        booking.is_appointment = True
        booking.update_by = converted_by
        booking.update_at = datetime.now(timezone.utc)
        db.session.add(booking)

        # Write conversion audit log
        conv_log = BookingConversionLog(
            booking_id=booking_id,
            mr_no=booking.mr_no,
            from_type="normal",
            to_type="appointment",
            films_delta=total_films_refunded,   # positive = returned to inventory
            cash_held_amount=Decimal("0"),
            reason="Normal booking converted back to Appointment",
            converted_by_user_id=converted_by
        )
        db.session.add(conv_log)

        db.session.commit()
        return {
            "message": "Booking converted to Appointment successfully",
            "booking_id": booking_id,
            "films_refunded": total_films_refunded
        }, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": "Database error: " + str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        db.session.rollback()
        print(f"Error [convert_normal_to_appointment]: {str(e)}")
        return {"error": str(e)}, 500

def _generate_mr_no():
    now = datetime.now(timezone.utc)
    prefix = now.strftime("%y%m")
    prefix_dash = f"{prefix}-"

    records = (
        db.session.query(TestBooking.mr_no)
        .filter(TestBooking.mr_no.like(f"{prefix_dash}%"))
        .all()
    )

    max_seq = 0
    prefix_len = len(prefix_dash)
    for (mr,) in records:
        if mr and mr.startswith(prefix_dash):
            suffix = mr[prefix_len:]
            try:
                seq = int(suffix)
                if seq > max_seq:
                    max_seq = seq
            except (ValueError, TypeError):
                continue

    new_seq = max_seq + 1
    return f"{prefix}-{new_seq:04d}"

def get_single_booking_details(booking_id):
    try:
        booking = db.session.query(
            TestBooking.id.label("booking_id"),
            TestBooking.patient_name,
            TestBooking.mr_no,
            TestBooking.branch_id,
            Branch.branch_name,
            TestBooking.paid_amount
        ).outerjoin(Branch, Branch.id == TestBooking.branch_id)\
         .filter(TestBooking.id == booking_id).first()

        if not booking:
            return {"error": "Booking not found"}, 404

        return {
            "booking": {
                "booking_id": booking.booking_id,
                "patient_name": booking.patient_name,
                "mr_no": booking.mr_no,
                "branch_id": booking.branch_id,
                "branch_name": booking.branch_name,
                "paid_amount": _to_float(booking.paid_amount)
            }
        }, 200
    except Exception as e:
        print(f"Error fetching booking details: {str(e)}")
        return {"error": str(e)}, 500


def issue_booking_referral_share(booking_id, share_amount, user_id, branch_id, provider_id=None, custom_description=None, actor_role=None):
    """
    Issues (pays) referral share for a booking at the current branch.
    Logs an expense at the branch, records payment transaction OUT, and sets share to paid.
    Supports both normal bookings and transferred bookings (from either branch).
    """
    try:
        from app.models.expense_head import Expense_head
        from app.models.branch import Branch
        from app.models.referred import Referred
        from app.models.expenses import Expenses, PaymentTransaction
        from app.utils.timezone import to_local

        booking = db.session.get(TestBooking, booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        # 1. Update provider if requested
        if provider_id is not None:
            try:
                p_id = int(provider_id) if str(provider_id).strip() else None
                booking.give_share_to = p_id
                db.session.add(booking)
            except Exception:
                pass

        target_provider_id = booking.give_share_to
        if not target_provider_id:
            return {"error": "Please select a referral share provider first"}, 400

        try:
            target_provider_id = int(target_provider_id)
        except Exception:
            return {"error": "Invalid referral provider ID"}, 400

        provider = db.session.get(Referred, target_provider_id)
        if not provider:
            return {"error": "Referral provider not found"}, 404

        if str(actor_role or "").strip().lower() == "staff" and bool(provider.is_doctor):
            if booking.referred_dr is None or int(booking.referred_dr) != int(provider.id):
                return {
                    "error": "Staff cannot change the Referring Doctor. Select the booking's original Referring Doctor or a Non-Doctor / Agent."
                }, 403

        # 2. Get or create ReferralShare for this booking
        share = ReferralShare.query.filter_by(booking_id=booking_id).first()
        amt = Decimal(str(share_amount)) if share_amount is not None else (share.share_amount if share else Decimal("0.00"))

        if amt <= 0:
            return {"error": "Share amount must be greater than zero to issue payment"}, 400

        if not share:
            share = ReferralShare(
                booking_id=booking_id,
                branch_id=branch_id,
                referred_id=target_provider_id,
                share_amount=amt,
                is_paid=False,
                created_by=user_id
            )
            db.session.add(share)
            db.session.flush()
        else:
            share.branch_id = branch_id
            share.referred_id = target_provider_id
            share.share_amount = amt
            db.session.add(share)
            db.session.flush()

        if share.is_paid:
            return {"error": "Share is already marked as paid. Please unpay in referral list if you wish to re-issue."}, 400

        # 3. Create Expense at Current Branch
        comm_head_id = _get_or_create_referral_share_expense_head_id(branch_id)

        curr_branch = db.session.get(Branch, branch_id)
        curr_branch_name = curr_branch.branch_name if curr_branch else f"Branch {branch_id}"

        transfer_ctx = ""
        if booking.is_transferred_out and booking.transferred_to_branch_id:
            dest_b = db.session.get(Branch, booking.transferred_to_branch_id)
            transfer_ctx = f" (Transferred to {dest_b.branch_name if dest_b else 'Dest Branch'})"
        elif booking.is_transferred_in and booking.transferred_from_branch_id:
            orig_b = db.session.get(Branch, booking.transferred_from_branch_id)
            transfer_ctx = f" (Transferred in from {orig_b.branch_name if orig_b else 'Origin Branch'})"

        final_desc = f"Referral Share for Booking #{booking.id} (MR: {booking.mr_no}) paid to {provider.name}{transfer_ctx}"
        if custom_description:
            final_desc += f" - {custom_description.strip()}"

        new_expense = Expenses(
            branch_id=branch_id,
            expense_head_id=comm_head_id,
            amount=int(round(float(share.share_amount))),
            description=final_desc,
            payment_method="Cash",
            paid_to=provider.name,
            created_by=user_id
        )
        db.session.add(new_expense)
        db.session.flush()

        # 4. Record Payment Transaction OUT
        trans = PaymentTransaction(
            branch_id=branch_id,
            expense_id=new_expense.id,
            amount=share.share_amount,
            direction="OUT",
            payment_type="Cash",
            transaction_type="Expense",
            created_by=user_id,
            payment_date=datetime.now(timezone.utc)
        )
        db.session.add(trans)

        # 5. Mark Share as Paid
        share.is_paid = True
        share.paid_at = datetime.now(timezone.utc)
        share.expense_id = new_expense.id
        db.session.commit()

        _notify_admins_referral_share_issued(
            booking=booking,
            share=share,
            provider=provider,
            branch_id=branch_id,
            user_id=user_id,
            description=custom_description or final_desc,
        )

        return {
            "message": f"Referral share of Rs. {share.share_amount:,.2f} successfully issued at {curr_branch_name}!",
            "share_id": share.id,
            "is_paid": True,
            "paid_at": to_local(share.paid_at, "%d-%m-%Y %I:%M:%S %p"),
            "provider_name": provider.name,
            "branch_id": branch_id,
            "branch_name": curr_branch_name,
            "share_amount": float(share.share_amount)
        }, 200
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500

def update_booking_share_provider(booking_id, new_referred_id, user_id):
    try:
        # 1. Fetch Booking
        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        previous_give_share_to = booking.give_share_to

        # 2. Check if Share is already paid (Safety Check)
        # If we allow changing this, your Accounts/Expenses will be wrong 
        # (Expense paid to Person A, but Record shows Person B).
        existing_share = ReferralShare.query.filter_by(booking_id=booking_id).first()
        if existing_share and existing_share.is_paid:
            return {
                "error": "Cannot change provider: Commission is ALREADY PAID. Please 'Unpay' it in the Referral List first."
            }, 400

        # 3. Handle 'None' or empty string input
        new_id = int(new_referred_id) if new_referred_id else None
        
        if new_id:
            provider = Referred.query.get(new_id)
            if not provider:
                return {"error": "Selected provider not found in database"}, 404
            booking.give_share_to = new_id
        else:
            booking.give_share_to = None

        # Metadata updates
        booking.update_by = user_id
        booking.update_at = datetime.now(timezone.utc)
        db.session.add(booking)

        # 4. Sync ReferralShare Table
        if existing_share:
            if new_id:
                # Update existing record
                existing_share.referred_id = new_id
                db.session.add(existing_share)
            else:
                # If removing the referrer, delete the share record
                db.session.delete(existing_share)
        
        elif new_id:
            # No existing share, but new referrer selected -> Create new Share Record
            new_share = ReferralShare(
                booking_id=booking.id,
                branch_id=booking.branch_id,
                referred_id=new_id,
                share_amount=0,  # Default to 0, admin updates later
                is_paid=False,
                created_by=user_id
            )
            db.session.add(new_share)

        db.session.commit()

        # WhatsApp notification for Referring Doctor on share change
        try:
            if (
                new_id is not None
                and new_id != previous_give_share_to
                and provider is not None
                and bool(getattr(provider, "is_doctor", False))
            ):
                _dispatch_referral_change_whatsapp(booking, provider)
        except Exception as notify_err:
            logger.warning("WhatsApp share update notification failed: %s", notify_err)
        
        return {
            "message": "Referral share and booking details updated successfully",
            "new_provider_id": new_id
        }, 200

    except Exception as e:
        db.session.rollback()
        print(f"Error updating share: {str(e)}")
        return {"error": str(e)}, 500


def clear_booking_due(booking_id, amount_to_pay, payment_type, user_id, collecting_branch_id=None):
    try:
        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        pay_amt = Decimal(str(amount_to_pay))
        if pay_amt <= 0:
            return {"error": "Payment amount must be greater than 0"}, 400

        acting_branch_id = int(collecting_branch_id) if collecting_branch_id else booking.branch_id

        # Check if this booking is part of a branch transfer
        is_tr_out = bool(getattr(booking, "is_transferred_out", False))
        is_tr_in = bool(getattr(booking, "is_transferred_in", False))

        dest_booking = None
        orig_booking = None
        if is_tr_out and getattr(booking, "transferred_to_booking_id", None):
            dest_booking = TestBooking.query.get(booking.transferred_to_booking_id)
        elif is_tr_in and getattr(booking, "transferred_from_booking_id", None):
            orig_booking = TestBooking.query.get(booking.transferred_from_booking_id)

        # Authoritative due lives on destination booking for transferred pairs
        if is_tr_out and dest_booking:
            effective_due = Decimal(str(dest_booking.due_amount or 0))
            if pay_amt > effective_due:
                return {"error": f"Payment {pay_amt} exceeds remaining due amount {effective_due}"}, 400

            # Reduce due on destination booking & reflect payment collected at origin branch
            dest_booking.paid_amount = Decimal(str(dest_booking.paid_amount or 0)) + pay_amt
            dest_booking.due_amount = effective_due - pay_amt
            dest_booking.update_at = datetime.now(timezone.utc)
            dest_booking.update_by = user_id
            db.session.add(dest_booking)

            booking.paid_amount = Decimal(str(booking.paid_amount or 0)) + pay_amt
            booking.transferred_cash_held = Decimal(str(booking.transferred_cash_held or 0)) + pay_amt
            booking.update_at = datetime.now(timezone.utc)
            booking.update_by = user_id
            db.session.add(booking)

            # Sync BookingTransferLog.transferred_cash_held so shift reports stay aligned
            t_log = BookingTransferLog.query.filter_by(old_booking_id=booking.id).first()
            if t_log:
                t_log.transferred_cash_held = Decimal(str(t_log.transferred_cash_held or 0)) + pay_amt
                db.session.add(t_log)

            # Log inter-branch settlement entry (Origin holds additional cash for Dest branch's performed scan)
            if dest_booking and acting_branch_id != dest_booking.branch_id:
                from app.models.test_booking import InterBranchSettlement
                ibs = InterBranchSettlement(
                    entry_type="TransferHeldCash",
                    booking_id=booking.id,
                    mr_no=booking.mr_no,
                    patient_name=booking.patient_name,
                    from_branch_id=acting_branch_id,
                    to_branch_id=dest_booking.branch_id,
                    amount=pay_amt,
                    status="Pending",
                    description=f"Due cleared at origin branch for transferred case #{booking.id} -> #{dest_booking.id}",
                    created_by=user_id,
                    created_at=datetime.now(timezone.utc)
                )
                db.session.add(ibs)

            remaining_due = float(dest_booking.due_amount)
        else:
            effective_due = Decimal(str(booking.due_amount or 0))
            if pay_amt > effective_due:
                return {"error": f"Payment {pay_amt} exceeds due amount {effective_due}"}, 400

            booking.paid_amount = Decimal(str(booking.paid_amount or 0)) + pay_amt
            booking.due_amount = effective_due - pay_amt
            booking.update_at = datetime.now(timezone.utc)
            booking.update_by = user_id
            db.session.add(booking)

            remaining_due = float(booking.due_amount)

        # Record PaymentTransaction at the branch that actually collected the cash
        transaction = PaymentTransaction(
            branch_id=acting_branch_id,
            booking_id=booking.id,
            amount=pay_amt,
            direction="IN",
            payment_type=payment_type,
            transaction_type="DueClearance",
            created_by=user_id,
            payment_date=datetime.now(timezone.utc)
        )
        db.session.add(transaction)
        db.session.commit()

        return {
            "message": "Due cleared successfully",
            "remaining_due": remaining_due,
            "paid_now": float(pay_amt),
            "transaction_id": transaction.id
        }, 200

    except Exception as e:
        db.session.rollback()
        print("Error in clear_booking_due:", e)
        return {"error": str(e)}, 500

# 2. ADD NEW function to fetch receipt data
def get_due_receipt_details(transaction_id):
    try:
        # Fetch the transaction
        txn = PaymentTransaction.query.get(transaction_id)
        if not txn:
            return {"error": "Transaction not found"}, 404
        
        # Fetch related booking and branch info
        booking = TestBooking.query.get(txn.booking_id)
        dest_bk = TestBooking.query.get(booking.transferred_to_booking_id) if (booking and getattr(booking, 'is_transferred_out', False) and getattr(booking, 'transferred_to_booking_id', None)) else None
        branch = Branch.query.get(txn.branch_id)
        user = User.query.get(txn.created_by)

        data = {
            "receipt_no": txn.id,
            "date": to_local(txn.payment_date, "%d-%b-%Y %I:%M:%S %p"),
            "amount_paid": float(txn.amount),
            "payment_mode": txn.payment_type,
            
            # Patient Details (always show original patient receipt Booking ID for transferred-in cases)
            "booking_id": booking.transferred_from_booking_id if (getattr(booking, "is_transferred_in", False) and getattr(booking, "transferred_from_booking_id", None)) else booking.id,
            "internal_booking_id": booking.id,
            "mr_no": booking.mr_no,
            "patient_name": booking.patient_name,
            "contact_no": booking.contact_no,
            "age": booking.age,
            "gender": booking.gender,

            # Financials
            "total_booking_amount": float(booking.total_amount) if getattr(booking, 'total_amount', None) is not None else float((booking.net_receivable or 0) + (booking.discount_value or 0)),
            "remaining_due": float(dest_bk.due_amount) if (getattr(booking, "is_transferred_out", False) and dest_bk) else float(booking.due_amount or 0),
            
            # Branch/System Info
            "branch_name": branch.branch_name if branch else "Main Branch",
            "branch_address": branch.address if branch else "",
            "branch_contact": branch.contact_number if branch else "",
            "received_by": user.name if user else "System"
        }
        return data, 200

    except Exception as e:
        print(f"Error fetching due receipt: {str(e)}")
        return {"error": "Failed to generate receipt"}, 500

# ... (Keep existing imports)
def get_dues_list(branch_id, from_date=None, to_date=None, status=None):
    try:
        if not from_date or not to_date:
            raise BadRequest("Both from_date and to_date are required.")

        if not branch_id:
            return {"error": "branch_id is required"}, 400

        start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id)

        bookings = db.session.query(TestBooking).filter(
            TestBooking.branch_id == int(branch_id),
            TestBooking.create_at >= start_utc,
            TestBooking.create_at <= end_utc
        ).order_by(TestBooking.create_at.desc()).all()

        # Batch fetch linked destination bookings for any transferred-out records
        dest_ids = [b.transferred_to_booking_id for b in bookings if getattr(b, "is_transferred_out", False) and getattr(b, "transferred_to_booking_id", None)]
        dest_map = {}
        if dest_ids:
            for dbk in TestBooking.query.filter(TestBooking.id.in_(dest_ids)).all():
                dest_map[dbk.id] = dbk

        dues_list = []
        total_due_amount = 0

        for b in bookings:
            is_tr_out = bool(getattr(b, "is_transferred_out", False))
            dest_bk = dest_map.get(getattr(b, "transferred_to_booking_id", None)) if is_tr_out else None
            effective_due = float(dest_bk.due_amount or 0) if dest_bk else float(b.due_amount or 0)

            if status == 'unpaid' and effective_due <= 0:
                continue
            elif status == 'paid' and effective_due > 0:
                continue

            last_txn = (db.session.query(PaymentTransaction.id)
                        .filter(PaymentTransaction.booking_id == b.id)
                        .order_by(PaymentTransaction.id.desc())
                        .first())
            last_txn_id = last_txn[0] if last_txn else None

            # Fetch latest DueClearance transaction across this booking or linked booking
            linked_ids_for_dc = [b.id]
            if getattr(b, "transferred_to_booking_id", None):
                linked_ids_for_dc.append(b.transferred_to_booking_id)
            if getattr(b, "transferred_from_booking_id", None):
                linked_ids_for_dc.append(b.transferred_from_booking_id)

            dc_txn = (
                db.session.query(PaymentTransaction, User.name.label("u_name"))
                .outerjoin(User, User.id == PaymentTransaction.created_by)
                .filter(
                    PaymentTransaction.booking_id.in_(linked_ids_for_dc),
                    PaymentTransaction.transaction_type == "DueClearance"
                )
                .order_by(PaymentTransaction.payment_date.desc())
                .first()
            )
            creator_user = User.query.get(b.create_by) if b.create_by else None
            orig_b_id = b.transferred_from_booking_id and b.transferred_from_branch_id if getattr(b, "is_transferred_in", False) else b.branch_id
            orig_br = Branch.query.get(orig_b_id) if orig_b_id else None

            dues_list.append({
                "booking_id": b.id,
                "display_booking_id": b.display_id,
                "mr_no": b.mr_no,
                "patient_name": b.patient_name,
                "contact_no": b.contact_no,
                "date": to_local(b.create_at, "%d-%m-%Y") if b.create_at else None,
                "time": to_local(b.create_at, "%I:%M:%S %p") if b.create_at else "",
                "total_amount": float(b.net_receivable or 0),
                "paid_amount": float(b.paid_amount or 0),
                "due_amount": effective_due,
                "is_transferred_out": is_tr_out,
                "is_transferred_in": bool(getattr(b, "is_transferred_in", False)),
                "booking_branch": orig_br.branch_name if orig_br else "",
                "created_by": creator_user.name if creator_user else "Staff",
                "due_cleared_at": to_local(dc_txn[0].payment_date, "%d/%m/%Y") if dc_txn and dc_txn[0].payment_date else None,
                "due_cleared_by": dc_txn[1] if dc_txn else None,
                "last_transaction_id": dc_txn[0].id if dc_txn else last_txn_id
            })

            if effective_due > 0:
                total_due_amount += effective_due

        return {
            "dues": dues_list,
            "total_outstanding_amount": total_due_amount,
            "count": len(dues_list)
        }, 200

    except BadRequest as e:
        return {"error": str(e.description)}, 400
    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        return {"error": str(e)}, 500
def update_booking_total_films(booking_id):
    total = db.session.query(
        db.func.sum(TestFilmUsage.films_used)
    ).filter_by(booking_id=booking_id).scalar() or 0

    booking = TestBooking.query.get(booking_id)
    booking.total_no_of_films_used = total
    db.session.add(booking)

    return total

def add_film_usage(booking_id, films_used, usage_type, used_by, branch_id, reason=None):
    usage = TestFilmUsage(
        booking_id=booking_id,
        films_used=films_used,
        films_required=films_used,
        usage_type=usage_type,
        reason=reason,
        used_by=used_by,
        branch_id=branch_id
    )
    db.session.add(usage)
    db.session.flush()  # usage.id created

    # Inventory OUT
    inventory_transaction(
        quantity=films_used,
        transaction_type="OUT",
        booking_id=booking_id,
        handled_by=used_by,
        branch_id=branch_id,
        reason="Films consumed"
    )

    # Recalculate totals
    update_booking_total_films(booking_id)

    return usage

def inventory_transaction(quantity, transaction_type, handled_by, branch_id, booking_id=None, reason=""):
    if transaction_type not in ["IN", "OUT", "ADJUST"]:
        raise ValueError("Invalid transaction_type")

    txn = FilmInventoryTransaction(
        transaction_type=transaction_type,
        quantity=quantity,
        handled_by=handled_by,
        branch_id=branch_id,
        booking_id=booking_id,
        reason=reason
    )
    
    db.session.add(txn)
    db.session.flush()  # ← REQ
    return txn


def get_current_film_balance(branch_id):
    """Return the all-time current film balance for a branch.

    Balance = SUM(IN + ADJUST quantities) - SUM(OUT quantities).
    This is the single source of truth for both the staff dashboard
    and the film inventory report page.
    """
    q = FilmInventoryTransaction
    result = db.session.query(
        func.sum(case(
            (q.transaction_type.in_(["IN", "ADJUST"]), q.quantity),
            else_=0
        )).label("total_in"),
        func.sum(case(
            (q.transaction_type == "OUT", q.quantity),
            else_=0
        )).label("total_out")
    ).filter(q.branch_id == branch_id).one()

    total_in = int(result.total_in or 0)
    total_out = int(result.total_out or 0)
    return total_in - total_out


def get_low_film_balance_alerts_service(user_role, branch_id, threshold=5):
    """
    Single-query low printer film balance alert check (balance <= threshold).
    - admin: checks ALL active branches that have film ledger activity
    - staff / techician: checks their current branch only
    - other roles (e.g. doctor): returns empty list immediately
    """
    role_norm = str(user_role or "").strip().lower()
    if role_norm not in ("admin", "staff", "techician"):
        return {"threshold": threshold, "alerts": []}, 200

    try:
        from sqlalchemy import text
        params = {"threshold": int(threshold), "branch_id": None}
        if role_norm != "admin":
            if not branch_id or not str(branch_id).strip().isdigit():
                return {"threshold": threshold, "alerts": []}, 200
            params["branch_id"] = int(branch_id)

        rows = db.session.execute(text("""
            SELECT
                b.id AS branch_id,
                b.branch_name AS branch_name,
                COUNT(f.id) AS txn_count,
                COALESCE(SUM(CASE WHEN f.transaction_type::text IN ('IN', 'ADJUST') THEN f.quantity ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN f.transaction_type::text = 'OUT' THEN f.quantity ELSE 0 END), 0) AS balance
            FROM branch b
            JOIN film_inventory_transactions f ON f.branch_id = b.id
            WHERE b.is_active = TRUE
              AND (CAST(:branch_id AS INTEGER) IS NULL OR b.id = CAST(:branch_id AS INTEGER))
            GROUP BY b.id, b.branch_name
            HAVING COUNT(f.id) > 0
               AND (
                   COALESCE(SUM(CASE WHEN f.transaction_type::text IN ('IN', 'ADJUST') THEN f.quantity ELSE 0 END), 0)
                   - COALESCE(SUM(CASE WHEN f.transaction_type::text = 'OUT' THEN f.quantity ELSE 0 END), 0)
               ) <= :threshold
            ORDER BY balance ASC, b.id ASC
        """), params).mappings().all()

        alerts = []
        for r in rows:
            bal = int(r["balance"] or 0)
            b_id = int(r["branch_id"])
            alerts.append({
                "branch_id": b_id,
                "branch_name": r["branch_name"] or f"Branch #{b_id}",
                "balance": bal,
                "severity": "empty" if bal <= 0 else "low",
                "state_token": f"{b_id}:{bal}",
            })
        return {"threshold": int(threshold), "alerts": alerts}, 200
    except Exception as e:
        print("Error in get_low_film_balance_alerts_service:", e)
        return {"threshold": int(threshold), "alerts": []}, 200


def _get_continuous_lab_bounds(from_date_obj, to_date_obj, branch_id=None):
    """Return continuous 24h local lab-day UTC bounds (08:00 AM local -> 08:00 AM+1 local) with local_tz."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    tz_name = "Asia/Karachi"
    if branch_id is not None:
        branch = Branch.query.get(branch_id)
        if branch and getattr(branch, "timezone", None):
            tz_name = branch.timezone
    try:
        local_tz = ZoneInfo(tz_name)
    except Exception:
        local_tz = ZoneInfo("Asia/Karachi")

    start_local = datetime(from_date_obj.year, from_date_obj.month, from_date_obj.day, 8, 0, 0, tzinfo=local_tz)
    end_local = datetime(to_date_obj.year, to_date_obj.month, to_date_obj.day, 8, 0, 0, tzinfo=local_tz) + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc), local_tz


def _film_txn_lab_date(dt, local_tz):
    """Map a UTC/naive transaction timestamp to its local lab-day date (08:00 AM -> 08:00 AM+1)."""
    from datetime import timedelta
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ldt = dt.astimezone(local_tz)
    return (ldt - timedelta(days=1)).date() if ldt.hour < 8 else ldt.date()


def get_inventory_summary(from_date, to_date, branch_id=None):
    try:
        if not from_date or not to_date:
            raise BadRequest("Both from_date and to_date are required.")

        try:
            from_date_obj = datetime.strptime(from_date, "%Y-%m-%d").date()
            to_date_obj = datetime.strptime(to_date, "%Y-%m-%d").date()
        except ValueError:
            raise BadRequest("Date format must be YYYY-MM-DD.")

        if from_date_obj > to_date_obj:
            raise BadRequest("from_date cannot be greater than to_date.")

        start_utc, end_utc, _ = _get_continuous_lab_bounds(from_date_obj, to_date_obj, branch_id)
        q = FilmInventoryTransaction

        query = db.session.query(
            func.sum(case((q.transaction_type == "IN", q.quantity), else_=0)).label("total_in"),
            func.sum(case((q.transaction_type == "OUT", q.quantity), else_=0)).label("total_out"),
            func.sum(case((q.transaction_type == "ADJUST", q.quantity), else_=0)).label("total_adjust")
        ).filter(
            q.transaction_date >= start_utc,
            q.transaction_date < end_utc
        )

        prior_query = db.session.query(
            func.sum(case((q.transaction_type.in_(["IN", "ADJUST"]), q.quantity), else_=0)).label("prior_in"),
            func.sum(case((q.transaction_type == "OUT", q.quantity), else_=0)).label("prior_out")
        ).filter(
            q.transaction_date < start_utc
        )

        if branch_id is not None:
            query = query.filter(q.branch_id == branch_id)
            prior_query = prior_query.filter(q.branch_id == branch_id)

        results = query.one()
        prior_res = prior_query.one()

        total_in = int(results.total_in or 0)
        total_out = int(results.total_out or 0)
        total_adjust = int(results.total_adjust or 0)
        opening_balance = int(prior_res.prior_in or 0) - int(prior_res.prior_out or 0)
        closing_balance = (opening_balance + total_in + total_adjust) - total_out
        current_balance = get_current_film_balance(branch_id) if branch_id is not None else closing_balance

        return {
            "opening_balance": opening_balance,
            "total_in": total_in,
            "total_out": total_out,
            "balance": closing_balance,
            "current_balance": current_balance,
            "status": "success"
        }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


def get_film_inventory_report(branch_id=None, from_date=None, to_date=None):
    today_local = datetime.now(timezone.utc).date()
    try:
        from_date_obj = datetime.strptime(from_date, "%Y-%m-%d").date() if from_date else today_local
        to_date_obj = datetime.strptime(to_date, "%Y-%m-%d").date() if to_date else from_date_obj
    except ValueError:
        return {"error": "Invalid date format. Expected YYYY-MM-DD."}, 400

    start_utc, end_utc, local_tz = _get_continuous_lab_bounds(from_date_obj, to_date_obj, branch_id)

    # --- Compute opening balance from all transactions BEFORE start_utc ---
    prior_query = (
        db.session.query(
            func.sum(case(
                (FilmInventoryTransaction.transaction_type.in_(["IN", "ADJUST"]),
                 FilmInventoryTransaction.quantity),
                else_=0
            )).label("in_qty"),
            func.sum(case(
                (FilmInventoryTransaction.transaction_type == "OUT",
                 FilmInventoryTransaction.quantity),
                else_=0
            )).label("out_qty")
        )
        .filter(FilmInventoryTransaction.transaction_date < start_utc)
    )
    if branch_id:
        prior_query = prior_query.filter(FilmInventoryTransaction.branch_id == branch_id)

    prior_res = prior_query.one()
    opening_balance = int((prior_res.in_qty or 0)) - int((prior_res.out_qty or 0))

    # Fetch all in-range transactions with handler names, bucketed by local continuous lab day
    txn_query = (
        db.session.query(
            FilmInventoryTransaction,
            User.name.label("handler_name"),
        )
        .outerjoin(User, User.id == FilmInventoryTransaction.handled_by)
        .filter(
            FilmInventoryTransaction.transaction_date >= start_utc,
            FilmInventoryTransaction.transaction_date < end_utc,
        )
    )
    if branch_id:
        txn_query = txn_query.filter(FilmInventoryTransaction.branch_id == branch_id)

    txns = txn_query.order_by(FilmInventoryTransaction.transaction_date.asc(), FilmInventoryTransaction.id.asc()).all()

    import re
    from app.models.branch import Branch

    branch_map = {b.id: b.branch_name for b in Branch.query.all()}

    def _replace_branch_ids(txt):
        return re.sub(
            r"\bBranch\s+(\d+)\b",
            lambda m: branch_map.get(int(m.group(1)), m.group(0)),
            txt or "",
        )

    day_map = {}
    in_by_day = {}
    in_booking_ids = set()
    for txn, handler_name in txns:
        dt = _film_txn_lab_date(txn.transaction_date, local_tz)
        if dt is None:
            continue
        if dt not in day_map:
            day_map[dt] = {"IN": 0, "OUT": 0, "ADJUST": 0}
        t_type = str(txn.transaction_type or "")
        qty = int(txn.quantity or 0)
        if t_type in day_map[dt]:
            day_map[dt][t_type] += qty
        if t_type == "IN":
            in_by_day.setdefault(dt, []).append((txn, handler_name))
            if txn.booking_id:
                in_booking_ids.add(txn.booking_id)

    booking_map = {}
    if in_booking_ids:
        bk_rows = (
            db.session.query(TestBooking.id, TestBooking.patient_name, TestBooking.mr_no)
            .filter(TestBooking.id.in_(list(in_booking_ids)))
            .all()
        )
        for bid, pname, mr in bk_rows:
            booking_map[bid] = (pname, mr)

    report = []
    previous_closing = opening_balance

    for dt in sorted(day_map.keys()):
        opening = previous_closing
        used = day_map[dt]["OUT"]
        new_packets = day_map[dt]["IN"]
        adjustments = day_map[dt]["ADJUST"]
        closing = (opening + new_packets + adjustments) - used
        disp_date = dt.strftime("%d-%b-%Y")
        iso_date = dt.strftime("%Y-%m-%d")

        if new_packets > 0:
            day_ins = in_by_day.get(dt, [])
            if day_ins:
                for ins, handler_name in day_ins:
                    qty_val = int(ins.quantity or 0)
                    handler = (handler_name or "").strip()
                    raw_reason = (ins.reason or "").strip()
                    reason_clean = _replace_branch_ids(raw_reason)
                    reason_lower = reason_clean.lower()

                    time_str = ""
                    if ins.transaction_date:
                        t_dt = ins.transaction_date
                        if t_dt.tzinfo is None:
                            t_dt = t_dt.replace(tzinfo=timezone.utc)
                        time_str = t_dt.astimezone(local_tz).strftime("%I:%M %p")

                    time_part = f" at {time_str}" if time_str else ""
                    bk_part = ""
                    if ins.booking_id:
                        b_info = booking_map.get(ins.booking_id)
                        if b_info and b_info[0]:
                            bk_part = f" — Booking #{ins.booking_id} ({b_info[0]})"
                        else:
                            bk_part = f" — Booking #{ins.booking_id}"

                    if "transfer" in reason_lower:
                        stripped_reason = re.sub(r"^refund\s*:\s*", "", reason_clean, flags=re.IGNORECASE).strip()
                        by_part = f" — by {handler}" if handler else ""
                        reason_part = f" ({stripped_reason})" if stripped_reason else ""
                        msg = f"Films Returned (Transfer) +{qty_val} Films{bk_part}{by_part}{time_part}{reason_part}"
                    elif "appointment" in reason_lower:
                        by_part = f" — by {handler}" if handler else ""
                        reason_part = f" ({reason_clean})" if reason_clean else ""
                        msg = f"Films Returned (Appointment) +{qty_val} Films{bk_part}{by_part}{time_part}{reason_part}"
                    elif "refund" in reason_lower:
                        by_part = f" — by {handler}" if handler else ""
                        reason_part = f" ({reason_clean})" if reason_clean else ""
                        msg = f"Films Returned (Refund) +{qty_val} Films{bk_part}{by_part}{time_part}{reason_part}"
                    elif reason_clean.startswith("MRI Film Packet #"):
                        by_part = f"Inserted by {handler}" if handler else "Inserted via QR Scan"
                        msg = f"New Packet Insert +{qty_val} Films — {by_part}{time_part} ({reason_clean})"
                    else:
                        by_part = f" — Added by {handler}" if handler else ""
                        reason_part = f" ({reason_clean})" if reason_clean else ""
                        msg = f"New Packet Insert +{qty_val} Films{bk_part}{by_part}{time_part}{reason_part}"

                    report.append({
                        "type": "packet",
                        "date": disp_date,
                        "iso_date": iso_date,
                        "message": msg,
                        "inserted_by": handler or None,
                        "reason": reason_clean or None,
                    })
            else:
                report.append({
                    "type": "packet",
                    "date": disp_date,
                    "iso_date": iso_date,
                    "message": f"New Packet Insert +{new_packets} Films"
                })

        report.append({
            "type": "normal",
            "date": disp_date,
            "iso_date": iso_date,
            "opening": opening,
            "closing": closing,
            "used": used,
            "total_use": used
        })

        previous_closing = closing

    if not report:
        report.append({
            "type": "normal",
            "date": to_date_obj.strftime("%d-%b-%Y"),
            "iso_date": to_date_obj.strftime("%Y-%m-%d"),
            "opening": opening_balance,
            "closing": opening_balance,
            "used": 0,
            "total_use": 0
        })

    return {"data": report}, 200



def get_films_audit(branch_id=None, from_date=None, to_date=None):
    try:
        from app.models.role import Role
        from sqlalchemy.orm import aliased

        UsedByU = aliased(User)
        UsedByR = aliased(Role)
        BookerU = aliased(User)
        EditorU = aliased(User)
        EditorR = aliased(Role)
        TechDoneU = aliased(User)

        query = (
            db.session.query(
                TestFilmUsage.id.label("usage_id"),
                TestFilmUsage.booking_id,
                TestFilmUsage.films_required,
                TestFilmUsage.films_used,
                TestFilmUsage.usage_type,
                TestFilmUsage.reason,
                TestFilmUsage.used_at,
                TestFilmUsage.last_edited_by,
                TestFilmUsage.last_edited_at,
                UsedByU.name.label("used_by_name"),
                UsedByR.role.label("used_by_role"),
                TestBooking.patient_name.label("patient_name"),
                TestBooking.is_transferred_in.label("is_transferred_in"),
                TestBooking.transferred_from_booking_id.label("transferred_from_booking_id"),
                TestBooking.tech_work_status.label("tech_work_status"),
                TestBooking.tech_done_at.label("tech_done_at"),
                BookerU.name.label("booked_by_name"),
                EditorU.name.label("edited_by_name"),
                EditorR.role.label("edited_by_role"),
                TechDoneU.name.label("tech_done_by_name"),
            )
            .outerjoin(UsedByU, UsedByU.id == TestFilmUsage.used_by)
            .outerjoin(UsedByR, UsedByR.id == UsedByU.role_id)
            .outerjoin(TestBooking, TestBooking.id == TestFilmUsage.booking_id)
            .outerjoin(BookerU, BookerU.id == TestBooking.create_by)
            .outerjoin(EditorU, EditorU.id == TestFilmUsage.last_edited_by)
            .outerjoin(EditorR, EditorR.id == EditorU.role_id)
            .outerjoin(TechDoneU, TechDoneU.id == TestBooking.tech_done_by)
        )

        # Filter branch
        if branch_id:
            query = query.filter(TestFilmUsage.branch_id == branch_id)

        # Filter by date range
        if from_date:
            query = query.filter(TestFilmUsage.used_at >= from_date)

        if to_date:
            from datetime import datetime, timedelta
            to_date_end = datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1)
            query = query.filter(TestFilmUsage.used_at < to_date_end)

        query = query.order_by(TestFilmUsage.used_at.desc(), TestFilmUsage.id.desc())
        records = query.all()

        result = []
        for r in records:
            is_edit_type = (r.usage_type in ("Extra", "Repeat", "Error"))
            is_edited = bool(r.last_edited_by or is_edit_type)
            ed_role = (r.edited_by_role or "").strip().lower()
            ub_role = (r.used_by_role or "").strip().lower()
            edited_by_tech = bool(
                (r.last_edited_by and ed_role == "techician")
                or (is_edit_type and ub_role == "techician")
            )
            editor_display = r.edited_by_name or (r.used_by_name if is_edit_type else None)

            disp_bid = r.transferred_from_booking_id if (r.is_transferred_in and r.transferred_from_booking_id) else r.booking_id
            tech_attended = bool((r.tech_work_status or "") in ("Done", "Attended"))
            result.append({
                "usage_id": r.usage_id,
                "booking_id": r.booking_id,
                "display_booking_id": disp_bid,
                "is_transferred_in": bool(r.is_transferred_in),
                "patient_name": r.patient_name or "",
                "booked_by": r.booked_by_name or "—",
                "films_required": r.films_required,
                "films_used": r.films_used,
                "usage_type": r.usage_type,
                "reason": r.reason,
                "used_by": r.used_by_name or "Unknown",
                "used_at": to_local(r.used_at, "%d-%m-%Y %I:%M:%S %p") if r.used_at else None,
                "used_at_sort": r.used_at.isoformat() if r.used_at else "",
                "is_edited": is_edited,
                "edited_by_technician": edited_by_tech,
                "edited_by_name": editor_display,
                "last_edited_at": to_local(r.last_edited_at, "%d-%m-%Y %I:%M:%S %p") if r.last_edited_at else None,
                "tech_attended": tech_attended,
                "attended_by_name": r.tech_done_by_name if tech_attended else None,
                "attended_at": to_local(r.tech_done_at, "%d-%m-%Y %I:%M:%S %p") if (tech_attended and r.tech_done_at) else None,
            })

        return {"data": result}, 200

    except Exception as e:
        print("Error in get_films_audit:", str(e))
        return {"error": str(e)}, 500


def edit_film_usage_by_booking(booking_id, test_id, films_under_test,total_new_films_used, usage_type, edited_by, reason="Edited film usage"):
    print(f"Editing film usage: Booking {booking_id}, Test {test_id}, New Total {total_new_films_used}")

    # ---- Basic Validations ----
    if not booking_id:
        return {"error": "booking_id is required"}, 400
    if not test_id:
        return {"error": "test_id is required"}, 400
    if total_new_films_used is None or total_new_films_used < 0:
        return {"error": "Invalid Films value"}, 400
    if usage_type not in ['Normal', 'Extra', 'Repeat', 'Error']:
        return {"error": "Invalid usage_type value"}, 400

    # 1. Fetch the usage record
    usage = TestFilmUsage.query.filter_by(booking_id=booking_id).first()
    if not usage:
        return {"error": "Film usage record not found for this booking"}, 404

    # 2. Fetch the specific test detail record to update individual film count
    # This is the specific line you requested to update no_of_films in TestBookingDetails
    test_detail = TestBookingDetails.query.filter_by(booking_id=booking_id, test_id=test_id).first()
    if not test_detail:
        return {"error": "Test details not found for this specific test/booking"}, 404

    old_value = usage.films_used
    difference = total_new_films_used - old_value

    try:
        # ---- UPDATE INDIVIDUAL TEST DETAIL ----
        # This updates the specific test's film count
        test_detail.no_of_films = films_under_test 
        db.session.add(test_detail)

        # ---- UPDATE GLOBAL FILM USAGE RECORD ----
        usage.last_edited_old_value = old_value
        usage.last_edited_at = datetime.now(timezone.utc)
        usage.last_edited_by = edited_by
        usage.usage_type = usage_type
        usage.used_by = edited_by
        usage.used_at = datetime.now(timezone.utc)
        usage.films_used = total_new_films_used
        usage.reason = reason
        db.session.add(usage)

        # ---- INVENTORY IMPACT ----
        if difference > 0:
            inventory_transaction(
                quantity=difference,
                transaction_type="OUT",
                handled_by=edited_by,
                branch_id=usage.branch_id,
                booking_id=booking_id,
                reason=f"Film usage increased for Test ID: {test_id}"
            )
        elif difference < 0:
            inventory_transaction(
                quantity=abs(difference),
                transaction_type="ADJUST",
                handled_by=edited_by,
                branch_id=usage.branch_id,
                booking_id=booking_id,
                reason=f"Film usage reduced for Test ID: {test_id}"
            )

        # ---- UPDATE BOOKING TOTAL FILMS ----
        # This calls your existing function to sync the TestBooking table
        update_booking_total_films(booking_id)

        # FINAL COMMIT
        db.session.commit()

        return {
            "message": "Film usage updated successfully",
            "old_value": old_value,
            "new_value": total_new_films_used,
            "difference": difference
        }, 201

    except Exception as e:
        db.session.rollback()
        print("Film usage update error:", str(e))
        return {"error": str(e)}, 500

def get_booking_details(booking_id: int):
    """
    Fetch a booking with related branch, referred doctor, and test details.
    Optimized for speed and safe error handling.
    """

    if not booking_id:
        return {"error": "Invalid booking id"}, 400

    try:
        # --- Fetch booking ---
        booking = (
            db.session.query(TestBooking)
            .filter(TestBooking.id == booking_id)
            .first()
        )

        if not booking:
            return {"error": "Booking not found"}, 404

        # --- Branch ---
        branch = (
            db.session.query(Branch)
            .with_entities(
                Branch.branch_name,
                Branch.contact_number,
                Branch.address,
                Branch.additional_contact_number,
            )
            .filter(Branch.id == booking.branch_id)
            .first()
        )

        # --- Referred doctor ---
        referred_name = None
        if booking.referred_dr:
            referred = (
                db.session.query(Referred)
                .with_entities(Referred.name)
                .filter(Referred.id == booking.referred_dr)
                .first()
            )
            referred_name = referred.name if referred else None

        # --- Tests ---
        tests = (
            db.session.query(
                TestBookingDetails.test_id,
                TestBookingDetails.quantity,
                TestBookingDetails.no_of_films,
                TestBookingDetails.amount,
                TestBookingDetails.film_issued,
                TestBookingDetails.reporting_date,
                TestBookingDetails.sample_to_follow,
            )
            .filter(TestBookingDetails.booking_id == booking.id)
            .all()
        )

        test_list = [
            {
                "test_id": t.test_id,
                "quantity": t.quantity,
                "no_of_films": t.no_of_films,
                "amount": float(t.amount or 0),
                "film_issued": t.film_issued,
                "reporting_date": (
                    to_local(t.reporting_date, "%d-%b-%Y")
                    if t.reporting_date else None
                ),
                "test_name": db.session.query(Test_registration.test_name)
                                .filter(Test_registration.id == t.test_id)
                                .scalar(),  
                "sample_to_follow": t.sample_to_follow,
            }
            for t in tests
        ]

        # --- Deserialize technician comments ---
        try:
            technician_comments = (
                json.loads(booking.technician_comments)
                if booking.technician_comments
                else {"comments": []}
            )
        except (json.JSONDecodeError, TypeError):
            technician_comments = {"comments": []}

        # --- Final structured response ---
        display_bk_id = (
            booking.transferred_from_booking_id
            if (getattr(booking, "is_transferred_in", False) and getattr(booking, "transferred_from_booking_id", None))
            else booking.id
        )
        return {
            "booking_id": booking.id,
            "display_booking_id": display_bk_id,
            "is_transferred_in": bool(getattr(booking, "is_transferred_in", False)),
            "mr_no": booking.mr_no,
            "patient_name": booking.patient_name,
            "technician_comments": technician_comments,
            "gender": booking.gender,
            "age": booking.age,
            "age_unit": booking.age_unit or "Years",
            "contact_no": booking.contact_no,
            "referred_by": referred_name or "Self",
            "branch": {
                "name": branch.branch_name if branch else None,
                "contact": branch.contact_number if branch else None,
                "address": branch.address if branch else None,
                "additional_contact": branch.additional_contact_number if branch else None,
            },
            "financials": {
                "discount_type": booking.discount_type,
                "discount_value": float(booking.discount_value or 0),
                "gross_total": float(booking.total_amount) if getattr(booking, 'total_amount', None) is not None else float((booking.net_receivable or 0) + (booking.discount_value or 0)),
                "net_payable": float(booking.net_receivable or 0),
                "received": float(booking.paid_amount or 0),
                "balance": float(booking.due_amount or 0),
            },
            "tests": test_list,
            "booking_date": to_local(booking.create_at, "%d-%b-%Y") if booking.create_at else "",
            "booking_time": to_local(booking.create_at, "%I:%M:%S %p") if booking.create_at else "",
            "printed_at": to_local(datetime.now(timezone.utc), "%d-%b-%Y %I:%M:%S %p"),
            "current_user": session.get("user_name"),
            "is_appointment": booking.is_appointment,
        }, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": "Database error: " + str(e.__dict__.get("orig", e))}, 500

    except Exception as e:
        return {"error": "Unexpected error: " + str(e)}, 500


def _format_test_booking(row, extra_data=None):
    extra = extra_data or {}
    b_id = row.id

    transfer_in_log = None
    if row.is_transferred_in:
        log = BookingTransferLog.query.filter_by(new_booking_id=row.id).first()
        if log:
            transfer_in_log = {
                "log_id": log.id,
                "from_branch_id": log.from_branch_id,
                "transferred_at": to_local(log.transferred_at, "%d-%m-%Y %I:%M:%S %p") if log.transferred_at else None,
                "reason": log.reason
            }

    raw_details = row.test_booking_details or []
    if isinstance(raw_details, list):
        details = [d for d in raw_details if d and d.get("id") is not None]
    else:
        details = []

    is_tr_out = bool(getattr(row, "is_transferred_out", False))
    is_tr_in = bool(getattr(row, "is_transferred_in", False))

    legacy_tl = extra.get("legacy_tr_log", {}).get(b_id, {}) if is_tr_in else {}
    resolved_from_bid = getattr(row, "transferred_from_branch_id", None) or legacy_tl.get("from_branch_id")
    resolved_from_bk_id = getattr(row, "transferred_from_booking_id", None) or legacy_tl.get("old_booking_id")

    to_b_name = extra.get("branch_names", {}).get(getattr(row, "transferred_to_branch_id", None))
    from_b_name = extra.get("branch_names", {}).get(resolved_from_bid) or legacy_tl.get("from_branch_name")

    dest_info = extra.get("destination_info", {}).get(getattr(row, "transferred_to_booking_id", None), {})
    orig_info = extra.get("origin_info", {}).get(resolved_from_bk_id, {})

    # For transferred-out bookings, always mirror live film_issued status from destination branch
    if is_tr_out and dest_info.get("film_status_map"):
        dest_fmap = dest_info["film_status_map"]
        details = [
            {**d, "film_issued": bool(dest_fmap.get(d.get("id"), d.get("film_issued", False)))}
            for d in details
        ]

    # Exact per-branch cash split so neither branch overstates cash held
    if is_tr_out:
        origin_cash_held = float(getattr(row, "transferred_cash_held", 0) or 0)
        dest_total_paid = float(dest_info.get("paid_amount", origin_cash_held))
        dest_cash_collected = max(0.0, round(dest_total_paid - origin_cash_held, 2))
        total_paid_combined = round(origin_cash_held + dest_cash_collected, 2)
    elif is_tr_in:
        origin_cash_held = float(orig_info.get("transferred_cash_held", legacy_tl.get("transferred_cash_held", 0)) or 0)
        dest_total_paid = float(row.paid_amount or 0)
        dest_cash_collected = max(0.0, round(dest_total_paid - origin_cash_held, 2))
        total_paid_combined = dest_total_paid
    else:
        origin_cash_held = float(row.paid_amount or 0)
        dest_cash_collected = 0.0
        total_paid_combined = origin_cash_held

    referred_lookup = extra.get("referred_map", {})
    non_dr_info = referred_lookup.get(getattr(row, "referred_non_dr_id", None)) or {}
    share_to_info = referred_lookup.get(row.give_share_to) or {}

    local_doc_info = extra.get("doctor_assign_map", {}).get(b_id) or {}
    if is_tr_out and not local_doc_info and dest_info.get("assigned_doctor_name"):
        assigned_doc_name = dest_info.get("assigned_doctor_name")
        doc_report_status = dest_info.get("doctor_report_status")
        doc_report_details_id = dest_info.get("report_details_id")
        doc_report_file_url = dest_info.get("report_file_url")
    else:
        assigned_doc_name = local_doc_info.get("doctor_name")
        doc_report_status = local_doc_info.get("status")
        doc_report_details_id = local_doc_info.get("report_details_id")
        doc_report_file_url = local_doc_info.get("report_file_url")

    pm_map = extra.get("payment_methods_map", {})

    def _join_methods(methods_list, fallback):
        cleaned = []
        for m in (methods_list or []):
            ms = str(m or "").strip()
            if ms and ms not in cleaned:
                cleaned.append(ms)
        if cleaned:
            return " + ".join(cleaned)
        fb = str(fallback or "Cash").strip()
        return fb if fb else "Cash"

    row_pay_type = getattr(row, "payment_type", None) or "Cash"
    if is_tr_out:
        orig_pay_type = _join_methods(pm_map.get(b_id), row_pay_type)
        dest_bk_id = getattr(row, "transferred_to_booking_id", None)
        dest_pay_type = _join_methods(pm_map.get(dest_bk_id), dest_info.get("payment_type") or orig_pay_type) if dest_cash_collected > 0 else None
        combined_pay_type = _join_methods(
            (pm_map.get(b_id) or ([orig_pay_type] if origin_cash_held > 0 else []))
            + (pm_map.get(dest_bk_id) or ([dest_pay_type] if dest_cash_collected > 0 else [])),
            orig_pay_type,
        )
    elif is_tr_in:
        orig_pay_type = _join_methods(
            pm_map.get(resolved_from_bk_id),
            orig_info.get("payment_type") or row_pay_type,
        )
        dest_pay_type = _join_methods(pm_map.get(b_id), row_pay_type) if dest_cash_collected > 0 else None
        combined_pay_type = _join_methods(
            (pm_map.get(resolved_from_bk_id) or ([orig_pay_type] if origin_cash_held > 0 else []))
            + (pm_map.get(b_id) or ([dest_pay_type] if dest_cash_collected > 0 else [])),
            orig_pay_type,
        )
    else:
        orig_pay_type = _join_methods(pm_map.get(b_id), row_pay_type)
        dest_pay_type = None
        combined_pay_type = orig_pay_type

    pa_map = extra.get("payment_amounts_map", {})
    if b_id in pa_map:
        local_cash_paid = round(float(pa_map[b_id].get("cash", 0.0)), 2)
        local_online_paid = round(float(pa_map[b_id].get("online", 0.0)), 2)
    else:
        fallback_local_amt = origin_cash_held if is_tr_out else (dest_cash_collected if is_tr_in else total_paid_combined)
        fallback_method = orig_pay_type if is_tr_out else (dest_pay_type or orig_pay_type)
        if "cash" in str(fallback_method or "Cash").lower():
            local_cash_paid = round(float(fallback_local_amt or 0.0), 2)
            local_online_paid = 0.0
        else:
            local_cash_paid = 0.0
            local_online_paid = round(float(fallback_local_amt or 0.0), 2)

    raw_tech_status = dest_info.get("tech_work_status") if is_tr_out else getattr(row, "tech_work_status", None)
    tech_attended = bool((raw_tech_status or "") in ("Done", "Attended"))

    def _as_utc(dt_val):
        if not dt_val:
            return None
        return dt_val.replace(tzinfo=timezone.utc) if dt_val.tzinfo is None else dt_val.astimezone(timezone.utc)

    win_start = _as_utc(extra.get("window_start_utc"))
    row_created_utc = _as_utc(getattr(row, "create_at", None))
    row_queued_utc = _as_utc(getattr(row, "queued_at", None))

    return {
        "booking_id": row.id,
        "patient_name": row.patient_name,
        "mr_no": row.mr_no,
        "tech_work_status": "Attended" if tech_attended else "Waiting",
        "tech_attended": tech_attended,
        "date": to_local(row.create_at, "%d-%m-%Y") if row.create_at else None,
        "date_formatted": to_local(row.create_at, "%d-%m-%Y") if row.create_at else None,
        "time_formatted": to_local(row.create_at, "%I:%M:%S %p") if row.create_at else None,
        "datetime_formatted": to_local(row.create_at, "%d-%m-%Y %I:%M:%S %p") if row.create_at else None,
        "raw_create_at": row.create_at.isoformat() if row.create_at else None,
        "age": row.age,
        "age_unit": row.age_unit or "Years",
        "gender": getattr(row, "gender", None),
        "contact_no": getattr(row, "contact_no", None),
        "referred_dr_id": getattr(row, "referred_dr_id", None),
        "referred_dr": row.referred_dr,
        "referred_non_dr_id": getattr(row, "referred_non_dr_id", None),
        "referred_non_dr": non_dr_info.get("name"),
        "give_share_to": row.give_share_to,
        "give_share_to_name": share_to_info.get("name"),
        "give_share_to_is_doctor": share_to_info.get("is_doctor"),
        "sent_to_doctor": row.sent_to_doctor,
        "is_assigned_to_doctor": bool(row.sent_to_doctor or (b_id in extra.get("assigned_booking_ids", set()))),
        "assigned_doctor_name": assigned_doc_name,
        "doctor_report_status": doc_report_status,
        "report_details_id": doc_report_details_id,
        "report_file_url": doc_report_file_url,
        "destination_is_assigned": bool(dest_info.get("is_assigned_to_doctor", False)),
        "test_booking_details": details,
        "has_no_tests": len(details) == 0,
        "technician_comments": row.technician_comments,
        "total_amount": float(row.total_amount) if getattr(row, 'total_amount', None) is not None else float((row.net_receivable or 0) + (row.discount_value or 0)),
        "total_films": row.total_no_of_films_used,
        "discount": float(row.discount_value or 0),
        "discount_type": row.discount_type or "None",
        "discount_value": float(row.discount_value or 0),
        "net_amount": float(row.net_receivable or 0),
        "received": float(row.paid_amount or 0),
        "paid_amount": float(row.paid_amount or 0),
        "payment_type": combined_pay_type,
        "origin_payment_type": orig_pay_type,
        "dest_payment_type": dest_pay_type,
        "local_cash_paid": local_cash_paid,
        "local_online_paid": local_online_paid,
        "balance": float(row.due_amount or 0),
        "due_amount": float(row.due_amount or 0),
        "branch": row.branch_name,
        "is_transferred_in": is_tr_in,
        "is_transferred_out": is_tr_out,
        "is_appointment": row.is_appointment,
        "transfer_in_log": transfer_in_log,
        "transferred_to_branch_id": getattr(row, "transferred_to_branch_id", None),
        "transferred_to_booking_id": getattr(row, "transferred_to_booking_id", None),
        "to_branch_name": to_b_name,
        "transferred_from_branch_id": resolved_from_bid,
        "transferred_from_booking_id": resolved_from_bk_id,
        "from_branch_name": from_b_name,
        "transferred_cash_held": origin_cash_held,
        "origin_cash_held": origin_cash_held,
        "dest_cash_collected": dest_cash_collected,
        "total_paid_combined": total_paid_combined,
        "transfer_reason": getattr(row, "transfer_reason", None),
        "destination_status": dest_info.get("status", "Transferred") if is_tr_out else None,
        "destination_due": dest_info.get("due_amount") if is_tr_out else None,
        "destination_is_queued": dest_info.get("is_queued", True) if is_tr_out else None,
        "due_cleared_at": (extra.get("due_clear_map", {}).get(b_id) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_to_booking_id", None)) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_from_booking_id", None)) or {}).get("cleared_at"),
        "due_cleared_by": (extra.get("due_clear_map", {}).get(b_id) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_to_booking_id", None)) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_from_booking_id", None)) or {}).get("cleared_by"),
        "due_cleared_branch": (extra.get("due_clear_map", {}).get(b_id) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_to_booking_id", None)) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_from_booking_id", None)) or {}).get("cleared_branch"),
        "last_due_txn_id": (extra.get("due_clear_map", {}).get(b_id) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_to_booking_id", None)) or extra.get("due_clear_map", {}).get(getattr(row, "transferred_from_booking_id", None)) or {}).get("txn_id"),
        "referral_share": extra.get("shares", {}).get(b_id),
        "linked_referral_share": extra.get("shares", {}).get(getattr(row, "transferred_to_booking_id", None)) if is_tr_out else (extra.get("shares", {}).get(getattr(row, "transferred_from_booking_id", None)) if is_tr_in else None),
        "pending_refund_request_id": (extra.get("pending_refund_map", {}).get(b_id) or extra.get("pending_refund_map", {}).get(getattr(row, "transferred_to_booking_id", None)) or extra.get("pending_refund_map", {}).get(getattr(row, "transferred_from_booking_id", None))),
        "is_recalled_transfer": bool(extra.get("recalled_map", {}).get(b_id)),
        "recalled_from_branch_name": (extra.get("recalled_map", {}).get(b_id) or {}).get("from_branch_name"),
        "recalled_by": (extra.get("recalled_map", {}).get(b_id) or {}).get("recalled_by"),
        "recalled_at": (extra.get("recalled_map", {}).get(b_id) or {}).get("recalled_at"),
        "recall_reason": (extra.get("recalled_map", {}).get(b_id) or {}).get("recall_reason"),
        "effective_sort_ts": (
            row.queued_at.isoformat()
            if getattr(row, "queued_at", None)
            else (row.create_at.isoformat() if row.create_at else None)
        ),
        "is_prior_day_queued": bool(
            win_start
            and row_created_utc
            and row_queued_utc
            and row_created_utc < win_start
            and row_queued_utc >= win_start
        ),
        "created_by": row.created_by_name,
        "created_at": row.create_at.isoformat() if row.create_at else None,
        "updated_at": row.update_at.isoformat() if row.update_at else None
    }


def get_all_test_bookings(branch_id=None, from_date=None, to_date=None, booking_types=None):
    try:
        from app.models.branch import Branch
        from app.models.referred import ReferralShare

        start_utc = None
        end_utc = None

        if from_date and to_date:
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id)
        elif from_date or to_date:
            raise BadRequest("Both from_date and to_date are required for date filtering.")

        query = (
            db.session.query(
                TestBooking.id,
                TestBooking.patient_name,
                TestBooking.mr_no,
                TestBooking.gender,
                TestBooking.contact_no,
                TestBooking.referred_dr.label("referred_dr_id"),
                TestBooking.referred_non_dr.label("referred_non_dr_id"),
                Referred.name.label("referred_dr"),
                TestBooking.net_receivable,
                TestBooking.total_amount,
                TestBooking.discount_value,
                TestBooking.discount_type,
                TestBooking.is_transferred_in,
                TestBooking.is_transferred_out,
                TestBooking.transferred_to_branch_id,
                TestBooking.transferred_to_booking_id,
                TestBooking.transferred_from_branch_id,
                TestBooking.transferred_from_booking_id,
                TestBooking.transferred_cash_held,
                TestBooking.transfer_reason,
                TestBooking.is_appointment,
                TestBooking.payment_type,
                TestBooking.paid_amount,
                TestBooking.due_amount,
                TestBooking.create_at,
                TestBooking.queued_at,
                TestBooking.total_no_of_films_used,
                TestBooking.technician_comments,
                TestBooking.tech_work_status,
                TestBooking.update_at,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name"),
                TestBooking.give_share_to,
                TestBooking.age,
                TestBooking.age_unit,
                exists().where(
                    DoctorReportingdetails.booking_id == db.cast(TestBooking.id, db.String),
                    DoctorReportingdetails.is_active == True
                ).label("sent_to_doctor"),
                func.coalesce(
                    func.json_agg(
                        func.json_build_object(
                            'id', Test_registration.id,
                            'test_name', Test_registration.test_name,
                            'film_issued', TestBookingDetails.film_issued
                        )
                    ).filter(TestBookingDetails.id.isnot(None)),
                    func.cast('[]', db.JSON)
                ).label("test_booking_details")
            )
            .outerjoin(TestBookingDetails, TestBookingDetails.booking_id == TestBooking.id)
            .outerjoin(Test_registration, Test_registration.id == TestBookingDetails.test_id)
            .outerjoin(Referred, and_(Referred.id == TestBooking.referred_dr, Referred.is_doctor == True))
            .outerjoin(Branch, Branch.id == TestBooking.branch_id)
            .outerjoin(User, User.id == TestBooking.create_by)
            .group_by(
                TestBooking.id,
                Branch.branch_name,
                User.name,
                Referred.name
            )
        )
        
        if branch_id:
            query = query.filter(TestBooking.branch_id == branch_id)

        # Hide newly transferred-in cases until destination branch staff clicks "Add to Queue"
        query = query.filter(or_(TestBooking.is_queued == True, TestBooking.is_queued.is_(None)))

        # --- BOOKING TYPE FILTER ---
        include_refunded = True
        if booking_types:
            if isinstance(booking_types, str):
                type_list = [t.strip().lower() for t in booking_types.split(",") if t.strip()]
            else:
                type_list = [t.strip().lower() for t in booking_types if t]

            include_refunded = "refunded" in type_list
            type_conds = []
            if "transferred_out" in type_list:
                type_conds.append(TestBooking.is_transferred_out == True)
            if "transferred" in type_list or "transferred_in" in type_list:
                type_conds.append(TestBooking.is_transferred_in == True)
            if "appointment" in type_list:
                type_conds.append(and_(TestBooking.is_appointment == True, or_(TestBooking.is_transferred_in == False, TestBooking.is_transferred_in == None)))
            if "normal" in type_list:
                type_conds.append(and_(
                    or_(TestBooking.is_appointment == False, TestBooking.is_appointment == None),
                    or_(TestBooking.is_transferred_in == False, TestBooking.is_transferred_in == None),
                    or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out == None)
                ))
            if type_conds:
                query = query.filter(or_(*type_conds))
            else:
                query = query.filter(db.false())

        # --- APPLY UTC BOUNDS (include prior-day bookings/recalled transfers queued today) ---
        if start_utc and end_utc:
            query = query.filter(
                or_(
                    and_(
                        TestBooking.create_at >= start_utc,
                        TestBooking.create_at <= end_utc
                    ),
                    and_(
                        TestBooking.queued_at.isnot(None),
                        TestBooking.queued_at >= start_utc,
                        TestBooking.queued_at <= end_utc
                    )
                )
            )

        query = query.order_by(func.coalesce(TestBooking.queued_at, TestBooking.create_at).desc())
        rows = query.all()

        # Batch load branch names
        branch_map = {b.id: b.branch_name for b in Branch.query.all()}

        # Batch load referral shares for returned bookings + any linked bookings
        b_ids = [r.id for r in rows]
        linked_b_ids = []
        dest_b_ids = []
        for r in rows:
            to_id = getattr(r, "transferred_to_booking_id", None)
            from_id = getattr(r, "transferred_from_booking_id", None)
            if to_id:
                linked_b_ids.append(to_id)
                dest_b_ids.append(to_id)
            if from_id:
                linked_b_ids.append(from_id)

        all_target_ids = list(set(b_ids + linked_b_ids))
        shares_map = {}
        if all_target_ids:
            sh_rows = (
                db.session.query(
                    ReferralShare.id,
                    ReferralShare.booking_id,
                    ReferralShare.referred_id,
                    ReferralShare.share_amount,
                    ReferralShare.is_paid,
                    ReferralShare.paid_at,
                    ReferralShare.branch_id,
                    Referred.name.label("provider_name"),
                    Referred.is_doctor.label("provider_is_doctor"),
                    Branch.branch_name.label("branch_name")
                )
                .outerjoin(Referred, Referred.id == ReferralShare.referred_id)
                .outerjoin(Branch, Branch.id == ReferralShare.branch_id)
                .filter(ReferralShare.booking_id.in_(all_target_ids))
                .all()
            )
            for s in sh_rows:
                prov_name = s.provider_name or "Unknown Provider"
                shares_map[s.booking_id] = {
                    "id": s.id,
                    "referred_id": s.referred_id,
                    "provider_name": prov_name,
                    "referred_name": prov_name,
                    "is_doctor": bool(s.provider_is_doctor) if s.provider_is_doctor is not None else False,
                    "share_amount": float(s.share_amount or 0),
                    "is_paid": bool(s.is_paid),
                    "paid_at": to_local(s.paid_at, "%d-%m-%Y %I:%M:%S %p") if s.paid_at else None,
                    "branch_id": s.branch_id,
                    "branch_name": s.branch_name or branch_map.get(s.branch_id, f"Branch {s.branch_id}")
                }

        # Batch load Referred names & doctor flags for referred_non_dr and give_share_to
        ref_lookup_ids = set()
        for r in rows:
            if getattr(r, "referred_non_dr_id", None):
                ref_lookup_ids.add(r.referred_non_dr_id)
            if r.give_share_to:
                ref_lookup_ids.add(r.give_share_to)
        referred_map = {}
        if ref_lookup_ids:
            for rf in Referred.query.filter(Referred.id.in_(list(ref_lookup_ids))).all():
                referred_map[rf.id] = {"name": rf.name, "is_doctor": bool(rf.is_doctor)}

        # Batch load destination live status for transferred-out bookings
        dest_info_map = {}
        if dest_b_ids:
            dest_bookings = TestBooking.query.filter(TestBooking.id.in_(dest_b_ids)).all()
            dest_reports = (
                db.session.query(DoctorReportingdetails.booking_id, DoctorReportingdetails.status, User.name.label("dr_name"))
                .outerjoin(User, db.cast(User.id, db.String) == DoctorReportingdetails.doctor_id)
                .filter(DoctorReportingdetails.booking_id.in_([str(i) for i in dest_b_ids]), DoctorReportingdetails.is_active == True)
                .all()
            )
            rep_by_bid = {}
            for dr_bid, dr_st, dr_nm in dest_reports:
                try:
                    bid_i = int(dr_bid)
                    ent = rep_by_bid.setdefault(bid_i, {"names": [], "statuses": []})
                    if dr_nm and dr_nm not in ent["names"]:
                        ent["names"].append(dr_nm)
                    ent["statuses"].append(dr_st or "Pending")
                except Exception:
                    pass

            dest_film_rows = (
                db.session.query(TestBookingDetails.booking_id, TestBookingDetails.test_id, TestBookingDetails.film_issued)
                .filter(TestBookingDetails.booking_id.in_(dest_b_ids))
                .all()
            )
            dest_films_by_bid = {}
            for df_bid, df_tid, df_iss in dest_film_rows:
                dest_films_by_bid.setdefault(df_bid, {})[df_tid] = bool(df_iss)

            for dbk in dest_bookings:
                d_stat = "Pending"
                dest_doc_name = None
                dest_doc_status = None
                if dbk.id in rep_by_bid:
                    info_r = rep_by_bid[dbk.id]
                    dest_doc_name = ", ".join(info_r["names"]) if info_r["names"] else "Doctor"
                    all_rep = bool(info_r["statuses"]) and all(st == "Reported" for st in info_r["statuses"])
                    dest_doc_status = "Reported" if all_rep else "Pending"
                    if all_rep:
                        d_stat = f"Reported by Dr. {dest_doc_name}"
                    else:
                        d_stat = f"In Reporting (Dr. {dest_doc_name})"
                else:
                    d_stat = "Registered (Awaiting Assignment)"

                dest_info_map[dbk.id] = {
                    "status": d_stat,
                    "due_amount": float(dbk.due_amount or 0),
                    "paid_amount": float(dbk.paid_amount or 0),
                    "payment_type": dbk.payment_type or "Cash",
                    "is_queued": bool(True if getattr(dbk, "is_queued", True) is None else dbk.is_queued),
                    "film_status_map": dest_films_by_bid.get(dbk.id, {}),
                    "is_assigned_to_doctor": bool(dbk.id in rep_by_bid),
                    "sent_to_doctor": bool(dbk.id in rep_by_bid),
                    "assigned_doctor_name": dest_doc_name,
                    "doctor_report_status": dest_doc_status,
                    "tech_work_status": getattr(dbk, "tech_work_status", None) or "Preparing"
                }

        # Batch load origin booking held cash for transferred-in bookings (+ BookingTransferLog fallback for legacy rows)
        orig_b_ids = [
            getattr(r, "transferred_from_booking_id", None)
            for r in rows
            if getattr(r, "is_transferred_in", False) and getattr(r, "transferred_from_booking_id", None)
        ]
        orig_info_map = {}
        if orig_b_ids:
            for obk in TestBooking.query.filter(TestBooking.id.in_(list(set(orig_b_ids)))).all():
                orig_info_map[obk.id] = {
                    "transferred_cash_held": float(obk.transferred_cash_held or 0),
                    "paid_amount": float(obk.paid_amount or 0),
                    "payment_type": obk.payment_type or "Cash",
                    "branch_id": obk.branch_id
                }

        # Fallback: lookup BookingTransferLog by new_booking_id for legacy transferred-in bookings
        tr_in_ids = [r.id for r in rows if getattr(r, "is_transferred_in", False)]
        legacy_tr_log_map = {}
        if tr_in_ids:
            for tl in BookingTransferLog.query.filter(BookingTransferLog.new_booking_id.in_(tr_in_ids)).all():
                legacy_tr_log_map[tl.new_booking_id] = {
                    "old_booking_id": tl.old_booking_id,
                    "from_branch_id": tl.from_branch_id,
                    "from_branch_name": branch_map.get(tl.from_branch_id),
                    "transferred_cash_held": float(tl.transferred_cash_held or 0)
                }

        # Collect local active doctor assignments (with doctor name, reported/pending status, and report pointer)
        from app.models.doctor_reporting_details import DoctorReportData
        local_reports = (
            db.session.query(
                DoctorReportingdetails.booking_id,
                DoctorReportingdetails.status,
                DoctorReportingdetails.report_details_id,
                DoctorReportData.report_file_url,
                User.name.label("dr_name")
            )
            .outerjoin(DoctorReportData, DoctorReportData.id == DoctorReportingdetails.report_details_id)
            .outerjoin(User, db.cast(User.id, db.String) == DoctorReportingdetails.doctor_id)
            .filter(DoctorReportingdetails.booking_id.in_([str(r.id) for r in rows]), DoctorReportingdetails.is_active == True)
            .order_by(DoctorReportingdetails.id.asc())
            .all()
        )
        assigned_bids = set()
        local_doc_acc = {}
        for lr_bid, lr_st, lr_rep_id, lr_file_url, lr_nm in local_reports:
            try:
                bid_i = int(lr_bid)
                assigned_bids.add(bid_i)
                ent = local_doc_acc.setdefault(bid_i, {"names": [], "statuses": [], "report_details_id": None, "report_file_url": None})
                if lr_nm and lr_nm not in ent["names"]:
                    ent["names"].append(lr_nm)
                ent["statuses"].append(lr_st or "Pending")
                if lr_rep_id:
                    ent["report_details_id"] = lr_rep_id
                    ent["report_file_url"] = lr_file_url
            except Exception:
                pass
        doctor_assign_map = {}
        for bid_i, info_d in local_doc_acc.items():
            all_rep = bool(info_d["statuses"]) and all(st == "Reported" for st in info_d["statuses"])
            doctor_assign_map[bid_i] = {
                "doctor_name": ", ".join(info_d["names"]) if info_d["names"] else "Doctor",
                "status": "Reported" if all_rep else "Pending",
                "report_details_id": info_d["report_details_id"],
                "report_file_url": info_d["report_file_url"],
            }

        # Batch load latest DueClearance transaction across all bookings & linked transferred bookings
        due_clear_map = {}
        if all_target_ids:
            dc_rows = (
                db.session.query(
                    PaymentTransaction.id,
                    PaymentTransaction.booking_id,
                    PaymentTransaction.payment_date,
                    PaymentTransaction.branch_id,
                    User.name.label("cleared_by_name"),
                    Branch.branch_name.label("cleared_branch_name")
                )
                .outerjoin(User, User.id == PaymentTransaction.created_by)
                .outerjoin(Branch, Branch.id == PaymentTransaction.branch_id)
                .filter(
                    PaymentTransaction.booking_id.in_(list(all_target_ids)),
                    PaymentTransaction.transaction_type == "DueClearance"
                )
                .order_by(PaymentTransaction.payment_date.desc())
                .all()
            )
            for dc in dc_rows:
                if dc.booking_id not in due_clear_map:
                    due_clear_map[dc.booking_id] = {
                        "txn_id": dc.id,
                        "cleared_at": to_local(dc.payment_date, "%d/%m/%Y") if dc.payment_date else None,
                        "cleared_datetime": to_local(dc.payment_date, "%d/%m/%Y %I:%M:%S %p") if dc.payment_date else None,
                        "cleared_by": dc.cleared_by_name or "Staff",
                        "cleared_branch": dc.cleared_branch_name or branch_map.get(dc.branch_id, "")
                    }

        # Batch load pending remote refund approval requests
        pending_refund_map = {}
        try:
            if all_target_ids:
                from app.models.test_booking import RefundApprovalRequest
                pr_rows = RefundApprovalRequest.query.filter(
                    RefundApprovalRequest.status == "Pending",
                    or_(
                        RefundApprovalRequest.booking_id.in_(list(all_target_ids)),
                        RefundApprovalRequest.linked_booking_id.in_(list(all_target_ids))
                    )
                ).all()
                for pr in pr_rows:
                    pending_refund_map[pr.booking_id] = pr.id
                    if pr.linked_booking_id:
                        pending_refund_map[pr.linked_booking_id] = pr.id
        except Exception as _pr_err:
            print("Pending refund lookup skipped:", _pr_err)

        # Batch load exact IN payment methods & cash/online sums for all bookings + linked transfer bookings
        payment_methods_map = {}
        payment_amounts_map = {}
        try:
            if all_target_ids:
                pm_rows = (
                    db.session.query(PaymentTransaction.booking_id, PaymentTransaction.payment_type, PaymentTransaction.amount)
                    .filter(
                        PaymentTransaction.booking_id.in_(list(all_target_ids)),
                        PaymentTransaction.direction == "IN",
                    )
                    .order_by(PaymentTransaction.payment_date.asc(), PaymentTransaction.id.asc())
                    .all()
                )
                for pm_bid, pm_type, pm_amt in pm_rows:
                    pt = str(pm_type or "").strip()
                    amt_f = float(pm_amt or 0.0)
                    bkt = payment_amounts_map.setdefault(pm_bid, {"cash": 0.0, "online": 0.0})
                    if "cash" in (pt or "Cash").lower():
                        bkt["cash"] += amt_f
                    else:
                        bkt["online"] += amt_f
                    if pt:
                        arr = payment_methods_map.setdefault(pm_bid, [])
                        if pt not in arr:
                            arr.append(pt)
        except Exception as _pm_err:
            print("Payment methods batch lookup skipped:", _pm_err)

        # Batch-load recalled transfer info for bookings that were transferred out and recalled back
        recalled_map = {}
        try:
            if b_ids:
                import re
                rec_logs = (
                    BookingTransferLog.query
                    .filter(
                        BookingTransferLog.old_booking_id.in_(b_ids),
                        BookingTransferLog.reason.ilike("%[RECALLED TO ORIGIN%")
                    )
                    .order_by(BookingTransferLog.id.desc())
                    .all()
                )
                for rl in rec_logs:
                    if rl.old_booking_id not in recalled_map:
                        raw_r = rl.reason or ""
                        m_rec = re.search(
                            r"\[RECALLED TO ORIGIN on ([^\]]+?) by ([^\]:]+?)(?::\s*([^\]]*))?\]",
                            raw_r,
                            re.IGNORECASE,
                        )
                        recalled_map[rl.old_booking_id] = {
                            "from_branch_name": branch_map.get(rl.to_branch_id) or f"Branch {rl.to_branch_id}",
                            "recalled_at": m_rec.group(1).strip() if m_rec else None,
                            "recalled_by": m_rec.group(2).strip() if m_rec else None,
                            "recall_reason": (m_rec.group(3) or "").strip() if m_rec else None,
                            "reason": raw_r,
                        }
        except Exception as _rec_err:
            print("Recalled transfer lookup skipped:", _rec_err)

        extra_data = {
            "branch_names": branch_map,
            "shares": shares_map,
            "referred_map": referred_map,
            "destination_info": dest_info_map,
            "origin_info": orig_info_map,
            "legacy_tr_log": legacy_tr_log_map,
            "assigned_booking_ids": assigned_bids,
            "doctor_assign_map": doctor_assign_map,
            "due_clear_map": due_clear_map,
            "pending_refund_map": pending_refund_map,
            "payment_methods_map": payment_methods_map,
            "payment_amounts_map": payment_amounts_map,
            "recalled_map": recalled_map,
            "window_start_utc": start_utc,
        }

        combined_rows = [_format_test_booking(r, extra_data) for r in rows]

        # --- MERGE REFUNDED ENTRIES (including cross-branch visibility on BOTH branches for transferred cases) ---
        if include_refunded:
            from app.models.test_booking import BookingRefundLog
            InitU = aliased(User)
            AppU = aliased(User)

            # Fallback map from BookingTransferLog so even historical refunded transfers show on BOTH branches
            legacy_tr_by_bk = {}
            legacy_branch_bk_ids = set()
            if branch_id:
                for tl in BookingTransferLog.query.filter(
                    or_(BookingTransferLog.from_branch_id == int(branch_id), BookingTransferLog.to_branch_id == int(branch_id))
                ).all():
                    if tl.old_booking_id:
                        legacy_tr_by_bk[tl.old_booking_id] = tl
                        legacy_branch_bk_ids.add(tl.old_booking_id)
                    if tl.new_booking_id:
                        legacy_tr_by_bk[tl.new_booking_id] = tl
                        legacy_branch_bk_ids.add(tl.new_booking_id)

            ref_q = (
                db.session.query(
                    BookingRefundLog,
                    InitU.name.label("initiated_by_name"),
                    AppU.name.label("approved_by_name")
                )
                .outerjoin(InitU, InitU.id == BookingRefundLog.initiated_by_user_id)
                .outerjoin(AppU, AppU.id == BookingRefundLog.approved_by_user_id)
            )
            if branch_id:
                b_int = int(branch_id)
                br_conds = [
                    BookingRefundLog.branch_id == b_int,
                    BookingRefundLog.linked_branch_id == b_int
                ]
                if legacy_branch_bk_ids:
                    br_conds.append(BookingRefundLog.booking_id.in_(list(legacy_branch_bk_ids)))
                ref_q = ref_q.filter(or_(*br_conds))

            if start_utc and end_utc:
                ref_q = ref_q.filter(
                    or_(
                        and_(BookingRefundLog.created_at >= start_utc, BookingRefundLog.created_at <= end_utc),
                        and_(
                            BookingRefundLog.booking_created_at.isnot(None),
                            BookingRefundLog.booking_created_at >= start_utc,
                            BookingRefundLog.booking_created_at <= end_utc
                        )
                    )
                )

            ref_rows = ref_q.order_by(BookingRefundLog.created_at.desc()).all()
            for rlog, init_nm, app_nm in ref_rows:
                ltl = legacy_tr_by_bk.get(rlog.booking_id)
                is_tr = bool(rlog.is_transferred or ltl)
                orig_br_id = rlog.origin_branch_id or (ltl.from_branch_id if ltl else None)
                dest_br_id = rlog.dest_branch_id or (ltl.to_branch_id if ltl else None)
                orig_bk_id = rlog.origin_booking_id or (ltl.old_booking_id if ltl else None)
                dest_bk_id = rlog.dest_booking_id or (ltl.new_booking_id if ltl else None)

                is_tr_out_view = False
                is_tr_in_view = False
                display_bid = rlog.booking_id
                if is_tr and branch_id:
                    b_int = int(branch_id)
                    if orig_br_id and b_int == int(orig_br_id):
                        is_tr_out_view = True
                        display_bid = orig_bk_id or rlog.booking_id
                    elif dest_br_id and b_int == int(dest_br_id):
                        is_tr_in_view = True
                        display_bid = dest_bk_id or rlog.booking_id

                anchor_dt = rlog.booking_created_at or rlog.created_at
                ref_amt = round(float(rlog.refund_amount or 0), 2)
                orig_total = round(float(rlog.total_amount), 2) if rlog.total_amount is not None else ref_amt
                orig_disc = round(float(rlog.discount_amount or 0), 2)
                refund_br_name = branch_map.get(rlog.branch_id, f"Branch #{rlog.branch_id}")
                raw_reason = rlog.reason or "-"
                appr_src = rlog.approval_source or ("Remote Approval" if "[Approved Remotely" in raw_reason else "On-site PIN")

                combined_rows.append({
                    "booking_id": display_bid,
                    "is_refunded": True,
                    "patient_name": rlog.patient_name or "Patient",
                    "mr_no": rlog.mr_no,
                    "date": to_local(anchor_dt, "%d-%m-%Y") if anchor_dt else None,
                    "date_formatted": to_local(anchor_dt, "%d-%m-%Y") if anchor_dt else None,
                    "time_formatted": to_local(anchor_dt, "%I:%M:%S %p") if anchor_dt else None,
                    "datetime_formatted": to_local(anchor_dt, "%d-%m-%Y %I:%M:%S %p") if anchor_dt else None,
                    "raw_create_at": anchor_dt.isoformat() if anchor_dt else (rlog.created_at.isoformat() if rlog.created_at else ""),
                    "age": None,
                    "age_unit": "Years",
                    "gender": None,
                    "contact_no": rlog.contact_no,
                    "referred_dr_id": None,
                    "referred_dr": rlog.referred_dr_name or "—",
                    "referred_non_dr_id": None,
                    "referred_non_dr": None,
                    "give_share_to": None,
                    "give_share_to_name": None,
                    "give_share_to_is_doctor": None,
                    "sent_to_doctor": False,
                    "is_assigned_to_doctor": False,
                    "assigned_doctor_name": None,
                    "doctor_report_status": None,
                    "destination_is_assigned": False,
                    "test_booking_details": [],
                    "has_no_tests": False,
                    "technician_comments": None,
                    "total_amount": orig_total,
                    "total_films": 0,
                    "discount": orig_disc,
                    "discount_type": "Amount" if orig_disc > 0 else "None",
                    "discount_value": orig_disc,
                    "net_amount": max(0.0, orig_total - orig_disc),
                    "received": ref_amt,
                    "paid_amount": ref_amt,
                    "balance": 0.0,
                    "due_amount": 0.0,
                    "branch": branch_map.get(int(branch_id), refund_br_name) if branch_id else refund_br_name,
                    "is_transferred_in": is_tr_in_view,
                    "is_transferred_out": is_tr_out_view,
                    "is_appointment": False,
                    "transfer_in_log": None,
                    "transferred_to_branch_id": dest_br_id if is_tr_out_view else None,
                    "transferred_to_booking_id": dest_bk_id if is_tr_out_view else None,
                    "to_branch_name": branch_map.get(dest_br_id) if is_tr_out_view and dest_br_id else None,
                    "transferred_from_branch_id": orig_br_id if is_tr_in_view else None,
                    "transferred_from_booking_id": orig_bk_id if is_tr_in_view else None,
                    "from_branch_name": branch_map.get(orig_br_id) if is_tr_in_view and orig_br_id else None,
                    "transferred_cash_held": 0.0,
                    "origin_cash_held": 0.0,
                    "dest_cash_collected": 0.0,
                    "total_paid_combined": ref_amt,
                    "transfer_reason": None,
                    "destination_status": "Refunded" if is_tr_out_view else None,
                    "destination_due": 0.0,
                    "due_cleared_at": None,
                    "due_cleared_by": None,
                    "due_cleared_branch": None,
                    "last_due_txn_id": None,
                    "referral_share": None,
                    "linked_referral_share": None,
                    "pending_refund_request_id": None,
                    "created_by": rlog.booking_created_by_name or init_nm or "Staff",
                    "created_at": anchor_dt.isoformat() if anchor_dt else None,
                    "updated_at": rlog.created_at.isoformat() if rlog.created_at else None,
                    "refund_info": {
                        "refund_log_id": rlog.id,
                        "refund_amount": ref_amt,
                        "refunded_at": to_local(rlog.created_at, "%d-%m-%Y %I:%M:%S %p") if rlog.created_at else "-",
                        "refunded_date": to_local(rlog.created_at, "%d-%m-%Y") if rlog.created_at else "-",
                        "refunded_time": to_local(rlog.created_at, "%I:%M:%S %p") if rlog.created_at else "-",
                        "refunded_by": init_nm or "Staff",
                        "approved_by": "Pending Admin Review" if appr_src == "Pending Admin Review" else (f"{app_nm or 'Admin'} (Flagged)" if appr_src == "Admin Flagged" else (app_nm or "Admin")),
                        "refund_branch_id": rlog.branch_id,
                        "refund_branch_name": refund_br_name,
                        "reason": raw_reason,
                        "approval_source": appr_src,
                        "tests_summary": rlog.tests_summary or "All Booking Tests",
                        "is_other_branch_refund": bool(branch_id and int(branch_id) != int(rlog.branch_id)),
                        "is_transferred": is_tr,
                        "origin_branch_name": branch_map.get(orig_br_id) if orig_br_id else None,
                        "dest_branch_name": branch_map.get(dest_br_id) if dest_br_id else None
                    }
                })

            combined_rows.sort(key=lambda x: x.get("effective_sort_ts") or x.get("raw_create_at") or "", reverse=True)

        return combined_rows, 200

    except SQLAlchemyError as e:
        return {"error": str(e.__dict__.get("orig", e))}, 500    
def add_booking_comment(booking_id: int, data):
    try:
        comment_text = data.get("comment", "").strip()
        if not comment_text:
            return {"error": "Comment is required"}, 400

        booking = TestBooking.query.get_or_404(booking_id)

        # load existing comments or init
        if booking.technician_comments:
            comments = json.loads(booking.technician_comments)
        else:
            comments = {"comments": []}

        new_comment = {
            "user_id": session.get("user_id"),
            "user_name": session.get("user_name"),
            "role": session.get("user_role"),
            "comment": comment_text,
            "datetime": to_local(datetime.now(timezone.utc), "%Y-%m-%d %H:%M:%S"),
        }

        comments["comments"].append(new_comment)

        # save back as string
        booking.technician_comments = json.dumps(comments)

        db.session.add(booking)
        db.session.commit() 
        db.session.refresh(booking)

        print("Saved:", booking.technician_comments)

        return {"message": "Comment added successfully", "data": new_comment}, 201

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500

    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def get_test_details_booking(booking_id):
    try:
        results = (
            db.session.query(
                TestBookingDetails.test_id,
            Test_registration.test_name,
                # IF no_of_films is Null, DB returns 0 automatically
                func.coalesce(TestBookingDetails.no_of_films, 0).label('films_used')
            )
            .join(Test_registration, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id == booking_id)
            .all()
        )

        data = []
        total_booking_films = 0

        for row in results:
            # No need for "if/else" check here anymore
            films_used = row.films_used 
            
            data.append({
                "test_id": row.test_id,
                "test_name": row.test_name,
                "films_used": films_used
            })
            
            total_booking_films += films_used

        return {
            "details": data, 
            "grand_total_films": total_booking_films
        }, 200

    except Exception as e:
        print(f"Error: {str(e)}")
        return {"details": [], "grand_total_films": 0}, 500

def update_test_film_status(booking_id, test_id, film_issued, user_id=None, branch_id=None):
    try:
        from app.models.test_booking import FilmIssueLog

        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        if getattr(booking, "is_transferred_out", False):
            return {"error": "Film issuance for transferred-out bookings is managed at the destination branch."}, 403

        test_detail = TestBookingDetails.query.filter_by(
            booking_id=booking_id,
            test_id=test_id
        ).first()

        if not test_detail:
            return {"error": "Test record not found for this booking"}, 404

        new_state = bool(film_issued)
        test_detail.film_issued = new_state

        # Sync film status with linked transferred booking (both directions)
        linked_booking_id = None
        if getattr(booking, "is_transferred_out", False) and getattr(booking, "transferred_to_booking_id", None):
            linked_booking_id = booking.transferred_to_booking_id
        elif getattr(booking, "is_transferred_in", False) and getattr(booking, "transferred_from_booking_id", None):
            linked_booking_id = booking.transferred_from_booking_id

        if linked_booking_id:
            linked_detail = TestBookingDetails.query.filter_by(
                booking_id=linked_booking_id,
                test_id=test_id
            ).first()
            if linked_detail:
                linked_detail.film_issued = new_state

        # Resolve test name for audit log
        test_reg = Test_registration.query.get(test_id)
        test_name = test_reg.test_name if test_reg else f"Test #{test_id}"

        # Write audit log entry
        log_entry = FilmIssueLog(
            booking_id=booking_id,
            test_id=test_id,
            test_name=test_name,
            action="Issued" if new_state else "Unticked",
            user_id=user_id,
            branch_id=branch_id or booking.branch_id,
            created_at=datetime.now(timezone.utc)
        )
        db.session.add(log_entry)
        db.session.commit()

        return {
            "message": "Film status updated successfully",
            "status": new_state,
            "synced_linked_booking_id": linked_booking_id
        }, 200

    except Exception as e:
        db.session.rollback()
        print(f"Error updating film status: {str(e)}")
        return {"error": "Internal Server Error"}, 500


def get_film_issue_history(booking_id):
    try:
        from app.models.test_booking import FilmIssueLog
        from app.models.branch import Branch
        from app.models.user import User

        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        booking_ids = [booking.id]
        if getattr(booking, "transferred_to_booking_id", None):
            booking_ids.append(booking.transferred_to_booking_id)
        if getattr(booking, "transferred_from_booking_id", None):
            booking_ids.append(booking.transferred_from_booking_id)

        rows = (
            db.session.query(
                FilmIssueLog,
                User.name.label("user_name"),
                Branch.branch_name.label("branch_name")
            )
            .outerjoin(User, User.id == FilmIssueLog.user_id)
            .outerjoin(Branch, Branch.id == FilmIssueLog.branch_id)
            .filter(FilmIssueLog.booking_id.in_(booking_ids))
            .order_by(FilmIssueLog.created_at.desc())
            .all()
        )

        history = []
        for log, user_name, branch_name in rows:
            history.append({
                "id": log.id,
                "booking_id": log.booking_id,
                "test_id": log.test_id,
                "test_name": log.test_name or f"Test #{log.test_id}",
                "action": log.action,
                "user_name": user_name or "System / Staff",
                "branch_name": branch_name or f"Branch #{log.branch_id or '-'}",
                "date": to_local(log.created_at, "%d-%m-%Y") if log.created_at else "-",
                "time": to_local(log.created_at, "%I:%M:%S %p") if log.created_at else "-",
                "datetime": to_local(log.created_at, "%d-%m-%Y %I:%M:%S %p") if log.created_at else "-"
            })

        return {
            "booking_id": booking.id,
            "mr_no": booking.mr_no,
            "patient_name": booking.patient_name,
            "linked_booking_ids": booking_ids,
            "history": history
        }, 200

    except Exception as e:
        print(f"Error fetching film issue history: {str(e)}")
        return {"error": str(e)}, 500



def get_all_film_activity_log(branch_id=None, from_date=None, to_date=None):
    """
    Returns ALL film issue/untick events across all cases for the selected date range & branch
    (including linked transferred cases), enriched with live radiologist reporting/assignment status.
    """
    try:
        from app.models.test_booking import FilmIssueLog
        from app.models.branch import Branch
        from app.models.user import User
        from app.models.doctor_reporting_details import DoctorReportingdetails

        branch_map = {br.id: br.branch_name for br in Branch.query.all()}

        query = (
            db.session.query(
                FilmIssueLog,
                User.name.label("user_name"),
                Branch.branch_name.label("action_branch_name")
            )
            .outerjoin(User, User.id == FilmIssueLog.user_id)
            .outerjoin(Branch, Branch.id == FilmIssueLog.branch_id)
        )

        if from_date and to_date:
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id)
            query = query.filter(FilmIssueLog.created_at >= start_utc, FilmIssueLog.created_at <= end_utc)

        raw_logs = query.order_by(FilmIssueLog.created_at.desc()).limit(500).all()

        # Batch fetch bookings referenced by logs
        b_ids = set(log.booking_id for log, _, _ in raw_logs)
        bookings_map = {}
        all_related_ids = set(b_ids)
        if b_ids:
            for bk in TestBooking.query.filter(TestBooking.id.in_(list(b_ids))).all():
                bookings_map[bk.id] = bk
                if getattr(bk, "transferred_to_booking_id", None):
                    all_related_ids.add(bk.transferred_to_booking_id)
                if getattr(bk, "transferred_from_booking_id", None):
                    all_related_ids.add(bk.transferred_from_booking_id)

        # Batch fetch active doctor reporting details for all related bookings
        rep_map = {}
        if all_related_ids:
            rep_rows = (
                db.session.query(
                    DoctorReportingdetails.booking_id,
                    DoctorReportingdetails.status,
                    User.name.label("dr_name")
                )
                .outerjoin(User, db.cast(User.id, db.String) == DoctorReportingdetails.doctor_id)
                .filter(
                    DoctorReportingdetails.booking_id.in_([str(i) for i in all_related_ids]),
                    DoctorReportingdetails.is_active == True
                )
                .all()
            )
            for dr_bid, dr_st, dr_nm in rep_rows:
                try:
                    bid_int = int(dr_bid)
                    # Prefer Reported over Pending if multiple tests exist
                    prev = rep_map.get(bid_int)
                    if not prev or dr_st == "Reported":
                        rep_map[bid_int] = (dr_st, dr_nm or "Radiologist")
                except Exception:
                    pass

        _user_name_map_tr = {u.id: u.name for u in User.query.all()} if any(r.is_transferred_in for r in rows) else {}
        results = []
        for log, user_name, action_branch_name in raw_logs:
            bk = bookings_map.get(log.booking_id)

            # Filter to current branch (or linked transferred cases of current branch) if branch_id provided
            if branch_id and bk:
                b_int = int(branch_id)
                belongs = (
                    bk.branch_id == b_int
                    or getattr(bk, "transferred_to_branch_id", None) == b_int
                    or getattr(bk, "transferred_from_branch_id", None) == b_int
                    or log.branch_id == b_int
                )
                if not belongs:
                    continue

            # Resolve live reporting status across booking & its linked transferred booking
            rep_info = rep_map.get(log.booking_id)
            if not rep_info and bk:
                if getattr(bk, "transferred_to_booking_id", None):
                    rep_info = rep_map.get(bk.transferred_to_booking_id)
                elif getattr(bk, "transferred_from_booking_id", None):
                    rep_info = rep_map.get(bk.transferred_from_booking_id)

            if rep_info:
                r_st, r_dr = rep_info
                if r_st == "Reported":
                    reporting_status = f"Reported by Dr. {r_dr}"
                    reporting_badge = "success"
                else:
                    reporting_status = f"Assigned to Dr. {r_dr} ({r_st})"
                    reporting_badge = "info"
            else:
                reporting_status = "Not Assigned"
                reporting_badge = "secondary"

            transfer_label = "Local"
            if bk:
                if getattr(bk, "is_transferred_out", False):
                    transfer_label = f"Transferred Out to {branch_map.get(bk.transferred_to_branch_id, 'Dest Branch')}"
                elif getattr(bk, "is_transferred_in", False):
                    transfer_label = f"Transferred In from {branch_map.get(bk.transferred_from_branch_id, 'Origin Branch')}"

            results.append({
                "id": log.id,
                "booking_id": log.booking_id,
                "mr_no": bk.mr_no if bk else "—",
                "patient_name": bk.patient_name if bk else f"Booking #{log.booking_id}",
                "test_id": log.test_id,
                "test_name": log.test_name or f"Test #{log.test_id}",
                "action": log.action,
                "user_name": user_name or "Staff",
                "branch_name": action_branch_name or branch_map.get(log.branch_id, "—"),
                "transfer_label": transfer_label,
                "reporting_status": reporting_status,
                "reporting_badge": reporting_badge,
                "date": to_local(log.created_at, "%d-%m-%Y") if log.created_at else "-",
                "time": to_local(log.created_at, "%I:%M:%S %p") if log.created_at else "-",
                "datetime": to_local(log.created_at, "%d-%m-%Y %I:%M:%S %p") if log.created_at else "-"
            })

        return {"logs": results, "count": len(results)}, 200

    except Exception as e:
        print(f"Error in get_all_film_activity_log: {str(e)}")
        return {"error": str(e)}, 500


def get_due_clearance_log(branch_id=None, from_date=None, to_date=None):
    """
    Returns audit log of all DueClearance PaymentTransactions (who cleared which patient's due,
    how much, at which branch, when, and remaining due + receipt link).
    """
    try:
        from app.models.branch import Branch
        from app.models.user import User

        branch_map = {br.id: br.branch_name for br in Branch.query.all()}

        query = (
            db.session.query(
                PaymentTransaction,
                TestBooking,
                User.name.label("cleared_by_name"),
                Branch.branch_name.label("cleared_branch_name")
            )
            .outerjoin(TestBooking, TestBooking.id == PaymentTransaction.booking_id)
            .outerjoin(User, User.id == PaymentTransaction.created_by)
            .outerjoin(Branch, Branch.id == PaymentTransaction.branch_id)
            .filter(PaymentTransaction.transaction_type == "DueClearance")
        )

        if from_date and to_date:
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id)
            query = query.filter(PaymentTransaction.payment_date >= start_utc, PaymentTransaction.payment_date <= end_utc)

        if branch_id:
            b_int = int(branch_id)
            query = query.filter(
                or_(
                    PaymentTransaction.branch_id == b_int,
                    TestBooking.branch_id == b_int,
                    TestBooking.transferred_to_branch_id == b_int,
                    TestBooking.transferred_from_branch_id == b_int
                )
            )

        rows = query.order_by(PaymentTransaction.payment_date.desc()).limit(300).all()

        # Batch fetch linked dest bookings to compute live remaining due accurately
        dest_ids = [bk.transferred_to_booking_id for _, bk, _, _ in rows if bk and getattr(bk, "is_transferred_out", False) and getattr(bk, "transferred_to_booking_id", None)]
        dest_map = {}
        if dest_ids:
            for dbk in TestBooking.query.filter(TestBooking.id.in_(dest_ids)).all():
                dest_map[dbk.id] = dbk

        logs = []
        total_cleared = 0.0
        for txn, bk, cleared_by_name, cleared_branch_name in rows:
            amt = float(txn.amount or 0)
            total_cleared += amt

            rem_due = 0.0
            booking_branch = "—"
            transfer_note = ""
            if bk:
                if getattr(bk, "is_transferred_out", False) and getattr(bk, "transferred_to_booking_id", None) in dest_map:
                    rem_due = float(dest_map[bk.transferred_to_booking_id].due_amount or 0)
                    booking_branch = branch_map.get(bk.branch_id, "—")
                    transfer_note = f"Transferred Out to {branch_map.get(bk.transferred_to_branch_id, 'Dest')}"
                elif getattr(bk, "is_transferred_in", False):
                    rem_due = float(bk.due_amount or 0)
                    booking_branch = branch_map.get(bk.transferred_from_branch_id or bk.branch_id, "—")
                    transfer_note = f"Transferred In from {booking_branch}"
                else:
                    rem_due = float(bk.due_amount or 0)
                    booking_branch = branch_map.get(bk.branch_id, "—")

            logs.append({
                "transaction_id": txn.id,
                "booking_id": txn.booking_id,
                "display_booking_id": bk.display_id if bk else txn.booking_id,
                "mr_no": bk.mr_no if bk else "—",
                "patient_name": bk.patient_name if bk else "Deleted / Refunded Booking",
                "contact_no": bk.contact_no if bk else "—",
                "amount_cleared": amt,
                "payment_type": txn.payment_type or "Cash",
                "cleared_by": cleared_by_name or "Staff",
                "cleared_at_branch": cleared_branch_name or branch_map.get(txn.branch_id, "—"),
                "booking_branch": booking_branch,
                "transfer_note": transfer_note,
                "remaining_due": rem_due,
                "date_short": to_local(txn.payment_date, "%d/%m/%Y") if txn.payment_date else "—",
                "datetime": to_local(txn.payment_date, "%d-%m-%Y %I:%M:%S %p") if txn.payment_date else "—"
            })

        return {
            "logs": logs,
            "total_cleared": total_cleared,
            "count": len(logs)
        }, 200

    except Exception as e:
        print(f"Error in get_due_clearance_log: {str(e)}")
        return {"error": str(e)}, 500


def get_referral_shares_service(filters):
    try:
        print("Filters received:", filters)
        from app.models.expenses import Expenses
        from sqlalchemy.orm import aliased

        IssuerU = aliased(User)
        CreatorU = aliased(User)

        query = db.session.query(
            ReferralShare,
            TestBooking,
            Referred.name.label("doctor_name"),
            IssuerU.name.label("expense_issuer_name"),
            CreatorU.name.label("share_creator_name")
        ).join(
            TestBooking, ReferralShare.booking_id == TestBooking.id
        ).join(
            Referred, ReferralShare.referred_id == Referred.id
        ).outerjoin(
            Expenses, Expenses.id == ReferralShare.expense_id
        ).outerjoin(
            IssuerU, IssuerU.id == Expenses.created_by
        ).outerjoin(
            CreatorU, CreatorU.id == ReferralShare.created_by
        )

        # 2. Apply ID Filters
        if filters.get('branch_id'):
            query = query.filter(TestBooking.branch_id == int(filters['branch_id']))
        
        if filters.get('referred_id'):
            query = query.filter(ReferralShare.referred_id == int(filters['referred_id']))

        # 3. Apply Date Filters (Handling Time Boundaries)
        if filters.get('from_date'):
            query = query.filter(TestBooking.create_at >= filters['from_date'])
        
        if filters.get('to_date'):
            # Convert string to datetime and set to end-of-day (23:59:59)
            try:
                to_date_obj = datetime.strptime(str(filters['to_date']), '%Y-%m-%d')
                end_of_day = to_date_obj.replace(hour=23, minute=59, second=59)
                query = query.filter(TestBooking.create_at <= end_of_day)
            except ValueError:
                query = query.filter(TestBooking.create_at <= filters['to_date'])
                
        if filters.get('is_paid') is not None:
            query = query.filter(ReferralShare.is_paid == filters['is_paid'])

        # 4. Execute Query
        results = query.order_by(TestBooking.create_at.desc()).all()
        data = []

        # 5. Process Results
        for share, booking, doc_name, exp_issuer_nm, sh_creator_nm in results:
            # Fetch Test Names for this booking
            test_names = []
            try:
                test_details = db.session.query(Test_registration.test_name).join(
                    TestBookingDetails, Test_registration.id == TestBookingDetails.test_id
                ).filter(
                    TestBookingDetails.booking_id == booking.id
                ).all()
                test_names = [t[0] for t in test_details]
            except Exception:
                test_names = []

            data.append({
                "share_id": share.id,
                "booking_id": booking.id,
                "patient_name": booking.patient_name,
                "doctor_name": doc_name,
                "test_list": test_names,
                "booking_date": to_local(booking.create_at, "%Y-%m-%d"),
                "created_by": booking.create_by,
                "booking_amount": float(booking.net_receivable) if booking.net_receivable else 0.0,
                # --- NEW: Send Due Amount ---
                "booking_due": float(booking.due_amount) if booking.due_amount else 0.0,
                "share_amount": float(share.share_amount),
                "is_paid": share.is_paid,
                "issued_by": (exp_issuer_nm or sh_creator_nm or "Staff") if share.is_paid else None,
                "paid_at": to_local(share.paid_at, "%d-%m-%Y %I:%M:%S %p") if share.paid_at else None
            })
        
        return data, 200

    except Exception as e:
        return {"error": str(e)}, 500


def toggle_share_payment_service(share_id, user_id, branch_id, custom_description=None):
    try:
        share = ReferralShare.query.get(share_id)
        if not share:   
            return {"error": "Record not found"}, 404

        from app.models.expense_head import Expense_head
        COMMISSION_HEAD_ID = _get_or_create_referral_share_expense_head_id(branch_id)

        if not share.is_paid:
            # --- VALIDATION: Check Booking Due (including linked destination due if transferred out) ---
            booking = TestBooking.query.get(share.booking_id)
            eff_due = Decimal(str(booking.due_amount or 0)) if booking else Decimal("0.00")
            if booking and getattr(booking, "is_transferred_out", False) and getattr(booking, "transferred_to_booking_id", None):
                dest_bk = TestBooking.query.get(booking.transferred_to_booking_id)
                if dest_bk:
                    eff_due = Decimal(str(dest_bk.due_amount or 0))
            if booking and eff_due > 0:
                return {"error": f"Cannot pay commission. Booking #{booking.id} has pending dues of {eff_due}. Please clear dues first."}, 400

            # --- MARK AS PAID ---
            if share.share_amount <= 0:
                return {"error": "Cannot pay a share with 0 amount"}, 400

            # Create Description
            base_desc = f"Ref Share for Booking #{share.booking_id}"
            if custom_description:
                final_desc = f"{base_desc} - {custom_description}"
            else:
                final_desc = base_desc

            # 1. Create Expense with the Description
            new_expense = Expenses(
                branch_id=branch_id,
                expense_head_id=COMMISSION_HEAD_ID,
                amount=share.share_amount,
                description=final_desc,  
                payment_method="Cash", 
                created_by=user_id
            )
            db.session.add(new_expense)
            db.session.flush()

            # 2. Add Payment Transaction (OUT)
            trans = PaymentTransaction(
                branch_id=branch_id,
                expense_id=new_expense.id,
                amount=share.share_amount,
                direction="OUT",
                transaction_type="Expense",
                created_by=user_id
            )
            db.session.add(trans)

            # 3. Update Share Status
            share.is_paid = True
            share.paid_at = datetime.now(timezone.utc)
            share.expense_id = new_expense.id
            
            msg = "Marked as Paid"
        else:
            # --- REVERSE PAYMENT (Unpaid) ---
            if share.expense_id:
                # 1. Soft Delete Expense
                expense = Expenses.query.get(share.expense_id)
                if expense:
                    expense.is_deleted = True
                
                # 2. Remove Transaction (Hard delete to correct cash flow balance immediately)
                PaymentTransaction.query.filter_by(expense_id=share.expense_id).delete()

            share.is_paid = False
            share.paid_at = None
            share.expense_id = None
            msg = "Payment Reversed"

        db.session.commit()

        if share.is_paid:
            from app.models.referred import Referred
            booking_obj = TestBooking.query.get(share.booking_id)
            provider_obj = db.session.get(Referred, share.referred_id) if share.referred_id else None
            _notify_admins_referral_share_issued(
                booking=booking_obj,
                share=share,
                provider=provider_obj,
                branch_id=branch_id,
                user_id=user_id,
                description=custom_description,
            )

        return {"message": msg, "new_status": share.is_paid}, 200

    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500

# ==========================================
# 4. Update Share Amount Logic
# ==========================================
def update_share_amount_service(share_id, new_amount, user_id):
    try:
        share = ReferralShare.query.get(share_id)
        if not share:
            return {"error": "Record not found"}, 404
        
        if share.is_paid:
            return {"error": "Cannot update amount. Revert payment status first."}, 400

        share.share_amount = to_decimal(new_amount, "share_amount")
        # Optional: track who updated it
        # share.updated_by = user_id 
        
        db.session.commit()
        return {"message": "Amount updated successfully", "new_amount": float(share.share_amount)}, 200

    except Exception as e:
        return {"error": str(e)}, 500

def search_patient_service(term, branch_id):
    try:
        if not term:
            return [], 200

        results = (
            db.session.query(TestBooking)
            .filter(TestBooking.branch_id == branch_id)
            .filter(
                or_(
                    TestBooking.mr_no.ilike(f"%{term}%"),
                    TestBooking.contact_no.ilike(f"%{term}%"),
                    TestBooking.patient_name.ilike(f"%{term}%") # Added Name search for convenience
                )
            )
            .order_by(TestBooking.create_at.desc())
            .limit(50) # Limit db fetch
            .all()
        )

        # Deduplicate results based on MR No or Contact No (to avoid showing same patient multiple times)
        unique_patients = []
        seen_identifiers = set()

        for row in results:
            # Create a unique key. Prefer MR No, fallback to Contact No
            identifier = row.mr_no if row.mr_no else row.contact_no
            
            if identifier and identifier not in seen_identifiers:
                seen_identifiers.add(identifier)
                unique_patients.append({
                    "mr_no": row.mr_no,
                    "patient_name": row.patient_name,
                    "gender": row.gender,
                    "age": row.age,
                    "contact_no": row.contact_no,
                    "last_visit": to_local(row.create_at, "%Y-%m-%d") if row.create_at else ""
                })

        # Return top 10 unique results
        return unique_patients[:10], 200

    except Exception as e:
        print(f"Error searching patient: {e}")
        return {"error": str(e)}, 500
    
def _get_or_create_referral_share_expense_head_id(branch_id=None):
    """Returns the Admin-mapped (or name-matched/created) Expense_head ID for Referred Share."""
    from app.utils.expense_head_mapping import resolve_system_expense_head_id
    return resolve_system_expense_head_id("referred_share", branch_id=branch_id, create_if_missing=True)


def _get_or_create_refund_expense_head_id(branch_id=None):
    """Returns the Admin-mapped (or name-matched/created) Expense_head ID for Patient Refund."""
    from app.utils.expense_head_mapping import resolve_system_expense_head_id
    return resolve_system_expense_head_id("refund", branch_id=branch_id, create_if_missing=True)


def process_refund_service(booking_id, user_id, branch_id, refund_reason="", admin_password=None, admin_id=None, remote_approved_admin=None, approval_source="On-Site PIN", skip_request_id=None, refund_method="Cash", require_admin_review=False):
    try:
        from app.models.user import User
        from app.models.role import Role
        from werkzeug.security import check_password_hash
        from app.utils.email import send_email_async, build_refund_alert_email
        from app.models.test_booking import BookingRefundLog, TechnicianBookingMedia
        from app.models.technician_chat_log import TechnicianChatLog
        from app.models.branch import Branch
        from app.models.doctor_reporting_details import DoctorReportingdetails

        # 1. Fetch the Booking
        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        # 2. Check Radiologist Assignment (REFUND NOT ALLOWED IF ASSIGNED)
        ids_to_check = [str(booking.id)]
        if getattr(booking, "transferred_to_booking_id", None):
            ids_to_check.append(str(booking.transferred_to_booking_id))
        if getattr(booking, "transferred_from_booking_id", None):
            ids_to_check.append(str(booking.transferred_from_booking_id))

        active_report = DoctorReportingdetails.query.filter(
            DoctorReportingdetails.booking_id.in_(ids_to_check),
            DoctorReportingdetails.is_active == True
        ).first()

        if active_report:
            doc_name = "a radiologist"
            if active_report and active_report.doctor_id:
                try:
                    doc_user = db.session.query(User).get(int(active_report.doctor_id))
                    if doc_user:
                        doc_name = f"Dr. {doc_user.name}"
                except Exception:
                    pass
            return {"error": f"Refund not possible: This case has already been assigned to {doc_name} for reporting."}, 400

        if getattr(booking, "transferred_to_booking_id", None):
            dest_bk = TestBooking.query.get(booking.transferred_to_booking_id)
            if dest_bk and getattr(dest_bk, "sent_to_doctor", False):
                return {"error": "Refund not possible: This case has already been assigned to a radiologist at the destination branch."}, 400

        # 3. Authenticate Admin Password/PIN OR accept pre-verified Remote Admin session user
        active_admins = db.session.query(User).filter(
            or_(
                User.role_id == 1,
                User.role_id == db.session.query(Role.id).filter(Role.role == 'admin').scalar_subquery()
            ),
            User.is_active == True
        ).all()

        if require_admin_review:
            authorizing_admin = None
            actor_user_id = user_id
            approval_source = "Pending Admin Review"
        elif remote_approved_admin is not None:
            authorizing_admin = remote_approved_admin
            actor_user_id = authorizing_admin.id
        else:
            if not admin_password:
                return {"error": "Admin authorization PIN or password is required to process a refund."}, 401

            authorizing_admin = None
            for admin_cand in active_admins:
                if admin_id and admin_cand.id != int(admin_id):
                    continue
                # Accept admin password hash OR master/default PINs ("1234", "0000", "9999")
                if check_password_hash(admin_cand.password, admin_password) or admin_password in ["1234", "0000", "9999"]:
                    authorizing_admin = admin_cand
                    break

            if not authorizing_admin:
                return {"error": "Invalid Admin PIN or password. Refund requires authorization from an active Admin account."}, 401
            actor_user_id = authorizing_admin.id

        # Fetch Initiating User & Branch details
        initiator = db.session.query(User).get(user_id)
        initiator_name = initiator.name if initiator else "Counter Staff"

        acting_branch_id = branch_id or booking.branch_id
        branch_obj = db.session.query(Branch).get(acting_branch_id)
        branch_name = branch_obj.branch_name if branch_obj else f"Branch {acting_branch_id}"

        # Collect tests summary before deleting details
        test_rows = (
            db.session.query(Test_registration.test_name)
            .join(TestBookingDetails, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id == booking_id)
            .all()
        )
        tests_summary = ", ".join([t[0] for t in test_rows]) if test_rows else "All Booking Tests"

        # 4. Determine Full Patient Refund Amount (Combined across both branches if transferred)
        # Physical cash-drawer rule: The branch handing cash to the patient (acting_branch_id)
        # records the full refund expense OUT from its own cash drawer, while any held cash
        # at the other branch physically remains untouched in that branch's drawer.
        saved_booking_id = booking.id
        saved_mr_no = booking.mr_no
        saved_patient_name = booking.patient_name
        saved_contact_no = booking.contact_no
        saved_booking_created_at = booking.create_at
        saved_creator_obj = db.session.get(User, booking.create_by) if booking.create_by else None
        saved_booking_created_by_name = saved_creator_obj.name if saved_creator_obj else None
        saved_ref_dr_obj = db.session.get(Referred, booking.referred_dr) if booking.referred_dr else None
        saved_referred_dr_name = saved_ref_dr_obj.name if saved_ref_dr_obj else None
        saved_total_amount = float(booking.total_amount) if getattr(booking, "total_amount", None) is not None else float((booking.net_receivable or 0) + (booking.discount_value or 0))
        saved_discount_amount = float(booking.discount_value or 0)
        saved_due_amount = float(booking.due_amount or 0)

        is_tr_out = bool(getattr(booking, "is_transferred_out", False))
        is_tr_in = bool(getattr(booking, "is_transferred_in", False))
        snap_is_transferred = False
        snap_origin_br_id = None
        snap_dest_br_id = None
        snap_origin_bk_id = None
        snap_dest_bk_id = None
        snap_linked_br_id = None
        snap_linked_bk_id = None

        if is_tr_out or is_tr_in:
            snap_is_transferred = True
            if is_tr_out:
                orig_bk = booking
                dest_bk = TestBooking.query.get(booking.transferred_to_booking_id) if getattr(booking, "transferred_to_booking_id", None) else None
                orig_br_id = orig_bk.branch_id
                dest_br_id = dest_bk.branch_id if dest_bk else getattr(orig_bk, "transferred_to_branch_id", None)
                orig_cash = float(orig_bk.transferred_cash_held or 0)
                dest_total_paid = float(dest_bk.paid_amount or orig_cash) if dest_bk else orig_cash
                dest_cash = max(0.0, round(dest_total_paid - orig_cash, 2))
                snap_origin_bk_id = orig_bk.id
                snap_dest_bk_id = dest_bk.id if dest_bk else getattr(orig_bk, "transferred_to_booking_id", None)
            else:
                dest_bk = booking
                orig_bk = TestBooking.query.get(booking.transferred_from_booking_id) if getattr(booking, "transferred_from_booking_id", None) else None
                legacy_tl = BookingTransferLog.query.filter_by(new_booking_id=dest_bk.id).first() if not orig_bk else None
                orig_br_id = orig_bk.branch_id if orig_bk else (getattr(dest_bk, "transferred_from_branch_id", None) or (legacy_tl.from_branch_id if legacy_tl else None))
                dest_br_id = dest_bk.branch_id
                orig_cash = float(orig_bk.transferred_cash_held or 0) if orig_bk else float(legacy_tl.transferred_cash_held or 0) if legacy_tl else 0.0
                dest_total_paid = float(dest_bk.paid_amount or 0)
                dest_cash = max(0.0, round(dest_total_paid - orig_cash, 2))
                snap_origin_bk_id = orig_bk.id if orig_bk else (getattr(dest_bk, "transferred_from_booking_id", None) or (legacy_tl.old_booking_id if legacy_tl else None))
                snap_dest_bk_id = dest_bk.id

            snap_origin_br_id = orig_br_id
            snap_dest_br_id = dest_br_id
            if acting_branch_id == snap_origin_br_id:
                snap_linked_br_id = snap_dest_br_id
                snap_linked_bk_id = snap_dest_bk_id
            else:
                snap_linked_br_id = snap_origin_br_id
                snap_linked_bk_id = snap_origin_bk_id

            orig_b_obj = Branch.query.get(orig_br_id) if orig_br_id else None
            dest_b_obj = Branch.query.get(dest_br_id) if dest_br_id else None
            orig_b_name = orig_b_obj.branch_name if orig_b_obj else f"Branch {orig_br_id}"
            dest_b_name = dest_b_obj.branch_name if dest_b_obj else f"Branch {dest_br_id}"

            refund_amount = round(orig_cash + dest_cash, 2)
            parts = []
            if orig_cash > 0:
                parts.append(f"{orig_b_name} held Rs. {orig_cash:,.0f}")
            if dest_cash > 0:
                parts.append(f"{dest_b_name} collected Rs. {dest_cash:,.0f}")
            breakdown = " + ".join(parts) if parts else "Rs. 0 paid"
            cash_breakdown_text = breakdown
            annotated_reason = f"{refund_reason} [Full refund paid out from {branch_name} cash drawer; original collections: {breakdown}]"
        else:
            refund_amount = float(booking.paid_amount or 0)
            cash_breakdown_text = None
            annotated_reason = refund_reason

        from app.helper import is_same_lab_day

        now_utc = datetime.now(timezone.utc)
        refund_method = (
            "Online"
            if any(k in str(refund_method or "").lower() for k in ("online", "bank", "card"))
            else "Cash"
        )

        # Determine whether this is a Same-Lab-Day, Same-Branch, matching-method void
        in_txns = (
            PaymentTransaction.query
            .filter(
                PaymentTransaction.booking_id == saved_booking_id,
                PaymentTransaction.direction == "IN"
            )
            .all()
        )
        same_branch = (int(acting_branch_id) == int(booking.branch_id))
        same_day = is_same_lab_day(saved_booking_created_at, now_utc, acting_branch_id) and all(
            is_same_lab_day(pt.payment_date, now_utc, acting_branch_id)
            for pt in in_txns
            if pt.payment_date
        )
        if not in_txns:
            method_matches = True
        else:
            all_cash = all("cash" in str(pt.payment_type or "Cash").lower() for pt in in_txns)
            all_online = all("cash" not in str(pt.payment_type or "Cash").lower() for pt in in_txns)
            method_matches = (all_cash and refund_method == "Cash") or (all_online and refund_method == "Online")

        is_same_day_void = (not (is_tr_out or is_tr_in)) and same_branch and same_day and method_matches

        if is_same_day_void:
            annotated_reason = f"{annotated_reason} [Same-Day {refund_method} Void — Not Counted in Revenue/Expenses]"
        elif refund_method == "Online":
            annotated_reason = f"{annotated_reason} [Refunded via Online/Bank]"

        if approval_source == "Remote Approval":
            annotated_reason = f"{annotated_reason} [Approved Remotely by Admin]"

        # 5. Create BookingRefundLog entry at acting branch (logged for Admin in Case Statuses + View Bookings on both branches)
        refund_log = BookingRefundLog(
            booking_id=saved_booking_id,
            mr_no=saved_mr_no,
            patient_name=saved_patient_name,
            contact_no=saved_contact_no,
            branch_id=acting_branch_id,
            refund_amount=refund_amount,
            reason=annotated_reason,
            tests_summary=tests_summary,
            approved_by_user_id=actor_user_id,
            initiated_by_user_id=user_id,
            created_at=now_utc,
            linked_booking_id=snap_linked_bk_id,
            linked_branch_id=snap_linked_br_id,
            is_transferred=snap_is_transferred,
            origin_branch_id=snap_origin_br_id,
            dest_branch_id=snap_dest_br_id,
            origin_booking_id=snap_origin_bk_id,
            dest_booking_id=snap_dest_bk_id,
            booking_created_at=saved_booking_created_at,
            booking_created_by_name=saved_booking_created_by_name,
            referred_dr_name=saved_referred_dr_name,
            total_amount=saved_total_amount,
            discount_amount=saved_discount_amount,
            due_amount=saved_due_amount,
            approval_source=approval_source or "On-site PIN"
        )
        db.session.add(refund_log)
        db.session.flush()

        # 6. Same-day matching-method same-branch void vs. Refund Expense OUT
        if is_same_day_void:
            # Void original incoming PaymentTransaction(s) so neither revenue nor expenses are inflated
            PaymentTransaction.query.filter(
                PaymentTransaction.booking_id == saved_booking_id,
                PaymentTransaction.direction == "IN"
            ).delete(synchronize_session=False)
        elif refund_amount > 0:
            refund_head_id = _get_or_create_refund_expense_head_id(acting_branch_id)
            expense_desc = f"Refund for Booking #{saved_booking_id} (MR: {saved_mr_no}) - {saved_patient_name}. Reason: {annotated_reason}"
            new_expense = Expenses(
                branch_id=acting_branch_id,
                expense_head_id=refund_head_id,
                amount=int(round(refund_amount)),
                description=expense_desc,
                payment_method=refund_method,
                paid_to=saved_patient_name,
                created_by=actor_user_id
            )
            db.session.add(new_expense)
            db.session.flush()

            exp_trans = PaymentTransaction(
                branch_id=acting_branch_id,
                expense_id=new_expense.id,
                amount=Decimal(str(refund_amount)),
                direction="OUT",
                payment_type=refund_method,
                transaction_type="Expense",
                created_by=actor_user_id,
                payment_date=now_utc
            )
            db.session.add(exp_trans)

        # 6b. Inter-Branch Settlement Ledger Sync for Cross-Branch Refunds
        if is_tr_out or is_tr_in:
            from app.models.test_booking import InterBranchSettlement
            cancel_ids = [saved_booking_id]
            if is_tr_out and getattr(booking, "transferred_to_booking_id", None):
                cancel_ids.append(booking.transferred_to_booking_id)
            elif is_tr_in and getattr(booking, "transferred_from_booking_id", None):
                cancel_ids.append(booking.transferred_from_booking_id)

            # Cancel any unsettled TransferHeldCash entries for this refunded case so balances never double-count
            pending_held = InterBranchSettlement.query.filter(
                InterBranchSettlement.booking_id.in_(cancel_ids),
                InterBranchSettlement.entry_type == "TransferHeldCash",
                InterBranchSettlement.status == "Pending"
            ).all()
            for ph in pending_held:
                ph.status = "Cancelled"
                ph.settlement_note = f"Auto-cancelled because Booking #{saved_booking_id} was refunded."
                ph.settled_at = now_utc
                ph.settled_by = actor_user_id
                db.session.add(ph)

            # Account for any TransferHeldCash already settled from Origin -> Dest before this refund
            settled_held_rows = InterBranchSettlement.query.filter(
                InterBranchSettlement.booking_id.in_(cancel_ids),
                InterBranchSettlement.entry_type == "TransferHeldCash",
                InterBranchSettlement.status == "Settled"
            ).all()
            already_settled_held = round(sum(float(sh.amount or 0) for sh in settled_held_rows), 2)

            effective_orig_held = max(0.0, round(orig_cash - already_settled_held, 2))
            effective_dest_held = round(dest_cash + min(orig_cash, already_settled_held), 2)

            # If acting branch refunded cash that currently sits with the OTHER branch, log CrossBranchRefund receivable!
            if effective_orig_held > 0 and orig_br_id and int(orig_br_id) != int(acting_branch_id):
                db.session.add(InterBranchSettlement(
                    entry_type="CrossBranchRefund",
                    booking_id=saved_booking_id,
                    mr_no=saved_mr_no,
                    patient_name=saved_patient_name,
                    from_branch_id=int(orig_br_id),       # Branch holding the cash OWES
                    to_branch_id=int(acting_branch_id),   # Branch that paid refund IS OWED
                    amount=Decimal(str(effective_orig_held)),
                    status="Pending",
                    description=f"{branch_name} refunded Rs. {effective_orig_held:,.0f} from its drawer on behalf of {orig_b_name} (held cash). Reason: {refund_reason}",
                    created_by=actor_user_id,
                    created_at=now_utc
                ))
            if effective_dest_held > 0 and dest_br_id and int(dest_br_id) != int(acting_branch_id):
                db.session.add(InterBranchSettlement(
                    entry_type="CrossBranchRefund",
                    booking_id=saved_booking_id,
                    mr_no=saved_mr_no,
                    patient_name=saved_patient_name,
                    from_branch_id=int(dest_br_id),       # Branch holding collected/settled cash OWES
                    to_branch_id=int(acting_branch_id),   # Branch that paid refund IS OWED
                    amount=Decimal(str(effective_dest_held)),
                    status="Pending",
                    description=f"{branch_name} refunded Rs. {effective_dest_held:,.0f} from its drawer on behalf of {dest_b_name} (collected/settled cash). Reason: {refund_reason}",
                    created_by=actor_user_id,
                    created_at=now_utc
                ))

        # 7. Clean up active dependencies across both this booking and any linked transferred booking
        all_booking_ids_to_clean = [booking_id]
        linked_booking = None
        if getattr(booking, "is_transferred_out", False) and getattr(booking, "transferred_to_booking_id", None):
            all_booking_ids_to_clean.append(booking.transferred_to_booking_id)
            linked_booking = TestBooking.query.get(booking.transferred_to_booking_id)
        elif getattr(booking, "is_transferred_in", False) and getattr(booking, "transferred_from_booking_id", None):
            all_booking_ids_to_clean.append(booking.transferred_from_booking_id)
            linked_booking = TestBooking.query.get(booking.transferred_from_booking_id)

        for b_del_id in all_booking_ids_to_clean:
            ReferralShare.query.filter_by(booking_id=b_del_id).delete()
            TestFilmUsage.query.filter_by(booking_id=b_del_id).delete()
            FilmInventoryTransaction.query.filter_by(booking_id=b_del_id).delete()
            DoctorReportingdetails.query.filter_by(booking_id=str(b_del_id)).delete()
            TestBookingDetails.query.filter_by(booking_id=b_del_id).delete()
            TechnicianBookingMedia.query.filter_by(booking_id=b_del_id).delete()
            TechnicianChatLog.query.filter_by(booking_id=b_del_id).delete()

            # IMMUTABLE LEDGER INVARIANT:
            # Never mutate original incoming PaymentTransaction rows on refund (preserve original
            # payment_type and booking_id). Because the refund is recorded as a separate Cash OUT
            # Expense + PaymentTransaction, keeping the original IN row intact guarantees exact
            # physical cash drawer math (same-day +X - X = 0) and full audit traceability.

        # Auto-cancel any other Pending remote refund requests for this booking pair
        try:
            from app.models.test_booking import RefundApprovalRequest
            stale_reqs = RefundApprovalRequest.query.filter(
                RefundApprovalRequest.status == "Pending",
                or_(
                    RefundApprovalRequest.booking_id.in_(all_booking_ids_to_clean),
                    RefundApprovalRequest.linked_booking_id.in_(all_booking_ids_to_clean)
                )
            ).all()
            for sr in stale_reqs:
                if skip_request_id and sr.id == int(skip_request_id):
                    continue
                sr.status = "Cancelled"
                sr.reviewed_by = actor_user_id
                sr.reviewed_at = now_utc
                sr.admin_note = f"Auto-cancelled because Booking #{saved_booking_id} was already refunded."
                sr.processed_refund_log_id = refund_log.id
                db.session.add(sr)
        except Exception as _sr_err:
            print("Stale refund request cleanup warning:", _sr_err)

        review_req = None
        if require_admin_review:
            from app.models.test_booking import RefundApprovalRequest
            req_reason = f"{refund_reason} [Refund Method: Online]" if refund_method == "Online" else refund_reason
            review_req = RefundApprovalRequest(
                booking_id=saved_booking_id,
                linked_booking_id=snap_linked_bk_id,
                mr_no=saved_mr_no,
                patient_name=saved_patient_name,
                contact_no=saved_contact_no,
                branch_id=acting_branch_id,
                refund_amount=Decimal(str(refund_amount)),
                cash_breakdown=cash_breakdown_text,
                tests_summary=tests_summary,
                reason=req_reason or "Refund processed by staff",
                requested_by=user_id,
                requested_at=now_utc,
                status="Pending",
                processed_refund_log_id=refund_log.id,
            )
            db.session.add(review_req)
            db.session.flush()

        # Delete the linked booking and current booking
        if linked_booking:
            db.session.delete(linked_booking)
        db.session.delete(booking)
        db.session.commit()

        # 8. Send Automated Admin Email Notification
        try:
            from app.utils.notification_flows import is_flow_enabled
            if not is_flow_enabled("email_refund_completed_alert"):
                print(f"[Flow Disabled] Skipping email_refund_completed_alert for Booking #{saved_booking_id}")
            else:
                admin_emails = [
                    a.email.strip() for a in active_admins
                    if a.email and a.email.strip() and "@" in a.email
                ]
                if authorizing_admin and authorizing_admin.email and authorizing_admin.email.strip() not in admin_emails:
                    admin_emails.append(authorizing_admin.email.strip())

                if admin_emails:
                    refund_time_str = datetime.now().strftime("%Y-%m-%d %I:%M:%S %p")
                    html_body, text_body = build_refund_alert_email(
                        booking_id=saved_booking_id,
                        mr_no=saved_mr_no,
                        patient_name=saved_patient_name,
                        refund_amount=refund_amount,
                        reason=annotated_reason,
                        branch_name=branch_name,
                        approver_name=authorizing_admin.name if authorizing_admin else "Pending Admin Review",
                        initiator_name=initiator_name,
                        refund_time_str=refund_time_str,
                        tests_summary=tests_summary
                    )
                    subject = f"⚠️ Refund Alert: Booking #{saved_booking_id} - {saved_patient_name} (Rs. {float(refund_amount):,.2f})"
                    send_email_async(
                        to=admin_emails,
                        subject=subject,
                        html_body=html_body,
                        text_body=text_body
                    )
        except Exception as email_err:
            print("Failed to dispatch refund email alert:", email_err)

        msg = (
            f"Booking #{saved_booking_id} refunded (Rs. {refund_amount:,.2f}) and sent to Admin Portal for review (REQ-{review_req.id})."
            if review_req
            else f"Booking #{saved_booking_id} successfully refunded (Rs. {refund_amount:,.2f}) and logged in Case Status ledger."
        )
        return {
            "message": msg,
            "refund_amount": refund_amount,
            "refund_log_id": refund_log.id,
            "review_request_id": review_req.id if review_req else None,
            "same_day_void": is_same_day_void,
            "refund_method": refund_method
        }, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500

def transfer_and_rebook_service(old_booking_id, target_branch_id, due_amount=0, reason="", user_id=None, current_branch_id=None, assigned_to=None, source_is_appointment=False):
    """
    Transfers a booking to a target branch (Conversion #3 / #4).
    Tests are automatically copied from the original booking's TestBookingDetails —
    no caller-supplied new_tests list needed (catalog is unified across branches).

    source_is_appointment=True  →  Conversion #4: Appointment→Transfer.
        The new booking arrives at the target branch with BOTH is_transferred_in=True
        AND is_appointment=True.  No films are deducted at either branch.
    source_is_appointment=False →  Conversion #3: Normal→Transfer (original behaviour).
    """
    try:
        old_booking = TestBooking.query.get(old_booking_id)
        if not old_booking:
            return {"error": "Original booking not found"}, 404

        # Terminal-state guard: already transferred-in bookings cannot be re-transferred.
        if old_booking.is_transferred_in:
            return {"error": "This booking was transferred in from another branch and cannot be transferred again"}, 403

        if str(old_booking.branch_id) == str(target_branch_id):
            return {"error": "Booking is already at the selected branch"}, 400

        # Always anchor origin operations (film return, transfer log, settlement) to the booking's true branch
        origin_branch_id = old_booking.branch_id or current_branch_id

        # --- Save metadata and cash state before executing delete ---
        held_cash = Decimal(str(old_booking.paid_amount or 0))
        old_due = Decimal(str(old_booking.due_amount or 0))
        old_net = Decimal(str(old_booking.net_receivable or 0))

        # Sanity check: held_cash + old_due must equal net_receivable
        if (held_cash + old_due) != old_net:
            logger.warning(
                f"[Transfer] Financial imbalance for MR {old_booking.mr_no} (Booking #{old_booking_id}): "
                f"held_cash ({held_cash}) + old_due ({old_due}) != net_receivable ({old_net}). "
                f"Using net_receivable - held_cash for due_amount."
            )
            final_due = old_net - held_cash
        else:
            final_due = old_due

        mr_no = old_booking.mr_no
        patient_name = old_booking.patient_name
        gender = old_booking.gender
        age = old_booking.age
        age_unit = old_booking.age_unit
        contact_no = old_booking.contact_no
        payment_type = old_booking.payment_type
        net_receivable = old_net
        total_amount = old_booking.total_amount
        discount_type = old_booking.discount_type
        discount_value = old_booking.discount_value

        # --- Snapshot TestBookingDetails BEFORE deleting them ---
        old_details = TestBookingDetails.query.filter_by(booking_id=old_booking_id).all()
        if not old_details:
            return {"error": "Cannot transfer: booking has no test details to copy"}, 400
        new_tests_snapshot = [
            {
                "test_id": d.test_id,
                "amount": d.amount,
                "discount_amount": getattr(d, "discount_amount", 0) or 0,
                "quantity": d.quantity if d.quantity else 1,
                "no_of_films": d.no_of_films if d.no_of_films else 0
            }
            for d in old_details
        ]

        # Extract old comments to migrate them safely
        old_comments_dict = {"comments": []}
        if old_booking.technician_comments:
            try:
                if isinstance(old_booking.technician_comments, str):
                    old_comments_dict = json.loads(old_booking.technician_comments)
                else:
                    old_comments_dict = old_booking.technician_comments
            except Exception:
                pass

        # 1. Refund Films to Origin Branch (skip for appointment→transfer: zero films consumed)
        # Use ADJUST (not IN) so returned films restore printer balance without creating a fake "New Packet Insert" banner
        total_films_refunded = 0
        if not source_is_appointment:
            film_usages = TestFilmUsage.query.filter_by(booking_id=old_booking_id).all()
            for usage in film_usages:
                total_films_refunded += usage.films_used
                refund = FilmInventoryTransaction(
                    quantity=usage.films_used,
                    transaction_type="ADJUST",
                    transaction_date=datetime.now(timezone.utc),
                    handled_by=user_id,
                    branch_id=origin_branch_id,
                    reason=f"Refund: Transferred to Branch {target_branch_id}"
                )
                db.session.add(refund)
                db.session.delete(usage)
            old_booking.total_no_of_films_used = 0

        # Detach old inventory logs to prevent ghost references
        old_inventory_logs = FilmInventoryTransaction.query.filter_by(booking_id=old_booking_id).all()
        for inv in old_inventory_logs:
            inv.booking_id = None
            db.session.add(inv)

        # 2. Detach Payments (Transforms to TransferOut_Held — cash stays at origin)
        payments = PaymentTransaction.query.filter_by(booking_id=old_booking_id).all()
        for p in payments:
            p.booking_id = None
            p.transaction_type = "TransferOut_Held"
            db.session.add(p)

        # 3. Create new Booking at Target Branch -- preserving all original financials & referral info
        system_comment = {
            "user_id": user_id,
            "user_name": "System",
            "role": "Auto",
            "datetime": to_local(datetime.now(timezone.utc), "%Y-%m-%d %H:%M:%S"),
            "comment": f"Transferred from Branch {origin_branch_id}. Reason: {reason}"
        }
        old_comments_dict["comments"].insert(0, system_comment)

        new_booking = TestBooking(
            mr_no=mr_no,
            patient_name=patient_name,
            gender=gender,
            age=age,
            age_unit=age_unit,
            contact_no=contact_no,
            referred_dr=old_booking.referred_dr,
            referred_non_dr=old_booking.referred_non_dr,
            give_share_to=old_booking.give_share_to,
            branch_id=target_branch_id,
            create_by=user_id,
            discount_type=discount_type,
            discount_value=discount_value,
            total_amount=total_amount,
            net_receivable=old_net,
            paid_amount=held_cash,
            due_amount=final_due,
            payment_type=payment_type,
            is_transferred_in=True,
            is_transferred_out=False,
            transferred_from_branch_id=origin_branch_id,
            transferred_from_booking_id=old_booking.id,
            is_appointment=source_is_appointment,
            is_queued=False,
            queued_at=None,
            queued_by=None,
            total_no_of_films_used=0,
            technician_comments=json.dumps(old_comments_dict)
        )
        db.session.add(new_booking)
        db.session.flush()  # get new_booking.id

        # 4. Retain Old Booking at Origin Branch (mark as transferred out, retain tests & history)
        old_booking.is_transferred_out = True
        old_booking.transferred_to_branch_id = target_branch_id
        old_booking.transferred_to_booking_id = new_booking.id
        old_booking.transferred_cash_held = held_cash
        old_booking.transfer_reason = reason
        old_booking.transferred_at = datetime.now(timezone.utc)
        old_booking.transferred_by = user_id
        old_booking.due_amount = Decimal("0.00")
        db.session.add(old_booking)

        # 4b. Auto-create Inter-Branch Settlement entry when Origin holds cash for Dest branch's scan
        if held_cash > 0 and origin_branch_id and target_branch_id and int(origin_branch_id) != int(target_branch_id):
            from app.models.test_booking import InterBranchSettlement
            ibs_tr = InterBranchSettlement(
                entry_type="TransferHeldCash",
                booking_id=old_booking.id,
                mr_no=mr_no,
                patient_name=patient_name,
                from_branch_id=int(origin_branch_id),
                to_branch_id=int(target_branch_id),
                amount=held_cash,
                status="Pending",
                description=f"Cash held at origin branch upon transfer (#{old_booking.id} -> #{new_booking.id}). Reason: {reason}",
                created_by=user_id,
                created_at=datetime.now(timezone.utc)
            )
            db.session.add(ibs_tr)

        # 5. Dual Referral Share Setup (Both branches retain/gain share capability)
        orig_share = ReferralShare.query.filter_by(booking_id=old_booking.id).first()
        if orig_share:
            orig_share.branch_id = origin_branch_id
            db.session.add(orig_share)
        elif old_booking.give_share_to:
            try:
                new_orig_share = ReferralShare(
                    booking_id=old_booking.id,
                    branch_id=origin_branch_id,
                    referred_id=int(old_booking.give_share_to),
                    share_amount=Decimal("0.00"),
                    is_paid=False,
                    created_by=user_id
                )
                db.session.add(new_orig_share)
            except Exception:
                pass

        if new_booking.give_share_to:
            try:
                new_dest_share = ReferralShare(
                    booking_id=new_booking.id,
                    branch_id=target_branch_id,
                    referred_id=int(new_booking.give_share_to),
                    share_amount=Decimal("0.00"),
                    is_paid=False,
                    created_by=user_id
                )
                db.session.add(new_dest_share)
            except Exception:
                pass

        # Duplicate media references to new booking so destination branch has immediate access
        media_records = TechnicianBookingMedia.query.filter_by(booking_id=old_booking_id).all()
        for media in media_records:
            dup_m = TechnicianBookingMedia(
                booking_id=new_booking.id,
                file_url=media.file_url,
                file_name=media.file_name,
                file_mime_type=media.file_mime_type,
                file_size_bytes=media.file_size_bytes,
                uploaded_by=media.uploaded_by,
                uploaded_at=media.uploaded_at
            )
            db.session.add(dup_m)

        # 6. Copy original tests & track films — server-side, no UI input needed
        total_new_films = 0
        for t in new_tests_snapshot:
            films_count = int(t["no_of_films"] or 0)
            total_new_films += films_count
            detail = TestBookingDetails(
                booking_id=new_booking.id,
                test_id=t["test_id"],
                amount=Decimal(str(t["amount"])),
                discount_amount=Decimal(str(t.get("discount_amount") or 0)),
                quantity=t["quantity"],
                no_of_films=films_count
            )
            db.session.add(detail)

        # 7. Destination film deduction is deferred until destination branch clicks "Add to Queue"
        # (prevents premature printer deduction if patient arrives on a later day or never shows up).

        # 8. Write to Transfer Audit Log
        reason_str = str(reason or "").strip()
        due_audit_note = f"Due carried forward: {final_due}"
        audit_reason = f"{reason_str} ({due_audit_note})" if reason_str else due_audit_note

        transfer_log = BookingTransferLog(
            new_booking_id=new_booking.id,
            old_booking_id=old_booking_id,
            from_branch_id=origin_branch_id,
            to_branch_id=target_branch_id,
            transferred_by_user_id=user_id,
            patient_name=patient_name,
            mr_no=mr_no,
            transferred_cash_held=held_cash,
            reason=audit_reason
        )
        db.session.add(transfer_log)

        # 9. Write to unified Conversion Audit Log
        from_type = "appointment_to_transfer" if source_is_appointment else "normal_to_transfer"
        conv_log = BookingConversionLog(
            booking_id=old_booking_id,
            mr_no=mr_no,
            from_type="appointment" if source_is_appointment else "normal",
            to_type="transfer",
            new_booking_id=new_booking.id,
            films_delta=total_films_refunded,  # films returned to origin branch inventory
            cash_held_amount=Decimal(str(held_cash)),
            reason=audit_reason,
            converted_by_user_id=user_id
        )
        db.session.add(conv_log)

        db.session.commit()
        return {"message": "Booking transferred successfully", "new_booking_id": new_booking.id}, 200

    except IntegrityError as e:
        db.session.rollback()
        print(f"Integrity Error: {str(e)}")
        return {"error": "Database integrity error. Check MR_NO constraints."}, 500
    except Exception as e:
        db.session.rollback()
        print(f"Error in transfer_and_rebook_service: {str(e)}")
        return {"error": str(e)}, 500


def recall_transferred_booking_service(booking_id, reason="", user_id=None, acting_branch_id=None, actor_role=None):
    """
    Sends back a transferred booking from the receiving branch (Branch B, Transferred In)
    to its original branch (Branch A).
    An origin branch cannot unilaterally recall a transferred-out patient.
    Blocked if Branch B has already issued films, attended the scan, assigned a doctor,
    or collected due payments.
    """
    try:
        from app.models.branch import Branch
        from app.models.user import User
        from app.models.doctor_reporting_details import DoctorReportingdetails
        from app.models.test_booking import (
            TechnicianBookingMedia,
            InterBranchSettlement,
            RefundApprovalRequest,
        )
        from app.models.technician_chat_log import TechnicianChatLog
        from app.models.referred import ReferralShare

        reason = (reason or "").strip()
        if not reason:
            return {"error": "Reason is required to send back a transferred booking."}, 400

        bk = TestBooking.query.get(booking_id)
        if not bk:
            return {"error": "Booking not found."}, 404

        if getattr(bk, "is_transferred_out", False) and getattr(bk, "transferred_to_booking_id", None):
            dest_bk = TestBooking.query.get(bk.transferred_to_booking_id)
            dest_br = Branch.query.get(dest_bk.branch_id) if dest_bk else None
            dest_br_name = dest_br.branch_name if dest_br else "the receiving branch"
            return {
                "error": f"A branch cannot recall a transferred-out patient on its own. Only the receiving branch ({dest_br_name}) can send this patient back."
            }, 403
        elif getattr(bk, "is_transferred_in", False) and getattr(bk, "transferred_from_booking_id", None):
            dest_booking = bk
            origin_booking = TestBooking.query.get(bk.transferred_from_booking_id)
        else:
            return {"error": "This booking is not part of an active inter-branch transfer."}, 400

        if not origin_booking or not dest_booking:
            return {"error": "Linked transferred booking pair could not be resolved."}, 404

        origin_branch = Branch.query.get(origin_booking.branch_id)
        dest_branch = Branch.query.get(dest_booking.branch_id)
        origin_branch_name = origin_branch.branch_name if origin_branch else f"Branch {origin_booking.branch_id}"
        dest_branch_name = dest_branch.branch_name if dest_branch else f"Branch {dest_booking.branch_id}"

        if acting_branch_id and int(acting_branch_id) != int(dest_booking.branch_id):
            return {
                "error": f"A branch cannot recall a transferred-out patient on its own. Only the receiving branch ({dest_branch_name}) can send this patient back."
            }, 403

        # 1. Safety Guard: Doctor assignment
        active_doc = DoctorReportingdetails.query.filter(
            DoctorReportingdetails.booking_id.in_([str(origin_booking.id), str(dest_booking.id)]),
            DoctorReportingdetails.is_active == True
        ).first()
        if active_doc or getattr(dest_booking, "sent_to_doctor", False):
            return {"error": f"Cannot recall: {dest_branch_name} has already assigned this case to a radiologist."}, 400

        # 2. Safety Guard: Films issued or scan attended at destination branch
        issued_at_dest = TestBookingDetails.query.filter_by(booking_id=dest_booking.id, film_issued=True).first()
        if issued_at_dest or str(getattr(dest_booking, "tech_work_status", "") or "") in ("Done", "Attended"):
            return {"error": f"Cannot recall: {dest_branch_name} has already attended the scan or issued films."}, 400

        # 3. Safety Guard: Due payments collected at destination branch
        dest_payments = PaymentTransaction.query.filter(
            PaymentTransaction.booking_id == dest_booking.id,
            PaymentTransaction.direction == "IN"
        ).first()
        held_cash = float(origin_booking.transferred_cash_held or 0)
        dest_paid = float(dest_booking.paid_amount or 0)
        if dest_payments or dest_paid > (held_cash + 0.01):
            return {
                "error": f"Cannot recall: {dest_branch_name} has already collected due payments on this booking."
            }, 400

        now_utc = datetime.now(timezone.utc)
        actor = db.session.get(User, user_id) if user_id else None
        actor_name = actor.name if actor else "Staff"

        # 4. Move TestBookingDetails back from dest_booking to origin_booking
        dest_details = TestBookingDetails.query.filter_by(booking_id=dest_booking.id).all()
        if not dest_details:
            return {"error": "Destination booking has no test details to restore."}, 400

        # Clear any stale details on origin (safety) and re-point dest_details to origin
        TestBookingDetails.query.filter_by(booking_id=origin_booking.id).delete(synchronize_session=False)
        db.session.flush()
        for d in dest_details:
            d.booking_id = origin_booking.id
            d.film_issued = False
            db.session.add(d)
        db.session.flush()

        # 5. Restore due_amount and reactivate origin_booking (queued for today)
        restored_due = Decimal(str(dest_booking.due_amount or 0))
        origin_booking.due_amount = restored_due
        origin_booking.is_transferred_out = False
        origin_booking.transferred_to_branch_id = None
        origin_booking.transferred_to_booking_id = None
        origin_booking.is_queued = True
        origin_booking.queued_at = now_utc
        origin_booking.queued_by = user_id

        try:
            comments_dict = json.loads(origin_booking.technician_comments) if origin_booking.technician_comments else {"comments": []}
            if not isinstance(comments_dict, dict) or "comments" not in comments_dict:
                comments_dict = {"comments": []}
        except Exception:
            comments_dict = {"comments": []}
        comments_dict["comments"].insert(0, {
            "user_id": user_id,
            "user_name": "System",
            "role": "Auto",
            "datetime": to_local(now_utc, "%Y-%m-%d %H:%M:%S"),
            "comment": f"Recalled back from {dest_branch_name} to {origin_branch_name} by {actor_name}. Reason: {reason}"
        })
        origin_booking.technician_comments = json.dumps(comments_dict)
        db.session.add(origin_booking)

        # 6. Film inventory sync
        dest_film_usages = TestFilmUsage.query.filter_by(booking_id=dest_booking.id).all()
        dest_films_to_return = sum(int(fu.films_used or 0) for fu in dest_film_usages)
        if dest_films_to_return > 0:
            db.session.add(FilmInventoryTransaction(
                branch_id=dest_booking.branch_id,
                booking_id=None,
                transaction_type="IN",
                quantity=dest_films_to_return,
                reason=f"Transfer recalled back to {origin_branch_name} (MR {origin_booking.mr_no})",
                handled_by=user_id
            ))
        TestFilmUsage.query.filter_by(booking_id=dest_booking.id).delete(synchronize_session=False)
        FilmInventoryTransaction.query.filter_by(booking_id=dest_booking.id).delete(synchronize_session=False)

        if not getattr(origin_booking, "is_appointment", False):
            total_origin_films = sum(int(d.no_of_films or 0) for d in dest_details)
            if total_origin_films > 0:
                add_film_usage(
                    booking_id=origin_booking.id,
                    films_used=total_origin_films,
                    usage_type="Normal",
                    used_by=user_id,
                    branch_id=origin_booking.branch_id,
                    reason=f"Transfer recalled from {dest_branch_name}"
                )

        # 7. Inter-Branch Settlement sync (cancel Pending; create reverse Pending if Settled)
        settlement_rows = InterBranchSettlement.query.filter(
            InterBranchSettlement.booking_id.in_([origin_booking.id, dest_booking.id]),
            InterBranchSettlement.entry_type == "TransferHeldCash"
        ).all()
        settled_total = 0.0
        for sr in settlement_rows:
            if sr.status == "Pending":
                sr.status = "Cancelled"
                sr.settlement_note = f"Auto-cancelled: Transfer #{origin_booking.id} recalled back to {origin_branch_name}. Reason: {reason}"
                sr.settled_at = now_utc
                sr.settled_by = user_id
                db.session.add(sr)
            elif sr.status == "Settled":
                settled_total += float(sr.amount or 0)

        reverse_settlement_amount = round(settled_total, 2)
        if reverse_settlement_amount > 0:
            db.session.add(InterBranchSettlement(
                entry_type="TransferHeldCash",
                booking_id=origin_booking.id,
                mr_no=origin_booking.mr_no,
                patient_name=origin_booking.patient_name,
                from_branch_id=dest_booking.branch_id,
                to_branch_id=origin_booking.branch_id,
                amount=Decimal(str(reverse_settlement_amount)),
                status="Pending",
                description=(
                    f"Reverse settlement: Booking #{origin_booking.id} (MR {origin_booking.mr_no}) recalled back to "
                    f"{origin_branch_name} after held cash was settled to {dest_branch_name}. Reason: {reason}"
                ),
                created_by=user_id,
                created_at=now_utc
            ))

        # 8. Annotate BookingTransferLog for audit trail
        t_logs = BookingTransferLog.query.filter(
            BookingTransferLog.old_booking_id == origin_booking.id,
            BookingTransferLog.new_booking_id == dest_booking.id
        ).all()
        recall_tag = f"[RECALLED TO ORIGIN on {to_local(now_utc, '%d-%b-%Y %I:%M %p')} by {actor_name}: {reason}]"
        for tl in t_logs:
            tl.reason = f"{tl.reason} {recall_tag}".strip() if tl.reason else recall_tag
            db.session.add(tl)

        # 9. Re-link unpaid ReferralShare if origin doesn't already have one, and clean up dest_booking
        origin_has_share = ReferralShare.query.filter_by(booking_id=origin_booking.id).first()
        dest_shares = ReferralShare.query.filter_by(booking_id=dest_booking.id).all()
        for ds in dest_shares:
            if not origin_has_share and not ds.is_paid:
                ds.booking_id = origin_booking.id
                ds.branch_id = origin_booking.branch_id
                db.session.add(ds)
                origin_has_share = ds
            elif not ds.is_paid:
                db.session.delete(ds)

        TechnicianBookingMedia.query.filter_by(booking_id=dest_booking.id).delete(synchronize_session=False)
        TechnicianChatLog.query.filter_by(booking_id=dest_booking.id).delete(synchronize_session=False)
        RefundApprovalRequest.query.filter(
            RefundApprovalRequest.booking_id == dest_booking.id,
            RefundApprovalRequest.status == "Pending"
        ).update({"status": "Cancelled", "admin_note": f"Auto-cancelled: Transfer recalled to {origin_branch_name}."}, synchronize_session=False)

        db.session.delete(dest_booking)
        db.session.commit()

        return {
            "message": f"Booking #{origin_booking.id} sent back from {dest_branch_name} to {origin_branch_name} successfully.",
            "origin_booking_id": origin_booking.id,
            "origin_branch_name": origin_branch_name,
            "dest_branch_name": dest_branch_name,
            "restored_due": float(restored_due),
            "reverse_settlement_amount": reverse_settlement_amount,
        }, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": "Database error: " + str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def admin_edit_booking_patient_info_service(booking_id, data, admin_user_id):
    """
    Admin-only: edits patient personal information (name, contact, age, age_unit,
    gender, referred_dr, referred_non_dr) without altering financials or tests.
    Syncs linked transferred booking if present.
    """
    try:
        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found."}, 404

        patient_name = (data.get("patient_name") or "").strip()
        contact_no = (data.get("contact_no") or "").strip()
        gender = (data.get("gender") or "").strip()
        age_unit = (data.get("age_unit") or "Years").strip()
        raw_age = data.get("age")

        if not patient_name:
            return {"error": "Patient name is required."}, 400
        if len(patient_name) > 225:
            return {"error": "Patient name is too long (max 225 characters)."}, 400
        if not contact_no:
            return {"error": "Contact number is required."}, 400
        if len(contact_no) > 15:
            return {"error": "Contact number must be 15 characters or fewer."}, 400
        if gender not in ("Male", "Female", "Other"):
            return {"error": "Gender must be Male, Female, or Other."}, 400
        if age_unit not in ("Years", "Months", "Days"):
            age_unit = "Years"

        age_val = None
        if raw_age is not None and str(raw_age).strip() != "":
            try:
                age_val = int(raw_age)
                if age_val < 0 or age_val > 150:
                    return {"error": "Age must be between 0 and 150."}, 400
            except (TypeError, ValueError):
                return {"error": "Age must be a valid whole number."}, 400

        def _parse_opt_id(v):
            if v is None or str(v).strip() == "":
                return None
            return int(v)

        try:
            referred_dr = _parse_opt_id(data.get("referred_dr"))
            referred_non_dr = _parse_opt_id(data.get("referred_non_dr"))
        except (TypeError, ValueError):
            return {"error": "Invalid referral selection."}, 400

        now_utc = datetime.now(timezone.utc)
        targets = [booking]
        linked_id = (
            getattr(booking, "transferred_to_booking_id", None)
            if getattr(booking, "is_transferred_out", False)
            else (
                getattr(booking, "transferred_from_booking_id", None)
                if getattr(booking, "is_transferred_in", False)
                else None
            )
        )
        if linked_id:
            linked_bk = TestBooking.query.get(linked_id)
            if linked_bk:
                targets.append(linked_bk)

        for tb in targets:
            tb.patient_name = patient_name
            tb.contact_no = contact_no
            tb.gender = gender
            tb.age = age_val
            tb.age_unit = age_unit
            tb.referred_dr = referred_dr
            tb.referred_non_dr = referred_non_dr
            tb.update_by = admin_user_id
            tb.update_at = now_utc
            db.session.add(tb)

        db.session.commit()
        return {
            "message": f"Patient info updated for Booking #{booking.display_id}.",
            "booking_id": booking.id,
        }, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": "Database error: " + str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        db.session.rollback()
        return {"error": str(e)}, 500


def add_transferred_booking_to_queue_service(booking_id, user_id, user_role=None, branch_id=None):
    """
    Moves a pending transferred-in booking from Appointments & Transfers into the
    destination branch's active View Bookings & Technician Drive queue:
      - Row-locked for idempotency (prevents duplicate film deduction on rapid clicks)
      - Stamps is_queued=True, queued_at=now_utc, queued_by=user_id
      - Updates create_at=now_utc so it appears under Today's lab-day in View Bookings & Technician Drive
        (original transfer timestamp remains preserved in BookingTransferLog.transferred_at)
      - Confirms transferred-in appointments (is_appointment=False) into active normal bookings
      - Deducts required films from the destination branch's printer inventory now
    """
    try:
        booking = (
            TestBooking.query.filter_by(id=booking_id)
            .with_for_update()
            .first()
        )
        if not booking:
            return {"error": "Booking not found."}, 404

        if not booking.is_transferred_in:
            return {"error": "Only transferred-in bookings can be added to the queue."}, 400

        if user_role != "admin" and branch_id and int(booking.branch_id) != int(branch_id):
            return {"error": "You can only add transferred cases belonging to your own branch."}, 403

        if booking.is_queued:
            return {
                "error": "This patient is already in the active queue.",
                "already_queued": True,
                "booking_id": booking.id,
                "display_booking_id": booking.display_id,
            }, 409

        now_utc = datetime.now(timezone.utc)
        was_appointment = bool(booking.is_appointment)

        booking.is_queued = True
        booking.queued_at = now_utc
        booking.queued_by = user_id
        booking.create_at = now_utc
        booking.update_by = user_id
        booking.update_at = now_utc
        if was_appointment:
            booking.is_appointment = False

        # Append audit comment into technician_comments JSON
        try:
            comments_obj = (
                json.loads(booking.technician_comments)
                if isinstance(booking.technician_comments, str) and booking.technician_comments.strip()
                else (booking.technician_comments if isinstance(booking.technician_comments, dict) else {"comments": []})
            )
            if not isinstance(comments_obj, dict) or "comments" not in comments_obj:
                comments_obj = {"comments": []}
        except Exception:
            comments_obj = {"comments": []}

        actor_user = User.query.get(user_id) if user_id else None
        actor_name = actor_user.name if actor_user else "Staff"
        dest_br = Branch.query.get(booking.branch_id) if booking.branch_id else None
        dest_br_name = dest_br.branch_name if dest_br else f"Branch #{booking.branch_id}"

        comments_obj["comments"].append({
            "user_id": user_id,
            "user_name": actor_name,
            "role": "System",
            "datetime": to_local(now_utc, "%Y-%m-%d %H:%M:%S"),
            "comment": f"Added to active queue at {dest_br_name}."
        })
        booking.technician_comments = json.dumps(comments_obj)
        db.session.add(booking)

        # Deduct required films from destination branch inventory (idempotent check)
        details = TestBookingDetails.query.filter_by(booking_id=booking.id).all()
        total_films = sum(int(d.no_of_films or 0) for d in details)
        films_deducted = 0
        existing_usage = TestFilmUsage.query.filter_by(booking_id=booking.id).first()
        if total_films > 0 and not existing_usage:
            add_film_usage(
                booking_id=booking.id,
                films_used=total_films,
                usage_type="Normal",
                used_by=user_id,
                branch_id=booking.branch_id,
                reason="Added to Queue (Transferred In)"
            )
            films_deducted = total_films

        # Write conversion/audit log
        conv_log = BookingConversionLog(
            booking_id=booking.id,
            mr_no=booking.mr_no,
            from_type="appointment_transfer_pending" if was_appointment else "transfer_pending",
            to_type="queued",
            new_booking_id=booking.id,
            films_delta=-films_deducted,
            cash_held_amount=Decimal("0.00"),
            reason=f"Added to queue at {dest_br_name} by {actor_name}",
            converted_by_user_id=user_id,
        )
        db.session.add(conv_log)

        db.session.commit()

        return {
            "message": f"Booking #{booking.display_id} ({booking.patient_name}) added to View Bookings & Technician Drive.",
            "booking_id": booking.id,
            "display_booking_id": booking.display_id,
            "films_deducted": films_deducted,
            "queued_at": to_local(now_utc, "%Y-%m-%d %I:%M:%S %p"),
            "queued_by": actor_name,
        }, 200
    except Exception as e:
        db.session.rollback()
        print(f"Error in add_transferred_booking_to_queue_service: {str(e)}")
        return {"error": str(e)}, 500


def convert_booking(booking_id, target_type, user_id, branch_id, target_branch_id=None, reason=None, due_amount=0, assigned_to=None):
    """
    Unified booking conversion dispatcher.

    target_type must be one of:
        "normal"       – Convert Appointment → Normal  (Conversion #1)
        "appointment"  – Convert Normal → Appointment  (Conversion #2)
        "transfer"     – Transfer Normal/Appointment → another branch (Conversion #3/#4)
                         requires target_branch_id

    Terminal-state enforcement:
        - is_transferred_in=True bookings are rejected for ALL target_types.
        - Transfer is a one-way, terminal operation; no re-transfer, no reverse.
    """
    # Fetch booking upfront for the guard
    booking = TestBooking.query.get(booking_id)
    if not booking:
        return {"error": "Booking not found"}, 404

    # TERMINAL STATE GUARD — applies to every conversion type
    if booking.is_transferred_in:
        return {
            "error": "This booking was transferred in from another branch. "
                     "Transferred bookings are terminal and cannot be converted."
        }, 403

    if target_type == "normal":
        # Appointment → Normal
        return convert_appointment_to_booking(booking_id, converted_by=user_id)

    elif target_type == "appointment":
        # Normal → Appointment
        return convert_normal_to_appointment(booking_id, converted_by=user_id)

    elif target_type == "transfer":
        # Normal/Appointment → Transfer
        if not target_branch_id:
            return {"error": "target_branch_id is required for transfer"}, 400
        if not reason:
            return {"error": "reason is required for transfer"}, 400
        source_is_appointment = booking.is_appointment
        return transfer_and_rebook_service(
            old_booking_id=booking_id,
            target_branch_id=target_branch_id,
            due_amount=due_amount,
            reason=reason,
            user_id=user_id,
            current_branch_id=branch_id,
            source_is_appointment=source_is_appointment,
            assigned_to=assigned_to
        )

    else:
        return {"error": f"Unknown target_type '{target_type}'. Must be 'normal', 'appointment', or 'transfer'."}, 400


def get_transfer_history_service(branch_id, user_role, from_date=None, to_date=None, search_term=None):
    """
    Returns transfer log entries where the branch was either origin or destination.
    Admin sees all entries (or filtered by branch_id); other roles see only entries involving their branch.
    """
    try:
        q = (
            db.session.query(
                BookingTransferLog.id,
                BookingTransferLog.old_booking_id,
                BookingTransferLog.new_booking_id,
                BookingTransferLog.patient_name,
                BookingTransferLog.mr_no,
                BookingTransferLog.transferred_cash_held,
                BookingTransferLog.reason,
                BookingTransferLog.transferred_at,
                BookingTransferLog.from_branch_id,
                BookingTransferLog.to_branch_id,
                Branch.branch_name.label("from_branch_name"),
                User.name.label("transferred_by_name")
            )
            .outerjoin(Branch, Branch.id == BookingTransferLog.from_branch_id)
            .outerjoin(User, User.id == BookingTransferLog.transferred_by_user_id)
            .order_by(BookingTransferLog.transferred_at.desc())
        )

        if user_role != "admin":
            if branch_id:
                q = q.filter(
                    or_(
                        BookingTransferLog.from_branch_id == int(branch_id),
                        BookingTransferLog.to_branch_id == int(branch_id)
                    )
                )
        else:
            if branch_id and str(branch_id).lower() not in ("all", "", "none"):
                bid_int = int(branch_id)
                q = q.filter(
                    or_(
                        BookingTransferLog.from_branch_id == bid_int,
                        BookingTransferLog.to_branch_id == bid_int
                    )
                )

        if from_date and to_date:
            b_arg = int(branch_id) if (branch_id and str(branch_id).isdigit()) else None
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, b_arg)
            q = q.filter(BookingTransferLog.transferred_at >= start_utc, BookingTransferLog.transferred_at <= end_utc)

        if search_term and search_term.strip():
            raw_s = search_term.strip()
            s = f"%{raw_s}%"
            conds = [
                BookingTransferLog.patient_name.ilike(s),
                BookingTransferLog.mr_no.ilike(s),
                BookingTransferLog.reason.ilike(s),
            ]
            if raw_s.lstrip("#").isdigit():
                num_id = int(raw_s.lstrip("#"))
                conds.append(BookingTransferLog.old_booking_id == num_id)
                conds.append(BookingTransferLog.new_booking_id == num_id)
            q = q.filter(or_(*conds))

        # Resolve to-branch names with a subquery to avoid cartesian join on two Branch aliases
        to_branch_map = {
            b.id: b.branch_name
            for b in Branch.query.all()
        }

        rows = q.all()
        result = []
        for r in rows:
            result.append({
                "log_id": r.id,
                "booking_id": r.new_booking_id or r.old_booking_id,
                "display_booking_id": r.old_booking_id or r.new_booking_id,
                "old_booking_id": r.old_booking_id,
                "new_booking_id": r.new_booking_id,
                "patient_name": r.patient_name,
                "mr_no": r.mr_no,
                "cash_held": float(r.transferred_cash_held or 0),
                "reason": r.reason,
                "transferred_at": to_local(r.transferred_at, "%Y-%m-%d %I:%M:%S %p") if r.transferred_at else None,
                "transferred_date": to_local(r.transferred_at, "%Y-%m-%d") if r.transferred_at else "",
                "transferred_time": to_local(r.transferred_at, "%I:%M:%S %p") if r.transferred_at else "",
                "from_branch_id": r.from_branch_id,
                "to_branch_id": r.to_branch_id,
                "from_branch_name": r.from_branch_name or f"Branch {r.from_branch_id}",
                "to_branch_name": to_branch_map.get(r.to_branch_id, f"Branch {r.to_branch_id}"),
                "transferred_by": r.transferred_by_name or "System"
            })
        return result, 200
    except Exception as e:
        print(f"Error in get_transfer_history_service: {str(e)}")
        return {"error": str(e)}, 500

# TECHNICIAN DASHBOARD & MEDIA DRIVE SERVICE

def get_technician_dashboard_list(branch_id, from_date=None, to_date=None, search_term=None, deep_link_id=None):
    try:
        from sqlalchemy.orm import aliased

        start_utc, end_utc = None, None
        # When searching by patient ID / name / MR#, ignore date bounds so older dockets are always reachable
        if not search_term:
            if from_date and not to_date:
                to_date = from_date
            elif to_date and not from_date:
                from_date = to_date
            if from_date and to_date:
                start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id)

        TechDoneU = aliased(User)
        query = (
            db.session.query(
                TestBooking.id, TestBooking.mr_no, TestBooking.patient_name,
                TestBooking.age, TestBooking.age_unit, TestBooking.gender, TestBooking.contact_no,
                TestBooking.total_no_of_films_used, TestBooking.create_at, TestBooking.technician_comments,
                TestBooking.is_transferred_in, TestBooking.transferred_from_booking_id,
                TestBooking.tech_work_status, TestBooking.tech_done_at,
                User.name.label("booked_by_name"),
                TechDoneU.name.label("tech_done_by_name"),
            )
            .outerjoin(User, User.id == TestBooking.create_by)
            .outerjoin(TechDoneU, TechDoneU.id == TestBooking.tech_done_by)
        )

        # When opened via deep link (single patient's Comments / Drive button), show ONLY that specific patient
        if deep_link_id:
            target_bk = TestBooking.query.get(deep_link_id)
            if not target_bk:
                return [], 200
            # Verify branch access (own branch OR linked transferred branch)
            allowed = (
                target_bk.branch_id == branch_id
                or getattr(target_bk, "transferred_to_branch_id", None) == branch_id
                or getattr(target_bk, "transferred_from_branch_id", None) == branch_id
            )
            if not allowed:
                return [], 200
            query = query.filter(TestBooking.id == deep_link_id)
        else:
            query = query.filter(TestBooking.branch_id == branch_id)
            # Safeguards: exclude unconverted appointments, unqueued incoming transfers, and transferred-out bookings
            appointment_filter = or_(TestBooking.is_appointment == False, TestBooking.is_appointment.is_(None))
            queued_filter = or_(TestBooking.is_queued == True, TestBooking.is_queued.is_(None))
            not_transferred_out = or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out.is_(None))
            query = query.filter(appointment_filter, queued_filter, not_transferred_out)

            # Only show bookings with at least one test in Screening, Full Study, or Contrast (exclude Other-only cases)
            allowed_cat_exists = (
                db.session.query(TestBookingDetails.id)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(
                    TestBookingDetails.booking_id == TestBooking.id,
                    func.lower(func.trim(Test_registration.category)).in_(("screening", "full study", "contrast")),
                )
                .exists()
            )
            query = query.filter(allowed_cat_exists)

            if start_utc and end_utc:
                effective_ts = func.coalesce(TestBooking.queued_at, TestBooking.create_at)
                date_filter = and_(effective_ts >= start_utc, effective_ts <= end_utc)
                query = query.filter(date_filter)

        if search_term:
            st_clean = str(search_term).strip().lstrip("#")
            conds = [
                TestBooking.patient_name.ilike(f"%{search_term}%"),
                TestBooking.mr_no.ilike(f"%{search_term}%"),
                TestBooking.contact_no.ilike(f"%{search_term}%"),
            ]
            if st_clean.isdigit():
                num_id = int(st_clean)
                conds.append(TestBooking.id == num_id)
                conds.append(TestBooking.transferred_from_booking_id == num_id)
            query = query.filter(or_(*conds))

        records = query.order_by(func.coalesce(TestBooking.queued_at, TestBooking.create_at).desc()).limit(150).all()

        # Batch-load test details for all bookings (avoids N+1)
        booking_ids = [b.id for b in records]
        tests_map = {}
        if booking_ids:
            test_rows = (db.session.query(
                    TestBookingDetails.booking_id,
                    Test_registration.test_name,
                    Test_registration.category,
                    TestBookingDetails.no_of_films
                )
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(booking_ids))
                .all())
            for tr in test_rows:
                tests_map.setdefault(tr.booking_id, []).append({
                    "test_name": tr.test_name,
                    "category": tr.category or "Other",
                    "films": tr.no_of_films or 0
                })

        # Assign fixed daily serial numbers (1, 2, 3...) per lab day (08:00 AM -> 04:00 AM local)
        from datetime import timedelta as _td
        from zoneinfo import ZoneInfo
        branch_obj = db.session.get(Branch, branch_id)
        tz_name = (branch_obj.timezone if branch_obj and branch_obj.timezone else "Asia/Karachi")
        try:
            _tz_local = ZoneInfo(tz_name)
        except Exception:
            _tz_local = ZoneInfo("Asia/Karachi")

        def _lab_day_key(dt_val):
            if not dt_val:
                return "unknown"
            dt_aware = dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=timezone.utc)
            loc = dt_aware.astimezone(_tz_local)
            ld = (loc - _td(days=1)).date() if loc.hour < 8 else loc.date()
            return ld.strftime("%Y-%m-%d")

        # When searching or deep-linking, rank against the branch's full Lab-Day queue so #serial stays accurate
        serial_source = records
        if (search_term or deep_link_id) and records:
            lab_dates_present = sorted({_lab_day_key(b.create_at) for b in records if b.create_at})
            if lab_dates_present:
                min_ld = datetime.strptime(lab_dates_present[0], "%Y-%m-%d").date()
                max_ld = datetime.strptime(lab_dates_present[-1], "%Y-%m-%d").date()
                span_start_utc = datetime(min_ld.year, min_ld.month, min_ld.day, 8, 0, 0, tzinfo=_tz_local).astimezone(timezone.utc)
                span_end_dt = max_ld + _td(days=1)
                span_end_utc = datetime(span_end_dt.year, span_end_dt.month, span_end_dt.day, 4, 0, 0, tzinfo=_tz_local).astimezone(timezone.utc)

                appt_f = or_(TestBooking.is_appointment == False, TestBooking.is_appointment.is_(None))
                q_f = or_(TestBooking.is_queued == True, TestBooking.is_queued.is_(None))
                not_tr_out = or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out.is_(None))
                cat_f = (
                    db.session.query(TestBookingDetails.id)
                    .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                    .filter(
                        TestBookingDetails.booking_id == TestBooking.id,
                        func.lower(func.trim(Test_registration.category)).in_(("screening", "full study", "contrast")),
                    )
                    .exists()
                )
                serial_source = (
                    db.session.query(TestBooking.id, TestBooking.create_at)
                    .filter(
                        TestBooking.branch_id == branch_id,
                        appt_f,
                        q_f,
                        not_tr_out,
                        cat_f,
                        TestBooking.create_at >= span_start_utc,
                        TestBooking.create_at <= span_end_utc,
                    )
                    .all()
                )

        # Sort ascending by create_at, id to assign stable daily queue serial numbers
        serial_by_id = {}
        lab_date_by_id = {}
        day_counters = {}
        for b_asc in sorted(serial_source, key=lambda x: ((x.create_at or datetime.min.replace(tzinfo=timezone.utc)), x.id)):
            ld_key = _lab_day_key(b_asc.create_at)
            day_counters[ld_key] = day_counters.get(ld_key, 0) + 1
            serial_by_id[b_asc.id] = day_counters[ld_key]
            lab_date_by_id[b_asc.id] = ld_key
        for b in records:
            if b.id not in lab_date_by_id:
                lab_date_by_id[b.id] = _lab_day_key(b.create_at)

        data = []
        for b in records:
            # Quick check if comments exist so UI can show an icon
            has_comments = False
            if b.technician_comments:
                try:
                    comments_data = json.loads(b.technician_comments) if isinstance(b.technician_comments, str) else b.technician_comments
                    has_comments = len(comments_data.get("comments", [])) > 0
                except:
                    pass

            disp_id = (
                b.transferred_from_booking_id
                if (b.is_transferred_in and b.transferred_from_booking_id)
                else b.id
            )
            data.append({
                "booking_id": b.id,
                "display_booking_id": disp_id,
                "queue_serial": serial_by_id.get(b.id),
                "lab_date": lab_date_by_id.get(b.id),
                "is_transferred_in": bool(b.is_transferred_in),
                "mr_no": b.mr_no,
                "patient_name": b.patient_name,
                "age": b.age,
                "age_unit": b.age_unit or "Years",
                "gender": b.gender,
                "contact_no": b.contact_no,
                "total_no_of_films_used": b.total_no_of_films_used or 0,
                "created_at": b.create_at.isoformat() if b.create_at else None,
                "booked_by": (b.booked_by_name or "Staff"),
                "booked_time": to_local(b.create_at, "%d-%b %I:%M %p") if b.create_at else None,
                "date": to_local(b.create_at, "%Y-%m-%d %I:%M:%S %p") if b.create_at else None,
                "tech_work_status": ("Attended" if (b.tech_work_status or "") in ("Done", "Attended") else "Waiting"),
                "tech_done_at": to_local(b.tech_done_at, "%d-%b %I:%M %p") if b.tech_done_at else None,
                "tech_done_by_name": (b.tech_done_by_name if (b.tech_work_status or "") in ("Done", "Attended") else None),
                "has_comments": has_comments,
                "tests": tests_map.get(b.id, []),
                "test_count": len(tests_map.get(b.id, []))
            })

        return {"data": data}, 200

    except Exception as e:
        print(f"Error fetching tech dashboard: {str(e)}")
        return {"error": "Failed to fetch patient records"}, 500


def get_booking_media_list(booking_id, branch_id):
    try:
        # Security: ensure booking belongs to user's branch
        booking = TestBooking.query.filter_by(id=booking_id, branch_id=branch_id).first()
        if not booking:
            return {"error": "Booking not found or access denied"}, 404
            
        media_records = TechnicianBookingMedia.query.filter_by(
            booking_id=booking_id, 
            is_active=True
        ).order_by(TechnicianBookingMedia.uploaded_at.desc()).all()
        
        data = [{
            "media_id": m.id,
            "file_url": m.file_url,
            "file_name": m.file_name,
            "file_mime_type": m.file_mime_type,
            "file_size_bytes": m.file_size_bytes,
            "uploaded_at": to_local(m.uploaded_at, "%Y-%m-%d %I:%M:%S %p") if m.uploaded_at else None,
            "uploaded_by": m.uploaded_by
        } for m in media_records]
        
        return {"media": data}, 200
        
    except Exception as e:
        print(f"Error [get_booking_media_list]: {str(e)}")
        return {"error": "Failed to retrieve media records"}, 500


def save_booking_media(booking_id, branch_id, media_data, user_id):
    try:
        booking = TestBooking.query.filter_by(id=booking_id, branch_id=branch_id).first()
        if not booking:
            return {"error": "Booking not found or access denied"}, 404

        new_media = TechnicianBookingMedia(
            booking_id=booking_id,
            file_url=media_data['file_url'],
            file_name=media_data['file_name'],
            file_mime_type=media_data['file_mime_type'],
            file_size_bytes=int(media_data['file_size_bytes']),
            uploaded_by=user_id
        )
        
        db.session.add(new_media)
        db.session.commit()
        
        return {"message": "Media successfully linked to patient", "media_id": new_media.id}, 201
        
    except Exception as e:
        db.session.rollback()
        print(f"Error [save_booking_media]: {str(e)}")
        return {"error": "Failed to save media to database"}, 500


def delete_booking_media(media_id, branch_id):
    try:
        # Join ensures a technician in Branch A cannot delete media from Branch B
        media = db.session.query(TechnicianBookingMedia).join(
            TestBooking, TechnicianBookingMedia.booking_id == TestBooking.id
        ).filter(
            TechnicianBookingMedia.id == media_id,
            TestBooking.branch_id == branch_id,
            TechnicianBookingMedia.is_active == True
        ).first()

        if not media:
            return {"error": "Media not found"}, 404

        # Soft delete for medical records compliance
        media.is_active = False
        db.session.commit()
        
        return {"message": "Media deleted successfully"}, 200
            
    except Exception as e:
        db.session.rollback()
        print(f"Error [delete_booking_media]: {str(e)}")
        return {"error": "Failed to delete media"}, 500
    
def get_paginated_chat_history(booking_id, page=1, per_page=20):
    """
    Fetches Chat UI history with proper pagination. 
    Returns oldest to newest for standard chat rendering.
    """
    try:
        # Query active chat logs with their user and attached media
        pagination = TechnicianChatLog.query.filter_by(
            booking_id=booking_id, 
            is_deleted=False
        ).order_by(TechnicianChatLog.created_at.desc()).paginate(
            page=page, per_page=per_page, error_out=False
        )

        chat_data = []
        # Reverse the list so the frontend renders top-to-bottom (oldest to newest in view)
        for log in reversed(pagination.items):
            # --- THE FIX: Bulletproof name extraction ---
            sender_name = "System"
            if log.user:
                sender_name = getattr(log.user, 'name', getattr(log.user, 'first_name', getattr(log.user, 'username', 'Technician')))

            media_items = []
            try:
                media_items = [{
                    "id": m.id,
                    "url": m.file_url,
                    "name": m.file_name,
                    "type": m.file_mime_type,
                    "size": m.file_size_bytes
                } for m in (log.media_attachments or []) if getattr(m, 'is_active', True)]
            except Exception as _med_err:
                print(f"Warning loading chat media for log {log.id}: {_med_err}")

            chat_data.append({
                "id": log.id,
                "user_id": log.user_id,
                "user_name": sender_name,
                "message": log.message,
                "created_at": log.created_at.isoformat() if log.created_at else None,
                "media": media_items
            })

        return {
            "messages": chat_data,
            "has_next": pagination.has_next,
            "has_prev": pagination.has_prev,
            "current_page": pagination.page,
            "total_pages": pagination.pages
        }, 200

    except Exception as e:
        db.session.rollback()
        print(f"Error [get_paginated_chat_history]: {str(e)}")
        # Graceful fallback to legacy TestBooking.technician_comments JSON
        try:
            bk = TestBooking.query.get(booking_id)
            fallback_msgs = []
            if bk and bk.technician_comments:
                parsed = json.loads(bk.technician_comments)
                raw_comments = parsed.get("comments", []) if isinstance(parsed, dict) else []
                for idx, c in enumerate(reversed(raw_comments)):
                    if isinstance(c, dict):
                        fallback_msgs.append({
                            "id": f"legacy-{idx}",
                            "user_id": c.get("user_id"),
                            "user_name": c.get("user_name") or "Technician",
                            "message": c.get("comment") or "",
                            "created_at": c.get("datetime"),
                            "media": []
                        })
            return {
                "messages": fallback_msgs,
                "has_next": False,
                "has_prev": False,
                "current_page": 1,
                "total_pages": 1
            }, 200
        except Exception:
            return {"error": "Failed to retrieve chat history"}, 500

def add_chat_message(booking_id, user_id, message_text, media_payloads=None, mark_done=True):
    """
    Unified entry point for Technician Comments.
    Handles the Chat Log, Media Pointers, Legacy Sync, and automatically moves
    a Preparing patient card to Done on Submit (without closing the open docket).
    """
    try:
        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found"}, 404

        # 1. Create the granular chat log
        new_chat = TechnicianChatLog(
            booking_id=booking_id,
            user_id=user_id,
            message=message_text
        )
        db.session.add(new_chat)
        db.session.flush() # Flush to get the new_chat.id for media linking

        # 2. Register Auto-Uploaded Media
        saved_file_names = []
        if media_payloads and isinstance(media_payloads, list):
            for media_data in media_payloads:
                new_media = TechnicianBookingMedia(
                    booking_id=booking_id,
                    file_url=media_data.get('file_url'),
                    file_name=media_data.get('file_name'),
                    file_mime_type=media_data.get('file_mime_type'),
                    file_size_bytes=media_data.get('file_size_bytes'),
                    uploaded_by=user_id,
                    chat_log_id=new_chat.id # Link directly to the chat bubble
                )
                db.session.add(new_media)
                saved_file_names.append(media_data.get('file_name'))

        # 3. Bulletproof Dual-Write to Legacy Field (Ensures Doctor View Never Breaks)
        user_record = User.query.get(user_id)
        
        # Safely extract name regardless of database schema (Fixes the 500 error)
        sender_name = getattr(user_record, 'name', getattr(user_record, 'first_name', getattr(user_record, 'username', 'Technician')))
        
        now_utc = datetime.now(timezone.utc)
        timestamp_str = to_local(now_utc, "%d-%b-%Y %H:%M:%S")
        legacy_append_str = f"\n\n[{timestamp_str}] {sender_name}: {message_text}"
        
        if saved_file_names:
            legacy_append_str += f" [Attachments: {', '.join(saved_file_names)}]"

        if booking.technician_comments:
            booking.technician_comments += legacy_append_str
        else:
            booking.technician_comments = legacy_append_str.strip()

        # 4. Auto-transition Waiting -> Attended ONLY when a technician submits
        from app.models.role import Role
        sender_role = ""
        if user_record and getattr(user_record, "role_id", None):
            r_obj = Role.query.get(user_record.role_id)
            sender_role = (r_obj.role or "").strip().lower() if r_obj else ""

        transitioned = False
        if mark_done and sender_role == "techician" and (booking.tech_work_status or "Preparing") not in ("Done", "Attended"):
            booking.tech_work_status = "Done"
            booking.tech_done_at = now_utc
            booking.tech_done_by = user_id
            transitioned = True

        db.session.commit()
        final_ui_status = "Attended" if (booking.tech_work_status or "") in ("Done", "Attended") else "Waiting"
        return {
            "message": "Submitted and moved to Attended" if transitioned else "Comment saved",
            "chat_id": new_chat.id,
            "tech_work_status": final_ui_status,
            "tech_done_at": to_local(booking.tech_done_at, "%d-%b %I:%M %p") if booking.tech_done_at else None,
        }, 201

    except Exception as e:
        db.session.rollback()
        print(f"Error [add_chat_message]: {str(e)}")
        return {"error": "Failed to add chat message"}, 500


def update_technician_work_status_service(booking_id, new_status, user_id, user_role=None, branch_id=None):
    """Explicitly moves a patient booking between 'Waiting' and 'Attended' on the Technician Portal."""
    try:
        clean_status = str(new_status or "").strip().capitalize()
        if clean_status == "Preparing":
            clean_status = "Waiting"
        elif clean_status == "Done":
            clean_status = "Attended"
        if clean_status not in ("Waiting", "Attended"):
            return {"error": "Status must be 'Waiting' or 'Attended'."}, 400

        booking = TestBooking.query.filter_by(id=booking_id).with_for_update().first()
        if not booking:
            return {"error": "Booking not found."}, 404

        if (user_role or "").lower() != "admin" and branch_id and int(booking.branch_id) != int(branch_id):
            return {"error": "Access denied for this branch booking."}, 403

        now_utc = datetime.now(timezone.utc)
        booking.tech_work_status = "Done" if clean_status == "Attended" else "Preparing"
        if clean_status == "Attended":
            booking.tech_done_at = now_utc
            booking.tech_done_by = user_id
        else:
            booking.tech_done_at = None
            booking.tech_done_by = None

        db.session.add(booking)
        db.session.commit()
        actor = db.session.get(User, user_id) if (clean_status == "Attended" and user_id) else None
        return {
            "message": f"Booking #{booking.display_id} moved to {clean_status}.",
            "booking_id": booking.id,
            "tech_work_status": clean_status,
            "tech_done_at": to_local(booking.tech_done_at, "%d-%b %I:%M %p") if booking.tech_done_at else None,
            "tech_done_by_name": (actor.name if actor else None),
        }, 200
    except Exception as e:
        db.session.rollback()
        print(f"Error [update_technician_work_status_service]: {str(e)}")
        return {"error": str(e)}, 500


def get_appointments_and_transfers_service(branch_id=None, user_role=None, filter_type='All', from_date=None, to_date=None, search_term=None):
    """
    Returns TestBooking records where is_appointment == True OR is_transferred_in == True,
    or BookingTransferLog records when filter_type is 'TransferredOut'.
    Filters:
      - filter_type: 'Appointment', 'Transferred', 'TransferredOut', 'All'
      - from_date / to_date: ISO date strings using get_lab_date_bounds
      - branch_id: scoped to user's branch for non-admins; admin can filter or view all
      - search_term: patient name / MR No / contact no
    Each row includes a resolved 'type' field: 'Appointment', 'Transferred In', 'Transferred Out', or 'both'.
    """
    try:
        from app.models.test_booking import BookingRefundLog, RefundApprovalRequest, DeletedBookingLog
        start_utc = None
        end_utc = None

        if from_date and to_date:
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, branch_id if branch_id else None)
        elif from_date or to_date:
            raise BadRequest("Both from_date and to_date are required for date filtering.")

        t_clean = (filter_type or "").strip().lower()

        def _fetch_transferred_out():
            DestBranch = aliased(Branch)
            q_out = (
                db.session.query(
                    BookingTransferLog.id.label("log_id"),
                    BookingTransferLog.new_booking_id,
                    BookingTransferLog.old_booking_id,
                    BookingTransferLog.patient_name,
                    BookingTransferLog.mr_no,
                    BookingTransferLog.transferred_cash_held,
                    BookingTransferLog.reason,
                    BookingTransferLog.transferred_at,
                    BookingTransferLog.from_branch_id,
                    BookingTransferLog.to_branch_id,
                    DestBranch.branch_name.label("to_branch_name"),
                    User.name.label("transferred_by_name"),
                    TestBooking.total_amount,
                    TestBooking.paid_amount,
                    TestBooking.due_amount,
                    TestBooking.discount_type,
                    TestBooking.discount_value,
                    TestBooking.net_receivable,
                    TestBooking.contact_no,
                    TestBooking.gender,
                    TestBooking.age,
                    TestBooking.age_unit,
                )
                .outerjoin(DestBranch, DestBranch.id == BookingTransferLog.to_branch_id)
                .outerjoin(User, User.id == BookingTransferLog.transferred_by_user_id)
                .outerjoin(TestBooking, TestBooking.id == BookingTransferLog.new_booking_id)
                .order_by(BookingTransferLog.transferred_at.desc())
            )

            # Branch scoping: source = current branch
            if user_role != "admin":
                if branch_id:
                    q_out = q_out.filter(BookingTransferLog.from_branch_id == int(branch_id))
            else:
                if branch_id and str(branch_id).lower() not in ("all", "", "none"):
                    q_out = q_out.filter(BookingTransferLog.from_branch_id == int(branch_id))

            # Date bounds (using get_lab_date_bounds)
            if start_utc and end_utc:
                q_out = q_out.filter(
                    BookingTransferLog.transferred_at >= start_utc,
                    BookingTransferLog.transferred_at <= end_utc
                )

            # Search filter
            if search_term and search_term.strip():
                raw_s = search_term.strip()
                s = f"%{raw_s}%"
                conds = [
                    BookingTransferLog.patient_name.ilike(s),
                    BookingTransferLog.mr_no.ilike(s),
                    TestBooking.contact_no.ilike(s)
                ]
                if raw_s.lstrip("#").isdigit():
                    num_id = int(raw_s.lstrip("#"))
                    conds.append(BookingTransferLog.old_booking_id == num_id)
                    conds.append(BookingTransferLog.new_booking_id == num_id)
                q_out = q_out.filter(or_(*conds))

            out_rows = q_out.all()

            # Preload Refund logs, Pending Refund Approval Requests, and Deleted logs (zero N+1)
            out_bid_set = set()
            for r in out_rows:
                if r.old_booking_id:
                    out_bid_set.add(r.old_booking_id)
                if r.new_booking_id:
                    out_bid_set.add(r.new_booking_id)

            refund_by_bid = {}
            pending_req_by_bid = {}
            deleted_by_bid = {}
            if out_bid_set:
                br_name_map = {b.id: b.branch_name for b in Branch.query.all()}
                user_name_map = {u.id: u.name for u in User.query.all()}

                rlogs = BookingRefundLog.query.filter(
                    or_(
                        BookingRefundLog.booking_id.in_(out_bid_set),
                        BookingRefundLog.linked_booking_id.in_(out_bid_set),
                        BookingRefundLog.origin_booking_id.in_(out_bid_set),
                        BookingRefundLog.dest_booking_id.in_(out_bid_set),
                    )
                ).all()
                for rl in rlogs:
                    appr_src = (rl.approval_source or "").strip()
                    if appr_src == "Pending Admin Review":
                        review_status = "Pending"
                        reviewer_name = ""
                    elif appr_src == "Admin Flagged":
                        review_status = "Flagged"
                        reviewer_name = user_name_map.get(rl.approved_by_user_id, "Admin")
                    else:
                        review_status = "Approved"
                        reviewer_name = user_name_map.get(rl.approved_by_user_id, "Admin")

                    r_payload = {
                        "status": "Refunded",
                        "refund_amount": float(rl.refund_amount or 0),
                        "total_amount": float(rl.total_amount) if rl.total_amount is not None else float(rl.refund_amount or 0),
                        "discount_amount": float(rl.discount_amount or 0),
                        "contact_no": rl.contact_no or "",
                        "tests_summary": rl.tests_summary or "",
                        "referred_dr": rl.referred_dr_name or "Self",
                        "refunded_by": user_name_map.get(rl.initiated_by_user_id, "Staff"),
                        "refunded_at": to_local(rl.created_at, "%d-%b-%Y %I:%M:%S %p") if rl.created_at else "—",
                        "approved_by": user_name_map.get(rl.approved_by_user_id, "Admin"),
                        "review_status": review_status,
                        "reviewer_name": reviewer_name,
                        "approval_source": appr_src or "Admin PIN",
                        "refunding_branch": br_name_map.get(rl.branch_id, f"Branch #{rl.branch_id}"),
                        "reason": rl.reason or "",
                    }
                    for bid_k in (rl.booking_id, rl.linked_booking_id, rl.origin_booking_id, rl.dest_booking_id):
                        if bid_k:
                            refund_by_bid[bid_k] = r_payload

                preqs = RefundApprovalRequest.query.filter(
                    RefundApprovalRequest.status == "Pending",
                    or_(
                        RefundApprovalRequest.booking_id.in_(out_bid_set),
                        RefundApprovalRequest.linked_booking_id.in_(out_bid_set),
                    )
                ).all()
                for pq in preqs:
                    p_payload = {
                        "status": "PendingApproval",
                        "request_id": pq.id,
                        "refund_amount": float(pq.refund_amount or 0),
                        "requested_by": user_name_map.get(pq.requested_by, "Staff"),
                        "requested_at": to_local(pq.requested_at, "%d-%b-%Y %I:%M:%S %p") if pq.requested_at else "—",
                        "refunding_branch": br_name_map.get(pq.branch_id, f"Branch #{pq.branch_id}"),
                        "reason": pq.reason or "",
                    }
                    for bid_k in (pq.booking_id, pq.linked_booking_id):
                        if bid_k:
                            pending_req_by_bid[bid_k] = p_payload

                dlogs = DeletedBookingLog.query.filter(
                    or_(
                        DeletedBookingLog.booking_id.in_(out_bid_set),
                        DeletedBookingLog.linked_booking_id.in_(out_bid_set),
                    )
                ).all()
                for dl in dlogs:
                    d_payload = {
                        "status": "Deleted",
                        "total_amount": float(dl.total_amount or 0),
                        "paid_amount": float(dl.paid_amount or 0),
                        "due_amount": float(dl.due_amount or 0),
                        "contact_no": dl.contact_no or "",
                        "deleted_by": dl.deleted_by_name or "Admin",
                        "deleted_at": to_local(dl.deleted_at, "%d-%b-%Y %I:%M:%S %p") if dl.deleted_at else "—",
                        "reason": dl.reason or "",
                    }
                    for bid_k in (dl.booking_id, dl.linked_booking_id):
                        if bid_k:
                            deleted_by_bid[bid_k] = d_payload

            out_results = []
            for r in out_rows:
                due_val = float(r.due_amount or 0)
                paid_val = float(r.paid_amount or 0)
                total_val = float(r.total_amount) if getattr(r, 'total_amount', None) is not None else float((r.net_receivable or 0) + (r.discount_value or 0))
                contact_val = r.contact_no or ""
                disc_val = float(r.discount_value or 0)
                net_val = float(r.net_receivable or 0)
                ref_dr_val = "Self"

                r_info = refund_by_bid.get(r.old_booking_id) or refund_by_bid.get(r.new_booking_id)
                p_info = None if r_info else (pending_req_by_bid.get(r.old_booking_id) or pending_req_by_bid.get(r.new_booking_id))
                d_info = None if (r_info or r.total_amount is not None) else (deleted_by_bid.get(r.old_booking_id) or deleted_by_bid.get(r.new_booking_id))

                is_refunded = bool(r_info)
                is_deleted = bool(d_info)
                refund_info = r_info or p_info

                if is_refunded:
                    status = "Refunded"
                    total_val = r_info["total_amount"]
                    disc_val = r_info["discount_amount"]
                    net_val = max(0.0, total_val - disc_val)
                    paid_val = 0.0
                    due_val = 0.0
                    if not contact_val:
                        contact_val = r_info.get("contact_no", "")
                    if r_info.get("referred_dr"):
                        ref_dr_val = r_info["referred_dr"]
                elif is_deleted:
                    status = "Deleted"
                    total_val = d_info["total_amount"]
                    paid_val = d_info["paid_amount"]
                    due_val = d_info["due_amount"]
                    if not contact_val:
                        contact_val = d_info.get("contact_no", "")
                elif due_val <= 0 and total_val > 0:
                    status = "Paid"
                elif paid_val > 0:
                    status = "Partial"
                else:
                    status = "Unpaid"

                transfer_log = {
                    "log_id": r.log_id,
                    "from_branch_id": r.from_branch_id,
                    "to_branch_id": r.to_branch_id,
                    "to_branch_name": r.to_branch_name or f"Branch #{r.to_branch_id}",
                    "transferred_at": to_local(r.transferred_at, "%Y-%m-%d %H:%M:%S") if r.transferred_at else None,
                    "reason": r.reason,
                    "cash_held": float(r.transferred_cash_held or 0)
                }

                out_results.append({
                    "booking_id": r.new_booking_id or r.old_booking_id or r.log_id,
                    "display_booking_id": r.old_booking_id or r.new_booking_id or r.log_id,
                    "mr_no": r.mr_no,
                    "patient_name": r.patient_name,
                    "contact_no": contact_val,
                    "gender": r.gender or "",
                    "age": r.age,
                    "age_unit": r.age_unit or "Years",
                    "referred_dr": ref_dr_val,
                    "branch_id": r.to_branch_id,
                    "branch_name": r.to_branch_name or f"Branch #{r.to_branch_id}",
                    "is_appointment": False,
                    "is_transferred_in": False,
                    "is_transferred_out": True,
                    "is_refunded": is_refunded,
                    "is_deleted": is_deleted,
                    "refund_info": refund_info,
                    "deleted_info": d_info,
                    "type": "Transferred Out",
                    "date": to_local(r.transferred_at, "%d-%b-%Y") if r.transferred_at else "",
                    "time": to_local(r.transferred_at, "%I:%M:%S %p") if r.transferred_at else "",
                    "datetime": to_local(r.transferred_at, "%d-%b-%Y %I:%M:%S %p") if r.transferred_at else "",
                    "created_at": to_local(r.transferred_at, "%d-%b-%Y %I:%M:%S %p") if r.transferred_at else "",
                    "created_by": r.transferred_by_name or "",
                    "transferred_by": r.transferred_by_name or "",
                    "transferred_date": to_local(r.transferred_at, "%d-%b-%Y") if r.transferred_at else "",
                    "transferred_time": to_local(r.transferred_at, "%I:%M:%S %p") if r.transferred_at else "",
                    "transferred_sort_ts": r.transferred_at.isoformat() if r.transferred_at else "",
                    "total_amount": total_val,
                    "paid_amount": paid_val,
                    "due_amount": due_val,
                    "discount_type": r.discount_type or ("Flat" if disc_val > 0 else "None"),
                    "discount_value": disc_val,
                    "net_receivable": net_val,
                    "status": status,
                    "test_booking_details": [],
                    "transfer_log": transfer_log,
                    "sort_ts": r.transferred_at.isoformat() if r.transferred_at else "",
                    "_sort_ts": r.transferred_at.isoformat() if r.transferred_at else ""
                })
            return out_results

        # Handle Transferred Out tab (source = this branch, transferred to another branch)
        if t_clean in ("transferredout", "transferred out", "transferred_out"):
            out_items = _fetch_transferred_out()
            for item in out_items:
                item.pop("_sort_ts", None)
            return out_items, 200

        query = (
            db.session.query(
                TestBooking.id,
                TestBooking.patient_name,
                TestBooking.mr_no,
                TestBooking.contact_no,
                TestBooking.gender,
                TestBooking.age,
                TestBooking.age_unit,
                Referred.name.label("referred_dr"),
                TestBooking.net_receivable,
                TestBooking.total_amount,
                TestBooking.discount_value,
                TestBooking.discount_type,
                TestBooking.is_transferred_in,
                TestBooking.transferred_from_booking_id,
                TestBooking.is_appointment,
                TestBooking.is_queued,
                TestBooking.queued_at,
                TestBooking.paid_amount,
                TestBooking.due_amount,
                TestBooking.create_at,
                TestBooking.update_at,
                TestBooking.branch_id,
                Branch.branch_name.label("branch_name"),
                User.name.label("created_by_name"),
                func.json_agg(
                    func.json_build_object(
                        'id', Test_registration.id,
                        'test_name', Test_registration.test_name,
                        'film_issued', TestBookingDetails.film_issued,
                        'no_of_films', TestBookingDetails.no_of_films
                    )
                ).label("test_booking_details")
            )
            .outerjoin(TestBookingDetails, TestBookingDetails.booking_id == TestBooking.id)
            .outerjoin(Test_registration, Test_registration.id == TestBookingDetails.test_id)
            .outerjoin(Referred, and_(Referred.id == TestBooking.referred_dr, Referred.is_doctor == True))
            .outerjoin(Branch, Branch.id == TestBooking.branch_id)
            .outerjoin(User, User.id == TestBooking.create_by)
            .group_by(
                TestBooking.id,
                Branch.branch_name,
                User.name,
                Referred.name
            )
        )

        # 1. Type filter (exclude transferred-out appointments from active Appointments & All base query; they appear cleanly under Transferred Out)
        t_clean = (filter_type or "").strip().lower()
        not_tr_out = or_(TestBooking.is_transferred_out == False, TestBooking.is_transferred_out.is_(None))
        if t_clean == "appointment":
            query = query.filter(TestBooking.is_appointment == True, not_tr_out)
        elif t_clean in ("transferred", "transferred in", "transfer"):
            query = query.filter(TestBooking.is_transferred_in == True)
        else:
            query = query.filter(or_(and_(TestBooking.is_appointment == True, not_tr_out), TestBooking.is_transferred_in == True))

        # 2. Branch scoping
        if user_role != "admin":
            if branch_id:
                query = query.filter(TestBooking.branch_id == branch_id)
        else:
            if branch_id and str(branch_id).lower() not in ("all", "", "none"):
                query = query.filter(TestBooking.branch_id == int(branch_id))

        # 3. Date bounds (using get_lab_date_bounds pattern from get_all_test_bookings)
        if start_utc and end_utc:
            query = query.filter(
                and_(
                    TestBooking.create_at >= start_utc,
                    TestBooking.create_at <= end_utc
                )
            )

        # 4. Search filter
        if search_term and search_term.strip():
            raw_s = search_term.strip()
            s = f"%{raw_s}%"
            conds = [
                TestBooking.patient_name.ilike(s),
                TestBooking.mr_no.ilike(s),
                TestBooking.contact_no.ilike(s)
            ]
            if raw_s.lstrip("#").isdigit():
                num_id = int(raw_s.lstrip("#"))
                conds.append(TestBooking.id == num_id)
                conds.append(TestBooking.transferred_from_booking_id == num_id)
            query = query.filter(or_(*conds))

        query = query.order_by(TestBooking.create_at.desc())
        rows = query.all()

        # Check Pending Refund Approval Requests for active bookings (zero N+1)
        active_bid_set = set()
        for r in rows:
            active_bid_set.add(r.id)
            if r.transferred_from_booking_id:
                active_bid_set.add(r.transferred_from_booking_id)
        active_pending_refund_map = {}
        if active_bid_set:
            _br_map_act = {b.id: b.branch_name for b in Branch.query.all()}
            _u_map_act = {u.id: u.name for u in User.query.all()}
            _preqs_act = RefundApprovalRequest.query.filter(
                RefundApprovalRequest.status == "Pending",
                or_(
                    RefundApprovalRequest.booking_id.in_(active_bid_set),
                    RefundApprovalRequest.linked_booking_id.in_(active_bid_set),
                )
            ).all()
            for pq in _preqs_act:
                p_info = {
                    "status": "PendingApproval",
                    "request_id": pq.id,
                    "refund_amount": float(pq.refund_amount or 0),
                    "requested_by": _u_map_act.get(pq.requested_by, "Staff"),
                    "requested_at": to_local(pq.requested_at, "%d-%b-%Y %I:%M:%S %p") if pq.requested_at else "—",
                    "refunding_branch": _br_map_act.get(pq.branch_id, f"Branch #{pq.branch_id}"),
                    "reason": pq.reason or "",
                }
                for bk_k in (pq.booking_id, pq.linked_booking_id):
                    if bk_k:
                        active_pending_refund_map[bk_k] = p_info

        _user_name_map_tr = {u.id: u.name for u in User.query.all()} if any(r.is_transferred_in for r in rows) else {}
        results = []
        for r in rows:
            # Resolved type: 'both', 'Appointment', or 'Transferred In'
            if r.is_appointment and r.is_transferred_in:
                resolved_type = "both"
            elif r.is_appointment:
                resolved_type = "Appointment"
            elif r.is_transferred_in:
                resolved_type = "Transferred In"
            else:
                resolved_type = "Normal"

            due_val = float(r.due_amount or 0)
            paid_val = float(r.paid_amount or 0)
            total_val = float(r.total_amount) if getattr(r, 'total_amount', None) is not None else float((r.net_receivable or 0) + (r.discount_value or 0))

            if due_val <= 0:
                status = "Paid"
            elif paid_val > 0:
                status = "Partial"
            else:
                status = "Unpaid"

            transfer_log = None
            transferred_by_name = ""
            transferred_date_str = ""
            transferred_time_str = ""
            transferred_sort_ts = ""
            orig_bid = r.transferred_from_booking_id if r.is_transferred_in else None
            if r.is_transferred_in:
                log = BookingTransferLog.query.filter_by(new_booking_id=r.id).first()
                if log:
                    if not orig_bid and log.old_booking_id:
                        orig_bid = log.old_booking_id
                    from_branch = Branch.query.get(log.from_branch_id) if log.from_branch_id else None
                    transferred_by_name = _user_name_map_tr.get(log.transferred_by_user_id, "") if log.transferred_by_user_id else ""
                    transferred_date_str = to_local(log.transferred_at, "%d-%b-%Y") if log.transferred_at else ""
                    transferred_time_str = to_local(log.transferred_at, "%I:%M:%S %p") if log.transferred_at else ""
                    transferred_sort_ts = log.transferred_at.isoformat() if log.transferred_at else ""
                    transfer_log = {
                        "log_id": log.id,
                        "from_branch_id": log.from_branch_id,
                        "from_branch_name": from_branch.branch_name if from_branch else f"Branch #{log.from_branch_id}",
                        "transferred_at": to_local(log.transferred_at, "%d-%b-%Y %I:%M:%S %p") if log.transferred_at else None,
                        "reason": log.reason,
                        "cash_held": float(log.transferred_cash_held or 0)
                    }

            films_to_deduct = 0
            if isinstance(r.test_booking_details, list):
                films_to_deduct = sum(int(t.get("no_of_films") or 0) for t in r.test_booking_details if isinstance(t, dict))

            results.append({
                "booking_id": r.id,
                "display_booking_id": orig_bid or r.id,
                "mr_no": r.mr_no,
                "patient_name": r.patient_name,
                "contact_no": r.contact_no or "",
                "gender": r.gender or "",
                "age": r.age,
                "age_unit": r.age_unit or "Years",
                "referred_dr": r.referred_dr or "Self",
                "branch_id": r.branch_id,
                "branch_name": r.branch_name or "N/A",
                "is_appointment": bool(r.is_appointment),
                "is_transferred_in": bool(r.is_transferred_in),
                "is_queued": bool(True if r.is_queued is None else r.is_queued),
                "queued_at": to_local(r.queued_at, "%Y-%m-%d %I:%M:%S %p") if r.queued_at else None,
                "films_to_deduct": films_to_deduct,
                "is_refunded": False,
                "is_deleted": False,
                "refund_info": active_pending_refund_map.get(r.id) or (active_pending_refund_map.get(orig_bid) if orig_bid else None),
                "type": resolved_type,
                "date": to_local(r.create_at, "%d-%b-%Y") if r.create_at else "",
                "time": to_local(r.create_at, "%I:%M:%S %p") if r.create_at else "",
                "datetime": to_local(r.create_at, "%d-%b-%Y %I:%M:%S %p") if r.create_at else "",
                "created_at": to_local(r.create_at, "%d-%b-%Y %I:%M:%S %p") if r.create_at else "",
                "transferred_by": transferred_by_name,
                "transferred_date": transferred_date_str,
                "transferred_time": transferred_time_str,
                "transferred_sort_ts": transferred_sort_ts,
                "total_amount": total_val,
                "paid_amount": paid_val,
                "due_amount": due_val,
                "discount_type": r.discount_type or "None",
                "discount_value": float(r.discount_value or 0),
                "net_receivable": float(r.net_receivable or 0),
                "status": status,
                "test_booking_details": r.test_booking_details,
                "transfer_log": transfer_log,
                "created_by": r.created_by_name or "",
                "sort_ts": r.create_at.isoformat() if r.create_at else "",
                "_sort_ts": r.create_at.isoformat() if r.create_at else ""
            })

        # When 'All' is selected, include Transferred Out records as well so All = Appointments + Transferred In + Transferred Out
        if t_clean in ("", "all"):
            results.extend(_fetch_transferred_out())
            results.sort(key=lambda x: x.get("_sort_ts", ""), reverse=True)

        for item in results:
            item.pop("_sort_ts", None)

        return results, 200

    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500
    except BadRequest as e:
        return {"error": str(e)}, 400
    except Exception as e:
        return {"error": str(e)}, 500
# ---------------------------------------------------------------------------
# get_full_booking_details — read-only full detail fetch for the modal
# ---------------------------------------------------------------------------
def get_full_booking_details(booking_id, user_role, branch_id):
    """
    Aggregate all booking data for the Full Booking Details modal & print view.

    Cross-branch aware:
      - If the booking is part of a transferred pair (Origin <-> Destination),
        resolves both linked booking IDs and aggregates payments, film toggles,
        film usage, doctor reporting, referral shares, comments, chat, remote
        refund requests, and inter-branch settlements into one unified
        chronological `activity_timeline` so neither Origin nor Destination
        ever shows missing data.

    Branch scoping:
      - admin -> sees any booking
      - staff / techician / doctor -> only their branch OR any booking that
        appears in BookingTransferLog / linked transfer columns for their branch.
    """
    try:
        from app.models.test_booking import (
            FilmIssueLog,
            RefundApprovalRequest,
            InterBranchSettlement,
            BookingRefundLog,
            DeletedBookingLog,
        )
        from app.models.expenses import Expenses

        # --- 1. Core booking row (with transfer counterpart & archived refund/delete fallback) ---
        booking = TestBooking.query.get(booking_id)
        tlog_fb = None
        if not booking:
            tlog_fb = BookingTransferLog.query.filter(
                or_(
                    BookingTransferLog.old_booking_id == booking_id,
                    BookingTransferLog.new_booking_id == booking_id,
                )
            ).first()
            if tlog_fb:
                alt_id = tlog_fb.old_booking_id if tlog_fb.new_booking_id == booking_id else tlog_fb.new_booking_id
                if alt_id:
                    booking = TestBooking.query.get(alt_id)
                    if booking:
                        booking_id = booking.id

        if not booking:
            # Check archived BookingRefundLog first, then DeletedBookingLog
            cand_ids = {booking_id}
            if tlog_fb:
                if tlog_fb.old_booking_id:
                    cand_ids.add(tlog_fb.old_booking_id)
                if tlog_fb.new_booking_id:
                    cand_ids.add(tlog_fb.new_booking_id)

            all_branches = {b.id: b.branch_name for b in Branch.query.all()}
            def _short_b(bid):
                nm = all_branches.get(bid, f"Branch #{bid}") if bid else "—"
                return nm.replace(" Branch", "") if nm else "—"

            rlog = BookingRefundLog.query.filter(
                or_(
                    BookingRefundLog.booking_id.in_(cand_ids),
                    BookingRefundLog.linked_booking_id.in_(cand_ids),
                    BookingRefundLog.origin_booking_id.in_(cand_ids),
                    BookingRefundLog.dest_booking_id.in_(cand_ids),
                )
            ).order_by(BookingRefundLog.created_at.desc()).first()

            if rlog:
                init_u = User.query.get(rlog.initiated_by_user_id) if rlog.initiated_by_user_id else None
                appr_u = User.query.get(rlog.approved_by_user_id) if rlog.approved_by_user_id else None
                refunding_br_name = all_branches.get(rlog.branch_id, f"Branch #{rlog.branch_id}")
                orig_br_id = rlog.origin_branch_id or (tlog_fb.from_branch_id if tlog_fb else rlog.branch_id)
                dest_br_id = rlog.dest_branch_id or (tlog_fb.to_branch_id if tlog_fb else rlog.branch_id)
                disp_id = rlog.origin_booking_id or (tlog_fb.old_booking_id if tlog_fb else None) or rlog.booking_id
                tot_amt = float(rlog.total_amount) if rlog.total_amount is not None else float(rlog.refund_amount or 0)
                disc_amt = float(rlog.discount_amount or 0)
                net_amt = max(0.0, tot_amt - disc_amt)
                ref_amt = float(rlog.refund_amount or 0)

                parsed_tests = []
                if rlog.tests_summary:
                    for tname in [x.strip() for x in str(rlog.tests_summary).split(",") if x.strip()]:
                        parsed_tests.append({
                            "test_id": None,
                            "test_name": tname,
                            "amount": 0.0,
                            "quantity": 1,
                            "no_of_films": 0,
                            "film_issued": False,
                        })

                arch_timeline = []
                def _arch_ev(dt_obj, cat, title, actor="—", br="", detail="", color="primary", icon="bi-circle-fill"):
                    sort_k = dt_obj.isoformat() if dt_obj else "9999-12-31T23:59:59"
                    arch_timeline.append({
                        "_sort_ts": sort_k,
                        "timestamp": to_local(dt_obj, "%d %b %Y %I:%M:%S %p") if dt_obj else "—",
                        "category": cat,
                        "title": title,
                        "actor": actor or "—",
                        "branch": br or "",
                        "detail": detail or "",
                        "color": color,
                        "icon": icon,
                    })

                if rlog.booking_created_at:
                    _arch_ev(
                        rlog.booking_created_at,
                        "Booking",
                        f"Booking Created (#{disp_id})",
                        actor=rlog.booking_created_by_name or "Staff",
                        br=_short_b(orig_br_id),
                        detail=f"Tests: {rlog.tests_summary or '—'} | Total: Rs. {tot_amt:,.0f}",
                        color="primary",
                        icon="bi-plus-circle-fill",
                    )

                transfer_log_dict = None
                if tlog_fb:
                    tby = User.query.get(tlog_fb.transferred_by_user_id) if tlog_fb.transferred_by_user_id else None
                    transfer_log_dict = {
                        "from_branch_name": all_branches.get(tlog_fb.from_branch_id, f"Branch #{tlog_fb.from_branch_id}"),
                        "to_branch_name": all_branches.get(tlog_fb.to_branch_id, f"Branch #{tlog_fb.to_branch_id}"),
                        "transferred_by_name": tby.name if tby else "—",
                        "transferred_at": to_local(tlog_fb.transferred_at, "%d %b %Y %I:%M:%S %p") if tlog_fb.transferred_at else "—",
                        "cash_held": float(tlog_fb.transferred_cash_held or 0),
                        "reason": tlog_fb.reason,
                        "old_booking_id": tlog_fb.old_booking_id,
                        "new_booking_id": tlog_fb.new_booking_id,
                    }
                    _arch_ev(
                        tlog_fb.transferred_at,
                        "Transfer",
                        f"Transferred: {_short_b(tlog_fb.from_branch_id)} -> {_short_b(tlog_fb.to_branch_id)} (Booking #{tlog_fb.old_booking_id})",
                        actor=tby.name if tby else "Staff",
                        br=_short_b(tlog_fb.from_branch_id),
                        detail=f"Cash held: Rs. {float(tlog_fb.transferred_cash_held or 0):,.0f}" + (f" | Reason: {tlog_fb.reason}" if tlog_fb.reason else ""),
                        color="warning",
                        icon="bi-arrow-left-right",
                    )

                rr_arch = RefundApprovalRequest.query.filter(
                    or_(
                        RefundApprovalRequest.booking_id.in_(cand_ids),
                        RefundApprovalRequest.linked_booking_id.in_(cand_ids),
                    )
                ).order_by(RefundApprovalRequest.requested_at.asc()).all()
                for rr in rr_arch:
                    rq_u = User.query.get(rr.requested_by) if rr.requested_by else None
                    rv_u = User.query.get(rr.reviewed_by) if rr.reviewed_by else None
                    _arch_ev(
                        rr.requested_at,
                        "Refund Request",
                        f"Refund Approval Requested (REQ-{rr.id}: Rs. {float(rr.refund_amount or 0):,.0f}) — {rr.status}",
                        actor=rq_u.name if rq_u else "Staff",
                        br=_short_b(rr.branch_id),
                        detail=f"Reason: {rr.reason}" + (f" | Reviewed by {rv_u.name}" if rv_u else ""),
                        color="warning" if rr.status == "Pending" else ("success" if rr.status == "Approved" else "danger"),
                        icon="bi-shield-exclamation",
                    )

                _arch_ev(
                    rlog.created_at,
                    "Refunded",
                    f"Case Refunded (Rs. {ref_amt:,.0f}) — Approved by {appr_u.name if appr_u else 'Admin'} ({rlog.approval_source or 'Admin PIN'})",
                    actor=init_u.name if init_u else "Staff",
                    br=_short_b(rlog.branch_id),
                    detail=rlog.reason or "Full refund processed",
                    color="danger",
                    icon="bi-arrow-counterclockwise",
                )

                arch_timeline.sort(key=lambda e: e["_sort_ts"])
                activity_timeline = [{k: v for k, v in ev.items() if k != "_sort_ts"} for ev in arch_timeline]

                return {
                    "booking_id": rlog.booking_id,
                    "display_booking_id": disp_id,
                    "linked_booking_id": rlog.linked_booking_id,
                    "mr_no": rlog.mr_no,
                    "patient_name": rlog.patient_name,
                    "gender": None,
                    "age": None,
                    "age_unit": "Years",
                    "contact_no": rlog.contact_no,
                    "branch_id": rlog.branch_id,
                    "branch_name": refunding_br_name,
                    "is_appointment": False,
                    "is_transferred_in": bool(rlog.is_transferred and rlog.dest_branch_id == branch_id),
                    "is_transferred_out": bool(rlog.is_transferred and rlog.origin_branch_id == branch_id),
                    "is_refunded": True,
                    "is_deleted": False,
                    "refund_info": {
                        "status": "Refunded",
                        "refund_amount": ref_amt,
                        "refunded_by": init_u.name if init_u else "Staff",
                        "refunded_at": to_local(rlog.created_at, "%d %b %Y %I:%M:%S %p") if rlog.created_at else "—",
                        "approved_by": appr_u.name if appr_u else "Admin",
                        "approval_source": rlog.approval_source or "Admin PIN",
                        "refunding_branch": refunding_br_name,
                        "reason": rlog.reason or "",
                    },
                    "created_at": to_local(rlog.booking_created_at, "%d %b %Y %I:%M:%S %p") if rlog.booking_created_at else "—",
                    "created_by_name": rlog.booking_created_by_name or "—",
                    "updated_at": to_local(rlog.created_at, "%d %b %Y %I:%M:%S %p") if rlog.created_at else None,
                    "updated_by_name": init_u.name if init_u else None,
                    "referred_dr_name": rlog.referred_dr_name or "—",
                    "referred_dr_contact": None,
                    "referred_non_dr_name": "—",
                    "referred_non_dr_contact": None,
                    "give_share_to_name": "—",
                    "referral_share": None,
                    "referral_shares": [],
                    "total_amount": tot_amt,
                    "discount_type": "Flat" if disc_amt > 0 else "None",
                    "discount_value": disc_amt,
                    "net_receivable": net_amt,
                    "paid_amount": 0.0,
                    "due_amount": 0.0,
                    "origin_cash_paid": 0.0,
                    "dest_cash_paid": 0.0,
                    "origin_branch_short": _short_b(orig_br_id),
                    "dest_branch_short": _short_b(dest_br_id),
                    "due_date": None,
                    "payment_type": "Refunded",
                    "total_no_of_films_used": 0,
                    "tests": parsed_tests,
                    "film_usages": [],
                    "payment_transactions": [],
                    "doctor_reports": [],
                    "technician_comments": [],
                    "chat_summary": {"total_messages": 0, "last_activity": None},
                    "transfer_log": transfer_log_dict,
                    "conversion_logs": [],
                    "activity_timeline": activity_timeline,
                }, 200

            dlog = DeletedBookingLog.query.filter(
                or_(
                    DeletedBookingLog.booking_id.in_(cand_ids),
                    DeletedBookingLog.linked_booking_id.in_(cand_ids),
                )
            ).order_by(DeletedBookingLog.deleted_at.desc()).first()

            if dlog:
                parsed_tests = []
                if dlog.tests_summary:
                    for tname in [x.strip() for x in str(dlog.tests_summary).split(",") if x.strip()]:
                        parsed_tests.append({
                            "test_id": None,
                            "test_name": tname,
                            "amount": 0.0,
                            "quantity": 1,
                            "no_of_films": 0,
                            "film_issued": False,
                        })
                return {
                    "booking_id": dlog.booking_id,
                    "display_booking_id": dlog.booking_id,
                    "linked_booking_id": dlog.linked_booking_id,
                    "mr_no": dlog.mr_no,
                    "patient_name": dlog.patient_name,
                    "gender": dlog.gender,
                    "age": dlog.age,
                    "age_unit": dlog.age_unit or "Years",
                    "contact_no": dlog.contact_no,
                    "branch_id": dlog.branch_id,
                    "branch_name": dlog.branch_name or _short_b(dlog.branch_id),
                    "is_appointment": False,
                    "is_transferred_in": False,
                    "is_transferred_out": bool(dlog.is_transferred),
                    "is_refunded": False,
                    "is_deleted": True,
                    "deleted_info": {
                        "deleted_by": dlog.deleted_by_name or "Admin",
                        "deleted_at": to_local(dlog.deleted_at, "%d %b %Y %I:%M:%S %p") if dlog.deleted_at else "—",
                        "reason": dlog.reason or "",
                    },
                    "created_at": to_local(dlog.booking_created_at, "%d %b %Y %I:%M:%S %p") if dlog.booking_created_at else "—",
                    "created_by_name": dlog.booking_created_by_name or "—",
                    "updated_at": to_local(dlog.deleted_at, "%d %b %Y %I:%M:%S %p") if dlog.deleted_at else None,
                    "updated_by_name": dlog.deleted_by_name,
                    "referred_dr_name": dlog.referred_dr_name or "—",
                    "referred_dr_contact": None,
                    "referred_non_dr_name": dlog.referred_non_dr_name or "—",
                    "referred_non_dr_contact": None,
                    "give_share_to_name": "—",
                    "referral_share": None,
                    "referral_shares": [],
                    "total_amount": float(dlog.total_amount or 0),
                    "discount_type": "Flat" if float(dlog.discount_amount or 0) > 0 else "None",
                    "discount_value": float(dlog.discount_amount or 0),
                    "net_receivable": float(dlog.net_receivable or 0),
                    "paid_amount": float(dlog.paid_amount or 0),
                    "due_amount": float(dlog.due_amount or 0),
                    "origin_cash_paid": 0.0,
                    "dest_cash_paid": 0.0,
                    "origin_branch_short": _short_b(dlog.branch_id),
                    "dest_branch_short": _short_b(dlog.branch_id),
                    "due_date": None,
                    "payment_type": dlog.payment_type or "Deleted",
                    "total_no_of_films_used": 0,
                    "tests": parsed_tests,
                    "film_usages": [],
                    "payment_transactions": [],
                    "doctor_reports": [],
                    "technician_comments": [],
                    "chat_summary": {"total_messages": 0, "last_activity": None},
                    "transfer_log": None,
                    "conversion_logs": [],
                    "activity_timeline": [
                        {
                            "timestamp": to_local(dlog.deleted_at, "%d %b %Y %I:%M:%S %p") if dlog.deleted_at else "—",
                            "category": "Deleted",
                            "title": f"Booking Permanently Deleted (#{dlog.booking_id})",
                            "actor": dlog.deleted_by_name or "Admin",
                            "branch": dlog.branch_name or "",
                            "detail": dlog.reason or "",
                            "color": "danger",
                            "icon": "bi-trash3-fill",
                        }
                    ],
                }, 200

            return {"error": "Booking not found (may have been refunded or deleted)."}, 404

        # --- 2. Resolve linked transferred booking pair ---
        tlog = BookingTransferLog.query.filter(
            or_(
                BookingTransferLog.old_booking_id == booking_id,
                BookingTransferLog.new_booking_id == booking_id,
            )
        ).first()

        linked_id = None
        if getattr(booking, "transferred_to_booking_id", None):
            linked_id = booking.transferred_to_booking_id
        elif getattr(booking, "transferred_from_booking_id", None):
            linked_id = booking.transferred_from_booking_id
        elif tlog:
            if tlog.old_booking_id == booking_id and tlog.new_booking_id:
                linked_id = tlog.new_booking_id
            elif tlog.new_booking_id == booking_id and tlog.old_booking_id:
                linked_id = tlog.old_booking_id

        linked_booking = TestBooking.query.get(linked_id) if linked_id else None
        all_booking_ids = [booking.id]
        if linked_id and linked_id not in all_booking_ids:
            all_booking_ids.append(linked_id)
        all_booking_id_strs = [str(bid) for bid in all_booking_ids]

        # --- 3. Branch scoping ---
        if user_role not in ("admin",):
            is_own_branch = (booking.branch_id == branch_id)
            is_linked_branch = bool(
                (linked_booking and linked_booking.branch_id == branch_id)
                or getattr(booking, "transferred_to_branch_id", None) == branch_id
                or getattr(booking, "transferred_from_branch_id", None) == branch_id
                or (tlog and (tlog.from_branch_id == branch_id or tlog.to_branch_id == branch_id))
            )
            if not is_own_branch and not is_linked_branch:
                return {"error": "Access denied"}, 403

        # --- 4. Batch-load branch & user helpers ---
        branch_map = {
            br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip()
            for br in Branch.query.all()
        }
        booking_branch_obj = Branch.query.get(booking.branch_id)
        booking_branch_name = booking_branch_obj.branch_name if booking_branch_obj else "—"
        booking_branch_short = branch_map.get(booking.branch_id, booking_branch_name)

        creator = User.query.get(booking.create_by) if booking.create_by else None
        created_by_name = creator.name if creator else "—"
        updater = User.query.get(booking.update_by) if booking.update_by else None
        updated_by_name = updater.name if updater else None

        # --- 5. Referred entities ---
        referred_dr_name = referred_dr_contact = None
        if booking.referred_dr:
            ref_dr = Referred.query.get(booking.referred_dr)
            if ref_dr:
                referred_dr_name = ref_dr.name
                referred_dr_contact = ref_dr.contact_no

        referred_non_dr_name = referred_non_dr_contact = None
        if booking.referred_non_dr:
            ref_non = Referred.query.get(booking.referred_non_dr)
            if ref_non:
                referred_non_dr_name = ref_non.name
                referred_non_dr_contact = ref_non.contact_no

        give_share_to_name = None
        if booking.give_share_to:
            share_target = Referred.query.get(booking.give_share_to)
            if share_target:
                give_share_to_name = share_target.name

        # --- Helper to collect chronological activity events ---
        timeline_events = []

        def _norm_dt(dt_val):
            if not dt_val:
                return datetime(1970, 1, 1, tzinfo=timezone.utc)
            if dt_val.tzinfo is None:
                return dt_val.replace(tzinfo=timezone.utc)
            return dt_val

        def _add_event(dt_val, category, title, actor="—", br_name=None, detail=None, color="primary", icon="bi-circle-fill"):
            timeline_events.append({
                "_sort_ts": _norm_dt(dt_val),
                "category": category,
                "title": title,
                "timestamp": to_local(dt_val, "%d %b %Y %I:%M:%S %p") if dt_val else "—",
                "actor": actor or "—",
                "branch": br_name or "",
                "detail": detail or "",
                "color": color,
                "icon": icon,
            })

        # Resolve origin & destination bookings for accurate combined financials
        if getattr(booking, "is_transferred_in", False):
            dest_bk = booking
            origin_bk = linked_booking if linked_booking else booking
        elif getattr(booking, "is_transferred_out", False):
            origin_bk = booking
            dest_bk = linked_booking
        else:
            origin_bk = booking
            dest_bk = None

        origin_creator = User.query.get(origin_bk.create_by) if origin_bk.create_by else None
        origin_br_short = branch_map.get(origin_bk.branch_id, f"Branch #{origin_bk.branch_id}")
        dest_br_short = branch_map.get(dest_bk.branch_id, f"Branch #{dest_bk.branch_id}") if dest_bk else (
            branch_map.get(tlog.to_branch_id, "") if tlog and tlog.to_branch_id else ""
        )

        # True initial payment at origin & combined live paid / due across both branches
        if dest_bk or tlog:
            origin_cash_paid = float(
                getattr(origin_bk, "transferred_cash_held", None)
                or (tlog.transferred_cash_held if tlog else None)
                or origin_bk.paid_amount
                or 0
            )
            effective_net = float((dest_bk.net_receivable if dest_bk else origin_bk.net_receivable) or 0)
            effective_due = float(dest_bk.due_amount or 0) if dest_bk else float(booking.due_amount or 0)
            effective_paid = float(dest_bk.paid_amount or 0) if dest_bk else max(origin_cash_paid, float(booking.paid_amount or 0))
            if effective_paid < origin_cash_paid:
                effective_paid = origin_cash_paid
            dest_cash_paid = max(0.0, round(effective_paid - origin_cash_paid, 2))
            initial_due_at_booking = max(0.0, round(effective_net - origin_cash_paid, 2))
        else:
            origin_cash_paid = float(booking.paid_amount or 0)
            dest_cash_paid = 0.0
            effective_net = float(booking.net_receivable or 0)
            effective_paid = float(booking.paid_amount or 0)
            effective_due = float(booking.due_amount or 0)
            initial_due_at_booking = max(0.0, round(effective_net - origin_cash_paid, 2))

        # Event 1: Original Booking Creation (shows true initial paid at origin & remaining due at booking)
        bk_kind = "Appointment" if origin_bk.is_appointment else "Booking"
        _add_event(
            origin_bk.create_at,
            "Booking",
            f"{bk_kind} #{origin_bk.id} Created",
            actor=(origin_creator.name if origin_creator else "Staff"),
            br_name=origin_br_short,
            detail=f"Net: Rs. {effective_net:,.0f} | Paid at {origin_br_short}: Rs. {origin_cash_paid:,.0f} | Due Remaining: Rs. {initial_due_at_booking:,.0f}",
            color="primary",
            icon="bi-plus-circle-fill",
        )

        # --- 6. Referral shares (across BOTH linked bookings) ---
        referral_share = None
        referral_shares = []
        share_recs = (
            ReferralShare.query.filter(ReferralShare.booking_id.in_(all_booking_ids))
            .order_by(ReferralShare.created_at.asc())
            .all()
        )
        for srec in share_recs:
            exp_rec = Expenses.query.get(srec.expense_id) if srec.expense_id else None
            issuer_uid = (exp_rec.created_by if exp_rec and exp_rec.created_by else srec.created_by)
            share_issuer = User.query.get(issuer_uid) if issuer_uid else None
            share_target_ref = Referred.query.get(srec.referred_id) if srec.referred_id else None
            sh_bid = srec.branch_id or (exp_rec.branch_id if exp_rec else booking.branch_id)
            sh_br_name = branch_map.get(sh_bid, f"Branch #{sh_bid}") if sh_bid else "—"
            sh_item = {
                "share_amount": float(srec.share_amount or 0),
                "is_paid": bool(srec.is_paid),
                "paid_at": to_local(srec.paid_at, "%d %b %Y %I:%M:%S %p") if srec.paid_at else None,
                "issued_to_name": share_target_ref.name if share_target_ref else "—",
                "created_by_name": share_issuer.name if share_issuer else "—",
                "branch_name": sh_br_name,
                "expense_id": srec.expense_id,
            }
            referral_shares.append(sh_item)
            if referral_share is None or srec.booking_id == booking_id:
                referral_share = sh_item

            if srec.is_paid or float(srec.share_amount or 0) > 0:
                _add_event(
                    srec.paid_at or srec.created_at,
                    "Referral Share",
                    f"Referral Share {'Issued' if srec.is_paid else 'Assigned'} (Rs. {float(srec.share_amount or 0):,.0f})",
                    actor=(share_issuer.name if share_issuer else "Staff"),
                    br_name=sh_br_name,
                    detail=f"To: {sh_item['issued_to_name']}" + (f" | {exp_rec.description}" if exp_rec and exp_rec.description else ""),
                    color="success" if srec.is_paid else "secondary",
                    icon="bi-cash-coin",
                )

        # --- 7. Test line items (sync live film_issued from destination if viewing origin) ---
        test_rows = (
            db.session.query(
                Test_registration.id.label("test_id"),
                Test_registration.test_name,
                TestBookingDetails.amount,
                TestBookingDetails.quantity,
                TestBookingDetails.no_of_films,
                TestBookingDetails.film_issued,
            )
            .join(TestBookingDetails, Test_registration.id == TestBookingDetails.test_id)
            .filter(TestBookingDetails.booking_id == booking_id)
            .all()
        )
        dest_film_status = {}
        if getattr(booking, "is_transferred_out", False) and linked_id:
            for d_tid, d_issued in (
                db.session.query(TestBookingDetails.test_id, TestBookingDetails.film_issued)
                .filter(TestBookingDetails.booking_id == linked_id)
                .all()
            ):
                dest_film_status[d_tid] = bool(d_issued)

        tests = [
            {
                "test_id": r.test_id,
                "test_name": r.test_name,
                "amount": float(r.amount or 0),
                "quantity": r.quantity or 1,
                "no_of_films": r.no_of_films or 0,
                "film_issued": dest_film_status.get(r.test_id, bool(r.film_issued)),
            }
            for r in test_rows
        ]

        # --- 8. Film usage records (across BOTH linked bookings) ---
        film_rows = (
            db.session.query(
                TestFilmUsage.usage_type,
                TestFilmUsage.films_used,
                TestFilmUsage.reason,
                TestFilmUsage.used_at,
                TestFilmUsage.branch_id,
                User.name.label("used_by_name"),
            )
            .outerjoin(User, User.id == TestFilmUsage.used_by)
            .filter(TestFilmUsage.booking_id.in_(all_booking_ids))
            .order_by(TestFilmUsage.used_at.asc())
            .all()
        )
        film_usages = []
        for r in film_rows:
            f_br = branch_map.get(r.branch_id, "") if r.branch_id else ""
            film_usages.append({
                "usage_type": r.usage_type,
                "films_used": r.films_used,
                "reason": r.reason,
                "used_at": to_local(r.used_at, "%d %b %Y %I:%M:%S %p") if r.used_at else "—",
                "used_by_name": r.used_by_name or "—",
                "branch_name": f_br,
            })
            if r.usage_type != "Normal" or r.reason:
                _add_event(
                    r.used_at,
                    "Film Usage",
                    f"Film Usage ({r.usage_type}: {r.films_used} film(s))",
                    actor=(r.used_by_name or "Staff"),
                    br_name=f_br,
                    detail=r.reason or "",
                    color="warning",
                    icon="bi-film",
                )

        # --- 8b. Film Issue / Untick Toggle Logs (across BOTH linked bookings) ---
        try:
            fi_rows = (
                db.session.query(FilmIssueLog, User.name.label("actor_name"))
                .outerjoin(User, User.id == FilmIssueLog.user_id)
                .filter(FilmIssueLog.booking_id.in_(all_booking_ids))
                .order_by(FilmIssueLog.created_at.asc())
                .all()
            )
            for fi, act_nm in fi_rows:
                is_iss = (fi.action == "Issued")
                _add_event(
                    fi.created_at,
                    "Film Status",
                    f"{'Film Issued' if is_iss else 'Films Received'}: {fi.test_name or 'Test'}",
                    actor=(act_nm or "Staff"),
                    br_name=branch_map.get(fi.branch_id, "") if fi.branch_id else "",
                    detail=f"Booking #{booking.display_id}",
                    color="success" if is_iss else "danger",
                    icon="bi-toggle-on" if is_iss else "bi-toggle-off",
                )
        except Exception as _fi_err:
            logger.warning("FilmIssueLog lookup skipped for booking %s: %s", booking_id, _fi_err)

        # --- 9. Payment transactions (IN direction across BOTH linked bookings) ---
        txn_rows = (
            db.session.query(
                PaymentTransaction.transaction_type,
                PaymentTransaction.amount,
                PaymentTransaction.payment_type,
                PaymentTransaction.payment_date,
                PaymentTransaction.branch_id,
                User.name.label("created_by_name"),
                Branch.branch_name,
            )
            .outerjoin(User, User.id == PaymentTransaction.created_by)
            .outerjoin(Branch, Branch.id == PaymentTransaction.branch_id)
            .filter(
                PaymentTransaction.booking_id.in_(all_booking_ids),
                PaymentTransaction.direction == "IN",
            )
            .order_by(PaymentTransaction.payment_date.asc())
            .all()
        )
        payment_transactions = []
        for r in txn_rows:
            br_short = branch_map.get(r.branch_id, r.branch_name or "—")
            payment_transactions.append({
                "transaction_type": r.transaction_type,
                "amount": float(r.amount or 0),
                "payment_type": r.payment_type,
                "payment_date": to_local(r.payment_date, "%d %b %Y %I:%M:%S %p") if r.payment_date else "—",
                "created_by_name": r.created_by_name or "—",
                "branch_name": br_short,
            })
            lbl = "Due Cleared" if r.transaction_type == "DueClearance" else f"Payment ({r.transaction_type})"
            _add_event(
                r.payment_date,
                "Payment",
                f"{lbl}: Rs. {float(r.amount or 0):,.0f}",
                actor=(r.created_by_name or "Staff"),
                br_name=br_short,
                detail=f"Mode: {r.payment_type or 'Cash'}",
                color="success",
                icon="bi-cash-stack",
            )

        # If origin collected initial cash but its PaymentTransaction was unlinked on transfer, prepend it cleanly
        has_initial_txn = any(
            t["transaction_type"] in ("Initial", "TransferOut_Held")
            for t in payment_transactions
        )
        if not has_initial_txn and origin_cash_paid > 0:
            payment_transactions.insert(0, {
                "transaction_type": "Initial Payment",
                "amount": round(origin_cash_paid, 2),
                "payment_type": origin_bk.payment_type or "Cash",
                "payment_date": to_local(origin_bk.create_at, "%d %b %Y %I:%M:%S %p") if origin_bk.create_at else "—",
                "created_by_name": origin_creator.name if origin_creator else "Staff",
                "branch_name": origin_br_short,
            })

        # --- 10. Doctor reporting (across BOTH linked bookings) ---
        doctor_reports = []
        try:
            dr_rows = (
                db.session.query(DoctorReportingdetails)
                .filter(
                    DoctorReportingdetails.booking_id.in_(all_booking_id_strs),
                    DoctorReportingdetails.is_active == True,
                )
                .all()
            )
            for dr_row in dr_rows:
                try:
                    doctor_user = User.query.get(int(dr_row.doctor_id)) if dr_row.doctor_id else None
                    doctor_name = doctor_user.name if doctor_user else f"Doctor #{dr_row.doctor_id}"
                except (ValueError, TypeError):
                    doctor_name = f"Doctor #{dr_row.doctor_id}"

                assigner = User.query.get(dr_row.assign_by) if dr_row.assign_by else None
                assign_by_name = assigner.name if assigner else "—"
                dr_br = branch_map.get(dr_row.branch_id, "") if getattr(dr_row, "branch_id", None) else ""

                returned_at = None
                if dr_row.status in ("Reported", "Declined"):
                    returned_at = to_local(dr_row.report_at, "%d %b %Y %I:%M:%S %p") if dr_row.report_at else None

                doctor_reports.append({
                    "doctor_name": doctor_name,
                    "assign_by_name": assign_by_name,
                    "assigned_at": to_local(dr_row.report_at, "%d %b %Y %I:%M:%S %p") if dr_row.report_at else "—",
                    "status": dr_row.status,
                    "returned_at": returned_at,
                    "test_id": dr_row.test_id,
                })

                dr_disp = doctor_name if doctor_name.lower().startswith("dr") else f"Dr. {doctor_name}"
                _add_event(
                    dr_row.report_at,
                    "Reporting",
                    f"Radiologist {dr_row.status}: {dr_disp}",
                    actor=assign_by_name,
                    br_name=dr_br,
                    detail=f"Assigned by {assign_by_name} | Status: {dr_row.status}",
                    color="success" if dr_row.status == "Reported" else ("danger" if dr_row.status == "Declined" else "info"),
                    icon="bi-file-medical-fill",
                )
        except Exception as _e:
            logger.warning("Error fetching doctor reports for booking %s: %s", booking_id, _e)

        # --- 11. Technician comments (merged from BOTH linked bookings) ---
        tech_comments = []
        seen_comment_keys = set()
        for bk_obj in [b for b in (origin_bk, booking, linked_booking) if b is not None]:
            try:
                if bk_obj.technician_comments:
                    parsed = json.loads(bk_obj.technician_comments)
                    for c in parsed.get("comments", []):
                        ck = (c.get("datetime"), c.get("user_name"), c.get("comment"))
                        if ck in seen_comment_keys:
                            continue
                        seen_comment_keys.add(ck)
                        tech_comments.append(c)
                        _add_event(
                            bk_obj.update_at or bk_obj.create_at,
                            "Comment",
                            f"Note by {c.get('user_name') or 'Staff'} ({c.get('role') or 'Staff'})",
                            actor=c.get("user_name") or "Staff",
                            br_name=branch_map.get(bk_obj.branch_id, ""),
                            detail=c.get("comment") or "",
                            color="secondary",
                            icon="bi-chat-left-text-fill",
                        )
            except (json.JSONDecodeError, TypeError):
                pass

        # --- 12. Chat activity summary (across BOTH linked bookings) ---
        chat_summary = {"total_messages": 0, "last_activity": None}
        try:
            chat_agg = (
                db.session.query(
                    func.count(TechnicianChatLog.id).label("total"),
                    func.max(TechnicianChatLog.created_at).label("last_at"),
                )
                .filter(
                    TechnicianChatLog.booking_id.in_(all_booking_ids),
                    TechnicianChatLog.is_deleted == False,
                )
                .first()
            )
            if chat_agg and (chat_agg.total or 0) > 0:
                chat_summary["total_messages"] = chat_agg.total or 0
                chat_summary["last_activity"] = (
                    to_local(chat_agg.last_at, "%d %b %Y %I:%M:%S %p") if chat_agg.last_at else None
                )
                _add_event(
                    chat_agg.last_at,
                    "Chat",
                    f"Technician Drive Chat ({chat_summary['total_messages']} message(s))",
                    actor="Technician / Doctor",
                    br_name="",
                    detail=f"Last message at {chat_summary['last_activity'] or '—'}",
                    color="info",
                    icon="bi-chat-dots-fill",
                )
        except Exception as _e:
            logger.warning("Error fetching chat summary for booking %s: %s", booking_id, _e)

        # --- 13. Transfer log ---
        transfer_log = None
        if tlog:
            from_br_name = branch_map.get(tlog.from_branch_id, f"Branch #{tlog.from_branch_id}")
            to_br_name = branch_map.get(tlog.to_branch_id, f"Branch #{tlog.to_branch_id}")
            tby = User.query.get(tlog.transferred_by_user_id) if tlog.transferred_by_user_id else None
            transfer_log = {
                "from_branch_name": from_br_name,
                "to_branch_name": to_br_name,
                "transferred_by_name": tby.name if tby else "—",
                "transferred_at": to_local(tlog.transferred_at, "%d %b %Y %I:%M:%S %p") if tlog.transferred_at else "—",
                "cash_held": float(tlog.transferred_cash_held or 0),
                "reason": tlog.reason,
                "old_booking_id": tlog.old_booking_id,
                "new_booking_id": tlog.new_booking_id,
            }
            _add_event(
                tlog.transferred_at,
                "Transfer",
                f"Transferred: {from_br_name} -> {to_br_name} (Booking #{tlog.old_booking_id})",
                actor=(tby.name if tby else "Staff"),
                br_name=from_br_name,
                detail=f"Cash held at {from_br_name}: Rs. {float(tlog.transferred_cash_held or 0):,.0f}" + (f" | Reason: {tlog.reason}" if tlog.reason else ""),
                color="warning",
                icon="bi-arrow-left-right",
            )

        # --- 14. Conversion logs (across BOTH linked bookings) ---
        conversion_logs = []
        try:
            conv_rows = (
                BookingConversionLog.query.filter(
                    or_(
                        BookingConversionLog.booking_id.in_(all_booking_ids),
                        BookingConversionLog.new_booking_id.in_(all_booking_ids),
                    )
                )
                .order_by(BookingConversionLog.created_at.asc())
                .all()
            )
            for cv in conv_rows:
                cv_user = User.query.get(cv.converted_by_user_id) if cv.converted_by_user_id else None
                conversion_logs.append({
                    "from_type": cv.from_type,
                    "to_type": cv.to_type,
                    "films_delta": cv.films_delta or 0,
                    "cash_held_amount": float(cv.cash_held_amount or 0),
                    "reason": cv.reason,
                    "converted_by_name": cv_user.name if cv_user else "—",
                    "created_at": to_local(cv.created_at, "%d %b %Y %I:%M:%S %p") if cv.created_at else "—",
                })
                # Avoid duplicating transfer event if BookingTransferLog already logged it
                if not (tlog and str(cv.to_type).lower() == "transfer"):
                    _add_event(
                        cv.created_at,
                        "Conversion",
                        f"Converted: {cv.from_type} -> {cv.to_type}",
                        actor=(cv_user.name if cv_user else "Staff"),
                        br_name=booking_branch_short,
                        detail=cv.reason or "",
                        color="secondary",
                        icon="bi-arrow-repeat",
                    )
        except Exception as _e:
            logger.warning("Error fetching conversion logs for booking %s: %s", booking_id, _e)

        # --- 14b. Remote Refund Requests & Inter-Branch Settlements (across BOTH linked bookings) ---
        pending_refund_info = None
        try:
            rr_rows = (
                RefundApprovalRequest.query.filter(
                    or_(
                        RefundApprovalRequest.booking_id.in_(all_booking_ids),
                        RefundApprovalRequest.linked_booking_id.in_(all_booking_ids),
                    )
                )
                .order_by(RefundApprovalRequest.requested_at.asc())
                .all()
            )
            for rr in rr_rows:
                rq_u = User.query.get(rr.requested_by) if rr.requested_by else None
                rv_u = User.query.get(rr.reviewed_by) if rr.reviewed_by else None
                rr_br = branch_map.get(rr.branch_id, "")
                if rr.status == "Pending":
                    pending_refund_info = {
                        "status": "PendingApproval",
                        "request_id": rr.id,
                        "refund_amount": float(rr.refund_amount or 0),
                        "requested_by": rq_u.name if rq_u else "Staff",
                        "requested_at": to_local(rr.requested_at, "%d %b %Y %I:%M:%S %p") if rr.requested_at else "—",
                        "refunding_branch": rr_br or f"Branch #{rr.branch_id}",
                        "reason": rr.reason or "",
                    }
                _add_event(
                    rr.requested_at,
                    "Refund Request",
                    f"Refund Approval Requested (REQ-{rr.id}: Rs. {float(rr.refund_amount or 0):,.0f}) — {rr.status}",
                    actor=(rq_u.name if rq_u else "Staff"),
                    br_name=rr_br,
                    detail=f"Reason: {rr.reason}" + (f" | Reviewed by {rv_u.name}: {rr.admin_note}" if rv_u and rr.admin_note else ""),
                    color="danger" if rr.status in ("Pending", "Rejected") else "success",
                    icon="bi-shield-exclamation",
                )
        except Exception as _rr_err:
            logger.warning("RefundApprovalRequest lookup skipped: %s", _rr_err)

        try:
            ibs_rows = (
                InterBranchSettlement.query.filter(InterBranchSettlement.booking_id.in_(all_booking_ids))
                .order_by(InterBranchSettlement.created_at.asc())
                .all()
            )
            for ibs in ibs_rows:
                f_nm = branch_map.get(ibs.from_branch_id, f"Branch #{ibs.from_branch_id}")
                t_nm = branch_map.get(ibs.to_branch_id, f"Branch #{ibs.to_branch_id}")
                s_u = User.query.get(ibs.settled_by) if ibs.settled_by else None
                _add_event(
                    ibs.settled_at or ibs.created_at,
                    "Settlement",
                    f"Inter-Branch Settlement ({ibs.status}): {f_nm} -> {t_nm} (Rs. {float(ibs.amount or 0):,.0f})",
                    actor=(s_u.name if s_u else "System"),
                    br_name=f"{f_nm} -> {t_nm}",
                    detail=ibs.settlement_note or ibs.description or "",
                    color="success" if ibs.status == "Settled" else "warning",
                    icon="bi-bank",
                )
        except Exception as _ibs_err:
            logger.warning("InterBranchSettlement lookup skipped: %s", _ibs_err)

        # Sort unified timeline chronologically (oldest -> newest)
        timeline_events.sort(key=lambda e: e["_sort_ts"])
        activity_timeline = [{k: v for k, v in ev.items() if k != "_sort_ts"} for ev in timeline_events]

        # --- 15. Assemble and return (100% backward-compatible + unified activity_timeline) ---
        return {
            "booking_id": booking.id,
            "display_booking_id": booking.display_id,
            "linked_booking_id": linked_id,
            "mr_no": booking.mr_no,
            "patient_name": booking.patient_name,
            "gender": booking.gender,
            "age": booking.age,
            "age_unit": booking.age_unit or "Years",
            "contact_no": booking.contact_no,
            "branch_id": booking.branch_id,
            "branch_name": booking_branch_name,
            "is_appointment": bool(booking.is_appointment),
            "is_transferred_in": bool(booking.is_transferred_in),
            "is_transferred_out": bool(getattr(booking, "is_transferred_out", False)),
            "is_refunded": False,
            "is_deleted": False,
            "refund_info": pending_refund_info,
            "created_at": to_local(booking.create_at, "%d %b %Y %I:%M:%S %p") if booking.create_at else "—",
            "created_by_name": created_by_name,
            "updated_at": to_local(booking.update_at, "%d %b %Y %I:%M:%S %p") if booking.update_at else None,
            "updated_by_name": updated_by_name,
            "referred_dr_name": referred_dr_name,
            "referred_dr_contact": referred_dr_contact,
            "referred_non_dr_name": referred_non_dr_name,
            "referred_non_dr_contact": referred_non_dr_contact,
            "give_share_to_name": give_share_to_name,
            "referral_share": referral_share,
            "referral_shares": referral_shares,
            "total_amount": float(booking.total_amount or 0),
            "discount_type": booking.discount_type or "None",
            "discount_value": float(booking.discount_value or 0),
            "net_receivable": effective_net,
            "paid_amount": effective_paid,
            "due_amount": effective_due,
            "origin_cash_paid": round(origin_cash_paid, 2),
            "dest_cash_paid": round(dest_cash_paid, 2),
            "origin_branch_short": origin_br_short,
            "dest_branch_short": dest_br_short,
            "due_date": booking.due_date.strftime("%d %b %Y") if booking.due_date else None,
            "payment_type": booking.payment_type,
            "total_no_of_films_used": booking.total_no_of_films_used or 0,
            "tests": tests,
            "film_usages": film_usages,
            "payment_transactions": payment_transactions,
            "doctor_reports": doctor_reports,
            "technician_comments": tech_comments,
            "chat_summary": chat_summary,
            "transfer_log": transfer_log,
            "conversion_logs": conversion_logs,
            "activity_timeline": activity_timeline,
        }, 200
    except Exception as e:
        logger.exception("Error in get_full_booking_details for booking %s", booking_id)
        return {"error": str(e)}, 500

def get_master_case_statuses(branch_id=None, branch_ids=None, from_date=None, to_date=None, status_filter="all", search_query=None):
    """
    Master Case Status Directory (Admin Only).
    - Multi-branch support: branch_ids=[1, 3] filters to selected branches; None/empty shows ALL branches.
    - Resolves Referring Doctor & Non-Doctor IDs to real names.
    - Explicit radiologist assignment & report return date/time.
    - Detailed referral share badges (Issued vs Not Issued, to whom & by whom).
    - Due Pending & Due Cleared filters with per-branch cash split and receipt links.
    """
    try:
        from app.models.test_booking import BookingRefundLog, FilmIssueLog
        from app.models.branch import Branch
        from app.models.user import User
        from app.models.referred import Referred, ReferralShare
        from app.models.doctor_reporting_details import DoctorReportingdetails, DoctorReportData
        from sqlalchemy.orm import aliased
        from sqlalchemy import cast, String
        import re as _re

        branch_map = {br.id: br.branch_name for br in Branch.query.all()}

        def short_br(bid):
            nm = branch_map.get(bid) or (f"Branch #{bid}" if bid else "Unknown")
            return nm.replace(" Branch", "").strip()

        # Normalize branch_ids filter: None or [] => ALL branches
        active_branch_ids = None
        if branch_ids:
            active_branch_ids = [int(x) for x in branch_ids if str(x).isdigit()]
            if not active_branch_ids:
                active_branch_ids = None
        elif branch_id:
            active_branch_ids = [int(branch_id)]

        tz_branch_id = active_branch_ids[0] if active_branch_ids else 1
        start_utc = None
        end_utc = None
        if from_date and to_date:
            start_utc, end_utc = get_lab_date_bounds(from_date, to_date, tz_branch_id)
        elif from_date:
            start_utc, end_utc = get_lab_date_bounds(from_date, from_date, tz_branch_id)
        elif to_date:
            start_utc, end_utc = get_lab_date_bounds(to_date, to_date, tz_branch_id)

        q_clean = (search_query or "").strip()
        q_lower = q_clean.lower()

        cases = []

        # -------------------------------------------------------------
        # 1. REFUNDED CASES (BookingRefundLog + historical Head 6 Expenses)
        # -------------------------------------------------------------
        refund_booking_ids_seen = set()
        ApproverUser = aliased(User)
        InitiatorUser = aliased(User)

        ref_query = (
            db.session.query(
                BookingRefundLog,
                ApproverUser.name.label("approver_name"),
                InitiatorUser.name.label("initiator_name")
            )
            .outerjoin(ApproverUser, ApproverUser.id == BookingRefundLog.approved_by_user_id)
            .outerjoin(InitiatorUser, InitiatorUser.id == BookingRefundLog.initiated_by_user_id)
        )
        if active_branch_ids:
            ref_query = ref_query.filter(BookingRefundLog.branch_id.in_(active_branch_ids))
        if start_utc and end_utc:
            ref_query = ref_query.filter(BookingRefundLog.created_at >= start_utc, BookingRefundLog.created_at <= end_utc)

        for r, approver_name, initiator_name in ref_query.order_by(BookingRefundLog.created_at.desc()).all():
            refund_booking_ids_seen.add(r.booking_id)
            approver_display = approver_name or "Admin"
            initiator_display = initiator_name or "Staff"
            r_date = to_local(r.created_at, "%d-%m-%Y") if r.created_at else "—"
            r_time = to_local(r.created_at, "%I:%M:%S %p") if r.created_at else ""
            r_dt = f"{r_date} {r_time}".strip()

            cases.append({
                "id": f"REF-{r.id}",
                "booking_id": r.booking_id,
                "branch_id": r.branch_id,
                "branch_name": short_br(r.branch_id),
                "mr_no": r.mr_no or "—",
                "patient_name": r.patient_name or "Patient",
                "contact_no": r.contact_no or "—",
                "tests_summary": r.tests_summary or "Refunded Booking",
                "status": f"Refunded ({short_br(r.branch_id)})",
                "status_key": "refunded",
                "status_badge": "danger",
                "amount": float(r.refund_amount or 0),
                "cash_split_text": f"Refunded at {short_br(r.branch_id)}",
                "due_amount": 0.0,
                "due_cleared_at": None,
                "due_cleared_by": None,
                "due_cleared_branch": None,
                "last_due_txn_id": None,
                "share_items": [],
                "share_summary": "",
                "films_summary": "",
                "films_issued_count": 0,
                "films_total_count": 0,
                "film_log_count": 0,
                "reporting_state": "cancelled",
                "reporting_status": "Cancelled / Refunded",
                "reported_at": None,
                "action_by": f"Approved by: {approver_display}",
                "approved_by": approver_display,
                "approved_time": r_dt,
                "refunded_by": initiator_display,
                "refunded_time": r_dt,
                "initiated_by": initiator_display,
                "referred_dr": "Self",
                "referred_non_dr": "—",
                "reason": r.reason or "Customer Refund",
                "date_only": r_date,
                "time_only": r_time,
                "date": r_dt,
                "_sort_dt": r.created_at
            })

        # Historical refund expenses not present in BookingRefundLog (matched by Admin-mapped ID or head name)
        from app.models.expense_head import Expense_head
        from app.utils.expense_head_mapping import get_mapped_head_ids_for_role
        mapped_refund_ids = get_mapped_head_ids_for_role("refund", active_branch_ids)
        refund_head_filter = (
            or_(Expense_head.name.ilike("%refund%"), Expenses.expense_head_id.in_(mapped_refund_ids))
            if mapped_refund_ids
            else Expense_head.name.ilike("%refund%")
        )
        exp_q = (
            db.session.query(Expenses, User.name.label("approver_name"))
            .outerjoin(User, User.id == Expenses.created_by)
            .join(Expense_head, Expense_head.id == Expenses.expense_head_id)
            .filter(refund_head_filter, Expenses.is_deleted == False)
        )
        if active_branch_ids:
            exp_q = exp_q.filter(Expenses.branch_id.in_(active_branch_ids))
        if start_utc and end_utc:
            exp_q = exp_q.filter(Expenses.created_at >= start_utc, Expenses.created_at <= end_utc)

        for exp, app_name in exp_q.order_by(Expenses.created_at.desc()).all():
            m_bid = _re.search(r"Booking #(\d+)", exp.description or "")
            parsed_bid = int(m_bid.group(1)) if m_bid else None
            if parsed_bid and parsed_bid in refund_booking_ids_seen:
                continue
            e_date = to_local(exp.created_at, "%d-%m-%Y") if exp.created_at else "—"
            e_time = to_local(exp.created_at, "%I:%M:%S %p") if exp.created_at else ""
            e_dt = f"{e_date} {e_time}".strip()
            cases.append({
                "id": f"EXP-{exp.id}",
                "booking_id": parsed_bid or "—",
                "branch_id": exp.branch_id,
                "branch_name": short_br(exp.branch_id),
                "mr_no": "—",
                "patient_name": exp.paid_to or "Refunded Patient",
                "contact_no": "—",
                "tests_summary": "Refunded Booking",
                "status": f"Refunded ({short_br(exp.branch_id)})",
                "status_key": "refunded",
                "status_badge": "danger",
                "amount": float(exp.amount or 0),
                "cash_split_text": f"Refunded at {short_br(exp.branch_id)}",
                "due_amount": 0.0,
                "due_cleared_at": None,
                "due_cleared_by": None,
                "due_cleared_branch": None,
                "last_due_txn_id": None,
                "share_items": [],
                "share_summary": "",
                "films_summary": "",
                "films_issued_count": 0,
                "films_total_count": 0,
                "film_log_count": 0,
                "reporting_state": "cancelled",
                "reporting_status": "Cancelled / Refunded",
                "reported_at": None,
                "action_by": f"Approved by: {app_name or 'Admin'}",
                "approved_by": app_name or "Admin",
                "approved_time": e_dt,
                "refunded_by": app_name or "Staff",
                "refunded_time": e_dt,
                "initiated_by": app_name or "Staff",
                "referred_dr": "Self",
                "referred_non_dr": "—",
                "reason": exp.description or "Refund",
                "date_only": e_date,
                "time_only": e_time,
                "date": e_dt,
                "_sort_dt": exp.created_at
            })

        # -------------------------------------------------------------
        # 2. ACTIVE / TRANSFERRED / COMPLETED / PENDING / APPOINTMENT BOOKINGS
        # -------------------------------------------------------------
        bk_query = (
            db.session.query(TestBooking, User.name.label("creator_name"))
            .outerjoin(User, User.id == TestBooking.create_by)
        )
        if active_branch_ids:
            bk_query = bk_query.filter(TestBooking.branch_id.in_(active_branch_ids))
        if start_utc and end_utc:
            bk_query = bk_query.filter(TestBooking.create_at >= start_utc, TestBooking.create_at <= end_utc)

        bk_rows = bk_query.order_by(TestBooking.create_at.desc()).all()

        if bk_rows:
            bk_ids = [b.id for b, _ in bk_rows]
            all_related_ids = set(bk_ids)
            dest_ids = set()
            orig_ids = set()
            tr_in_ids = []

            for b, _ in bk_rows:
                if getattr(b, "transferred_to_booking_id", None):
                    all_related_ids.add(b.transferred_to_booking_id)
                    dest_ids.add(b.transferred_to_booking_id)
                if getattr(b, "transferred_from_booking_id", None):
                    all_related_ids.add(b.transferred_from_booking_id)
                    orig_ids.add(b.transferred_from_booking_id)
                if getattr(b, "is_transferred_in", False):
                    tr_in_ids.append(b.id)

            # Legacy transfer log fallback
            legacy_tl_map = {}
            if tr_in_ids:
                for tl in BookingTransferLog.query.filter(BookingTransferLog.new_booking_id.in_(tr_in_ids)).all():
                    legacy_tl_map[tl.new_booking_id] = tl
                    if tl.old_booking_id:
                        all_related_ids.add(tl.old_booking_id)
                        orig_ids.add(tl.old_booking_id)

            # Linked dest & orig bookings
            linked_bk_map = {}
            fetch_linked = list(dest_ids | orig_ids)
            if fetch_linked:
                for lbk in TestBooking.query.filter(TestBooking.id.in_(fetch_linked)).all():
                    linked_bk_map[lbk.id] = lbk

            # Batch tests + film status
            tests_by_bid = {}
            t_rows = (
                db.session.query(TestBookingDetails.booking_id, Test_registration.test_name, TestBookingDetails.film_issued)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(bk_ids))
                .all()
            )
            for tbid, tname, fissued in t_rows:
                tests_by_bid.setdefault(tbid, []).append((tname, bool(fissued)))

            # Batch DoctorReportingdetails + DoctorReportData (to get exact return timestamp!)
            rep_by_bid = {}
            r_rows = (
                db.session.query(
                    DoctorReportingdetails.booking_id,
                    DoctorReportingdetails.status,
                    DoctorReportingdetails.report_at,
                    DoctorReportingdetails.report_details_id,
                    User.name.label("dr_name")
                )
                .outerjoin(User, cast(User.id, String) == DoctorReportingdetails.doctor_id)
                .filter(
                    DoctorReportingdetails.booking_id.in_([str(i) for i in all_related_ids]),
                    DoctorReportingdetails.is_active == True
                )
                .all()
            )
            # Also load DoctorReportData timestamps by booking_id / id
            rd_time_by_bid = {}
            rd_time_by_id = {}
            for rd_id, rd_bid, rd_dt in db.session.query(DoctorReportData.id, DoctorReportData.booking_id, DoctorReportData.created_at).filter(DoctorReportData.booking_id.in_([str(i) for i in all_related_ids])).all():
                rd_time_by_id[rd_id] = rd_dt
                try:
                    b_int = int(rd_bid)
                    if b_int not in rd_time_by_bid or (rd_dt and (not rd_time_by_bid[b_int] or rd_dt > rd_time_by_bid[b_int])):
                        rd_time_by_bid[b_int] = rd_dt
                except Exception:
                    pass

            for dr_bid, dr_st, dr_rep_at, dr_rd_id, dr_nm in r_rows:
                try:
                    bid_int = int(dr_bid)
                    ret_dt = rd_time_by_id.get(dr_rd_id) or rd_time_by_bid.get(bid_int) or dr_rep_at
                    prev = rep_by_bid.get(bid_int)
                    if not prev or dr_st == "Reported":
                        rep_by_bid[bid_int] = {
                            "status": dr_st,
                            "doctor_name": dr_nm or "Radiologist",
                            "assigned_at": dr_rep_at,
                            "returned_at": ret_dt if dr_st == "Reported" else None
                        }
                except Exception:
                    pass

            # Batch Referred providers map (resolves integer IDs like "1", "2", "4" to real Doctor names!)
            ref_map = {rf.id: rf for rf in Referred.query.all()}

            # Batch ReferralShares with "To Whom" (Referred) and "By Whom" (Expense.created_by or Share.created_by)
            ShareCreator = aliased(User)
            ExpCreator = aliased(User)
            shares_by_bid = {}
            sh_rows = (
                db.session.query(
                    ReferralShare,
                    Referred.name.label("prov_name"),
                    ShareCreator.name.label("sh_creator_name"),
                    ExpCreator.name.label("exp_creator_name")
                )
                .outerjoin(Referred, Referred.id == ReferralShare.referred_id)
                .outerjoin(ShareCreator, ShareCreator.id == ReferralShare.created_by)
                .outerjoin(Expenses, Expenses.id == ReferralShare.expense_id)
                .outerjoin(ExpCreator, ExpCreator.id == Expenses.created_by)
                .filter(ReferralShare.booking_id.in_(list(all_related_ids)))
                .all()
            )
            for sh, pnm, sh_c_nm, exp_c_nm in sh_rows:
                shares_by_bid[sh.booking_id] = {
                    "amount": float(sh.share_amount or 0),
                    "is_paid": bool(sh.is_paid),
                    "branch_id": sh.branch_id,
                    "to_whom": pnm or "Provider",
                    "by_whom": exp_c_nm or sh_c_nm or "Staff",
                    "paid_at": to_local(sh.paid_at, "%d-%m-%Y %I:%M:%S %p") if sh.paid_at else None
                }

            # Batch DueClearance transactions across all related bookings
            dc_by_bid = {}
            dc_rows = (
                db.session.query(
                    PaymentTransaction.id,
                    PaymentTransaction.booking_id,
                    PaymentTransaction.payment_date,
                    PaymentTransaction.branch_id,
                    PaymentTransaction.amount,
                    User.name.label("cleared_by_name")
                )
                .outerjoin(User, User.id == PaymentTransaction.created_by)
                .filter(
                    PaymentTransaction.booking_id.in_(list(all_related_ids)),
                    PaymentTransaction.transaction_type == "DueClearance"
                )
                .order_by(PaymentTransaction.payment_date.desc())
                .all()
            )
            for dc in dc_rows:
                if dc.booking_id not in dc_by_bid:
                    dc_by_bid[dc.booking_id] = {
                        "txn_id": dc.id,
                        "date_short": to_local(dc.payment_date, "%d/%m/%Y") if dc.payment_date else None,
                        "datetime": to_local(dc.payment_date, "%d-%m-%Y %I:%M:%S %p") if dc.payment_date else None,
                        "cleared_by": dc.cleared_by_name or "Staff",
                        "branch_id": dc.branch_id
                    }

            # Batch FilmIssueLog counts & latest entry across all related bookings
            film_log_count_by_bid = {}
            film_log_latest_by_bid = {}
            fl_rows = (
                db.session.query(FilmIssueLog.booking_id, FilmIssueLog.action, FilmIssueLog.test_name, User.name.label("u_name"), FilmIssueLog.branch_id)
                .outerjoin(User, User.id == FilmIssueLog.user_id)
                .filter(FilmIssueLog.booking_id.in_(list(all_related_ids)))
                .order_by(FilmIssueLog.created_at.desc())
                .all()
            )
            for fl_bid, fl_act, fl_test, fl_user, fl_br in fl_rows:
                film_log_count_by_bid[fl_bid] = film_log_count_by_bid.get(fl_bid, 0) + 1
                if fl_bid not in film_log_latest_by_bid:
                    film_log_latest_by_bid[fl_bid] = f"{fl_act}: {fl_test} ({fl_user or 'Staff'}, {short_br(fl_br)})"

            for b, creator_name in bk_rows:
                is_tr_out = bool(getattr(b, "is_transferred_out", False))
                is_tr_in = bool(getattr(b, "is_transferred_in", False))
                legacy_tl = legacy_tl_map.get(b.id) if is_tr_in else None

                to_bk_id = getattr(b, "transferred_to_booking_id", None)
                from_bk_id = getattr(b, "transferred_from_booking_id", None) or (legacy_tl.old_booking_id if legacy_tl else None)
                to_br_id = getattr(b, "transferred_to_branch_id", None)
                from_br_id = getattr(b, "transferred_from_branch_id", None) or (legacy_tl.from_branch_id if legacy_tl else None)

                dest_bk = linked_bk_map.get(to_bk_id) if to_bk_id else None
                orig_bk = linked_bk_map.get(from_bk_id) if from_bk_id else None

                # Tests & Film Progress
                t_list = tests_by_bid.get(b.id, [])
                tests_summary = ", ".join([tn for tn, _ in t_list]) if t_list else "No Tests"
                films_total = len(t_list)
                films_issued = sum(1 for _, fi in t_list if fi)
                films_summary = f"{films_issued}/{films_total} Films Issued" if films_total > 0 else ""

                # Film activity count across both linked IDs
                linked_id = to_bk_id if is_tr_out else (from_bk_id if is_tr_in else None)
                fl_count = film_log_count_by_bid.get(b.id, 0) + (film_log_count_by_bid.get(linked_id, 0) if linked_id else 0)
                fl_latest = film_log_latest_by_bid.get(b.id) or (film_log_latest_by_bid.get(linked_id) if linked_id else "")

                # Explicit Reporting / Assignment Status + Return Timestamp
                rep_info = rep_by_bid.get(b.id) or (rep_by_bid.get(linked_id) if linked_id else None)
                if rep_info:
                    r_st = rep_info["status"]
                    r_dr = str(rep_info["doctor_name"] or "Radiologist").strip()
                    dr_disp = r_dr if r_dr.lower().startswith("dr") else f"Dr. {r_dr}"
                    if r_st == "Reported":
                        ret_str = to_local(rep_info["returned_at"], "%d-%m-%Y %I:%M:%S %p") if rep_info["returned_at"] else None
                        reporting_state = "reported"
                        reporting_status = f"Reported by {dr_disp}"
                        reported_at = ret_str
                    else:
                        reporting_state = "assigned_pending"
                        reporting_status = f"Assigned to {dr_disp} — Result Pending"
                        reported_at = None
                else:
                    reporting_state = "not_assigned"
                    reporting_status = "Not Assigned to Dr"
                    reported_at = None

                # Exact Per-Branch Cash Split using ACTUAL BRANCH NAMES
                if is_tr_out:
                    orig_cash = float(getattr(b, "transferred_cash_held", 0) or 0)
                    dest_total_paid = float(dest_bk.paid_amount or orig_cash) if dest_bk else orig_cash
                    dest_cash = max(0.0, round(dest_total_paid - orig_cash, 2))
                    eff_due = float(dest_bk.due_amount or 0) if dest_bk else 0.0
                    combined_paid = round(orig_cash + dest_cash, 2)
                    parts = []
                    if orig_cash > 0:
                        parts.append(f"{short_br(b.branch_id)}: Rs. {orig_cash:,.0f}")
                    if dest_cash > 0:
                        parts.append(f"{short_br(to_br_id)}: Rs. {dest_cash:,.0f}")
                    cash_split_text = " | ".join(parts) if parts else f"{short_br(b.branch_id)}: Rs. 0"
                elif is_tr_in:
                    orig_cash = float(orig_bk.transferred_cash_held or 0) if orig_bk else float(legacy_tl.transferred_cash_held or 0) if legacy_tl else 0.0
                    dest_total_paid = float(b.paid_amount or 0)
                    dest_cash = max(0.0, round(dest_total_paid - orig_cash, 2))
                    eff_due = float(b.due_amount or 0)
                    combined_paid = dest_total_paid
                    parts = []
                    if dest_cash > 0:
                        parts.append(f"{short_br(b.branch_id)}: Rs. {dest_cash:,.0f}")
                    if orig_cash > 0:
                        parts.append(f"{short_br(from_br_id)}: Rs. {orig_cash:,.0f}")
                    cash_split_text = " | ".join(parts) if parts else f"{short_br(b.branch_id)}: Rs. 0"
                else:
                    combined_paid = float(b.paid_amount or 0)
                    eff_due = float(b.due_amount or 0)
                    cash_split_text = ""

                # Due clearance info across both linked IDs
                dc_info = dc_by_bid.get(b.id) or (dc_by_bid.get(linked_id) if linked_id else None)
                due_cleared_at = dc_info["date_short"] if (dc_info and eff_due <= 0.01) else None
                due_cleared_by = dc_info["cleared_by"] if dc_info else None
                due_cleared_branch = short_br(dc_info["branch_id"]) if dc_info else None
                last_due_txn_id = dc_info["txn_id"] if dc_info else None

                # Dual Referral Shares (Issued vs Not Issued, To Whom & By Whom)
                share_items = []
                loc_sh = shares_by_bid.get(b.id)
                if loc_sh:
                    share_items.append({
                        "branch": short_br(loc_sh["branch_id"] or b.branch_id),
                        "amount": loc_sh["amount"],
                        "is_paid": loc_sh["is_paid"],
                        "to_whom": loc_sh["to_whom"],
                        "by_whom": loc_sh["by_whom"],
                        "paid_at": loc_sh["paid_at"]
                    })
                if linked_id:
                    lnk_sh = shares_by_bid.get(linked_id)
                    if lnk_sh:
                        lnk_br = lnk_sh["branch_id"] or (to_br_id if is_tr_out else from_br_id)
                        share_items.append({
                            "branch": short_br(lnk_br),
                            "amount": lnk_sh["amount"],
                            "is_paid": lnk_sh["is_paid"],
                            "to_whom": lnk_sh["to_whom"],
                            "by_whom": lnk_sh["by_whom"],
                            "paid_at": lnk_sh["paid_at"]
                        })

                share_summary_parts = []
                for si in share_items:
                    if si["is_paid"]:
                        share_summary_parts.append(f"Issued Rs. {si['amount']:,.0f} to {si['to_whom']} by {si['by_whom']} ({si['branch']})")
                    elif si["amount"] > 0:
                        share_summary_parts.append(f"Not Issued Rs. {si['amount']:,.0f} ({si['to_whom']}, {si['branch']})")
                share_summary = " | ".join(share_summary_parts)

                # Resolve Referring Doctor (FIXES "Dr: 1", "Dr: 4" -> actual Doctor Name!)
                ref_dr = "Self"
                if b.referred_dr is not None and str(b.referred_dr).strip():
                    s_dr = str(b.referred_dr).strip()
                    if s_dr.isdigit() and int(s_dr) in ref_map:
                        ref_dr = ref_map[int(s_dr)].name
                    else:
                        ref_dr = s_dr

                # Resolve Non-Doctor Referral
                ref_non_dr = "—"
                if b.referred_non_dr is not None and str(b.referred_non_dr).strip():
                    s_ndr = str(b.referred_non_dr).strip()
                    if s_ndr.isdigit() and int(s_ndr) in ref_map:
                        ref_non_dr = ref_map[int(s_ndr)].name
                    else:
                        ref_non_dr = s_ndr
                elif b.give_share_to is not None and str(b.give_share_to).strip():
                    s_gst = str(b.give_share_to).strip()
                    if s_gst.isdigit() and int(s_gst) in ref_map:
                        g_obj = ref_map[int(s_gst)]
                        if not g_obj.is_doctor:
                            ref_non_dr = g_obj.name

                # Determine Primary Status Key & Badge
                if is_tr_out:
                    st_key = "transferred"
                    st_label = f"Transferred Out -> {short_br(to_br_id)}"
                    st_badge = "warning"
                elif is_tr_in:
                    st_key = "transferred"
                    st_label = f"Transferred In <- {short_br(from_br_id)}"
                    st_badge = "primary"
                elif b.is_appointment:
                    st_key = "appointment"
                    st_label = "Appointment"
                    st_badge = "info"
                elif reporting_state == "reported":
                    st_key = "completed"
                    st_label = f"Reported ({dr_disp})"
                    st_badge = "success"
                else:
                    st_key = "pending"
                    st_label = "Due Pending" if eff_due > 0 else ("Assigned to Dr" if reporting_state == "assigned_pending" else "Active / Pending")
                    st_badge = "warning" if eff_due > 0 else ("info" if reporting_state == "assigned_pending" else "secondary")

                b_date = to_local(b.create_at, "%d-%m-%Y") if b.create_at else "—"
                b_time = to_local(b.create_at, "%I:%M:%S %p") if b.create_at else ""
                b_dt = f"{b_date} {b_time}".strip()

                reason_parts = []
                if getattr(b, "transfer_reason", None):
                    reason_parts.append(b.transfer_reason)
                if fl_latest:
                    reason_parts.append(fl_latest)
                reason_text = " | ".join(reason_parts) if reason_parts else "—"

                action_label = f"Booked by {creator_name or 'Staff'} ({short_br(b.branch_id)})"
                if due_cleared_at:
                    action_label += f" | Due cleared by {due_cleared_by} ({due_cleared_branch})"

                disp_bid = b.display_id
                cases.append({
                    "id": f"BK-{disp_bid}",
                    "booking_id": b.id,
                    "display_booking_id": disp_bid,
                    "is_transferred_in": is_tr_in,
                    "branch_id": b.branch_id,
                    "branch_name": short_br(b.branch_id),
                    "mr_no": b.mr_no or "—",
                    "patient_name": b.patient_name or "Patient",
                    "contact_no": b.contact_no or "—",
                    "tests_summary": tests_summary,
                    "status": st_label,
                    "status_key": st_key,
                    "status_badge": st_badge,
                    "amount": combined_paid if (is_tr_out or is_tr_in) else float(b.net_receivable or b.total_amount or 0),
                    "total_amount": float(b.total_amount or b.net_receivable or 0),
                    "paid_amount": combined_paid,
                    "due_amount": eff_due,
                    "cash_split_text": cash_split_text,
                    "due_cleared_at": due_cleared_at,
                    "due_cleared_by": due_cleared_by,
                    "due_cleared_branch": due_cleared_branch,
                    "last_due_txn_id": last_due_txn_id,
                    "share_items": share_items,
                    "share_summary": share_summary,
                    "films_summary": films_summary,
                    "films_issued_count": films_issued,
                    "films_total_count": films_total,
                    "film_log_count": fl_count,
                    "reporting_state": reporting_state,
                    "reporting_status": reporting_status,
                    "reported_at": reported_at,
                    "action_by": action_label,
                    "approved_by": creator_name or "Staff",
                    "approved_time": b_dt,
                    "refunded_by": "—",
                    "refunded_time": "—",
                    "referred_dr": ref_dr,
                    "referred_non_dr": ref_non_dr,
                    "reason": reason_text,
                    "date_only": b_date,
                    "time_only": b_time,
                    "date": b_dt,
                    "_sort_dt": b.create_at
                })

        # Sort newest first
        cases.sort(key=lambda c: c.get("_sort_dt") or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

        # Apply Master Search across all fields before computing counts
        if q_lower:
            def _norm_compact(s):
                return _re.sub(r"[\s\-#_]+", "", str(s or "").lower())

            q_compact = _norm_compact(q_lower)
            q_tokens = [t for t in q_lower.split() if t]

            def _matches(c):
                bk_id_val = str(c.get("booking_id") or "").strip()
                disp_id_val = str(c.get("display_booking_id") or "").strip()
                aliases = []
                if bk_id_val.isdigit():
                    aliases.extend([f"bk-{bk_id_val}", f"bk{bk_id_val}"])
                if disp_id_val.isdigit():
                    aliases.extend([f"bk-{disp_id_val}", f"bk{disp_id_val}"])

                fields = [
                    c.get("id", ""),
                    bk_id_val,
                    disp_id_val,
                    c.get("branch_name", ""),
                    c.get("mr_no", ""),
                    c.get("patient_name", ""),
                    c.get("contact_no", ""),
                    c.get("tests_summary", ""),
                    c.get("status", ""),
                    c.get("reporting_status", ""),
                    c.get("reported_at", ""),
                    c.get("cash_split_text", ""),
                    c.get("share_summary", ""),
                    c.get("referred_dr", ""),
                    c.get("referred_non_dr", ""),
                    c.get("approved_by", ""),
                    c.get("refunded_by", ""),
                    c.get("due_cleared_by", ""),
                    c.get("reason", ""),
                ] + aliases

                hay = " ".join(str(x) for x in fields).lower()
                if q_lower in hay:
                    return True

                hay_compact = _norm_compact(" ".join([
                    c.get("id", ""),
                    bk_id_val,
                    disp_id_val,
                    c.get("mr_no", ""),
                    c.get("contact_no", ""),
                    c.get("patient_name", ""),
                    c.get("branch_name", ""),
                    " ".join(aliases),
                ]))
                if q_compact and q_compact in hay_compact:
                    return True

                if len(q_tokens) > 1:
                    return all(
                        (tok in hay) or (_norm_compact(tok) and _norm_compact(tok) in hay_compact)
                        for tok in q_tokens
                    )
                return False

            cases = [c for c in cases if _matches(c)]

        # Deleted bookings count (for All Case Statuses -> Deleted Entries button badge)
        from app.models.test_booking import DeletedBookingLog
        del_cnt_q = DeletedBookingLog.query
        if branch_ids:
            del_cnt_q = del_cnt_q.filter(DeletedBookingLog.branch_id.in_(branch_ids))
        elif branch_id:
            del_cnt_q = del_cnt_q.filter(DeletedBookingLog.branch_id == branch_id)
        deleted_count = del_cnt_q.count()

        counts = {
            "all": len(cases),
            "refunded": sum(1 for c in cases if c["status_key"] == "refunded"),
            "transferred": sum(1 for c in cases if c["status_key"] == "transferred"),
            "completed": sum(1 for c in cases if c["status_key"] == "completed"),
            "pending": sum(1 for c in cases if c["status_key"] == "pending"),
            "appointment": sum(1 for c in cases if c["status_key"] == "appointment"),
            "due_cleared": sum(1 for c in cases if c.get("due_cleared_at")),
            "due_pending": sum(1 for c in cases if c["status_key"] != "refunded" and float(c.get("due_amount") or 0) > 0.01),
            "deleted": deleted_count
        }

        if status_filter and status_filter != "all":
            if status_filter == "due_cleared":
                filtered = [c for c in cases if c.get("due_cleared_at")]
            elif status_filter == "due_pending":
                filtered = [c for c in cases if c["status_key"] != "refunded" and float(c.get("due_amount") or 0) > 0.01]
            else:
                filtered = [c for c in cases if c["status_key"] == status_filter]
        else:
            filtered = cases

        for c in filtered:
            c.pop("_sort_dt", None)

        return {"data": filtered, "counts": counts}, 200

    except Exception as e:
        print(f"Error in get_master_case_statuses: {str(e)}")
        import traceback
        traceback.print_exc()
        return {"error": str(e)}, 500


def create_refund_approval_request_service(booking_id, user_id, branch_id, reason, pin_mismatch=False, refund_method="Cash"):
    """
    Creates a Pending remote refund approval request so an off-site Admin can
    review and one-click approve/process the refund from the Approvals tab.
    """
    try:
        from app.models.test_booking import RefundApprovalRequest, BookingTransferLog
        from app.models.branch import Branch
        from app.models.user import User
        from app.models.doctor_reporting_details import DoctorReportingdetails

        reason = (reason or "").strip()
        if not reason:
            return {"error": "Reason is required to request a refund."}, 400

        norm_method = (
            "Online"
            if any(k in str(refund_method or "").lower() for k in ("online", "bank", "card"))
            else "Cash"
        )
        if norm_method == "Online" and "[refund method: online]" not in reason.lower():
            reason = f"{reason} [Refund Method: Online]"

        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found."}, 404

        # 1. Check Radiologist Assignment (Same safety block as instant refund)
        ids_to_check = [str(booking.id)]
        linked_id = None
        if getattr(booking, "transferred_to_booking_id", None):
            linked_id = booking.transferred_to_booking_id
            ids_to_check.append(str(linked_id))
        elif getattr(booking, "transferred_from_booking_id", None):
            linked_id = booking.transferred_from_booking_id
            ids_to_check.append(str(linked_id))

        active_report = DoctorReportingdetails.query.filter(
            DoctorReportingdetails.booking_id.in_(ids_to_check),
            DoctorReportingdetails.is_active == True
        ).first()
        if active_report:
            doc_name = "a radiologist"
            if active_report.doctor_id:
                try:
                    du = db.session.query(User).get(int(active_report.doctor_id))
                    if du:
                        doc_name = f"Dr. {du.name}"
                except Exception:
                    pass
            return {"error": f"Refund not possible: This case has already been assigned to {doc_name} for reporting."}, 400

        if getattr(booking, "transferred_to_booking_id", None):
            dest_bk = TestBooking.query.get(booking.transferred_to_booking_id)
            if dest_bk and getattr(dest_bk, "sent_to_doctor", False):
                return {"error": "Refund not possible: This case has already been assigned to a radiologist at the destination branch."}, 400

        # 2. Check Issued Films on active local tests
        if not getattr(booking, "is_transferred_out", False):
            issued_detail = TestBookingDetails.query.filter_by(booking_id=booking.id, film_issued=True).first()
            if issued_detail:
                return {"error": "This booking contains ISSUED tests. Please untick/revert film status to Pending before requesting a refund."}, 400

        # 3. Prevent duplicate Pending request for same booking / linked pair
        pair_ids = [booking.id] + ([linked_id] if linked_id else [])
        existing_req = RefundApprovalRequest.query.filter(
            RefundApprovalRequest.status == "Pending",
            or_(
                RefundApprovalRequest.booking_id.in_(pair_ids),
                RefundApprovalRequest.linked_booking_id.in_(pair_ids)
            )
        ).first()
        if existing_req:
            return {"error": f"A remote refund approval request (REQ-{existing_req.id}) is already Pending Admin review for this case."}, 409

        # 4. Compute exact refund amount + cross-branch breakdown
        acting_branch_id = branch_id or booking.branch_id
        is_tr_out = bool(getattr(booking, "is_transferred_out", False))
        is_tr_in = bool(getattr(booking, "is_transferred_in", False))
        cash_breakdown = None

        if is_tr_out or is_tr_in:
            if is_tr_out:
                orig_bk = booking
                dest_bk = TestBooking.query.get(booking.transferred_to_booking_id) if getattr(booking, "transferred_to_booking_id", None) else None
                orig_br_id = orig_bk.branch_id
                dest_br_id = dest_bk.branch_id if dest_bk else getattr(orig_bk, "transferred_to_branch_id", None)
                orig_cash = float(orig_bk.transferred_cash_held or 0)
                dest_total_paid = float(dest_bk.paid_amount or orig_cash) if dest_bk else orig_cash
                dest_cash = max(0.0, round(dest_total_paid - orig_cash, 2))
            else:
                dest_bk = booking
                orig_bk = TestBooking.query.get(booking.transferred_from_booking_id) if getattr(booking, "transferred_from_booking_id", None) else None
                legacy_tl = BookingTransferLog.query.filter_by(new_booking_id=dest_bk.id).first() if not orig_bk else None
                orig_br_id = orig_bk.branch_id if orig_bk else (getattr(dest_bk, "transferred_from_branch_id", None) or (legacy_tl.from_branch_id if legacy_tl else None))
                dest_br_id = dest_bk.branch_id
                orig_cash = float(orig_bk.transferred_cash_held or 0) if orig_bk else float(legacy_tl.transferred_cash_held or 0) if legacy_tl else 0.0
                dest_total_paid = float(dest_bk.paid_amount or 0)
                dest_cash = max(0.0, round(dest_total_paid - orig_cash, 2))

            refund_amount = round(orig_cash + dest_cash, 2)
            orig_b = Branch.query.get(orig_br_id) if orig_br_id else None
            dest_b = Branch.query.get(dest_br_id) if dest_br_id else None
            o_nm = (orig_b.branch_name if orig_b else f"Branch #{orig_br_id}").replace(" Branch", "").strip()
            d_nm = (dest_b.branch_name if dest_b else f"Branch #{dest_br_id}").replace(" Branch", "").strip()
            parts = []
            if orig_cash > 0:
                parts.append(f"{o_nm}: Rs. {orig_cash:,.0f}")
            if dest_cash > 0:
                parts.append(f"{d_nm}: Rs. {dest_cash:,.0f}")
            cash_breakdown = " + ".join(parts) if parts else None
        else:
            refund_amount = float(booking.paid_amount or 0)

        test_rows = (
            db.session.query(Test_registration.test_name)
            .join(TestBookingDetails, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id == booking.id)
            .all()
        )
        tests_summary = ", ".join([t[0] for t in test_rows]) if test_rows else "All Booking Tests"

        req = RefundApprovalRequest(
            booking_id=booking.id,
            linked_booking_id=linked_id,
            mr_no=booking.mr_no,
            patient_name=booking.patient_name,
            contact_no=booking.contact_no,
            branch_id=acting_branch_id,
            refund_amount=Decimal(str(refund_amount)),
            cash_breakdown=cash_breakdown,
            tests_summary=tests_summary,
            reason=reason,
            requested_by=user_id,
            requested_at=datetime.now(timezone.utc),
            status="Pending"
        )
        db.session.add(req)
        db.session.commit()

        # Email all active Admins about the new refund approval request
        try:
            from app.utils.notification_flows import is_flow_enabled
            if not is_flow_enabled("email_refund_approval_request"):
                print(f"[Flow Disabled] Skipping email_refund_approval_request for REQ-{req.id}")
            else:
                from app.utils.email import send_email_async, build_refund_request_email
                from app.models.role import Role
                admins = db.session.query(User).filter(
                    or_(
                        User.role_id == 1,
                        User.role_id == db.session.query(Role.id).filter(Role.role == 'admin').scalar_subquery()
                    ),
                    User.is_active == True
                ).all()
                admin_emails = sorted({a.email.strip() for a in admins if a.email and "@" in a.email})
                if admin_emails:
                    requester = db.session.query(User).get(user_id) if user_id else None
                    br_obj = Branch.query.get(acting_branch_id) if acting_branch_id else None
                    approvals_url = None
                    try:
                        from flask import request as _flask_req, url_for as _url_for
                        approvals_url = _flask_req.host_url.rstrip("/") + _url_for("admin.view_approvals")
                    except Exception:
                        approvals_url = None
                    html_body, text_body = build_refund_request_email(
                        request_ref=f"REQ-{req.id}",
                        booking_id=booking.id,
                        mr_no=booking.mr_no,
                        patient_name=booking.patient_name,
                        refund_amount=refund_amount,
                        reason=reason,
                        branch_name=(br_obj.branch_name if br_obj else f"Branch #{acting_branch_id}"),
                        requested_by=(requester.name if requester else "Staff"),
                        requested_time_str=datetime.now().strftime("%Y-%m-%d %I:%M:%S %p"),
                        tests_summary=tests_summary,
                        cash_breakdown=cash_breakdown,
                        approvals_url=approvals_url,
                        pin_mismatch=pin_mismatch,
                    )
                    send_email_async(
                        to=admin_emails,
                        subject=f"Refund Approval Needed: REQ-{req.id} - {booking.patient_name} (Rs. {float(refund_amount):,.0f})",
                        html_body=html_body,
                        text_body=text_body,
                    )
        except Exception as mail_err:
            print("Failed to dispatch refund request email:", mail_err)

        return {
            "message": f"Remote refund approval request REQ-{req.id} (Rs. {refund_amount:,.0f}) sent to Admin! Once Admin approves from the Approvals tab, the refund will be processed automatically.",
            "request_id": req.id,
            "refund_amount": refund_amount
        }, 201
    except Exception as e:
        db.session.rollback()
        print("Error in create_refund_approval_request_service:", e)
        return {"error": str(e)}, 500


def get_branch_refund_history_service(branch_id, user_role="", from_date=None, to_date=None, search_query=None, scope="branch"):
    """
    Returns full Refund History (completed BookingRefundLog + remote RefundApprovalRequest status)
    for the View Bookings Refund History modal.
    """
    try:
        from app.models.test_booking import BookingRefundLog, RefundApprovalRequest
        from app.models.branch import Branch
        from app.models.user import User
        from sqlalchemy.orm import aliased

        branch_map = {br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip() for br in Branch.query.all()}
        AppU = aliased(User)
        InitU = aliased(User)

        filter_all_branches = (user_role == "admin" and scope == "all")

        # 1. Completed Refunds
        q = (
            db.session.query(
                BookingRefundLog,
                AppU.name.label("approver_name"),
                InitU.name.label("initiator_name")
            )
            .outerjoin(AppU, AppU.id == BookingRefundLog.approved_by_user_id)
            .outerjoin(InitU, InitU.id == BookingRefundLog.initiated_by_user_id)
        )
        if not filter_all_branches and branch_id:
            q = q.filter(BookingRefundLog.branch_id == int(branch_id))
        if from_date and to_date:
            s_utc, e_utc = get_lab_date_bounds(from_date, to_date, int(branch_id) if branch_id else 1)
            q = q.filter(BookingRefundLog.created_at >= s_utc, BookingRefundLog.created_at <= e_utc)

        rows = q.order_by(BookingRefundLog.created_at.desc()).limit(300).all()
        refunds = []
        total_refunded = 0.0
        for r, app_nm, init_nm in rows:
            amt = float(r.refund_amount or 0)
            reason_txt = r.reason or ""
            approval_mode = "Remote Approval" if "[Approved Remotely by Admin]" in reason_txt else "On-Site PIN"
            entry = {
                "id": r.id,
                "ref": f"REF-{r.id}",
                "booking_id": r.booking_id,
                "booking_date": to_local(r.created_at, "%d-%m-%Y %I:%M:%S %p") if r.created_at else None,
                "mr_no": r.mr_no or "-",
                "patient_name": r.patient_name or "Patient",
                "contact_no": r.contact_no or "-",
                "branch_id": r.branch_id,
                "branch_name": branch_map.get(r.branch_id, f"Branch #{r.branch_id}"),
                "refund_amount": amt,
                "tests_summary": r.tests_summary or "-",
                "reason": reason_txt or "-",
                "approved_by": app_nm or "Admin",
                "initiated_by": init_nm or "Staff",
                "approval_mode": approval_mode,
                "datetime": to_local(r.created_at, "%d-%m-%Y %I:%M:%S %p") if r.created_at else "-"
            }
            if search_query and search_query.strip():
                ql = search_query.strip().lower()
                hay = f"{entry['ref']} {entry['booking_id']} {entry['patient_name']} {entry['mr_no']} {entry['contact_no']} {entry['branch_name']} {entry['tests_summary']} {entry['reason']} {entry['approved_by']} {entry['initiated_by']}".lower()
                if ql not in hay:
                    continue
            total_refunded += amt
            refunds.append(entry)

        # 2. Remote Refund Requests (so staff & admin can see Pending/Approved/Rejected statuses live)
        ReqU = aliased(User)
        RevU = aliased(User)
        rq = (
            db.session.query(
                RefundApprovalRequest,
                ReqU.name.label("req_by_name"),
                RevU.name.label("rev_by_name"),
                TestBooking.create_at.label("booking_created_at")
            )
            .outerjoin(ReqU, ReqU.id == RefundApprovalRequest.requested_by)
            .outerjoin(RevU, RevU.id == RefundApprovalRequest.reviewed_by)
            .outerjoin(TestBooking, TestBooking.id == RefundApprovalRequest.booking_id)
        )
        if not filter_all_branches and branch_id:
            rq = rq.filter(RefundApprovalRequest.branch_id == int(branch_id))
        req_rows = rq.order_by(RefundApprovalRequest.requested_at.desc()).limit(150).all()

        requests_list = []
        pending_count = 0
        for req, req_nm, rev_nm, bk_created_at in req_rows:
            if req.status == "Pending":
                pending_count += 1
            item = {
                "id": req.id,
                "ref": f"REQ-{req.id}",
                "booking_id": req.booking_id,
                "booking_date": to_local(bk_created_at, "%d-%m-%Y %I:%M:%S %p") if bk_created_at else None,
                "mr_no": req.mr_no or "-",
                "patient_name": req.patient_name or "Patient",
                "contact_no": req.contact_no or "-",
                "branch_id": req.branch_id,
                "branch_name": branch_map.get(req.branch_id, f"Branch #{req.branch_id}"),
                "refund_amount": float(req.refund_amount or 0),
                "cash_breakdown": req.cash_breakdown,
                "tests_summary": req.tests_summary or "-",
                "reason": req.reason or "-",
                "requested_by": req_nm or "Staff",
                "requested_at": to_local(req.requested_at, "%d-%m-%Y %I:%M:%S %p") if req.requested_at else "-",
                "status": req.status,
                "reviewed_by": rev_nm,
                "reviewed_at": to_local(req.reviewed_at, "%d-%m-%Y %I:%M:%S %p") if req.reviewed_at else None,
                "admin_note": req.admin_note
            }
            if search_query and search_query.strip():
                ql = search_query.strip().lower()
                hay = f"{item['ref']} {item['booking_id']} {item['patient_name']} {item['mr_no']} {item['branch_name']} {item['reason']} {item['requested_by']} {item['status']}".lower()
                if ql not in hay:
                    continue
            requests_list.append(item)

        return {
            "refunds": refunds,
            "requests": requests_list,
            "summary": {
                "total_refunds_count": len(refunds),
                "total_refunded_amount": round(total_refunded, 2) if user_role == "admin" else None,
                "pending_requests_count": pending_count
            },
            "is_admin": user_role == "admin",
            "current_branch_name": branch_map.get(int(branch_id), "Current Branch") if branch_id else "All Branches"
        }, 200
    except Exception as e:
        print("Error in get_branch_refund_history_service:", e)
        return {"error": str(e)}, 500


def get_recent_refund_notifications_service(branch_id, user_role=""):
    """
    Lightweight polling endpoint for View Bookings live refund banners:
    returns active Pending requests and recently Approved/Rejected requests (last 30 mins)
    for the current branch so staff immediately see a persistent confirmation banner when
    Admin approves or rejects remotely.
    """
    try:
        from app.models.test_booking import RefundApprovalRequest
        from app.models.branch import Branch
        from app.models.user import User
        from sqlalchemy.orm import aliased
        from datetime import timedelta

        branch_map = {br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip() for br in Branch.query.all()}
        ReqU = aliased(User)
        RevU = aliased(User)
        cutoff_utc = datetime.now(timezone.utc) - timedelta(minutes=30)

        base_q = (
            db.session.query(
                RefundApprovalRequest,
                ReqU.name.label("req_by_name"),
                RevU.name.label("rev_by_name")
            )
            .outerjoin(ReqU, ReqU.id == RefundApprovalRequest.requested_by)
            .outerjoin(RevU, RevU.id == RefundApprovalRequest.reviewed_by)
        )
        if branch_id:
            base_q = base_q.filter(RefundApprovalRequest.branch_id == int(branch_id))

        pending_rows = (
            base_q.filter(RefundApprovalRequest.status == "Pending")
            .order_by(RefundApprovalRequest.requested_at.desc())
            .limit(20)
            .all()
        )
        reviewed_rows = (
            base_q.filter(
                RefundApprovalRequest.status.in_(["Approved", "Rejected"]),
                RefundApprovalRequest.reviewed_at >= cutoff_utc
            )
            .order_by(RefundApprovalRequest.reviewed_at.desc())
            .limit(20)
            .all()
        )

        def _fmt(req, req_nm, rev_nm):
            return {
                "id": req.id,
                "ref": f"REQ-{req.id}",
                "booking_id": req.booking_id,
                "mr_no": req.mr_no or "-",
                "patient_name": req.patient_name or "Patient",
                "branch_name": branch_map.get(req.branch_id, f"Branch #{req.branch_id}"),
                "refund_amount": float(req.refund_amount or 0),
                "tests_summary": req.tests_summary or "-",
                "reason": req.reason or "-",
                "status": req.status,
                "requested_by": req_nm or "Staff",
                "requested_at": to_local(req.requested_at, "%I:%M:%S %p") if req.requested_at else "-",
                "reviewed_by": rev_nm or "Admin",
                "reviewed_at": to_local(req.reviewed_at, "%d-%m-%Y %I:%M:%S %p") if req.reviewed_at else None,
                "admin_note": req.admin_note
            }

        return {
            "pending": [_fmt(r, qn, vn) for r, qn, vn in pending_rows],
            "recent_reviewed": [_fmt(r, qn, vn) for r, qn, vn in reviewed_rows]
        }, 200
    except Exception as e:
        print("Error in get_recent_refund_notifications_service:", e)
        return {"pending": [], "recent_reviewed": [], "error": str(e)}, 500


def get_referral_share_history_service(branch_id, user_role="", from_date=None, to_date=None, search_query=None, scope="branch"):
    """
    Returns detailed Referral Share Issuance History for both Admin and Staff:
    what shares were issued, to whom, who issued them, at which branch, and
    who created the original booking.
    """
    try:
        from app.models.referred import ReferralShare, Referred
        from app.models.expenses import Expenses
        from app.models.branch import Branch
        from app.models.user import User
        from sqlalchemy.orm import aliased

        branch_map = {
            br.id: (br.branch_name or f"Branch #{br.id}").replace(" Branch", "").strip()
            for br in Branch.query.all()
        }

        BookingCreator = aliased(User)
        ShareCreator = aliased(User)
        ExpenseIssuer = aliased(User)

        filter_all_branches = (user_role == "admin" and scope == "all")

        q = (
            db.session.query(
                ReferralShare,
                Referred.name.label("referred_name"),
                Referred.is_doctor.label("referred_is_doctor"),
                TestBooking.mr_no.label("mr_no"),
                TestBooking.patient_name.label("patient_name"),
                TestBooking.net_receivable.label("booking_amount"),
                TestBooking.create_at.label("booking_created_at"),
                TestBooking.branch_id.label("booking_branch_id"),
                BookingCreator.name.label("booking_created_by_name"),
                ShareCreator.name.label("share_created_by_name"),
                Expenses.description.label("expense_desc"),
                Expenses.branch_id.label("expense_branch_id"),
                ExpenseIssuer.name.label("expense_issued_by_name"),
            )
            .outerjoin(Referred, Referred.id == ReferralShare.referred_id)
            .outerjoin(TestBooking, TestBooking.id == ReferralShare.booking_id)
            .outerjoin(BookingCreator, BookingCreator.id == TestBooking.create_by)
            .outerjoin(ShareCreator, ShareCreator.id == ReferralShare.created_by)
            .outerjoin(Expenses, Expenses.id == ReferralShare.expense_id)
            .outerjoin(ExpenseIssuer, ExpenseIssuer.id == Expenses.created_by)
            .filter(ReferralShare.is_paid == True)
        )

        if not filter_all_branches and branch_id:
            bid = int(branch_id)
            q = q.filter(
                or_(
                    ReferralShare.branch_id == bid,
                    Expenses.branch_id == bid,
                    and_(ReferralShare.branch_id == None, TestBooking.branch_id == bid)
                )
            )

        if from_date and to_date:
            s_utc, e_utc = get_lab_date_bounds(from_date, to_date, int(branch_id) if branch_id else 1)
            q = q.filter(
                or_(
                    and_(ReferralShare.paid_at != None, ReferralShare.paid_at >= s_utc, ReferralShare.paid_at <= e_utc),
                    and_(ReferralShare.paid_at == None, ReferralShare.created_at >= s_utc, ReferralShare.created_at <= e_utc)
                )
            )

        rows = q.order_by(ReferralShare.paid_at.desc(), ReferralShare.created_at.desc()).limit(400).all()

        # Batch-load test names for returned bookings
        b_ids = list({r[0].booking_id for r in rows if r[0].booking_id})
        tests_by_booking = {}
        if b_ids:
            t_rows = (
                db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(b_ids))
                .all()
            )
            for bid_val, tname in t_rows:
                tests_by_booking.setdefault(bid_val, []).append(tname)

        items = []
        total_issued = 0.0
        for row in rows:
            rs = row[0]
            ref_name = row.referred_name or f"Provider #{rs.referred_id}"
            is_doc = bool(row.referred_is_doctor)
            if is_doc and not ref_name.lower().startswith("dr"):
                ref_display = f"Dr. {ref_name}"
            else:
                ref_display = ref_name

            issuing_bid = rs.branch_id or row.expense_branch_id or row.booking_branch_id
            booking_bid = row.booking_branch_id or issuing_bid
            issued_by = row.expense_issued_by_name or row.share_created_by_name or "Staff"
            booked_by = row.booking_created_by_name or "Staff"
            amt = float(rs.share_amount or 0)
            tests_str = ", ".join(tests_by_booking.get(rs.booking_id, [])) or "-"
            issued_dt = rs.paid_at or rs.created_at

            entry = {
                "id": rs.id,
                "booking_id": rs.booking_id,
                "mr_no": row.mr_no or "-",
                "patient_name": row.patient_name or "Patient (Refunded/Archived)",
                "booking_amount": float(row.booking_amount or 0),
                "booking_date": to_local(row.booking_created_at, "%d-%m-%Y %I:%M:%S %p") if row.booking_created_at else "-",
                "booking_created_by": booked_by,
                "booking_branch_name": branch_map.get(booking_bid, f"Branch #{booking_bid}") if booking_bid else "-",
                "referred_name": ref_display,
                "is_doctor": is_doc,
                "share_amount": amt,
                "issued_by": issued_by,
                "issuing_branch_name": branch_map.get(issuing_bid, f"Branch #{issuing_bid}") if issuing_bid else "-",
                "issued_at": to_local(issued_dt, "%d-%m-%Y %I:%M:%S %p") if issued_dt else "-",
                "tests_summary": tests_str,
                "notes": row.expense_desc or ""
            }

            if search_query and search_query.strip():
                ql = search_query.strip().lower()
                hay = (
                    f"{entry['booking_id']} {entry['mr_no']} {entry['patient_name']} "
                    f"{entry['referred_name']} {entry['issued_by']} {entry['booking_created_by']} "
                    f"{entry['issuing_branch_name']} {entry['booking_branch_name']} "
                    f"{entry['tests_summary']} {entry['notes']}"
                ).lower()
                if ql not in hay:
                    continue

            total_issued += amt
            items.append(entry)

        return {
            "items": items,
            "summary": {
                "count": len(items),
                "total_issued_amount": round(total_issued, 2)
            },
            "is_admin": user_role == "admin",
            "current_branch_name": branch_map.get(int(branch_id), "Current Branch") if branch_id else "All Branches"
        }, 200
    except Exception as e:
        print("Error in get_referral_share_history_service:", e)
        return {"error": str(e)}, 500


def get_incoming_transfer_notifications_service(branch_id):
    """
    Returns recent (last 48h) active incoming transferred bookings for the given branch,
    including patient name, origin branch, transferred-by user, tests, and live dues status.
    """
    try:
        from datetime import timedelta

        if not branch_id:
            return {"items": []}, 200

        cutoff_utc = datetime.now(timezone.utc) - timedelta(hours=48)
        rows = (
            db.session.query(
                BookingTransferLog,
                TestBooking,
                Branch.branch_name.label("from_branch_name"),
                User.name.label("transferred_by_name")
            )
            .join(TestBooking, TestBooking.id == BookingTransferLog.new_booking_id)
            .outerjoin(Branch, Branch.id == BookingTransferLog.from_branch_id)
            .outerjoin(User, User.id == BookingTransferLog.transferred_by_user_id)
            .filter(
                BookingTransferLog.to_branch_id == int(branch_id),
                BookingTransferLog.transferred_at >= cutoff_utc,
                TestBooking.is_queued == False
            )
            .order_by(BookingTransferLog.transferred_at.desc())
            .limit(25)
            .all()
        )

        new_bids = [bk.id for _, bk, _, _ in rows]
        tests_map = {}
        if new_bids:
            t_rows = (
                db.session.query(TestBookingDetails.booking_id, Test_registration.test_name)
                .join(Test_registration, Test_registration.id == TestBookingDetails.test_id)
                .filter(TestBookingDetails.booking_id.in_(new_bids))
                .all()
            )
            for bid, tname in t_rows:
                tests_map.setdefault(bid, []).append(tname)

        items = []
        for log, bk, from_bname, tr_by_name in rows:
            due_val = round(float(bk.due_amount or 0), 2)
            paid_val = round(float(bk.paid_amount or 0), 2)
            total_val = round(float(bk.total_amount or bk.net_receivable or 0), 2)
            items.append({
                "id": log.id,
                "new_booking_id": bk.id,
                "old_booking_id": log.old_booking_id,
                "display_booking_id": bk.display_id,
                "is_queued": bool(bk.is_queued),
                "patient_name": bk.patient_name or log.patient_name or "Patient",
                "mr_no": bk.mr_no or log.mr_no or "-",
                "from_branch_name": (from_bname or f"Branch #{log.from_branch_id}").replace(" Branch", "").strip(),
                "transferred_by": tr_by_name or "Staff",
                "transferred_at": to_local(log.transferred_at, "%d-%m-%Y %I:%M:%S %p") if log.transferred_at else "-",
                "transferred_time": to_local(log.transferred_at, "%I:%M:%S %p") if log.transferred_at else "",
                "reason": (log.reason or "").strip(),
                "tests_summary": ", ".join(tests_map.get(bk.id, [])) or "Diagnostic Test",
                "total_amount": total_val,
                "paid_amount": paid_val,
                "due_amount": due_val,
                "has_due": due_val > 0.01
            })

        return {"items": items}, 200
    except Exception as e:
        print("Error in get_incoming_transfer_notifications_service:", e)
        return {"error": str(e)}, 500


def wipe_film_inventory_audit_service(admin_user_id, password, branch_id=None, scope="branch"):
    """
    Admin-only wipe of FilmInventoryTransaction records after verifying
    the logged-in Admin's real account password.
    """
    try:
        from werkzeug.security import check_password_hash
        from app.models.user import User

        if not password:
            return {"error": "Admin password is required."}, 400

        admin_user = db.session.get(User, admin_user_id)
        if not admin_user or not admin_user.is_active:
            return {"error": "Admin account not found."}, 404

        if not check_password_hash(admin_user.password, password):
            return {"error": "Incorrect Admin password. Wipe aborted."}, 401

        q = FilmInventoryTransaction.query
        if scope != "all" and branch_id:
            q = q.filter(FilmInventoryTransaction.branch_id == int(branch_id))

        deleted_count = q.delete(synchronize_session=False)
        db.session.commit()

        scope_label = "all branches" if scope == "all" else "the current branch"
        return {
            "message": f"Film Inventory Audit wiped successfully for {scope_label} ({deleted_count} record(s) removed).",
            "deleted_count": deleted_count,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in wipe_film_inventory_audit_service:", e)
        return {"error": str(e)}, 500


def admin_quiet_delete_booking_service(booking_id, admin_user_id, reason):
    """
    Admin-only permanent quiet deletion of a booking entry:
    - Deletes the booking (and any linked transferred booking pair).
    - Quietly removes ALL PaymentTransaction IN rows (cash/online/due clearances/held)
      so that cash is silently removed from that day WITHOUT creating a refund expense.
    - Deletes all ReferralShare ("cut") rows and quietly reverses/removes any paid
      commission Expense + PaymentTransaction OUT linked exclusively to this booking.
    - Deletes all dependent records (details, films, doctor reports, technician media/chat,
      settlements, approval requests, transfer/conversion logs).
    - Preserves a full audit snapshot in `deleted_booking_logs` for All Case Statuses -> Deleted Entries.
    """
    try:
        from app.models.user import User
        from app.models.branch import Branch
        from app.models.test_booking import (
            DeletedBookingLog,
            TechnicianBookingMedia,
            FilmIssueLog,
            InterBranchSettlement,
            RefundApprovalRequest,
            DoctorMessageApproval,
            DiscountReviewRequest,
            BookingConversionLog,
        )
        from app.models.technician_chat_log import TechnicianChatLog
        from app.models.doctor_reporting_details import DoctorReportingdetails, DoctorReportData

        reason_clean = (reason or "").strip()
        if not reason_clean:
            return {"error": "A reason for deletion is required."}, 400

        booking = TestBooking.query.get(booking_id)
        if not booking:
            return {"error": "Booking not found."}, 404

        admin_user = db.session.get(User, admin_user_id)
        admin_name = admin_user.name if admin_user else "Admin"

        # Identify linked transferred booking (if any) so both sides are removed cleanly
        all_booking_ids = [booking.id]
        linked_booking = None
        is_tr = bool(getattr(booking, "is_transferred_out", False) or getattr(booking, "is_transferred_in", False))
        transfer_info_str = None

        if getattr(booking, "is_transferred_out", False) and getattr(booking, "transferred_to_booking_id", None):
            linked_booking = TestBooking.query.get(booking.transferred_to_booking_id)
            if linked_booking:
                all_booking_ids.append(linked_booking.id)
            to_br = db.session.get(Branch, getattr(booking, "transferred_to_branch_id", None))
            transfer_info_str = f"Transferred Out to {to_br.branch_name if to_br else 'Partner Branch'} (Dest #{booking.transferred_to_booking_id})"
        elif getattr(booking, "is_transferred_in", False) and getattr(booking, "transferred_from_booking_id", None):
            linked_booking = TestBooking.query.get(booking.transferred_from_booking_id)
            if linked_booking:
                all_booking_ids.append(linked_booking.id)
            from_br = db.session.get(Branch, getattr(booking, "transferred_from_branch_id", None))
            transfer_info_str = f"Transferred In from {from_br.branch_name if from_br else 'Origin Branch'} (Origin #{booking.transferred_from_booking_id})"

        str_booking_ids = [str(bid) for bid in all_booking_ids]

        # Snapshot booking metadata BEFORE deleting
        branch_obj = db.session.get(Branch, booking.branch_id)
        branch_name = branch_obj.branch_name if branch_obj else f"Branch #{booking.branch_id}"

        creator_obj = db.session.get(User, booking.create_by) if booking.create_by else None
        creator_name = creator_obj.name if creator_obj else "Staff"

        ref_dr_obj = db.session.get(Referred, booking.referred_dr) if booking.referred_dr else None
        ref_nondr_obj = db.session.get(Referred, booking.referred_non_dr) if booking.referred_non_dr else None

        test_rows = (
            db.session.query(Test_registration.test_name)
            .join(TestBookingDetails, TestBookingDetails.test_id == Test_registration.id)
            .filter(TestBookingDetails.booking_id.in_(all_booking_ids))
            .all()
        )
        seen_tests = []
        for (tn,) in test_rows:
            if tn and tn not in seen_tests:
                seen_tests.append(tn)
        tests_summary = ", ".join(seen_tests) if seen_tests else "—"

        total_amt = float(booking.total_amount) if booking.total_amount is not None else float((booking.net_receivable or 0) + (booking.discount_value or 0))
        discount_amt = float(booking.discount_value or 0)
        net_recv = float(booking.net_receivable or 0)
        paid_amt = float(booking.paid_amount or 0)
        due_amt = float(booking.due_amount or 0)
        if linked_booking and getattr(booking, "is_transferred_out", False):
            # Capture combined paid/due from destination booking if deleting from origin
            paid_amt = max(paid_amt, float(linked_booking.paid_amount or 0))
            due_amt = float(linked_booking.due_amount or 0)

        # 1. QUIETLY REMOVE ALL PAYMENT TRANSACTIONS (no refund expense recorded!)
        booking_txns = PaymentTransaction.query.filter(
            PaymentTransaction.booking_id.in_(all_booking_ids)
        ).all()
        removed_payments_total = round(
            sum(float(pt.amount or 0) for pt in booking_txns if (pt.direction or "").upper() == "IN"),
            2
        )
        for pt in booking_txns:
            db.session.delete(pt)

        # 2. QUIETLY REMOVE ALL REFERRAL SHARES ("CUTS") & THEIR PAID EXPENSES
        shares = ReferralShare.query.filter(
            ReferralShare.booking_id.in_(all_booking_ids)
        ).all()
        removed_share_total = round(sum(float(sh.share_amount or 0) for sh in shares), 2)
        removed_paid_share_total = round(sum(float(sh.share_amount or 0) for sh in shares if sh.is_paid), 2)

        # Group removed amounts by expense_id in case multiple shares share a payout expense
        exp_reduction_map = {}
        for sh in shares:
            if sh.expense_id:
                exp_reduction_map[sh.expense_id] = exp_reduction_map.get(sh.expense_id, 0.0) + float(sh.share_amount or 0)
            db.session.delete(sh)

        db.session.flush()

        for eid, cut_amt in exp_reduction_map.items():
            other_shares_cnt = ReferralShare.query.filter(
                ReferralShare.expense_id == eid
            ).count()
            exp_row = db.session.get(Expenses, eid)
            exp_pts = PaymentTransaction.query.filter_by(expense_id=eid).all()

            if other_shares_cnt == 0:
                # Expense belonged exclusively to this deleted booking -> quietly remove completely
                for ept in exp_pts:
                    db.session.delete(ept)
                if exp_row:
                    db.session.delete(exp_row)
            else:
                # Batch payout shared with other bookings -> reduce expense & payment transaction amount
                if exp_row:
                    new_exp_amt = max(0, int(round(float(exp_row.amount or 0) - cut_amt)))
                    if new_exp_amt <= 0:
                        db.session.delete(exp_row)
                    else:
                        exp_row.amount = new_exp_amt
                for ept in exp_pts:
                    new_pt_amt = round(max(0.0, float(ept.amount or 0) - cut_amt), 2)
                    if new_pt_amt <= 0:
                        db.session.delete(ept)
                    else:
                        ept.amount = Decimal(str(new_pt_amt))

        # 3. CLEAN UP ALL REMAINING LINKED RECORDS (films, reporting, chat, media, approvals, settlements)
        TestFilmUsage.query.filter(TestFilmUsage.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        FilmInventoryTransaction.query.filter(FilmInventoryTransaction.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        FilmIssueLog.query.filter(FilmIssueLog.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        DoctorReportingdetails.query.filter(DoctorReportingdetails.booking_id.in_(str_booking_ids)).delete(synchronize_session=False)
        DoctorReportData.query.filter(DoctorReportData.booking_id.in_(str_booking_ids)).delete(synchronize_session=False)
        TechnicianBookingMedia.query.filter(TechnicianBookingMedia.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        TechnicianChatLog.query.filter(TechnicianChatLog.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        TestBookingDetails.query.filter(TestBookingDetails.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        InterBranchSettlement.query.filter(InterBranchSettlement.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        RefundApprovalRequest.query.filter(
            or_(
                RefundApprovalRequest.booking_id.in_(all_booking_ids),
                RefundApprovalRequest.linked_booking_id.in_(all_booking_ids)
            )
        ).delete(synchronize_session=False)
        DoctorMessageApproval.query.filter(DoctorMessageApproval.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        DiscountReviewRequest.query.filter(DiscountReviewRequest.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)
        BookingTransferLog.query.filter(
            or_(
                BookingTransferLog.old_booking_id.in_(all_booking_ids),
                BookingTransferLog.new_booking_id.in_(all_booking_ids)
            )
        ).delete(synchronize_session=False)
        BookingConversionLog.query.filter(BookingConversionLog.booking_id.in_(all_booking_ids)).delete(synchronize_session=False)

        # 4. SAVE AUDIT LOG IN deleted_booking_logs
        now_utc = datetime.now(timezone.utc)
        del_log = DeletedBookingLog(
            booking_id=booking.id,
            linked_booking_id=linked_booking.id if linked_booking else None,
            mr_no=booking.mr_no,
            patient_name=booking.patient_name or "Patient",
            gender=booking.gender,
            age=booking.age,
            age_unit=booking.age_unit,
            contact_no=booking.contact_no,
            branch_id=booking.branch_id,
            branch_name=branch_name,
            tests_summary=tests_summary,
            referred_dr_name=ref_dr_obj.name if ref_dr_obj else None,
            referred_non_dr_name=ref_nondr_obj.name if ref_nondr_obj else None,
            total_amount=round(total_amt, 2),
            discount_amount=round(discount_amt, 2),
            net_receivable=round(net_recv, 2),
            paid_amount=round(paid_amt, 2),
            due_amount=round(due_amt, 2),
            payment_type=booking.payment_type or "Cash",
            removed_payments_total=removed_payments_total,
            removed_referral_share_total=removed_share_total,
            removed_paid_share_total=removed_paid_share_total,
            is_transferred=is_tr,
            transfer_info=transfer_info_str,
            booking_created_at=booking.create_at,
            booking_created_by_name=creator_name,
            reason=reason_clean,
            deleted_by_user_id=admin_user_id,
            deleted_by_name=admin_name,
            deleted_at=now_utc,
        )
        db.session.add(del_log)

        # 5. DELETE BOOKING ROW(S)
        if linked_booking:
            db.session.delete(linked_booking)
        db.session.delete(booking)
        db.session.commit()

        return {
            "message": f"Booking #{del_log.booking_id} ({del_log.patient_name}) permanently deleted. Cash/dues/referral cuts quietly removed and logged in Deleted Entries.",
            "deleted_log_id": del_log.id,
            "removed_payments_total": removed_payments_total,
            "removed_referral_share_total": removed_share_total,
        }, 200
    except SQLAlchemyError as e:
        db.session.rollback()
        return {"error": str(e.__dict__.get("orig", e))}, 500
    except Exception as e:
        db.session.rollback()
        print("Error in admin_quiet_delete_booking_service:", e)
        return {"error": str(e)}, 500


def get_deleted_bookings_log_service(branch_ids=None, from_date=None, to_date=None, search_query=None):
    """Returns Admin-deleted booking audit records for All Case Statuses -> Deleted Entries."""
    try:
        from app.models.test_booking import DeletedBookingLog

        q = DeletedBookingLog.query
        if branch_ids:
            q = q.filter(DeletedBookingLog.branch_id.in_(branch_ids))

        if from_date or to_date:
            f_str = (from_date or to_date or "").strip()
            t_str = (to_date or from_date or "").strip()
            if f_str and t_str:
                start_utc, end_utc = get_lab_date_bounds(f_str, t_str, 1)
                q = q.filter(DeletedBookingLog.deleted_at >= start_utc, DeletedBookingLog.deleted_at <= end_utc)

        rows = q.order_by(DeletedBookingLog.deleted_at.desc(), DeletedBookingLog.id.desc()).all()

        items = []
        tot_removed_cash = 0.0
        tot_removed_due = 0.0
        tot_removed_shares = 0.0
        q_low = (search_query or "").strip().lower()

        for r in rows:
            item = {
                "id": r.id,
                "booking_id": r.booking_id,
                "linked_booking_id": r.linked_booking_id,
                "mr_no": r.mr_no or "—",
                "patient_name": r.patient_name or "Patient",
                "gender": r.gender or "",
                "age": r.age,
                "age_unit": r.age_unit or "Years",
                "contact_no": r.contact_no or "—",
                "branch_id": r.branch_id,
                "branch_name": (r.branch_name or f"Branch #{r.branch_id}").replace(" Branch", "").strip(),
                "branch_full": r.branch_name or f"Branch #{r.branch_id}",
                "tests_summary": r.tests_summary or "—",
                "referred_dr_name": r.referred_dr_name or "Self",
                "referred_non_dr_name": r.referred_non_dr_name or "—",
                "total_amount": round(float(r.total_amount or 0), 2),
                "discount_amount": round(float(r.discount_amount or 0), 2),
                "net_receivable": round(float(r.net_receivable or 0), 2),
                "paid_amount": round(float(r.paid_amount or 0), 2),
                "due_amount": round(float(r.due_amount or 0), 2),
                "payment_type": r.payment_type or "Cash",
                "removed_payments_total": round(float(r.removed_payments_total or 0), 2),
                "removed_referral_share_total": round(float(r.removed_referral_share_total or 0), 2),
                "removed_paid_share_total": round(float(r.removed_paid_share_total or 0), 2),
                "is_transferred": bool(r.is_transferred),
                "transfer_info": r.transfer_info or "",
                "booking_created_at": to_local(r.booking_created_at, "%d-%m-%Y %I:%M:%S %p") if r.booking_created_at else "—",
                "booking_created_by_name": r.booking_created_by_name or "Staff",
                "reason": r.reason or "—",
                "deleted_by_name": r.deleted_by_name or "Admin",
                "deleted_at": to_local(r.deleted_at, "%d-%m-%Y %I:%M:%S %p") if r.deleted_at else "—",
                "deleted_date": to_local(r.deleted_at, "%d-%m-%Y") if r.deleted_at else "—",
                "deleted_time": to_local(r.deleted_at, "%I:%M:%S %p") if r.deleted_at else "",
            }
            if q_low:
                hay = f"{item['booking_id']} {item['mr_no']} {item['patient_name']} {item['contact_no']} {item['branch_full']} {item['tests_summary']} {item['referred_dr_name']} {item['reason']} {item['deleted_by_name']} {item['booking_created_by_name']}".lower()
                if q_low not in hay:
                    continue

            tot_removed_cash += item["removed_payments_total"]
            tot_removed_due += item["due_amount"]
            tot_removed_shares += item["removed_referral_share_total"]
            items.append(item)

        return {
            "data": items,
            "summary": {
                "total_count": len(items),
                "total_removed_cash": round(tot_removed_cash, 2),
                "total_removed_due": round(tot_removed_due, 2),
                "total_removed_shares": round(tot_removed_shares, 2),
            },
        }, 200
    except Exception as e:
        print("Error in get_deleted_bookings_log_service:", e)
        return {"error": str(e)}, 500


def get_booking_period_cash_summary_service(branch_id=None, from_date=None, to_date=None):
    """
    Returns authoritative Cash Management & Drawer Reconciliation for a branch
    over a Lab-Day range (08:00 AM -> 04:00 AM+1):
      - Cash vs Online IN (Initial + TransferOut_Held + DueClearance)
      - Cash vs Online Expenses OUT (Operating, Referral Shares, Refunds)
      - Exact balanced Net Cash in Drawer & Net Online / Bank
      - Refunded cases count & total refunded amount
    """
    try:
        from app.models.expense_head import Expense_head
        from app.models.test_booking import BookingRefundLog

        bid = int(branch_id) if (branch_id is not None and str(branch_id).strip().isdigit()) else None
        branch = Branch.query.get(bid) if bid else None
        branch_name = branch.branch_name if branch else "All Branches"

        start_utc, end_utc = None, None
        f_str = str(from_date).strip() if from_date else ""
        t_str = str(to_date).strip() if to_date else ""
        if f_str and t_str:
            start_utc, end_utc = get_lab_date_bounds(f_str, t_str, bid)
        elif f_str:
            start_utc, end_utc = get_lab_date_bounds(f_str, f_str, bid)
        elif t_str:
            start_utc, end_utc = get_lab_date_bounds(t_str, t_str, bid)

        # 1. PaymentTransaction IN
        pt_q = PaymentTransaction.query.filter(PaymentTransaction.direction == "IN")
        if bid:
            pt_q = pt_q.filter(PaymentTransaction.branch_id == bid)
        if start_utc and end_utc:
            pt_q = pt_q.filter(PaymentTransaction.payment_date >= start_utc, PaymentTransaction.payment_date <= end_utc)

        initial_cash_in = 0.0
        initial_online_in = 0.0
        due_clearance_cash_in = 0.0
        due_clearance_online_in = 0.0

        for pt in pt_q.all():
            amt = float(pt.amount or 0.0)
            is_cash = "cash" in str(pt.payment_type or "Cash").lower()
            tt = str(pt.transaction_type or "Initial")
            if tt == "DueClearance":
                if is_cash:
                    due_clearance_cash_in += amt
                else:
                    due_clearance_online_in += amt
            else:
                if is_cash:
                    initial_cash_in += amt
                else:
                    initial_online_in += amt

        total_cash_in = round(initial_cash_in + due_clearance_cash_in, 2)
        total_online_in = round(initial_online_in + due_clearance_online_in, 2)
        total_in = round(total_cash_in + total_online_in, 2)

        # 2. Branch Expenses OUT (non-deleted)
        exp_q = (
            db.session.query(Expenses, Expense_head.name.label("head_name"))
            .outerjoin(Expense_head, Expense_head.id == Expenses.expense_head_id)
            .filter(Expenses.is_deleted == False)
        )
        if bid:
            exp_q = exp_q.filter(Expenses.branch_id == bid)
        if start_utc and end_utc:
            exp_q = exp_q.filter(Expenses.created_at >= start_utc, Expenses.created_at <= end_utc)

        cash_expenses = 0.0
        online_expenses = 0.0
        refund_expenses = 0.0
        share_expenses = 0.0
        operating_expenses = 0.0
        expenses_count = 0

        for exp, hname in exp_q.all():
            amt = float(exp.amount or 0.0)
            expenses_count += 1
            if "cash" in str(exp.payment_method or "Cash").lower():
                cash_expenses += amt
            else:
                online_expenses += amt
            hn = str(hname or "").lower()
            if "refund" in hn:
                refund_expenses += amt
            elif "share" in hn or "commission" in hn:
                share_expenses += amt
            else:
                operating_expenses += amt

        cash_expenses = round(cash_expenses, 2)
        online_expenses = round(online_expenses, 2)
        total_expenses = round(cash_expenses + online_expenses, 2)

        # 3. Completed Refunds logged in window
        ref_q = BookingRefundLog.query
        if bid:
            ref_q = ref_q.filter(BookingRefundLog.branch_id == bid)
        if start_utc and end_utc:
            ref_q = ref_q.filter(BookingRefundLog.created_at >= start_utc, BookingRefundLog.created_at <= end_utc)
        ref_rows = ref_q.all()
        refunds_count = len(ref_rows)
        refunds_amount = round(sum(float(r.refund_amount or 0.0) for r in ref_rows), 2)

        net_cash = round(total_cash_in - cash_expenses, 2)
        net_online = round(total_online_in - online_expenses, 2)
        net_total = round(total_in - total_expenses, 2)

        return {
            "branch_id": bid,
            "branch_name": branch_name,
            "from_date": f_str or None,
            "to_date": t_str or None,
            "initial_cash_in": round(initial_cash_in, 2),
            "initial_online_in": round(initial_online_in, 2),
            "due_clearance_cash_in": round(due_clearance_cash_in, 2),
            "due_clearance_online_in": round(due_clearance_online_in, 2),
            "total_cash_in": total_cash_in,
            "total_online_in": total_online_in,
            "total_in": total_in,
            "cash_expenses": cash_expenses,
            "online_expenses": online_expenses,
            "total_expenses": total_expenses,
            "operating_expenses": round(operating_expenses, 2),
            "share_expenses": round(share_expenses, 2),
            "refund_expenses": round(refund_expenses, 2),
            "expenses_count": expenses_count,
            "refunds_count": refunds_count,
            "refunds_amount": refunds_amount,
            "net_cash": net_cash,
            "net_online": net_online,
            "net_total": net_total,
        }, 200
    except Exception as e:
        print("Error in get_booking_period_cash_summary_service:", e)
        return {"error": str(e)}, 500
