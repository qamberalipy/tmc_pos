"""
app/utils/email.py
------------------
Email dispatch utility for TMC Diagnostic Center using Gmail SMTP.
Includes:
- Branded responsive HTML email layout
- Case assignment notification template
- Synchronous and asynchronous email delivery via standard library smtplib
"""
from __future__ import annotations

import html
import logging
import os
import smtplib
import threading
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr
from typing import Iterable, Sequence

from dotenv import load_dotenv

# Ensure environment variables are loaded
load_dotenv()

logger = logging.getLogger(__name__)

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 587
DEFAULT_TIMEOUT = 10.0
BRAND_NAME = "TMC Diagnostic Center"
BRAND_PRIMARY_COLOR = "#021a71"


def _clean_addresses(addresses: str | Iterable[str] | None) -> list[str]:
    """Clean, filter, and deduplicate email addresses preserving order."""
    if not addresses:
        return []

    if isinstance(addresses, str):
        # Support comma or semicolon delimited strings
        raw_list = [addr.strip() for addr in addresses.replace(";", ",").split(",")]
    else:
        raw_list = [str(addr).strip() for addr in addresses if addr]

    cleaned: list[str] = []
    seen = set()
    for addr in raw_list:
        if addr and "@" in addr and "." in addr:
            lower = addr.lower()
            if lower not in seen:
                seen.add(lower)
                cleaned.append(addr)
    return cleaned


def send_email(
    to: str | Sequence[str],
    subject: str,
    html_body: str,
    text_body: str | None = None,
    cc: str | Sequence[str] | None = None,
    bcc: str | Sequence[str] | None = None,
) -> bool:
    """
    Send an email via Gmail SMTP using STARTTLS.
    Never raises an exception; logs errors and returns True/False.
    """
    sender_email = (os.getenv("GMAIL_SENDER_EMAIL") or "").strip()
    sender_password = (os.getenv("GMAIL_APP_PASSWORD") or "").strip()

    if not sender_email or not sender_password:
        logger.warning(
            "Cannot send email: GMAIL_SENDER_EMAIL or GMAIL_APP_PASSWORD environment variable is missing."
        )
        return False

    to_addrs = _clean_addresses(to)
    cc_addrs = _clean_addresses(cc)
    bcc_addrs = _clean_addresses(bcc)

    if not to_addrs:
        logger.warning("Cannot send email: No valid recipient (to) address provided.")
        return False

    all_recipients = to_addrs + cc_addrs + bcc_addrs

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = formataddr((BRAND_NAME, sender_email))
        msg["To"] = ", ".join(to_addrs)
        if cc_addrs:
            msg["Cc"] = ", ".join(cc_addrs)

        # Plain text fallback
        if text_body:
            msg.attach(MIMEText(text_body, "plain", "utf-8"))

        # HTML body
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=DEFAULT_TIMEOUT) as server:
            server.ehlo()
            server.starttls()
            server.ehlo()
            server.login(sender_email, sender_password)
            server.sendmail(sender_email, all_recipients, msg.as_string())

        logger.info("Email '%s' sent successfully to: %s", subject, ", ".join(to_addrs))
        return True
    except Exception as exc:
        logger.error("Failed to send email '%s' to %s: %s", subject, to_addrs, exc, exc_info=True)
        return False


def send_email_async(
    to: str | Sequence[str],
    subject: str,
    html_body: str,
    text_body: str | None = None,
    cc: str | Sequence[str] | None = None,
    bcc: str | Sequence[str] | None = None,
) -> threading.Thread:
    """
    Non-blocking async wrapper that delivers an email via a daemon thread.
    Accepts only plain python values.
    """
    thread = threading.Thread(
        target=send_email,
        kwargs={
            "to": to,
            "subject": subject,
            "html_body": html_body,
            "text_body": text_body,
            "cc": cc,
            "bcc": bcc,
        },
        daemon=True,
    )
    thread.start()
    return thread


def render_email_layout(title: str, body_html: str) -> str:
    """
    Reusable branded email layout wrapper.
    Features:
    - Primary brand colour #021a71
    - Font 'Segoe UI', Arial, sans-serif
    - Centered card max-width 640px on light grey #f4f6fa background
    - Table-based inline CSS for robust rendering across email clients
    """
    safe_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{safe_title}</title>
