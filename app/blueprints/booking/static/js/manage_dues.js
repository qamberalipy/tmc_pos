$(document).ready(function () {
    // 1. Set Default Dates (Current Lab Month)
    const labToday = typeof getGlobalLabDate === "function" ? getGlobalLabDate(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; })();
    const labMonthStart = typeof getGlobalLabMonthStart === "function" ? getGlobalLabMonthStart() : `${labToday.slice(0, 7)}-01`;

    $("#to_date").val(labToday);
    $("#from_date").val(labMonthStart);

    // 2. Load Data immediately
    getDuesList();
    getDueClearanceLog();

    // 3. Bind Search Button
    $("#searchBtn").on("click", function() {
        getDuesList();
        getDueClearanceLog();
    });

    // 4. Bind Confirm Payment Button
    $("#btnConfirmPayment").off("click").on("click", function() {
        submitClearDue();
    });

    // 5. Event Delegation for "Clear Due" Button
    $(document).on("click", ".btn-open-pay", function() {
        let bookingId = $(this).data("id");
        let dueAmount = $(this).data("due");

        openPayModal(bookingId, dueAmount);
    });
});

// =======================================================
// 🔥 FETCH DATA AND RENDER TABLE
// =======================================================
function getDuesList() {
    if (typeof myshowLoader === 'function') myshowLoader();

    let fromDate = $("#from_date").val();
    let toDate = $("#to_date").val();
    let status = $("#status_filter").val(); // <--- NEW: Get Status Filter

    if (!fromDate || !toDate) {
        if (typeof showToastMessage === 'function') showToastMessage("error", "Please select both dates");
        if (typeof myhideLoader === 'function') myhideLoader();
        return;
    }

    const params = new URLSearchParams();
    params.append('from_date', fromDate);
    params.append('to_date', toDate);
    // Only append status if it exists (defaults to 'unpaid' in backend if missing)
    if (status) params.append('status', status); 

    axios.get(`${baseUrl}/booking/dues?` + params.toString())
        .then(res => {
            let responseData = res.data; 
            let data = responseData.dues || [];
            let totalOutstanding = responseData.total_outstanding_amount || 0;
            window.__lastDuesData = data;
            window.__lastTotalOutstanding = totalOutstanding;

            let dtable = $("#duesTable").DataTable({
                destroy: true,
                responsive: true,
                pageLength: 10,
                ordering: false,
                language: { emptyTable: "No records found for this period." }
            });

            dtable.clear();
            let rowsToAdd = [];

            $.each(data, function (i, item) {
                // A. Booking Info
                let dispBid = item.display_booking_id || item.booking_id;
                let bookingIdHtml = `<span class="fw-bold text-primary">#${dispBid}</span>${item.is_transferred_in ? ' <span class="badge bg-info-subtle text-info-emphasis border border-info-subtle" style="font-size:0.62rem;">Transferred</span>' : ''}`;
                
                // B. Patient Info
                let patientHtml = `
                    <div class="d-flex flex-column">
                        <span class="fw-bold">${item.patient_name}</span>
                        <small class="text-muted">MR: ${item.mr_no || '-'}</small>
                        <small class="text-muted"><i class="bi bi-telephone"></i> ${item.contact_no}</small>
                    </div>`;

                // C. Financials
                let totalHtml = parseFloat(item.total_amount).toFixed(2);
                let paidHtml = parseFloat(item.paid_amount).toFixed(2);
                let dueVal = parseFloat(item.due_amount);
                
                // D. Due Amount Badge (UPDATED LOGIC)
                let dueHtml = "";
                if (dueVal > 0.01) { // Tolerance for floating point
                    dueHtml = `<span class="badge badge-due p-2" style="font-size: 0.9rem;">
                                ${dueVal.toFixed(2)}
                               </span>`;
                } else {
                    dueHtml = item.due_cleared_at ? `<span class="badge bg-success p-2 shadow-sm" title="Cleared by ${item.due_cleared_by || 'Staff'}"><i class="bi bi-check-circle-fill me-1"></i>Cleared - ${item.due_cleared_at}</span>` : `<span class="badge bg-success p-2">PAID</span>`;
                }

                // E. Action Button (UPDATED LOGIC)
                // Only show "Clear Due" button if there is actually a due amount
                let actionBtn = "";
                if (dueVal > 0.01) {
                    actionBtn = `
                        <button class="btn btn-sm btn-outline-danger shadow-sm btn-open-pay" 
                                data-id="${item.booking_id}" 
                                data-due="${item.due_amount}">
                            <i class="bi bi-cash-stack"></i> Clear Due
                        </button>`;
                } else {
                    // It is PAID. Check if we have a transaction ID to print a receipt.
                    if (item.last_transaction_id) {
                        actionBtn = `
                            <div class="d-flex align-items-center">
                               
                                <a href="${baseUrl}/booking/receipt/due/${item.last_transaction_id}" 
                                   target="_blank" 
                                   class="btn btn-sm btn-light border shadow-sm text-secondary" 
                                   title="Print Last Receipt">
                                    <i class="bi bi-printer-fill"></i>
                                </a>
                            </div>`;
                    } else {
                        // Fallback if no transaction record exists
                        actionBtn = `<span class="badge bg-success">PAID</span>`;
                    }
                }

                let dateColHtml = `
                    <div>
                        <div class="fw-bold text-dark font-monospace">${item.date || '-'}</div>
                        <div class="text-muted font-monospace" style="font-size:0.75rem;"><i class="bi bi-clock me-1"></i>${item.time || ''}</div>
                        <div class="small mt-1 text-primary"><i class="bi bi-person me-1"></i><span class="fw-semibold">${item.created_by || 'Staff'}</span></div>${item.booking_branch ? `<div class="text-muted" style="font-size:0.72rem;"><i class="bi bi-building me-1"></i>${item.booking_branch}</div>` : ''}
                    </div>`;

                rowsToAdd.push([
                    bookingIdHtml,
                    patientHtml,
                    dateColHtml,
                    totalHtml,
                    paidHtml,
                    dueHtml,
                    actionBtn
                ]);
            });

            if (rowsToAdd.length > 0) dtable.rows.add(rowsToAdd);
            dtable.draw(false);

            $("#footer_total_due").text(parseFloat(totalOutstanding).toFixed(2));

        })
        .catch(err => {
            console.error("Error fetching dues:", err);
            let msg = err.response?.data?.error || "Failed to load data";
            if (typeof showToastMessage === 'function') showToastMessage("error", msg);
        })
        .finally(() => { 
            if (typeof myhideLoader === 'function') myhideLoader(); 
        });
}

