from sqlalchemy import or_, text
from werkzeug.security import check_password_hash

from app.extensions import db
from app.models.user import User
from app.models.branch import Branch
from app.models.shift import ShiftSession
from app.models.expenses import Expenses, PaymentTransaction
from app.models.referred import Referred, ReferralShare
from app.models.test_registration import Test_registration
from app.models.test_booking_details import TestBookingDetails
from app.models.test_booking import (
    TestBooking,
    TestFilmUsage,
    FilmInventoryTransaction,
    BookingTransferLog,
    BookingConversionLog,
    TechnicianBookingMedia,
    BookingRefundLog,
    FilmIssueLog,
    InterBranchSettlement,
    RefundApprovalRequest,
    DoctorMessageApproval,
    DiscountReviewRequest,
    DeletedBookingLog,
)
from app.models.technician_chat_log import TechnicianChatLog
from app.models.doctor_reporting_details import DoctorReportingdetails, DoctorReportData
from app.models.financials import DailyBranchReconciliation, AdminFinancialEntry
from app.models.payroll import (
    Employee,
    SalaryIncrementLog,
    PayrollIssuance,
    PayrollIssuanceItem,
)


def _verify_admin_password(admin_user_id, password):
    if not password:
        return None, ({"error": "Admin password is required."}, 400)
    admin_user = db.session.get(User, admin_user_id)
    if not admin_user or not admin_user.is_active:
        return None, ({"error": "Active Admin account not found."}, 404)
    if not check_password_hash(admin_user.password, password):
        return None, ({"error": "Incorrect Admin password. Reset aborted."}, 401)
    return admin_user, None


