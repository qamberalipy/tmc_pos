let activeQuickFilter = 'all';
let currentReportedRows = [];

$(document).ready(function () {
    
    // Default One Month Filter using Global Lab Date (from main.js)
    if (!$("#from_date").val() || !$("#to_date").val()) {
        if (typeof getGlobalLabDate === 'function') {
            $("#from_date").val(getGlobalLabDate(-30));
            $("#to_date").val(getGlobalLabDate(0));
        } else {
            // Fallback if main.js is missing
            let today = new Date().toISOString().split('T')[0];
            $("#from_date").val(today);
            $("#to_date").val(today);
        }
    }

    getAssignedReports();

    $("#searchBtn").on("click", function() {
        activeQuickFilter = 'all';
        updateQuickFilterButtons();
        getAssignedReports();
    });

    $("#from_date, #to_date").on("change", function() {
        activeQuickFilter = 'all';
        updateQuickFilterButtons();
    });
});

function isSingleDayFilterActive() {
    if (activeQuickFilter === 'today' || activeQuickFilter === 'yesterday') return true;
    const f = ($("#from_date").val() || '').trim();
    const t = ($("#to_date").val() || '').trim();
    return Boolean(f && t && f === t);
}

function syncBatchActionButtons() {
    const isSingleDay = isSingleDayFilterActive();
    const $dlBtn = $('#btnDownloadAllReports');
    const $printBtn = $('#btnPrintAllReports');

    if (isSingleDay) {
        $dlBtn.removeClass('d-none');
        const printableCount = currentReportedRows.filter(
            item => parseFloat(item.balance || 0) <= 0 && (item.report_file_url || item.report_details_id)
        ).length;
        $printBtn.html(`<i class="bi bi-printer-fill me-1"></i> Print All (${printableCount})`);
        $printBtn.prop('disabled', printableCount === 0);
        $printBtn.attr('title', printableCount > 0 ? `Print ${printableCount} finalized report(s) for this day` : 'No finalized reports (with cleared dues) to print');
    } else {
        $dlBtn.addClass('d-none');
        $printBtn.html('<i class="bi bi-printer-fill me-1"></i> Print All');
        $printBtn.prop('disabled', true);
        $printBtn.attr('title', 'Select Today, Yesterday, or a single day (From = To) to Print All');
    }
}

function updateQuickFilterButtons() {
    const map = {
        today: '#quickFilterToday',
        yesterday: '#quickFilterYesterday',
        all: '#quickFilterAll'
    };
    Object.entries(map).forEach(([key, sel]) => {
        const $btn = $(sel);
        if (key === activeQuickFilter) {
            $btn.removeClass('btn-outline-primary').addClass('btn-primary');
        } else {
            $btn.removeClass('btn-primary').addClass('btn-outline-primary');
        }
    });
    syncBatchActionButtons();
}

function applyReturnedQuickFilter(mode) {
    activeQuickFilter = mode;
    updateQuickFilterButtons();

    const getDate = (offset) => {
        if (typeof getGlobalLabDate === 'function') return getGlobalLabDate(offset);
        const d = new Date();
        d.setDate(d.getDate() + offset);
        return d.toISOString().split('T')[0];
    };

    if (mode === 'today') {
        const dStr = getDate(0);
        $("#from_date").val(dStr);
        $("#to_date").val(dStr);
        $("#status_filter").val(['Reported']).trigger('change');
    } else if (mode === 'yesterday') {
        const dStr = getDate(-1);
        $("#from_date").val(dStr);
        $("#to_date").val(dStr);
        $("#status_filter").val(['Reported']).trigger('change');
    } else {
        $("#from_date").val(getDate(-30));
        $("#to_date").val(getDate(0));
        $("#status_filter").val(null).trigger('change');
    }

    getAssignedReports();
}