</head>
<body style="margin: 0; padding: 0; background-color: #f4f6fa; font-family: 'Segoe UI', Arial, sans-serif; -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; color: #2d3748;">
  <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="background-color: #f4f6fa; padding: 28px 12px;">
    <tr>
      <td align="center">
        <!-- Main Card Container -->
        <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="max-width: 640px; background-color: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 10px rgba(0, 0, 0, 0.05); border: 1px solid #e2e8f0;">
          <!-- Header Band -->
          <tr>
            <td style="background-color: {BRAND_PRIMARY_COLOR}; padding: 24px 30px; text-align: center;">
              <h1 style="margin: 0; color: #ffffff; font-size: 22px; font-weight: 700; font-family: 'Segoe UI', Arial, sans-serif; letter-spacing: 0.5px; text-transform: uppercase;">
                {BRAND_NAME}
              </h1>
            </td>
          </tr>
          <!-- Body Content -->
          <tr>
            <td style="padding: 32px 30px 28px 30px; color: #2d3748; font-size: 15px; line-height: 1.6; font-family: 'Segoe UI', Arial, sans-serif;">
              {body_html}
            </td>
          </tr>
          <!-- Footer -->
          <tr>
            <td style="background-color: #f8fafc; padding: 20px 30px; text-align: center; font-size: 12px; color: #64748b; font-family: 'Segoe UI', Arial, sans-serif; border-top: 1px solid #edf2f7;">
              <p style="margin: 0 0 6px 0;">This is an automated message from TMC Diagnostic Center. Please do not reply.</p>
              <p style="margin: 0; font-size: 11px; color: #94a3b8;">&copy; TMC Diagnostic Center. All rights reserved.</p>
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def build_assignment_email(
    doctor_name: str,
    assigned_by_name: str,
    branch_name: str,
    assigned_at_str: str,
    items: list[dict],
    pending_cases_url: str,
) -> tuple[str, str]:
    """
    Build HTML and plain-text email bodies for a doctor case assignment notification.
    `items` is a list of dicts: [{'booking_id': ..., 'mr_no': ..., 'patient_name': ..., 'test_name': ...}, ...]
    All dynamic strings are escaped for HTML safety.
    Returns (html_body, text_body).
    """
    safe_doctor_name = html.escape(doctor_name or "Doctor")
    safe_assigned_by = html.escape(assigned_by_name or "Staff")
    safe_branch = html.escape(branch_name or "Main Branch")
    safe_assigned_at = html.escape(assigned_at_str or "")
    safe_pending_cases_url = html.escape(pending_cases_url, quote=True)

    test_count = len(items)
    unique_booking_ids = {str(item.get("booking_id")) for item in items if item.get("booking_id")}
    booking_count = len(unique_booking_ids)

    # Build Table Rows
    table_rows_html = []
    for idx, item in enumerate(items):
        bg = "#ffffff" if idx % 2 == 0 else "#f8fafc"
        b_id = html.escape(str(item.get("booking_id", "")))
        mr_no = html.escape(str(item.get("mr_no", "-")))
        patient = html.escape(str(item.get("patient_name", "-")))
        test_name = html.escape(str(item.get("test_name", "-")))

        row_html = f"""<tr style="background-color: {bg};">
  <td style="padding: 10px 12px; border: 1px solid #e2e8f0; font-size: 13px; font-weight: 600; color: #1e293b; text-align: center;">{b_id}</td>
  <td style="padding: 10px 12px; border: 1px solid #e2e8f0; font-size: 13px; color: #334155; white-space: nowrap;">{mr_no}</td>
  <td style="padding: 10px 12px; border: 1px solid #e2e8f0; font-size: 13px; color: #334155;">{patient}</td>
  <td style="padding: 10px 12px; border: 1px solid #e2e8f0; font-size: 13px; color: #021a71; font-weight: 600;">{test_name}</td>
</tr>"""
        table_rows_html.append(row_html)

    table_body = "\n".join(table_rows_html)

    body_html = f"""
<p style="margin: 0 0 16px 0; font-size: 16px; font-weight: 600; color: #1e293b;">
  Dear Dr. {safe_doctor_name},
</p>

<p style="margin: 0 0 20px 0; font-size: 14px; line-height: 1.6; color: #475569;">
  You have been assigned <strong>{test_count}</strong> new test{'s' if test_count != 1 else ''} across <strong>{booking_count}</strong> booking{'s' if booking_count != 1 else ''} for reporting.
</p>

<!-- Assignment Summary Card -->
<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; margin: 0 0 24px 0; padding: 14px 18px;">
  <tr>
    <td style="font-size: 13px; color: #64748b; padding: 4px 0; width: 35%;"><strong>Assigned By:</strong></td>
    <td style="font-size: 13px; color: #1e293b; padding: 4px 0;">{safe_assigned_by}</td>
  </tr>
  <tr>
    <td style="font-size: 13px; color: #64748b; padding: 4px 0;"><strong>Branch:</strong></td>
    <td style="font-size: 13px; color: #1e293b; padding: 4px 0;">{safe_branch}</td>
  </tr>
  <tr>
    <td style="font-size: 13px; color: #64748b; padding: 4px 0;"><strong>Assigned At:</strong></td>
    <td style="font-size: 13px; color: #1e293b; padding: 4px 0;">{safe_assigned_at}</td>
  </tr>
  <tr>
    <td style="font-size: 13px; color: #64748b; padding: 4px 0;"><strong>Total Tests:</strong></td>
    <td style="font-size: 13px; color: #021a71; font-weight: 700; padding: 4px 0;">{test_count} test{'s' if test_count != 1 else ''} ({booking_count} booking{'s' if booking_count != 1 else ''})</td>
  </tr>
</table>

<!-- Assigned Tests Table -->
<h3 style="margin: 0 0 12px 0; font-size: 14px; font-weight: 700; color: #1e293b; text-transform: uppercase; letter-spacing: 0.5px;">
  Assigned Cases
</h3>

<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border-collapse: collapse; margin: 0 0 28px 0;">
  <thead>
    <tr style="background-color: #f1f5f9;">
      <th style="padding: 10px 12px; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; color: #475569; text-align: center; width: 15%;">ID</th>
      <th style="padding: 10px 12px; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; color: #475569; text-align: left; width: 25%;">MR No</th>
      <th style="padding: 10px 12px; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; color: #475569; text-align: left; width: 30%;">Patient Name</th>
      <th style="padding: 10px 12px; border: 1px solid #cbd5e1; font-size: 12px; font-weight: 700; color: #475569; text-align: left; width: 30%;">Test</th>
    </tr>
  </thead>
  <tbody>
    {table_body}
  </tbody>
</table>

<!-- Call to Action Button -->
<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="margin: 0 0 16px 0;">
  <tr>
    <td align="center">
      <a href="{safe_pending_cases_url}" target="_blank" style="display: inline-block; background-color: {BRAND_PRIMARY_COLOR}; color: #ffffff; text-decoration: none; padding: 12px 28px; border-radius: 6px; font-size: 14px; font-weight: 600; letter-spacing: 0.3px; box-shadow: 0 2px 4px rgba(2, 26, 113, 0.25);">
        View Pending Cases &rarr;
      </a>
    </td>
  </tr>
</table>

<p style="margin: 0; font-size: 12px; color: #94a3b8; text-align: center;">
  Or visit: <a href="{safe_pending_cases_url}" style="color: #021a71; text-decoration: underline;">{safe_pending_cases_url}</a>
</p>
"""

    full_html = render_email_layout(
        title=f"New Cases Assigned – Dr. {doctor_name}",
        body_html=body_html,
    )

    # Plain-text alternative
    plain_items = "\n".join(
        f"  - Booking #{it.get('booking_id')} | MR: {it.get('mr_no')} | Patient: {it.get('patient_name')} | Test: {it.get('test_name')}"
        for it in items
    )
    text_body = f"""TMC Diagnostic Center
==================================================
Dear Dr. {doctor_name},

You have been assigned {test_count} new test(s) across {booking_count} booking(s) for reporting.

Assignment Summary:
- Assigned By: {assigned_by_name}
- Branch: {branch_name}
- Assigned At: {assigned_at_str}
- Total Tests: {test_count}

Assigned Cases:
{plain_items}

Please log in to the doctor portal to review and complete reports:
{pending_cases_url}

==================================================
This is an automated message from TMC Diagnostic Center. Please do not reply.
"""
    return full_html, text_body



