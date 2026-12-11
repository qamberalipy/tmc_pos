$(document).ready(function () {
    // --- Utils & Config ---
    if (typeof window.myshowLoader !== "function") window.myshowLoader = function () {};
    if (typeof window.myhideLoader !== "function") window.myhideLoader = function () {};
    if (typeof window.showToastMessage !== "function") window.showToastMessage = function (t, m) { console.log(t, m); };
    
    const baseUrl = (window.baseUrl || "").replace(/\/$/, ""); 

    let referralTable = null;
    let editModal = new bootstrap.Modal(document.getElementById('editAmountModal'));

    // --- 1. Initialization ---
    initDates();
    loadReferrers(); 
    loadReferralData(); 

    // --- 2. Event Listeners ---
    $("#searchBtn").on("click", loadReferralData);
    $("#saveAmountBtn").on("click", submitAmountUpdate);

    // --- 3. Core Functions ---

    function initDates() {
        const fromEl = $("#from_date");
        const toEl = $("#to_date");
        if (!fromEl.val() || !toEl.val()) {
            let today = new Date();
            let start = new Date(); 
            start.setDate(today.getDate() - 30); // Default 30 days
            fromEl.val(formatDate(start));
            toEl.val(formatDate(today));
        }
    }

    function loadReferrers() {
        axios.get(baseUrl + "/registrations/referred/list")
            .then(res => {
                let options = `<option value="">-- All Referrers --</option>`;
                const list = Array.isArray(res.data) ? res.data : [];
                
                list.forEach(item => {
                    options += `<option value="${item.id}">${item.name}</option>`;
                });
                $("#referrer_select").html(options);

                $("#referrer_select").select2({
                    placeholder: "-- Search Referrer --",
                    allowClear: true,
                    width: '100%',
                    dropdownParent: $('#referrer_select').parent() 
                });
            })
            .catch(err => console.error("Error loading referrers:", err));
    }

    function loadReferralData() {
        myshowLoader();
        
        const params = {
            from_date: $("#from_date").val(),
            to_date: $("#to_date").val(),
            referred_id: $("#referrer_select").val()
        };

        const statusVal = $("#status_filter").val();
        if (statusVal !== "") {
            params.is_paid = statusVal; 
        }

        axios.get(baseUrl + "/booking/referral-shares/list", { params })
            .then((res) => {
                const rows = (res.data && Array.isArray(res.data)) ? res.data : (res.data.data || []); 
                renderTable(rows);
            })
            .catch((err) => {
                console.error("Failed to load shares:", err);
                showToastMessage("error", "Failed to load referral data");
                renderTable([]);
            })
            .finally(() => myhideLoader());
    }

    function renderTable(data) {
        if (referralTable) {
            referralTable.clear().rows.add(data).draw();
            return;
        }

        referralTable = $("#referral_table").DataTable({
            data: data,
            responsive: true,
            autoWidth: false,
            order: [[0, 'desc']], 
            columns: [
                { data: "booking_date", width: "12%" },
                { 
                    data: "booking_id", 
                    width: "10%",
                    render: function(data) { return `<span class="fw-bold text-secondary">#${data}</span>`; }
                },
                { data: "doctor_name" },
                { 
                    data: null, 
                    render: function(row) {
                        let tests = (row.test_list || []).join(", ");
                        return `<div>
                                  <strong>${row.patient_name}</strong><br>
                                  <small class="text-muted">${tests}</small>
                                </div>`;
                    }
                },
                // --- NEW COLUMN: Total Bill ---
                { 
                    data: "booking_amount", 
                    className: "text-end",
                    render: function(data) { return parseFloat(data).toFixed(2); }
                },
                { 
                    data: "share_amount", 
                    className: "text-end fw-bold",
                    render: function(data) { return parseFloat(data).toFixed(2); }
                },
                { 
                    data: "is_paid",
                    className: "text-center",
                    render: function(data, type, row) {
                        if(data) {
                            return `<div class="d-flex flex-column align-items-center">
                                        <span class="badge bg-success mb-1 py-1"><i class="bi bi-check-circle-fill"></i> PAID</span>
                                        ${row.issued_by ? `<small class="text-primary fw-semibold" style="font-size:11px;"><i class="bi bi-person-check me-1"></i>By: ${row.issued_by}</small>` : ''}
                                        <small class="text-muted font-monospace" style="font-size:10.5px;">${row.paid_at || ''}</small>
                                    </div>`;
                        }
                        return `<span class="badge bg-warning text-dark">UNPAID</span>`;
                    }
                },
                {
                    data: null,
                    className: "text-center",
                    orderable: false,
                    render: function(data, type, row) {
                        if (row.is_paid) {
                            // Case: Already Paid -> Show Reverse Button
                            return `<button class="btn btn-sm btn-outline-danger" onclick="togglePayment(${row.share_id}, true)" title="Reverse Payment">
                                      <i class="bi bi-arrow-counterclockwise"></i> Reverse
                                    </button>`;
                        } else {
                            // Case: Unpaid -> Check if Dues Pending
                            if (row.booking_due > 0) {
                                return `<button class="btn btn-sm btn-secondary disabled" style="cursor: not-allowed; opacity: 0.6;" title="Cannot Pay: Booking has pending dues">
                                          <i class="bi bi-exclamation-circle-fill"></i> Dues Pending
                                        </button>`;
                            }

                            // Case: Unpaid & No Dues -> Show Pay Buttons
                            return `<div class="btn-group btn-group-sm">
                                      <button class="btn btn-success" onclick="togglePayment(${row.share_id}, false)" title="Mark as Paid">
                                        <i class="bi bi-cash-stack"></i> Pay
                                      </button>
                                      <button class="btn btn-outline-primary" onclick="openEditModal(${row.share_id}, ${row.share_amount})" title="Edit Amount">
                                        <i class="bi bi-pencil"></i>
                                      </button>
                                    </div>`;
                        }
                    }
                }
            ],
            dom: 'frtip', 
            language: { emptyTable: "No commissions found for this period" }
        });
    }

    // --- 4. Action Handlers ---

    window.togglePayment = function(shareId, isCurrentlyPaid) {
        
        // CASE 1: Reversing Payment (No Note Needed)
        if(isCurrentlyPaid) {
            Swal.fire({
                title: "Reverse Payment?",
                text: "This will mark the commission as UNPAID and remove the expense.",
                icon: "warning",
                showCancelButton: true,
                confirmButtonColor: "#dc3545",
                cancelButtonColor: "#6c757d",
                confirmButtonText: "Yes, Reverse it!"
            }).then((result) => {
                if (result.isConfirmed) {
                    performPaymentToggle(shareId, null);
                }
            });
            return;
        } 
        
        // CASE 2: Making Payment (Ask for Note)
        Swal.fire({
            title: "Confirm Payment",
            text: "Add a note for this expense (optional):",
            input: 'text',
            inputPlaceholder: "e.g. Paid via Check / Paid to Assistant",
            showCancelButton: true,
            confirmButtonText: "Pay Now",
            confirmButtonColor: "#198754",
            showLoaderOnConfirm: true,
            preConfirm: (note) => {
                return performPaymentToggle(shareId, note);
            },
            allowOutsideClick: () => !Swal.isLoading()
        });
    };

    function performPaymentToggle(shareId, note) {
        // Prepare Payload
        const payload = {};
        if (note) payload.description = note;

        // If triggered by Swal preConfirm, axios returns a promise that Swal waits for
        return axios.post(baseUrl + `/booking/referral-shares/${shareId}/toggle-payment`, payload)
            .then(res => {
                showToastMessage("success", res.data.message || "Status updated!");
                loadReferralData(); 
            })
            .catch(err => {
                let msg = err.response?.data?.error || "Transaction failed";
                showToastMessage("error", msg);
                // If inside Swal, this helps show the error
                Swal.showValidationMessage(`Request failed: ${msg}`);
            });
    }

    window.openEditModal = function(shareId, currentAmount) {
        $("#edit_share_id").val(shareId);
        $("#edit_share_amount").val(currentAmount);
        editModal.show();
    };

    function submitAmountUpdate() {
        const id = $("#edit_share_id").val();
        const amount = $("#edit_share_amount").val();

        if (amount < 0) {
            Swal.fire("Invalid Amount", "Amount cannot be negative", "error");
            return;
        }

        $("#saveAmountBtn").prop("disabled", true);
        
        axios.put(baseUrl + `/booking/referral-shares/${id}`, { amount: amount })
            .then(res => {
                showToastMessage("success", "Amount updated");
                editModal.hide();
                loadReferralData();
            })
            .catch(err => {
                let msg = err.response?.data?.error || "Update failed";
                showToastMessage("error", msg);
            })
            .finally(() => {
                $("#saveAmountBtn").prop("disabled", false);
            });
    }

    function formatDate(dateObj) {
        const d = new Date(dateObj);
        const month = ("0" + (d.getMonth() + 1)).slice(-2);
        const day = ("0" + d.getDate()).slice(-2);
        return d.getFullYear() + "-" + month + "-" + day;
    }
});