// =======================================================
// 1. FETCH DATA AND RENDER TABLE
// =======================================================
function getAssignedReports() {
    if (typeof myshowLoader === 'function') myshowLoader();

    let fromDate = $("#from_date").val();
    let toDate = $("#to_date").val();
    let statuses = $("#status_filter").val(); 

    const params = new URLSearchParams();
    if (fromDate) params.append('from_date', fromDate);
    if (toDate) params.append('to_date', toDate);
    if (statuses && statuses.length > 0) {
        statuses.forEach(status => params.append('status', status));
    }
    if (activeQuickFilter === 'today' || activeQuickFilter === 'yesterday') {
        params.append('date_by', 'reported');
    }

    axios.get(baseUrl + `/reports/assigned-reports?${params.toString()}`)
        .then(res => {
            let data = res.data || [];
            currentReportedRows = data.filter(item => item.status === 'Reported');

            const downloadableCount = currentReportedRows.filter(item => !!item.report_file_url).length;
            const $dlAllBtn = $('#btnDownloadAllReports');
            $dlAllBtn.html(`<i class="bi bi-cloud-arrow-down-fill me-1"></i> Download All (${downloadableCount})`);
            $dlAllBtn.prop('disabled', downloadableCount === 0);
            syncBatchActionButtons();
            let table = $("#assignedReportsTable").DataTable({
                destroy: true,
                responsive: true,
                pageLength: 10,
                order: [[0, "desc"]],
                language: { emptyTable: "No assignments found for the selected criteria." },
                buttons: [
                    { extend: 'excelHtml5', text: '<i class="bi bi-file-earmark-excel"></i> Excel', exportOptions: { columns: ':not(.no-export)' } },
                    { extend: 'pdfHtml5', text: '<i class="bi bi-file-earmark-pdf"></i> PDF', orientation: 'landscape', pageSize: 'A4', exportOptions: { columns: ':not(.no-export)' } }
                ]
            });

            table.buttons().container().appendTo('#exportBtnGroup');

            table.clear().draw();

            $.each(data, function (i, item) {
                let dispBid = item.display_booking_id || item.booking_id;
                let bookingHtml = `<span class="badge bg-light text-dark border">B#${dispBid}</span>${item.is_transferred_in ? ' <span class="badge bg-info-subtle text-info-emphasis border border-info-subtle" style="font-size:0.65rem;">Transferred</span>' : ''}`;
                
                let patientHtml = `
                    <div class="d-flex flex-column">
                        <span class="fw-bold">${item.patient_name || 'N/A'}</span>
                        <small class="text-muted">${item.age || 'N/A'} Yrs | ${item.gender || 'N/A'}</small>
                    </div>`;
                
                let contactHtml = `<span class="small">${item.contact_no || '-'}</span>`;
                let testHtml = `<span class="badge badge-test">${item.test_name}</span>`;

                // Status Formatting
                let statusBadge = "bg-secondary";
                let statusIcon = "bi-clock";
                if (item.status === 'Reported') { statusBadge = "bg-success"; statusIcon = "bi-check-circle"; }
                else if (item.status === 'Declined') { statusBadge = "bg-danger"; statusIcon = "bi-x-circle"; }
                else if (item.status === 'Pending') { statusBadge = "bg-warning text-dark"; }
                let statusHtml = `<span class="badge ${statusBadge}"><i class="bi ${statusIcon}"></i> ${item.status}</span>`;

                // Consolidated Assignment Column
                let assignHtml = `
                    <div class="d-flex flex-column small" style="gap: 2px;">
                        <span><strong class="text-dark">Dr:</strong> ${item.assign_to || '-'}</span>
                        <span class="text-muted"><i class="bi bi-person-fill-gear"></i> By: ${item.assign_by || '-'}</span>
                        <span class="text-muted" style="font-size: 0.7rem;"><i class="bi bi-clock"></i> ${item.assigned_at || '-'}</span>
                    </div>`;

                // Actions based on status
                let actionBtn = "";
                if (item.status === "Reported") {
                    const docxBtn = (!item.report_file_url && item.report_details_id)
                        ? `<button type="button" class="btn btn-sm btn-outline-success shadow-sm" onclick="downloadWordReport(${item.report_details_id}, ${item.balance})" title="Download Word (.docx)"><i class="bi bi-file-earmark-word"></i> Word</button>`
                        : '';
                    actionBtn = `
                        <div class="d-flex flex-column align-items-center">
                            <div class="d-flex align-items-center gap-1">
                                <button class="btn btn-sm btn-primary shadow-sm" onclick="printReport(${item.report_details_id}, ${item.balance})" title="View / Print / Save PDF">
                                    <i class="bi bi-printer"></i> View / PDF
                                </button>
                                ${docxBtn}
                            </div>
                            <div class="text-muted mt-1 text-center" style="font-size: 0.70rem; line-height: 1.25;">
                                <div class="fw-semibold text-dark">${item.assign_to || '-'}</div>
                                <div>${item.reported_at || ''}</div>
                            </div>
                        </div>`;
                } else {
                    actionBtn = `
                        <button class="btn btn-sm btn-outline-danger shadow-sm" onclick="deleteAssignment(${item.id})" title="Revoke Assignment">
                            <i class="bi bi-trash"></i>
                        </button>`;
                }

                table.row.add([bookingHtml, patientHtml, contactHtml, testHtml, statusHtml, assignHtml, actionBtn]).draw(false);
            });
        })
        .catch(err => {
            console.error(err);
            Swal.fire('Error', err.response?.data?.message || 'Failed to fetch assigned reports.', 'error');
        })
        .finally(() => {
            if (typeof myhideLoader === 'function') myhideLoader();
        });
}