def build_refund_alert_email(
    booking_id: int,
    mr_no: str,
    patient_name: str,
    refund_amount: float | str,
    reason: str,
    branch_name: str,
    approver_name: str,
    initiator_name: str,
    refund_time_str: str,
    tests_summary: str = "",
) -> tuple[str, str]:
    """
    Build HTML and plain-text email bodies for an urgent booking refund alert sent to administrators.
    All dynamic strings are escaped for HTML safety.
    Returns (html_body, text_body).
    """
    safe_booking_id = html.escape(str(booking_id))
    safe_mr_no = html.escape(str(mr_no or "—"))
    safe_patient_name = html.escape(str(patient_name or "—"))
    safe_amount = html.escape(f"Rs. {float(refund_amount or 0):,.2f}")
    safe_reason = html.escape(str(reason or "No reason provided"))
    safe_branch = html.escape(str(branch_name or "—"))
    safe_approver = html.escape(str(approver_name or "Administrator"))
    safe_initiator = html.escape(str(initiator_name or "Counter Staff"))
    safe_time = html.escape(str(refund_time_str))
    safe_tests = html.escape(str(tests_summary or "All booking tests"))

    body_html = f"""
<div style="background-color: #fef2f2; border-left: 4px solid #ef4444; padding: 14px 18px; margin-bottom: 24px; border-radius: 4px;">
  <p style="margin: 0; color: #991b1b; font-weight: 700; font-size: 15px;">
    ⚠️ SECURITY NOTICE: BOOKING REFUND PROCESSED
  </p>
  <p style="margin: 4px 0 0 0; color: #b91c1c; font-size: 13px;">
    A patient booking was refunded and removed from the active register following administrator password authorization.
  </p>
</div>

<p style="margin: 0 0 16px 0; font-size: 15px; color: #2d3748;">
  Dear Administrator,
</p>
<p style="margin: 0 0 20px 0; font-size: 14px; color: #4a5568;">
  The following refund was approved and processed at <strong>{safe_branch}</strong>:
</p>

<!-- Summary Table -->
<table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border-collapse: collapse; margin-bottom: 24px; background-color: #ffffff; border: 1px solid #e2e8f0; border-radius: 6px; overflow: hidden;">
  <tr style="border-bottom: 1px solid #edf2f7; background-color: #f8fafc;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; width: 38%; font-size: 13px;">Booking ID:</td>
    <td style="padding: 10px 16px; font-weight: 700; color: #1a202c; font-size: 13px;">#{safe_booking_id}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">MR Number:</td>
    <td style="padding: 10px 16px; color: #1a202c; font-size: 13px;">{safe_mr_no}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7; background-color: #f8fafc;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">Patient Name:</td>
    <td style="padding: 10px 16px; font-weight: 600; color: #1a202c; font-size: 13px;">{safe_patient_name}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">Tests Refunded:</td>
    <td style="padding: 10px 16px; color: #2d3748; font-size: 13px;">{safe_tests}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7; background-color: #fff1f2;">
    <td style="padding: 12px 16px; font-weight: 700; color: #991b1b; font-size: 14px;">Refund Amount:</td>
    <td style="padding: 12px 16px; font-weight: 800; color: #dc2626; font-size: 16px;">{safe_amount}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">Reason for Refund:</td>
    <td style="padding: 10px 16px; color: #1a202c; font-style: italic; font-size: 13px;">{safe_reason}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7; background-color: #f8fafc;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">Approved By (Admin):</td>
    <td style="padding: 10px 16px; font-weight: 700; color: #021a71; font-size: 13px;">{safe_approver}</td>
  </tr>
  <tr style="border-bottom: 1px solid #edf2f7;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">Initiated By (Counter):</td>
    <td style="padding: 10px 16px; color: #1a202c; font-size: 13px;">{safe_initiator}</td>
  </tr>
  <tr style="background-color: #f8fafc;">
    <td style="padding: 10px 16px; font-weight: 600; color: #4a5568; font-size: 13px;">Date &amp; Time:</td>
    <td style="padding: 10px 16px; color: #64748b; font-size: 13px;">{safe_time}</td>
  </tr>
</table>

<p style="margin: 0; font-size: 12px; color: #64748b; text-align: center;">
  This refund has been recorded under the Head "Refund" (Head ID: 6) and logged in the Case Status ledger.
</p>
"""

    full_html = render_email_layout(
        title=f"⚠️ Refund Alert: Booking #{booking_id} - {patient_name}",
        body_html=body_html,
    )

    text_body = f"""TMC Diagnostic Center - REFUND ALERT
==================================================
⚠️ SECURITY NOTICE: A BOOKING REFUND WAS PROCESSED

Booking Details:
- Booking ID: #{booking_id}
- MR Number: {mr_no}
- Patient Name: {patient_name}
- Tests: {tests_summary or "All tests"}
- Refund Amount: Rs. {float(refund_amount or 0):,.2f}
- Reason: {reason}

Authorization Details:
- Approved By (Admin): {approver_name}
- Initiated By (Staff): {initiator_name}
- Branch: {branch_name}
- Date & Time: {refund_time_str}

==================================================
This is an automated alert from TMC Diagnostic Center.
"""
    return full_html, text_body