// =========================================================================
// REFERRAL SHARE ISSUANCE HISTORY MODAL & PDF EXPORT
// =========================================================================
(function () {
    let lastShItems = [];
    const baseUrl = (window.baseUrl || "").replace(/\/$/, "");

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtRs(v) {
        return "Rs. " + Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    }

    function loadShareHistory() {
        const dateScope = $("#shDateScope").val() || "all";
        const branchScope = $("#shBranchScope").val() || "branch";
        const q = ($("#shSearchInput").val() || "").trim();

        const params = { scope: branchScope, q: q };
        if (dateScope === "selected") {
            const fd = $("#from_date").val();
            const td = $("#to_date").val();
            if (fd && td) {
                params.from_date = fd;
                params.to_date = td;
            }
        }

        $("#shLoading").removeClass("d-none");
        axios.get(baseUrl + "/booking/api/referral-shares/history", { params })
            .then(res => {
                $("#shLoading").addClass("d-none");
                const d = res.data || {};
                lastShItems = d.items || [];
                const sum = d.summary || {};

                if (d.is_admin) {
                    $("#shBranchScope").removeClass("d-none");
                }
                $("#shBranchBadge").text(branchScope === "all" && d.is_admin ? "All Branches" : (d.current_branch_name || "Current Branch"));
                $("#shTotalBadge").text("Total Issued: " + fmtRs(sum.total_issued_amount || 0));
                $("#shCountBadge").text(`${sum.count || 0} record(s)`);

                if (lastShItems.length === 0) {
                    $("#shTableBody").html('<tr><td colspan="8" class="text-center py-4 text-muted fst-italic"><i class="bi bi-inbox fs-4 d-block mb-1 opacity-50"></i>No issued referral shares found for this filter.</td></tr>');
                    return;
                }

                $("#shTableBody").html(lastShItems.map(it => {
                    const typeBadge = it.is_doctor
                        ? '<span class="badge bg-info-subtle text-info-emphasis border border-info-subtle" style="font-size:0.65rem;">Doctor</span>'
                        : '<span class="badge bg-secondary-subtle text-dark border" style="font-size:0.65rem;">Non-Dr / Agent</span>';
                    const diffBranchNote = (it.booking_branch_name && it.booking_branch_name !== it.issuing_branch_name)
                        ? `<div class="text-muted" style="font-size:0.68rem;">Booked at: ${esc(it.booking_branch_name)}</div>`
                        : "";
                    return `
                        <tr>
                            <td class="font-monospace text-muted" style="font-size:0.74rem;">${esc(it.issued_at)}</td>
                            <td>
                                <span class="badge bg-light text-dark border font-monospace">#${it.booking_id}</span>
                                <div class="text-muted mt-1" style="font-size:0.70rem;">${esc(it.booking_date)}</div>
                            </td>
                            <td style="max-width:190px;">
                                <div class="fw-bold text-dark">${esc(it.patient_name)}</div>
                                <div class="text-muted" style="font-size:0.70rem;">MR: ${esc(it.mr_no)}</div>
                                <div class="text-muted text-truncate" style="font-size:0.70rem;" title="${esc(it.tests_summary)}">${esc(it.tests_summary)}</div>
                            </td>
                            <td>
                                <div class="fw-semibold text-dark">${esc(it.referred_name)}</div>
                                ${typeBadge}
                            </td>
                            <td class="text-end fw-bold text-success tabular-nums">${fmtRs(it.share_amount)}</td>
                            <td>
                                <div class="fw-semibold text-primary"><i class="bi bi-person-check me-1"></i>${esc(it.issued_by)}</div>
                                <span class="badge bg-primary-subtle text-primary border border-primary-subtle mt-1" style="font-size:0.66rem;">${esc(it.issuing_branch_name)}</span>
                            </td>
                            <td>
                                <div class="fw-semibold text-dark"><i class="bi bi-person me-1 text-muted"></i>${esc(it.booking_created_by)}</div>
                                ${diffBranchNote}
                            </td>
                            <td style="max-width:200px;" class="text-muted text-break" style="font-size:0.74rem;">${esc(it.notes || "-")}</td>
                        </tr>
                    `;
                }).join(""));
            })
            .catch(err => {
                $("#shLoading").addClass("d-none");
                console.error("Failed to load share history:", err);
                $("#shTableBody").html('<tr><td colspan="8" class="text-center py-4 text-danger">Failed to load referral share history.</td></tr>');
            });
    }

    $(document).ready(function () {
        $(document).on("click", "#btnShareHistory", function () {
            const el = document.getElementById("shareHistoryModal");
            if (el) {
                bootstrap.Modal.getOrCreateInstance(el).show();
                loadShareHistory();
            }
        });

        $(document).on("change", "#shDateScope, #shBranchScope", loadShareHistory);
        let shTimer = null;
        $(document).on("input", "#shSearchInput", function () {
            clearTimeout(shTimer);
            shTimer = setTimeout(loadShareHistory, 300);
        });

        $(document).on("click", "#btnExportShareHistoryPDF", function () {
            if (!lastShItems || lastShItems.length === 0) {
                if (typeof showToastMessage === "function") showToastMessage("warning", "No share history rows to export.");
                return;
            }
            const { jsPDF } = window.jspdf;
            const doc = new jsPDF({ orientation: "landscape", unit: "pt", format: "a4" });
            const pw = doc.internal.pageSize.getWidth();
            const safe = v => String(v || "").replace(/→/g, "->").replace(/—/g, "-").replace(/•/g, "|");

            doc.setFillColor(2, 26, 113);
            doc.rect(0, 0, pw, 50, "F");
            doc.setTextColor(255, 255, 255);
            doc.setFontSize(14);
            doc.setFont("helvetica", "bold");
            doc.text("TMC DIAGNOSTIC CENTER -- REFERRAL SHARE ISSUANCE HISTORY", 24, 24);
            doc.setFontSize(8.5);
            doc.setFont("helvetica", "normal");
            doc.setTextColor(219, 234, 254);
            doc.text(`Branch: ${safe($("#shBranchBadge").text())}  |  Records: ${lastShItems.length}  |  Generated: ${new Date().toLocaleString()}`, 24, 40);

            let totalAmt = 0;
            const body = lastShItems.map((it, idx) => {
                totalAmt += Number(it.share_amount || 0);
                return [
                    idx + 1,
                    safe(it.issued_at),
                    `#${it.booking_id}
${safe(it.booking_date)}`,
                    `${safe(it.patient_name)}
MR: ${safe(it.mr_no)}
${safe(it.tests_summary)}`,
                    safe(it.referred_name),
                    `Rs. ${Number(it.share_amount || 0).toLocaleString()}`,
                    `${safe(it.issued_by)}
(${safe(it.issuing_branch_name)})`,
                    `${safe(it.booking_created_by)}
(${safe(it.booking_branch_name)})`,
                    safe(it.notes || "-")
                ];
            });

            doc.autoTable({
                startY: 62,
                head: [["S.No", "Issued At", "Booking #", "Patient & Tests", "Issued To", "Amount", "Issued By", "Original Booking By", "Notes"]],
                body: body,
                foot: [[
                    { content: `TOTAL ISSUED (${lastShItems.length} shares)`, colSpan: 5, styles: { halign: "right", fontStyle: "bold" } },
                    `Rs. ${totalAmt.toLocaleString()}`,
                    "",
                    "",
                    ""
                ]],
                theme: "grid",
                headStyles: { fillColor: [2, 26, 113], textColor: 255, fontSize: 7.8 },
                bodyStyles: { fontSize: 7.0, textColor: 40 },
                footStyles: { fillColor: [226, 232, 240], textColor: [15, 23, 42], fontStyle: "bold", fontSize: 8 },
                margin: { left: 20, right: 20 }
            });

            doc.save(`TMC_Referral_Share_History_${new Date().toISOString().split("T")[0]}.pdf`);
        });
    });
})();