def reset_branch_data_service(admin_user_id, password, branch_id=None):
    """
    Resets operational / transactional data for a specific branch (or all branches if branch_id is None).
    Keeps: This Admin ID (and all Users), Branches, Roles, Departments, Test Catalog, Expense Heads,
           Referred Doctors/Agents, and Employees Roster.
    """
    try:
        admin_user, err = _verify_admin_password(admin_user_id, password)
        if err:
            return err

        target_bid = int(branch_id) if branch_id and str(branch_id).strip().isdigit() else None
        branch_label = "All Branches"

        if target_bid:
            br = db.session.get(Branch, target_bid)
            if not br:
                return {"error": "Selected branch not found."}, 404
            branch_label = br.branch_name

            b_ids = [r[0] for r in db.session.query(TestBooking.id).filter(TestBooking.branch_id == target_bid).all()]
            str_b_ids = [str(x) for x in b_ids]
            iss_ids = [r[0] for r in db.session.query(PayrollIssuance.id).filter(PayrollIssuance.branch_id == target_bid).all()]

            # 1. Children with FK constraints first
            if b_ids:
                TechnicianBookingMedia.query.filter(TechnicianBookingMedia.booking_id.in_(b_ids)).delete(synchronize_session=False)
                TechnicianChatLog.query.filter(TechnicianChatLog.booking_id.in_(b_ids)).delete(synchronize_session=False)

            if iss_ids:
                PayrollIssuanceItem.query.filter(
                    or_(PayrollIssuanceItem.issuance_id.in_(iss_ids), PayrollIssuanceItem.branch_id == target_bid)
                ).delete(synchronize_session=False)
            else:
                PayrollIssuanceItem.query.filter(PayrollIssuanceItem.branch_id == target_bid).delete(synchronize_session=False)
            PayrollIssuance.query.filter(PayrollIssuance.branch_id == target_bid).delete(synchronize_session=False)
            SalaryIncrementLog.query.filter(SalaryIncrementLog.branch_id == target_bid).delete(synchronize_session=False)
            AdminFinancialEntry.query.filter(AdminFinancialEntry.branch_id == target_bid).delete(synchronize_session=False)
            DailyBranchReconciliation.query.filter(DailyBranchReconciliation.branch_id == target_bid).delete(synchronize_session=False)

            InterBranchSettlement.query.filter(
                or_(InterBranchSettlement.from_branch_id == target_bid, InterBranchSettlement.to_branch_id == target_bid)
            ).delete(synchronize_session=False)
            RefundApprovalRequest.query.filter(RefundApprovalRequest.branch_id == target_bid).delete(synchronize_session=False)
            DoctorMessageApproval.query.filter(DoctorMessageApproval.branch_id == target_bid).delete(synchronize_session=False)
            DiscountReviewRequest.query.filter(DiscountReviewRequest.branch_id == target_bid).delete(synchronize_session=False)
            BookingTransferLog.query.filter(
                or_(BookingTransferLog.from_branch_id == target_bid, BookingTransferLog.to_branch_id == target_bid)
            ).delete(synchronize_session=False)
            if b_ids:
                BookingConversionLog.query.filter(
                    or_(BookingConversionLog.booking_id.in_(b_ids), BookingConversionLog.new_booking_id.in_(b_ids))
                ).delete(synchronize_session=False)
            BookingRefundLog.query.filter(
                or_(BookingRefundLog.branch_id == target_bid, BookingRefundLog.linked_branch_id == target_bid)
            ).delete(synchronize_session=False)
            DeletedBookingLog.query.filter(DeletedBookingLog.branch_id == target_bid).delete(synchronize_session=False)
            FilmIssueLog.query.filter(FilmIssueLog.branch_id == target_bid).delete(synchronize_session=False)
            ShiftSession.query.filter(ShiftSession.branch_id == target_bid).delete(synchronize_session=False)

            if str_b_ids:
                DoctorReportingdetails.query.filter(
                    or_(DoctorReportingdetails.branch_id == target_bid, DoctorReportingdetails.booking_id.in_(str_b_ids))
                ).delete(synchronize_session=False)
                DoctorReportData.query.filter(DoctorReportData.booking_id.in_(str_b_ids)).delete(synchronize_session=False)
            else:
                DoctorReportingdetails.query.filter(DoctorReportingdetails.branch_id == target_bid).delete(synchronize_session=False)

            TestFilmUsage.query.filter(TestFilmUsage.branch_id == target_bid).delete(synchronize_session=False)
            FilmInventoryTransaction.query.filter(FilmInventoryTransaction.branch_id == target_bid).delete(synchronize_session=False)

            if b_ids:
                ReferralShare.query.filter(
                    or_(ReferralShare.branch_id == target_bid, ReferralShare.booking_id.in_(b_ids))
                ).delete(synchronize_session=False)
                PaymentTransaction.query.filter(
                    or_(PaymentTransaction.branch_id == target_bid, PaymentTransaction.booking_id.in_(b_ids))
                ).delete(synchronize_session=False)
                TestBookingDetails.query.filter(TestBookingDetails.booking_id.in_(b_ids)).delete(synchronize_session=False)
            else:
                ReferralShare.query.filter(ReferralShare.branch_id == target_bid).delete(synchronize_session=False)
                PaymentTransaction.query.filter(PaymentTransaction.branch_id == target_bid).delete(synchronize_session=False)

            Expenses.query.filter(Expenses.branch_id == target_bid).delete(synchronize_session=False)
            TestBooking.query.filter(TestBooking.branch_id == target_bid).delete(synchronize_session=False)
        else:
            # Wipe operational/branch data across ALL branches while preserving Admin ID, Users & Master Setup
            TechnicianBookingMedia.query.delete(synchronize_session=False)
            TechnicianChatLog.query.delete(synchronize_session=False)
            PayrollIssuanceItem.query.delete(synchronize_session=False)
            PayrollIssuance.query.delete(synchronize_session=False)
            SalaryIncrementLog.query.delete(synchronize_session=False)
            AdminFinancialEntry.query.delete(synchronize_session=False)
            DailyBranchReconciliation.query.delete(synchronize_session=False)
            InterBranchSettlement.query.delete(synchronize_session=False)
            RefundApprovalRequest.query.delete(synchronize_session=False)
            DoctorMessageApproval.query.delete(synchronize_session=False)
            DiscountReviewRequest.query.delete(synchronize_session=False)
            BookingTransferLog.query.delete(synchronize_session=False)
            BookingConversionLog.query.delete(synchronize_session=False)
            BookingRefundLog.query.delete(synchronize_session=False)
            DeletedBookingLog.query.delete(synchronize_session=False)
            FilmIssueLog.query.delete(synchronize_session=False)
            ShiftSession.query.delete(synchronize_session=False)
            DoctorReportingdetails.query.delete(synchronize_session=False)
            DoctorReportData.query.delete(synchronize_session=False)
            TestFilmUsage.query.delete(synchronize_session=False)
            FilmInventoryTransaction.query.delete(synchronize_session=False)
            ReferralShare.query.delete(synchronize_session=False)
            PaymentTransaction.query.delete(synchronize_session=False)
            Expenses.query.delete(synchronize_session=False)
            TestBookingDetails.query.delete(synchronize_session=False)
            TestBooking.query.delete(synchronize_session=False)

        db.session.commit()
        return {
            "message": f"Branch operational data successfully reset for {branch_label}. Admin ID ({admin_user.email}) and master setup were preserved."
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in reset_branch_data_service:", e)
        return {"error": str(e)}, 500


def reset_entire_portal_service(admin_user_id, password, session_branch_id=None):
    """
    Factory-resets the ENTIRE portal, keeping ONLY the currently logged-in Admin ID
    (plus its single home branch and core system lookup tables: role, department, expense_head).
    """
    try:
        admin_user, err = _verify_admin_password(admin_user_id, password)
        if err:
            return err

        # Determine single home branch to retain so this Admin ID remains valid & bootable
        keep_branch = None
        if admin_user.branch_id:
            keep_branch = db.session.get(Branch, admin_user.branch_id)
        if not keep_branch and session_branch_id:
            keep_branch = db.session.get(Branch, int(session_branch_id))
        if not keep_branch:
            keep_branch = Branch.query.order_by(Branch.id.asc()).first()
        keep_branch_id = keep_branch.id if keep_branch else None

        # Strict child-before-parent deletion order across ALL transactional + master tables
        TechnicianBookingMedia.query.delete(synchronize_session=False)
        TechnicianChatLog.query.delete(synchronize_session=False)
        PayrollIssuanceItem.query.delete(synchronize_session=False)
        PayrollIssuance.query.delete(synchronize_session=False)
        SalaryIncrementLog.query.delete(synchronize_session=False)
        AdminFinancialEntry.query.delete(synchronize_session=False)
        DailyBranchReconciliation.query.delete(synchronize_session=False)
        InterBranchSettlement.query.delete(synchronize_session=False)
        RefundApprovalRequest.query.delete(synchronize_session=False)
        DoctorMessageApproval.query.delete(synchronize_session=False)
        DiscountReviewRequest.query.delete(synchronize_session=False)
        BookingTransferLog.query.delete(synchronize_session=False)
        BookingConversionLog.query.delete(synchronize_session=False)
        BookingRefundLog.query.delete(synchronize_session=False)
        DeletedBookingLog.query.delete(synchronize_session=False)
        FilmIssueLog.query.delete(synchronize_session=False)
        ShiftSession.query.delete(synchronize_session=False)
        DoctorReportingdetails.query.delete(synchronize_session=False)
        DoctorReportData.query.delete(synchronize_session=False)
        TestFilmUsage.query.delete(synchronize_session=False)
        FilmInventoryTransaction.query.delete(synchronize_session=False)
        ReferralShare.query.delete(synchronize_session=False)
        PaymentTransaction.query.delete(synchronize_session=False)
        Expenses.query.delete(synchronize_session=False)
        TestBookingDetails.query.delete(synchronize_session=False)
        TestBooking.query.delete(synchronize_session=False)

        # Master & Roster tables
        Employee.query.delete(synchronize_session=False)
        db.session.execute(text("DELETE FROM doctor_category_rates"))
        Referred.query.delete(synchronize_session=False)
        Test_registration.query.delete(synchronize_session=False)

        # Delete ALL users EXCEPT this logged-in Admin ID
        User.query.filter(User.id != admin_user.id).delete(synchronize_session=False)

        # Delete ALL other branches EXCEPT this Admin's home branch
        if keep_branch_id is not None:
            admin_user.branch_id = keep_branch_id
            Branch.query.filter(Branch.id != keep_branch_id).delete(synchronize_session=False)

        db.session.commit()
        return {
            "message": f"Entire portal has been reset! Only your Admin ID ({admin_user.email}) and home branch were kept.",
            "keep_branch_id": keep_branch_id,
        }, 200
    except Exception as e:
        db.session.rollback()
        print("Error in reset_entire_portal_service:", e)
        return {"error": str(e)}, 500