def build_refund_request_email(
    request_ref: str,
    booking_id,
    mr_no: str,
    patient_name: str,
    refund_amount,
    reason: str,
    branch_name: str,
    requested_by: str,
    requested_time_str: str,
    tests_summary: str,
    cash_breakdown: str | None = None,
    approvals_url: str | None = None,
    pin_mismatch: bool = False,
) -> tuple[str, str]:
    """
    Email sent to all active Admins when staff submits a refund that needs Admin approval.
    Returns (html_body, text_body).
    """
    esc = html.escape
    amt_txt = f"Rs. {float(refund_amount or 0):,.2f}"
    trigger_txt = (
        "An Admin PIN was entered at the counter but did not match, so the refund was sent for your approval."
        if pin_mismatch else
        "No Admin PIN was entered at the counter, so the refund was sent for your approval."
    )

    rows = [
        ("Request Ref", request_ref),
        ("Booking #", str(booking_id)),
        ("Patient", patient_name or "-"),
        ("MR No", mr_no or "-"),
        ("Counter Branch (pays refund)", branch_name or "-"),
        ("Refund Amount", amt_txt),
        ("Tests", tests_summary or "-"),
    ]
    if cash_breakdown:
        rows.append(("Cash Collected At", cash_breakdown))
    rows += [
        ("Requested By", requested_by or "Staff"),
        ("Requested At", requested_time_str or "-"),
        ("Reason", reason or "-"),
    ]

    rows_html = "".join(
        f"""<tr>
              <td style="padding: 8px 12px; border-bottom: 1px solid #edf2f7; color: #64748b; font-size: 13px; width: 42%;">{esc(k)}</td>
              <td style="padding: 8px 12px; border-bottom: 1px solid #edf2f7; color: #1e293b; font-size: 13px; font-weight: 600;">{esc(str(v))}</td>
            </tr>"""
        for k, v in rows
    )

    btn_html = ""
    if approvals_url:
        btn_html = f"""
        <div style="text-align: center; margin: 26px 0 8px 0;">
          <a href="{esc(approvals_url)}" style="display: inline-block; background-color: #16a34a; color: #ffffff; text-decoration: none; padding: 12px 26px; border-radius: 6px; font-weight: 700; font-size: 14px;">
            Open Approvals &amp; Review Request
          </a>
        </div>"""

    body_html = f"""
      <h2 style="margin: 0 0 6px 0; color: #b45309; font-size: 20px;">Refund Approval Needed</h2>
      <p style="margin: 0 0 16px 0; color: #475569; font-size: 14px;">{esc(trigger_txt)}</p>
      <div style="background-color: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 12px 16px; margin-bottom: 18px; text-align: center;">
        <div style="font-size: 12px; color: #92400e; text-transform: uppercase; letter-spacing: 0.5px;">Amount Waiting Approval</div>
        <div style="font-size: 24px; font-weight: 800; color: #b45309;">{esc(amt_txt)}</div>
      </div>
      <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border: 1px solid #e2e8f0; border-radius: 6px; border-collapse: separate;">
        {rows_html}
      </table>
      {btn_html}
      <p style="margin: 18px 0 0 0; color: #64748b; font-size: 12px;">
        The booking stays active until you approve. Approving cancels the booking and records the refund expense on the counter branch's cash drawer.
        Rejecting keeps the booking active.
      </p>
    """

    full_html = render_email_layout(f"Refund Approval Needed - {request_ref}", body_html)

    text_lines = ["REFUND APPROVAL NEEDED", trigger_txt, ""]
    text_lines += [f"{k}: {v}" for k, v in rows]
    if approvals_url:
        text_lines += ["", f"Review: {approvals_url}"]
    text_body = "\n".join(text_lines)

    return full_html, text_body


