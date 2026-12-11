$(document).ready(function () {
    const bookingId = $("#original_booking_id").val();
    let originalHeldCash = 0;
    let originBranchId = null;
    let originalTests = [];   // populated from the booking's own details — read-only display

    function fmtRs(val) {
        const num = parseFloat(val || 0) || 0;
        return `Rs. ${num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    // --- 1. INITIALIZATION ---
    loadBranches();
    fetchOriginalBookingDetails();

    // --- 2. FETCH ORIGINAL BOOKING ---
    // We call two endpoints:
    //   /booking/details/<id>   → patient name, mr_no, branch_id, paid_amount
    //   /booking/test-booking/<id> → test list (tests[]) and net_receivable
    function fetchOriginalBookingDetails() {
        myshowLoader();
        Promise.all([
            axios.get(`${baseUrl}/booking/details/${bookingId}`),
            axios.get(`${baseUrl}/booking/test-booking/${bookingId}`)
        ])
            .then(([detailsRes, bookingRes]) => {
                const meta = detailsRes.data.booking || {};
                const booking = bookingRes.data || {};
                const fin = booking.financials || {};

                const dispId = booking.display_booking_id || meta.booking_id || bookingId;
                $("#lbl_booking_id").text(`#${dispId}`);
                $("#lbl_patient_name").text(meta.patient_name || booking.patient_name || "--");
                $("#lbl_mr_no").text(meta.mr_no || booking.mr_no || "--");
                $("#lbl_origin_branch").text(meta.branch_name || (booking.branch && booking.branch.name) || "--");

                originBranchId = meta.branch_id;
                const grossTotal = parseFloat(fin.gross_total ?? 0) || 0;
                const discountVal = parseFloat(fin.discount_value ?? 0) || 0;
                const netTotal = parseFloat(fin.net_payable ?? 0) || 0;
                originalHeldCash = parseFloat(fin.received ?? meta.paid_amount ?? 0) || 0;
                const remainingDue = parseFloat(fin.balance ?? Math.max(0, netTotal - originalHeldCash)) || 0;

                $("#summary_gross_total").text(fmtRs(grossTotal));
                $("#summary_discount").text(fmtRs(discountVal));
                $("#summary_new_total").text(fmtRs(netTotal));
                $("#summary_held_cash").text(fmtRs(originalHeldCash));
                $("#summary_due_amount")
                    .text(fmtRs(remainingDue))
                    .toggleClass("text-danger", remainingDue > 0)
                    .toggleClass("text-success", remainingDue <= 0);

                const tests = booking.tests || [];
                originalTests = tests;
                renderOriginalTests(tests);

                // Now that we have originBranchId, filter the branches dropdown
                filterOriginBranch();
            })
            .catch(err => {
                showToastMessage("error", "Failed to load original booking details.");
                console.error(err);
            })
            .finally(() => myhideLoader());
    }

    function renderOriginalTests(tests) {
        let html = "";
        if (!tests || tests.length === 0) {
            html = `<tr><td colspan="3" class="text-center text-muted small py-3">No tests found.</td></tr>`;
        } else {
            tests.forEach(t => {
                html += `
                    <tr>
                        <td class="align-middle">${t.test_name || `Test #${t.id}`}</td>
                        <td class="text-end align-middle fw-semibold">${fmtRs(t.amount)}</td>
                        <td class="text-center align-middle">
                            <span class="badge ${t.film_issued ? 'bg-success' : 'bg-secondary'}">
                                ${t.film_issued ? 'Issued' : 'Pending'}
                            </span>
                        </td>
                    </tr>`;
            });
        }
        $("#originalTestsBody").html(html);
    }

    // --- 3. FETCH TARGET BRANCHES ---
    function loadBranches() {
        axios.get(`${baseUrl}/admin/branch/list`)
            .then(res => {
                window._allBranches = Array.isArray(res.data) ? res.data : (res.data && res.data.data ? res.data.data : []);
                filterOriginBranch();
            })
            .catch(err => console.error("Error loading branches", err));
    }

    function filterOriginBranch() {
        let branchData = window._allBranches || [];
        let options = '<option value="">-- Choose Branch --</option>';
        branchData.forEach(b => {
            const bName = b.branch_name || b.name || `Branch #${b.id}`;
            if (b.id != originBranchId) {
                options += `<option value="${b.id}">${bName}</option>`;
            }
        });
        $("#target_branch_id").html(options);
    }

    // --- 4. FETCH DOCTORS FOR SELECTED BRANCH (only assignee, no tests) ---
    $("#target_branch_id").on("change", function () {
        let t_branch_id = $(this).val();

        if (!t_branch_id) {
            $("#target_assignee").html('<option value="">-- Select Branch First --</option>').prop("disabled", true);
            return;
        }

        myshowLoader();
        axios.get(`${baseUrl}/users/user/staff/${t_branch_id}`)
            .then(res => {
                let staffData = res.data.data || res.data;
                let staffOptions = '<option value="">-- No Assignment / Select Staff --</option>';
                staffData.forEach(staff => {
                    staffOptions += `<option value="${staff.id}">${staff.name}</option>`;
                });
                $("#target_assignee").html(staffOptions).prop("disabled", false);
            })
            .catch(err => {
                console.error("Error fetching branch staff:", err);
                showToastMessage("error", "Failed to load branch staff.");
            })
            .finally(() => myhideLoader());
    });

    // --- 5. FINANCIAL SUMMARY ---
    function calculateFinancials() {
        // Due is always 0 for transfers since net_receivable is preserved
        // (patient owes any remaining due at target, origin holds the cash paid)
        let due = 0;
        $("#summary_due_amount").text(`Rs. ${due.toFixed(2)}`);
        return due;
    }

    // --- 6. SUBMIT TRANSFER ---
    $("#btnExecuteTransfer").on("click", function () {
        let targetBranch = $("#target_branch_id").val();
        let targetAssignee = $("#target_assignee").val() || null;
        let reason = $("#transfer_reason").val().trim();

        if (!targetBranch) return showToastMessage("error", "Please select a target branch.");
        if (!reason) return showToastMessage("error", "Transfer reason is required for auditing.");

        // Tests are auto-copied server-side from original TestBookingDetails
        let payload = {
            booking_id: parseInt(bookingId),
            target_branch_id: parseInt(targetBranch),
            due_amount: 0,   // financials preserved from original booking
            reason: reason,
            assigned_to: targetAssignee
        };

        if (confirm(`Are you sure you want to transfer this booking to the selected branch?\n\nAll ${originalTests.length} test(s) will be automatically copied.`)) {
            myshowLoader();
            axios.post(`${baseUrl}/booking/transfer-rebook`, payload)
                .then(res => {
                    Swal.fire("Transferred!", res.data.message, "success").then(() => {
                        window.location.href = `${baseUrl}/booking/transfers`;
                    });
                })
                .catch(err => {
                    let msg = err.response?.data?.error || "Transfer failed.";
                    showToastMessage("error", msg);
                })
                .finally(() => myhideLoader());
        }
    });
});