// =======================================================
// 💰 OPEN PAYMENT MODAL
// =======================================================
function openPayModal(bookingId, dueAmount) {
    $("#pay_booking_id").val(bookingId);
    $("#display_due_amount").val(dueAmount); 
    $("#pay_amount").val(dueAmount); 
    $("#pay_amount").attr("max", dueAmount); 
    
    $("#pay_method").val("Cash");
    $("#clearDueModal").modal("show");
}

// =======================================================
// ✅ SUBMIT PAYMENT
// =======================================================
// Locate the submitClearDue function and update the success block

function submitClearDue() {
    let bookingId = $("#pay_booking_id").val();
    let amountToPay = parseFloat($("#pay_amount").val());
    let maxDue = parseFloat($("#display_due_amount").val());
    let paymentType = $("#pay_method").val();

    if (!amountToPay || amountToPay <= 0) {
        alert("Please enter a valid amount greater than 0.");
        return;
    }

    if (amountToPay > maxDue) {
        alert(`You cannot pay more than the due amount (${maxDue}).`);
        return;
    }

    let payload = {
        amount: amountToPay,
        payment_type: paymentType
    };

    if (typeof myshowLoader === 'function') myshowLoader();

    axios.post(`${baseUrl}/booking/clear-due/${bookingId}`, payload)
        .then(res => {
            if (typeof showToastMessage === 'function') showToastMessage("success", res.data.message);
            $("#clearDueModal").modal("hide");
            
            // --- NEW CODE STARTS HERE ---
            // Open the Receipt in a new tab/window
            if (res.data.transaction_id) {
                let receiptUrl = `${baseUrl}/booking/receipt/due/${res.data.transaction_id}`;
                window.open(receiptUrl, '_blank');
            }
            // --- NEW CODE ENDS HERE ---

            getDuesList(); // Refresh list to update status/amount
            getDueClearanceLog();
        })
        .catch(err => {
            console.error(err);
            let msg = err.response?.data?.error || "Payment failed.";
            if (typeof showToastMessage === 'function') showToastMessage("error", msg);
        })
        .finally(() => {
            if (typeof myhideLoader === 'function') myhideLoader();
        });
}