def build_referral_share_issued_email(
    booking_id,
    mr_no: str,
    patient_name: str,
    provider_name: str,
    share_amount,
    branch_name: str,
    issued_by_name: str,
    issued_at_str: str,
    tests_summary: str = "",
    description: str = "",
) -> tuple[str, str]:
    """
    Email sent to active Admins only when a referral share is issued/paid.
    Returns (html_body, text_body).
    """
    esc = html.escape
    amt_txt = f"Rs. {float(share_amount or 0):,.2f}"

    rows = [
        ("Booking #", str(booking_id)),
        ("MR No", mr_no or "-"),
        ("Patient", patient_name or "-"),
        ("Tests", tests_summary or "-"),
        ("Paid To (Referred By)", provider_name or "-"),
        ("Branch", branch_name or "-"),
        ("Issued By", issued_by_name or "Staff"),
        ("Issued At", issued_at_str or "-"),
    ]
    if description and description.strip():
        rows.append(("Description", description.strip()))

    rows_html = "".join(
        f"""<tr>
              <td style="padding: 8px 12px; border-bottom: 1px solid #edf2f7; color: #64748b; font-size: 13px; width: 42%;">{esc(k)}</td>
              <td style="padding: 8px 12px; border-bottom: 1px solid #edf2f7; color: #1e293b; font-size: 13px; font-weight: 600;">{esc(str(v))}</td>
            </tr>"""
        for k, v in rows
    )

    body_html = f"""
      <h2 style="margin: 0 0 6px 0; color: {BRAND_PRIMARY_COLOR}; font-size: 20px;">Referral Share Issued</h2>
      <p style="margin: 0 0 16px 0; color: #475569; font-size: 14px;">
        A referral commission payout has been recorded at <strong>{esc(branch_name or 'Main Branch')}</strong>.
      </p>
      <div style="background-color: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 6px; padding: 12px 16px; margin-bottom: 18px; text-align: center;">
        <div style="font-size: 12px; color: #065f46; text-transform: uppercase; letter-spacing: 0.5px;">Share Amount Paid</div>
        <div style="font-size: 24px; font-weight: 800; color: #047857;">{esc(amt_txt)}</div>
      </div>
      <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border: 1px solid #e2e8f0; border-radius: 6px; border-collapse: separate;">
        {rows_html}
      </table>
    """

    full_html = render_email_layout(f"Referral Share Issued - Booking #{booking_id}", body_html)

    text_lines = ["REFERRAL SHARE ISSUED", f"Share Amount Paid: {amt_txt}", ""]
    text_lines += [f"{k}: {v}" for k, v in rows]
    text_body = "\n".join(text_lines)

    return full_html, text_body


