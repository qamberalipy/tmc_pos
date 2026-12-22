"""
Admin Spotlight — Day in Focus Engine
Single-roundtrip consolidated PostgreSQL CTE query delivering complete financial,
clinical, branch-comparison, people, alert, and drill-down ledger telemetry
for any lab day (08:00 AM -> 04:00 AM+1 Asia/Karachi).
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import text
from app.extensions import db
from app.utils.timezone import to_local


def _fmt_duration(seconds):
    total_sec = max(0, int(seconds or 0))
    hrs, rem = divmod(total_sec, 3600)
    mins, _ = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs}h {mins:02d}m"
    return f"{mins}m"


def _parse_iso_dt(iso_val):
    if not iso_val:
        return None
    if isinstance(iso_val, datetime):
        return iso_val if iso_val.tzinfo else iso_val.replace(tzinfo=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(iso_val).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _norm_role_label(raw_role):
    r = str(raw_role or "").strip().lower()
    if r == "techician" or r == "technician":
        return "Technician"
    if r == "doctor":
        return "Doctor"
    if r == "admin":
        return "Admin"
    if r == "staff":
        return "Staff"
    return r.title() if r else "Staff"


def _fetch_day_activity_events(start_utc, end_utc, filter_branch, clean_branch_id):
    """Fetch a unified chronological feed of all portal events for the lab day & branch."""
    sql = text("""
        SELECT * FROM (
            -- 1. Booking / Appointment Created
            SELECT
                tb.create_at AS event_ts,
                'booking' AS category,
                CASE WHEN tb.is_appointment IS TRUE THEN 'Appointment Created' ELSE 'Booking Created' END AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || tb.branch_id::text) AS branch_name,
                COALESCE(tb.id::text, '') AS ref_id,
                COALESCE(tb.patient_name, 'Patient') AS subject,
                CASE
                    WHEN tb.is_appointment IS TRUE THEN
                        COALESCE(u.name, 'Staff') || ' booked appointment #' || tb.id::text || ' for ' || COALESCE(tb.patient_name, 'Patient')
                    ELSE
                        COALESCE(u.name, 'Staff') || ' created booking #' || tb.id::text || ' for ' || COALESCE(tb.patient_name, 'Patient')
                END AS headline,
                COALESCE((
                    SELECT string_agg(tr.test_name, ', ')
                    FROM test_booking_details tbd
                    JOIN test_registration tr ON tr.id = tbd.test_id
                    WHERE tbd.booking_id = tb.id
                ), 'Tests') || ' · Net Rs. ' || TRIM(TO_CHAR(COALESCE(tb.net_receivable, 0), 'FM999,999,990')) ||
                CASE WHEN COALESCE(tb.paid_amount, 0) > 0
                     THEN ' · Paid Rs. ' || TRIM(TO_CHAR(COALESCE(tb.paid_amount, 0), 'FM999,999,990')) || ' (' || COALESCE(tb.payment_type::text, 'Cash') || ')'
                     ELSE ' · Unpaid' END AS detail,
                COALESCE(tb.paid_amount, 0)::float AS amount
            FROM test_booking tb
            LEFT JOIN "user" u ON u.id = tb.create_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = tb.branch_id
            WHERE (:filter_branch = FALSE OR tb.branch_id = :branch_id)
              AND (tb.is_transferred_in IS FALSE OR tb.is_transferred_in IS NULL)
              AND tb.create_at >= :start_utc AND tb.create_at <= :end_utc

            UNION ALL

            -- 2. Due Clearance Collected
            SELECT
                pt.payment_date AS event_ts,
                'money' AS category,
                'Due Cleared' AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || pt.branch_id::text) AS branch_name,
                COALESCE(pt.booking_id::text, '') AS ref_id,
                COALESCE(tb.patient_name, 'Patient') AS subject,
                COALESCE(u.name, 'Staff') || ' cleared due Rs. ' || TRIM(TO_CHAR(COALESCE(pt.amount, 0), 'FM999,999,990')) ||
                ' for booking #' || COALESCE(pt.booking_id::text, '?') ||
                CASE WHEN tb.patient_name IS NOT NULL THEN ' (' || tb.patient_name || ')' ELSE '' END AS headline,
                'Method: ' || COALESCE(pt.payment_type::text, 'Cash') AS detail,
                COALESCE(pt.amount, 0)::float AS amount
            FROM payment_transactions pt
            LEFT JOIN test_booking tb ON tb.id = pt.booking_id
            LEFT JOIN "user" u ON u.id = pt.created_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = pt.branch_id
            WHERE (:filter_branch = FALSE OR pt.branch_id = :branch_id)
              AND pt.transaction_type = 'DueClearance'
              AND pt.direction = 'IN'
              AND pt.payment_date >= :start_utc AND pt.payment_date <= :end_utc

            UNION ALL

            -- 3. Technician Attended Patient
            SELECT
                tb.tech_done_at AS event_ts,
                'tech' AS category,
                'Case Attended' AS event_type,
                COALESCE(u.name, 'Technician') AS actor,
                COALESCE(rl.role, 'techician') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || tb.branch_id::text) AS branch_name,
                COALESCE(tb.id::text, '') AS ref_id,
                COALESCE(tb.patient_name, 'Patient') AS subject,
                COALESCE(u.name, 'Technician') || ' attended booking #' || tb.id::text || ' (' || COALESCE(tb.patient_name, 'Patient') || ')' AS headline,
                COALESCE((
                    SELECT string_agg(tr.test_name, ', ')
                    FROM test_booking_details tbd
                    JOIN test_registration tr ON tr.id = tbd.test_id
                    WHERE tbd.booking_id = tb.id
                ), 'Scan completed') AS detail,
                0.0::float AS amount
            FROM test_booking tb
            LEFT JOIN "user" u ON u.id = tb.tech_done_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = tb.branch_id
            WHERE (:filter_branch = FALSE OR tb.branch_id = :branch_id)
              AND tb.tech_done_at IS NOT NULL
              AND tb.tech_done_at >= :start_utc AND tb.tech_done_at <= :end_utc

            UNION ALL

            -- 4. Technician Media Uploaded
            SELECT
                tbm.uploaded_at AS event_ts,
                'tech' AS category,
                'Scan Media Uploaded' AS event_type,
                COALESCE(u.name, 'Technician') AS actor,
                COALESCE(rl.role, 'techician') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || tb.branch_id::text) AS branch_name,
                COALESCE(tbm.booking_id::text, '') AS ref_id,
                COALESCE(tb.patient_name, 'Patient') AS subject,
                COALESCE(u.name, 'Technician') || ' uploaded scan file for booking #' || tbm.booking_id::text ||
                CASE WHEN tb.patient_name IS NOT NULL THEN ' (' || tb.patient_name || ')' ELSE '' END AS headline,
                COALESCE(tbm.file_name, 'Media file') AS detail,
                0.0::float AS amount
            FROM technician_booking_media tbm
            JOIN test_booking tb ON tb.id = tbm.booking_id
            LEFT JOIN "user" u ON u.id = tbm.uploaded_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = tb.branch_id
            WHERE (:filter_branch = FALSE OR tb.branch_id = :branch_id)
              AND (tbm.is_active IS TRUE OR tbm.is_active IS NULL)
              AND tbm.uploaded_at >= :start_utc AND tbm.uploaded_at <= :end_utc

            UNION ALL

            -- 5. Inventory / Film Packet Scanned Out
            SELECT
                ior.requested_at AS event_ts,
                'inventory' AS category,
                'Inventory Scanned' AS event_type,
                COALESCE(u.name, 'Technician') AS actor,
                COALESCE(rl.role, 'techician') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || ior.branch_id::text) AS branch_name,
                COALESCE(ior.unit_code, '') AS ref_id,
                COALESCE(ior.custom_item_name, ior.item_type, 'Item') AS subject,
                COALESCE(u.name, 'Technician') || ' scanned ' || COALESCE(ior.units_per_pack::text, '0') || ' ' ||
                CASE
                    WHEN ior.item_type = 'MRI_FILM' THEN 'MRI films into printer'
                    WHEN ior.item_type = 'XRAY_FILM' THEN 'X-Ray films out'
                    WHEN ior.item_type = 'MRI_CONTRAST' THEN 'ml MRI contrast out'
                    ELSE COALESCE(ior.custom_item_name, ior.item_type, 'units') || ' out'
                END || ' (Code #' || COALESCE(ior.unit_code, '-') || ')' AS headline,
                'Status: ' || COALESCE(ior.status, 'Pending') ||
                CASE WHEN COALESCE(ior.technician_note, '') <> '' THEN ' · ' || ior.technician_note ELSE '' END AS detail,
                0.0::float AS amount
            FROM inventory_out_requests ior
            LEFT JOIN "user" u ON u.id = ior.requested_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = ior.branch_id
            WHERE (:filter_branch = FALSE OR ior.branch_id = :branch_id)
              AND ior.requested_at >= :start_utc AND ior.requested_at <= :end_utc

            UNION ALL

            -- 6. Manual Film Inventory IN / ADJUST (excluding QR scans already captured above)
            SELECT
                fit.created_at AS event_ts,
                'inventory' AS category,
                'Film Stock ' || fit.transaction_type::text AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || fit.branch_id::text) AS branch_name,
                COALESCE(fit.id::text, '') AS ref_id,
                'Film Inventory' AS subject,
                COALESCE(u.name, 'Staff') ||
                CASE
                    WHEN fit.transaction_type = 'IN' THEN ' added ' || ABS(COALESCE(fit.quantity, 0))::text || ' films to printer inventory'
                    ELSE ' adjusted printer inventory by ' || COALESCE(fit.quantity, 0)::text || ' films'
                END AS headline,
                COALESCE(fit.reason, 'Manual inventory entry') AS detail,
                0.0::float AS amount
            FROM film_inventory_transactions fit
            LEFT JOIN "user" u ON u.id = fit.handled_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = fit.branch_id
            WHERE (:filter_branch = FALSE OR fit.branch_id = :branch_id)
              AND fit.transaction_type IN ('IN', 'ADJUST')
              AND fit.id NOT IN (SELECT film_txn_id FROM inventory_out_requests WHERE film_txn_id IS NOT NULL)
              AND fit.created_at >= :start_utc AND fit.created_at <= :end_utc

            UNION ALL

            -- 7. Film Issued / Unticked to Patient
            SELECT
                fil.created_at AS event_ts,
                'inventory' AS category,
                'Film ' || COALESCE(fil.action, 'Updated') AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || fil.branch_id::text) AS branch_name,
                COALESCE(fil.booking_id::text, '') AS ref_id,
                COALESCE(fil.test_name, 'Test') AS subject,
                COALESCE(u.name, 'Staff') || ' ' || LOWER(COALESCE(fil.action, 'updated')) || ' film for booking #' || fil.booking_id::text ||
                CASE WHEN tb.patient_name IS NOT NULL THEN ' (' || tb.patient_name || ')' ELSE '' END AS headline,
                COALESCE(fil.test_name, 'Test') AS detail,
                0.0::float AS amount
            FROM film_issue_logs fil
            LEFT JOIN test_booking tb ON tb.id = fil.booking_id
            LEFT JOIN "user" u ON u.id = fil.user_id
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = fil.branch_id
            WHERE (:filter_branch = FALSE OR fil.branch_id = :branch_id)
              AND fil.created_at >= :start_utc AND fil.created_at <= :end_utc

            UNION ALL

            -- 8. Extra / Repeat / Error Film Usage
            SELECT
                tfu.used_at AS event_ts,
                'inventory' AS category,
                tfu.usage_type::text || ' Film' AS event_type,
                COALESCE(u.name, 'Technician') AS actor,
                COALESCE(rl.role, 'techician') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || tfu.branch_id::text) AS branch_name,
                COALESCE(tfu.booking_id::text, '') AS ref_id,
                COALESCE(tb.patient_name, 'Patient') AS subject,
                COALESCE(u.name, 'Technician') || ' logged ' || tfu.usage_type::text || ' film usage (' || COALESCE(tfu.films_used, 0)::text || ' film(s)) on booking #' || tfu.booking_id::text ||
                CASE WHEN tb.patient_name IS NOT NULL THEN ' (' || tb.patient_name || ')' ELSE '' END AS headline,
                COALESCE(tfu.reason, 'Film usage adjustment') AS detail,
                0.0::float AS amount
            FROM test_film_usage tfu
            LEFT JOIN test_booking tb ON tb.id = tfu.booking_id
            LEFT JOIN "user" u ON u.id = tfu.used_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = tfu.branch_id
            WHERE (:filter_branch = FALSE OR tfu.branch_id = :branch_id)
              AND tfu.usage_type <> 'Normal'
              AND tfu.used_at >= :start_utc AND tfu.used_at <= :end_utc

            UNION ALL

            -- 9. Expense Recorded (excluding refund & referral-share auto-expenses which have dedicated events)
            SELECT
                e.created_at AS event_ts,
                'money' AS category,
                'Expense Recorded' AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || e.branch_id::text) AS branch_name,
                COALESCE(e.id::text, '') AS ref_id,
                COALESCE(eh.name, 'Expense') AS subject,
                COALESCE(u.name, 'Staff') || ' recorded ' || COALESCE(eh.name, 'Expense') || ' of Rs. ' || TRIM(TO_CHAR(COALESCE(e.amount, 0), 'FM999,999,990')) AS headline,
                TRIM(BOTH ' ·' FROM COALESCE('Paid to: ' || NULLIF(e.paid_to, ''), '') ||
                CASE WHEN COALESCE(e.description, '') <> '' THEN ' · ' || e.description ELSE '' END) ||
                ' · ' || COALESCE(e.payment_method::text, 'Cash') AS detail,
                COALESCE(e.amount, 0)::float AS amount
            FROM expenses e
            LEFT JOIN expense_head eh ON eh.id = e.expense_head_id
            LEFT JOIN "user" u ON u.id = e.created_by
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = e.branch_id
            WHERE (:filter_branch = FALSE OR e.branch_id = :branch_id)
              AND (e.is_deleted IS FALSE OR e.is_deleted IS NULL)
              AND LOWER(COALESCE(eh.name, '')) NOT LIKE '%refund%'
              AND e.id NOT IN (SELECT expense_id FROM referral_share WHERE expense_id IS NOT NULL)
              AND e.created_at >= :start_utc AND e.created_at <= :end_utc

            UNION ALL

            -- 10. Referral Share Issued
            SELECT
                COALESCE(e.created_at, rs.paid_at AT TIME ZONE 'UTC') AS event_ts,
                'money' AS category,
                'Referral Share Issued' AS event_type,
                COALESCE(eu.name, cu.name, 'Staff') AS actor,
                COALESCE(erl.role, crl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || COALESCE(rs.branch_id, e.branch_id)::text) AS branch_name,
                COALESCE(rs.booking_id::text, '') AS ref_id,
                COALESCE(ref.name, 'Doctor') AS subject,
                COALESCE(eu.name, cu.name, 'Staff') || ' issued referral share Rs. ' || TRIM(TO_CHAR(COALESCE(rs.share_amount, 0), 'FM999,999,990')) ||
                ' to ' || COALESCE(ref.name, 'Referring Person') || ' for booking #' || rs.booking_id::text AS headline,
                CASE WHEN tb.patient_name IS NOT NULL THEN 'Patient: ' || tb.patient_name ELSE 'Referral commission paid' END ||
                CASE WHEN e.payment_method IS NOT NULL THEN ' · ' || e.payment_method::text ELSE '' END AS detail,
                COALESCE(rs.share_amount, 0)::float AS amount
            FROM referral_share rs
            LEFT JOIN expenses e ON e.id = rs.expense_id
            LEFT JOIN referred ref ON ref.id = rs.referred_id
            LEFT JOIN test_booking tb ON tb.id = rs.booking_id
            LEFT JOIN "user" eu ON eu.id = e.created_by
            LEFT JOIN role erl ON erl.id = eu.role_id
            LEFT JOIN "user" cu ON cu.id = rs.created_by
            LEFT JOIN role crl ON crl.id = cu.role_id
            LEFT JOIN branch b ON b.id = COALESCE(rs.branch_id, e.branch_id)
            WHERE rs.is_paid IS TRUE
              AND (:filter_branch = FALSE OR COALESCE(rs.branch_id, e.branch_id) = :branch_id)
              AND COALESCE(e.created_at, rs.paid_at AT TIME ZONE 'UTC') >= :start_utc
              AND COALESCE(e.created_at, rs.paid_at AT TIME ZONE 'UTC') <= :end_utc

            UNION ALL

            -- 11. Refund Issued
            SELECT
                brl.created_at AS event_ts,
                'refund' AS category,
                'Refund Issued' AS event_type,
                COALESCE(iu.name, 'Staff') AS actor,
                COALESCE(irl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || brl.branch_id::text) AS branch_name,
                COALESCE(brl.booking_id::text, '') AS ref_id,
                COALESCE(brl.patient_name, 'Patient') AS subject,
                COALESCE(iu.name, 'Staff') || ' issued refund Rs. ' || TRIM(TO_CHAR(COALESCE(brl.refund_amount, 0), 'FM999,999,990')) ||
                ' for booking #' || brl.booking_id::text || ' (' || COALESCE(brl.patient_name, 'Patient') || ')' AS headline,
                COALESCE(brl.reason, 'Refund') ||
                CASE WHEN COALESCE(brl.approval_source, '') <> '' THEN ' · ' || brl.approval_source ELSE '' END AS detail,
                COALESCE(brl.refund_amount, 0)::float AS amount
            FROM booking_refund_logs brl
            LEFT JOIN "user" iu ON iu.id = brl.initiated_by_user_id
            LEFT JOIN role irl ON irl.id = iu.role_id
            LEFT JOIN branch b ON b.id = brl.branch_id
            WHERE (:filter_branch = FALSE OR brl.branch_id = :branch_id)
              AND brl.created_at >= :start_utc AND brl.created_at <= :end_utc

            UNION ALL

            -- 12. Booking Deleted
            SELECT
                dbl.deleted_at AS event_ts,
                'refund' AS category,
                'Booking Deleted' AS event_type,
                COALESCE(du.name, dbl.deleted_by_name, 'Admin') AS actor,
                COALESCE(drl.role, 'admin') AS actor_role,
                COALESCE(b.branch_name, dbl.branch_name, 'Branch #' || dbl.branch_id::text) AS branch_name,
                COALESCE(dbl.booking_id::text, '') AS ref_id,
                COALESCE(dbl.patient_name, 'Patient') AS subject,
                COALESCE(du.name, dbl.deleted_by_name, 'Admin') || ' permanently deleted booking #' || dbl.booking_id::text ||
                ' (' || COALESCE(dbl.patient_name, 'Patient') || ')' AS headline,
                COALESCE(dbl.reason, 'Deleted by Admin') AS detail,
                COALESCE(dbl.paid_amount, 0)::float AS amount
            FROM deleted_booking_logs dbl
            LEFT JOIN "user" du ON du.id = dbl.deleted_by_user_id
            LEFT JOIN role drl ON drl.id = du.role_id
            LEFT JOIN branch b ON b.id = dbl.branch_id
            WHERE (:filter_branch = FALSE OR dbl.branch_id = :branch_id)
              AND dbl.deleted_at >= :start_utc AND dbl.deleted_at <= :end_utc

            UNION ALL

            -- 13. Case Transferred
            SELECT
                btl.transferred_at AS event_ts,
                'transfer' AS category,
                'Case Transferred' AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(fb.branch_name, 'Branch #' || btl.from_branch_id::text) || ' → ' || COALESCE(tb2.branch_name, 'Branch #' || btl.to_branch_id::text) AS branch_name,
                COALESCE(btl.old_booking_id::text, '') AS ref_id,
                COALESCE(btl.patient_name, 'Patient') AS subject,
                COALESCE(u.name, 'Staff') || ' transferred booking #' || COALESCE(btl.old_booking_id::text, '?') ||
                ' (' || COALESCE(btl.patient_name, 'Patient') || ') from ' ||
                REPLACE(COALESCE(fb.branch_name, 'Branch #' || btl.from_branch_id::text), ' Branch', '') || ' to ' ||
                REPLACE(COALESCE(tb2.branch_name, 'Branch #' || btl.to_branch_id::text), ' Branch', '') AS headline,
                CASE WHEN COALESCE(btl.transferred_cash_held, 0) > 0
                     THEN 'Held: Rs. ' || TRIM(TO_CHAR(btl.transferred_cash_held, 'FM999,999,990')) || ' · '
                     ELSE '' END || COALESCE(btl.reason, 'Branch transfer') AS detail,
                COALESCE(btl.transferred_cash_held, 0)::float AS amount
            FROM booking_transfer_logs btl
            LEFT JOIN "user" u ON u.id = btl.transferred_by_user_id
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch fb ON fb.id = btl.from_branch_id
            LEFT JOIN branch tb2 ON tb2.id = btl.to_branch_id
            WHERE (:filter_branch = FALSE OR btl.from_branch_id = :branch_id OR btl.to_branch_id = :branch_id)
              AND btl.transferred_at >= :start_utc AND btl.transferred_at <= :end_utc

            UNION ALL

            -- 14. Shift Logged In
            SELECT
                ss.start_time AS event_ts,
                'shift' AS category,
                'Shift Started' AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || ss.branch_id::text) AS branch_name,
                COALESCE(ss.id::text, '') AS ref_id,
                COALESCE(u.name, 'Staff') AS subject,
                COALESCE(u.name, 'Staff') || ' logged in (shift started)' AS headline,
                'Role: ' || INITCAP(REPLACE(COALESCE(rl.role, 'staff'), 'techician', 'technician')) AS detail,
                0.0::float AS amount
            FROM shift_sessions ss
            LEFT JOIN "user" u ON u.id = ss.user_id
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = ss.branch_id
            WHERE (:filter_branch = FALSE OR ss.branch_id = :branch_id)
              AND ss.start_time >= :start_utc AND ss.start_time <= :end_utc

            UNION ALL

            -- 15. Shift Logged Out
            SELECT
                ss.end_time AS event_ts,
                'shift' AS category,
                'Shift Ended' AS event_type,
                COALESCE(u.name, 'Staff') AS actor,
                COALESCE(rl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || ss.branch_id::text) AS branch_name,
                COALESCE(ss.id::text, '') AS ref_id,
                COALESCE(u.name, 'Staff') AS subject,
                COALESCE(u.name, 'Staff') || ' logged out (shift ended)' AS headline,
                'Role: ' || INITCAP(REPLACE(COALESCE(rl.role, 'staff'), 'techician', 'technician')) AS detail,
                0.0::float AS amount
            FROM shift_sessions ss
            LEFT JOIN "user" u ON u.id = ss.user_id
            LEFT JOIN role rl ON rl.id = u.role_id
            LEFT JOIN branch b ON b.id = ss.branch_id
            WHERE (:filter_branch = FALSE OR ss.branch_id = :branch_id)
              AND ss.end_time IS NOT NULL
              AND ss.end_time >= :start_utc AND ss.end_time <= :end_utc

            UNION ALL

            -- 16. Assigned to Radiologist
            SELECT
                drd.report_at AS event_ts,
                'report' AS category,
                'Assigned to Doctor' AS event_type,
                COALESCE(au.name, 'Staff') AS actor,
                COALESCE(arl.role, 'staff') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || COALESCE(drd.branch_id, tb.branch_id)::text) AS branch_name,
                COALESCE(drd.booking_id, '') AS ref_id,
                COALESCE(tb.patient_name, 'Patient') AS subject,
                COALESCE(au.name, 'Staff') || ' assigned booking #' || COALESCE(drd.booking_id, '?') ||
                CASE WHEN tb.patient_name IS NOT NULL THEN ' (' || tb.patient_name || ')' ELSE '' END ||
                ' to ' || COALESCE(du.name, 'Radiologist') AS headline,
                COALESCE(tr.test_name, 'Report') AS detail,
                0.0::float AS amount
            FROM doctor_reporting_details drd
            LEFT JOIN test_booking tb ON tb.id::text = drd.booking_id
            LEFT JOIN test_registration tr ON tr.id = drd.test_id
            LEFT JOIN "user" au ON au.id = drd.assign_by
            LEFT JOIN role arl ON arl.id = au.role_id
            LEFT JOIN "user" du ON du.id::text = drd.doctor_id
            LEFT JOIN branch b ON b.id = COALESCE(drd.branch_id, tb.branch_id)
            WHERE (:filter_branch = FALSE OR COALESCE(drd.branch_id, tb.branch_id) = :branch_id)
              AND (drd.is_active IS TRUE OR drd.is_active IS NULL)
              AND drd.report_at >= :start_utc AND drd.report_at <= :end_utc

            UNION ALL

            -- 17. Radiologist Report Submitted
            SELECT
                dr.created_at AS event_ts,
                'report' AS category,
                'Report Submitted' AS event_type,
                COALESCE(du.name, 'Radiologist') AS actor,
                COALESCE(drl.role, 'doctor') AS actor_role,
                COALESCE(b.branch_name, 'Branch #' || COALESCE(drd.branch_id, tb.branch_id)::text) AS branch_name,
                COALESCE(dr.booking_id, '') AS ref_id,
                COALESCE(dr.patient_name, 'Patient') AS subject,
                COALESCE(du.name, 'Radiologist') || ' submitted report for booking #' || COALESCE(dr.booking_id, '?') ||
                ' (' || COALESCE(dr.patient_name, 'Patient') || ')' AS headline,
                COALESCE(tr.test_name, 'Report') ||
                CASE WHEN COALESCE(dr.report_file_name, '') <> '' THEN ' · ' || dr.report_file_name ELSE ' · In-Portal Report' END AS detail,
                0.0::float AS amount
            FROM doctor_report_data dr
            LEFT JOIN doctor_reporting_details drd ON drd.report_details_id = dr.id
            LEFT JOIN test_booking tb ON tb.id::text = dr.booking_id
            LEFT JOIN test_registration tr ON tr.id = dr.test_id
            LEFT JOIN "user" du ON du.id = dr.created_by
            LEFT JOIN role drl ON drl.id = du.role_id
            LEFT JOIN branch b ON b.id = COALESCE(drd.branch_id, tb.branch_id)
            WHERE (:filter_branch = FALSE OR COALESCE(drd.branch_id, tb.branch_id) = :branch_id)
              AND dr.created_at >= :start_utc AND dr.created_at <= :end_utc
        ) AS ev
        ORDER BY ev.event_ts DESC NULLS LAST
        LIMIT 800
    """)

    rows = db.session.execute(sql, {
        "filter_branch": filter_branch,
        "branch_id": clean_branch_id if clean_branch_id is not None else 0,
        "start_utc": start_utc,
        "end_utc": end_utc,
    }).mappings().all()

    events = []
    for r in rows:
        dt = r["event_ts"]
        if dt is not None and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        events.append({
            "ts": dt.isoformat() if dt else "",
            "time": to_local(dt, "%I:%M:%S %p") if dt else "—",
            "category": r["category"],
            "event_type": r["event_type"],
            "actor": r["actor"] or "Staff",
            "actor_role": _norm_role_label(r["actor_role"]),
            "branch_name": (r["branch_name"] or "").replace(" Branch", "").strip(),
            "ref_id": r["ref_id"] or "",
            "subject": r["subject"] or "",
            "headline": r["headline"] or "",
            "detail": r["detail"] or "",
            "amount": round(float(r["amount"] or 0), 2),
        })
    return events


def get_spotlight_day_data(date_str=None, branch_id=None):
    """Fetch complete Day-in-Focus telemetry in a single consolidated SQL round-trip."""
    now_utc = datetime.now(timezone.utc)
    local_tz = ZoneInfo("Asia/Karachi")
    now_local = now_utc.astimezone(local_tz)
    lab_today = (now_local - timedelta(days=1)).date() if now_local.hour < 8 else now_local.date()

    if date_str:
        try:
            target_date = datetime.strptime(str(date_str).strip(), "%Y-%m-%d").date()
        except ValueError:
            target_date = lab_today
    else:
        target_date = lab_today

    is_live = (target_date == lab_today)
    start_utc = datetime(target_date.year, target_date.month, target_date.day, 8, 0, 0, tzinfo=local_tz).astimezone(timezone.utc)
    end_utc = start_utc + timedelta(hours=20)
    prev_start_utc = start_utc - timedelta(days=1)
    prev_end_utc = prev_start_utc + timedelta(hours=20)

    filter_branch = False
    clean_branch_id = None
    if branch_id is not None and str(branch_id).strip() not in ("", "all", "0"):
        try:
            clean_branch_id = int(branch_id)
            filter_branch = True
        except (ValueError, TypeError):
            filter_branch = False

    sql = text("""
        WITH active_branches AS (
            SELECT id, branch_name
            FROM branch
            WHERE is_active IS TRUE OR is_active IS NULL
            ORDER BY id ASC
        ),
        branches_json AS (
            SELECT COALESCE(json_agg(json_build_object('id', id, 'name', branch_name) ORDER BY id), '[]'::json) AS arr
            FROM active_branches
        ),
        -- Day Bookings (scoped)
        day_bk AS (
            SELECT
                tb.*,
                COALESCE(b.branch_name, 'Branch #' || tb.branch_id::text) AS branch_name,
                COALESCE(u.name, 'Staff') AS booked_by_name,
                COALESCE(tu.name, '') AS tech_done_by_name,
                (SELECT COUNT(*) FROM test_booking_details tbd WHERE tbd.booking_id = tb.id) AS tests_count,
                (SELECT COALESCE(string_agg(tr.test_name, ', '), '')
                 FROM test_booking_details tbd
                 JOIN test_registration tr ON tr.id = tbd.test_id
                 WHERE tbd.booking_id = tb.id) AS tests_summary
            FROM test_booking tb
            LEFT JOIN branch b ON b.id = tb.branch_id
            LEFT JOIN "user" u ON u.id = tb.create_by
            LEFT JOIN "user" tu ON tu.id = tb.tech_done_by
            WHERE (:filter_branch = FALSE OR tb.branch_id = :branch_id)
              AND tb.create_at >= :start_utc AND tb.create_at <= :end_utc
        ),
        bk_summary AS (
            SELECT
                COUNT(*) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL) AS total_bookings,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (is_appointment IS FALSE OR is_appointment IS NULL)) AS normal_bookings,
                COUNT(*) FILTER (WHERE is_appointment IS TRUE AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)) AS appointments_count,
                COUNT(*) FILTER (WHERE is_transferred_in IS TRUE) AS transfers_in_count,
                COUNT(*) FILTER (WHERE is_transferred_out IS TRUE) AS transfers_out_count,
                COALESCE(SUM(total_amount) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL), 0)::float AS gross_billed,
                COALESCE(SUM(net_receivable) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL), 0)::float AS total_billed,
                COALESCE(SUM(GREATEST(COALESCE(total_amount, 0) - COALESCE(net_receivable, 0), 0)) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL), 0)::float AS total_discounts,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (COALESCE(total_amount, 0) - COALESCE(net_receivable, 0)) > 0) AS discounted_cases,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (COALESCE(total_amount, 0) - COALESCE(net_receivable, 0)) >= 2000) AS high_discount_cases,
                COALESCE(SUM(due_amount) FILTER (WHERE due_amount > 0 AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)), 0)::float AS new_dues_today,
                COUNT(*) FILTER (WHERE due_amount > 0 AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)) AS new_due_cases,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (is_appointment IS FALSE OR is_appointment IS NULL)) AS tech_total,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (is_appointment IS FALSE OR is_appointment IS NULL) AND COALESCE(tech_work_status, '') IN ('Done', 'Attended')) AS tech_attended
            FROM day_bk
        ),
        prev_bk AS (
            SELECT COUNT(*) AS prev_bookings
            FROM test_booking
            WHERE (:filter_branch = FALSE OR branch_id = :branch_id)
              AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)
              AND create_at >= :prev_start_utc AND create_at <= :prev_end_utc
        ),
        -- Payments IN (Authoritative physical cash/online collected during lab day)
        day_pay AS (
            SELECT
                pt.*,
                COALESCE(u.name, 'Staff') AS created_by_name,
                COALESCE(b.branch_name, 'Branch #' || pt.branch_id::text) AS branch_name
            FROM payment_transactions pt
            LEFT JOIN "user" u ON u.id = pt.created_by
            LEFT JOIN branch b ON b.id = pt.branch_id
            WHERE (:filter_branch = FALSE OR pt.branch_id = :branch_id)
              AND pt.direction = 'IN'
              AND pt.payment_date >= :start_utc AND pt.payment_date <= :end_utc
        ),
        pay_summary AS (
            SELECT
                COALESCE(SUM(amount), 0)::float AS total_collected,
                COALESCE(SUM(amount) FILTER (WHERE transaction_type::text = 'Initial'), 0)::float AS initial_collected,
                COALESCE(SUM(amount) FILTER (WHERE transaction_type::text = 'DueClearance'), 0)::float AS due_clearances_collected,
                COALESCE(SUM(amount) FILTER (WHERE transaction_type::text = 'TransferOut_Held'), 0)::float AS transfer_held_collected,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) LIKE '%cash%'), 0)::float AS cash_collected,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) NOT LIKE '%cash%'), 0)::float AS online_collected
            FROM day_pay
        ),
        prev_pay AS (
            SELECT
                COALESCE(SUM(amount), 0)::float AS prev_collected,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) LIKE '%cash%'), 0)::float AS prev_cash_collected,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) NOT LIKE '%cash%'), 0)::float AS prev_online_collected
            FROM payment_transactions
            WHERE (:filter_branch = FALSE OR branch_id = :branch_id)
              AND direction = 'IN'
              AND payment_date >= :prev_start_utc AND payment_date <= :prev_end_utc
        ),
        -- Expenses (Authoritative outflows)
        day_exp AS (
            SELECT
                e.id,
                e.branch_id,
                COALESCE(b.branch_name, 'Branch #' || e.branch_id::text) AS branch_name,
                COALESCE(eh.name, 'General') AS head_name,
                COALESCE(e.amount, 0)::float AS amount,
                COALESCE(e.paid_to, '') AS paid_to,
                COALESCE(e.description, '') AS description,
                COALESCE(e.payment_method::text, 'Cash') AS payment_method,
                COALESCE(u.name, 'Staff') AS created_by_name,
                e.receipt_photo_url,
                e.created_at
            FROM expenses e
            LEFT JOIN expense_head eh ON eh.id = e.expense_head_id
            LEFT JOIN branch b ON b.id = e.branch_id
            LEFT JOIN "user" u ON u.id = e.created_by
            WHERE (:filter_branch = FALSE OR e.branch_id = :branch_id)
              AND e.is_deleted IS FALSE
              AND e.created_at >= :start_utc AND e.created_at <= :end_utc
        ),
        exp_summary AS (
            SELECT
                COALESCE(SUM(amount), 0)::float AS total_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_method, 'cash')) LIKE '%cash%'), 0)::float AS cash_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_method, 'cash')) NOT LIKE '%cash%'), 0)::float AS online_expenses,
                COUNT(*) AS expenses_count,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(head_name) LIKE '%refund%'), 0)::float AS refund_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(head_name) LIKE '%share%' OR LOWER(head_name) LIKE '%commission%'), 0)::float AS share_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(head_name) NOT LIKE '%refund%' AND LOWER(head_name) NOT LIKE '%share%' AND LOWER(head_name) NOT LIKE '%commission%'), 0)::float AS operating_expenses
            FROM day_exp
        ),
        prev_exp AS (
            SELECT
                COALESCE(SUM(amount), 0)::float AS prev_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_method::text, 'cash')) LIKE '%cash%'), 0)::float AS prev_cash_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_method::text, 'cash')) NOT LIKE '%cash%'), 0)::float AS prev_online_expenses
            FROM expenses
            WHERE (:filter_branch = FALSE OR branch_id = :branch_id)
              AND is_deleted IS FALSE
              AND created_at >= :prev_start_utc AND created_at <= :prev_end_utc
        ),
        -- Refunds & Deleted Logs
        day_refunds AS (
            SELECT
                rl.id,
                rl.booking_id,
                COALESCE(rl.patient_name, 'Patient') AS patient_name,
                COALESCE(b.branch_name, 'Branch #' || rl.branch_id::text) AS branch_name,
                COALESCE(rl.refund_amount, 0)::float AS amount,
                COALESCE(rl.reason, '') AS reason,
                COALESCE(iu.name, 'Staff') AS initiated_by,
                COALESCE(au.name, 'Admin') AS approved_by,
                rl.created_at AS event_at,
                'Refund' AS kind
            FROM booking_refund_logs rl
            LEFT JOIN branch b ON b.id = rl.branch_id
            LEFT JOIN "user" iu ON iu.id = rl.initiated_by_user_id
            LEFT JOIN "user" au ON au.id = rl.approved_by_user_id
            WHERE (:filter_branch = FALSE OR rl.branch_id = :branch_id)
              AND rl.created_at >= :start_utc AND rl.created_at <= :end_utc
        ),
        day_deleted AS (
            SELECT
                dl.id,
                dl.booking_id,
                COALESCE(dl.patient_name, 'Patient') AS patient_name,
                COALESCE(dl.branch_name, 'Branch #' || dl.branch_id::text) AS branch_name,
                COALESCE(dl.paid_amount, 0)::float AS amount,
                COALESCE(dl.reason, '') AS reason,
                COALESCE(dl.deleted_by_name, 'Admin') AS initiated_by,
                COALESCE(dl.deleted_by_name, 'Admin') AS approved_by,
                dl.deleted_at AS event_at,
                'Deleted' AS kind
            FROM deleted_booking_logs dl
            WHERE (:filter_branch = FALSE OR dl.branch_id = :branch_id)
              AND dl.deleted_at >= :start_utc AND dl.deleted_at <= :end_utc
        ),
        ref_del_summary AS (
            SELECT
                (SELECT COUNT(*) FROM day_refunds) AS refunds_count,
                (SELECT COALESCE(SUM(amount), 0)::float FROM day_refunds) AS refunds_amount,
                (SELECT COUNT(*) FROM day_deleted) AS deleted_count,
                (SELECT COALESCE(SUM(amount), 0)::float FROM day_deleted) AS deleted_amount
        ),
        -- Films Telemetry
        film_day AS (
            SELECT
                COALESCE(SUM(films_used), 0) AS films_used_today,
                COUNT(*) FILTER (WHERE usage_type IN ('Extra', 'Repeat', 'Error')) AS extra_edits_count
            FROM test_film_usage
            WHERE (:filter_branch = FALSE OR branch_id = :branch_id)
              AND used_at >= :start_utc AND used_at <= :end_utc
        ),
        film_inv_day AS (
            SELECT
                COALESCE(SUM(quantity) FILTER (WHERE transaction_type = 'IN' AND transaction_date >= :start_utc AND transaction_date <= :end_utc), 0) AS films_added_today,
                COALESCE(SUM(CASE WHEN transaction_type IN ('IN', 'ADJUST') THEN quantity ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN transaction_type = 'OUT' THEN quantity ELSE 0 END), 0) AS current_balance
            FROM film_inventory_transactions
            WHERE (:filter_branch = FALSE OR branch_id = :branch_id)
        ),
        -- Doctor Reporting for day bookings
        doc_rep_summary AS (
            SELECT
                COUNT(DISTINCT drd.booking_id) AS assigned_count,
                COUNT(DISTINCT drd.booking_id) FILTER (WHERE LOWER(COALESCE(drd.status::text, '')) = 'reported') AS reported_count
            FROM doctor_reporting_details drd
            JOIN day_bk dbk ON dbk.id::text = drd.booking_id
            WHERE drd.is_active IS TRUE OR drd.is_active IS NULL
        ),
        -- Global Pending Approvals (Always global across all branches)
        appr_global AS (
            SELECT
                (SELECT COUNT(*) FROM refund_approval_requests WHERE status = 'Pending') AS pending_refunds,
                (SELECT COUNT(*) FROM inventory_out_requests WHERE status = 'Pending') AS pending_inventory,
                (SELECT COUNT(*) FROM inter_branch_settlements WHERE status = 'Pending') AS pending_settlements
        ),
        -- Hourly Activity (Lab Day: 08:00 -> 03:00+1)
        hourly_bk AS (
            SELECT EXTRACT(HOUR FROM (create_at AT TIME ZONE 'Asia/Karachi'))::int AS hr, COUNT(*) AS cnt
            FROM day_bk
            WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL
            GROUP BY 1
        ),
        hourly_pay AS (
            SELECT EXTRACT(HOUR FROM (payment_date AT TIME ZONE 'Asia/Karachi'))::int AS hr, COALESCE(SUM(amount), 0)::float AS amt
            FROM day_pay
            GROUP BY 1
        ),
        hourly_json AS (
            SELECT COALESCE(json_agg(
                json_build_object(
                    'hour', h.hr,
                    'bookings', COALESCE(hb.cnt, 0),
                    'collected', COALESCE(hp.amt, 0)::float
                ) ORDER BY h.ord
            ), '[]'::json) AS arr
            FROM (VALUES
                (8,1),(9,2),(10,3),(11,4),(12,5),(13,6),(14,7),(15,8),(16,9),(17,10),
                (18,11),(19,12),(20,13),(21,14),(22,15),(23,16),(0,17),(1,18),(2,19),(3,20)
            ) AS h(hr, ord)
            LEFT JOIN hourly_bk hb ON hb.hr = h.hr
            LEFT JOIN hourly_pay hp ON hp.hr = h.hr
        ),
        -- Categories Breakdown (After-Discount Revenue per Test)
        cat_lines AS (
            SELECT
                COALESCE(tr.category, 'Other') AS label,
                tbd.id AS detail_id,
                COALESCE(tbd.amount, 0)::float AS line_amt,
                COALESCE(tbd.discount_amount, 0)::float AS line_disc,
                COALESCE(dbk.net_receivable, 0)::float AS bk_net,
                SUM(COALESCE(tbd.amount, 0)) OVER (PARTITION BY tbd.booking_id)::float AS bk_gross,
                SUM(COALESCE(tbd.discount_amount, 0)) OVER (PARTITION BY tbd.booking_id)::float AS bk_disc_sum
            FROM test_booking_details tbd
            JOIN test_registration tr ON tr.id = tbd.test_id
            JOIN day_bk dbk ON dbk.id = tbd.booking_id
            WHERE dbk.is_transferred_out IS FALSE OR dbk.is_transferred_out IS NULL
        ),
        cat_rows AS (
            SELECT
                label,
                COUNT(detail_id) AS cnt,
                ROUND(COALESCE(SUM(
                    CASE
                        WHEN bk_disc_sum > 0 THEN GREATEST(0, line_amt - line_disc)
                        WHEN bk_gross > 0 THEN bk_net * (line_amt / bk_gross)
                        ELSE bk_net
                    END
                ), 0)::numeric, 2)::float AS rev
            FROM cat_lines
            GROUP BY label
            ORDER BY cnt DESC
        ),
        cat_json AS (
            SELECT COALESCE(json_agg(json_build_object('label', label, 'count', cnt, 'revenue', rev)), '[]'::json) AS arr
            FROM cat_rows
        ),
        -- Top Referring Doctors of the day
        doc_rows AS (
            SELECT
                r.name AS name,
                COUNT(rs.id) AS cases_count,
                COALESCE(SUM(rs.share_amount), 0)::float AS total_share,
                COALESCE(SUM(rs.share_amount) FILTER (WHERE rs.is_paid IS TRUE), 0)::float AS paid_share
            FROM referral_share rs
            JOIN referred r ON r.id = rs.referred_id
            JOIN day_bk dbk ON dbk.id = rs.booking_id
            GROUP BY r.name
            ORDER BY cases_count DESC, total_share DESC
            LIMIT 6
        ),
        doc_json AS (
            SELECT COALESCE(json_agg(json_build_object(
                'name', name,
                'cases_count', cases_count,
                'total_share', total_share,
                'paid_share', paid_share
            )), '[]'::json) AS arr
            FROM doc_rows
        ),
        -- Staff Performance (Bookings + Collections per staff member)
        staff_bk AS (
            SELECT create_by AS uid,
                   MAX(booked_by_name) AS staff_name,
                   MAX(branch_name) AS branch_name,
                   COUNT(*) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL) AS bookings_count,
                   COALESCE(SUM(GREATEST(COALESCE(total_amount, 0) - COALESCE(net_receivable, 0), 0)) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL), 0)::float AS discounts_given
            FROM day_bk
            WHERE create_by IS NOT NULL
            GROUP BY create_by
        ),
        staff_pay AS (
            SELECT created_by AS uid,
                   MAX(created_by_name) AS staff_name,
                   MAX(branch_name) AS branch_name,
                   COALESCE(SUM(amount), 0)::float AS collected_amount,
                   COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) LIKE '%cash%'), 0)::float AS cash_collected,
                   COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) NOT LIKE '%cash%'), 0)::float AS online_collected
            FROM day_pay
            WHERE created_by IS NOT NULL
            GROUP BY created_by
        ),
        staff_perf_rows AS (
            SELECT
                COALESCE(sb.staff_name, sp.staff_name, 'Staff') AS staff_name,
                COALESCE(sb.branch_name, sp.branch_name, '') AS branch_name,
                COALESCE(sb.bookings_count, 0) AS bookings_count,
                COALESCE(sp.collected_amount, 0)::float AS collected_amount,
                COALESCE(sp.cash_collected, 0)::float AS cash_collected,
                COALESCE(sp.online_collected, 0)::float AS online_collected,
                COALESCE(sb.discounts_given, 0)::float AS discounts_given
            FROM staff_bk sb
            FULL OUTER JOIN staff_pay sp ON sp.uid = sb.uid
            ORDER BY collected_amount DESC, bookings_count DESC
            LIMIT 10
        ),
        staff_perf_json AS (
            SELECT COALESCE(json_agg(json_build_object(
                'staff_name', staff_name,
                'branch_name', branch_name,
                'bookings_count', bookings_count,
                'collected_amount', collected_amount,
                'cash_collected', cash_collected,
                'online_collected', online_collected,
                'discounts_given', discounts_given
            )), '[]'::json) AS arr
            FROM staff_perf_rows
        ),
        -- Branch-by-Branch Side-by-Side Comparison (Always computes all active branches)
        br_bk AS (
            SELECT
                branch_id,
                COUNT(*) FILTER (WHERE is_transferred_out IS FALSE OR is_transferred_out IS NULL) AS bookings,
                COUNT(*) FILTER (WHERE is_transferred_in IS TRUE) AS transfers_in,
                COUNT(*) FILTER (WHERE is_transferred_out IS TRUE) AS transfers_out,
                COALESCE(SUM(transferred_cash_held) FILTER (WHERE is_transferred_out IS TRUE), 0)::float AS cash_held_out,
                COALESCE(SUM(due_amount) FILTER (WHERE due_amount > 0 AND (is_transferred_out IS FALSE OR is_transferred_out IS NULL)), 0)::float AS new_dues,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (is_appointment IS FALSE OR is_appointment IS NULL) AND COALESCE(tech_work_status, '') IN ('Done', 'Attended')) AS tech_attended,
                COUNT(*) FILTER (WHERE (is_transferred_out IS FALSE OR is_transferred_out IS NULL) AND (is_appointment IS FALSE OR is_appointment IS NULL) AND COALESCE(tech_work_status, '') NOT IN ('Done', 'Attended')) AS tech_waiting
            FROM test_booking
            WHERE create_at >= :start_utc AND create_at <= :end_utc
            GROUP BY branch_id
        ),
        br_pay AS (
            SELECT
                branch_id,
                COALESCE(SUM(amount), 0)::float AS collected,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) LIKE '%cash%'), 0)::float AS cash_collected,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_type::text, 'cash')) NOT LIKE '%cash%'), 0)::float AS online_collected
            FROM payment_transactions
            WHERE direction = 'IN' AND payment_date >= :start_utc AND payment_date <= :end_utc
            GROUP BY branch_id
        ),
        br_exp AS (
            SELECT
                branch_id,
                COALESCE(SUM(amount), 0)::float AS expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_method::text, 'cash')) LIKE '%cash%'), 0)::float AS cash_expenses,
                COALESCE(SUM(amount) FILTER (WHERE LOWER(COALESCE(payment_method::text, 'cash')) NOT LIKE '%cash%'), 0)::float AS online_expenses
            FROM expenses
            WHERE is_deleted IS FALSE AND created_at >= :start_utc AND created_at <= :end_utc
            GROUP BY branch_id
        ),
        br_ref AS (
            SELECT branch_id, COALESCE(SUM(refund_amount), 0)::float AS refunds
            FROM booking_refund_logs
            WHERE created_at >= :start_utc AND created_at <= :end_utc
            GROUP BY branch_id
        ),
        br_film_day AS (
            SELECT branch_id, COALESCE(SUM(films_used), 0) AS films_used
            FROM test_film_usage
            WHERE used_at >= :start_utc AND used_at <= :end_utc
            GROUP BY branch_id
        ),
        br_film_bal AS (
            SELECT branch_id,
                COALESCE(SUM(CASE WHEN transaction_type IN ('IN', 'ADJUST') THEN quantity ELSE 0 END), 0)
                - COALESCE(SUM(CASE WHEN transaction_type = 'OUT' THEN quantity ELSE 0 END), 0) AS films_balance
            FROM film_inventory_transactions
            GROUP BY branch_id
        ),
        br_shf AS (
            SELECT branch_id, COUNT(*) FILTER (WHERE status = 'Open') AS active_shifts
            FROM shift_sessions
            GROUP BY branch_id
        ),
        branch_breakdown_json AS (
            SELECT COALESCE(json_agg(json_build_object(
                'branch_id', ab.id,
                'branch_name', ab.branch_name,
                'bookings', COALESCE(bb.bookings, 0),
                'collected', COALESCE(bp.collected, 0)::float,
                'cash_collected', COALESCE(bp.cash_collected, 0)::float,
                'online_collected', COALESCE(bp.online_collected, 0)::float,
                'expenses', COALESCE(be.expenses, 0)::float,
                'cash_expenses', COALESCE(be.cash_expenses, 0)::float,
                'online_expenses', COALESCE(be.online_expenses, 0)::float,
                'net_cash', (COALESCE(bp.cash_collected, 0) - COALESCE(be.cash_expenses, 0))::float,
                'net_online', (COALESCE(bp.online_collected, 0) - COALESCE(be.online_expenses, 0))::float,
                'net_total', (COALESCE(bp.collected, 0) - COALESCE(be.expenses, 0))::float,
                'new_dues', COALESCE(bb.new_dues, 0)::float,
                'refunds', COALESCE(brf.refunds, 0)::float,
                'films_used', COALESCE(bfd.films_used, 0),
                'films_balance', COALESCE(bfb.films_balance, 0),
                'active_shifts', COALESCE(bs.active_shifts, 0),
                'tech_attended', COALESCE(bb.tech_attended, 0),
                'tech_waiting', COALESCE(bb.tech_waiting, 0),
                'transfers_in', COALESCE(bb.transfers_in, 0),
                'transfers_out', COALESCE(bb.transfers_out, 0),
                'cash_held_out', COALESCE(bb.cash_held_out, 0)::float
            ) ORDER BY ab.id), '[]'::json) AS arr
            FROM active_branches ab
            LEFT JOIN br_bk bb ON bb.branch_id = ab.id
            LEFT JOIN br_pay bp ON bp.branch_id = ab.id
            LEFT JOIN br_exp be ON be.branch_id = ab.id
            LEFT JOIN br_ref brf ON brf.branch_id = ab.id
            LEFT JOIN br_film_day bfd ON bfd.branch_id = ab.id
            LEFT JOIN br_film_bal bfb ON bfb.branch_id = ab.id
            LEFT JOIN br_shf bs ON bs.branch_id = ab.id
        ),
        -- Shifts for Selected Day
        day_shifts AS (
            SELECT
                s.id AS shift_id,
                s.user_id,
                s.branch_id,
                s.start_time,
                s.end_time,
                s.status::text AS status,
                COALESCE(u.name, 'Staff') AS staff_name,
                COALESCE(u.email, '') AS staff_email,
                COALESCE(b.branch_name, 'Branch #' || s.branch_id::text) AS branch_name
            FROM shift_sessions s
            LEFT JOIN "user" u ON u.id = s.user_id
            LEFT JOIN branch b ON b.id = s.branch_id
            WHERE (:filter_branch = FALSE OR s.branch_id = :branch_id)
              AND (
                  (s.start_time >= :start_utc AND s.start_time <= :end_utc)
                  OR (:is_live = TRUE AND s.status = 'Open')
              )
            ORDER BY (CASE WHEN s.status = 'Open' THEN 0 ELSE 1 END), s.start_time DESC
            LIMIT 100
        ),
        shifts_json AS (
            SELECT COALESCE(json_agg(json_build_object(
                'shift_id', shift_id,
                'user_id', user_id,
                'staff_name', staff_name,
                'staff_email', staff_email,
                'branch_name', branch_name,
                'status', status,
                'start_time_iso', start_time,
                'end_time_iso', end_time
            )), '[]'::json) AS arr
            FROM day_shifts
        ),
        -- Ledgers (capped cleanly at 150 rows per tab)
        bookings_ledger_json AS (
            SELECT COALESCE(json_agg(x), '[]'::json) AS arr FROM (
                SELECT
                    id,
                    CASE WHEN is_transferred_in IS TRUE AND transferred_from_booking_id IS NOT NULL
                         THEN transferred_from_booking_id ELSE id END AS display_id,
                    COALESCE(mr_no, '') AS mr_no,
                    patient_name,
                    branch_name,
                    booked_by_name AS booked_by,
                    tests_summary,
                    tests_count,
                    COALESCE(total_amount, 0)::float AS total_amount,
                    GREATEST(COALESCE(total_amount, 0) - COALESCE(net_receivable, 0), 0)::float AS discount_amount,
                    COALESCE(net_receivable, 0)::float AS net_receivable,
                    COALESCE(paid_amount, 0)::float AS paid_amount,
                    COALESCE(due_amount, 0)::float AS due_amount,
                    COALESCE(payment_type::text, 'Cash') AS payment_type,
                    COALESCE(is_appointment, FALSE) AS is_appointment,
                    COALESCE(is_transferred_in, FALSE) AS is_transferred_in,
                    COALESCE(is_transferred_out, FALSE) AS is_transferred_out,
                    CASE WHEN COALESCE(tech_work_status, '') IN ('Done', 'Attended') THEN 'Attended' ELSE 'Waiting' END AS tech_status,
                    create_at AS create_at_iso
                FROM day_bk
                ORDER BY create_at DESC
                LIMIT 150
            ) x
        ),
        expenses_ledger_json AS (
            SELECT COALESCE(json_agg(x), '[]'::json) AS arr FROM (
                SELECT
                    id,
                    head_name,
                    branch_name,
                    amount,
                    paid_to,
                    description,
                    payment_method,
                    created_by_name AS created_by,
                    (receipt_photo_url IS NOT NULL AND receipt_photo_url <> '') AS has_receipt,
                    receipt_photo_url,
                    created_at AS created_at_iso
                FROM day_exp
                ORDER BY created_at DESC
                LIMIT 150
            ) x
        ),
        refunds_ledger_json AS (
            SELECT COALESCE(json_agg(x), '[]'::json) AS arr FROM (
                SELECT * FROM (
                    SELECT id, booking_id, patient_name, branch_name, amount, reason, initiated_by, approved_by, event_at AS event_at_iso, kind FROM day_refunds
                    UNION ALL
                    SELECT id, booking_id, patient_name, branch_name, amount, reason, initiated_by, approved_by, event_at AS event_at_iso, kind FROM day_deleted
                ) combined
                ORDER BY event_at_iso DESC
                LIMIT 100
            ) x
        ),
        films_ledger_json AS (
            SELECT COALESCE(json_agg(x), '[]'::json) AS arr FROM (
                SELECT
                    tfu.id,
                    tfu.booking_id,
                    COALESCE(tb.patient_name, 'Patient') AS patient_name,
                    COALESCE(b.branch_name, 'Branch #' || tfu.branch_id::text) AS branch_name,
                    COALESCE(tfu.films_required, 0) AS films_required,
                    COALESCE(tfu.films_used, 0) AS films_used,
                    COALESCE(tfu.usage_type::text, 'Normal') AS usage_type,
                    COALESCE(tfu.reason, '') AS reason,
                    COALESCE(u.name, 'Staff') AS used_by,
                    tfu.used_at AS used_at_iso
                FROM test_film_usage tfu
                LEFT JOIN test_booking tb ON tb.id = tfu.booking_id
                LEFT JOIN branch b ON b.id = tfu.branch_id
                LEFT JOIN "user" u ON u.id = tfu.used_by
                WHERE (:filter_branch = FALSE OR tfu.branch_id = :branch_id)
                  AND tfu.used_at >= :start_utc AND tfu.used_at <= :end_utc
                ORDER BY tfu.used_at DESC
                LIMIT 120
            ) x
        ),
        transfers_ledger_json AS (
            SELECT COALESCE(json_agg(x), '[]'::json) AS arr FROM (
                SELECT
                    tl.id,
                    tl.old_booking_id,
                    tl.new_booking_id,
                    tl.from_branch_id,
                    COALESCE(tl.patient_name, 'Patient') AS patient_name,
                    COALESCE(fb.branch_name, 'Branch #' || tl.from_branch_id::text) AS from_branch,
                    COALESCE(tb.branch_name, 'Branch #' || tl.to_branch_id::text) AS to_branch,
                    COALESCE(tl.transferred_cash_held, 0)::float AS cash_held,
                    COALESCE(obk.payment_type::text, nbk.payment_type::text, 'Cash') AS payment_type,
                    COALESCE(tl.reason, '') AS reason,
                    COALESCE(ubk.name, '—') AS booked_by,
                    COALESCE(u.name, 'Staff') AS transferred_by,
                    CASE
                        WHEN udst.name IS NOT NULL THEN udst.name
                        WHEN nbk.id IS NULL THEN 'Recalled / Removed'
                        WHEN nbk.is_queued IS FALSE THEN 'Pending Queue'
                        ELSE 'Queued'
                    END AS received_by,
                    tl.transferred_at AS transferred_at_iso
                FROM booking_transfer_logs tl
                LEFT JOIN branch fb ON fb.id = tl.from_branch_id
                LEFT JOIN branch tb ON tb.id = tl.to_branch_id
                LEFT JOIN "user" u ON u.id = tl.transferred_by_user_id
                LEFT JOIN test_booking obk ON obk.id = tl.old_booking_id
                LEFT JOIN test_booking nbk ON nbk.id = tl.new_booking_id
                LEFT JOIN "user" ubk ON ubk.id = obk.create_by
                LEFT JOIN "user" udst ON udst.id = COALESCE(nbk.queued_by, nbk.tech_done_by)
                WHERE (:filter_branch = FALSE OR tl.from_branch_id = :branch_id OR tl.to_branch_id = :branch_id)
                  AND tl.transferred_at >= :start_utc AND tl.transferred_at <= :end_utc
                ORDER BY tl.transferred_at DESC
                LIMIT 80
            ) x
        )
        SELECT
            brj.arr AS branches_arr,
            bks.total_bookings, bks.normal_bookings, bks.appointments_count,
            bks.transfers_in_count, bks.transfers_out_count,
            bks.gross_billed, bks.total_billed, bks.total_discounts,
            bks.discounted_cases, bks.high_discount_cases,
            bks.new_dues_today, bks.new_due_cases,
            bks.tech_total, bks.tech_attended,
            pbk.prev_bookings,
            pys.total_collected, pys.initial_collected, pys.due_clearances_collected,
            pys.transfer_held_collected, pys.cash_collected, pys.online_collected,
            ppay.prev_collected, ppay.prev_cash_collected, ppay.prev_online_collected,
            exs.total_expenses, exs.cash_expenses, exs.online_expenses,
            exs.expenses_count, exs.refund_expenses, exs.share_expenses, exs.operating_expenses,
            pexp.prev_expenses, pexp.prev_cash_expenses, pexp.prev_online_expenses,
            rds.refunds_count, rds.refunds_amount, rds.deleted_count, rds.deleted_amount,
            fd.films_used_today, fd.extra_edits_count,
            fid.films_added_today, fid.current_balance AS films_balance,
            drs.assigned_count, drs.reported_count,
            ag.pending_refunds, ag.pending_inventory, ag.pending_settlements,
            hj.arr AS hourly_arr,
            cj.arr AS categories_arr,
            dj.arr AS doctors_arr,
            spj.arr AS staff_perf_arr,
            bbj.arr AS branch_breakdown_arr,
            shj.arr AS shifts_arr,
            blj.arr AS bookings_ledger_arr,
            elj.arr AS expenses_ledger_arr,
            rlj.arr AS refunds_ledger_arr,
            flj.arr AS films_ledger_arr,
            tlj.arr AS transfers_ledger_arr
        FROM branches_json brj, bk_summary bks, prev_bk pbk,
             pay_summary pys, prev_pay ppay, exp_summary exs, prev_exp pexp,
             ref_del_summary rds, film_day fd, film_inv_day fid, doc_rep_summary drs,
             appr_global ag, hourly_json hj, cat_json cj, doc_json dj,
             staff_perf_json spj, branch_breakdown_json bbj, shifts_json shj,
             bookings_ledger_json blj, expenses_ledger_json elj,
             refunds_ledger_json rlj, films_ledger_json flj, transfers_ledger_json tlj
    """)

    row = db.session.execute(sql, {
        "filter_branch": filter_branch,
        "branch_id": clean_branch_id,
        "start_utc": start_utc,
        "end_utc": end_utc,
        "prev_start_utc": prev_start_utc,
        "prev_end_utc": prev_end_utc,
        "is_live": is_live,
    }).mappings().first()

    branches = list(row["branches_arr"] or [])
    branch_name_lookup = {int(b["id"]): b["name"] for b in branches}
    selected_branch_name = branch_name_lookup.get(clean_branch_id, "All Branches") if filter_branch else "All Branches"

    total_collected = float(row["total_collected"] or 0)
    cash_collected = float(row["cash_collected"] or 0)
    online_collected = float(row["online_collected"] or 0)
    prev_collected = float(row["prev_collected"] or 0)
    prev_cash_collected = float(row["prev_cash_collected"] or 0)
    prev_online_collected = float(row["prev_online_collected"] or 0)

    total_expenses = float(row["total_expenses"] or 0)
    cash_expenses = float(row["cash_expenses"] or 0)
    online_expenses = float(row["online_expenses"] or 0)
    prev_expenses = float(row["prev_expenses"] or 0)
    prev_cash_expenses = float(row["prev_cash_expenses"] or 0)
    prev_online_expenses = float(row["prev_online_expenses"] or 0)

    # Exact Cash vs Online balancing math:
    #   Net Cash in Drawer = Cash Collected - Cash Expenses
    #   Net Online / Bank  = Online Collected - Online Expenses
    #   Net Combined Total = Total Collected - Total Expenses == Net Cash + Net Online
    net_cash = round(cash_collected - cash_expenses, 2)
    net_online = round(online_collected - online_expenses, 2)
    net_total = round(total_collected - total_expenses, 2)
    prev_net_cash = round(prev_cash_collected - prev_cash_expenses, 2)
    prev_net_online = round(prev_online_collected - prev_online_expenses, 2)
    prev_net_total = round(prev_collected - prev_expenses, 2)

    total_bookings = int(row["total_bookings"] or 0)
    prev_bookings = int(row["prev_bookings"] or 0)
    total_billed = float(row["total_billed"] or 0)
    gross_billed = float(row["gross_billed"] or 0)
    total_discounts = float(row["total_discounts"] or 0)
    new_dues_today = float(row["new_dues_today"] or 0)
    new_due_cases = int(row["new_due_cases"] or 0)
    refunds_count = int(row["refunds_count"] or 0)
    refunds_amount = float(row["refunds_amount"] or 0)
    deleted_count = int(row["deleted_count"] or 0)
    deleted_amount = float(row["deleted_amount"] or 0)
    tech_total = int(row["tech_total"] or 0)
    tech_attended = int(row["tech_attended"] or 0)
    tech_waiting = max(0, tech_total - tech_attended)
    films_balance = int(row["films_balance"] or 0)
    extra_edits_count = int(row["extra_edits_count"] or 0)
    high_discount_cases = int(row["high_discount_cases"] or 0)
    pending_refunds = int(row["pending_refunds"] or 0)
    pending_inventory = int(row["pending_inventory"] or 0)
    pending_settlements = int(row["pending_settlements"] or 0)
    pending_total = pending_refunds + pending_inventory + pending_settlements

    col_delta_pct = None
    if prev_collected > 0:
        col_delta_pct = round(((total_collected - prev_collected) / prev_collected) * 100.0, 1)
    elif total_collected > 0:
        col_delta_pct = 100.0

    avg_ticket = round(total_billed / total_bookings, 2) if total_bookings > 0 else 0.0

    # Format Hourly labels cleanly (08 AM .. 03 AM)
    def _hr_label(h):
        if h == 0:
            return "12 AM"
        if h < 12:
            return f"{h:02d} AM"
        if h == 12:
            return "12 PM"
        return f"{h - 12:02d} PM"

    hourly = [
        {
            "hour": item["hour"],
            "label": _hr_label(int(item["hour"])),
            "bookings": int(item["bookings"] or 0),
            "collected": float(item["collected"] or 0),
        }
        for item in (row["hourly_arr"] or [])
    ]

    # Format Shifts + compute live durations
    shifts_ledger = []
    shifts_active_now = 0
    shifts_closed = 0
    unique_shift_users = set()
    total_shift_seconds = 0
    for s in (row["shifts_arr"] or []):
        st_dt = _parse_iso_dt(s.get("start_time_iso"))
        en_dt = _parse_iso_dt(s.get("end_time_iso"))
        is_open = (s.get("status") == "Open")
        if is_open:
            shifts_active_now += 1
        else:
            shifts_closed += 1
        unique_shift_users.add(s.get("user_id"))
        eff_end = now_utc if (is_open or en_dt is None) else en_dt
        dur_sec = int(max(0, (eff_end - st_dt).total_seconds())) if st_dt else 0
        total_shift_seconds += dur_sec
        shifts_ledger.append({
            "shift_id": s.get("shift_id"),
            "staff_name": s.get("staff_name"),
            "staff_email": s.get("staff_email"),
            "branch_name": s.get("branch_name"),
            "status": s.get("status"),
            "is_active": is_open,
            "signed_in_time": to_local(st_dt, "%I:%M %p") if st_dt else "—",
            "signed_in_date": to_local(st_dt, "%d %b") if st_dt else "",
            "signed_out_time": to_local(en_dt, "%I:%M %p") if (not is_open and en_dt) else None,
            "duration_label": _fmt_duration(dur_sec),
        })

    # Format Ledgers timestamps in branch local time
    bookings_ledger = []
    for b in (row["bookings_ledger_arr"] or []):
        dt = _parse_iso_dt(b.get("create_at_iso"))
        bookings_ledger.append({
            "id": b.get("id"),
            "display_id": b.get("display_id"),
            "mr_no": b.get("mr_no", ""),
            "patient_name": b.get("patient_name", ""),
            "branch_name": b.get("branch_name", ""),
            "booked_by": b.get("booked_by", "Staff"),
            "tests_summary": b.get("tests_summary", ""),
            "tests_count": int(b.get("tests_count") or 0),
            "total_amount": float(b.get("total_amount") or 0),
            "discount_amount": float(b.get("discount_amount") or 0),
            "net_receivable": float(b.get("net_receivable") or 0),
            "paid_amount": float(b.get("paid_amount") or 0),
            "due_amount": float(b.get("due_amount") or 0),
            "payment_type": b.get("payment_type", "Cash"),
            "is_appointment": bool(b.get("is_appointment")),
            "is_transferred_in": bool(b.get("is_transferred_in")),
            "is_transferred_out": bool(b.get("is_transferred_out")),
            "tech_status": b.get("tech_status", "Waiting"),
            "time": to_local(dt, "%I:%M %p") if dt else "—",
        })

    expenses_ledger = []
    for e in (row["expenses_ledger_arr"] or []):
        dt = _parse_iso_dt(e.get("created_at_iso"))
        expenses_ledger.append({
            "id": e.get("id"),
            "head_name": e.get("head_name", "General"),
            "branch_name": e.get("branch_name", ""),
            "amount": float(e.get("amount") or 0),
            "paid_to": e.get("paid_to", ""),
            "description": e.get("description", ""),
            "payment_method": e.get("payment_method", "Cash"),
            "created_by": e.get("created_by", "Staff"),
            "has_receipt": bool(e.get("has_receipt")),
            "receipt_photo_url": e.get("receipt_photo_url") or "",
            "time": to_local(dt, "%I:%M %p") if dt else "—",
        })

    refunds_ledger = []
    for rf in (row["refunds_ledger_arr"] or []):
        dt = _parse_iso_dt(rf.get("event_at_iso"))
        refunds_ledger.append({
            "id": rf.get("id"),
            "booking_id": rf.get("booking_id"),
            "patient_name": rf.get("patient_name", ""),
            "branch_name": rf.get("branch_name", ""),
            "amount": float(rf.get("amount") or 0),
            "reason": rf.get("reason", ""),
            "initiated_by": rf.get("initiated_by", "Staff"),
            "approved_by": rf.get("approved_by", "Admin"),
            "kind": rf.get("kind", "Refund"),
            "time": to_local(dt, "%I:%M %p") if dt else "—",
        })

    films_ledger = []
    for fl in (row["films_ledger_arr"] or []):
        dt = _parse_iso_dt(fl.get("used_at_iso"))
        films_ledger.append({
            "id": fl.get("id"),
            "booking_id": fl.get("booking_id"),
            "patient_name": fl.get("patient_name", ""),
            "branch_name": fl.get("branch_name", ""),
            "films_required": int(fl.get("films_required") or 0),
            "films_used": int(fl.get("films_used") or 0),
            "usage_type": fl.get("usage_type", "Normal"),
            "reason": fl.get("reason", ""),
            "used_by": fl.get("used_by", "Staff"),
            "time": to_local(dt, "%I:%M %p") if dt else "—",
        })

    transfers_ledger = []
    transfers_held_total = 0.0
    transfers_held_cash = 0.0
    transfers_held_online = 0.0
    for tr in (row["transfers_ledger_arr"] or []):
        dt = _parse_iso_dt(tr.get("transferred_at_iso"))
        held_amt = float(tr.get("cash_held") or 0)
        pay_type = str(tr.get("payment_type") or "Cash").strip()
        if (not filter_branch) or int(tr.get("from_branch_id") or 0) == int(branch_id):
            transfers_held_total += held_amt
            if "cash" in pay_type.lower():
                transfers_held_cash += held_amt
            else:
                transfers_held_online += held_amt
        transfers_ledger.append({
            "id": tr.get("id"),
            "old_booking_id": tr.get("old_booking_id"),
            "new_booking_id": tr.get("new_booking_id"),
            "patient_name": tr.get("patient_name", ""),
            "from_branch": tr.get("from_branch", ""),
            "to_branch": tr.get("to_branch", ""),
            "cash_held": held_amt,
            "payment_type": pay_type,
            "reason": tr.get("reason", ""),
            "booked_by": tr.get("booked_by", "—"),
            "transferred_by": tr.get("transferred_by", "Staff"),
            "received_by": tr.get("received_by", "—"),
            "time": to_local(dt, "%I:%M %p") if dt else "—",
        })

    # Smart Executive Alerts (Simple, actionable items for Admin)
    alerts = []
    if pending_total > 0:
        alerts.append({
            "level": "warn",
            "title": f"{pending_total} Pending Global Approval" + ("s" if pending_total != 1 else ""),
            "detail": f"{pending_refunds} refund(s), {pending_inventory} inventory scan(s), {pending_settlements} settlement(s) awaiting review.",
            "link": "/admin/approvals",
            "link_label": "Open Approvals",
        })
    # Enrich Branch Breakdown with live Staff Names + Build Unified Staff Accountability
    branch_breakdown_list = list(row["branch_breakdown_arr"] or [])
    shifts_by_branch = {}
    for s in shifts_ledger:
        b_nm = s.get("branch_name") or ""
        shifts_by_branch.setdefault(b_nm, []).append(s)

    for b in branch_breakdown_list:
        b_shifts = shifts_by_branch.get(b.get("branch_name") or "", [])
        b["staff_on_duty"] = [
            {
                "name": s["staff_name"],
                "since": s["signed_in_time"],
                "duration": s["duration_label"],
            }
            for s in b_shifts if s.get("is_active")
        ]
        b["staff_worked"] = [
            {
                "name": s["staff_name"],
                "is_active": bool(s.get("is_active")),
                "since": s["signed_in_time"],
                "out": s["signed_out_time"],
                "duration": s["duration_label"],
            }
            for s in b_shifts
        ]

    # Merge shifts + bookings performance + expenses into one complete Staff Accountability list
    staff_acc_map = {}

    def _staff_key(name, bname):
        return (str(name or "Staff").strip().lower(), str(bname or "").strip().lower())

    def _get_or_init_staff(name, bname):
        k = _staff_key(name, bname)
        if k not in staff_acc_map:
            staff_acc_map[k] = {
                "staff_name": name or "Staff",
                "branch_name": bname or "—",
                "is_active": False,
                "has_shift": False,
                "signed_in_time": None,
                "signed_out_time": None,
                "duration_label": "—",
                "bookings_count": 0,
                "collected_amount": 0.0,
                "cash_collected": 0.0,
                "online_collected": 0.0,
                "discounts_given": 0.0,
                "expenses_count": 0,
                "expenses_amount": 0.0,
                "cash_expenses": 0.0,
                "online_expenses": 0.0,
            }
        return staff_acc_map[k]

    for s in shifts_ledger:
        rec = _get_or_init_staff(s.get("staff_name"), s.get("branch_name"))
        rec["has_shift"] = True
        if s.get("is_active"):
            rec["is_active"] = True
            rec["signed_in_time"] = s.get("signed_in_time")
            rec["signed_out_time"] = None
            rec["duration_label"] = s.get("duration_label")
        elif not rec["is_active"] and not rec["signed_in_time"]:
            rec["signed_in_time"] = s.get("signed_in_time")
            rec["signed_out_time"] = s.get("signed_out_time")
            rec["duration_label"] = s.get("duration_label")

    for sp in (row["staff_perf_arr"] or []):
        rec = _get_or_init_staff(sp.get("staff_name"), sp.get("branch_name"))
        rec["bookings_count"] += int(sp.get("bookings_count") or 0)
        rec["collected_amount"] += float(sp.get("collected_amount") or 0)
        rec["cash_collected"] += float(sp.get("cash_collected") or 0)
        rec["online_collected"] += float(sp.get("online_collected") or 0)
        rec["discounts_given"] += float(sp.get("discounts_given") or 0)

    for ex in expenses_ledger:
        rec = _get_or_init_staff(ex.get("created_by"), ex.get("branch_name"))
        rec["expenses_count"] += 1
        ex_amt = float(ex.get("amount") or 0)
        rec["expenses_amount"] += ex_amt
        if "cash" in str(ex.get("payment_method") or "Cash").lower():
            rec["cash_expenses"] += ex_amt
        else:
            rec["online_expenses"] += ex_amt

    staff_accountability = sorted(
        staff_acc_map.values(),
        key=lambda x: (not x["is_active"], -x["collected_amount"], -x["bookings_count"], -x["expenses_amount"], x["staff_name"]),
    )

    # Per-branch low film alerts (<= 5 sheets — matching global printer threshold)
    if not filter_branch:
        low_film_branches = [b for b in branch_breakdown_list if int(b.get("films_balance") or 0) <= 5 and (int(b.get("films_balance") or 0) != 0 or int(b.get("films_used") or 0) > 0)]
        if low_film_branches:
            any_empty = any(int(b["films_balance"]) <= 0 for b in low_film_branches)
            summary_parts = [f"{b['branch_name'].replace(' Branch', '')}: {b['films_balance']}" for b in low_film_branches]
            alerts.append({
                "level": "danger" if any_empty else "warn",
                "title": "Printer Out of Films" if any_empty else "Low Printer Films (≤ 5)",
                "detail": " · ".join(summary_parts),
                "link": "/booking/view/films-inventory-audit",
                "link_label": "Film Audit",
            })
    elif films_balance <= 5:
        alerts.append({
            "level": "danger" if films_balance <= 0 else "warn",
            "title": f"{'Printer Out of Films' if films_balance <= 0 else 'Low Printer Films'} ({films_balance} left)",
            "detail": f"Refill film packet for {selected_branch_name}.",
            "link": "/booking/view/films-inventory-audit",
            "link_label": "Film Audit",
        })
    if refunds_count > 0:
        alerts.append({
            "level": "danger",
            "title": f"{refunds_count} Refund" + ("s" if refunds_count != 1 else "") + f" Processed (Rs. {refunds_amount:,.0f})",
            "detail": "Inspect details in the Refunds & Deleted ledger below.",
            "link": "#spotLedgerSection",
            "link_label": "View Refunds",
        })
    if deleted_count > 0:
        alerts.append({
            "level": "danger",
            "title": f"{deleted_count} Permanently Deleted Booking" + ("s" if deleted_count != 1 else ""),
            "detail": f"Rs. {deleted_amount:,.0f} removed quietly from daily records.",
            "link": "#spotLedgerSection",
            "link_label": "View Deleted",
        })
    if extra_edits_count > 0:
        alerts.append({
            "level": "warn",
            "title": f"{extra_edits_count} Extra / Repeat / Error Film Edit" + ("s" if extra_edits_count != 1 else ""),
            "detail": "Non-standard film consumption recorded on this day.",
            "link": "#spotLedgerSection",
            "link_label": "View Films",
        })
    if high_discount_cases > 0:
        alerts.append({
            "level": "info",
            "title": f"{high_discount_cases} High-Discount Case" + ("s" if high_discount_cases != 1 else "") + " (>= Rs. 2,000)",
            "detail": f"Total discounts granted today: Rs. {total_discounts:,.0f} across {int(row['discounted_cases'] or 0)} cases.",
            "link": "#spotLedgerSection",
            "link_label": "View Bookings",
        })
    if new_due_cases > 0:
        alerts.append({
            "level": "info",
            "title": f"Rs. {new_dues_today:,.0f} New Unpaid Dues ({new_due_cases} case" + ("s" if new_due_cases != 1 else "") + ")",
            "detail": "Remaining patient balances created on this day.",
            "link": "/booking/view_dues",
            "link_label": "Dues Ledger",
        })

    # Plain-English Executive Day Story
    scope_phrase = selected_branch_name if filter_branch else f"all {len(branches)} branches"
    time_prefix = "Live right now" if is_live else f"On {target_date.strftime('%d %b %Y')}"
    if total_bookings == 0 and total_collected == 0 and total_expenses == 0:
        story_line = f"{time_prefix} across {scope_phrase}: No bookings, cash collections, or expenses have been recorded for this lab day yet."
    else:
        delta_txt = ""
        if col_delta_pct is not None:
            sign = "+" if col_delta_pct > 0 else ""
            delta_txt = f" ({sign}{col_delta_pct:.1f}% vs previous day)"
        story_line = (
            f"{time_prefix} across {scope_phrase}: {total_bookings} booking"
            f"{'s' if total_bookings != 1 else ''} generated Rs. {total_collected:,.0f} in collections "
            f"(Cash Rs. {cash_collected:,.0f}, Online Rs. {online_collected:,.0f}){delta_txt}, "
            f"with Rs. {total_expenses:,.0f} in expenses (Cash Rs. {cash_expenses:,.0f}, Online Rs. {online_expenses:,.0f}) — "
            f"Net Cash in Drawer: Rs. {net_cash:,.0f} | Net Online: Rs. {net_online:,.0f} | Combined Net: Rs. {net_total:,.0f}."
        )

    activity_feed = []
    try:
        activity_feed = _fetch_day_activity_events(start_utc, end_utc, filter_branch, clean_branch_id)
    except Exception as _act_err:
        print("Spotlight activity_feed skipped:", _act_err)

    return {
        "meta": {
            "selected_date": target_date.strftime("%Y-%m-%d"),
            "selected_date_label": target_date.strftime("%d %b %Y"),
            "weekday": target_date.strftime("%A"),
            "today_date": lab_today.strftime("%Y-%m-%d"),
            "is_live": is_live,
            "synced_at": to_local(now_utc, "%I:%M:%S %p"),
            "lab_window": "08:00 AM – 04:00 AM+1",
            "selected_branch_id": clean_branch_id if filter_branch else "all",
            "selected_branch_name": selected_branch_name,
            "branches": branches,
            "story_line": story_line,
        },
        "financial": {
            "total_collected": total_collected,
            "prev_day_collected": prev_collected,
            "collection_delta_pct": col_delta_pct,
            "initial_collected": float(row["initial_collected"] or 0),
            "due_clearances_collected": float(row["due_clearances_collected"] or 0),
            "transfer_held_collected": float(row["transfer_held_collected"] or 0),
            "cash_collected": cash_collected,
            "online_collected": online_collected,
            "gross_billed": gross_billed,
            "total_billed": total_billed,
            "total_discounts": total_discounts,
            "discounted_cases": int(row["discounted_cases"] or 0),
            "avg_ticket": avg_ticket,
            "new_dues_today": new_dues_today,
            "new_due_cases": new_due_cases,
            "total_expenses": total_expenses,
            "cash_expenses": cash_expenses,
            "online_expenses": online_expenses,
            "operating_expenses": float(row["operating_expenses"] or 0),
            "share_expenses": float(row["share_expenses"] or 0),
            "refund_expenses": float(row["refund_expenses"] or 0),
            "expenses_count": int(row["expenses_count"] or 0),
            "refunds_count": refunds_count,
            "refunds_amount": refunds_amount,
            "deleted_count": deleted_count,
            "deleted_amount": deleted_amount,
            "net_cash": net_cash,
            "net_online": net_online,
            "net_total": net_total,
            "prev_day_net_cash": prev_net_cash,
            "prev_day_net_online": prev_net_online,
            "prev_day_net_total": prev_net_total,
        },
        "operations": {
            "total_bookings": total_bookings,
            "prev_day_bookings": prev_bookings,
            "bookings_delta": total_bookings - prev_bookings,
            "normal_bookings": int(row["normal_bookings"] or 0),
            "appointments_count": int(row["appointments_count"] or 0),
            "transfers_in_count": int(row["transfers_in_count"] or 0),
            "transfers_out_count": int(row["transfers_out_count"] or 0),
            "transfers_held_total": round(transfers_held_total, 2),
            "transfers_held_cash": round(transfers_held_cash, 2),
            "transfers_held_online": round(transfers_held_online, 2),
            "hourly": hourly,
            "categories": list(row["categories_arr"] or []),
            "tech_queue": {
                "attended": tech_attended,
                "waiting": tech_waiting,
                "total": tech_total,
                "pct": round((tech_attended / tech_total) * 100) if tech_total > 0 else 0,
            },
            "doctor_reporting": {
                "assigned": int(row["assigned_count"] or 0),
                "reported": int(row["reported_count"] or 0),
                "pending": max(0, int(row["assigned_count"] or 0) - int(row["reported_count"] or 0)),
            },
            "films": {
                "used_today": int(row["films_used_today"] or 0),
                "added_today": int(row["films_added_today"] or 0),
                "extra_edits": extra_edits_count,
                "current_balance": films_balance,
            },
        },
        "people": {
            "staff_performance": staff_accountability,
            "top_doctors": list(row["doctors_arr"] or []),
            "shifts_summary": {
                "active_now": shifts_active_now,
                "signed_out": shifts_closed,
                "unique_staff": len(unique_shift_users),
                "total_hours_label": _fmt_duration(total_shift_seconds),
            },
        },
        "branch_breakdown": branch_breakdown_list,
        "alerts": alerts,
        "ledgers": {
            "bookings": bookings_ledger,
            "expenses": expenses_ledger,
            "refunds": refunds_ledger,
            "shifts": shifts_ledger,
            "films": films_ledger,
            "transfers": transfers_ledger,
        },
        "activity_feed": activity_feed,
    }