// Quick Date Filter Buttons for Dues
$(document).on("click", ".date-quick-btn", function() {
    $(".date-quick-btn").removeClass("active btn-outline-primary").addClass("btn-outline-secondary");
    $(this).removeClass("btn-outline-secondary").addClass("active btn-outline-primary");

    const range = $(this).data("range");
    const today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
    let fromDate = new Date(today);
    let toDate = new Date(today);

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

    getDuesList();
});

// Excel Export for Dues
$(document).on("click", "#btnExportExcel", function() {
    const rows = window.__lastDuesData || [];
    if (!rows.length) {
        showToastMessage("warning", "No dues data to export.");
        return;
    }

    const aoa = [
        ["TMC Diagnostic Center — Outstanding Dues Report"],
        [`Date Range: ${$("#from_date").val()} to ${$("#to_date").val()}`],
        [],
        ["Booking ID", "MR No", "Patient Name", "Contact", "Date", "Total Amount", "Paid Amount", "Due Amount"]
    ];

    rows.forEach(r => {
        aoa.push([
            r.display_booking_id || r.booking_id,
            r.mr_no || "-",
            r.patient_name || "-",
            r.contact_no || "-",
            r.create_at || "-",
            Number(r.total_amount || 0),
            Number(r.paid_amount || 0),
            Number(r.due_amount || 0)
        ]);
    });

    aoa.push([]);
    aoa.push(["", "", "", "", "Total Outstanding:", "", "", window.__lastTotalOutstanding || 0]);

    const wb = XLSX.utils.book_new();
    const ws = XLSX.utils.aoa_to_sheet(aoa);
    XLSX.utils.book_append_sheet(wb, ws, "Dues");
    XLSX.writeFile(wb, `TMC_Dues_${$("#from_date").val()}_${$("#to_date").val()}.xlsx`);
    showToastMessage("success", "Exported dues to Excel.");
});

// PDF Export for Dues
$(document).on("click", "#btnExportPDF", function() {
    const rows = window.__lastDuesData || [];
    if (!rows.length) {
        showToastMessage("warning", "No dues data to export.");
        return;
    }

    if (!window.jspdf || !window.jspdf.jsPDF) {
        showToastMessage("error", "PDF library not loaded.");
        return;
    }

    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ orientation: "portrait", unit: "pt", format: "a4" });

    doc.setFontSize(14);
    doc.setTextColor(2, 26, 113);
    doc.text("TMC Diagnostic Center — Outstanding Dues Report", 40, 40);

    doc.setFontSize(9);
    doc.setTextColor(100);
    doc.text(`Filter: ${$("#from_date").val()} to ${$("#to_date").val()} | Status: ${$("#status_filter").val()}`, 40, 56);

    const body = rows.map(r => [
        `#${r.display_booking_id || r.booking_id}`,
        r.mr_no || "-",
        r.patient_name || "-",
        r.create_at ? r.create_at.split('T')[0] : "-",
        `Rs. ${Number(r.total_amount || 0).toLocaleString()}`,
        `Rs. ${Number(r.paid_amount || 0).toLocaleString()}`,
        `Rs. ${Number(r.due_amount || 0).toLocaleString()}`
    ]);

    doc.autoTable({
        startY: 70,
        head: [["ID", "MR No", "Patient", "Date", "Total", "Paid", "Due Amount"]],
        body: body,
        theme: "grid",
        headStyles: { fillColor: [220, 53, 69], textColor: 255, fontStyle: "bold", fontSize: 9 },
        bodyStyles: { fontSize: 8 },
        foot: [["", "", "", "Total Due:", "", "", `Rs. ${Number(window.__lastTotalOutstanding || 0).toLocaleString()}`]],
        footStyles: { fillColor: [248, 215, 218], textColor: [114, 28, 36], fontStyle: "bold" },
        margin: { left: 30, right: 30 }
    });

    doc.save(`TMC_Dues_${$("#from_date").val()}.pdf`);
    showToastMessage("success", "Exported dues to PDF.");
});