def build_pending_technician_email(
    lab_date_label: str,
    branch_groups: list[dict],
    total_pending: int,
    drive_url: str | None = None,
) -> tuple[str, str]:
    """
    Nightly 11:30 PM alert email to Admins when patients are still pending (Waiting)
    at the technician end. Returns (html_body, text_body).
    """
    esc = html.escape
    sections_html = []
    text_lines = [
        f"PENDING TECHNICIAN PATIENTS ALERT ({lab_date_label})",
        f"Total Pending Patients: {total_pending}",
        "",
    ]

    for grp in branch_groups:
        br_name = grp.get("branch_name") or "Branch"
        items = grp.get("items") or []
        text_lines.append(f"=== {br_name} ({len(items)} pending) ===")

        rows_html = ""
        for it in items:
            bid = it.get("display_booking_id") or it.get("booking_id") or "-"
            mr_no = it.get("mr_no") or "-"
            patient = it.get("patient_name") or "Patient"
            tests = it.get("tests_summary") or "-"
            booked_at = it.get("booked_time") or "-"
            booked_by = it.get("booked_by") or "Staff"
            rows_html += (
                f"<tr>"
                f"<td style=\"padding:7px 9px;border-bottom:1px solid #edf2f7;font-size:12.5px;font-weight:700;color:{BRAND_PRIMARY_COLOR};\">#{esc(str(bid))}</td>"
                f"<td style=\"padding:7px 9px;border-bottom:1px solid #edf2f7;font-size:12.5px;color:#1e293b;\"><strong>{esc(patient)}</strong><div style=\"font-size:11px;color:#64748b;\">MR: {esc(mr_no)}</div></td>"
                f"<td style=\"padding:7px 9px;border-bottom:1px solid #edf2f7;font-size:12px;color:#334155;\">{esc(tests)}</td>"
                f"<td style=\"padding:7px 9px;border-bottom:1px solid #edf2f7;font-size:12px;color:#475569;\">{esc(booked_at)}<div style=\"font-size:11px;color:#64748b;\">By: {esc(booked_by)}</div></td>"
                f"</tr>"
            )
            text_lines.append(f"  - #{bid} | {patient} (MR: {mr_no}) | {tests} | {booked_at} by {booked_by}")
        text_lines.append("")

        sections_html.append(f"""
          <div style="margin-bottom:18px;">
            <div style="font-size:13.5px;font-weight:700;color:#0f172a;margin-bottom:8px;">
              {esc(br_name)} <span style="background:#fef3c7;color:#92400e;border-radius:999px;padding:2px 8px;font-size:11px;margin-left:6px;">{len(items)} Waiting</span>
            </div>
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border:1px solid #e2e8f0;border-radius:6px;border-collapse:collapse;">
              <thead>
                <tr style="background:#f8fafc;">
                  <th style="padding:7px 9px;text-align:left;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0;">Booking</th>
                  <th style="padding:7px 9px;text-align:left;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0;">Patient</th>
                  <th style="padding:7px 9px;text-align:left;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0;">Tests</th>
                  <th style="padding:7px 9px;text-align:left;font-size:11px;color:#64748b;border-bottom:1px solid #e2e8f0;">Booked</th>
                </tr>
              </thead>
              <tbody>{rows_html}</tbody>
            </table>
          </div>
        """)

    cta_html = ""
    if drive_url:
        cta_html = f"""
          <div style="margin-top:18px;text-align:center;">
            <a href="{esc(drive_url)}" style="display:inline-block;background:{BRAND_PRIMARY_COLOR};color:#ffffff;text-decoration:none;font-weight:600;font-size:13.5px;padding:10px 22px;border-radius:6px;">
              Open Technician Drive
            </a>
          </div>
        """

    body_html = f"""
      <h2 style="margin:0 0 6px 0;color:#b45309;font-size:20px;">Pending Technician Patients Alert (11:30 PM)</h2>
      <p style="margin:0 0 16px 0;color:#475569;font-size:14px;">
        The following <strong>{total_pending}</strong> patient(s) for Lab Day <strong>{esc(lab_date_label)}</strong> are still marked <strong>Waiting</strong> at the technician end.
      </p>
      {''.join(sections_html)}
      {cta_html}
    """

    full_html = render_email_layout(f"Pending Technician Patients ({total_pending}) - {lab_date_label}", body_html)
    return full_html, "\n".join(text_lines)