function downloadAllFilteredReports() {
    const files = currentReportedRows.filter(item => !!item.report_file_url);
    if (files.length === 0) {
        return Swal.fire('No Files', 'No downloadable report files found for this day.', 'info');
    }

    files.forEach((item, idx) => {
        setTimeout(() => {
            const a = document.createElement('a');
            a.href = item.report_file_url;
            if (item.report_file_name) {
                a.download = item.report_file_name;
            }
            a.target = '_blank';
            a.rel = 'noopener';
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
        }, idx * 350);
    });

    const skipped = currentReportedRows.length - files.length;
    const extraMsg = skipped > 0 ? ` (${skipped} legacy text-only report(s) skipped)` : '';
    Swal.fire({
        toast: true,
        position: 'top-end',
        icon: 'success',
        title: `Downloading ${files.length} report(s)${extraMsg}`,
        showConfirmButton: false,
        timer: 3000
    });
}

function _escPrintHtml(str) {
    return String(str == null ? '' : str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;');
}

function printAllFilteredReports() {
    if (!isSingleDayFilterActive()) {
        return Swal.fire('Single Day Required', 'Select Today, Yesterday, or a single day (From Date = To Date) to Print All.', 'info');
    }

    const printable = [];
    let blockedDueCount = 0;

    currentReportedRows.forEach(item => {
        if (parseFloat(item.balance || 0) > 0) {
            blockedDueCount += 1;
            return;
        }
        const url = item.report_file_url
            ? item.report_file_url
            : (item.report_details_id ? `${baseUrl}/reports/view-patient-report/${item.report_details_id}` : null);
        if (url) {
            printable.push({ item, url });
        }
    });

    if (printable.length === 0) {
        const dueNote = blockedDueCount > 0 ? ` (${blockedDueCount} report(s) skipped due to unpaid dues.)` : '';
        return Swal.fire('No Printable Reports', `No finalized reports available to print for this day.${dueNote}`, 'info');
    }

    if (printable.length === 1) {
        window.open(printable[0].url, '_blank');
        return;
    }

    const dayLabel = ($('#from_date').val() || '').trim() || 'Selected Day';
    const isImageUrl = (u) => /\.(png|jpe?g|webp|gif)(\?.*)?$/i.test(String(u || ''));

    const rowsHtml = printable.map((entry, idx) => {
        const it = entry.item;
        const dispBid = it.display_booking_id || it.booking_id || '-';
        return `
            <tr>
                <td style="text-align:center;">${idx + 1}</td>
                <td><strong>B#${_escPrintHtml(dispBid)}</strong></td>
                <td>${_escPrintHtml(it.patient_name || 'N/A')}</td>
                <td>${_escPrintHtml(it.test_name || '-')}</td>
                <td>${_escPrintHtml(it.assign_to || '-')}</td>
                <td>${_escPrintHtml(it.reported_at || '-')}</td>
                <td style="text-align:center;">
                    <a class="btn-open" href="${_escPrintHtml(entry.url)}" target="_blank" rel="noopener">Open / Print</a>
                </td>
            </tr>`;
    }).join('');

    const imagePreviewsHtml = printable
        .filter(e => isImageUrl(e.url))
        .map(e => `
            <div class="img-page">
                <div class="img-cap">B#${_escPrintHtml(e.item.display_booking_id || e.item.booking_id)} &mdash; ${_escPrintHtml(e.item.patient_name || '')} (${_escPrintHtml(e.item.test_name || '')})</div>
                <img src="${_escPrintHtml(e.url)}" alt="Report">
            </div>`)
        .join('');

    const urlsJson = JSON.stringify(printable.map(p => p.url));
    const win = window.open('', '_blank');
    if (!win) {
        return Swal.fire('Popup Blocked', 'Please allow popups for this site to open the Print All window.', 'warning');
    }

    win.document.write(`<html><head><title>Print All Reports — ${_escPrintHtml(dayLabel)}</title>
    <style>
        body { font-family: 'Segoe UI', Arial, sans-serif; margin: 18px; color: #0f172a; }
        .hdr { display:flex; justify-content:space-between; align-items:center; background:#0f172a; color:#fff; padding:14px 18px; border-radius:10px; margin-bottom:14px; }
        .hdr h2 { margin:0; font-size:18px; }
        .hdr .sub { font-size:12px; opacity:0.85; margin-top:2px; }
        .btn-all { background:#2563eb; color:#fff; border:none; padding:9px 16px; border-radius:8px; font-weight:700; cursor:pointer; font-size:13px; }
        .btn-open { display:inline-block; background:#eff6ff; color:#1d4ed8; border:1px solid #bfdbfe; padding:4px 10px; border-radius:6px; text-decoration:none; font-weight:600; font-size:12px; }
        table { width:100%; border-collapse:collapse; font-size:12.5px; }
        th, td { border:1px solid #cbd5e1; padding:7px 9px; text-align:left; }
        thead th { background:#f1f5f9; }
        .img-page { page-break-after: always; margin-top:20px; text-align:center; }
        .img-cap { font-weight:700; margin-bottom:8px; font-size:13px; }
        .img-page img { max-width:100%; max-height:92vh; border:1px solid #e2e8f0; }
        @media print { .no-print { display:none !important; } }
    </style></head><body>
    <div class="hdr no-print">
        <div>
            <h2>Finalized Reports &mdash; ${_escPrintHtml(dayLabel)}</h2>
            <div class="sub">${printable.length} printable report(s)${blockedDueCount > 0 ? ` &bull; ${blockedDueCount} skipped (unpaid dues)` : ''}</div>
        </div>
        <button class="btn-all" onclick="openAllTabs()">Open All (${printable.length}) for Printing</button>
    </div>
    <table class="no-print">
        <thead><tr><th style="text-align:center;">#</th><th>Booking</th><th>Patient</th><th>Test</th><th>Doctor</th><th>Reported At</th><th style="text-align:center;">Action</th></tr></thead>
        <tbody>${rowsHtml}</tbody>
    </table>
    ${imagePreviewsHtml}
    <script>
        var _urls = ${urlsJson};
        function openAllTabs() {
            _urls.forEach(function(u, i) {
                setTimeout(function() { window.open(u, '_blank'); }, i * 250);
            });
        }
    <` + `/script>
    </body></html>`);
    win.document.close();

    const skipMsg = blockedDueCount > 0 ? ` (${blockedDueCount} skipped due to unpaid dues)` : '';
    Swal.fire({
        toast: true,
        position: 'top-end',
        icon: 'success',
        title: `Ready to print ${printable.length} report(s)${skipMsg}`,
        showConfirmButton: false,
        timer: 3000
    });
}

// =======================================================
// 2. PRINT / VIEW REPORT (CLOUD AWARE)
// =======================================================
function downloadWordReport(reportDetailsId, dueAmount) {
    const isAdmin = (typeof userRole !== 'undefined' && String(userRole).toLowerCase() === 'admin');
    if (!isAdmin && parseFloat(dueAmount) > 0) {
        return Swal.fire("Action Blocked", "Cannot download report. Please clear patient dues first.", "warning");
    }
    window.location.href = `${baseUrl}/reports/download-patient-report-docx/${reportDetailsId}`;
}

function printReport(reportDetailsId, dueAmount) {
    if (parseFloat(dueAmount) > 0) {
        return Swal.fire("Action Blocked", "Cannot print report. Please clear patient dues first.", "warning");
    }

    if (typeof myshowLoader === 'function') myshowLoader();

    // Fetch the report metadata to check for a cloud document URL
    axios.get(`${baseUrl}/reports/get-report-data/${reportDetailsId}`)
        .then(res => {
            let data = res.data;
            
            if (data.report_file_url) {
                // If it's a modern cloud upload, open the file directly in a new tab
                window.open(data.report_file_url, '_blank');
            } else {
                // Fallback to legacy text-based HTML report
                let url = baseUrl + "/reports/view-patient-report/" + reportDetailsId;
                window.open(url, '_blank');
            }
        })
        .catch(err => {
            console.error(err);
            Swal.fire('Error', 'Failed to retrieve document information.', 'error');
        })
        .finally(() => {
            if (typeof myhideLoader === 'function') myhideLoader();
        });
}

// =======================================================
// 3. DELETE ASSIGNMENT
// =======================================================
function deleteAssignment(id) {
    Swal.fire({
        title: "Revoke Assignment?",
        text: "The doctor will no longer see this request in their pending list.",
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#d33",
        cancelButtonColor: "#6c757d",
        confirmButtonText: "Yes, delete it!"
    }).then((result) => {
        if (result.isConfirmed) {
            if (typeof myshowLoader === 'function') myshowLoader();

            axios.delete(`${baseUrl}/reports/assigned-reports/delete/${id}`)
                .then(res => {
                    Swal.fire("Deleted!", "The request has been revoked.", "success");
                    getAssignedReports(); 
                })
                .catch(err => {
                    let msg = err.response?.data?.error || "Failed to delete assignment.";
                    Swal.fire("Error", msg, "error");
                })
                .finally(() => {
                    if (typeof myhideLoader === 'function') myhideLoader();
                });
        }
    });
}