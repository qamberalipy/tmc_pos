$(document).ready(function () {
    const escH = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    // 1. Initial Dates (Last 30 Lab Days)
    const today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
    const thirtyDaysAgo = new Date(today);
    thirtyDaysAgo.setDate(today.getDate() - 30);

    const formatDate = d => {
        let year = d.getFullYear();
        let month = String(d.getMonth() + 1).padStart(2, '0');
        let day = String(d.getDate()).padStart(2, '0');
        return `${year}-${month}-${day}`;
    };

    if (!$("#from_date").val()) $("#from_date").val(formatDate(thirtyDaysAgo));
    if (!$("#to_date").val()) $("#to_date").val(formatDate(today));

    let dtable = null;
    let historyTable = null;

    // Deep-link highlight state (?tab=Transferred&highlight=<booking_id>)
    const _initUrlParams = new URLSearchParams(window.location.search);
    let pendingHighlightBookingId = _initUrlParams.get("highlight") ? String(_initUrlParams.get("highlight")) : null;
    const _initTabParam = _initUrlParams.get("tab");
    if (_initTabParam) {
        const $matchTab = $(`.type-tab[data-type="${_initTabParam}"]`);
        if ($matchTab.length) {
            $(".type-tab").removeClass("active");
            $matchTab.addClass("active");
            $("#filter_type").val(_initTabParam);
        }
    }

    // Track tab counts locally from fetched datasets
    let tabCounts = { all: 0, appt: 0, trans: 0, transOut: 0, history: 0 };

    function updateTabBadges() {
        $("#count_all").text(tabCounts.all);
        $("#count_appt").text(tabCounts.appt);
        $("#count_trans").text(tabCounts.trans);
        $("#count_trans_out").text(tabCounts.transOut);
        $("#count_history").text(tabCounts.history);
    }

    function formatDiscount(discountType, discountValue, totalAmount, netReceivable) {
        const discVal = Number(discountValue) || 0;
        if (!discountType || discountType === 'None' || discVal <= 0) {
            return "-";
        }
        if (discountType === 'Percentage') {
            const total = Number(totalAmount) || 0;
            const net = Number(netReceivable) || 0;
            let computedRs = 0;
            if (total > 0 && net > 0 && total >= net) {
                computedRs = total - net;
            } else if (total > 0) {
                computedRs = (total * discVal) / 100;
            }
            return `${discVal}% (Rs. ${computedRs.toFixed(2)})`;
        }
        return `Rs. ${discVal.toFixed(2)}`;
    }

    function initTooltips() {
        if (typeof bootstrap !== 'undefined' && bootstrap.Tooltip) {
            var tooltipTriggerList = [].slice.call(document.querySelectorAll('[data-bs-toggle="tooltip"]'));
            tooltipTriggerList.map(function (el) {
                return new bootstrap.Tooltip(el);
            });
        }
    }

    function getFilterParams() {
        let params = {
            type: $("#filter_type").val() || 'All',
            from_date: $("#from_date").val() || '',
            to_date: $("#to_date").val() || '',
            search: ($("#search_input").val() || '').trim()
        };
        let branchVal = $("#filter_branch").val();
        if (branchVal && branchVal !== 'All') {
            params.branch_id = branchVal;
        }
        return params;
    }

    // 2. Fetch and render data client-side in place (no navigation)
    function loadTransferHistoryData(params) {
        $("#records_table_wrap").hide();
        $("#transfer_history_table_wrap").show();
        $("#tableCardHeading").html('<i class="bi bi-clock-history me-1"></i> Transfer History');

        const histParams = {
            from_date: params.from_date || '',
            to_date: params.to_date || '',
            search: params.search || ''
        };
        if (params.branch_id) histParams.branch_id = params.branch_id;

        axios.get(`${baseUrl}/booking/transfers/data`, { params: histParams })
        .then(res => {
            const data = res.data || [];
            tabCounts.history = data.length;
            updateTabBadges();

            if ($.fn.DataTable.isDataTable('#transfer_history_table')) {
                $('#transfer_history_table').DataTable().destroy();
                historyTable = null;
            }

            const tbody = $("#transfer_history_body");
            tbody.empty();

            if (data.length === 0) {
                tbody.html(`
                    <tr>
                        <td colspan="8" class="text-center py-5 border-0">
                            <div class="d-flex flex-column align-items-center justify-content-center py-3">
                                <div class="empty-state-icon-circle mb-3">
                                    <i class="bi bi-clock-history text-secondary" style="font-size: 2rem; opacity: 0.6;"></i>
                                </div>
                                <h6 class="fw-bold text-dark mb-1">No transfer history found</h6>
                                <p class="text-muted small mb-0">No transfers recorded for the selected filters.</p>
                            </div>
                        </td>
                    </tr>
                `);
                $("#tableRecordCount").text("0 records found");
                return;
            }

            $("#tableRecordCount").text(`${data.length} transfer(s) found`);

            const escH = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
            data.forEach(function (r) {
                const dispId = r.display_booking_id || r.old_booking_id || r.new_booking_id;
                const targetId = r.booking_id || r.new_booking_id || r.old_booking_id;
                const viewBtn = targetId
                    ? `<button type="button" class="btn btn-sm btn-outline-primary py-0 px-2 btn-view-full-details" data-id="${targetId}" title="View Full Booking Details">
                           <i class="bi bi-eye me-1"></i>View
                       </button>`
                    : `<span class="text-muted small">—</span>`;
                const cleanReason = String(r.reason || '').replace(/\s*\(Due carried forward:[^)]*\)/gi, '').trim();
                const datePart = r.transferred_date || ((r.transferred_at || '').split(' ')[0]) || '—';
                const timePart = r.transferred_time || ((r.transferred_at || '').split(' ').slice(1).join(' ')) || '';

                tbody.append(`
                    <tr>
                        <td>
                            <div class="fw-bold text-dark">#${dispId || '—'}</div>
                            <div class="text-muted font-monospace" style="font-size:0.68rem;">Log #${r.log_id}</div>
                        </td>
                        <td><span class="badge bg-light text-dark border font-monospace px-2 py-1">${escH(r.mr_no || '—')}</span></td>
                        <td><div class="fw-bold text-dark">${escH(r.patient_name || '—')}</div></td>
                        <td>
                            <div class="d-flex align-items-center gap-1 flex-wrap">
                                <span class="badge badge-origin px-2 py-1">${escH(r.from_branch_name)}</span>
                                <i class="bi bi-arrow-right direction-arrow"></i>
                                <span class="badge badge-target px-2 py-1">${escH(r.to_branch_name)}</span>
                            </div>
                        </td>
                        <td class="text-end fw-bold text-success font-monospace text-nowrap">Rs. ${parseFloat(r.cash_held || 0).toFixed(2)}</td>
                        <td style="max-width: 190px;"><span class="small text-muted" title="${escH(cleanReason)}">${escH(cleanReason ? (cleanReason.length > 50 ? cleanReason.substring(0, 50) + '…' : cleanReason) : '—')}</span></td>
                        <td data-order="${escH(r.transferred_at || '')}">
                            <div class="small fw-semibold text-dark text-nowrap"><i class="bi bi-person me-1 text-muted"></i>${escH(r.transferred_by || '—')}</div>
                            <div class="text-muted font-monospace text-nowrap" style="font-size:0.75rem;">${escH(datePart)}</div>
                            ${timePart ? `<div class="text-muted font-monospace text-nowrap" style="font-size:0.72rem;"><i class="bi bi-clock me-1"></i>${escH(timePart)}</div>` : ''}
                        </td>
                        <td class="text-center">${viewBtn}</td>
                    </tr>
                `);
            });

            historyTable = $("#transfer_history_table").DataTable({
                destroy: true,
                responsive: true,
                pageLength: 20,
                ordering: true,
                order: [[6, 'desc']],
                lengthChange: false,
                language: { emptyTable: "No transfers found for the selected period." }
            });
        })
        .catch(err => {
            console.error("Error loading transfer history:", err);
            if (typeof showToastMessage === 'function') showToastMessage("error", "Failed to load transfer history.");
        })
        .finally(() => {
            if (typeof myhideLoader === 'function') myhideLoader();
        });
    }

    function loadData() {
        if (typeof myshowLoader === 'function') myshowLoader();
        let params = getFilterParams();
        let activeFilterType = ($("#filter_type").val() || 'All').trim().toLowerCase();

        if (activeFilterType === 'transferhistory') {
            loadTransferHistoryData(params);
            return;
        }

        $("#transfer_history_table_wrap").hide();
        $("#records_table_wrap").show();
        $("#tableCardHeading").html('<i class="bi bi-list-ul me-1"></i> Records List');

        axios.get(`${baseUrl}/booking/appointments-transfers/data`, { params: params })
        .then(res => {
            let data = res.data || [];

            // CRITICAL: Destroy DataTable if already initialized before modifying DOM
            if ($.fn.DataTable.isDataTable('#appointments_transfers_table')) {
                $('#appointments_transfers_table').DataTable().destroy();
                dtable = null;
            }

            const tbody = $("#appointments_transfers_body");
            tbody.empty();

            // Update live tab counts from fetched dataset
            if (activeFilterType === 'all') {
                tabCounts.all = data.length;
                tabCounts.appt = data.filter(r => r.is_appointment).length;
                tabCounts.trans = data.filter(r => r.is_transferred_in).length;
                tabCounts.transOut = data.filter(r => r.is_transferred_out).length;
                // Refresh Transfer History tab count quietly in parallel
                const histParams = { from_date: params.from_date || '', to_date: params.to_date || '', search: params.search || '' };
                if (params.branch_id) histParams.branch_id = params.branch_id;
                axios.get(`${baseUrl}/booking/transfers/data`, { params: histParams })
                    .then(hRes => {
                        tabCounts.history = (hRes.data || []).length;
                        updateTabBadges();
                    })
                    .catch(() => {});
            } else if (activeFilterType === 'appointment') {
                tabCounts.appt = data.length;
            } else if (activeFilterType === 'transferred') {
                tabCounts.trans = data.length;
            } else if (activeFilterType === 'transferredout') {
                tabCounts.transOut = data.length;
            }
            updateTabBadges();

            if (data.length === 0) {
                tbody.html(`
                    <tr>
                        <td colspan="12" class="text-center py-5 border-0">
                            <div class="d-flex flex-column align-items-center justify-content-center py-3">
                                <div class="empty-state-icon-circle mb-3">
                                    <i class="bi bi-calendar-x text-secondary" style="font-size: 2rem; opacity: 0.6;"></i>
                                </div>
                                <h6 class="fw-bold text-dark mb-1">No appointments or transfers found</h6>
                                <p class="text-muted small mb-3 text-center" style="max-width: 380px;">
                                    No records match your active filter criteria. Try adjusting the date range, branch selection, or search query.
                                </p>
                                <button type="button" class="btn btn-sm btn-outline-secondary px-3" id="emptyResetBtn">
                                    <i class="bi bi-arrow-counterclockwise me-1"></i> Reset Filters
                                </button>
                            </div>
                        </td>
                    </tr>
                `);
                $("#tableRecordCount").text("0 records found");
                return;
            }

            $("#tableRecordCount").text(`${data.length} record(s) found`);

            data.forEach(function (r) {
                let dispBid = r.display_booking_id || r.booking_id;
                // Type badge: softer pill shape, subordinate origin/destination branch text
                let typeBadge = '';
                if (r.is_transferred_out || r.type === 'Transferred Out') {
                    let toNote = (r.transfer_log && r.transfer_log.to_branch_name)
                        ? `<div class="origin-branch-text"><i class="bi bi-geo-alt opacity-75"></i> To: ${r.transfer_log.to_branch_name}</div>`
                        : '';
                    typeBadge = `<span class="badge badge-pill-soft badge-trans-out-soft"><i class="bi bi-box-arrow-up-right"></i> Transferred Out</span>${toNote}`;
                } else if (r.type === 'both') {
                    let qPill = (r.is_queued === false)
                        ? `<span class="badge bg-warning text-dark border border-warning mt-1" style="font-size:0.66rem;"><i class="bi bi-hourglass-split me-1"></i>Pending Queue</span>`
                        : `<span class="badge bg-success-subtle text-success border border-success-subtle mt-1" style="font-size:0.66rem;"><i class="bi bi-check2-circle me-1"></i>In Queue</span>`;
                    typeBadge = `<div class="d-flex flex-column align-items-center gap-1">` +
                                `<span class="badge badge-pill-soft badge-appt-soft"><i class="bi bi-calendar-event"></i> Appointment</span>` +
                                `<span class="badge badge-pill-soft badge-trans-soft"><i class="bi bi-box-arrow-in-right"></i> Transferred In</span>` +
                                qPill +
                                `</div>`;
                } else if (r.type === 'Appointment') {
                    typeBadge = `<span class="badge badge-pill-soft badge-appt-soft"><i class="bi bi-calendar-event"></i> Appointment</span>`;
                } else if (r.type === 'Transferred In') {
                    let fromNote = (r.transfer_log && r.transfer_log.from_branch_name)
                        ? `<div class="origin-branch-text"><i class="bi bi-geo-alt opacity-75"></i> From: ${r.transfer_log.from_branch_name}</div>`
                        : '';
                    let qPill = (r.is_queued === false)
                        ? `<div class="mt-1"><span class="badge bg-warning text-dark border border-warning" style="font-size:0.66rem;"><i class="bi bi-hourglass-split me-1"></i>Pending Queue</span></div>`
                        : `<div class="mt-1"><span class="badge bg-success-subtle text-success border border-success-subtle" style="font-size:0.66rem;"><i class="bi bi-check2-circle me-1"></i>In Queue</span></div>`;
                    typeBadge = `<span class="badge badge-pill-soft badge-trans-soft"><i class="bi bi-box-arrow-in-right"></i> Transferred In</span>${fromNote}${qPill}`;
                } else {
                    typeBadge = `<span class="badge badge-pill-soft bg-light text-secondary border">${r.type || 'Normal'}</span>`;
                }

                // Branch column: for Transferred Out show destination labeled with "To:"
                let branchCellHtml = '';
                if (r.is_transferred_out || r.type === 'Transferred Out') {
                    branchCellHtml = `<span class="badge bg-warning-subtle text-warning-emphasis border border-warning-subtle px-2 py-1"><i class="bi bi-arrow-right-short me-1"></i>To: ${r.branch_name || 'N/A'}</span>`;
                } else {
                    branchCellHtml = `<span class="badge bg-secondary-subtle text-secondary-emphasis border px-2 py-1">${r.branch_name || 'N/A'}</span>`;
                }

                // Amount breakdown: compact 3-line stack with muted labels vs bold colored values
                let totalAmount = parseFloat(r.total_amount || 0).toFixed(2);
                let paidAmount = parseFloat(r.paid_amount || 0).toFixed(2);
                let dueVal = parseFloat(r.due_amount || 0);
                let dueAmount = dueVal.toFixed(2);
                let dueValClass = dueVal > 0 ? 'text-danger' : 'text-muted';

                let amountHtml = '';
                if (r.is_refunded && r.refund_info) {
                    let refAmt = parseFloat(r.refund_info.refund_amount || r.total_amount || 0).toFixed(2);
                    amountHtml = `
                        <div class="amount-stack">
                            <div class="d-flex justify-content-between align-items-center gap-2">
                                <span class="amount-stack-label">Total:</span>
                                <span class="amount-stack-val text-muted text-decoration-line-through">Rs. ${totalAmount}</span>
                            </div>
                            <div class="d-flex justify-content-between align-items-center gap-2">
                                <span class="amount-stack-label text-danger fw-semibold">Refunded:</span>
                                <span class="amount-stack-val text-danger fw-bold">-Rs. ${refAmt}</span>
                            </div>
                        </div>`;
                } else {
                    amountHtml = `
                        <div class="amount-stack">
                            <div class="d-flex justify-content-between align-items-center gap-2">
                                <span class="amount-stack-label">Total:</span>
                                <span class="amount-stack-val text-dark">Rs. ${totalAmount}</span>
                            </div>
                            <div class="d-flex justify-content-between align-items-center gap-2">
                                <span class="amount-stack-label">Paid:</span>
                                <span class="amount-stack-val text-success">Rs. ${paidAmount}</span>
                            </div>
                            <div class="d-flex justify-content-between align-items-center gap-2">
                                <span class="amount-stack-label">Due:</span>
                                <span class="amount-stack-val ${dueValClass}">Rs. ${dueAmount}</span>
                            </div>
                        </div>`;
                }

                let discFormatted = formatDiscount(r.discount_type, r.discount_value, r.total_amount, r.net_receivable);

                // Status badge: include Refunded / Pending Approval / Deleted attribution
                let statusBadge = '';
                if (r.is_refunded || r.status === 'Refunded') {
                    const ri = r.refund_info || {};
                    const byLine = ri.refunded_by ? `<div class="text-muted mt-1" style="font-size:0.68rem; line-height:1.25;"><i class="bi bi-person me-1"></i>By: <strong>${escH(ri.refunded_by)}</strong></div>` : '';
                    const atLine = ri.refunded_at ? `<div class="text-muted font-monospace" style="font-size:0.66rem; line-height:1.25;"><i class="bi bi-clock me-1"></i>${escH(ri.refunded_at)}</div>` : '';
                    let reviewLine = '';
                    const revSt = ri.review_status || (ri.approved_by === 'Pending Admin Review' ? 'Pending' : (String(ri.approved_by || '').includes('Flagged') ? 'Flagged' : 'Approved'));
                    const revBy = ri.reviewer_name || ri.approved_by || '';
                    if (revSt === 'Flagged') {
                        reviewLine = `<div class="text-danger" style="font-size:0.67rem; line-height:1.25;"><i class="bi bi-flag-fill me-1"></i>Review: <strong>Flagged</strong>${revBy ? ' (' + escH(revBy) + ')' : ''}</div>`;
                    } else if (revSt === 'Pending') {
                        reviewLine = `<div class="text-warning-emphasis" style="font-size:0.67rem; line-height:1.25;"><i class="bi bi-hourglass-split me-1"></i>Review: <strong>Pending</strong></div>`;
                    } else {
                        reviewLine = `<div class="text-success" style="font-size:0.67rem; line-height:1.25;"><i class="bi bi-shield-check me-1"></i>Review: <strong>Approved</strong>${revBy ? ' (' + escH(revBy) + ')' : ''}</div>`;
                    }
                    statusBadge = `<span class="badge badge-pill-soft bg-danger text-white border border-danger"><i class="bi bi-arrow-counterclockwise" style="font-size: 0.65rem;"></i> Refunded</span>${byLine}${atLine}${reviewLine}`;
                } else if (r.is_deleted || r.status === 'Deleted') {
                    const di = r.deleted_info || {};
                    const dMeta = di.deleted_by ? `<div class="text-muted mt-1" style="font-size:0.67rem; line-height:1.25;">By: ${escH(di.deleted_by)}<br>${escH(di.deleted_at || '')}</div>` : '';
                    statusBadge = `<span class="badge badge-pill-soft bg-dark text-white"><i class="bi bi-trash3-fill" style="font-size: 0.65rem;"></i> Deleted</span>${dMeta}`;
                } else {
                    if (r.status === 'Paid') {
                        statusBadge = `<button type="button" class="badge badge-pill-soft status-pill-paid border-0 btn-financial-status" data-id="${r.booking_id}" data-display-id="${dispBid}" style="cursor:pointer;" title="Click to view financial status"><i class="bi bi-check-circle-fill" style="font-size: 0.65rem;"></i> Paid</button>`;
                    } else if (r.status === 'Partial') {
                        statusBadge = `<button type="button" class="badge badge-pill-soft status-pill-partial border-0 btn-financial-status" data-id="${r.booking_id}" data-display-id="${dispBid}" style="cursor:pointer;" title="Click to view financial status"><i class="bi bi-pie-chart-fill" style="font-size: 0.65rem;"></i> Partial</button>`;
                    } else {
                        statusBadge = `<button type="button" class="badge badge-pill-soft status-pill-unpaid border-0 btn-financial-status" data-id="${r.booking_id}" data-display-id="${dispBid}" style="cursor:pointer;" title="Click to view financial status"><i class="bi bi-exclamation-circle-fill" style="font-size: 0.65rem;"></i> Unpaid</button>`;
                    }
                    if (r.refund_info && r.refund_info.status === 'PendingApproval') {
                        const pi = r.refund_info;
                        statusBadge += `
                            <div class="mt-1">
                                <span class="badge bg-warning text-dark border border-warning" style="font-size:0.66rem;">
                                    <i class="bi bi-hourglass-split me-1"></i>Refund Approval Pending
                                </span>
                                <div class="text-muted mt-1" style="font-size:0.66rem; line-height:1.25;">
                                    Req by: <strong>${escH(pi.requested_by || 'Staff')}</strong><br>
                                    <span class="font-monospace">${escH(pi.requested_at || '')}</span>
                                </div>
                            </div>`;
                    }
                }

                // Action buttons: Add to Queue (for pending Transferred In) + View + Convert (for normal Appointments)
                let queueBtnHtml = '';
                if (r.is_transferred_in && r.is_queued === false) {
                    const safePt = String(r.patient_name || 'Patient').replace(/"/g, '&quot;');
                    queueBtnHtml = `
                        <button type="button" class="btn btn-sm btn-success fw-semibold btn-add-to-queue"
                                data-id="${r.booking_id}"
                                data-display-id="${dispBid}"
                                data-patient="${safePt}"
                                data-films="${r.films_to_deduct || 0}"
                                data-transfer-log-id="${(r.transfer_log && r.transfer_log.log_id) || ''}"
                                title="Add patient to View Bookings & Technician Drive (deducts films)">
                            <i class="bi bi-plus-circle-fill me-1"></i>Add to Queue
                        </button>`;
                }

                let convertBtnHtml = '';
                if (r.is_appointment && !r.is_transferred_in && !r.is_transferred_out) {
                    convertBtnHtml = `
                        <button type="button" class="btn btn-sm btn-outline-success convert-appointment-btn" 
                                data-id="${r.booking_id}" 
                                title="Confirm Appointment → Normal Booking (deducts films)">
                            <i class="bi bi-calendar2-check me-1"></i>Convert
                        </button>`;
                }

                let recallBtnHtml = '';
                if (r.is_transferred_in) {
                    recallBtnHtml = `
                        <button type="button"
                                class="btn btn-sm btn-outline-warning btn-recall-transfer"
                                data-id="${r.booking_id}"
                                data-dir="sendback"
                                title="Send Back to Origin Branch">
                            <i class="bi bi-arrow-return-left me-1"></i>Send Back
                        </button>`;
                }

                let viewBtnHtml = `
                    <button type="button" 
                       class="btn btn-sm btn-outline-primary btn-view-full-details" 
                       data-id="${r.booking_id}"
                       title="View Full Booking Details">
                        <i class="bi bi-eye me-1"></i>View
                    </button>`;

                let rawReason = (r.transfer_log && r.transfer_log.reason) || r.transfer_reason || '';
                let cleanReason = String(rawReason).replace(/\s*\(Due carried forward:[^)]*\)/gi, '').trim();
                let reasonHtml = cleanReason
                    ? `<span class="small text-dark">${cleanReason.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}</span>`
                    : `<span class="text-muted small">—</span>`;

                let dateStr = r.date || ((r.datetime || r.created_at || '').split(' ')[0]) || '—';
                let timeStr = r.time || ((r.datetime || r.created_at || '').split(' ').slice(1).join(' ')) || '';

                let trByCell = '';
                if (r.transferred_by || r.transferred_date) {
                    trByCell = `
                        <div class="small fw-semibold text-dark text-nowrap"><i class="bi bi-person me-1 text-muted"></i>${escH(r.transferred_by || '—')}</div>
                        <div class="text-muted font-monospace text-nowrap" style="font-size:0.75rem;">${escH(r.transferred_date || '—')}</div>
                        ${r.transferred_time ? `<div class="text-muted font-monospace text-nowrap" style="font-size:0.72rem;"><i class="bi bi-clock me-1"></i>${escH(r.transferred_time)}</div>` : ''}`;
                } else {
                    trByCell = `<span class="text-muted small">—</span>`;
                }

                let rowHtml = `
                    <tr data-booking-id="${r.booking_id}" data-display-booking-id="${dispBid}">
                        <td><span class="fw-bold text-dark">#${dispBid}</span></td>
                        <td><span class="badge bg-light text-dark border font-monospace px-2 py-1">${r.mr_no || 'N/A'}</span></td>
                        <td>
                            <div class="fw-bold text-dark">${r.patient_name || '—'}</div>
                            <div class="text-muted small">${r.contact_no || ''} ${r.age ? '(' + r.age + ' ' + (r.age_unit || 'Y') + ')' : ''}</div>
                        </td>
                        <td>${branchCellHtml}</td>
                        <td class="text-center">${typeBadge}</td>
                        <td style="max-width: 220px;">${reasonHtml}</td>
                        <td>${amountHtml}</td>
                        <td><span class="${discFormatted !== '-' ? 'fw-bold text-dark font-monospace' : 'text-muted'}">${discFormatted}</span></td>
                        <td class="text-center">${statusBadge}</td>
                        <td data-order="${r.sort_ts || r.datetime || r.created_at || ''}">
                            <div class="small fw-semibold text-dark text-nowrap"><i class="bi bi-person me-1 text-muted"></i>${r.created_by || '—'}</div>
                            <div class="text-muted font-monospace text-nowrap" style="font-size:0.75rem;">${dateStr}</div>
                            ${timeStr ? `<div class="text-muted font-monospace text-nowrap" style="font-size:0.72rem;"><i class="bi bi-clock me-1"></i>${timeStr}</div>` : ''}
                        </td>
                        <td data-order="${r.transferred_sort_ts || ''}">${trByCell}</td>
                        <td class="text-center">
                            <div class="d-flex justify-content-center align-items-center gap-1 flex-wrap action-btn-group" style="min-width: 140px;">
                                ${queueBtnHtml}
                                ${recallBtnHtml}
                                ${viewBtnHtml}
                                ${convertBtnHtml}
                            </div>
                        </td>
                    </tr>`;

                tbody.append(rowHtml);
            });

            // Initialize DataTable only AFTER tbody is fully populated
            dtable = $("#appointments_transfers_table").DataTable({
                destroy: true,
                responsive: true,
                pageLength: 20,
                ordering: true,
                order: [[9, 'desc']], // Sort by Created By / Timestamp descending
                lengthChange: false,
                language: {
                    emptyTable: `
                        <div class="py-4 text-center">
                            <i class="bi bi-calendar-x text-muted d-block mb-2" style="font-size: 2rem; opacity: 0.5;"></i>
                            <h6 class="fw-bold text-secondary mb-1">No records found</h6>
                            <div class="text-muted small">No appointments or transfers match the selected filters.</div>
                        </div>
                    `
                }
            });

            // Trigger 10-second orange flashing highlight if navigated via notification banner
            if (pendingHighlightBookingId) {
                const targetBid = pendingHighlightBookingId;
                pendingHighlightBookingId = null;
                let $targetRow = $(`#appointments_transfers_table tbody tr[data-booking-id="${targetBid}"]`);
                if (!$targetRow.length) {
                    $targetRow = $(`#appointments_transfers_table tbody tr[data-display-booking-id="${targetBid}"]`);
                }
                if ($targetRow.length) {
                    $targetRow[0].scrollIntoView({ behavior: "smooth", block: "center" });
                    $targetRow.addClass("flash-orange-highlight");
                    setTimeout(() => {
                        $targetRow.removeClass("flash-orange-highlight");
                    }, 10000);
                }
                // Clean query params so page refresh doesn't re-trigger flash
                try {
                    window.history.replaceState({}, "", window.location.pathname);
                } catch (e) {}
            }
        })
        .catch(err => {
            console.error("Error loading appointments and transfers:", err);
            let msg = err.response?.data?.error || "Failed to load appointments and transfers.";
            if (typeof showToastMessage === 'function') {
                showToastMessage("error", msg);
            } else {
                alert(msg);
            }
        })
        .finally(() => {
            if (typeof myhideLoader === 'function') myhideLoader();
        });
    }

    // 3. Event Listeners for Filters (ALL call loadData() with preventDefault)

    // Type Tabs
    $(document).on("click", ".type-tab", function (e) {
        e.preventDefault();
        $(".type-tab").removeClass("active");
        $(this).addClass("active");
        $("#filter_type").val($(this).data("type"));
        loadData();
    });

    // Branch Dropdown
    $("#filter_branch").on("change", function (e) {
        e.preventDefault();
        loadData();
    });

    // Date Inputs
    $("#from_date, #to_date").on("change", function (e) {
        e.preventDefault();
        loadData();
    });

    // Search Button
    
    // Quick Date Range Filters
    $(document).on("click", ".date-quick-btn", function() {
        $(".date-quick-btn").removeClass("active btn-outline-primary").addClass("btn-outline-secondary");
        $(this).removeClass("btn-outline-secondary").addClass("active btn-outline-primary");

        const range = $(this).data("range");
        const today = new Date();
        let fromDate = new Date();
        let toDate = new Date();

        if (range === "today") {
            // today
        } else if (range === "yesterday") {
            fromDate.setDate(today.getDate() - 1);
            toDate.setDate(today.getDate() - 1);
        } else if (range === "7days") {
            fromDate.setDate(today.getDate() - 6);
        } else if (range === "month") {
            fromDate = new Date(today.getFullYear(), today.getMonth(), 1);
        }

        const formatDateVal = (d) => {
            const y = d.getFullYear();
            const m = String(d.getMonth() + 1).padStart(2, '0');
            const day = String(d.getDate()).padStart(2, '0');
            return `${y}-${m}-${day}`;
        };

        $("#from_date").val(formatDateVal(fromDate));
        $("#to_date").val(formatDateVal(toDate));

        loadData();
    });

    $("#searchBtn").on("click", function (e) {
        e.preventDefault();
        loadData();
    });

    // Reset Filters Button
    $(document).on("click", "#resetBtn, #emptyResetBtn", function (e) {
        e.preventDefault();
        $("#from_date").val(formatDate(thirtyDaysAgo));
        $("#to_date").val(formatDate(today));
        $("#search_input").val("");

        let $branch = $("#filter_branch");
        if ($branch.length) {
            let defaultBranchVal = $branch.find("option:first").val();
            $branch.val(defaultBranchVal);
        }

        $(".type-tab").removeClass("active");
        $(".type-tab[data-type='All']").addClass("active");
        $("#filter_type").val("All");

        loadData();
    });

    // Search Input (Enter key)
    $("#search_input").on("keypress", function (e) {
        if (e.which === 13) {
            e.preventDefault();
            loadData();
        }
    });

    // 4b. Recall / Send Back Transfer Action
    $(document).on("click", ".btn-recall-transfer", function (e) {
        e.preventDefault();
        const bookingId = $(this).data("id");
        const isSendBack = $(this).data("dir") === "sendback";
        if (!bookingId) return;

        Swal.fire({
            title: isSendBack ? "Send Back to Origin Branch?" : "Recall Transfer Back?",
            html: `
                <p class="small text-muted mb-2">Restores this booking, tests, and any unpaid due back to the origin branch and queues it for today.</p>
                <input type="text" id="swalApptRecallReason" class="form-control form-control-sm" placeholder="Reason (e.g., Patient came back to origin branch)">`,
            icon: "question",
            showCancelButton: true,
            confirmButtonColor: "#0d6efd",
            confirmButtonText: isSendBack ? "Yes, Send Back" : "Yes, Recall",
            showLoaderOnConfirm: true,
            preConfirm: () => {
                const reason = (document.getElementById("swalApptRecallReason").value || "").trim();
                if (!reason) {
                    Swal.showValidationMessage("Please enter a reason.");
                    return false;
                }
                return axios.post(`${baseUrl}/booking/recall-transfer/${bookingId}`, { reason })
                    .then(res => res.data)
                    .catch(err => {
                        Swal.showValidationMessage(err.response?.data?.error || "Failed to recall transfer.");
                    });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((res) => {
            if (res.isConfirmed && res.value) {
                const d = res.value;
                const revMsg = d.reverse_settlement_amount > 0
                    ? ` Reverse settlement of Rs. ${Number(d.reverse_settlement_amount).toLocaleString()} created.`
                    : "";
                Swal.fire("Done!", `${d.message}${revMsg}`, "success");
                loadData();
            }
        });
    });

    // 4. Convert Appointment Action (POSTs to /booking/convert_booking)
    $(document).on("click", ".convert-appointment-btn", function (e) {
        e.preventDefault();
        const bookingId = $(this).data("id");
        if (!bookingId) return;

        Swal.fire({
            title: "Confirm Appointment?",
            text: "Convert this appointment to a confirmed booking? Films will be deducted from inventory now.",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#198754",
            confirmButtonText: "Yes, Confirm Booking",
            showLoaderOnConfirm: true,
            preConfirm: () => {
                return axios.post(`${baseUrl}/booking/convert_booking`, {
                    booking_id: bookingId,
                    target_type: "normal"
                })
                .then(res => res.data)
                .catch(err => {
                    let errMsg = err.response?.data?.error || err.message || "Conversion failed";
                    Swal.showValidationMessage(`Conversion failed: ${errMsg}`);
                });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((result) => {
            if (result.isConfirmed) {
                Swal.fire({
                    title: "Success",
                    text: result.value?.message || "Appointment confirmed as a booking.",
                    icon: "success",
                    timer: 2000,
                    showConfirmButton: false
                });
                loadData();
            }
        });
    });

    // =============================================================
    // 5. FULL BOOKING DETAILS MODAL (In-Place View)
    // =============================================================
    function openFullDetailsModal(bookingId) {
        if (!bookingId) return;
        $('#fdSkeleton').show();
        $('#fdContent').hide();
        $('#fdBookingTitle').text('Loading…');
        $('#fdBadgesRow').html('');
        $('#fdPrintBtn').attr('href', `${baseUrl}/booking/print-details/${bookingId}`);
        bootstrap.Modal.getOrCreateInstance(document.getElementById('fullDetailsModal')).show();

        axios.get(`${baseUrl}/booking/full-details/${bookingId}`)
            .then(function (res) {
                renderFullDetails(res.data);
                $('#fdSkeleton').hide();
                $('#fdContent').show();
            })
            .catch(function (err) {
                $('#fdSkeleton').hide();
                $('#fdContent').show();
                $('#fdBookingTitle').text('Booking Details Unavailable');
                $('#fdActivityTimeline').html(
                    '<div class="alert alert-danger mb-0"><i class="bi bi-exclamation-triangle-fill me-2"></i>' +
                    (err.response?.data?.error || 'Failed to load booking details.') + '</div>'
                );
            });
    }

    function renderFullDetails(d) {
        const escFd = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        const mrText = d.mr_no || '—';
        const dispBid = d.display_booking_id || d.booking_id;
        $('#fdBookingTitle').html('<i class="bi bi-bookmark-fill me-1"></i> Booking #' + dispBid + ' &bull; <span class="text-warning">MR: ' + escFd(mrText) + '</span>');

        let badges = '';
        const routeLabel = (d.origin_branch_short && d.dest_branch_short && d.origin_branch_short !== d.dest_branch_short)
            ? ` &bull; ${escFd(d.origin_branch_short)} &rarr; ${escFd(d.dest_branch_short)}`
            : '';
        if (d.is_appointment) {
            badges += '<span class="badge bg-info text-dark me-1"><i class="bi bi-calendar-check me-1"></i>Appointment</span>';
        }
        if (d.is_transferred_in) {
            badges += `<span class="badge bg-warning text-dark me-1"><i class="bi bi-box-arrow-in-right me-1"></i>Transferred In${routeLabel}</span>`;
        } else if (d.is_transferred_out) {
            badges += `<span class="badge bg-warning text-dark me-1"><i class="bi bi-box-arrow-up-right me-1"></i>Transferred Out${routeLabel}</span>`;
        } else if (!d.is_appointment) {
            badges += '<span class="badge bg-secondary me-1">Normal</span>';
        }

        if (d.is_refunded) {
            badges += '<span class="badge bg-danger me-1"><i class="bi bi-arrow-counterclockwise me-1"></i>REFUNDED</span>';
        } else if (d.is_deleted) {
            badges += '<span class="badge bg-dark border border-danger text-danger me-1"><i class="bi bi-trash3-fill me-1"></i>DELETED</span>';
        } else {
            if (d.due_amount <= 0) {
                badges += '<span class="badge bg-success me-1"><i class="bi bi-check-circle me-1"></i>Paid</span>';
            } else if (d.paid_amount > 0 && d.due_amount > 0) {
                badges += '<span class="badge bg-warning text-dark me-1"><i class="bi bi-exclamation-circle me-1"></i>Partial</span>';
            } else {
                badges += '<span class="badge bg-danger me-1"><i class="bi bi-x-circle me-1"></i>Unpaid</span>';
            }
            if (d.refund_info && d.refund_info.status === 'PendingApproval') {
                badges += '<span class="badge bg-warning text-dark"><i class="bi bi-hourglass-split me-1"></i>Refund Approval Pending</span>';
            }
        }
        $('#fdBadgesRow').html(badges);

        // Refund / Pending Refund Approval / Deleted Banner at top of Full Details
        $('#fdRefundStatusBanner').remove();
        if (d.is_refunded && d.refund_info) {
            const ri = d.refund_info;
            $('#fdContent').prepend(`
                <div id="fdRefundStatusBanner" class="alert alert-danger border-danger shadow-sm mb-3 py-2 px-3 small">
                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-1">
                        <div class="fw-bold fs-6">
                            <i class="bi bi-arrow-counterclockwise me-1"></i>Case Refunded &mdash; Rs. ${Number(ri.refund_amount || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}
                        </div>
                        <span class="badge bg-success"><i class="bi bi-shield-check me-1"></i>Approved by ${escFd(ri.approved_by || 'Admin')} (${escFd(ri.approval_source || 'Admin PIN')})</span>
                    </div>
                    <div class="row g-2 mt-1">
                        <div class="col-md-4"><i class="bi bi-person-fill me-1"></i><strong>Refunded By:</strong> ${escFd(ri.refunded_by || 'Staff')}</div>
                        <div class="col-md-4"><i class="bi bi-clock-fill me-1"></i><strong>Refund Time:</strong> ${escFd(ri.refunded_at || '—')}</div>
                        <div class="col-md-4"><i class="bi bi-building me-1"></i><strong>Refunding Branch:</strong> ${escFd(ri.refunding_branch || '—')}</div>
                    </div>
                    ${ri.reason ? `<div class="mt-2 pt-2 border-top border-danger border-opacity-25"><strong>Reason:</strong> ${escFd(ri.reason)}</div>` : ''}
                </div>
            `);
        } else if (d.refund_info && d.refund_info.status === 'PendingApproval') {
            const pi = d.refund_info;
            $('#fdContent').prepend(`
                <div id="fdRefundStatusBanner" class="alert alert-warning border-warning shadow-sm mb-3 py-2 px-3 small">
                    <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-1">
                        <div class="fw-bold fs-6 text-dark">
                            <i class="bi bi-hourglass-split me-1"></i>Refund Approval Pending (REQ-${escFd(pi.request_id || '')}) &mdash; Rs. ${Number(pi.refund_amount || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}
                        </div>
                        <span class="badge bg-warning text-dark border border-dark">Awaiting Admin Approval</span>
                    </div>
                    <div class="row g-2 mt-1 text-dark">
                        <div class="col-md-4"><i class="bi bi-person-fill me-1"></i><strong>Requested By:</strong> ${escFd(pi.requested_by || 'Staff')}</div>
                        <div class="col-md-4"><i class="bi bi-clock-fill me-1"></i><strong>Requested At:</strong> ${escFd(pi.requested_at || '—')}</div>
                        <div class="col-md-4"><i class="bi bi-building me-1"></i><strong>Branch:</strong> ${escFd(pi.refunding_branch || '—')}</div>
                    </div>
                    ${pi.reason ? `<div class="mt-2 pt-2 border-top border-dark border-opacity-25 text-dark"><strong>Reason:</strong> ${escFd(pi.reason)}</div>` : ''}
                </div>
            `);
        } else if (d.is_deleted && d.deleted_info) {
            const di = d.deleted_info;
            $('#fdContent').prepend(`
                <div id="fdRefundStatusBanner" class="alert alert-dark border-danger shadow-sm mb-3 py-2 px-3 small">
                    <div class="fw-bold text-danger mb-1"><i class="bi bi-trash3-fill me-1"></i>Booking Permanently Deleted</div>
                    <div><strong>Deleted By:</strong> ${escFd(di.deleted_by || 'Admin')} &bull; <strong>Time:</strong> ${escFd(di.deleted_at || '—')}</div>
                    ${di.reason ? `<div class="mt-1"><strong>Reason:</strong> ${escFd(di.reason)}</div>` : ''}
                </div>
            `);
        }

        $('#fdPatientName').text(d.patient_name || '—');
        $('#fdPatientMeta').text((d.age != null ? d.age + ' ' + (d.age_unit || 'Years') : '—') + ' • ' + (d.gender || '—'));
        $('#fdPatientPhone').text(d.contact_no || '—');
        $('#fdBookingDate').html('<i class="bi bi-calendar3 me-1"></i>' + escFd(d.created_at || '—'));
        $('#fdBookingCreatedBy').html('<i class="bi bi-person-check me-1"></i>Created by: <strong>' + escFd(d.created_by_name || '—') + '</strong>');
        if (d.updated_at) {
            $('#fdBookingUpdated').html('<i class="bi bi-pencil-square me-1 text-warning"></i>Updated: ' + escFd(d.updated_at) + (d.updated_by_name ? ' by <strong>' + escFd(d.updated_by_name) + '</strong>' : '')).show();
        } else {
            $('#fdBookingUpdated').text('').hide();
        }
        $('#fdBranchName').text(d.branch_name || d.booking_branch_name || '—');

        $('#fdReferredDr').text(d.referred_dr_name || '—');
        $('#fdReferredDrContact').text(d.referred_dr_contact ? ' (' + d.referred_dr_contact + ')' : '');
        $('#fdReferredNonDr').text(d.referred_non_dr_name || '—');
        $('#fdReferredNonDrContact').text(d.referred_non_dr_contact ? ' (' + d.referred_non_dr_contact + ')' : '');
        $('#fdGiveShareTo').text(d.give_share_to_name || '—');

        let shareHtml = '<span class="text-muted small fst-italic">No referral share record.</span>';
        if (d.referral_share) {
            let s = d.referral_share;
            let chip = s.is_paid
                ? '<span class="badge bg-success me-1"><i class="bi bi-check2-all me-1"></i>Issued</span>'
                : '<span class="badge bg-warning text-dark me-1"><i class="bi bi-hourglass-split me-1"></i>Pending</span>';
            shareHtml = '<div class="d-flex flex-wrap align-items-center gap-2 small">' +
                chip +
                '<span>Rs. <strong>' + Number(s.share_amount || 0).toFixed(2) + '</strong></span>' +
                '<span class="text-muted">To: <strong>' + escFd(s.issued_to_name || '—') + '</strong></span>' +
                (s.is_paid ? '<span class="text-muted">on ' + escFd(s.paid_at || '—') + '</span>' : '') +
                '</div>';
        }
        $('#fdShareStatus').html(shareHtml);

        let totalAmt = Number(d.total_amount || 0);
        let discVal = Number(d.discount_value || 0);
        let netRec = Number(d.net_receivable || 0);
        let paidAmt = Number(d.paid_amount || 0);
        let dueAmt = Number(d.due_amount || 0);
        let discLabel = (d.discount_type && d.discount_type !== 'None')
            ? (d.discount_type === 'Percentage' ? discVal + '%' : 'Rs. ' + discVal.toFixed(2))
            : 'None';

        if (d.is_refunded && d.refund_info) {
            let refAmt = Number(d.refund_info.refund_amount || 0);
            $('#fdFinancialTiles').html(`
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Original Total</div><div class="fd-stat-value text-decoration-line-through text-muted">Rs. ${totalAmt.toFixed(2)}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Discount</div><div class="fd-stat-value text-warning">${discLabel}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Original Net</div><div class="fd-stat-value">Rs. ${netRec.toFixed(2)}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-danger bg-opacity-10 border border-danger"><div class="fd-stat-label text-danger">Refunded</div><div class="fd-stat-value text-danger">-Rs. ${refAmt.toFixed(2)}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Status</div><div class="fd-stat-value text-danger">Cancelled</div></div></div>
            `);
        } else {
            $('#fdFinancialTiles').html(`
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Total</div><div class="fd-stat-value">Rs. ${totalAmt.toFixed(2)}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Discount</div><div class="fd-stat-value text-warning">${discLabel}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Net</div><div class="fd-stat-value">Rs. ${netRec.toFixed(2)}</div></div></div>
                <div class="col"><div class="fd-stat-tile bg-success bg-opacity-10 border border-success"><div class="fd-stat-label text-success">Paid</div><div class="fd-stat-value text-success">Rs. ${paidAmt.toFixed(2)}</div></div></div>
                <div class="col"><div class="fd-stat-tile ${dueAmt > 0 ? 'bg-danger bg-opacity-10 border border-danger' : 'bg-light border'}"><div class="fd-stat-label ${dueAmt > 0 ? 'text-danger' : ''}">Due</div><div class="fd-stat-value ${dueAmt > 0 ? 'text-danger' : ''}">Rs. ${dueAmt.toFixed(2)}</div></div></div>
            `);
        }

        let pct = netRec > 0 ? Math.min(100, Math.max(0, (paidAmt / netRec) * 100)) : 0;
        $('#fdProgressBar').css('width', pct.toFixed(1) + '%');
        $('#fdProgressLabel').text('Rs. ' + paidAmt.toFixed(2) + ' / Rs. ' + netRec.toFixed(2));

        let payHtml = '';
        if (d.payment_transactions && d.payment_transactions.length > 0) {
            d.payment_transactions.forEach(function (t) {
                let typeBadge = t.transaction_type === 'Initial'
                    ? '<span class="badge bg-primary">Initial</span>'
                    : t.transaction_type === 'TransferOut_Held'
                        ? '<span class="badge bg-warning text-dark">Initial (Held)</span>'
                        : '<span class="badge bg-info text-dark">Due Clearance</span>';
                payHtml += `<tr>
                    <td>${typeBadge}</td>
                    <td class="fw-bold">Rs. ${Number(t.amount || 0).toFixed(2)}</td>
                    <td><span class="badge bg-secondary">${escFd(t.payment_type || '—')}</span></td>
                    <td class="small">${escFd(t.payment_date || '—')}</td>
                    <td class="small">${escFd(t.created_by_name || '—')}</td>
                    <td class="small">${escFd(t.branch_name || '—')}</td>
                </tr>`;
            });
        }
        $('#fdPaymentRows').html(payHtml || '<tr><td colspan="6" class="text-muted text-center fst-italic">No payment records.</td></tr>');

        let testHtml = '';
        if (d.tests && d.tests.length > 0) {
            d.tests.forEach(function (t) {
                let statusBadge = t.film_issued
                    ? '<span class="badge bg-success">ISSUED</span>'
                    : '<span class="badge bg-warning text-dark">PENDING</span>';
                testHtml += `<tr>
                    <td class="small fw-semibold align-middle">${escFd(t.test_name)}</td>
                    <td class="text-end small align-middle">Rs. ${Number(t.amount || 0).toFixed(2)}</td>
                    <td class="text-center small align-middle">${t.quantity || 1}</td>
                    <td class="text-center small align-middle">${t.no_of_films || 0}</td>
                    <td class="text-center align-middle">${statusBadge}</td>
                </tr>`;
            });
        }
        $('#fdTestRows').html(testHtml || '<tr><td colspan="5" class="text-muted text-center fst-italic">—</td></tr>');
        $('#fdFilmsChip').text((d.total_films_used || 0) + ' films used');

        let filmHtml = '';
        if (d.film_usages && d.film_usages.length > 0) {
            d.film_usages.forEach(function (f) {
                filmHtml += `<div class="border-start border-warning border-3 ps-2 mb-2 small">
                    <div class="fw-semibold">${escFd(f.usage_type)} — ${f.films_used} film(s)</div>
                    <div class="text-muted">${escFd(f.reason || '—')} &bull; ${escFd(f.used_at)} &bull; ${escFd(f.used_by_name)}</div>
                </div>`;
            });
        }
        $('#fdFilmUsages').html(filmHtml || '<span class="text-muted small fst-italic">No film usage records.</span>');

        let drHtml = '';
        if (d.doctor_reports && d.doctor_reports.length > 0) {
            d.doctor_reports.forEach(function (dr) {
                let statusBadge = dr.status === 'Reported'
                    ? '<span class="badge bg-success">Reported</span>'
                    : dr.status === 'Declined'
                        ? '<span class="badge bg-danger">Declined</span>'
                        : '<span class="badge bg-warning text-dark">Pending</span>';
                drHtml += `<div class="border rounded p-2 mb-2 small">
                    <div class="fw-semibold">${escFd(dr.doctor_name)} ${statusBadge}</div>
                    <div class="text-muted">Assigned by: ${escFd(dr.assign_by_name)} &bull; ${escFd(dr.assigned_at)}</div>
                    ${dr.returned_at ? '<div class="text-success mt-1"><i class="bi bi-check-circle me-1"></i>Returned: ' + escFd(dr.returned_at) + '</div>' : '<div class="text-muted mt-1 fst-italic">Not yet returned</div>'}
                </div>`;
            });
        }
        $('#fdDoctorReports').html(drHtml || '<span class="text-muted small fst-italic">Not assigned to any doctor.</span>');

        let actHtml = '';
        if (Array.isArray(d.activity_timeline) && d.activity_timeline.length > 0) {
            d.activity_timeline.forEach(function (ev) {
                const bgClass = 'bg-' + (ev.color || 'primary');
                const iconClass = ev.icon || 'bi-circle-fill';
                const branchPill = ev.branch
                    ? `<span class="badge bg-light text-dark border ms-1" style="font-size:0.66rem;">${escFd(ev.branch)}</span>`
                    : '';
                const catPill = ev.category
                    ? `<span class="badge ${bgClass}-subtle text-dark border ms-1" style="font-size:0.64rem;">${escFd(ev.category)}</span>`
                    : '';
                actHtml += `
                    <div class="timeline-item mb-3 d-flex align-items-start gap-2">
                        <div class="timeline-dot ${bgClass} text-white"><i class="bi ${iconClass}" style="font-size:0.75rem;"></i></div>
                        <div class="flex-grow-1">
                            <div class="small fw-semibold text-dark">${escFd(ev.title)}${branchPill}${catPill}</div>
                            <div class="text-muted" style="font-size:0.74rem;">${escFd(ev.timestamp || '—')} &bull; by <strong>${escFd(ev.actor || '—')}</strong></div>
                            ${ev.detail ? `<div class="text-muted small mt-1" style="font-size:0.76rem;">${escFd(ev.detail)}</div>` : ''}
                        </div>
                    </div>`;
            });
        } else {
            actHtml = `<div class="timeline-item mb-2 d-flex align-items-start gap-2">
                <div class="timeline-dot bg-primary text-white"><i class="bi bi-plus-circle-fill" style="font-size:0.75rem;"></i></div>
                <div>
                    <div class="small fw-semibold">Booking Created</div>
                    <div class="text-muted" style="font-size:0.75rem;">${escFd(d.created_at || '—')} &bull; by <strong>${escFd(d.created_by_name || '—')}</strong></div>
                </div>
            </div>`;
        }
        $('#fdActivityTimeline').html(actHtml);
    }

    $(document).on("click", ".btn-view-full-details", function (e) {
        e.preventDefault();
        openFullDetailsModal($(this).data("id"));
    });

    // =============================================================
    // 5b. ADD TO QUEUE ACTION (Pending Transferred In -> Active Queue)
    // =============================================================
    $(document).on("click", ".btn-add-to-queue", function (e) {
        e.preventDefault();
        const $btn = $(this);
        const bookingId = $btn.data("id");
        const displayId = $btn.data("display-id") || bookingId;
        const patientName = $btn.data("patient") || "Patient";
        const filmsCount = Number($btn.data("films") || 0);
        const transferLogId = $btn.data("transfer-log-id");
        if (!bookingId) return;

        const filmNote = filmsCount > 0
            ? `<div class="mt-2 small text-muted"><i class="bi bi-film me-1 text-warning"></i><strong>${filmsCount} film(s)</strong> will be deducted from this branch's printer inventory.</div>`
            : `<div class="mt-2 small text-muted">No films required for this test.</div>`;

        Swal.fire({
            title: `Add #${displayId} to Active Queue?`,
            html: `<div class="text-start small">
                <div>Patient: <strong>${patientName}</strong></div>
                <div class="mt-1">This will move the patient into today's <strong>View Bookings</strong> and <strong>Technician Drive</strong>.</div>
                ${filmNote}
            </div>`,
            icon: "question",
            showCancelButton: true,
            confirmButtonColor: "#198754",
            confirmButtonText: '<i class="bi bi-plus-circle me-1"></i>Yes, Add to Queue',
            showLoaderOnConfirm: true,
            preConfirm: () => {
                return axios.post(`${baseUrl}/booking/add-to-queue/${bookingId}`)
                    .then(res => res.data)
                    .catch(err => {
                        const msg = err.response?.data?.error || err.message || "Failed to add to queue.";
                        Swal.showValidationMessage(msg);
                    });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((result) => {
            if (result.isConfirmed) {
                if (transferLogId && typeof window.ackIncomingTransfer === "function") {
                    window.ackIncomingTransfer(transferLogId);
                }
                const d = result.value || {};
                Swal.fire({
                    title: "Added to Queue!",
                    text: d.message || `Booking #${displayId} is now in View Bookings & Technician Drive.`,
                    icon: "success",
                    timer: 2200,
                    showConfirmButton: false
                });
                loadData();
            }
        });
    });

    // =============================================================
    // 6. EXCEL EXPORT (SheetJS - exports active tab table)
    // =============================================================
    $("#exportExcel").on("click", function (e) {
        e.preventDefault();
        const isHist = ($("#filter_type").val() || '').toLowerCase() === 'transferhistory';
        const tableId = isHist ? "transfer_history_table" : "appointments_transfers_table";
        const sheetName = isHist ? "Transfer History" : "Appointments & Transfers";
        const fileName = isHist ? "Transfer_History.xlsx" : "Appointments_and_Transfers.xlsx";
        let table = document.getElementById(tableId);
        if (!table) return;
        let wb = XLSX.utils.table_to_book(table, { sheet: sheetName });
        XLSX.writeFile(wb, fileName);
    });

    // =============================================================
    // 7. PDF EXPORT (jsPDF + autoTable - exports active tab table)
    // =============================================================
    $("#exportPDF").on("click", function (e) {
        e.preventDefault();
        const isHist = ($("#filter_type").val() || '').toLowerCase() === 'transferhistory';
        const tableSel = isHist ? "#transfer_history_table" : "#appointments_transfers_table";
        const title = isHist ? "Transfer History Report" : "Appointments & Transfers Report";
        const fileName = isHist ? "Transfer_History.pdf" : "Appointments_and_Transfers.pdf";
        const { jsPDF } = window.jspdf;
        let doc = new jsPDF("landscape");

        doc.setFontSize(14);
        doc.text(title, 14, 15);

        doc.autoTable({
            html: tableSel,
            startY: 20,
            theme: "grid",
            styles: { fontSize: 8 },
            headStyles: { fillColor: [31, 73, 125] }
        });

        doc.save(fileName);
    });

    // =============================================================
    // 6b. FINANCIAL STATUS MODAL (Paid / Partial / Unpaid pill click)
    // =============================================================
    let fsActiveBookingId = null;
    $(document).on("click", ".btn-financial-status", function (e) {
        e.preventDefault();
        const bookingId = $(this).data("id");
        if (!bookingId) return;
        fsActiveBookingId = bookingId;

        $("#fsTitle").text("Financial Status — #" + ($(this).data("display-id") || bookingId));
        $("#fsSubTitle").text("Loading...");
        $("#fsStatusPill").html("");
        $("#fsLoader").show();
        $("#fsError").addClass("d-none").text("");
        $("#fsContent").hide();

        const modalEl = document.getElementById("financialStatusModal");
        if (modalEl) {
            bootstrap.Modal.getOrCreateInstance(modalEl).show();
        }

        axios.get(`${baseUrl}/booking/full-details/${bookingId}`)
            .then(res => {
                const d = res.data || {};
                const dispBid = d.display_booking_id || d.booking_id || bookingId;
                $("#fsTitle").text("Financial Status — #" + dispBid);
                $("#fsSubTitle").text((d.patient_name || "Patient") + " • MR: " + (d.mr_no || "N/A") + " • " + (d.branch_name || ""));

                const totalAmt = Number(d.total_amount || 0);
                const discVal = Number(d.discount_value || 0);
                const netRec = Number(d.net_receivable || 0);
                const paidAmt = Number(d.paid_amount || 0);
                const dueAmt = Number(d.due_amount || 0);
                const discLabel = (d.discount_type && d.discount_type !== "None")
                    ? (d.discount_type === "Percentage" ? discVal + "%" : "Rs. " + discVal.toFixed(2))
                    : "Rs. 0.00";

                if (dueAmt <= 0) {
                    $("#fsStatusPill").html('<span class="badge bg-success">Paid</span>');
                } else if (paidAmt > 0) {
                    $("#fsStatusPill").html('<span class="badge bg-warning text-dark">Partial</span>');
                } else {
                    $("#fsStatusPill").html('<span class="badge bg-danger">Unpaid</span>');
                }

                $("#fsTiles").html(`
                    <div class="col-6 col-md"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Total Billed</div><div class="fd-stat-value">Rs. ${totalAmt.toFixed(2)}</div></div></div>
                    <div class="col-6 col-md"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Discount</div><div class="fd-stat-value text-warning">${escH(discLabel)}</div></div></div>
                    <div class="col-6 col-md"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Net Receivable</div><div class="fd-stat-value">Rs. ${netRec.toFixed(2)}</div></div></div>
                    <div class="col-6 col-md"><div class="fd-stat-tile bg-success bg-opacity-10 border border-success"><div class="fd-stat-label text-success">Paid</div><div class="fd-stat-value text-success">Rs. ${paidAmt.toFixed(2)}</div></div></div>
                    <div class="col-12 col-md"><div class="fd-stat-tile ${dueAmt > 0 ? 'bg-danger bg-opacity-10 border border-danger' : 'bg-light border'}"><div class="fd-stat-label ${dueAmt > 0 ? 'text-danger' : ''}">Remaining Due</div><div class="fd-stat-value ${dueAmt > 0 ? 'text-danger' : ''}">Rs. ${dueAmt.toFixed(2)}</div></div></div>
                `);

                const pct = netRec > 0 ? Math.min(100, Math.max(0, (paidAmt / netRec) * 100)) : 100;
                $("#fsProgressBar").css("width", pct.toFixed(1) + "%");
                $("#fsProgressLabel").text(`Rs. ${paidAmt.toFixed(2)} / Rs. ${netRec.toFixed(2)} (${pct.toFixed(0)}%)`);

                const heldTxns = (d.payment_transactions || []).filter(t => t.transaction_type === "TransferOut_Held");
                const heldTotal = heldTxns.reduce((acc, t) => acc + Number(t.amount || 0), 0);
                if (d.is_transferred_in || d.is_transferred_out || heldTotal > 0) {
                    const destCollected = Math.max(0, paidAmt - heldTotal);
                    $("#fsTransferBox").removeClass("d-none").html(
                        `<i class="bi bi-arrow-left-right me-1"></i><strong>Transfer Breakdown:</strong> Held at Origin: <strong>Rs. ${heldTotal.toFixed(2)}</strong> &bull; Collected at Destination: <strong>Rs. ${destCollected.toFixed(2)}</strong> &bull; Remaining Due: <strong>Rs. ${dueAmt.toFixed(2)}</strong>`
                    );
                } else {
                    $("#fsTransferBox").addClass("d-none").html("");
                }

                let testRows = "";
                (d.tests || []).forEach(t => {
                    testRows += `<tr>
                        <td class="small fw-semibold">${escH(t.test_name || "—")}</td>
                        <td class="text-center small">${t.quantity || 1}</td>
                        <td class="text-end small">Rs. ${Number(t.amount || 0).toFixed(2)}</td>
                    </tr>`;
                });
                $("#fsTestsBody").html(testRows || '<tr><td colspan="3" class="text-muted text-center small">No test lines.</td></tr>');

                let payRows = "";
                (d.payment_transactions || []).forEach(t => {
                    const tBadge = t.transaction_type === "Initial"
                        ? '<span class="badge bg-primary">Initial</span>'
                        : t.transaction_type === "TransferOut_Held"
                            ? '<span class="badge bg-warning text-dark">Initial (Held)</span>'
                            : '<span class="badge bg-info text-dark">Due Clearance</span>';
                    payRows += `<tr>
                        <td>${tBadge}</td>
                        <td class="text-end fw-semibold small">Rs. ${Number(t.amount || 0).toFixed(2)}</td>
                        <td><span class="badge bg-secondary">${escH(t.payment_type || "—")}</span></td>
                        <td class="small">${escH(t.payment_date || "—")}</td>
                        <td class="small">${escH(t.created_by_name || "—")}</td>
                        <td class="small">${escH(t.branch_name || "—")}</td>
                    </tr>`;
                });
                $("#fsPaymentsBody").html(payRows || '<tr><td colspan="6" class="text-muted text-center small">No payments recorded.</td></tr>');

                $("#fsLoader").hide();
                $("#fsContent").show();
            })
            .catch(err => {
                console.error("Error loading financial status:", err);
                $("#fsLoader").hide();
                $("#fsError").removeClass("d-none").text(err.response?.data?.error || "Failed to load financial status.");
            });
    });

    $("#fsOpenFullDetailsBtn").on("click", function () {
        if (!fsActiveBookingId) return;
        const fsModalEl = document.getElementById("financialStatusModal");
        if (fsModalEl) {
            bootstrap.Modal.getOrCreateInstance(fsModalEl).hide();
        }
        $(`.btn-view-full-details[data-id="${fsActiveBookingId}"]`).first().trigger("click");
    });

    // 7. Initial Setup & Load on DOM ready
    initTooltips();
    loadData();
});