// =======================================================
// 📋 FETCH & RENDER DUE CLEARANCE AUDIT LOG
// =======================================================
function getDueClearanceLog() {
    let fromDate = $("#from_date").val();
    let toDate = $("#to_date").val();
    const params = new URLSearchParams();
    if (fromDate) params.append("from_date", fromDate);
    if (toDate) params.append("to_date", toDate);

    axios.get(`${baseUrl}/booking/dues/clearance-log?` + params.toString())
        .then(res => {
            let payload = res.data || {};
            let logs = payload.logs || [];
            let totalCleared = Number(payload.total_cleared || 0);

            $("#clearanceLogCountBadge").text(logs.length);
            $("#footer_total_cleared").text("Rs. " + totalCleared.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

            let ctable = $("#clearanceLogTable").DataTable({
                destroy: true,
                responsive: true,
                pageLength: 15,
                ordering: false,
                language: { emptyTable: "No due clearances recorded for this period." }
            });
            ctable.clear();

            let rows = [];
            logs.forEach(item => {
                let recBookHtml = `
                    <div>
                        <span class="fw-bold text-primary">#${item.display_booking_id || item.booking_id || '-'}</span>
                        <div class="text-muted font-monospace" style="font-size:0.72rem;">Receipt #${item.transaction_id}</div>
                    </div>`;

                let trBadge = item.transfer_note
                    ? `<div class="mt-1"><span class="badge bg-warning text-dark" style="font-size:0.65rem;"><i class="bi bi-arrow-left-right me-1"></i>${item.transfer_note}</span></div>`
                    : ``;

                let patHtml = `
                    <div>
                        <div class="fw-bold">${item.patient_name}</div>
                        <small class="text-muted">MR: ${item.mr_no || '-'}</small>
                        <div class="text-muted" style="font-size:0.70rem;"><i class="bi bi-building me-1"></i>Booked: ${item.booking_branch}</div>
                        ${trBadge}
                    </div>`;

                let amtHtml = `
                    <div>
                        <span class="fw-bold text-success">Rs. ${Number(item.amount_cleared || 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</span>
                        <div><span class="badge bg-light text-dark border" style="font-size:0.68rem;">${item.payment_type}</span></div>
                    </div>`;

                let clearedByHtml = `<span class="fw-semibold text-primary"><i class="bi bi-person-check me-1"></i>${item.cleared_by}</span>`;
                let branchHtml = `<span class="badge bg-info-subtle text-dark border border-info-subtle">${item.cleared_at_branch}</span>`;
                let dtHtml = `<span class="font-monospace small">${item.datetime}</span>`;

                let remDue = Number(item.remaining_due || 0);
                let statusHtml = remDue <= 0.01
                    ? `<span class="badge bg-success shadow-sm px-2 py-1"><i class="bi bi-check-circle-fill me-1"></i>Cleared - ${item.date_short}</span>`
                    : `<span class="badge bg-danger-subtle text-danger border border-danger-subtle">Rem: Rs. ${remDue.toLocaleString()}</span>`;

                let receiptBtn = `
                    <a href="${baseUrl}/booking/receipt/due/${item.transaction_id}" target="_blank" class="btn btn-sm btn-outline-success shadow-sm" title="Print Due Clearance Receipt">
                        <i class="bi bi-printer-fill me-1"></i>Receipt
                    </a>`;

                rows.push([recBookHtml, patHtml, amtHtml, clearedByHtml, branchHtml, dtHtml, statusHtml, receiptBtn]);
            });

            if (rows.length > 0) ctable.rows.add(rows);
            ctable.draw(false);
        })
        .catch(err => console.error("Error loading due clearance log:", err));
}