def build_daily_closing_sheet_email(
    sheet_data: dict,
    sheet_url: str | None = None,
) -> tuple[str, str]:
    """
    Automated 1:00 AM Daily Closing Sheet email digest for Admins.
    Returns (html_body, text_body).
    """
    esc = html.escape
    meta = sheet_data.get("meta") or {}
    inc = sheet_data.get("income") or {}
    exp = sheet_data.get("expenses") or {}
    recon = sheet_data.get("reconciliation") or {}
    mri = sheet_data.get("mri") or {}
    other_tests = sheet_data.get("other_tests") or {}
    appts = sheet_data.get("appointments") or {}
    xfers = sheet_data.get("transfers") or {}
    ref_info = sheet_data.get("refunds_info") or {}

    branch_name = meta.get("branch_name") or "Branch"
    date_lbl = meta.get("date_formatted") or meta.get("date_iso") or "-"
    day_name = meta.get("day_name") or ""

    def _m(v):
        return f"Rs. {float(v or 0):,.0f}"

    summary_rows = [
        ("Day Total Income", _m(inc.get("total"))),
        ("  Cash / Online / Card", f"{_m(inc.get('cash'))} / {_m(inc.get('online'))} / {_m(inc.get('card'))}"),
        ("  Transfer-Out Cash Held", _m(inc.get("transferred_out_held"))),
        ("Day Total Expenses", _m(exp.get("total"))),
        ("Expected Cash in Drawer", _m(recon.get("expected_drawer"))),
        ("Appointments Given / Advance", f"{int(appts.get('given') or 0)} / {_m(appts.get('advance_collected'))}"),
        ("Transfers Sent Out / Held", f"{int(xfers.get('transferred_out_cases') or 0)} / {_m(xfers.get('transferred_out_cash'))}"),
        ("Transfers Received In / Dues", f"{int(xfers.get('transferred_in_cases') or 0)} / {_m(xfers.get('transferred_in_cash'))}"),
        ("MRI Screening / Full / Contrast",
         f"{int((mri.get('screening') or {}).get('cases') or 0)} ({_m((mri.get('screening') or {}).get('amount'))}) · "
         f"{int((mri.get('full_study') or {}).get('cases') or 0)} ({_m((mri.get('full_study') or {}).get('amount'))}) · "
         f"{int((mri.get('contrast') or {}).get('cases') or 0)} ({_m((mri.get('contrast') or {}).get('amount'))})"),
        ("Other Category Tests", f"{int(other_tests.get('total_count') or 0)} ({_m(other_tests.get('total_amount'))})"),
        ("Refunds (Count / Amount)", f"{int(ref_info.get('count') or 0)} / {_m(ref_info.get('amount'))}"),
    ]

    rows_html = "".join(
        f"""<tr>
              <td style="padding:7px 11px;border-bottom:1px solid #edf2f7;color:#64748b;font-size:12.5px;width:46%;">{esc(k)}</td>
              <td style="padding:7px 11px;border-bottom:1px solid #edf2f7;color:#0f172a;font-size:12.5px;font-weight:700;text-align:right;">{esc(str(v))}</td>
            </tr>"""
        for k, v in summary_rows
    )

    exp_rows = exp.get("rows") or []
    exp_list_html = ""
    if exp_rows:
        exp_items_parts = []
        for r in exp_rows[:20]:
            desc_val = (r.get("description") or "").strip()
            desc_html = f'<div style="font-size:11px;color:#64748b;">{esc(desc_val)}</div>' if desc_val else ""
            exp_items_parts.append(
                "<tr>"
                f'<td style="padding:6px 10px;border-bottom:1px solid #f1f5f9;font-size:12px;color:#1e293b;">{esc(r.get("name") or "Expense")}{desc_html}</td>'
                f'<td style="padding:6px 10px;border-bottom:1px solid #f1f5f9;font-size:12px;font-weight:700;color:#b91c1c;text-align:right;">{esc(_m(r.get("amount")))}</td>'
                "</tr>"
            )
        exp_items_html = "".join(exp_items_parts)
        exp_list_html = f"""
          <div style="margin-top:16px;">
            <div style="font-size:12.5px;font-weight:700;color:#334155;margin-bottom:6px;text-transform:uppercase;">Day Expense Breakdown</div>
            <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border:1px solid #e2e8f0;border-radius:6px;border-collapse:collapse;">
              {exp_items_html}
            </table>
          </div>
        """

    cta_html = ""
    if sheet_url:
        cta_html = f"""
          <div style="margin-top:18px;text-align:center;">
            <a href="{esc(sheet_url)}" style="display:inline-block;background:{BRAND_PRIMARY_COLOR};color:#ffffff;text-decoration:none;font-weight:600;font-size:13.5px;padding:10px 22px;border-radius:6px;">
              Open Full Printable Day Closing Sheet
            </a>
          </div>
        """

    body_html = f"""
      <h2 style="margin:0 0 6px 0;color:{BRAND_PRIMARY_COLOR};font-size:20px;">Daily Closing Sheet &mdash; {esc(branch_name)}</h2>
      <p style="margin:0 0 16px 0;color:#475569;font-size:13.5px;">
        Automated 1:00 AM Lab Day Summary for <strong>{esc(day_name)} {esc(date_lbl)}</strong> (08:00 AM &rarr; 04:00 AM+1).
      </p>
      <div style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:6px;padding:12px 16px;margin-bottom:16px;text-align:center;">
        <div style="font-size:11.5px;color:#166534;text-transform:uppercase;letter-spacing:0.5px;">Expected Cash in Drawer</div>
        <div style="font-size:24px;font-weight:800;color:#15803d;">{esc(_m(recon.get('expected_drawer')))}</div>
      </div>
      <table role="presentation" border="0" cellpadding="0" cellspacing="0" width="100%" style="border:1px solid #e2e8f0;border-radius:6px;border-collapse:collapse;">
        {rows_html}
      </table>
      {exp_list_html}
      {cta_html}
    """

    full_html = render_email_layout(f"Daily Closing Sheet - {branch_name} ({date_lbl})", body_html)

    text_lines = [
        f"DAILY CLOSING SHEET - {branch_name} ({day_name} {date_lbl})",
        "",
    ] + [f"{k.strip()}: {v}" for k, v in summary_rows]
    if sheet_url:
        text_lines += ["", f"Open Printable Sheet: {sheet_url}"]

    return full_html, "\n".join(text_lines)
