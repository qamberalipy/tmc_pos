$(document).ready(function () {
    // ---------------------------------------------------------
    // 1. INITIALIZATION & SETUP (Lab Day Aware: 08:00 AM -> 04:00 AM+1)
    // ---------------------------------------------------------
    const toDate = typeof getGlobalLabDate === "function" ? getGlobalLabDate(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; })();
    const fromDate = typeof getGlobalLabDate === "function" ? getGlobalLabDate(-30) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); d.setDate(d.getDate() - 30); return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`; })();

    $("#from_date").val(fromDate);
    $("#to_date").val(toDate);

    window.selectedBookingIds = new Set();
    window.bookingsMap = {}; // <--- NEW: Initialize Map

    // Load Data
    getAllTestBookings();
    loadShareProviders(); 

    // ---------------------------------------------------------
    // 2. EVENT LISTENERS
    // ---------------------------------------------------------

    $("#searchBtn").on("click", function () { getAllTestBookings(); });

    // Admin-only Per Page & Sort Order controls
    $(document).on("change", "#adminPerPageSelect", function () {
        if (typeof userRole === "undefined" || userRole !== "admin") return;
        const newLen = parseInt($(this).val(), 10);
        if ($.fn.DataTable.isDataTable("#testReg_table") && !isNaN(newLen)) {
            $("#testReg_table").DataTable().page.len(newLen).draw(false);
        } else {
            renderTestBookingsTable();
        }
    });

    $(document).on("change", "#adminSortOrderSelect", function () {
        if (typeof userRole === "undefined" || userRole !== "admin") return;
        renderTestBookingsTable();
    });

    // Save Comment
    $("#saveCommentBtn").on("click", function () {
        let bookingId = $(this).data("booking-id");
        let commentText = $("#newComment").val().trim();
        if (!commentText) return showToastMessage("error", "Please enter a comment.");

        myshowLoader();
        axios.post(baseUrl + "/booking/comments/" + bookingId, { comment: commentText })
            .then(res => {
                let existingComments = $("#commentsHistory").data("comments") || [];
                existingComments.unshift(res.data.data);
                $("#commentsHistory").data("comments", existingComments);
                loadComments(existingComments);
                $("#newComment").val("");
            })
            .catch(err => handleAxiosError(err))
            .finally(() => myhideLoader());
    });

    // Save Film Edit
    $("#SaveEditfilms").off("click").on("click", function () {
        const bookingId = parseInt($("#bookingIdInput").val());
        const testId = $("#testIdSelect").val();
        const currentTestFilms = Number($("#currentFilmsInput").val()) || 0;
        const addedFilms = Number($("#changedFilmsInput").val()) || 0;
        const filmsUnderTest = currentTestFilms + addedFilms;
        const totalNewFilmsUsed = Number($("#totalFilmsUsedInput").val());

        const payload = {
            booking_id: bookingId,
            test_id: parseInt(testId),
            films_under_test: filmsUnderTest,
            total_new_films_used: totalNewFilmsUsed,
            usage_type: $("#causeSelect").val(),
            reason: $("#reasonInput").val().trim()
        };

        if (!payload.test_id) return showToastMessage("error", "Please select a test.");
        if (addedFilms <= 0) return showToastMessage("error", "Please enter a valid number of films.");
        if (!payload.reason) return showToastMessage("error", "Reason is required.");

        myshowLoader();
        axios.post(baseUrl + "/booking/films/", payload)
            .then(res => {
                showToastMessage("success", "Film usage updated!");
                $("#filmsModal").modal("hide");
                getAllTestBookings();
            })
            .catch(err => handleAxiosError(err))
            .finally(() => myhideLoader());
    });

    // ---------------------------------------------------------
    // BULK ASSIGN BOOKINGS TO DOCTOR
    // ---------------------------------------------------------
    $("#selectAllBookings").on("change", function () {
        const isChecked = $(this).is(":checked");
        const $activeChks = $(".chk-booking:not(:disabled)");
        $activeChks.prop("checked", isChecked);
        if (isChecked) {
            $activeChks.each(function () {
                const bId = String($(this).val());
                const bData = window.bookingsMap[bId];
                if (!bData || (!bData.is_appointment && !bData.is_transferred_out)) {
                    window.selectedBookingIds.add(bId);
                }
            });
        } else {
            window.selectedBookingIds.clear();
        }
        updateBulkButtonState();
    });

    $("#testReg_table").on("change", ".chk-booking", function () {
        const id = String($(this).val());
        const bData = window.bookingsMap[id];
        if (bData && bData.is_appointment) {
            $(this).prop("checked", false);
            window.selectedBookingIds.delete(id);
            showToastMessage("warning", "Appointments cannot be assigned to a doctor.");
            updateBulkButtonState();
            return;
        }
        if (bData && bData.is_transferred_out) {
            $(this).prop("checked", false);
            window.selectedBookingIds.delete(id);
            showToastMessage("warning", "Transferred-out bookings are assigned at the destination branch.");
            updateBulkButtonState();
            return;
        }
        if ($(this).is(":checked")) {
            window.selectedBookingIds.add(id);
        } else {
            window.selectedBookingIds.delete(id);
            $("#selectAllBookings").prop("checked", false);
        }
        updateBulkButtonState();
    });

    $("#btnBulkAssign").on("click", function () {
        if (window.selectedBookingIds.size === 0) return;

        let skippedApptCount = 0;
        window.selectedBookingIds.forEach(function (bId) {
            const bData = window.bookingsMap[bId];
            if (bData && (bData.is_appointment || bData.is_transferred_out)) {
                window.selectedBookingIds.delete(bId);
                $(`.chk-booking[value="${bId}"]`).prop("checked", false);
                skippedApptCount++;
            }
        });
        if (skippedApptCount > 0) {
            showToastMessage("warning", `${skippedApptCount} booking(s) skipped (cannot be assigned to a doctor here).`);
            updateBulkButtonState();
        }
        if (window.selectedBookingIds.size === 0) return;

        $("#modalSelectedCount").text(window.selectedBookingIds.size);
        const escAssign = (v) => String(v == null ? "" : v)
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
        let selListHtml = "";
        window.selectedBookingIds.forEach(function (bId) {
            const bk = window.bookingsMap[bId] || {};
            const dispId = bk.display_booking_id || bId;
            const pName = bk.patient_name || "Patient";
            const tDate = bk.date_formatted || bk.date || "-";
            const pendingCnt = (bk.test_booking_details || []).filter(t => !t.film_issued).length;
            const warnTag = (bk.is_appointment || bk.is_transferred_out)
                ? '<span class="badge bg-warning text-dark ms-1">Skipped</span>'
                : (pendingCnt === 0 ? '<span class="badge bg-secondary ms-1">No Pending Tests</span>' : '');
            selListHtml += `
                <div class="d-flex justify-content-between align-items-center py-1 px-2 border-bottom small">
                    <div>
                        <span class="badge bg-primary-subtle text-primary border border-primary-subtle me-1">#${escAssign(dispId)}</span>
                        <strong class="text-dark">${escAssign(pName)}</strong>${warnTag}
                    </div>
                    <span class="text-muted text-nowrap" style="font-size:0.75rem;">${escAssign(tDate)}</span>
                </div>`;
        });
        $("#assignSelectedList").html(selListHtml || '<div class="text-muted small text-center py-2">No bookings selected.</div>');

        $("#doctorSelectDropdown").html('<option value="" selected disabled>Loading Doctors...</option>');
        $("#assignDoctorModal").modal("show");

        axios.get(baseUrl + "/users/get_all_doctors")
            .then(res => {
                let options = `<option value="" selected disabled>-- Select Doctor --</option>`;
                (res.data || []).forEach(dr => {
                    options += `<option value="${dr.id}">${dr.name}</option>`;
                });
                $("#doctorSelectDropdown").html(options);
            })
            .catch(err => handleAxiosError(err));
    });

    $("#btnConfirmAssignment").on("click", function () {
        const $btn = $(this);
        if ($btn.prop("disabled")) return;
        const doctorId = $("#doctorSelectDropdown").val();
        if (!doctorId) return showToastMessage("error", "Please select a doctor.");
        const doctorName = $("#doctorSelectDropdown option:selected").text() || "Doctor";

        const bookingDetails = [];
        const sentCases = [];
        let hasIssuedSkipped = false;
        let hasApptSkipped = false;

        window.selectedBookingIds.forEach(function (bId) {
            const bookingData = window.bookingsMap[bId];
            if (bookingData && (bookingData.is_appointment || bookingData.is_transferred_out)) {
                hasApptSkipped = true;
                return;
            }
            if (bookingData && bookingData.test_booking_details) {
                const pendingTests = bookingData.test_booking_details.filter(t => !t.film_issued);
                if (pendingTests.length > 0) {
                    bookingDetails.push({
                        booking_id: bId,
                        test_ids: pendingTests.map(t => t.id)
                    });
                    sentCases.push({
                        display_id: bookingData.display_booking_id || bId,
                        patient_name: bookingData.patient_name || "Patient",
                        test_date: bookingData.date_formatted || bookingData.date || "-",
                        tests_summary: pendingTests.map(t => t.test_name).filter(Boolean).join(", ")
                    });
                } else {
                    hasIssuedSkipped = true;
                }
            }
        });

        if (hasApptSkipped) {
            showToastMessage("warning", "Appointment or transferred-out booking(s) skipped.");
        }
        if (bookingDetails.length === 0) {
            showToastMessage("warning", "None of the selected bookings have PENDING tests to assign.");
            return;
        }

        $btn.prop("disabled", true).text("Assigning...");
        myshowLoader();
        axios.post(baseUrl + "/reports/assign-bookings", { doctor_id: doctorId, bookings: bookingDetails })
            .then(res => {
                let msg = res.data?.message || "Bookings assigned successfully!";
                if (hasIssuedSkipped && !msg.includes("skipped")) msg += " (Issued tests were skipped)";
                showToastMessage("success", msg);

                $("#assignDoctorModal").modal("hide");
                window.selectedBookingIds.clear();
                updateBulkButtonState();
                $("#selectAllBookings").prop("checked", false);
                getAllTestBookings();

                const escSent = (v) => String(v == null ? "" : v)
                    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
                $("#assignSentCount").text(sentCases.length);
                $("#assignSentDoctorName").text(doctorName);
                const rowsHtml = sentCases.map(sc => `
                    <tr>
                        <td><span class="badge bg-primary-subtle text-primary border border-primary-subtle">#${escSent(sc.display_id)}</span></td>
                        <td>
                            <div class="fw-bold text-dark">${escSent(sc.patient_name)}</div>
                            ${sc.tests_summary ? `<div class="text-muted" style="font-size:0.72rem;">${escSent(sc.tests_summary)}</div>` : ''}
                        </td>
                        <td class="text-nowrap text-muted">${escSent(sc.test_date)}</td>
                    </tr>
                `).join("");
                $("#assignSentTableBody").html(rowsHtml);

                const skippedNotes = [];
                if (hasApptSkipped) skippedNotes.push("Appointment or transferred-out bookings were skipped.");
                if (hasIssuedSkipped) skippedNotes.push("Tests already marked as Issued were skipped.");
                if (skippedNotes.length) {
                    $("#assignSentSkippedNote").text(skippedNotes.join(" ")).removeClass("d-none");
                } else {
                    $("#assignSentSkippedNote").addClass("d-none").text("");
                }
                $("#assignSentSummaryModal").modal("show");
            })
            .catch(err => handleAxiosError(err))
            .finally(() => {
                $btn.prop("disabled", false).text("Assign Now");
                myhideLoader();
            });
    });

    // Save Referral Share Update
    $("#btnSaveShareUpdate").on("click", function () {
        let bookingId = $("#shareUpdateBookingId").val();
        let newProviderId = $("#shareProviderSelect").val(); 

        if (!bookingId) return;
        let $btn = $(this);
        let originalText = $btn.text();
        $btn.prop("disabled", true).text("Updating...");

        axios.post(baseUrl + "/booking/update-share-provider", {
            booking_id: bookingId,
            new_referred_id: newProviderId
        })
            .then(res => {
                showToastMessage("success", "Share provider updated successfully!");
                $("#updateShareModal").modal("hide");
                getAllTestBookings();
            })
            .catch(err => {
                let msg = err.response?.data?.error || "Failed to update share.";
                showToastMessage("error", msg);
            })
            .finally(() => {
                $btn.prop("disabled", false).text(originalText);
            });
    });

    // Searchable Bootstrap Dropdown wrapper for hidden <select>
    function initSearchableSelect(selectSel, btnSel, searchSel, listSel, placeholder) {
        const $sel = $(selectSel);
        const $btn = $(btnSel);
        const $search = $(searchSel);
        const $list = $(listSel);
        if (!$sel.length || !$btn.length || !$list.length) return;

        function syncLabel() {
            const val = String($sel.val() || "");
            const txt = val ? ($sel.find("option:selected").text() || placeholder) : placeholder;
            $btn.text(txt);
        }

        function renderOptions(filterText) {
            const q = String(filterText || "").trim().toLowerCase();
            const curVal = String($sel.val() || "");
            $list.empty();

            let matchCount = 0;
            $sel.children().each(function () {
                const tag = (this.tagName || "").toUpperCase();
                if (tag === "OPTGROUP") {
                    const grpLabel = $(this).attr("label") || "";
                    const $opts = $(this).children("option").filter(function () {
                        return !q || $(this).text().toLowerCase().includes(q);
                    });
                    if ($opts.length) {
                        $list.append($('<div class="searchable-select-group"></div>').text(grpLabel));
                        $opts.each(function () {
                            const v = String($(this).val() || "");
                            const t = $(this).text();
                            const activeCls = (v === curVal && v !== "") ? " active" : "";
                            const $item = $(`<button type="button" class="dropdown-item searchable-select-item${activeCls}"></button>`).text(t).attr("data-val", v);
                            $list.append($item);
                            matchCount++;
                        });
                    }
                } else if (tag === "OPTION") {
                    const v = String($(this).val() || "");
                    const t = $(this).text();
                    if (!q || t.toLowerCase().includes(q)) {
                        const activeCls = (v === curVal && v !== "") ? " active" : "";
                        const $item = $(`<button type="button" class="dropdown-item searchable-select-item${activeCls}"></button>`).text(t).attr("data-val", v);
                        $list.append($item);
                        matchCount++;
                    }
                }
            });

            if (matchCount === 0) {
                $list.append('<div class="px-3 py-2 text-muted small fst-italic">No matching results</div>');
            }
        }

        $sel.off("sync-searchable").on("sync-searchable", function () {
            syncLabel();
            renderOptions($search.val());
        });

        $search.off("input.searchable").on("input.searchable", function () {
            renderOptions($(this).val());
        });

        $search.off("click.searchable").on("click.searchable", function (e) {
            e.stopPropagation();
        });

        $btn.parent().off("shown.bs.dropdown.searchable").on("shown.bs.dropdown.searchable", function () {
            $search.val("");
            renderOptions("");
            setTimeout(() => $search.trigger("focus"), 20);
        });

        $list.off("click.searchable", ".searchable-select-item").on("click.searchable", ".searchable-select-item", function () {
            const val = $(this).attr("data-val") || "";
            $sel.val(val).trigger("change");
            syncLabel();
            if (typeof bootstrap !== "undefined" && bootstrap.Dropdown) {
                const inst = bootstrap.Dropdown.getInstance($btn[0]);
                if (inst) inst.hide();
            }
        });

        syncLabel();
        renderOptions("");
    }

    initSearchableSelect("#staffNonDrSelect", "#staffNonDrBtn", "#staffNonDrSearch", "#staffNonDrList", "-- Select Non-Doctor / Agent --");
    initSearchableSelect("#issueShareProviderSelect", "#issueShareProviderBtn", "#issueShareProviderSearch", "#issueShareProviderList", "-- Select Provider --");

    // Staff 2-button recipient toggle in Issue Referral Share modal
    function setStaffShareMode(mode) {
        const isDr = mode === "dr";
        $("#staffShareMode").val(isDr ? "dr" : "nondr");
        $("#btnShareModeDr")
            .toggleClass("btn-primary", isDr)
            .toggleClass("btn-outline-primary", !isDr);
        $("#btnShareModeNonDr")
            .toggleClass("btn-success", !isDr)
            .toggleClass("btn-outline-success", isDr);
        $("#staffLockedDoctorBox").toggleClass("d-none", !isDr);
        $("#staffNonDrBox").toggleClass("d-none", isDr);
    }
    window.setStaffShareMode = setStaffShareMode;

    $("#btnShareModeDr").on("click", function () {
        if ($(this).prop("disabled")) return;
        setStaffShareMode("dr");
    });
    $("#btnShareModeNonDr").on("click", function () {
        setStaffShareMode("nondr");
    });

    // Confirm Issue Referral Share (Dual Share / Commission Expense)
    $("#btnConfirmIssueShare").on("click", function () {
        let bookingId = $("#issueShareBookingId").val();
        let shareAmount = parseFloat($("#issueShareAmountInput").val());
        const isStaffUser = (typeof userRole !== "undefined" && String(userRole).toLowerCase() === "staff");
        let providerId = "";
        if (isStaffUser) {
            if ($("#staffShareMode").val() === "dr") {
                providerId = $("#staffLockedDoctorId").val();
                if (!providerId) {
                    showToastMessage("error", "This booking has no Referring Doctor. Please select Non-Doctor / Agent.");
                    return;
                }
            } else {
                providerId = $("#staffNonDrSelect").val();
                if (!providerId) {
                    showToastMessage("error", "Please select a Non-Doctor / Agent.");
                    return;
                }
            }
        } else {
            providerId = $("#issueShareProviderSelect").val();
        }
        let notes = $("#issueShareNotesInput").val().trim();

        if (!bookingId) {
            showToastMessage("error", "Invalid booking ID.");
            return;
        }
        if (isNaN(shareAmount) || shareAmount <= 0) {
            showToastMessage("error", "Please enter a valid share amount greater than 0.");
            return;
        }

        let $btn = $(this);
        let origText = $btn.text();
        $btn.prop("disabled", true).text("Issuing...");

        axios.post(`${baseUrl}/booking/issue-share/${bookingId}`, {
            share_amount: shareAmount,
            provider_id: providerId ? parseInt(providerId) : null,
            description: notes || null
        })
        .then(res => {
            showToastMessage("success", res.data?.message || "Referral share issued successfully!");
            $("#issueShareModal").modal("hide");
            getAllTestBookings();
        })
        .catch(err => {
            let msg = err.response?.data?.error || err.message || "Failed to issue referral share.";
            showToastMessage("error", msg);
        })
        .finally(() => {
            $btn.prop("disabled", false).text(origText);
        });
    });


    // ---------------------------------------------------------
    // 3b. ADMIN-ONLY PERMANENT QUIET DELETE (No Refund Expense)
    // ---------------------------------------------------------
    $(document).on("click", ".admin-delete-booking", async function () {
        if (typeof userRole === "undefined" || userRole !== "admin") return;

        const bookingId = $(this).data("id");
        const bk = (window.bookingsMap && window.bookingsMap[bookingId]) || {};
        const patientName = bk.patient_name || `Booking #${bookingId}`;
        const mrNo = bk.mr_no || "—";
        const totalAmt = Number(bk.total_amount || 0).toLocaleString();
        const paidAmt = Number(bk.paid_amount || 0).toLocaleString();
        const dueAmt = Number(bk.due_amount || 0).toLocaleString();
        const trWarn = (bk.is_transferred_out || bk.is_transferred_in)
            ? `<div class="alert alert-warning py-1 px-2 mb-2 small text-start"><i class="bi bi-arrow-left-right me-1"></i><strong>Transferred Case:</strong> Both linked branch booking records will be deleted together.</div>`
            : "";

        const result = await Swal.fire({
            icon: "warning",
            title: `Permanently Delete Booking #${bookingId}?`,
            html: `
                <div class="text-start small">
                    <div class="p-2 rounded border bg-light mb-2">
                        <div><strong>Patient:</strong> ${patientName} <span class="text-muted">(${mrNo})</span></div>
                        <div class="mt-1">
                            <strong>Total:</strong> Rs. ${totalAmt} &nbsp;|&nbsp;
                            <strong class="text-success">Paid:</strong> Rs. ${paidAmt} &nbsp;|&nbsp;
                            <strong class="text-danger">Due:</strong> Rs. ${dueAmt}
                        </div>
                    </div>
                    ${trWarn}
                    <div class="alert alert-danger py-2 px-2 mb-2" style="font-size:0.78rem;">
                        <i class="bi bi-exclamation-triangle-fill me-1"></i>
                        <strong>Quiet Removal:</strong> This completely removes the booking, all dues, referral cuts/shares, film usage, and <strong>quietly removes the cash/online payments from that day</strong> (no refund expense will be logged). A permanent audit log will be saved in <strong>All Case Statuses &rarr; Deleted Entries</strong>.
                    </div>
                    <label class="form-label fw-bold mb-1" for="swalDeleteReason">Reason for Deletion <span class="text-danger">*</span></label>
                    <textarea id="swalDeleteReason" class="form-control form-control-sm" rows="3" placeholder="Enter exact reason for deleting this entry (e.g., duplicate entry, wrong patient booked, test entry)..."></textarea>
                </div>
            `,
            showCancelButton: true,
            confirmButtonColor: "#b91c1c",
            cancelButtonColor: "#64748b",
            confirmButtonText: '<i class="bi bi-trash3-fill me-1"></i>Yes, Permanently Delete',
            cancelButtonText: "Cancel",
            focusConfirm: false,
            preConfirm: () => {
                const reason = (document.getElementById("swalDeleteReason")?.value || "").trim();
                if (!reason) {
                    Swal.showValidationMessage("Please enter a reason for deleting this booking.");
                    return false;
                }
                return { reason };
            }
        });

        if (!result.isConfirmed || !result.value) return;

        try {
            const res = await axios.post(`${baseUrl}/booking/admin-delete/${bookingId}`, {
                reason: result.value.reason
            });
            showToastMessage("success", res.data?.message || `Booking #${bookingId} permanently deleted.`);
            if (window.selectedBookingIds) {
                window.selectedBookingIds.delete(String(bookingId));
            }
            getAllTestBookings();
        } catch (err) {
            const msg = err.response?.data?.error || err.message || "Failed to delete booking.";
            Swal.fire({
                icon: "error",
                title: "Delete Failed",
                text: msg,
                confirmButtonColor: "#b91c1c"
            });
        }
    });

    // ---------------------------------------------------------
    // 3. REFUND LOGIC (NEW)
    // ---------------------------------------------------------
// ---------------------------------------------------------
    // 3. REFUND LOGIC (UPDATED)
    // ---------------------------------------------------------
    $(document).on("click", ".refund-booking", async function() {
        let bookingId = $(this).data("id");
        let bookingData = window.bookingsMap[bookingId] || {};
        
        // --- 1. Check if Case is Assigned to Radiologist (REFUND NOT ALLOWED) ---
        let isAssigned = Boolean(bookingData.sent_to_doctor || bookingData.is_assigned_to_doctor || bookingData.destination_is_assigned);
        if (isAssigned) {
            Swal.fire({
                icon: 'error',
                title: 'Refund Blocked',
                html: '<div class="text-start py-2"><b>Refund Not Possible:</b><br><br>This case has already been <b>assigned to a radiologist for reporting</b>.<br><br><span class="text-danger small"><i class="bi bi-shield-x me-1"></i>Cases under active radiologist evaluation cannot be refunded or cancelled.</span></div>',
                confirmButtonColor: "#d33"
            });
            return;
        }

        // --- 2. Check for Issued Tests (Only for active local tests) ---
        if (!bookingData.is_transferred_out && bookingData.test_booking_details) {
            let hasIssuedTests = bookingData.test_booking_details.some(t => t.film_issued === true);
            if (hasIssuedTests) {
                Swal.fire({
                    icon: 'error',
                    title: 'Cannot Refund',
                    text: 'This booking contains ISSUED tests. Please revert the test status to "Pending" before refunding.',
                    confirmButtonColor: "#d33"
                });
                return;
            }
        }

        let patientName = bookingData.patient_name || "Patient";
        let mrNo = bookingData.mr_no || "—";
        let isTrOut = Boolean(bookingData.is_transferred_out);
        let isTrIn = Boolean(bookingData.is_transferred_in);

        let origCash = parseFloat(bookingData.origin_cash_held ?? bookingData.transferred_cash_held ?? 0) || 0;
        let destCash = parseFloat(bookingData.dest_cash_collected ?? 0) || 0;
        let paidVal = (isTrOut || isTrIn)
            ? (origCash + destCash)
            : (parseFloat(bookingData.paid_amount ?? bookingData.received ?? 0) || 0);
        let paidAmount = paidVal.toLocaleString(undefined, {minimumFractionDigits: 2});

        const origPayType = String(bookingData.payment_type || bookingData.origin_payment_type || "Cash").toLowerCase();
        const showRefundMethodSelect = (!isTrOut && !isTrIn && paidVal > 0 && !origPayType.includes("cash"));
        const refundMethodHtml = showRefundMethodSelect ? `
                <div class="mb-3 text-start">
                    <label class="form-label small fw-bold text-dark mb-1">
                        Refund Payout Method <span class="text-danger">*</span>
                    </label>
                    <select id="swalRefundMethod" class="form-select form-select-sm">
                        <option value="Online" selected>Online / Bank Account (returned via bank)</option>
                        <option value="Cash">Cash from Counter Drawer (on the spot)</option>
                    </select>
                    <div class="form-text text-muted" style="font-size: 0.72rem;">
                        <i class="bi bi-bank me-1 text-info"></i>Same-day <strong>Online</strong> refunds void cleanly; <strong>Cash</strong> from counter records a Cash Refund expense so your drawer stays balanced.
                    </div>
                </div>` : '';

        let transferContextHtml = "";
        if (isTrOut || isTrIn) {
            let curBr = shortBranchName(bookingData.branch, "This Branch");
            let partnerBr = isTrOut
                ? shortBranchName(bookingData.to_branch_name, "Other Branch")
                : shortBranchName(bookingData.from_branch_name, "Booking Branch");
            let origLabel = isTrOut ? curBr : partnerBr;
            let destLabel = isTrOut ? partnerBr : curBr;
            let origParts = [];
            if (origCash > 0) origParts.push(`${origLabel}: Rs. ${origCash.toLocaleString()}`);
            if (destCash > 0) origParts.push(`${destLabel}: Rs. ${destCash.toLocaleString()}`);
            let breakdownTxt = origParts.length > 0 ? `<br><strong>Original Cash Collected:</strong> ${origParts.join(' + ')}` : '';

            transferContextHtml = `
            <div class="alert alert-warning py-1 px-2 small mb-2 border-warning">
                <i class="bi bi-arrow-left-right me-1"></i><strong>Transferred Case Refund:</strong> Full refund of <strong>Rs. ${paidVal.toLocaleString()}</strong> will be recorded as a cash expense from <strong>${curBr}</strong> (this branch's drawer), and both linked branch entries will be cancelled.${breakdownTxt}
            </div>`;
        }

        let modalHtml = `
            <div class="text-start">
                ${transferContextHtml}

                <div class="bg-light p-2 rounded border mb-3 small">
                    <div class="d-flex justify-content-between mb-1">
                        <span class="text-muted">Patient:</span>
                        <span class="fw-bold text-dark">${patientName} (MR: ${mrNo})</span>
                    </div>
                    <div class="d-flex justify-content-between">
                        <span class="text-muted">Refund Amount:</span>
                        <span class="fw-bold text-danger fs-6">Rs. ${paidAmount}</span>
                    </div>
                </div>

                ${refundMethodHtml}

                <div class="mb-2 text-start">
                    <label class="form-label small fw-bold text-dark mb-1">Reason for Refund <span class="text-danger">*</span></label>
                    <textarea id="swalRefundReason" class="form-control form-control-sm" rows="2" placeholder="Explain the reason for this refund..."></textarea>
                </div>

                <div class="text-muted" style="font-size: 0.72rem;">
                    <i class="bi bi-journal-text me-1 text-primary"></i>Refund will be processed immediately and sent to Admin Portal for review.
                </div>
            </div>
        `;

        Swal.fire({
            title: `<span class="text-danger"><i class="bi bi-arrow-counterclockwise me-1"></i>Process Refund</span>`,
            html: modalHtml,
            showCancelButton: true,
            confirmButtonColor: "#dc3545",
            cancelButtonColor: "#6c757d",
            confirmButtonText: '<i class="bi bi-arrow-counterclockwise me-1"></i>Confirm &amp; Process Refund',
            cancelButtonText: 'Cancel',
            focusConfirm: false,
            showLoaderOnConfirm: true,
            didOpen: () => {
                setTimeout(() => {
                    const rsn = document.getElementById("swalRefundReason");
                    if (rsn) rsn.focus();
                }, 150);
            },
            preConfirm: () => {
                const reason = document.getElementById("swalRefundReason").value.trim();
                const refundMethod = document.getElementById("swalRefundMethod") ? document.getElementById("swalRefundMethod").value : "Cash";

                if (!reason) {
                    Swal.showValidationMessage("Please provide a reason for the refund.");
                    return false;
                }

                return axios.post(`${baseUrl}/booking/refund/${bookingId}`, {
                    reason: reason,
                    refund_method: refundMethod
                })
                .then(response => response.data)
                .catch(error => {
                    let errMsg = error.response?.data?.error || error.message || "Failed to process refund.";
                    Swal.showValidationMessage(errMsg);
                });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((result) => {
            if (result.isConfirmed && result.value) {
                const v = result.value;
                if (typeof window.showLocalInstantRefundBanner === "function") {
                    window.showLocalInstantRefundBanner({
                        booking_id: bookingId,
                        patient_name: patientName,
                        mr_no: mrNo,
                        refund_amount: paidVal
                    });
                }
                Swal.fire({
                    icon: 'success',
                    title: 'Refund Completed',
                    text: v.message || 'Booking refunded successfully.',
                    timer: 2800,
                    showConfirmButton: false
                });
                getAllTestBookings();
                if (typeof refreshRefundHistoryBadge === "function") refreshRefundHistoryBadge();
                if (typeof pollRemoteRefundNotifications === "function") pollRemoteRefundNotifications();
            }
        });
    });

    // Recall / Send Back Transfer Action
    $(document).on("click", ".recall-transfer-btn", function (e) {
        e.preventDefault();
        const bookingId = $(this).data("id");
        const dir = $(this).data("dir") || "recall";
        const isSendBack = dir === "sendback";
        const actionTitle = isSendBack ? "Send Back to Origin Branch?" : "Recall Transfer Back to This Branch?";
        const actionBtn = isSendBack ? "Yes, Send Back" : "Yes, Recall Booking";

        Swal.fire({
            title: actionTitle,
            html: `
                <p class="small text-muted mb-2">
                    Restores the booking, tests, and any unpaid due back to the origin branch, cancels pending held-cash settlements (or creates a reverse settlement if already settled), and queues the patient for today.
                </p>
                <div class="text-start">
                    <label class="form-label small fw-bold">Reason <span class="text-danger">*</span></label>
                    <input type="text" id="swalRecallReason" class="form-control form-control-sm" placeholder="e.g., Patient returned to origin branch">
                </div>`,
            icon: "question",
            showCancelButton: true,
            confirmButtonColor: "#0d6efd",
            confirmButtonText: actionBtn,
            showLoaderOnConfirm: true,
            preConfirm: () => {
                const reason = (document.getElementById("swalRecallReason").value || "").trim();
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
                let extra = "";
                if (d.reverse_settlement_amount > 0) {
                    extra = ` Reverse settlement of Rs. ${Number(d.reverse_settlement_amount).toLocaleString()} created.`;
                }
                Swal.fire({
                    icon: "success",
                    title: "Transfer Recalled",
                    text: `${d.message}${extra}`,
                    confirmButtonColor: "#198754"
                });
                getAllTestBookings();
            }
        });
    });

    // Admin-Only Edit Patient Information
    $(document).on("click", ".admin-edit-patient-btn", function (e) {
        e.preventDefault();
        if (typeof userRole === "undefined" || userRole !== "admin") return;
        const bookingId = $(this).data("id");
        const bk = window.bookingsMap[bookingId];
        if (!bk) {
            showToastMessage("error", "Booking data not found.");
            return;
        }

        const providers = Object.values(window.referredProvidersMap || {});
        const doctors = providers.filter(p => p.is_doctor || p.type === true);
        const nonDoctors = providers.filter(p => !p.is_doctor && p.type !== true);

        const escAttr = (v) => String(v == null ? "" : v)
            .replace(/&/g, "&amp;")
            .replace(/"/g, "&quot;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");

        let drOpts = '<option value="">-- Self / No Doctor --</option>';
        if (bk.referred_dr_id && !doctors.some(d => String(d.id) === String(bk.referred_dr_id))) {
            drOpts += `<option value="${escAttr(bk.referred_dr_id)}" selected>${escAttr(bk.referred_dr || ('Doctor #' + bk.referred_dr_id))}</option>`;
        }
        doctors.forEach(d => {
            const sel = String(bk.referred_dr_id || "") === String(d.id) ? "selected" : "";
            drOpts += `<option value="${d.id}" ${sel}>${escAttr(d.name)}</option>`;
        });

        let nonDrOpts = '<option value="">-- None --</option>';
        if (bk.referred_non_dr_id && !nonDoctors.some(d => String(d.id) === String(bk.referred_non_dr_id))) {
            nonDrOpts += `<option value="${escAttr(bk.referred_non_dr_id)}" selected>${escAttr(bk.referred_non_dr || ('Provider #' + bk.referred_non_dr_id))}</option>`;
        }
        nonDoctors.forEach(d => {
            const sel = String(bk.referred_non_dr_id || "") === String(d.id) ? "selected" : "";
            nonDrOpts += `<option value="${d.id}" ${sel}>${escAttr(d.name)}</option>`;
        });

        const ageUnit = bk.age_unit || "Years";
        const gender = bk.gender || "Male";

        Swal.fire({
            title: `<span class="text-primary"><i class="bi bi-pencil-square me-1"></i>Edit Patient Info (#${escAttr(bk.display_booking_id || bk.booking_id)})</span>`,
            width: 540,
            html: `
                <div class="text-start small">
                    <div class="row g-2">
                        <div class="col-12">
                            <label class="form-label fw-bold mb-1">Patient Name <span class="text-danger">*</span></label>
                            <input type="text" id="swalEditPatName" class="form-control form-control-sm" value="${escAttr(bk.patient_name || "")}" maxlength="225">
                        </div>
                        <div class="col-6">
                            <label class="form-label fw-bold mb-1">Contact No. <span class="text-danger">*</span></label>
                            <input type="text" id="swalEditPatContact" class="form-control form-control-sm" value="${escAttr(bk.contact_no || "")}" maxlength="15">
                        </div>
                        <div class="col-6">
                            <label class="form-label fw-bold mb-1">Gender <span class="text-danger">*</span></label>
                            <select id="swalEditPatGender" class="form-select form-select-sm">
                                <option value="Male" ${gender === "Male" ? "selected" : ""}>Male</option>
                                <option value="Female" ${gender === "Female" ? "selected" : ""}>Female</option>
                                <option value="Other" ${gender === "Other" ? "selected" : ""}>Other</option>
                            </select>
                        </div>
                        <div class="col-6">
                            <label class="form-label fw-bold mb-1">Age</label>
                            <input type="number" id="swalEditPatAge" class="form-control form-control-sm" min="0" max="150" value="${escAttr(bk.age != null ? bk.age : "")}">
                        </div>
                        <div class="col-6">
                            <label class="form-label fw-bold mb-1">Age Unit</label>
                            <select id="swalEditPatAgeUnit" class="form-select form-select-sm">
                                <option value="Years" ${ageUnit === "Years" ? "selected" : ""}>Years</option>
                                <option value="Months" ${ageUnit === "Months" ? "selected" : ""}>Months</option>
                                <option value="Days" ${ageUnit === "Days" ? "selected" : ""}>Days</option>
                            </select>
                        </div>
                        <div class="col-6">
                            <label class="form-label fw-bold mb-1">Referring Doctor</label>
                            <select id="swalEditPatDr" class="form-select form-select-sm">${drOpts}</select>
                        </div>
                        <div class="col-6">
                            <label class="form-label fw-bold mb-1">Non-Doctor / Agent</label>
                            <select id="swalEditPatNonDr" class="form-select form-select-sm">${nonDrOpts}</select>
                        </div>
                    </div>
                </div>
            `,
            showCancelButton: true,
            confirmButtonColor: "#0d6efd",
            confirmButtonText: '<i class="bi bi-check2-circle me-1"></i>Save Changes',
            showLoaderOnConfirm: true,
            preConfirm: () => {
                const patient_name = (document.getElementById("swalEditPatName").value || "").trim();
                const contact_no = (document.getElementById("swalEditPatContact").value || "").trim();
                const genderVal = document.getElementById("swalEditPatGender").value;
                const age = document.getElementById("swalEditPatAge").value;
                const age_unit = document.getElementById("swalEditPatAgeUnit").value;
                const referred_dr = document.getElementById("swalEditPatDr").value;
                const referred_non_dr = document.getElementById("swalEditPatNonDr").value;

                if (!patient_name) {
                    Swal.showValidationMessage("Patient name is required.");
                    return false;
                }
                if (!contact_no) {
                    Swal.showValidationMessage("Contact number is required.");
                    return false;
                }

                return axios.post(`${baseUrl}/booking/api/admin/edit-patient/${bookingId}`, {
                    patient_name,
                    contact_no,
                    gender: genderVal,
                    age,
                    age_unit,
                    referred_dr: referred_dr || null,
                    referred_non_dr: referred_non_dr || null
                })
                .then(res => res.data)
                .catch(err => {
                    Swal.showValidationMessage(err.response?.data?.error || "Failed to update patient info.");
                });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((res) => {
            if (res.isConfirmed && res.value) {
                showToastMessage("success", res.value.message || "Patient info updated.");
                getAllTestBookings();
            }
        });
    });

    function getBookingType(t) {
    if (t.is_refunded) return "refunded";
    if (t.is_transferred_out) return "transferred_out";
    if (t.is_transferred_in) return "transferred";
    if (t.is_appointment) return "appointment";
    return "normal";
}

function getSelectedBookingTypes() {
    let selected = [];
    $(".booking-type-chk:checked").each(function () {
        selected.push($(this).val());
    });
    return selected;
}

function updateBookingTypeDropdownLabel() {
    const total = $(".booking-type-chk").length;
    const checked = $(".booking-type-chk:checked").length;
    if (checked === total) {
        $("#bookingTypeLabel").html('<i class="bi bi-funnel me-1"></i>All Types (' + total + ')');
        $("#typeSelectAll").prop("checked", true).prop("indeterminate", false);
    } else if (checked === 0) {
        $("#bookingTypeLabel").html('<i class="bi bi-funnel me-1"></i>None Selected (0)');
        $("#typeSelectAll").prop("checked", false).prop("indeterminate", false);
    } else {
        $("#typeSelectAll").prop("checked", false).prop("indeterminate", true);
        if (checked === 1) {
            const val = $(".booking-type-chk:checked").val();
            let name = 'Selected';
            if (val === 'normal') name = 'Normal Booking';
            else if (val === 'appointment') name = 'Appointment';
            else if (val === 'transferred') name = 'Transferred In';
            else if (val === 'transferred_out') name = 'Transferred Out';
            $("#bookingTypeLabel").html('<i class="bi bi-funnel me-1"></i>' + name + ' (1)');
        } else {
            $("#bookingTypeLabel").html('<i class="bi bi-funnel me-1"></i>' + checked + ' Types Selected');
        }
    }
}

// ---------------------------------------------------------
// 4. MAIN TABLE RENDERER (UPDATED FOR TRANSFER BOOKING & TYPE FILTER)
// ---------------------------------------------------------
// Helper: Render tests & live status for transferred-out bookings
function renderTransferredOutTestsHtml(item) {
    let tests = item.test_booking_details || [];
    let html = `<div class="d-flex flex-column gap-1">`;
    
    // Header banner indicating destination branch & live status
    html += `<div>
        <span class="badge bg-secondary text-wrap" style="font-size:0.7rem;">
            <i class="bi bi-geo-alt-fill me-1 text-warning"></i>Dest: ${item.to_branch_name}
        </span>
    </div>`;

    if (tests.length > 0) {
        tests.forEach(t => {
            let filmBadge = t.film_issued
                ? `<span class="badge bg-success ms-1" style="font-size:0.65rem;"><i class="bi bi-film me-1"></i>Films Issued</span>`
                : `<span class="badge bg-warning text-dark ms-1" style="font-size:0.65rem;"><i class="bi bi-hourglass me-1"></i>Films Pending</span>`;
            
            html += `<div class="p-1 border rounded bg-light small d-flex justify-content-between align-items-center">
                <span class="fw-semibold text-truncate" style="max-width:180px;" title="${t.test_name}">${t.test_name}</span>
                ${filmBadge}
            </div>`;
        });
    } else if (!item.live_loaded) {
        html += `<div class="small text-muted py-1">
            <span class="spinner-border spinner-border-sm me-1" style="width:11px; height:11px;"></span>Fetching destination status...
        </div>`;
    } else {
        html += `<div class="small text-muted fst-italic">Transferred to destination branch</div>`;
    }

    if (item.destination_status && item.destination_status !== 'Transferred') {
        html += `<div class="mt-1">
            <span class="badge bg-info-subtle text-dark border border-info-subtle text-wrap" style="font-size:0.68rem;">
                <i class="bi bi-activity me-1"></i>${item.destination_status}
            </span>
        </div>`;
    }

    html += `</div>`;
    return html;
}

// Helper: Asynchronously hydrate live reporting & film statuses from destination branch
function fetchLiveTransferStatuses(transferredOutItems) {
    if (!transferredOutItems || transferredOutItems.length === 0) return;

    transferredOutItems.forEach(item => {
        if (!item.new_booking_id) return;

        axios.get(baseUrl + '/booking/full-details/' + item.new_booking_id)
            .then(res => {
                let d = res.data;
                if (!d || d.error) return;

                item.live_loaded = true;
                item.test_booking_details = (d.tests || []).map(t => ({
                    id: t.test_id,
                    test_name: t.test_name,
                    film_issued: t.film_issued,
                    amount: t.amount,
                    no_of_films: t.no_of_films
                }));

                if (d.referred_dr_name) {
                    item.referred_dr = d.referred_dr_name;
                    item.referred_dr_name = d.referred_dr_name;
                }
                if (d.referred_non_dr_name) {
                    item.referred_non_dr = d.referred_non_dr_name;
                    item.referred_non_dr_name = d.referred_non_dr_name;
                }
                if (d.due_amount != null) {
                    item.destination_due = Number(d.due_amount);
                }
                if (d.total_amount != null) {
                    item.destination_total = Number(d.total_amount);
                }

                // Determine live reporting status
                let repStatus = "Pending Assignment";
                if (d.doctor_reports && d.doctor_reports.length > 0) {
                    let reported = d.doctor_reports.find(r => r.status === 'Reported');
                    if (reported) {
                        repStatus = `Reported (Dr. ${reported.doctor_name})`;
                    } else {
                        let active = d.doctor_reports.find(r => r.status === 'Pending' || r.status === 'Assigned');
                        if (active) {
                            repStatus = `In Reporting (Dr. ${active.doctor_name})`;
                        }
                    }
                }

                // Film status
                let allIssued = (d.tests && d.tests.length > 0 && d.tests.every(t => t.film_issued === true));
                let someIssued = (d.tests && d.tests.some(t => t.film_issued === true));
                let filmStatusText = allIssued ? "All Films Issued" : (someIssued ? "Partial Films Issued" : "Films Pending");

                item.destination_status = `${repStatus} • ${filmStatusText}`;

                // Update row in window.bookingsMap if present
                if (window.bookingsMap && window.bookingsMap[item.booking_id]) {
                    Object.assign(window.bookingsMap[item.booking_id], item);
                }

                // Smoothly update DOM in-place without triggering full table redraw
                const $testCol = $(`#dest-tests-container-${item.booking_id}`);
                if ($testCol.length) {
                    let testsHtml = renderTransferredOutTestsHtml(item);
                    $testCol.html(testsHtml);
                }

                const $refCol = $(`#dest-ref-dr-${item.booking_id}`);
                if ($refCol.length && item.referred_dr) {
                    $refCol.text(item.referred_dr);
                }

                const $dueCol = $(`#dest-due-${item.booking_id}`);
                if ($dueCol.length && item.destination_due != null) {
                    let dueHtml = `<span class="badge bg-light text-muted border mb-1">Transferred</span>`;
                    dueHtml += `<div class="${item.destination_due > 0 ? 'text-danger fw-bold' : 'text-success'}">Dest Due: Rs. ${item.destination_due.toLocaleString()}</div>`;
                    $dueCol.html(dueHtml);
                }
            })
            .catch(err => {
                console.warn(`Could not load destination details for booking ${item.new_booking_id}:`, err);
                item.destination_status = `At ${item.to_branch_name}`;
                const $testCol = $(`#dest-tests-container-${item.booking_id}`);
                if ($testCol.length) {
                    $testCol.html(`<span class="badge bg-secondary text-wrap text-start"><i class="bi bi-geo-alt me-1"></i>Transferred to ${item.to_branch_name}</span>`);
                }
            });
    });
}

// Quick-print report directly when clicking the green "Report Received" pill
$(document).on("click", ".btn-quick-print-report", function (e) {
    e.preventDefault();
    e.stopPropagation();
    const $el = $(this);
    const reportId = $el.attr("data-report-id");
    const reportUrl = $el.attr("data-report-url");
    const balance = parseFloat($el.attr("data-balance") || "0") || 0;
    const isStaff = (typeof userRole !== "undefined" && String(userRole).toLowerCase() === "staff");
    if (isStaff && balance > 0) {
        return Swal.fire("Action Blocked", "Cannot print report. Please clear patient dues first.", "warning");
    }
    if (reportUrl) {
        window.open(reportUrl, "_blank");
    } else if (reportId) {
        window.open(`${baseUrl}/reports/view-patient-report/${reportId}?autoprint=1`, "_blank");
    } else {
        showToastMessage("warning", "Report record not linked yet. Please open Book Results.");
    }
});

function getAllTestBookings() {
    myshowLoader();
    const from_date = $("#from_date").val();
    const to_date = $("#to_date").val();
    let url = baseUrl + "/booking/test-booking";
    let params = [];
    if (from_date && to_date) {
        params.push(`from_date=${encodeURIComponent(from_date)}`);
        params.push(`to_date=${encodeURIComponent(to_date)}`);
    }
    const selectedTypes = getSelectedBookingTypes();
    if (selectedTypes.length > 0 && selectedTypes.length < 4) {
        params.push(`types=${encodeURIComponent(selectedTypes.join(','))}`);
    }
    if (params.length > 0) {
        url += '?' + params.join('&');
    }

    axios.get(url).then(res => {
        let bookingsRes = res.data || [];
        window.rawBookingsData = bookingsRes;
        renderTestBookingsTable();
    }).catch(err => {
        console.error(err);
        handleAxiosError(err);
    }).finally(() => myhideLoader());
}


function formatDiscount(type, val, total, net) {
    if (!type || type === "None" || type === "none" || val === null || val === undefined || Number(val) === 0) {
        return "-";
    }
    let numVal = Number(val) || 0;
    if (String(type).toLowerCase() === "percentage" || type === "%") {
        let calcVal = ((Number(total) || 0) * numVal / 100);
        return `${numVal}% (Rs. ${calcVal.toLocaleString()})`;
    }
    return `Rs. ${numVal.toLocaleString()}`;
}

function shortBranchName(name, fallback = "Partner Branch") {
    if (!name) return fallback;
    return String(name).replace(/\s+Branch$/i, "").trim() || fallback;
}

function renderClinicalStatusText(t) {
    if (t.is_transferred_out) {
        const st = (t.destination_status || "").trim();
        if (/reported/i.test(st)) {
            return `<span style="color:#059669;font-weight:700;">&#10003; ${st}</span>`;
        }
        if (t.destination_is_assigned || (/reporting|dr\./i.test(st) && !/awaiting/i.test(st))) {
            return `<span style="color:#7c3aed;font-weight:700;">&#9679; ${st || 'Assigned to Dr.'}</span>`;
        }
        return `<span class="text-muted">&#9675; Not Assigned to Dr.</span>`;
    } else {
        if (t.sent_to_doctor || t.is_assigned_to_doctor) {
            return `<span style="color:#7c3aed;font-weight:700;">&#9679; Assigned to Dr.</span>`;
        }
        return `<span class="text-muted">&#9675; Not Assigned to Dr.</span>`;
    }
}

function renderSplitHandoffCard(t) {
    const isOut = Boolean(t.is_transferred_out);
    const partnerBranch = isOut
        ? (t.to_branch_name || 'Partner Branch')
        : (t.from_branch_name || 'Origin Branch');

    const origCash = Number(t.origin_cash_held ?? t.transferred_cash_held ?? 0);
    const destCash = Number(t.dest_cash_collected ?? 0);

    // Left Half: BOOKED AT (Origin Branch + exact cash held at origin)
    const leftStatus = isOut
        ? (origCash > 0
            ? `<span style="color:#059669;font-weight:600;">&#10003; Rs. ${origCash.toLocaleString()} held here</span>`
            : `<span class="text-muted">Rs. 0 taken here</span>`)
        : (origCash > 0
            ? `<span style="color:#059669;font-weight:600;">&#10003; Rs. ${origCash.toLocaleString()} held there</span>`
            : `<span class="text-muted">Rs. 0 held there</span>`);

    const shortBr = s => String(s || '').replace(/\s*Branch\s*$/i, '').trim();
    const localBranchName = shortBr(t.branch);
    const localBranchLabel = localBranchName ? `Here (${localBranchName})` : 'This Branch';
    const partnerBranchShort = shortBr(partnerBranch) || partnerBranch;

    const leftHalf = isOut
        ? `<div class="handoff-half">
               <div class="handoff-head">
                   <span class="handoff-eyebrow">Booked At</span>
               </div>
               <div class="handoff-branch-local">${localBranchLabel}</div>
               <div class="handoff-status">${leftStatus}</div>
           </div>`
        : `<div class="handoff-half">
               <div class="handoff-head">
                   <span class="handoff-eyebrow">Booked At</span>
               </div>
               <div class="handoff-branch-partner">${partnerBranchShort}</div>
               <div class="handoff-status">${leftStatus}</div>
           </div>`;

    // Right Half: PERFORMED AT (Destination Branch + compact queue badge + cash collected + clinical status)
    const destCashLine = destCash > 0
        ? `<div style="color:#059669;font-weight:600;">&#10003; Rs. ${destCash.toLocaleString()} collected ${isOut ? 'there' : 'here'}</div>`
        : ``;

    const isTechAttended = Boolean(t.tech_attended || t.tech_work_status === "Attended" || t.tech_work_status === "Done");
    const isPendingQueue = isOut && t.destination_is_queued === false;
    const queueStatusTag = isPendingQueue
        ? `<span class="badge bg-warning text-dark handoff-q-badge"><i class="bi bi-hourglass-split me-1"></i>Pending</span>`
        : (isTechAttended
            ? ``
            : `<span class="badge bg-success-subtle text-success border border-success-subtle handoff-q-badge"><i class="bi bi-check2-circle me-1"></i>In Queue</span>`);
    const clinicalLine = isPendingQueue
        ? `<span class="text-warning-emphasis fw-semibold">Awaiting Add to Queue</span>`
        : renderClinicalStatusText(t);

    const rightHalf = isOut
        ? `<div class="handoff-half">
               <div class="handoff-head">
                   <span class="handoff-eyebrow">Performed At</span>
                   ${queueStatusTag}
               </div>
               <div class="handoff-branch-partner">${partnerBranchShort}</div>
               <div class="handoff-status">${destCashLine}<div>${clinicalLine}</div></div>
           </div>`
        : `<div class="handoff-half">
               <div class="handoff-head">
                   <span class="handoff-eyebrow">Performed At</span>
                   ${queueStatusTag}
               </div>
               <div class="handoff-branch-local">${localBranchLabel}</div>
               <div class="handoff-status">${destCashLine}<div>${renderClinicalStatusText(t)}</div></div>
           </div>`;

    const handoffDirClass = isOut ? "handoff-out" : "handoff-in";
    return `<div class="handoff-card ${handoffDirClass}">${leftHalf}${rightHalf}</div>`;
}

function renderTestBookingsTable() {
    const selectedTypes = new Set(getSelectedBookingTypes());
    const data = (window.rawBookingsData || []).filter(t => selectedTypes.has(getBookingType(t)));

    const isAdminUser = (typeof userRole !== "undefined" && userRole === "admin");
    const sortOrder = (isAdminUser && $("#adminSortOrderSelect").length)
        ? ($("#adminSortOrderSelect").val() || "desc")
        : "desc";

    data.sort((a, b) => {
        const tsA = String(a.effective_sort_ts || a.raw_create_at || "");
        const tsB = String(b.effective_sort_ts || b.raw_create_at || "");
        let cmp = tsA.localeCompare(tsB);
        if (cmp === 0) {
            const idA = Number(a.booking_id) || 0;
            const idB = Number(b.booking_id) || 0;
            cmp = idA - idB;
        }
        return sortOrder === "asc" ? cmp : -cmp;
    });

    let chosenPageLength = 15;
    if (isAdminUser && $("#adminPerPageSelect").length) {
        const parsedLen = parseInt($("#adminPerPageSelect").val(), 10);
        if (!isNaN(parsedLen) && (parsedLen === -1 || parsedLen > 0)) {
            chosenPageLength = parsedLen;
        }
    }

    const prevSearch = $.fn.DataTable.isDataTable("#testReg_table")
        ? ($("#testReg_table").DataTable().search() || "")
        : "";

    let dtable = $("#testReg_table").DataTable({
        destroy: true,
        responsive: true,
        pageLength: chosenPageLength,
        ordering: false,
        lengthChange: false,
        createdRow: function (row, rowData, dataIndex) {
            const item = data[dataIndex];
            if (item && item.is_refunded) {
                $(row).addClass("row-refunded-rail");
            } else if (item && item.is_transferred_out) {
                $(row).addClass("row-transfer-out-rail");
            } else if (item && item.is_transferred_in) {
                $(row).addClass("row-transfer-in-rail");
            }
        }
    });
    dtable.clear();

    // Reset Map & ordered list with visible items
    window.bookingsMap = {};
    window.displayedAllBookingsList = data.slice();
    window.displayedBookingsList = data.filter(t => !t.is_refunded);

    // Keep bulk-select state consistent
    const visibleIds = new Set(data.filter(t => !t.is_refunded).map(t => String(t.booking_id)));
    for (let id of Array.from(window.selectedBookingIds)) {
        if (!visibleIds.has(String(id))) {
            window.selectedBookingIds.delete(id);
        }
    }
    updateBulkButtonState();

    // Check if select-all should remain checked
    const eligibleVisible = data.filter(t => !t.is_refunded && !t.is_appointment && !t.is_transferred_out);
    if (eligibleVisible.length > 0 && eligibleVisible.every(t => window.selectedBookingIds.has(String(t.booking_id)))) {
        $("#selectAllBookings").prop("checked", true);
    } else {
        $("#selectAllBookings").prop("checked", false);
    }

    let rowsToAdd = [];
    const escR = s => String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
    $.each(data, function (i, t) {
        // --- REFUNDED ENTRY ROW (Red Marked, Full Audit Details, All Actions Locked) ---
        if (t.is_refunded && t.refund_info) {
            const rf = t.refund_info;
            const isTrOutR = Boolean(t.is_transferred_out);
            const isTrInR = Boolean(t.is_transferred_in);

            const chkLocked = `<input type="checkbox" class="custom-chk" disabled title="Refunded case — locked" style="opacity:0.3; cursor:not-allowed;">`;

            const displayBidR = (isTrInR && t.transferred_from_booking_id) ? t.transferred_from_booking_id : t.booking_id;
            let idLinkBadge = `<div class="mt-1"><span class="badge bg-danger text-white fw-bold" style="font-size:0.68rem;"><i class="bi bi-arrow-counterclockwise me-1"></i>REFUNDED</span></div>`;
            if (isTrOutR) {
                idLinkBadge += `<div class="mt-1"><span class="badge badge-transfer-out font-monospace" style="font-size:0.68rem;"><i class="bi bi-box-arrow-up-right me-1"></i>Transferred Out</span></div>`;
            } else if (isTrInR) {
                idLinkBadge += `<div class="mt-1"><span class="badge badge-transfer-in font-monospace" style="font-size:0.68rem;"><i class="bi bi-box-arrow-in-right me-1"></i>Transferred In</span></div>`;
            }

            let trPillR = "";
            if (isTrOutR) {
                trPillR = `<div class="mt-1"><span class="badge badge-transfer-out px-2 py-1 text-wrap text-start" style="font-size:0.68rem;"><i class="bi bi-box-arrow-up-right me-1"></i>Transferred Out to ${escR(t.to_branch_name || 'Partner Branch')}</span></div>`;
            } else if (isTrInR) {
                trPillR = `<div class="mt-1"><span class="badge badge-transfer-in px-2 py-1 text-wrap text-start" style="font-size:0.68rem;"><i class="bi bi-box-arrow-in-right me-1"></i>Transferred In from ${escR(t.from_branch_name || 'Origin Branch')}</span></div>`;
            }

            const otherBranchTag = rf.is_other_branch_refund
                ? ` <span class="badge bg-warning text-dark ms-1" style="font-size:0.62rem;">Other Branch</span>`
                : ``;

            const refundCardHtml = `
            <div class="refund-audit-card refund-card-compact" style="max-width:100%; overflow:hidden;">
                <div class="d-flex align-items-center justify-content-between gap-2" style="min-width:0; width:100%;">
                    <div style="min-width:0; flex:1 1 auto; overflow:hidden;">
                        <div class="fw-bold text-danger text-truncate" style="font-size:0.74rem;" title="REFUNDED AT ${escR(rf.refund_branch_name)}">
                            <i class="bi bi-x-octagon-fill me-1"></i>REFUNDED AT ${escR(rf.refund_branch_name)}${otherBranchTag}
                        </div>
                        <div class="fw-semibold text-dark text-truncate mt-0.5" style="font-size:0.74rem;" title="${escR(rf.tests_summary)}">${escR(rf.tests_summary)}</div>
                    </div>
                    <button type="button" class="btn btn-outline-danger btn-sm py-0 px-2 fw-semibold flex-shrink-0 btn-toggle-refund-details" style="font-size:0.68rem; line-height:1.5;" aria-expanded="false">
                        <span class="ref-toggle-label">Open</span> <i class="bi bi-chevron-down ref-toggle-icon ms-1"></i>
                    </button>
                </div>
                <div class="refund-details-body" style="display:none;">
                    <div class="d-flex align-items-center justify-content-between mt-2 pt-1 border-top border-danger-subtle">
                        <span class="text-muted fw-semibold" style="font-size:0.70rem;">Refund Details</span>
                        <span class="badge bg-danger text-white font-monospace" style="font-size:0.68rem;">Rs. ${Number(rf.refund_amount || 0).toLocaleString()}</span>
                    </div>
                    <div class="ref-meta-grid">
                        <div><span class="text-muted">Refund Time:</span> <strong class="font-monospace">${escR(rf.refunded_at)}</strong></div>
                        <div><span class="text-muted">Refunding Branch:</span> <strong>${escR(rf.refund_branch_name)}</strong></div>
                        <div><span class="text-muted">Refunded By:</span> <strong>${escR(rf.refunded_by)}</strong></div>
                        <div><span class="text-muted">Approved By:</span> <strong>${escR(rf.approved_by)}</strong> <span class="text-muted">(${escR(rf.approval_source)})</span></div>
                    </div>
                    <div class="mt-1 text-danger" style="font-size:0.72rem;"><i class="bi bi-chat-left-quote me-1"></i><strong>Reason:</strong> ${escR(rf.reason)}</div>
                </div>
            </div>`;

            const lockedActionsHtml = `
            <div class="text-center">
                <div class="d-flex justify-content-center align-items-center gap-1">
                    <button type="button" class="btn btn-action text-danger border-danger-subtle shadow-sm btn-toggle-refund-row" title="Open / Close Refund Details">
                        <i class="bi bi-chevron-down"></i>
                    </button>
                    <span class="badge bg-danger-subtle text-danger border border-danger-subtle fw-bold px-2 py-1" style="font-size:0.68rem;">
                        <i class="bi bi-lock-fill me-1"></i>Locked &bull; Refunded
                    </span>
                </div>
            </div>`;

            const discTextR = (t.discount_value && Number(t.discount_value) > 0)
                ? `Rs. ${Number(t.discount_value).toLocaleString()}`
                : `-`;

            rowsToAdd.push([
                chkLocked,
                `<div class="tabular-nums">
                    <div class="fw-bold fs-6 text-danger">#${displayBidR}</div>
                    ${idLinkBadge}
                    <div class="text-muted font-monospace mt-1" style="font-size:0.74rem;" title="Original booking date">${t.date_formatted || t.date || '-'}</div>
                    ${t.time_formatted ? `<div class="text-muted font-monospace" style="font-size:0.70rem;"><i class="bi bi-clock me-1"></i>${t.time_formatted}</div>` : ''}
                    <div class="text-muted mt-1" style="font-size:0.68rem;"><i class="bi bi-person me-1"></i>Booked: ${escR(t.created_by || 'Staff')}</div>
                </div>`,
                `<div>
                    <div class="fw-bold text-danger text-decoration-line-through"><span class="view-full-details patient-name-link" data-id="${t.booking_id}" title="Click to open Full Booking Details">${escR(t.patient_name)}</span></div>
                    <div class="booking-mr-compact">MR: ${escR(t.mr_no || 'N/A')}</div>
                    ${trPillR}
                </div>`,
                refundCardHtml,
                `<div class="text-xs text-muted">${escR(t.referred_dr || '—')}</div>`,
                `<div class="text-end tabular-nums text-xs text-muted text-decoration-line-through">Rs. ${Number(t.total_amount || 0).toLocaleString()}</div>`,
                `<div class="text-end tabular-nums text-xs text-muted">${discTextR}</div>`,
                `<div class="text-end tabular-nums">
                    <div class="fw-bold text-danger">-Rs. ${Number(rf.refund_amount || 0).toLocaleString()}</div>
                    <div class="text-danger fw-semibold" style="font-size:0.66rem;">Refunded</div>
                </div>`,
                `<div class="text-end tabular-nums">
                    <span class="badge bg-danger text-white" style="font-size:0.68rem;">Cancelled</span>
                </div>`,
                lockedActionsHtml
            ]);
            return;
        }

        window.bookingsMap[t.booking_id] = t;

        const isTrOut = Boolean(t.is_transferred_out);
        const isTrIn = Boolean(t.is_transferred_in);
        const isTransfer = isTrOut || isTrIn;
        const isAssignedToDoc = Boolean(t.sent_to_doctor || t.is_assigned_to_doctor || t.destination_is_assigned);

        let tests = t.test_booking_details || [];
        let allTestIdsStr = tests.map(obj => obj.id).join(",");

        // 1. TESTS & STATUS RENDERING (Always interactive green/red toggle switches + Yellow Split Handoff Card for transfers)
        let testCardsHtml = `<div class="d-flex flex-column gap-2">`;
        if (tests.length === 0) {
            testCardsHtml += `<span class="badge bg-warning text-dark"><i class="bi bi-exclamation-triangle me-1"></i>No tests</span>`;
        } else {
            tests.forEach(obj => {
                // Transferred-out bookings show live read-only status from destination branch (origin cannot toggle)
                testCardsHtml += renderTestStatusCard(t.booking_id, obj.id, obj.film_issued, obj.test_name, isTrOut);
            });
        }
        testCardsHtml += `</div>`;

        let testHtml = isTransfer
            ? `<div class="py-1">${renderSplitHandoffCard(t)}${testCardsHtml}</div>`
            : `<div class="py-1">${testCardsHtml}</div>`;

        // 2. REFERRAL & DUAL SHARE MICRO-LEDGER
        let currentShareId = t.give_share_to || (t.referral_share ? t.referral_share.referred_id : "");
        let referralHtml = `<div class="text-xs fw-bold text-dark">${t.referred_dr || 'Self'}</div>`;
        if (t.referred_non_dr && t.referred_non_dr !== t.referred_dr) {
            referralHtml += `<div class="text-muted" style="font-size:0.74rem;">Non-Dr: ${t.referred_non_dr}</div>`;
        }

        // Show explicit Share Recipient pill whenever share is assigned to a Non-Doctor or someone different from Referring Dr
        const shareRecipName = t.give_share_to_name || (t.referral_share ? (t.referral_share.provider_name || t.referral_share.referred_name) : null);
        const shareRecipIsDoc = (t.give_share_to_is_doctor !== null && t.give_share_to_is_doctor !== undefined)
            ? Boolean(t.give_share_to_is_doctor)
            : (t.referral_share ? Boolean(t.referral_share.is_doctor) : true);
        const shareDiffersFromRefDr = Boolean(shareRecipName && (!shareRecipIsDoc || shareRecipName !== (t.referred_dr || "")));
        if (shareDiffersFromRefDr) {
            const pillCls = shareRecipIsDoc ? "share-recipient-dr" : "share-recipient-nondr";
            const typeTag = shareRecipIsDoc ? "Dr" : "Non-Dr";
            referralHtml += `<div><span class="share-recipient-pill ${pillCls}" title="Commission share recipient"><i class="bi bi-arrow-right-circle-fill"></i>Share: ${shareRecipName} (${typeTag})</span></div>`;
        }

        const localShareAmt = t.referral_share ? Number(t.referral_share.share_amount || 0) : 0;
        const partnerShareAmt = t.linked_referral_share ? Number(t.linked_referral_share.share_amount || 0) : 0;

        if (localShareAmt > 0 || partnerShareAmt > 0) {
            let ledgerRows = "";
            if (localShareAmt > 0) {
                const localAmt = localShareAmt.toLocaleString();
                const recip = t.referral_share.provider_name || t.referral_share.referred_name || "";
                const recipType = t.referral_share.is_doctor === false ? " (Non-Dr)" : "";
                const recipHtml = recip ? `<div class="text-muted" style="font-size:0.70rem;">to ${recip}${recipType}</div>` : "";
                const localStatusHtml = t.referral_share.is_paid
                    ? `<span class="share-ledger-amt tabular-nums" style="color:#059669;" title="Commission paid at this branch">Rs. ${localAmt} &#10003;</span>`
                    : `<span class="share-ledger-amt tabular-nums" style="color:#d97706;" title="Commission pending at this branch">Rs. ${localAmt} &#9675;</span>`;
                ledgerRows += `
                <div class="share-ledger-row">
                    <span class="share-ledger-branch"><span class="branch-dot branch-dot-blue"></span>This Branch</span>
                    ${localStatusHtml}
                </div>${recipHtml}`;
            }
            if (partnerShareAmt > 0) {
                const lBranch = shortBranchName(t.linked_referral_share.branch_name || (isTrOut ? t.to_branch_name : t.from_branch_name), "Partner");
                const partnerAmt = partnerShareAmt.toLocaleString();
                const pRecip = t.linked_referral_share.provider_name || t.linked_referral_share.referred_name || "";
                const pRecipType = t.linked_referral_share.is_doctor === false ? " (Non-Dr)" : "";
                const pRecipHtml = pRecip ? `<div class="text-muted" style="font-size:0.70rem;">to ${pRecip}${pRecipType}</div>` : "";
                const partnerStatusHtml = t.linked_referral_share.is_paid
                    ? `<span class="share-ledger-amt tabular-nums" style="color:#059669;" title="${lBranch} commission paid">Rs. ${partnerAmt} &#10003;</span>`
                    : `<span class="share-ledger-amt tabular-nums" style="color:#d97706;" title="${lBranch} commission pending">Rs. ${partnerAmt} &#9675;</span>`;
                ledgerRows += `
                <div class="share-ledger-row">
                    <span class="share-ledger-branch" title="${lBranch}"><span class="branch-dot branch-dot-purple"></span>${lBranch}</span>
                    ${partnerStatusHtml}
                </div>${pRecipHtml}`;
            }
            referralHtml += `<div class="share-micro-ledger">${ledgerRows}</div>`;
        }

        // 3. PATIENT DETAILS BADGES (Amber for Transferred Out, Cyan-Teal for Transferred In + Doctor Assignment Status)
        let transferPill = "";
        if (isTrOut) {
            transferPill = `<div class="mt-1"><span class="badge badge-transfer-out fw-bold shadow-sm px-2 py-1 text-wrap text-start" style="font-size:0.70rem;" title="Transferred out to ${t.to_branch_name || 'Partner Branch'}"><i class="bi bi-box-arrow-up-right me-1"></i>Transferred Out to ${t.to_branch_name || 'Partner Branch'}</span></div>`;
        } else if (isTrIn) {
            transferPill = `<div class="mt-1"><span class="badge badge-transfer-in fw-bold shadow-sm px-2 py-1 text-wrap text-start" style="font-size:0.70rem;" title="Transferred in from ${t.from_branch_name || 'Origin Branch'}"><i class="bi bi-box-arrow-in-right me-1"></i>Transferred In from ${t.from_branch_name || 'Origin Branch'}</span></div>`;
        } else if (t.is_recalled_transfer) {
            const recMetaParts = [];
            if (t.recalled_by) recMetaParts.push(`By: ${t.recalled_by}`);
            if (t.recalled_at) recMetaParts.push(t.recalled_at);
            const recMetaLine = recMetaParts.length
                ? `<div class="text-muted mt-1" style="font-size:0.66rem;">${recMetaParts.join(" &bull; ")}</div>`
                : "";
            const recReasonLine = t.recall_reason
                ? `<div class="text-muted" style="font-size:0.65rem;">Reason: ${t.recall_reason}</div>`
                : "";
            transferPill = `<div class="mt-1"><span class="badge bg-primary-subtle text-primary-emphasis border border-primary-subtle fw-semibold px-2 py-1 text-wrap text-start" style="font-size:0.68rem;" title="Transferred out and recalled back from ${t.recalled_from_branch_name || 'Partner Branch'}"><i class="bi bi-arrow-return-left me-1"></i>Recalled from ${t.recalled_from_branch_name || 'Partner Branch'}</span>${recMetaLine}${recReasonLine}</div>`;
        }
        if (t.is_prior_day_queued) {
            transferPill += `<div class="mt-1"><span class="badge bg-info-subtle text-info-emphasis border border-info-subtle fw-semibold px-2 py-1" style="font-size:0.67rem;" title="Booked on ${t.date_formatted || ''}; queued/done in this period"><i class="bi bi-calendar-check me-1"></i>Queued Today (Paid ${t.date_formatted || 'Earlier'})</span></div>`;
        }

        let docAssignBadge = "";
        if (t.assigned_doctor_name || t.sent_to_doctor || t.is_assigned_to_doctor) {
            const rawDoc = String(t.assigned_doctor_name || "Doctor").trim();
            const fullDrLabel = /^dr\.?\s/i.test(rawDoc) ? rawDoc : `Dr. ${rawDoc}`;
            const strippedName = rawDoc.replace(/^dr\.?\s*/i, "").trim();
            const nameParts = strippedName.split(/\s+/).filter(Boolean);
            const shortDrName = nameParts.length > 1
                ? `${nameParts[0]} ${nameParts[1][0]}.`
                : (nameParts[0] || "Dr");
            if (t.doctor_report_status === "Reported") {
                const repIdAttr = t.report_details_id ? String(t.report_details_id) : "";
                const repUrlAttr = String(t.report_file_url || "").replace(/"/g, "&quot;");
                const balAttr = Number(t.balance || 0);
                docAssignBadge = `<div><button type="button" class="doc-assign-badge doc-assign-reported btn-quick-print-report" style="cursor:pointer;" data-report-id="${repIdAttr}" data-report-url="${repUrlAttr}" data-balance="${balAttr}" title="Click to print report (${fullDrLabel})"><i class="bi bi-check-circle-fill"></i>Report Received <i class="bi bi-printer ms-1"></i></button></div>`;
            } else {
                docAssignBadge = `<div><span class="doc-assign-badge doc-assign-pending" title="Sent to ${fullDrLabel} — report pending"><i class="bi bi-send-check"></i>Sent to Dr <span class="doc-short-name">(${shortDrName})</span></span></div>`;
            }
        }
        let sentBadge = docAssignBadge;
        if (t.pending_refund_request_id) {
            sentBadge += `<div class="mt-1"><span class="badge bg-danger-subtle text-danger border border-danger-subtle fw-semibold" style="font-size:0.67rem;" title="Waiting for Admin to approve remotely on Approvals tab"><i class="bi bi-hourglass-split me-1"></i>Refund Pending Admin (REQ-${t.pending_refund_request_id})</span></div>`;
        }

        let apptBadge = t.is_appointment
            ? `<span class="badge bg-info ms-1" style="font-size:0.68rem;">Appointment</span>`
            : ``;

        // 4. LONG & COLORFUL ACTION BUTTONS (Single horizontal row like Pic 1 + Film History button on right)
        const refundBtnHtml = isAssignedToDoc
            ? `<button class="btn btn-action btn-action-locked shadow-sm refund-booking" data-id="${t.booking_id}" title="Refund Blocked: Assigned to radiologist"><i class="bi bi-lock"></i></button>`
            : `<button class="btn btn-action text-danger shadow-sm refund-booking" data-id="${t.booking_id}" title="Refund Booking (Admin PIN Required)"><i class="bi bi-arrow-counterclockwise"></i></button>`;

        const filmHistoryBtnHtml = `<button class="btn btn-action shadow-sm film-history-btn" style="color:#6f42c1;" data-id="${t.booking_id}" title="Film Issue &amp; Received History (Synced Across Branches)"><i class="bi bi-film"></i></button>`;

        const adminEditPatientBtnHtml = (typeof userRole !== "undefined" && userRole === "admin")
            ? `<button class="btn btn-action shadow-sm admin-edit-patient-btn" style="color:#0d6efd; border-color:#93c5fd;" data-id="${t.booking_id}" title="Admin Only: Edit Patient Information (Name, Contact, Age, Gender, Referral)"><i class="bi bi-pencil-square"></i></button>`
            : ``;

        const adminDeleteBtnHtml = (typeof userRole !== "undefined" && userRole === "admin")
            ? `<button class="btn btn-action shadow-sm admin-delete-booking" style="color:#b91c1c; border-color:#fca5a5;" data-id="${t.booking_id}" title="Admin Permanent Delete (Quietly removes booking, cash, dues &amp; referral cut — no refund expense)"><i class="bi bi-trash3-fill"></i></button>`
            : ``;

        const editShareBtnHtml = (typeof userRole !== "undefined" && String(userRole).toLowerCase() === "admin")
            ? `<button class="btn btn-action text-warning shadow-sm edit-share" data-id="${t.booking_id}" data-share="${currentShareId}" title="Update Share Provider"><i class="bi bi-person-gear"></i></button>`
            : ``;

        const commonColorfulActions = `
            <a href="${baseUrl}/booking/receipt/${t.booking_id}" target="_blank" class="btn btn-action text-success shadow-sm" title="Print Receipt"><i class="bi bi-printer"></i></a>
            <a href="${baseUrl}/booking/print-sticker/${t.booking_id}" target="_blank" class="btn btn-action text-secondary shadow-sm" title="Print Sticker"><i class="bi bi-tag"></i></a>
            ${editShareBtnHtml}
            <button class="btn btn-action text-success shadow-sm issue-share-btn" data-id="${t.booking_id}" title="Issue Referral Share at this Branch"><i class="bi bi-cash-coin"></i></button>
        `;

        let actions = "";
        if (isTrOut) {
            actions = `
            <div class="action-grid">
                ${commonColorfulActions}
                ${refundBtnHtml}
                <a href="${baseUrl}/booking/transfers" class="btn btn-action text-secondary shadow-sm" title="View Transfer History"><i class="bi bi-clock-history"></i></a>
                ${filmHistoryBtnHtml}
                ${adminEditPatientBtnHtml}
                ${adminDeleteBtnHtml}
            </div>`;
        } else {
            let transferBtnHtml = (!isTrIn)
                ? `<a href="${baseUrl}/booking/transfer/${t.booking_id}" class="btn btn-action text-info shadow-sm" title="Transfer to Another Branch"><i class="bi bi-arrow-left-right"></i></a>`
                : `<button class="btn btn-action text-warning shadow-sm recall-transfer-btn" data-id="${t.booking_id}" data-dir="sendback" title="Send Back to Origin Branch"><i class="bi bi-arrow-return-left"></i></button>
                   <a href="${baseUrl}/booking/transfers" class="btn btn-action text-secondary shadow-sm" title="View Transfer History"><i class="bi bi-clock-history"></i></a>`;

            let convertToNormalBtnHtml = (t.is_appointment && !isTrIn)
                ? `<button class="btn btn-action text-success shadow-sm convert-appointment" data-id="${t.booking_id}" title="Confirm Appointment"><i class="bi bi-calendar2-check"></i></button>`
                : ``;

            let convertToApptBtnHtml = (!t.is_appointment && !isTrIn)
                ? `<button class="btn btn-action text-primary shadow-sm convert-to-appointment" data-id="${t.booking_id}" title="Revert to Appointment"><i class="bi bi-calendar-plus"></i></button>`
                : ``;

            actions = `
            <div class="action-grid">
                ${commonColorfulActions}
                <button class="btn btn-action text-dark shadow-sm edit-films" data-id="${t.booking_id}" data-test-ids="${allTestIdsStr}" title="Edit Films"><i class="bi bi-plus-square"></i></button>
                ${convertToNormalBtnHtml}
                ${convertToApptBtnHtml}
                ${transferBtnHtml}
                ${refundBtnHtml}
                ${filmHistoryBtnHtml}
                ${adminEditPatientBtnHtml}
                ${adminDeleteBtnHtml}
            </div>`;
        }

        // 5. CHECKBOX & ID SUBLABEL (Yellow badge like Pic 1)
        let chkHtml = "";
        if (isTrOut) {
            chkHtml = `<input type="checkbox" class="chk-booking custom-chk" value="${t.booking_id}" disabled title="Transferred-out booking is managed at destination branch" style="opacity: 0.35; cursor: not-allowed;">`;
        } else if (t.is_appointment) {
            chkHtml = `<input type="checkbox" class="chk-booking custom-chk" value="${t.booking_id}" disabled title="Appointments cannot be assigned to a doctor" style="opacity: 0.35; cursor: not-allowed;">`;
        } else {
            const isSelected = window.selectedBookingIds.has(String(t.booking_id));
            chkHtml = `<input type="checkbox" class="chk-booking custom-chk" value="${t.booking_id}" ${isSelected ? 'checked' : ''}>`;
        }

        const displayBookingId = (isTrIn && t.transferred_from_booking_id) ? t.transferred_from_booking_id : t.booking_id;
        let idSublabel = "";
        if (isTrOut && t.transferred_to_booking_id) {
            idSublabel = `<div class="mt-1"><span class="badge badge-transfer-out font-monospace shadow-sm" style="font-size:0.72rem;" title="Transferred out to partner branch"><i class="bi bi-box-arrow-up-right me-1"></i>Transferred Out</span></div>`;
        } else if (isTrIn && t.transferred_from_booking_id) {
            idSublabel = `<div class="mt-1"><span class="badge badge-transfer-in font-monospace shadow-sm" style="font-size:0.72rem;" title="Matches original patient receipt #${t.transferred_from_booking_id} (Local Ref #${t.booking_id})"><i class="bi bi-box-arrow-in-right me-1"></i>Transferred In</span></div>`;
        }

        // 6. FINANCIAL COLUMNS (Pic 1 Colorful Labels + Red Due Badge Collectible at Both Branches)
        const discFormatted = formatDiscount(t.discount_type, t.discount_value, t.total_amount, t.net_amount);
        const totalCol = `<div class="text-end fw-semibold tabular-nums text-xs">Rs. ${(t.total_amount || 0).toLocaleString()}</div>`;

        let paidCol = "";
        let dueCol = "";

        // Helper: Green "Cleared - DD/MM/YYYY" box + Due Receipt link when a due was cleared
        const renderClearedBox = () => {
            if (!t.due_cleared_at) return "";
            const tip = `Cleared by ${t.due_cleared_by || 'Staff'}${t.due_cleared_branch ? ' at ' + t.due_cleared_branch : ''}`;
            const recLink = t.last_due_txn_id
                ? `<a href="${baseUrl}/booking/receipt/due/${t.last_due_txn_id}" target="_blank" class="d-inline-block text-success fw-semibold mt-1" style="font-size:0.68rem; text-decoration:none;" title="Print Due Clearance Receipt"><i class="bi bi-printer-fill me-1"></i>Due Receipt</a>`
                : "";
            return `<div><span class="badge bg-success text-white shadow-sm px-2 py-1" style="font-size:0.72rem;" title="${tip}"><i class="bi bi-check-circle-fill me-1"></i>Cleared - ${t.due_cleared_at}</span></div>${recLink}`;
        };

        const renderPayMethodBadge = (methodStr) => {
            const raw = String(methodStr || "").trim();
            if (!raw) return "";
            const low = raw.toLowerCase();
            if (low.includes("+")) {
                return `<span class="badge bg-warning-subtle text-warning-emphasis border border-warning-subtle mt-1" style="font-size:0.64rem;"><i class="bi bi-arrow-left-right me-1"></i>${raw}</span>`;
            }
            if (low.includes("online") || low.includes("bank")) {
                return `<span class="badge bg-primary-subtle text-primary border border-primary-subtle mt-1" style="font-size:0.64rem;"><i class="bi bi-bank2 me-1"></i>${raw}</span>`;
            }
            if (low.includes("card")) {
                return `<span class="badge bg-info-subtle text-info-emphasis border border-info-subtle mt-1" style="font-size:0.64rem;"><i class="bi bi-credit-card me-1"></i>${raw}</span>`;
            }
            return `<span class="badge bg-light text-secondary border mt-1" style="font-size:0.64rem;"><i class="bi bi-cash me-1"></i>${raw}</span>`;
        };

        if (isTrOut) {
            const origCash = Number(t.origin_cash_held ?? t.transferred_cash_held ?? 0);
            const destCash = Number(t.dest_cash_collected ?? 0);
            const totalPaid = Number(t.total_paid_combined ?? (origCash + destCash));
            const destDueVal = Number(t.destination_due || 0);
            const toShort = shortBranchName(t.to_branch_name, "Other Branch");
            const payBadge = totalPaid > 0 ? renderPayMethodBadge(t.payment_type || t.origin_payment_type) : "";
            const origTag = t.origin_payment_type ? ` <span class="text-muted">(${t.origin_payment_type})</span>` : "";
            const destTag = t.dest_payment_type ? ` <span class="text-muted">(${t.dest_payment_type})</span>` : "";

            if (origCash > 0 && destCash > 0) {
                paidCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. ${totalPaid.toLocaleString()}</div>
                    <div>${payBadge}</div>
                    <div class="cash-split-ledger">
                        <div class="cash-split-row"><span class="branch-dot branch-dot-blue"></span><span class="text-muted">This Branch:</span><strong class="text-dark">Rs. ${origCash.toLocaleString()}${origTag}</strong></div>
                        <div class="cash-split-row"><span class="branch-dot branch-dot-purple"></span><span class="text-muted">${toShort}:</span><strong class="text-dark">Rs. ${destCash.toLocaleString()}${destTag}</strong></div>
                    </div>
                </div>`;
            } else if (origCash === 0 && destCash > 0) {
                paidCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. ${destCash.toLocaleString()}</div>
                    <div class="d-flex flex-wrap justify-content-end gap-1">
                        ${renderPayMethodBadge(t.dest_payment_type || t.payment_type)}
                        <span class="badge bg-info-subtle text-dark border border-info-subtle mt-1" style="font-size:0.65rem;"><i class="bi bi-building me-1"></i>At ${toShort}</span>
                    </div>
                </div>`;
            } else {
                paidCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. ${origCash.toLocaleString()}</div>
                    <div class="d-flex flex-wrap justify-content-end gap-1">
                        ${origCash > 0 ? renderPayMethodBadge(t.origin_payment_type || t.payment_type) : ""}
                        <span class="badge bg-success-subtle text-success border border-success-subtle mt-1" style="font-size:0.65rem;"><i class="bi bi-cash-stack me-1"></i>Held Here - ${shortBranchName(t.branch, 'This Branch')}</span>
                    </div>
                </div>`;
            }

            if (destDueVal > 0) {
                dueCol = `<div class="text-end tabular-nums">
                    <span class="badge bg-danger text-white shadow-sm px-2 py-1" style="font-size:0.72rem;">
                        <i class="bi bi-exclamation-circle-fill me-1"></i>Due: Rs. ${destDueVal.toLocaleString()}
                    </span>
                    <div class="text-danger fw-semibold mt-1" style="font-size:0.66rem;">Transferred to ${toShort}</div>
                    <button class="btn btn-sm btn-outline-danger py-0 px-2 mt-1 collect-due-btn" style="font-size:0.68rem;" data-id="${t.booking_id}" data-due="${destDueVal}" title="Collect remaining due at this branch & print receipt">
                        <i class="bi bi-cash-coin me-1"></i>Collect Due
                    </button>
                </div>`;
            } else if (t.due_cleared_at) {
                dueCol = `<div class="text-end tabular-nums">${renderClearedBox()}</div>`;
            } else {
                dueCol = `<div class="text-end tabular-nums">
                    <span class="badge bg-warning text-dark border border-warning-subtle mb-1" style="font-size:0.68rem;"><i class="bi bi-arrow-right-circle me-1"></i>Transferred</span>
                    <div class="text-success fw-semibold" style="font-size:0.72rem;">${toShort}: Rs. 0</div>
                </div>`;
            }
        } else if (isTrIn) {
            const origCash = Number(t.origin_cash_held ?? 0);
            const destCash = Number(t.dest_cash_collected ?? 0);
            const totalPaid = Number(t.total_paid_combined ?? t.received ?? t.paid_amount ?? 0);
            const dueVal = Number(t.balance || t.due_amount || 0);
            const fromShort = shortBranchName(t.from_branch_name, "Booking Branch");
            const payBadge = totalPaid > 0 ? renderPayMethodBadge(t.payment_type || t.origin_payment_type) : "";
            const origTag = t.origin_payment_type ? ` <span class="text-muted">(${t.origin_payment_type})</span>` : "";
            const destTag = t.dest_payment_type ? ` <span class="text-muted">(${t.dest_payment_type})</span>` : "";

            if (origCash > 0 && destCash > 0) {
                paidCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. ${totalPaid.toLocaleString()}</div>
                    <div>${payBadge}</div>
                    <div class="cash-split-ledger">
                        <div class="cash-split-row"><span class="branch-dot branch-dot-blue"></span><span class="text-muted">This Branch:</span><strong class="text-dark">Rs. ${destCash.toLocaleString()}${destTag}</strong></div>
                        <div class="cash-split-row"><span class="branch-dot branch-dot-purple"></span><span class="text-muted">${fromShort}:</span><strong class="text-dark">Rs. ${origCash.toLocaleString()}${origTag}</strong></div>
                    </div>
                </div>`;
            } else if (destCash > 0 && origCash === 0) {
                paidCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. ${destCash.toLocaleString()}</div>
                    <div class="d-flex flex-wrap justify-content-end gap-1">
                        ${renderPayMethodBadge(t.dest_payment_type || t.payment_type)}
                        <span class="badge bg-success-subtle text-success border border-success-subtle mt-1" style="font-size:0.65rem;"><i class="bi bi-cash-stack me-1"></i>Collected Here</span>
                    </div>
                </div>`;
            } else {
                paidCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. ${totalPaid.toLocaleString()}</div>
                    <div class="d-flex flex-wrap justify-content-end gap-1">
                        ${totalPaid > 0 ? renderPayMethodBadge(t.origin_payment_type || t.payment_type) : ""}
                        <span class="badge bg-info-subtle text-dark border border-info-subtle mt-1" style="font-size:0.65rem;"><i class="bi bi-building me-1"></i>Held at ${fromShort}</span>
                    </div>
                </div>`;
            }

            if (dueVal > 0) {
                dueCol = `<div class="text-end tabular-nums">
                    <span class="badge bg-danger text-white shadow-sm px-2 py-1" style="font-size:0.72rem;">
                        <i class="bi bi-exclamation-circle-fill me-1"></i>Due: Rs. ${dueVal.toLocaleString()}
                    </span>
                    <div class="text-danger fw-semibold mt-1" style="font-size:0.66rem;">Transferred from ${t.from_branch_name || 'Origin'}</div>
                    <button class="btn btn-sm btn-outline-danger py-0 px-2 mt-1 collect-due-btn" style="font-size:0.68rem;" data-id="${t.booking_id}" data-due="${dueVal}" title="Collect remaining due at this branch & print receipt">
                        <i class="bi bi-cash-coin me-1"></i>Collect Due
                    </button>
                </div>`;
            } else if (t.due_cleared_at) {
                dueCol = `<div class="text-end tabular-nums">${renderClearedBox()}</div>`;
            } else {
                dueCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-success">Rs. 0</div>
                    <div class="text-muted" style="font-size:0.68rem;">Settled</div>
                </div>`;
            }
        } else {
            const paidVal = Number(t.received || t.paid_amount || 0);
            const dueVal = Number(t.balance || t.due_amount || 0);
            paidCol = `<div class="text-end tabular-nums">
                <div class="fw-bold text-success">Rs. ${paidVal.toLocaleString()}</div>
                ${paidVal > 0 ? `<div>${renderPayMethodBadge(t.payment_type || "Cash")}</div>` : ""}
                ${(paidVal > 0 && (t.is_recalled_transfer || t.is_prior_day_queued) && t.date_formatted) ? `<div class="text-muted mt-1" style="font-size:0.65rem;">Paid: ${t.date_formatted}</div>` : ""}
            </div>`;
            if (dueVal > 0) {
                dueCol = `<div class="text-end tabular-nums">
                    <div class="fw-bold text-danger">Rs. ${dueVal.toLocaleString()}</div>
                    <button class="btn btn-sm btn-outline-danger py-0 px-2 mt-1 collect-due-btn" style="font-size:0.68rem;" data-id="${t.booking_id}" data-due="${dueVal}" title="Collect remaining due & print receipt">
                        <i class="bi bi-cash-coin me-1"></i>Collect
                    </button>
                </div>`;
            } else if (t.due_cleared_at) {
                dueCol = `<div class="text-end tabular-nums">${renderClearedBox()}</div>`;
            } else {
                dueCol = `<div class="text-end fw-bold text-success tabular-nums">Rs. 0</div>`;
            }
        }

        const isTechAttended = Boolean(t.tech_attended || t.tech_work_status === "Attended" || t.tech_work_status === "Done");
        const techDriveBookingId = (isTrOut && t.transferred_to_booking_id) ? t.transferred_to_booking_id : t.booking_id;
        const techStatusCapsule = `<div><a href="${baseUrl}/booking/view/technician-drive?booking_id=${techDriveBookingId}" target="_blank" rel="opener" class="tech-status-capsule ${isTechAttended ? 'is-attended' : 'is-waiting'}" title="Open ${escR(t.patient_name)}'s docket in Technician Drive"><i class="bi ${isTechAttended ? 'bi-check-circle-fill' : 'bi-clock-fill'}"></i>${isTechAttended ? 'Attended' : 'Waiting'}</a></div>`;

        rowsToAdd.push([
            chkHtml,
            `<div class="tabular-nums">
                <div class="fw-bold fs-6" title="${isTrIn && t.transferred_from_booking_id ? `Original Patient Bill ID #${displayBookingId} (Internal Ref #${t.booking_id})` : `Booking #${displayBookingId}`}">#${displayBookingId}</div>
                ${idSublabel}
                <div class="text-dark font-monospace mt-1" style="font-size:0.78rem;">${t.date_formatted || t.date}</div>
                ${t.time_formatted ? `<div class="text-muted font-monospace" style="font-size:0.72rem;"><i class="bi bi-clock me-1"></i>${t.time_formatted}</div>` : ''}
                <div class="text-muted mt-1" style="font-size:0.70rem;"><i class="bi bi-person me-1"></i>By: ${t.created_by || 'Staff'}</div>
            </div>`,
            `<div>
                <div class="fw-bold text-primary"><span class="view-full-details patient-name-link" data-id="${t.booking_id}" title="Click to open Full Booking Details">${t.patient_name}</span>${apptBadge}</div>
                <div class="booking-mr-compact">MR: ${escR(t.mr_no || 'N/A')}</div>
                ${techStatusCapsule}
                ${transferPill}${sentBadge}
            </div>`,
            testHtml,
            referralHtml,
            totalCol,
            `<div class="text-end tabular-nums text-xs ${discFormatted !== '-' ? 'text-warning fw-semibold' : 'text-muted'}">${discFormatted}</div>`,
            paidCol,
            dueCol,
            actions
        ]);
    });

    dtable.rows.add(rowsToAdd);
    if (prevSearch) {
        dtable.search(prevSearch);
    }
    dtable.draw(false);
    rebindTableEvents();
}
function rebindTableEvents() {
    $("#testReg_table").off("click", ".view-full-details").on("click", ".view-full-details", function () {
        const bookingId = $(this).data("id");
        openFullDetailsModal(bookingId);
    });

    $("#testReg_table").off("click", ".convert-appointment").on("click", ".convert-appointment", function () {
        const bookingId = $(this).data("id");
        Swal.fire({
            title: "Confirm Appointment?",
            text: "Convert this appointment to a confirmed booking? Films will be deducted from inventory now.",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#198754",
            confirmButtonText: "Yes, Confirm Booking",
            showLoaderOnConfirm: true,
            preConfirm: () => {
                return axios.post(`${baseUrl}/booking/convert/${bookingId}`, { target_type: "normal" })
                    .then(res => res.data)
                    .catch(err => {
                        Swal.showValidationMessage(`Conversion failed: ${err.response?.data?.error || err.message}`);
                    });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((result) => {
            if (result.isConfirmed) {
                Swal.fire({ title: "Success", text: "Appointment confirmed as a booking.", icon: "success", timer: 2000, showConfirmButton: false });
                getAllTestBookings();
            }
        });
    });

    $("#testReg_table").off("click", ".convert-to-appointment").on("click", ".convert-to-appointment", function () {
        const bookingId = $(this).data("id");

        // Client-side guard: check for issued films before hitting the server
        let bookingData = window.bookingsMap[bookingId];
        if (bookingData && bookingData.test_booking_details) {
            let issuedTests = bookingData.test_booking_details.filter(t => t.film_issued === true);
            if (issuedTests.length > 0) {
                Swal.fire({
                    icon: 'error',
                    title: 'Cannot Revert to Appointment',
                    html: `<b>${issuedTests.length} test(s)</b> have films already marked as <b>ISSUED</b>.<br>` +
                          `Revert all film statuses to <b>Pending</b> before converting.`,
                    confirmButtonColor: "#d33"
                });
                return;
            }
        }

        Swal.fire({
            title: "Revert to Appointment?",
            html: "This will <b>refund all consumed films</b> back to inventory and mark this booking as an Appointment again.<br><br>" +
                  "<small class='text-muted'>No cash is moved. The booking remains on the books.</small>",
            icon: "question",
            showCancelButton: true,
            confirmButtonColor: "#0d6efd",
            confirmButtonText: "Yes, Revert to Appointment",
            showLoaderOnConfirm: true,
            preConfirm: () => {
                return axios.post(`${baseUrl}/booking/convert/${bookingId}`, { target_type: "appointment" })
                    .then(res => res.data)
                    .catch(err => {
                        Swal.showValidationMessage(`Failed: ${err.response?.data?.error || err.message}`);
                    });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then((result) => {
            if (result.isConfirmed) {
                let msg = result.value.message || "Booking reverted to Appointment.";
                if (result.value.films_refunded > 0) {
                    msg += ` (${result.value.films_refunded} films returned to inventory)`;
                }
                Swal.fire({ title: "Reverted", text: msg, icon: "success", timer: 2500, showConfirmButton: false });
                getAllTestBookings();
            }
        });
    });

    $("#testReg_table").off("click", ".comment-booking").on("click", ".comment-booking", function () {
        let bookingId = $(this).data("id");
        window.open(`${baseUrl}/booking/view/technician-drive?booking_id=${bookingId}`, "_blank");
    });

    $("#testReg_table").off("click", ".edit-films").on("click", ".edit-films", function () {
        const bookingId = $(this).data("id");
        const $testSelect = $("#testIdSelect");
        $("#bookingIdInput").val(bookingId);
        $("#changedFilmsInput, #reasonInput, #currentFilmsInput").val("");
        $testSelect.html('<option value="">Loading tests...</option>');

        myshowLoader();
        axios.get(`${baseUrl}/booking/get-films-by-booking/${bookingId}`)
            .then(res => {
                grandTotalFilms = Number(res.data.grand_total_films) || 0;
                $("#totalFilmsUsedInput").val(grandTotalFilms);
                $testSelect.empty().append('<option value="">-- Select Test --</option>');
                (res.data.details || []).forEach(item => {
                    let opt = $('<option>', { value: item.test_id, text: item.test_name }).data('films', item.films_used);
                    $testSelect.append(opt);
                });
                $("#filmsModal").modal("show");
            })
            .finally(() => myhideLoader());
    });

    $("#testReg_table").off("click", ".edit-share").on("click", ".edit-share", function () {
        let bookingId = $(this).data("id");
        let currentShare = $(this).data("share");
        $("#shareUpdateBookingId").val(bookingId);
        if (!currentShare || currentShare == 0 || currentShare == "0") {
            $("#shareProviderSelect").val("").trigger('change');
        } else {
            $("#shareProviderSelect").val(currentShare).trigger('change');
        }
        $("#updateShareModal").modal("show");
    });

    $("#testReg_table").off("click", ".issue-share-btn").on("click", ".issue-share-btn", function () {
        let bookingId = $(this).data("id");
        let booking = window.bookingsMap[bookingId];
        if (!booking) {
            showToastMessage("error", "Booking data not found.");
            return;
        }

        $("#issueShareBookingId").val(bookingId);
        let titleText = `#${bookingId}`;
        if (booking.is_transferred_out) {
            titleText += ` (Transferred Out -> ${booking.to_branch_name || 'Destination'})`;
        } else if (booking.is_transferred_in) {
            titleText += ` (Transferred In <- ${booking.from_branch_name || 'Origin'})`;
        }
        $("#issueShareBookingTitle").text(titleText);
        $("#issueSharePatientName").text(booking.patient_name || '—');

        let branchName = (typeof currentSessionBranchName !== 'undefined' && currentSessionBranchName)
            ? currentSessionBranchName
            : (booking.is_transferred_out ? (booking.from_branch_name || "Current Branch") : (booking.to_branch_name || "Current Branch"));
        $("#issueShareBranchLabel").text(branchName);

        $("#staffNonDrSelect .temp-transfer-ref-opt, #issueShareProviderSelect .temp-transfer-ref-opt").remove();

        const isStaffUser = (typeof userRole !== "undefined" && String(userRole).toLowerCase() === "staff");
        if (isStaffUser) {
            $("#adminShareProviderWrap").addClass("d-none");
            $("#staffShareRecipientWrap").removeClass("d-none");

            const drId = booking.referred_dr_id ? String(booking.referred_dr_id) : "";
            const drName = booking.referred_dr || "No Referring Doctor";
            $("#staffLockedDoctorId").val(drId);
            $("#staffLockedDoctorName").text(drName);
            $("#btnShareModeDr").prop("disabled", !drId);

            // Original non-doctor: prefer referred_non_dr_id, else existing non-dr share/give_share_to
            let origNonDrId = booking.referred_non_dr_id ? String(booking.referred_non_dr_id) : "";
            let origNonDrName = booking.referred_non_dr || "";
            if (!origNonDrId && booking.give_share_to && window.referredProvidersMap) {
                const p = window.referredProvidersMap[booking.give_share_to];
                if (p && !p.is_doctor && p.type !== true) {
                    origNonDrId = String(booking.give_share_to);
                    origNonDrName = p.name || origNonDrName;
                }
            }
            if (!origNonDrId && booking.referral_share && booking.referral_share.referred_id && window.referredProvidersMap) {
                const p = window.referredProvidersMap[booking.referral_share.referred_id];
                if (p && !p.is_doctor && p.type !== true) {
                    origNonDrId = String(booking.referral_share.referred_id);
                    origNonDrName = p.name || origNonDrName;
                }
            }
            if (!origNonDrName && booking.give_share_to_name && booking.give_share_to_is_doctor === false) {
                origNonDrName = booking.give_share_to_name;
            }
            if (origNonDrId && !$(`#staffNonDrSelect option[value="${origNonDrId}"]`).length) {
                const safeLabel = (origNonDrName || `Provider #${origNonDrId}`).replace(/</g, "&lt;").replace(/>/g, "&gt;");
                $("#staffNonDrSelect").append(`<option class="temp-transfer-ref-opt" value="${origNonDrId}">${safeLabel}</option>`);
            }
            $("#staffNonDrSelect").val(origNonDrId || "").trigger("sync-searchable");

            // Default to Non-Dr if no Dr on booking OR existing share/give_share_to is Non-Dr
            let defaultToNonDr = !drId;
            if (!defaultToNonDr) {
                const activeId = (booking.referral_share && booking.referral_share.referred_id) || booking.give_share_to;
                const activeProv = (activeId && window.referredProvidersMap) ? window.referredProvidersMap[activeId] : null;
                if ((activeProv && !activeProv.is_doctor && activeProv.type !== true) || (!activeProv && booking.give_share_to_is_doctor === false)) {
                    defaultToNonDr = true;
                }
            }
            setStaffShareMode(defaultToNonDr ? "nondr" : "dr");
        } else {
            $("#staffShareRecipientWrap").addClass("d-none");
            $("#adminShareProviderWrap").removeClass("d-none");

            let providerId = "";
            let providerName = "";
            if (booking.referral_share && booking.referral_share.referred_id) {
                providerId = booking.referral_share.referred_id;
                providerName = booking.referral_share.referred_name || booking.give_share_to_name || "";
            } else if (booking.give_share_to) {
                providerId = booking.give_share_to;
                providerName = booking.give_share_to_name || booking.referred_dr || booking.referred_non_dr || "";
            } else if (booking.referred_dr_id) {
                providerId = booking.referred_dr_id;
                providerName = booking.referred_dr || "";
            }
            if (providerId && !$(`#issueShareProviderSelect option[value="${providerId}"]`).length) {
                const safeLabel = (providerName || `Provider #${providerId}`).replace(/</g, "&lt;").replace(/>/g, "&gt;");
                $("#issueShareProviderSelect").append(`<option class="temp-transfer-ref-opt" value="${providerId}">${safeLabel}</option>`);
            }
            $("#issueShareProviderSelect").val(providerId || "").trigger("change").trigger("sync-searchable");
        }

        let suggestedAmount = 500;
        if (booking.referral_share && booking.referral_share.share_amount) {
            suggestedAmount = booking.referral_share.share_amount;
        }
        $("#issueShareAmountInput").val(suggestedAmount);
        $("#issueShareNotesInput").val("");

        $("#issueShareModal").modal("show");
    });

    // Film Issue & Untick History Modal (Synced Across Both Branches)
    $("#testReg_table").off("click", ".film-history-btn").on("click", ".film-history-btn", function () {
        const bookingId = $(this).data("id");
        const booking = window.bookingsMap[bookingId] || {};

        $("#fhBookingBadge").text(`#${bookingId}`);
        $("#fhPatientName").text(booking.patient_name || "—");
        $("#fhMrNo").text(booking.mr_no || "—");
        $("#fhLinkedNote").html("");
        $("#fhTableBody").empty();
        $("#fhEmpty").addClass("d-none");
        $("#fhTableWrap").addClass("d-none");
        $("#fhLoading").removeClass("d-none");
        $("#filmHistoryModal").modal("show");

        axios.get(`${baseUrl}/booking/film-issue-history/${bookingId}`)
            .then(res => {
                const d = res.data || {};
                const hist = d.history || [];
                const linked = d.linked_booking_ids || [];
                if (linked.length > 1) {
                    $("#fhLinkedNote").html(`<span class="badge bg-warning text-dark"><i class="bi bi-arrow-left-right me-1"></i>Synced across Bookings: ${linked.map(x => '#' + x).join(' &harr; ')}</span>`);
                }
                if (hist.length === 0) {
                    $("#fhEmpty").removeClass("d-none");
                } else {
                    let rowsHtml = "";
                    hist.forEach(item => {
                        const isIssued = String(item.action).toLowerCase() === "issued";
                        const badgeHtml = isIssued
                            ? `<span class="badge bg-success"><i class="bi bi-check-circle-fill me-1"></i>Issued</span>`
                            : `<span class="badge bg-danger"><i class="bi bi-check2-square me-1"></i>Films Received</span>`;
                        rowsHtml += `
                        <tr>
                            <td class="fw-semibold">${item.test_name}</td>
                            <td class="text-center">${badgeHtml}</td>
                            <td><i class="bi bi-person me-1 text-muted"></i>${item.user_name}</td>
                            <td><span class="badge bg-light text-dark border">${item.branch_name}</span></td>
                            <td class="text-end font-monospace text-muted">${item.datetime}</td>
                        </tr>`;
                    });
                    $("#fhTableBody").html(rowsHtml);
                    $("#fhTableWrap").removeClass("d-none");
                }
            })
            .catch(err => {
                handleAxiosError(err);
                $("#fhEmpty").removeClass("d-none").text("Failed to load film history.");
            })
            .finally(() => $("#fhLoading").addClass("d-none"));
    });

    // Collect Due Directly (Works at BOTH Origin and Destination Branches)
    $("#testReg_table").off("click", ".collect-due-btn").on("click", ".collect-due-btn", function () {
        const bookingId = $(this).data("id");
        const remainingDue = Number($(this).data("due") || 0);
        const booking = window.bookingsMap[bookingId] || {};

        let transferNote = "";
        if (booking.is_transferred_out) {
            transferNote = `<div class="alert alert-warning py-1 px-2 small mb-2"><i class="bi bi-arrow-left-right me-1"></i>Transferred to <strong>${booking.to_branch_name || 'Destination'}</strong>. Collecting here immediately updates the balance at both branches.</div>`;
        } else if (booking.is_transferred_in) {
            transferNote = `<div class="alert alert-warning py-1 px-2 small mb-2"><i class="bi bi-arrow-left-right me-1"></i>Transferred from <strong>${booking.from_branch_name || 'Origin'}</strong>. Collecting here immediately updates the balance at both branches.</div>`;
        }

        Swal.fire({
            title: `<span class="text-danger"><i class="bi bi-cash-coin me-1"></i>Collect Remaining Due</span>`,
            html: `
                <div class="text-start small">
                    ${transferNote}
                    <div class="bg-light border rounded p-2 mb-3">
                        <div class="d-flex justify-content-between mb-1">
                            <span class="text-muted">Patient:</span>
                            <strong>${booking.patient_name || 'Patient'} (#${bookingId})</strong>
                        </div>
                        <div class="d-flex justify-content-between">
                            <span class="text-muted">Remaining Due:</span>
                            <strong class="text-danger">Rs. ${remainingDue.toLocaleString()}</strong>
                        </div>
                    </div>
                    <div class="mb-2">
                        <label class="form-label fw-bold mb-1">Amount to Collect (Rs.) *</label>
                        <input type="number" id="swalDuePayAmt" class="form-control form-control-sm fw-bold" value="${remainingDue}" min="1" max="${remainingDue}" step="1">
                    </div>
                    <div class="mb-1">
                        <label class="form-label fw-bold mb-1">Payment Method *</label>
                        <select id="swalDuePayType" class="form-select form-select-sm">
                            <option value="Cash" selected>Cash</option>
                            <option value="Online">Online / Bank Transfer</option>
                            <option value="Card">Card</option>
                        </select>
                    </div>
                </div>
            `,
            showCancelButton: true,
            confirmButtonColor: "#198754",
            confirmButtonText: '<i class="bi bi-check-lg me-1"></i>Collect Payment',
            showLoaderOnConfirm: true,
            preConfirm: () => {
                const amt = parseFloat(document.getElementById("swalDuePayAmt").value);
                const pType = document.getElementById("swalDuePayType").value;
                if (isNaN(amt) || amt <= 0) {
                    Swal.showValidationMessage("Enter a valid amount greater than 0.");
                    return false;
                }
                if (amt > remainingDue) {
                    Swal.showValidationMessage(`Amount cannot exceed remaining due (Rs. ${remainingDue.toLocaleString()}).`);
                    return false;
                }
                return axios.post(`${baseUrl}/booking/clear-due/${bookingId}`, {
                    amount: amt,
                    payment_type: pType
                })
                .then(r => r.data)
                .catch(e => {
                    Swal.showValidationMessage(e.response?.data?.error || e.message || "Failed to clear due.");
                });
            },
            allowOutsideClick: () => !Swal.isLoading()
        }).then(result => {
            if (result.isConfirmed && result.value) {
                const paidNow = Number(result.value.paid_now || 0).toLocaleString();
                const remDue = Number(result.value.remaining_due || 0);
                const txnId = result.value.transaction_id;

                // Automatically open the official Due Clearance Receipt (same as Manage Dues page)
                if (txnId) {
                    const receiptUrl = `${baseUrl}/booking/receipt/due/${txnId}`;
                    window.open(receiptUrl, "_blank");
                    Swal.fire({
                        icon: "success",
                        title: remDue <= 0 ? "Due Fully Cleared!" : "Partial Payment Collected",
                        html: `<div class="small">Collected <strong>Rs. ${paidNow}</strong>${remDue > 0 ? `<br>Remaining Due: <strong class="text-danger">Rs. ${remDue.toLocaleString()}</strong>` : `<br><span class="badge bg-success mt-1">Fully Cleared</span>`}</div>`,
                        showCancelButton: true,
                        confirmButtonColor: "#198754",
                        confirmButtonText: '<i class="bi bi-printer-fill me-1"></i>Print Due Receipt',
                        cancelButtonText: "Close"
                    }).then(r2 => {
                        if (r2.isConfirmed) {
                            window.open(receiptUrl, "_blank");
                        }
                    });
                } else {
                    showToastMessage("success", `Collected Rs. ${paidNow} successfully!`);
                }
                getAllTestBookings();
            }
        });
    });


}

// ---------------------------------------------------------
// 7. HELPER FUNCTIONS
// ---------------------------------------------------------

function loadShareProviders() {
    axios.get(baseUrl + "/registrations/referred/list")
        .then(res => {
            let data = res.data || [];
            window.referredProvidersMap = {};
            data.forEach(d => { window.referredProvidersMap[d.id] = d; });
            
            let $select = $("#shareProviderSelect");
            $select.empty().append('<option value="">-- No Share --</option>');

            let $issueSelect = $("#issueShareProviderSelect");
            if ($issueSelect.length) {
                $issueSelect.empty().append('<option value="">-- Select Provider --</option>');
            }
            let $staffNonDrSelect = $("#staffNonDrSelect");
            if ($staffNonDrSelect.length) {
                $staffNonDrSelect.empty().append('<option value="">-- Select Non-Doctor / Agent --</option>');
            }

            let doctors = data.filter(d => d.is_doctor || d.type === true);
            let others = data.filter(d => !d.is_doctor && d.type !== true);

            if (doctors.length > 0) {
                let $g1 = $('<optgroup label="Doctors">');
                let $g2 = $('<optgroup label="Doctors">');
                doctors.forEach(d => { 
                    $g1.append(`<option value="${d.id}">${d.name}</option>`); 
                    $g2.append(`<option value="${d.id}">${d.name}</option>`); 
                });
                $select.append($g1);
                if ($issueSelect.length) $issueSelect.append($g2);
            }
            if (others.length > 0) {
                let $g1 = $('<optgroup label="Non-Doctors / Agents">');
                let $g2 = $('<optgroup label="Non-Doctors / Agents">');
                others.forEach(d => { 
                    $g1.append(`<option value="${d.id}">${d.name}</option>`); 
                    $g2.append(`<option value="${d.id}">${d.name}</option>`); 
                    if ($staffNonDrSelect.length) {
                        $staffNonDrSelect.append(`<option value="${d.id}">${d.name}</option>`);
                    }
                });
                $select.append($g1);
                if ($issueSelect.length) $issueSelect.append($g2);
            }
            if ($issueSelect.length) $issueSelect.trigger("sync-searchable");
            if ($staffNonDrSelect.length) $staffNonDrSelect.trigger("sync-searchable");
        })
        .catch(err => console.error("Failed to load providers", err));
}

function renderTestStatusCard(bookingId, testId, isIssued, testTitle = null, readOnly = false) {
    const isChecked = isIssued ? 'checked' : '';
    const theme = isIssued ? 'status-issued' : 'status-pending';
    const titleHtml = testTitle 
        ? `<span class="test-title fw-bold text-uppercase">${testTitle}</span>` 
        : '';

    const rightControlHtml = readOnly
        ? `<span class="badge ${isIssued ? 'bg-success-subtle text-success border border-success-subtle' : 'bg-warning-subtle text-warning-emphasis border border-warning-subtle'} ms-2 flex-shrink-0" style="font-size:0.64rem;" title="Live status from destination branch (read-only here)">
               <i class="bi ${isIssued ? 'bi-check-circle-fill' : 'bi-clock'} me-1"></i>${isIssued ? 'Issued' : 'Pending'}
           </span>`
        : `<div class="form-check form-switch m-0 ms-2">
               <input class="form-check-input film-issue-toggle modern-switch" type="checkbox" 
                   ${isChecked} data-booking-id="${bookingId}" data-test-id="${testId}">
           </div>`;

    return `
    <div class="test-status-card ${theme} d-flex align-items-center justify-content-between px-2 py-1 rounded-2" data-booking-id="${bookingId}" data-test-id="${testId}">
        <div class="d-flex flex-column">
            ${titleHtml}
            <span class="status-indicator small fw-bold">${isIssued ? 'ISSUED' : 'NOT ISSUED'}</span>
        </div>
        ${rightControlHtml}
    </div>`;
}

function updateFilmIssueUI(bookingId, testId, isIssued) {
    const $cards = $(`.test-status-card[data-booking-id="${bookingId}"][data-test-id="${testId}"]`);
    $cards.each(function () {
        const $card = $(this);
        const $statusLabel = $card.find('.status-indicator');
        const $toggle = $card.find('.film-issue-toggle');

        $toggle.prop('checked', isIssued);
        if (isIssued) {
            $card.removeClass('status-pending').addClass('status-issued');
            $statusLabel.text('ISSUED');
        } else {
            $card.removeClass('status-issued').addClass('status-pending');
            $statusLabel.text('NOT ISSUED');
        }
    });

    // Also update window.bookingsMap if present
    if (window.bookingsMap && window.bookingsMap[bookingId]) {
        let tests = window.bookingsMap[bookingId].test_booking_details;
        if (tests) {
            let tObj = tests.find(x => x.id === testId);
            if (tObj) tObj.film_issued = isIssued;
        }
    }
}

$(document).on("change", ".film-issue-toggle", function () {
    const $toggle = $(this);
    const bookingId = $toggle.data("booking-id");
    const testId = $toggle.data("test-id");
    const isIssued = $toggle.is(":checked");

    // Revert checkbox to previous state immediately — only apply after confirm
    $toggle.prop('checked', !isIssued);

    Swal.fire({
        title: isIssued ? 'Mark film as issued?' : 'Mark film as pending?',
        icon: 'question',
        showCancelButton: true,
        confirmButtonText: 'Yes',
        cancelButtonText: 'No'
    }).then((result) => {
        if (result.isConfirmed) {
            updateFilmIssueUI(bookingId, testId, isIssued);
            const $cards = $(`.test-status-card[data-booking-id="${bookingId}"][data-test-id="${testId}"]`);
            $cards.css('opacity', '0.6');

            axios.post(baseUrl + "/booking/update-film-status", {
                booking_id: bookingId, test_id: testId, film_issued: isIssued
            })
                .then(() => {
                    showToastMessage("success", "Film status updated");
                })
                .catch(err => {
                    updateFilmIssueUI(bookingId, testId, !isIssued);
                    handleAxiosError(err);
                })
                .finally(() => $cards.css('opacity', '1'));
        }
        // On cancel/dismiss: checkbox already reverted, do nothing
    });
});

$(document).on("input", "#changedFilmsInput", function () {
    $("#totalFilmsUsedInput").val(grandTotalFilms + (Number($(this).val()) || 0));
});

$(document).on("change", "#testIdSelect", function () {
    $("#currentFilmsInput").val($(this).find(':selected').data('films') || 0);
});

function updateBulkButtonState() {
    const count = window.selectedBookingIds.size;
    $("#selectedCountBadge").text(count);
    count > 0 ? $("#btnBulkAssign").fadeIn() : $("#btnBulkAssign").fadeOut();
}

function handleAxiosError(err) {
    showToastMessage("error", err.response?.data?.error || err.message);
}

function fetchComments(bookingId) {
    myshowLoader();
    axios.get(baseUrl + "/booking/comments/" + bookingId)
        .then(res => {
            let comments = res.data.comments || [];
            $("#commentsHistory").data("comments", comments);
            loadComments(comments);
        })
        .finally(() => myhideLoader());
}

function loadComments(comments) {
    let html = comments.length ? "" : `<div class="text-muted text-center py-2">No comments yet.</div>`;
    comments.forEach(c => {
        html += `
            <div class="timeline-item d-flex">
                <div class="timeline-icon"><span class="rounded-circle bg-success d-inline-flex align-items-center justify-content-center" style="width:28px; height:28px;"><i class="bi bi-person-fill-check text-white" style="font-size: 14px;"></i></span></div>
                <div class="timeline-content ms-3 flex-grow-1">
                    <div class="card pb-2 px-3 border-0 shadow-sm bg-light">
                        <div class="d-flex justify-content-between mt-2">
                            <strong>${c.user_name} <span class="badge bg-secondary" style="font-size:10px">${c.role}</span></strong>
                            <small class="text-muted">${c.datetime}</small>
                        </div>
                        <div class="mt-1">${c.comment}</div>
                    </div>
                </div>
            </div>`;
    });
    $("#commentsHistory").html(html);
}

// ---------------------------------------------------------
// 8. FULL BOOKING DETAILS MODAL
// ---------------------------------------------------------

function openFullDetailsModal(bookingId) {
    // Reset state & show skeleton
    $('#fdSkeleton').show();
    $('#fdContent').hide();
    $('#fdBookingTitle').text('Loading…');
    $('#fdBadgesRow').html('');
    $('#fdPrintBtn').attr('href', baseUrl + '/booking/print-details/' + bookingId);
    $('#fullDetailsModal').modal('show');

    axios.get(baseUrl + '/booking/full-details/' + bookingId)
        .then(function(res) {
            renderFullDetails(res.data);
            $('#fdSkeleton').hide();
            $('#fdContent').show();
        })
        .catch(function(err) {
            $('#fdSkeleton').hide();
            $('#fdContent').show().html(
                '<div class="alert alert-danger"><i class="bi bi-exclamation-triangle-fill me-2"></i>' +
                (err.response?.data?.error || 'Failed to load booking details.') + '</div>'
            );
        });
}

function renderFullDetails(d) {
    // --- Header ---
    const mrText = d.mr_no || '—';
    $('#fdBookingTitle').html(
        '<i class="bi bi-bookmark-fill me-1"></i> Booking #' + (d.display_booking_id || d.booking_id) +
        ' &nbsp;<span class="text-warning small" style="cursor:pointer;" id="fdCopyMrBtn" title="Click to copy MR No">MR: ' + mrText + ' <i class="bi bi-clipboard-fill" style="font-size:0.75rem;"></i></span>'
    );
    $('#fdCopyMrBtn').off('click').on('click', function() {
        if (d.mr_no) {
            navigator.clipboard.writeText(d.mr_no).then(function() {
                showToastMessage('success', 'MR No copied to clipboard: ' + d.mr_no);
            });
        }
    });

    let badges = '';
    const routeLabel = (d.origin_branch_short && d.dest_branch_short && d.origin_branch_short !== d.dest_branch_short)
        ? ` &bull; ${d.origin_branch_short} &rarr; ${d.dest_branch_short}`
        : '';
    if (d.is_appointment) {
        badges += '<span class="badge bg-info text-dark"><i class="bi bi-calendar-check me-1"></i>Appointment</span> ';
    }
    if (d.is_transferred_in) {
        badges += `<span class="badge bg-warning text-dark"><i class="bi bi-box-arrow-in-right me-1"></i>Transferred In${routeLabel}</span> `;
    } else if (d.is_transferred_out) {
        badges += `<span class="badge bg-warning text-dark"><i class="bi bi-box-arrow-up-right me-1"></i>Transferred Out${routeLabel}</span> `;
    }
    if (!d.is_appointment && !d.is_transferred_in && !d.is_transferred_out) {
        badges += '<span class="badge bg-secondary">Normal</span> ';
    }

    // Financial status badge
    let finBadge = '';
    if (d.is_refunded) {
        finBadge = '<span class="badge bg-danger"><i class="bi bi-arrow-counterclockwise me-1"></i>REFUNDED</span>';
    } else if (d.is_deleted) {
        finBadge = '<span class="badge bg-dark border border-danger text-danger"><i class="bi bi-trash3-fill me-1"></i>DELETED</span>';
    } else {
        if (d.due_amount <= 0) {
            finBadge = '<span class="badge bg-success"><i class="bi bi-check-circle me-1"></i>Paid</span>';
        } else if (d.paid_amount > 0 && d.due_amount > 0) {
            finBadge = '<span class="badge bg-warning text-dark"><i class="bi bi-exclamation-circle me-1"></i>Partial</span>';
        } else {
            finBadge = '<span class="badge bg-danger"><i class="bi bi-x-circle me-1"></i>Unpaid</span>';
        }
        if (d.refund_info && d.refund_info.status === 'PendingApproval') {
            finBadge += ' <span class="badge bg-warning text-dark"><i class="bi bi-hourglass-split me-1"></i>Refund Approval Pending</span>';
        }
    }
    badges += finBadge;
    $('#fdBadgesRow').html(badges);

    // Refund / Pending Approval / Deleted banner
    const _escVb = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    $('#fdRefundStatusBanner').remove();
    if (d.is_refunded && d.refund_info) {
        const ri = d.refund_info;
        $('#fdContent').prepend(`
            <div id="fdRefundStatusBanner" class="alert alert-danger border-danger shadow-sm mb-3 py-2 px-3 small">
                <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-1">
                    <div class="fw-bold fs-6"><i class="bi bi-arrow-counterclockwise me-1"></i>Case Refunded &mdash; Rs. ${Number(ri.refund_amount || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}</div>
                    <span class="badge bg-success"><i class="bi bi-shield-check me-1"></i>Approved by ${_escVb(ri.approved_by || 'Admin')} (${_escVb(ri.approval_source || 'Admin PIN')})</span>
                </div>
                <div class="row g-2 mt-1">
                    <div class="col-md-4"><i class="bi bi-person-fill me-1"></i><strong>Refunded By:</strong> ${_escVb(ri.refunded_by || 'Staff')}</div>
                    <div class="col-md-4"><i class="bi bi-clock-fill me-1"></i><strong>Refund Time:</strong> ${_escVb(ri.refunded_at || '—')}</div>
                    <div class="col-md-4"><i class="bi bi-building me-1"></i><strong>Refunding Branch:</strong> ${_escVb(ri.refunding_branch || '—')}</div>
                </div>
                ${ri.reason ? `<div class="mt-2 pt-2 border-top border-danger border-opacity-25"><strong>Reason:</strong> ${_escVb(ri.reason)}</div>` : ''}
            </div>
        `);
    } else if (d.refund_info && d.refund_info.status === 'PendingApproval') {
        const pi = d.refund_info;
        $('#fdContent').prepend(`
            <div id="fdRefundStatusBanner" class="alert alert-warning border-warning shadow-sm mb-3 py-2 px-3 small">
                <div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-1">
                    <div class="fw-bold fs-6 text-dark"><i class="bi bi-hourglass-split me-1"></i>Refund Approval Pending (REQ-${_escVb(pi.request_id || '')}) &mdash; Rs. ${Number(pi.refund_amount || 0).toLocaleString(undefined, {minimumFractionDigits: 2})}</div>
                    <span class="badge bg-warning text-dark border border-dark">Awaiting Admin Approval</span>
                </div>
                <div class="row g-2 mt-1 text-dark">
                    <div class="col-md-4"><i class="bi bi-person-fill me-1"></i><strong>Requested By:</strong> ${_escVb(pi.requested_by || 'Staff')}</div>
                    <div class="col-md-4"><i class="bi bi-clock-fill me-1"></i><strong>Requested At:</strong> ${_escVb(pi.requested_at || '—')}</div>
                    <div class="col-md-4"><i class="bi bi-building me-1"></i><strong>Branch:</strong> ${_escVb(pi.refunding_branch || '—')}</div>
                </div>
                ${pi.reason ? `<div class="mt-2 pt-2 border-top border-dark border-opacity-25 text-dark"><strong>Reason:</strong> ${_escVb(pi.reason)}</div>` : ''}
            </div>
        `);
    } else if (d.is_deleted && d.deleted_info) {
        const di = d.deleted_info;
        $('#fdContent').prepend(`
            <div id="fdRefundStatusBanner" class="alert alert-dark border-danger shadow-sm mb-3 py-2 px-3 small">
                <div class="fw-bold text-danger mb-1"><i class="bi bi-trash3-fill me-1"></i>Booking Permanently Deleted</div>
                <div><strong>Deleted By:</strong> ${_escVb(di.deleted_by || 'Admin')} &bull; <strong>Time:</strong> ${_escVb(di.deleted_at || '—')}</div>
                ${di.reason ? `<div class="mt-1"><strong>Reason:</strong> ${_escVb(di.reason)}</div>` : ''}
            </div>
        `);
    }

    // --- Patient ---
    $('#fdPatientName').text(d.patient_name || '—');
    $('#fdPatientMeta').text(
        (d.age != null ? d.age + ' ' + (d.age_unit || 'Years') : '—') + ' • ' + (d.gender || '—')
    );
    $('#fdPatientPhone').text(d.contact_no || '—');
    $('#fdBookingDate').html('<i class="bi bi-calendar3 me-1"></i>' + (d.created_at || '—'));
    $('#fdBookingCreatedBy').html('<i class="bi bi-person-check me-1"></i>Created by: <strong>' + (d.created_by_name || '—') + '</strong>');
    if (d.updated_at) {
        $('#fdBookingUpdated').html('<i class="bi bi-pencil-square me-1 text-warning"></i>Updated: ' + d.updated_at + (d.updated_by_name ? ' by <strong>' + d.updated_by_name + '</strong>' : '')).show();
    } else {
        $('#fdBookingUpdated').text('').hide();
    }
    $('#fdBranchName').text(d.branch_name || d.booking_branch_name || '—');

    // --- Referral ---
    $('#fdReferredDr').text(d.referred_dr_name || '—');
    $('#fdReferredDrContact').text(d.referred_dr_contact ? ' (' + d.referred_dr_contact + ')' : '');
    $('#fdReferredNonDr').text(d.referred_non_dr_name || '—');
    $('#fdReferredNonDrContact').text(d.referred_non_dr_contact ? ' (' + d.referred_non_dr_contact + ')' : '');
    $('#fdGiveShareTo').text(d.give_share_to_name || '—');

    // Share status chip
    let shareHtml = '<span class="text-muted small fst-italic">No referral share record.</span>';
    if (d.referral_share) {
        let s = d.referral_share;
        let chip = s.is_paid
            ? '<span class="badge bg-success"><i class="bi bi-check2-all me-1"></i>Issued</span>'
            : '<span class="badge bg-warning text-dark"><i class="bi bi-hourglass-split me-1"></i>Pending</span>';
        shareHtml = '<div class="d-flex flex-wrap align-items-center gap-2 small">' +
            chip +
            '<span>Rs. <strong>' + s.share_amount.toFixed(2) + '</strong></span>' +
            '<span class="text-muted">To: <strong>' + (s.issued_to_name || '—') + '</strong></span>' +
            (s.is_paid ? '<span class="text-muted">on ' + (s.paid_at || '—') + ' by <strong>' + (s.created_by_name || '—') + '</strong></span>' : '') +
            '</div>';
    }
    $('#fdShareStatus').html(shareHtml);

    // --- Financial tiles ---
    let totalAmt = d.total_amount || 0;
    let discVal = d.discount_value || 0;
    let netRec = d.net_receivable || 0;
    let paidAmt = d.paid_amount || 0;
    let dueAmt = d.due_amount || 0;
    let discLabel = (d.discount_type && d.discount_type !== 'None') 
        ? (d.discount_type === 'Percentage' ? discVal + '%' : 'Rs. ' + discVal.toFixed(2)) 
        : 'None';

    let tilesHtml = `
        <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Total</div><div class="fd-stat-value">Rs. ${totalAmt.toFixed(2)}</div></div></div>
        <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Discount</div><div class="fd-stat-value text-warning">${discLabel}</div></div></div>
        <div class="col"><div class="fd-stat-tile bg-light border"><div class="fd-stat-label">Net</div><div class="fd-stat-value">Rs. ${netRec.toFixed(2)}</div></div></div>
        <div class="col"><div class="fd-stat-tile bg-success bg-opacity-10 border border-success"><div class="fd-stat-label text-success">Paid</div><div class="fd-stat-value text-success">Rs. ${paidAmt.toFixed(2)}</div></div></div>
        <div class="col"><div class="fd-stat-tile ${dueAmt > 0 ? 'bg-danger bg-opacity-10 border border-danger' : 'bg-light border'}"><div class="fd-stat-label ${dueAmt > 0 ? 'text-danger' : ''}">Due</div><div class="fd-stat-value ${dueAmt > 0 ? 'text-danger' : ''}">Rs. ${dueAmt.toFixed(2)}</div></div></div>
    `;
    $('#fdFinancialTiles').html(tilesHtml);

    // Progress bar
    let pct = netRec > 0 ? Math.min(100, Math.max(0, (paidAmt / netRec) * 100)) : 0;
    $('#fdProgressBar').css('width', pct.toFixed(1) + '%');
    $('#fdProgressLabel').text('Rs. ' + paidAmt.toFixed(2) + ' / Rs. ' + netRec.toFixed(2));

    // Payment timeline table
    let payHtml = '';
    if (d.payment_transactions && d.payment_transactions.length > 0) {
        d.payment_transactions.forEach(function(t) {
            let typeBadge = t.transaction_type === 'Initial'
                ? '<span class="badge bg-primary">Initial</span>'
                : t.transaction_type === 'TransferOut_Held'
                    ? '<span class="badge bg-warning text-dark">Initial (Held)</span>'
                    : '<span class="badge bg-info text-dark">Due Clearance</span>';
            payHtml += `<tr>
                <td>${typeBadge}</td>
                <td class="fw-bold">Rs. ${(t.amount || 0).toFixed(2)}</td>
                <td><span class="badge bg-secondary">${t.payment_type || '—'}</span></td>
                <td class="small">${t.payment_date || '—'}</td>
                <td class="small">${t.created_by_name || '—'}</td>
                <td class="small">${t.branch_name || '—'}</td>
            </tr>`;
        });
    }
    $('#fdPaymentRows').html(payHtml || '<tr><td colspan="6" class="text-muted text-center fst-italic">No payment records.</td></tr>');

    // --- Tests Table ---
    let testHtml = '';
    if (d.tests && d.tests.length > 0) {
        d.tests.forEach(function(t) {
            testHtml += `<tr>
                <td class="small fw-semibold align-middle">${t.test_name}</td>
                <td class="text-end small align-middle">Rs. ${(t.amount || 0).toFixed(2)}</td>
                <td class="text-center small align-middle">${t.quantity || 1}</td>
                <td class="text-center small align-middle">${t.no_of_films || 0}</td>
                <td class="text-center align-middle">${renderTestStatusCard(d.booking_id, t.test_id, t.film_issued, null, Boolean(d.is_transferred_out))}</td>
            </tr>`;
        });
    }
    $('#fdTestRows').html(testHtml || '<tr><td colspan="5" class="text-muted text-center fst-italic">—</td></tr>');
    $('#fdFilmsChip').text((d.total_films_used || 0) + ' films used');

    // --- Film Usages ---
    let filmHtml = '';
    if (d.film_usages && d.film_usages.length > 0) {
        d.film_usages.forEach(function(f) {
            filmHtml += `<div class="border-start border-warning border-3 ps-2 mb-2 small">
                <div class="fw-semibold">${f.usage_type} — ${f.films_used} film(s)</div>
                <div class="text-muted">${f.reason || '—'} &bull; ${f.used_at} &bull; ${f.used_by_name}</div>
            </div>`;
        });
    }
    $('#fdFilmUsages').html(filmHtml || '<span class="text-muted small fst-italic">No film usage records.</span>');

    // --- Doctor Reports ---
    let drHtml = '';
    if (d.doctor_reports && d.doctor_reports.length > 0) {
        d.doctor_reports.forEach(function(dr) {
            let statusBadge = dr.status === 'Reported'
                ? '<span class="badge bg-success">Reported</span>'
                : dr.status === 'Declined'
                    ? '<span class="badge bg-danger">Declined</span>'
                    : '<span class="badge bg-warning text-dark">Pending</span>';
            drHtml += `<div class="border rounded p-2 mb-2 small">
                <div class="fw-semibold">${dr.doctor_name} ${statusBadge}</div>
                <div class="text-muted">Assigned by: ${dr.assign_by_name} &bull; ${dr.assigned_at}</div>
                ${dr.returned_at ? '<div class="text-success mt-1"><i class="bi bi-check-circle me-1"></i>Returned: ' + dr.returned_at + '</div>' : '<div class="text-muted mt-1 fst-italic">Not yet returned</div>'}
            </div>`;
        });
    }
    $('#fdDoctorReports').html(drHtml || '<span class="text-muted small fst-italic">Not assigned to any doctor.</span>');

    // --- Activity Timeline ---
    let actHtml = '';
    const escFd = s => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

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
        actHtml = `<div class="timeline-item mb-3 d-flex align-items-start gap-2">
            <div class="timeline-dot bg-primary text-white"><i class="bi bi-plus-circle-fill" style="font-size:0.75rem;"></i></div>
            <div>
                <div class="small fw-semibold">Booking Created</div>
                <div class="text-muted" style="font-size:0.75rem;">${escFd(d.created_at || '—')} &bull; by <strong>${escFd(d.created_by_name || '—')}</strong></div>
            </div>
        </div>`;
    }

    $('#fdActivityTimeline').html(actHtml || '<span class="text-muted small fst-italic">—</span>');

    // --- Transfer Card ---
    if (d.transfer_log) {
        let tl = d.transfer_log;
        let transferHtml = `
            <div class="small">
                <div class="mb-1"><i class="bi bi-geo-alt me-1 text-warning"></i><strong>From Branch:</strong> ${tl.from_branch_name}</div>
                <div class="mb-1"><i class="bi bi-geo-alt-fill me-1 text-success"></i><strong>To Branch:</strong> ${tl.to_branch_name}</div>
                <div class="mb-1"><i class="bi bi-person-fill me-1"></i><strong>Transferred By:</strong> ${tl.transferred_by_name} &bull; ${tl.transferred_at}</div>
                <div class="mb-1"><i class="bi bi-cash me-1"></i><strong>Cash Held:</strong> Rs. ${(tl.cash_held || 0).toFixed(2)}</div>
                ${tl.reason ? '<div class="mb-1"><i class="bi bi-chat-left me-1"></i><strong>Reason:</strong> ' + tl.reason + '</div>' : ''}
                <div class="text-muted mt-2" style="font-size:0.75rem;">Booking #${tl.old_booking_id}</div>
            </div>`;
        $('#fdTransferBody').html(transferHtml);
        $('#fdTransferCardCol').show();
    } else {
        $('#fdTransferCardCol').hide();
    }
}

// Global click handler delegation
$(document).on('click', '.view-full-details', function() {
    const bookingId = $(this).data('id');
    openFullDetailsModal(bookingId);
});

// Collapsible Refunded Entry toggle (works from both card "Open" button and Action chevron)
$(document).on('click', '.btn-toggle-refund-details, .btn-toggle-refund-row', function(e) {
    e.preventDefault();
    const $tr = $(this).closest('tr');
    const $card = $tr.find('.refund-audit-card');
    const $body = $card.find('.refund-details-body');
    const $btn = $card.find('.btn-toggle-refund-details');
    const $rowBtnIcon = $tr.find('.btn-toggle-refund-row i');
    const willOpen = !$body.is(':visible');

    $tr.toggleClass('refund-row-open', willOpen);
    $body.stop(true, true).slideToggle(180);
    $btn.attr('aria-expanded', willOpen ? 'true' : 'false');
    $btn.find('.ref-toggle-label').text(willOpen ? 'Close' : 'Open');
    $btn.find('.ref-toggle-icon').toggleClass('bi-chevron-down', !willOpen).toggleClass('bi-chevron-up', willOpen);
    $rowBtnIcon.toggleClass('bi-chevron-down', !willOpen).toggleClass('bi-chevron-up', willOpen);
});


    // ---------------------------------------------------------
    // 5. QUICK DATE FILTERS & EXPORT (EXCEL & PDF)
    // ---------------------------------------------------------
    function formatDateStr(d) {
        let year = d.getFullYear();
        let month = String(d.getMonth() + 1).padStart(2, '0');
        let day = String(d.getDate()).padStart(2, '0');
        return `${year}-${month}-${day}`;
    }

    $(document).on("click", ".date-quick-btn", function() {
        $(".date-quick-btn").removeClass("active btn-primary").addClass("btn-outline-secondary");
        $(this).removeClass("btn-outline-secondary").addClass("active btn-primary");

        let range = $(this).data("range");
        let today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
        let fromDate, toDate;

        if (range === "today") {
            fromDate = formatDateStr(today);
            toDate = formatDateStr(today);
        } else if (range === "yesterday") {
            let yest = new Date(today);
            yest.setDate(yest.getDate() - 1);
            fromDate = formatDateStr(yest);
            toDate = formatDateStr(yest);
        } else if (range === "7days") {
            let prior = new Date(today);
            prior.setDate(prior.getDate() - 6);
            fromDate = formatDateStr(prior);
            toDate = formatDateStr(today);
        } else if (range === "month") {
            let firstDay = new Date(today.getFullYear(), today.getMonth(), 1);
            fromDate = formatDateStr(firstDay);
            toDate = formatDateStr(today);
        }

        if (fromDate && toDate) {
            $("#from_date").val(fromDate);
            $("#to_date").val(toDate);
            getAllTestBookings();
        }
    });

    // Excel Export
    $("#btnExportExcel").on("click", function() {
        let rows = (window.displayedBookingsList && window.displayedBookingsList.length)
            ? window.displayedBookingsList
            : Object.values(window.bookingsMap || {});
        if (!rows || rows.length === 0) {
            showToastMessage("warning", "No bookings to export for the selected filters.");
            return;
        }

        let aoa = [
            ["ID", "MR No", "Date", "Patient Name", "Age", "Gender", "Contact", "Tests", "Referral Doctor", "Branch", "Total", "Discount", "Paid", "Due", "Status"]
        ];

        rows.forEach(b => {
            let isTransferredOut = !!b.is_transferred_out;
            let testsStr = "";
            if (isTransferredOut) {
                let testNames = (b.test_booking_details || []).map(t => t.test_name).filter(Boolean);
                testsStr = testNames.length > 0 ? `${testNames.join("; ")} (At: ${b.to_branch_name})` : `Transferred to ${b.to_branch_name}`;
            } else {
                testsStr = (b.test_booking_details || []).map(t => t.test_name).join("; ");
            }
            let status = isTransferredOut
                ? `Transferred Out to ${b.to_branch_name} (${b.destination_status || 'Transferred'})`
                : ((b.due_amount && Number(b.due_amount) > 0) ? "Due" : "Paid");
            let paidAmount = isTransferredOut
                ? Number(b.transferred_cash_held || b.cash_held || 0)
                : Number(b.paid_amount || 0);

            aoa.push([
                isTransferredOut ? `${b.booking_id} (Transferred Out -> #${b.new_booking_id || ''})` : b.booking_id,
                b.mr_no || "",
                b.date || "",
                b.patient_name || "",
                `${b.age || ""} ${b.age_unit || ""}`,
                b.gender || "",
                b.contact_no || "",
                testsStr,
                b.referred_dr || "Self",
                isTransferredOut ? `${b.from_branch_name} -> ${b.to_branch_name}` : (b.branch_name || ""),
                Number(b.total_amount || 0),
                Number(b.discount_value || 0),
                paidAmount,
                Number(b.destination_due || b.due_amount || 0),
                status
            ]);
        });

        let ws = XLSX.utils.aoa_to_sheet(aoa);
        let wb = XLSX.utils.book_new();
        XLSX.utils.book_append_sheet(wb, ws, "Bookings");
        XLSX.writeFile(wb, `TMC_Bookings_${formatDateStr(new Date())}.xlsx`);
        showToastMessage("success", "Exported bookings to Excel successfully.");
    });    // Helper: format consistent date-time for PDF
    function formatPdfDateTime(b) {
        if (b.date_formatted && b.time_formatted) {
            return `${b.date_formatted} ${b.time_formatted}`;
        }
        let raw = b.date_formatted || b.date || b.create_at || b.created_at || b.transferred_at;
        if (!raw) return "-";
        try {
            let d = new Date(raw);
            if (!isNaN(d.getTime())) {
                let day = String(d.getDate()).padStart(2, '0');
                let month = String(d.getMonth() + 1).padStart(2, '0');
                let year = d.getFullYear();
                let hours = d.getHours();
                let mins = String(d.getMinutes()).padStart(2, '0');
                let ampm = hours >= 12 ? 'PM' : 'AM';
                hours = hours % 12 || 12;
                let hrsStr = String(hours).padStart(2, '0');
                return `${day}-${month}-${year} ${hrsStr}:${mins} ${ampm}`;
            }
        } catch (e) {}
        return String(raw).replace('T', ' ').substring(0, 19);
    }

    // PDF Export (Complete Bookings + Refunded Cases + Film/Doctor Status + Shares + Branch Cash Management)
    $("#btnExportPDF").on("click", async function() {
        let rows = (window.displayedAllBookingsList && window.displayedAllBookingsList.length)
            ? window.displayedAllBookingsList.slice()
            : ((window.displayedBookingsList && window.displayedBookingsList.length)
                ? window.displayedBookingsList.slice()
                : Object.values(window.bookingsMap || {}));

        if (!rows || rows.length === 0) {
            showToastMessage("warning", "No bookings to export for the selected filters.");
            return;
        }

        // Apply active DataTables search filter so PDF matches on-screen table
        let activeSearch = "";
        if ($.fn.DataTable.isDataTable("#testReg_table")) {
            activeSearch = ($("#testReg_table").DataTable().search() || "").trim();
            if (activeSearch) {
                const ql = activeSearch.toLowerCase();
                rows = rows.filter(b => {
                    const testsTxt = (b.test_booking_details || []).map(t => t.test_name).join(" ");
                    const hay = `${b.booking_id} ${b.transferred_from_booking_id || ""} ${b.transferred_to_booking_id || ""} ${b.mr_no || ""} ${b.patient_name || ""} ${b.contact_no || ""} ${b.referred_dr || ""} ${b.referred_non_dr || ""} ${b.created_by || ""} ${testsTxt} ${b.refund_info ? b.refund_info.reason : ""}`.toLowerCase();
                    return hay.includes(ql);
                });
            }
        }

        if (!rows.length) {
            showToastMessage("warning", "No bookings match your current search filter.");
            return;
        }

        if (typeof window.jspdf === "undefined" || !window.jspdf.jsPDF) {
            showToastMessage("error", "PDF generation library not loaded.");
            return;
        }

        const fromDateVal = $("#from_date").val() || "";
        const toDateVal = $("#to_date").val() || "";

        // Fetch authoritative Branch Cash Management summary + referred providers in parallel
        let cashSummary = null;
        try {
            const promises = [
                axios.get(`${baseUrl}/booking/api/cash-summary`, {
                    params: { from_date: fromDateVal, to_date: toDateVal }
                }).then(r => { cashSummary = r.data || null; }).catch(() => {})
            ];
            if (!window.referredProvidersMap || Object.keys(window.referredProvidersMap).length === 0) {
                promises.push(
                    axios.get(baseUrl + "/registrations/referred/list").then(res => {
                        const data = res.data || [];
                        window.referredProvidersMap = {};
                        data.forEach(d => { window.referredProvidersMap[d.id] = d; });
                    }).catch(() => {})
                );
            }
            await Promise.all(promises);
        } catch (e) {
            console.warn("Pre-export fetch warning:", e);
        }

        const safeAscii = (v) => String(v == null ? "" : v)
            .replace(/→/g, "->")
            .replace(/←/g, "<-")
            .replace(/↔/g, "<->")
            .replace(/•/g, "|")
            .replace(/—|–/g, "-")
            .replace(/✓/g, "Paid")
            .replace(/○/g, "Pending")
            .replace(/₹/g, "Rs.")
            .replace(/[^\x20-\x7E\n\r]/g, " ")
            .replace(/[ \t]+/g, " ")
            .trim();

        const fmtRs = (n) => "Rs. " + Math.round(Number(n || 0)).toLocaleString();

        const { jsPDF } = window.jspdf;
        const doc = new jsPDF({ orientation: "landscape", unit: "pt", format: "a4" });
        const pw = doc.internal.pageSize.getWidth();   // 841.89 pt
        const ph = doc.internal.pageSize.getHeight();  // 595.28 pt
        const marginX = 18;

        // Branch & Filter Context
        const branchName = safeAscii(
            (cashSummary && cashSummary.branch_name) ||
            (rows.find(r => r.branch)?.branch) ||
            "Active Branch"
        );
        const periodLabel = (fromDateVal && toDateVal)
            ? (fromDateVal === toDateVal ? fromDateVal : `${fromDateVal} to ${toDateVal}`)
            : "All Time";

        // Tally comprehensive active vs refunded vs transfer metrics from rows
        let activeCount = 0;
        let refundedCount = 0;
        let normalCount = 0;
        let apptCount = 0;
        let trInCount = 0;
        let trOutCount = 0;

        let grandTotal = 0;
        let grandDiscount = 0;
        let grandNet = 0;
        let grandPaid = 0;
        let grandDue = 0;
        let refundedTotalAmt = 0;

        let localRowCashFallback = 0;
        let localRowOnlineFallback = 0;
        let heldAtPartnerTotal = 0;
        let heldAtPartnerCases = 0;

        let sharesTotalAmt = 0;
        let sharesPaidAmt = 0;
        let sharesPendingAmt = 0;

        const rowKinds = [];

        const tableData = rows.map((b, i) => {
            const isRefunded = Boolean(b.is_refunded && b.refund_info);
            const isTrOut = Boolean(b.is_transferred_out);
            const isTrIn = Boolean(b.is_transferred_in);
            const isAppt = Boolean(b.is_appointment);

            rowKinds.push(isRefunded ? "refunded" : (isTrOut ? "tr_out" : (isTrIn ? "tr_in" : "normal")));

            const displayBid = (isTrIn && b.transferred_from_booking_id) ? b.transferred_from_booking_id : b.booking_id;
            const createdBy = safeAscii(b.created_by || b.transferred_by || "Staff");
            const creationDateTime = safeAscii(formatPdfDateTime(b));

            // Gross, Discount, Net
            const totalVal = Number(b.total_amount || b.transferred_cash_held || 0);
            const netValRaw = b.net_amount != null ? Number(b.net_amount) : (b.net_receivable != null ? Number(b.net_receivable) : null);
            let discAmt = 0;
            if (b.discount_type && String(b.discount_type).toLowerCase() !== "none" && Number(b.discount_value || 0) > 0) {
                if (String(b.discount_type).toLowerCase().includes("perc") || String(b.discount_type) === "%") {
                    discAmt = Math.round((totalVal * Number(b.discount_value || 0)) / 100);
                } else {
                    discAmt = Number(b.discount_value || 0);
                }
            } else if (netValRaw !== null && totalVal > netValRaw) {
                discAmt = totalVal - netValRaw;
            }
            const netVal = netValRaw !== null ? netValRaw : Math.max(0, totalVal - discAmt);
            const discLabel = discAmt > 0
                ? (String(b.discount_type || "").toLowerCase().includes("perc") ? `${b.discount_value}%\n(${fmtRs(discAmt)})` : fmtRs(discAmt))
                : "-";

            const curBrPdf = safeAscii(shortBranchName(b.branch, "This Branch"));
            const toBrPdf = safeAscii(shortBranchName(b.to_branch_name, "Partner Branch"));
            const fromBrPdf = safeAscii(shortBranchName(b.from_branch_name, "Origin Branch"));

            // Referring Dr & Non-Dr & Referral Share
            const refDr = safeAscii(b.referred_dr_name || b.referred_dr || "Self");
            let refNonDr = b.referred_non_dr_name || null;
            if (!refNonDr && b.referred_non_dr && window.referredProvidersMap) {
                refNonDr = window.referredProvidersMap[b.referred_non_dr]?.name;
            }
            if (!refNonDr && b.give_share_to && window.referredProvidersMap) {
                const prov = window.referredProvidersMap[b.give_share_to];
                if (prov && !prov.is_doctor && prov.type !== true) refNonDr = prov.name;
            }
            if (!refNonDr && b.referred_non_dr && b.referred_non_dr !== b.referred_dr) {
                refNonDr = b.referred_non_dr;
            }
            const refLines = [refDr];
            if (refNonDr && safeAscii(refNonDr) !== refDr) {
                refLines.push(`Non-Dr: ${safeAscii(refNonDr)}`);
            }

            if (!isRefunded) {
                const localShareAmt = b.referral_share ? Number(b.referral_share.share_amount || 0) : 0;
                const partnerShareAmt = b.linked_referral_share ? Number(b.linked_referral_share.share_amount || 0) : 0;
                if (localShareAmt > 0) {
                    const stLbl = b.referral_share.is_paid ? "Paid" : "Pending";
                    const recp = safeAscii(b.referral_share.provider_name || b.referral_share.referred_name || "");
                    refLines.push(`Share: ${fmtRs(localShareAmt)} (${stLbl})${recp ? " -> " + recp : ""}`);
                    sharesTotalAmt += localShareAmt;
                    if (b.referral_share.is_paid) sharesPaidAmt += localShareAmt;
                    else sharesPendingAmt += localShareAmt;
                }
                if (partnerShareAmt > 0) {
                    const stLblP = b.linked_referral_share.is_paid ? "Paid" : "Pending";
                    const pBr = safeAscii(shortBranchName(b.linked_referral_share.branch_name || (isTrOut ? toBrPdf : fromBrPdf), "Partner"));
                    refLines.push(`${pBr} Share: ${fmtRs(partnerShareAmt)} (${stLblP})`);
                    sharesTotalAmt += partnerShareAmt;
                    if (b.linked_referral_share.is_paid) sharesPaidAmt += partnerShareAmt;
                    else sharesPendingAmt += partnerShareAmt;
                }
            }
            const refColTxt = refLines.join("\n");

            // Patient Cell
            const patientLines = [safeAscii(b.patient_name || "-")];
            if (b.mr_no) patientLines.push(`MR: ${safeAscii(b.mr_no)}`);
            if (b.contact_no && b.contact_no !== "-") patientLines.push(`Ph: ${safeAscii(b.contact_no)}`);
            if (isTrOut) patientLines.push(`Out -> ${toBrPdf}`);
            else if (isTrIn) patientLines.push(`In <- ${fromBrPdf}`);
            if (!isRefunded && !isAppt && !isTrOut) {
                const isTechAttended = Boolean(b.tech_attended || b.tech_work_status === "Attended" || b.tech_work_status === "Done");
                const techWho = safeAscii(b.tech_done_by_name || "");
                patientLines.push(isTechAttended ? `Tech: Attended${techWho ? " (" + techWho + ")" : ""}` : "Tech: Waiting");
            }

            // REFUNDED ENTRY ROW
            if (isRefunded) {
                const rf = b.refund_info;
                const rfAmt = Number(rf.refund_amount || b.paid_amount || 0);
                refundedCount++;
                refundedTotalAmt += rfAmt;

                let idTag = `#${displayBid}\n[REFUNDED]`;
                if (isTrOut) idTag += `\n[Tr. Out]`;
                else if (isTrIn) idTag += `\n[Tr. In]`;

                const refTests = safeAscii(rf.tests_summary || "-");
                const refAudit = [
                    `REFUNDED AT ${safeAscii(rf.refund_branch_name || branchName)}`,
                    `Tests: ${refTests}`,
                    `By: ${safeAscii(rf.refunded_by || "Staff")} | Appr: ${safeAscii(rf.approved_by || "Admin")} (${safeAscii(rf.approval_source || "PIN")})`,
                    `Time: ${safeAscii(rf.refunded_at || "-")}`,
                    rf.reason ? `Reason: ${safeAscii(rf.reason)}` : ""
                ].filter(Boolean).join("\n");

                return [
                    i + 1,
                    `${idTag}\n${creationDateTime}\nBy: ${createdBy}`,
                    patientLines.join("\n"),
                    refAudit,
                    refColTxt,
                    fmtRs(totalVal),
                    discLabel,
                    fmtRs(netVal),
                    `-${fmtRs(rfAmt)}\n(REFUNDED)`,
                    "Cancelled",
                    `REFUNDED\n(${safeAscii(rf.approval_source || "PIN")})`
                ];
            }

            // ACTIVE ENTRY ROW
            activeCount++;
            if (isTrOut) trOutCount++;
            else if (isTrIn) trInCount++;
            else if (isAppt) apptCount++;
            else normalCount++;

            const isPriorDayQueued = Boolean(b.is_prior_day_queued);
            const origCash = Number(b.origin_cash_held ?? b.transferred_cash_held ?? 0);
            const destCash = Number(b.dest_cash_collected ?? 0);
            const paidVal = (isTrOut || isTrIn)
                ? Number(b.total_paid_combined ?? (origCash + destCash))
                : Number(b.paid_amount || b.received || 0);
            const dueVal = isTrOut
                ? Number(b.destination_due || 0)
                : Number(b.due_amount || b.balance || 0);

            if (!isPriorDayQueued) {
                grandTotal += totalVal;
                grandDiscount += discAmt;
                grandNet += netVal;
                grandPaid += paidVal;
                localRowCashFallback += Number(b.local_cash_paid || 0);
                localRowOnlineFallback += Number(b.local_online_paid || 0);
            }
            grandDue += dueVal;

            if (isTrIn && origCash > 0) {
                heldAtPartnerTotal += origCash;
                heldAtPartnerCases++;
            }

            // ID Label
            let bookingIdLabel = `#${displayBid}`;
            if (isTrOut) {
                const destId = b.transferred_to_booking_id || b.new_booking_id || "";
                bookingIdLabel += destId ? `\n[Tr. Out -> #${destId}]` : `\n[Tr. Out]`;
            } else if (isTrIn) {
                const origId = b.transferred_from_booking_id || "";
                bookingIdLabel += origId ? `\n[Tr. In <- #${origId}]` : `\n[Tr. In]`;
            } else if (isAppt) {
                bookingIdLabel += `\n[Appointment]`;
            } else if (b.is_recalled_transfer) {
                bookingIdLabel += `\n[Recalled]`;
            }

            // Tests, Films & Clinical Doctor Status
            const tDetails = b.test_booking_details || [];
            const testLines = tDetails.length
                ? tDetails.map(t => `${safeAscii(t.test_name)} [${t.film_issued ? "Issued" : "Pending"}]`)
                : (isTrOut ? [`Transferred to ${toBrPdf}`] : ["-"]);

            let clinicalLine = "Dr: Not Assigned";
            if (b.doctor_report_status === "Reported" || (b.destination_status && /reported/i.test(b.destination_status))) {
                const docNm = safeAscii(b.assigned_doctor_name || "");
                clinicalLine = docNm ? `Reported (Dr. ${docNm})` : "Report Received";
            } else if (b.assigned_doctor_name || b.sent_to_doctor || b.is_assigned_to_doctor || b.destination_is_assigned) {
                const docNm = safeAscii(b.assigned_doctor_name || "Doctor");
                clinicalLine = `Sent to Dr. ${docNm.replace(/^Dr\.?\s*/i, "")} (Pending)`;
            }
            const routeLine = isTrOut
                ? `Handoff: ${curBrPdf} -> ${toBrPdf}`
                : (isTrIn
                    ? `Handoff: ${fromBrPdf} -> ${curBrPdf}`
                    : (b.is_recalled_transfer
                        ? `Recalled from ${safeAscii(b.recalled_from_branch_name || "Partner")}${b.recalled_by ? ` by ${safeAscii(b.recalled_by)}` : ""}${b.recalled_at ? ` (${safeAscii(b.recalled_at)})` : ""}${b.recall_reason ? `\nReason: ${safeAscii(b.recall_reason)}` : ""}`
                        : ""));
            const priorDayLine = isPriorDayQueued ? `Queued Today (Booked ${safeAscii(b.date_formatted || "-")})` : "";
            const testsColTxt = [testLines.join("\n"), clinicalLine, routeLine, priorDayLine].filter(Boolean).join("\n");

            // Paid (with Method + Transfer Branch Split)
            const payMethod = safeAscii(b.payment_type || b.origin_payment_type || "Cash");
            const origTag = b.origin_payment_type ? ` (${safeAscii(b.origin_payment_type)})` : "";
            const destTag = b.dest_payment_type ? ` (${safeAscii(b.dest_payment_type)})` : "";
            let paidText = paidVal > 0
                ? ((b.is_recalled_transfer || isPriorDayQueued)
                    ? `${fmtRs(paidVal)}\n(${payMethod})\nPaid: ${safeAscii(b.date_formatted || "-")}`
                    : `${fmtRs(paidVal)}\n(${payMethod})`)
                : "Rs. 0";

            if (isTrOut) {
                if (origCash > 0 && destCash > 0) {
                    paidText = `${fmtRs(origCash + destCash)}\nHere: ${fmtRs(origCash)}${origTag}\n${toBrPdf}: ${fmtRs(destCash)}${destTag}`;
                } else if (destCash > 0) {
                    paidText = `${fmtRs(destCash)}${destTag}\n(At ${toBrPdf})`;
                } else if (origCash > 0) {
                    paidText = `${fmtRs(origCash)}${origTag}\n(Held Here)`;
                } else {
                    paidText = "Rs. 0";
                }
            } else if (isTrIn) {
                if (origCash > 0 && destCash > 0) {
                    paidText = `${fmtRs(origCash + destCash)}\nHere: ${fmtRs(destCash)}${destTag}\n${fromBrPdf}: ${fmtRs(origCash)}${origTag}`;
                } else if (destCash > 0) {
                    paidText = `${fmtRs(destCash)}${destTag}\n(Collected Here)`;
                } else if (origCash > 0) {
                    paidText = `${fmtRs(origCash)}${origTag}\n(Held at ${fromBrPdf})`;
                } else {
                    paidText = "Rs. 0";
                }
            }

            // Due / Cleared Cell
            let dueText = "Rs. 0";
            if (dueVal > 0) {
                dueText = fmtRs(dueVal);
                if (isTrOut) dueText += `\n(${toBrPdf})`;
            } else if (b.due_cleared_at) {
                dueText = `Cleared\n${safeAscii(b.due_cleared_at)}`;
            }

            // Status Cell
            let statusTxt = "Paid";
            if (b.pending_refund_request_id) {
                statusTxt = `Refund Req\n(REQ-${b.pending_refund_request_id})`;
            } else if (isTrOut) {
                statusTxt = `Tr. Out -> ${toBrPdf}`;
                if (dueVal > 0) statusTxt += `\nDue: ${fmtRs(dueVal)}`;
                else if (b.due_cleared_at) statusTxt += `\nCleared ${safeAscii(b.due_cleared_at)}`;
            } else if (isTrIn) {
                const baseSt = dueVal > 0 ? "Due" : (b.due_cleared_at ? `Cleared ${safeAscii(b.due_cleared_at)}` : "Paid");
                statusTxt = `${baseSt}\n(From ${fromBrPdf})`;
            } else if (isAppt) {
                statusTxt = dueVal > 0 ? "Appointment\n(Due)" : "Appointment";
            } else {
                statusTxt = dueVal > 0 ? "Due" : (b.due_cleared_at ? `Cleared\n${safeAscii(b.due_cleared_at)}` : "Paid");
            }

            return [
                i + 1,
                `${bookingIdLabel}\n${creationDateTime}\nBy: ${createdBy}`,
                patientLines.join("\n"),
                testsColTxt,
                refColTxt,
                fmtRs(totalVal),
                discLabel,
                fmtRs(netVal),
                paidText,
                dueText,
                statusTxt
            ];
        });

        // Use authoritative PaymentTransaction + Expenses summary when no search narrows rows; otherwise scale gracefully
        const cs = cashSummary || {};
        const cashInTot = Number(cs.total_cash_in ?? localRowCashFallback);
        const onlineInTot = Number(cs.total_online_in ?? localRowOnlineFallback);
        const totalInBranch = Number(cs.total_in ?? (cashInTot + onlineInTot));
        const cashExpTot = Number(cs.cash_expenses ?? 0);
        const onlineExpTot = Number(cs.online_expenses ?? 0);
        const totalExpBranch = Number(cs.total_expenses ?? (cashExpTot + onlineExpTot));
        const netCashDrawer = Number(cs.net_cash ?? (cashInTot - cashExpTot));
        const netOnlineBank = Number(cs.net_online ?? (onlineInTot - onlineExpTot));
        const netCombinedBranch = Number(cs.net_total ?? (totalInBranch - totalExpBranch));
        const periodRefundsCount = Number(cs.refunds_count ?? refundedCount);
        const periodRefundsAmt = Number(cs.refunds_amount ?? refundedTotalAmt);

        // 1. Header Banner
        doc.setFillColor(15, 23, 42);
        doc.rect(0, 0, pw, 48, "F");
        doc.setTextColor(255, 255, 255);
        doc.setFont("helvetica", "bold");
        doc.setFontSize(13.5);
        doc.text("TMC DIAGNOSTIC CENTER -- TEST BOOKINGS & CASH MANAGEMENT REPORT", marginX, 20);
        doc.setFont("helvetica", "normal");
        doc.setFontSize(8.5);
        doc.setTextColor(203, 213, 225);
        const metaRight = `Exported: ${safeAscii(new Date().toLocaleString())}`;
        const metaLeft = `Branch: ${branchName}  |  Period: ${periodLabel}  |  Active: ${activeCount}  |  Refunded: ${refundedCount}${activeSearch ? `  |  Search: "${safeAscii(activeSearch)}"` : ""}`;
        doc.text(metaLeft, marginX, 36);
        doc.text(metaRight, pw - marginX, 36, { align: "right" });

        // 2. Top 4 Compact KPI Summary Boxes
        const boxY = 56;
        const boxH = 42;
        const gap = 8;
        const boxW = (pw - marginX * 2 - gap * 3) / 4;
        const kpiBoxes = [
            {
                title: "BILLED & DISCOUNTS (ACTIVE)",
                val: fmtRs(grandNet),
                sub: `Gross ${fmtRs(grandTotal)} | Disc ${fmtRs(grandDiscount)}`,
                border: [37, 99, 235],
                valColor: [15, 23, 42]
            },
            {
                title: "CASH IN / NET DRAWER",
                val: fmtRs(netCashDrawer),
                sub: `In: ${fmtRs(cashInTot)} | Cash Exp: ${fmtRs(cashExpTot)}`,
                border: [5, 150, 105],
                valColor: netCashDrawer >= 0 ? [5, 150, 105] : [185, 28, 28]
            },
            {
                title: "ONLINE IN / NET BANK",
                val: fmtRs(netOnlineBank),
                sub: `In: ${fmtRs(onlineInTot)} | Online Exp: ${fmtRs(onlineExpTot)}`,
                border: [2, 132, 199],
                valColor: netOnlineBank >= 0 ? [2, 132, 199] : [185, 28, 28]
            },
            {
                title: "EXPENSES, REFUNDS & DUES",
                val: `Exp ${fmtRs(totalExpBranch)}`,
                sub: `Refunded (${refundedCount}): ${fmtRs(refundedTotalAmt)} | Dues: ${fmtRs(grandDue)}`,
                border: [220, 38, 38],
                valColor: [185, 28, 28]
            }
        ];

        kpiBoxes.forEach((kb, idx) => {
            const x = marginX + idx * (boxW + gap);
            doc.setFillColor(248, 250, 252);
            doc.setDrawColor(203, 213, 225);
            doc.roundedRect(x, boxY, boxW, boxH, 4, 4, "FD");
            doc.setFillColor(...kb.border);
            doc.rect(x, boxY + 2, 3.5, boxH - 4, "F");

            doc.setFont("helvetica", "bold");
            doc.setFontSize(7);
            doc.setTextColor(100, 116, 139);
            doc.text(kb.title, x + 10, boxY + 12);

            doc.setFontSize(12);
            doc.setTextColor(...kb.valColor);
            doc.text(kb.val, x + 10, boxY + 26);

            doc.setFont("helvetica", "normal");
            doc.setFontSize(7);
            doc.setTextColor(71, 85, 105);
            doc.text(kb.sub, x + 10, boxY + 37);
        });

        // 3. Main Bookings Table (11 columns = 805.89pt usable width across 841.89pt A4 Landscape)
        doc.autoTable({
            startY: boxY + boxH + 10,
            head: [[
                "#",
                "ID / Date / Staff",
                "Patient",
                "Tests, Films & Clinical / Refund Audit",
                "Referral & Share",
                "Gross",
                "Discount",
                "Net",
                "Paid (Method)",
                "Due / Cleared",
                "Status"
            ]],
            body: tableData,
            foot: [[
                { content: `Active Totals (${activeCount} active | ${refundedCount} refunded excluded)`, colSpan: 5, styles: { halign: "right", fontStyle: "bold" } },
                fmtRs(grandTotal),
                fmtRs(grandDiscount),
                fmtRs(grandNet),
                fmtRs(grandPaid),
                fmtRs(grandDue),
                ""
            ]],
            theme: "grid",
            headStyles: { fillColor: [15, 23, 42], textColor: 255, fontStyle: "bold", fontSize: 7.4, halign: "left" },
            bodyStyles: { fontSize: 6.8, textColor: [30, 41, 59], valign: "top", overflow: "linebreak", cellPadding: 3 },
            footStyles: { fillColor: [226, 232, 240], textColor: [15, 23, 42], fontStyle: "bold", fontSize: 7.4 },
            alternateRowStyles: { fillColor: [248, 250, 252] },
            margin: { left: marginX, right: marginX, bottom: 26 },
            columnStyles: {
                0: { cellWidth: 22, halign: "center" },
                1: { cellWidth: 68 },
                2: { cellWidth: 86 },
                3: { cellWidth: 150 },
                4: { cellWidth: 92 },
                5: { cellWidth: 50, halign: "right" },
                6: { cellWidth: 48, halign: "right" },
                7: { cellWidth: 50, halign: "right" },
                8: { cellWidth: 82, halign: "right" },
                9: { cellWidth: 62, halign: "right" },
                10: { cellWidth: 95, halign: "center" }
            },
            didParseCell: function (data) {
                if (data.section !== "body") return;
                const kind = rowKinds[data.row.index];
                if (kind === "refunded") {
                    data.cell.styles.fillColor = [254, 242, 242];
                    if ([1, 8, 9, 10].includes(data.column.index)) {
                        data.cell.styles.textColor = [185, 28, 28];
                        data.cell.styles.fontStyle = "bold";
                    }
                } else if (kind === "tr_out") {
                    data.cell.styles.fillColor = [255, 251, 235];
                } else if (kind === "tr_in") {
                    data.cell.styles.fillColor = [240, 249, 255];
                }
                if (data.section === "body" && data.column.index === 9 && kind !== "refunded") {
                    const txt = String(data.cell.raw || "");
                    if (txt.startsWith("Cleared")) {
                        data.cell.styles.textColor = [5, 150, 105];
                        data.cell.styles.fontStyle = "bold";
                    } else if (txt !== "Rs. 0") {
                        data.cell.styles.textColor = [185, 28, 28];
                        data.cell.styles.fontStyle = "bold";
                    }
                }
            }
        });

        // 4. Section 2: Complete Cash Management & Audit Reconciliation
        let secY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 180) + 16;
        if (secY > ph - 190) {
            doc.addPage();
            secY = 30;
        }

        doc.setFont("helvetica", "bold");
        doc.setFontSize(10.5);
        doc.setTextColor(15, 23, 42);
        doc.text(`CASH MANAGEMENT & RECONCILIATION SUMMARY (${branchName} | ${periodLabel})`, marginX, secY);

        const cashRows = [
            [
                "Initial Booking Collections (IN)",
                fmtRs(cs.initial_cash_in ?? localRowCashFallback),
                fmtRs(cs.initial_online_in ?? localRowOnlineFallback),
                fmtRs((Number(cs.initial_cash_in ?? localRowCashFallback)) + (Number(cs.initial_online_in ?? localRowOnlineFallback)))
            ],
            [
                "Due Clearances Collected (IN)",
                fmtRs(cs.due_clearance_cash_in ?? 0),
                fmtRs(cs.due_clearance_online_in ?? 0),
                fmtRs((Number(cs.due_clearance_cash_in ?? 0)) + (Number(cs.due_clearance_online_in ?? 0)))
            ],
            [
                "TOTAL COLLECTED AT BRANCH (IN)",
                fmtRs(cashInTot),
                fmtRs(onlineInTot),
                fmtRs(totalInBranch)
            ],
            [
                `Branch Expenses OUT (${Number(cs.expenses_count ?? 0)} entries: Ops ${fmtRs(cs.operating_expenses ?? 0)} | Shares ${fmtRs(cs.share_expenses ?? 0)} | Refund Exp ${fmtRs(cs.refund_expenses ?? 0)})`,
                `-${fmtRs(cashExpTot)}`,
                `-${fmtRs(onlineExpTot)}`,
                `-${fmtRs(totalExpBranch)}`
            ],
            [
                "NET BALANCE (Cash Drawer & Online / Bank)",
                fmtRs(netCashDrawer),
                fmtRs(netOnlineBank),
                fmtRs(netCombinedBranch)
            ]
        ];
        if (heldAtPartnerTotal > 0) {
            cashRows.push([
                `Note: Transferred-In Cash Held at Partner Origin Branch(es) (${heldAtPartnerCases} case(s) -- excluded from this drawer)`,
                "-",
                "-",
                fmtRs(heldAtPartnerTotal)
            ]);
        }

        doc.autoTable({
            startY: secY + 5,
            head: [["Cash Management Line Item", "Cash", "Online / Card", "Total"]],
            body: cashRows,
            theme: "grid",
            headStyles: { fillColor: [30, 41, 59], textColor: 255, fontSize: 8, fontStyle: "bold" },
            bodyStyles: { fontSize: 8, textColor: [30, 41, 59], cellPadding: 4 },
            margin: { left: marginX, right: marginX, bottom: 26 },
            columnStyles: {
                0: { cellWidth: 465 },
                1: { cellWidth: 113, halign: "right" },
                2: { cellWidth: 113, halign: "right" },
                3: { cellWidth: 114, halign: "right", fontStyle: "bold" }
            },
            didParseCell: function (data) {
                if (data.section !== "body") return;
                if (data.row.index === 2) {
                    data.cell.styles.fillColor = [239, 246, 255];
                    data.cell.styles.fontStyle = "bold";
                } else if (data.row.index === 3) {
                    data.cell.styles.fillColor = [255, 247, 237];
                    if (data.column.index >= 1) data.cell.styles.textColor = [180, 83, 9];
                } else if (data.row.index === 4) {
                    data.cell.styles.fillColor = [236, 253, 245];
                    data.cell.styles.fontStyle = "bold";
                    if (data.column.index >= 1) data.cell.styles.textColor = netCombinedBranch >= 0 ? [5, 150, 105] : [185, 28, 28];
                }
            }
        });

        // 5. Section 3: Booking Types, Refunds & Referral Shares Overview
        let nextY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : secY + 90) + 12;
        if (nextY > ph - 110) {
            doc.addPage();
            nextY = 30;
        }
        doc.autoTable({
            startY: nextY,
            head: [[
                "Normal",
                "Appointments",
                "Transferred In",
                "Transferred Out",
                "Refunded Cases",
                "Refunds Logged (Period)",
                "Referral Shares Total",
                "Shares Paid",
                "Shares Pending"
            ]],
            body: [[
                String(normalCount),
                String(apptCount),
                String(trInCount),
                String(trOutCount),
                `${refundedCount} (${fmtRs(refundedTotalAmt)})`,
                `${periodRefundsCount} (${fmtRs(periodRefundsAmt)})`,
                fmtRs(sharesTotalAmt),
                fmtRs(sharesPaidAmt),
                fmtRs(sharesPendingAmt)
            ]],
            theme: "grid",
            headStyles: { fillColor: [2, 26, 113], textColor: 255, fontSize: 7.5, halign: "center" },
            bodyStyles: { fontSize: 8, fontStyle: "bold", halign: "center", textColor: [15, 23, 42], cellPadding: 4.5 },
            margin: { left: marginX, right: marginX, bottom: 26 }
        });

        // 6. Clean Page Footers
        const totalPages = doc.internal.getNumberOfPages();
        for (let p = 1; p <= totalPages; p++) {
            doc.setPage(p);
            doc.setFont("helvetica", "normal");
            doc.setFontSize(7.5);
            doc.setTextColor(100, 116, 139);
            doc.text(`TMC Diagnostic Center -- ${branchName} (${periodLabel})`, marginX, ph - 10);
            doc.text(`Page ${p} of ${totalPages}`, pw - marginX, ph - 10, { align: "right" });
        }

        const stamp = (fromDateVal && toDateVal) ? `${fromDateVal}_to_${toDateVal}` : formatDateStr(new Date());
        doc.save(`TMC_Bookings_Cash_Report_${stamp}.pdf`);
        showToastMessage("success", "Exported complete Bookings & Cash Management PDF.");
    });



    // === Global All-Cases Film Issue/Untick & Reporting Status Log ===
    window.__allFilmLogsCache = [];
    window.__allFilmActionFilter = "all";

    function renderAllFilmActivityTable() {
        const q = ($("#allFilmLogSearch").val() || "").trim().toLowerCase();
        const actFilter = window.__allFilmActionFilter || "all";

        const filtered = (window.__allFilmLogsCache || []).filter(item => {
            if (actFilter !== "all" && item.action !== actFilter) return false;
            if (q) {
                const hay = `${item.booking_id} ${item.mr_no} ${item.patient_name} ${item.test_name} ${item.action} ${item.user_name} ${item.branch_name} ${item.reporting_status} ${item.transfer_label}`.toLowerCase();
                if (!hay.includes(q)) return false;
            }
            return true;
        });

        $("#allFilmCountSummary").text(`Showing ${filtered.length} of ${(window.__allFilmLogsCache || []).length} record(s)`);
        if (filtered.length === 0) {
            $("#allFilmTableWrap").addClass("d-none");
            $("#allFilmEmpty").removeClass("d-none");
            return;
        }
        $("#allFilmEmpty").addClass("d-none");
        $("#allFilmTableWrap").removeClass("d-none");

        let rowsHtml = "";
        filtered.forEach(item => {
            const isIssued = String(item.action).toLowerCase() === "issued";
            const actionBadge = isIssued
                ? `<span class="badge bg-success"><i class="bi bi-check-circle-fill me-1"></i>Issued</span>`
                : `<span class="badge bg-danger"><i class="bi bi-check2-square me-1"></i>Films Received</span>`;

            const repBadgeClass = item.reporting_badge === "success"
                ? "bg-success-subtle text-success border border-success-subtle"
                : (item.reporting_badge === "info"
                    ? "bg-info-subtle text-primary border border-info-subtle"
                    : "bg-light text-muted border");

            const trTag = item.transfer_label && item.transfer_label !== "Local"
                ? `<div class="mt-1"><span class="badge bg-warning text-dark" style="font-size:0.64rem;"><i class="bi bi-arrow-left-right me-1"></i>${item.transfer_label}</span></div>`
                : ``;

            rowsHtml += `
            <tr>
                <td>
                    <span class="fw-bold text-primary font-monospace">#${item.booking_id}</span>
                    <strong class="ms-1">${item.patient_name}</strong>
                    <div class="text-muted" style="font-size:0.72rem;">MR: ${item.mr_no}</div>
                    ${trTag}
                </td>
                <td class="fw-semibold">${item.test_name}</td>
                <td class="text-center">${actionBadge}</td>
                <td>
                    <div class="fw-semibold"><i class="bi bi-person me-1 text-muted"></i>${item.user_name}</div>
                    <div class="text-muted" style="font-size:0.72rem;"><i class="bi bi-building me-1"></i>${item.branch_name}</div>
                </td>
                <td><span class="badge ${repBadgeClass}">${item.reporting_status}</span></td>
                <td class="text-end font-monospace text-muted">${item.datetime}</td>
            </tr>`;
        });
        $("#allFilmTableBody").html(rowsHtml);
    }

    $(document).on("click", "#btnAllFilmActivityLog", function () {
        const fromDate = $("#from_date").val();
        const toDate = $("#to_date").val();
        $("#allFilmLogPeriodBadge").text(fromDate && toDate ? `${fromDate} to ${toDate}` : "All Dates");
        $("#allFilmLogSearch").val("");
        window.__allFilmActionFilter = "all";
        $(".all-film-filter-btn").removeClass("active btn-dark").addClass("btn-outline-secondary");
        $('.all-film-filter-btn[data-action="all"]').removeClass("btn-outline-secondary").addClass("active btn-dark");
        $('.all-film-filter-btn[data-action="Issued"]').removeClass("btn-outline-secondary").addClass("btn-outline-success");
        $('.all-film-filter-btn[data-action="Unticked"]').removeClass("btn-outline-secondary").addClass("btn-outline-danger");

        $("#allFilmTableWrap").addClass("d-none");
        $("#allFilmEmpty").addClass("d-none");
        $("#allFilmLoading").removeClass("d-none");
        $("#allFilmActivityModal").modal("show");

        const params = new URLSearchParams();
        if (fromDate) params.append("from_date", fromDate);
        if (toDate) params.append("to_date", toDate);

        axios.get(`${baseUrl}/booking/api/all-film-activity-log?` + params.toString())
            .then(res => {
                window.__allFilmLogsCache = (res.data && res.data.logs) ? res.data.logs : [];
                renderAllFilmActivityTable();
            })
            .catch(err => {
                handleAxiosError(err);
                $("#allFilmEmpty").removeClass("d-none").text("Failed to load film activity log.");
            })
            .finally(() => $("#allFilmLoading").addClass("d-none"));
    });

    $(document).on("input", "#allFilmLogSearch", function () {
        renderAllFilmActivityTable();
    });

    $(document).on("click", ".all-film-filter-btn", function () {
        window.__allFilmActionFilter = $(this).data("action");
        $(".all-film-filter-btn").removeClass("active btn-dark btn-success btn-danger");
        $('.all-film-filter-btn[data-action="all"]').addClass("btn-outline-secondary");
        $('.all-film-filter-btn[data-action="Issued"]').addClass("btn-outline-success");
        $('.all-film-filter-btn[data-action="Unticked"]').addClass("btn-outline-danger");

        const act = window.__allFilmActionFilter;
        if (act === "all") $(this).removeClass("btn-outline-secondary").addClass("active btn-dark");
        else if (act === "Issued") $(this).removeClass("btn-outline-success").addClass("active btn-success");
        else if (act === "Unticked") $(this).removeClass("btn-outline-danger").addClass("active btn-danger");
        renderAllFilmActivityTable();
    });


    // Print Day Full Details
    $(document).on("click", "#btnPrintDayFullDetails", function() {
        let fromDate = $("#from_date").val();
        let toDate = $("#to_date").val();
        let url = baseUrl + "/booking/print-day-details?from_date=" + encodeURIComponent(fromDate || "") + "&to_date=" + encodeURIComponent(toDate || "");
        window.open(url, "_blank");
    });


});


// =========================================================================
// REFUND HISTORY MODAL & PDF EXPORT (VIEW BOOKINGS TOOLBAR)
// =========================================================================
(function () {
    let lastRhRefunds = [];
    let lastRhData = {};

    function rhFmtRs(v) {
        return "Rs. " + Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    }

    function escapeHtmlRh(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    window.refreshRefundHistoryBadge = function () {
        axios.get((window.baseUrl || "") + "/booking/api/refund-history", { params: { scope: "branch" } })
            .then(res => {
                const cnt = res.data?.summary?.pending_requests_count || 0;
                const $b = $("#refundHistoryPendingBadge");
                if (cnt > 0) {
                    $b.text(cnt).removeClass("d-none");
                } else {
                    $b.addClass("d-none");
                }
            })
            .catch(() => {});
    };

    function loadRefundHistoryModal() {
        const dateScope = $("#rhDateScope").val() || "all";
        const branchScope = $("#rhBranchScope").val() || "branch";
        const q = ($("#rhSearchInput").val() || "").trim();

        const params = { scope: branchScope, q: q };
        if (dateScope === "selected") {
            const fd = $("#from_date").val();
            const td = $("#to_date").val();
            if (fd && td) {
                params.from_date = fd;
                params.to_date = td;
            }
        }

        $("#rhLoading").removeClass("d-none");
        axios.get((window.baseUrl || "") + "/booking/api/refund-history", { params })
            .then(res => {
                $("#rhLoading").addClass("d-none");
                const d = res.data || {};
                lastRhData = d;
                lastRhRefunds = d.refunds || [];
                const reqs = (d.requests || []).filter(x => x.status === "Pending");
                const sum = d.summary || {};

                if (d.is_admin) {
                    $("#rhBranchScope").removeClass("d-none");
                    $("#rhTotalRefundedBadge").text("Total Refunded: " + rhFmtRs(sum.total_refunded_amount || 0)).removeClass("d-none");
                } else {
                    $("#rhBranchScope").addClass("d-none");
                    $("#rhTotalRefundedBadge").addClass("d-none");
                }
                $("#rhBranchBadge").text(branchScope === "all" && d.is_admin ? "All Branches" : (d.current_branch_name || "Current Branch"));
                $("#rhCntRefunds").text(lastRhRefunds.length);
                $("#rhCntRequests").text(reqs.length);

                const pCnt = sum.pending_requests_count || 0;
                if (pCnt > 0) {
                    $("#rhPendingReqFooterBadge").text(`${pCnt} Pending Remote Request(s)`).removeClass("d-none");
                    $("#refundHistoryPendingBadge").text(pCnt).removeClass("d-none");
                } else {
                    $("#rhPendingReqFooterBadge").addClass("d-none");
                    $("#refundHistoryPendingBadge").addClass("d-none");
                }

                // Render Completed Refunds
                if (lastRhRefunds.length === 0) {
                    $("#rhRefundsBody").html('<tr><td colspan="8" class="text-center py-4 text-muted fst-italic"><i class="bi bi-inbox fs-4 d-block mb-1 opacity-50"></i>No refunded cases recorded for this filter.</td></tr>');
                } else {
                    $("#rhRefundsBody").html(lastRhRefunds.map(r => {
                        const modeBadge = r.approval_mode === "Remote Approval"
                            ? '<span class="badge bg-primary-subtle text-primary border border-primary-subtle mb-1" style="font-size:0.65rem;"><i class="bi bi-wifi me-1"></i>Remote Approval</span>'
                            : '<span class="badge bg-secondary-subtle text-dark border mb-1" style="font-size:0.65rem;"><i class="bi bi-key me-1"></i>On-Site PIN</span>';
                        return `
                            <tr>
                                <td>
                                    <span class="badge bg-danger-subtle text-danger border border-danger-subtle font-monospace">${escapeHtmlRh(r.ref)}</span>
                                    <div class="text-muted mt-1" style="font-size:0.71rem;">Booking #${r.booking_id}</div>
                                    ${r.booking_date ? `<div class="text-muted font-monospace" style="font-size:0.65rem;">${escapeHtmlRh(r.booking_date)}</div>` : ''}
                                </td>
                                <td class="font-monospace text-muted" style="font-size:0.73rem;">${escapeHtmlRh(r.datetime)}</td>
                                <td>
                                    <div class="fw-bold text-dark">${escapeHtmlRh(r.patient_name)}</div>
                                    <div class="text-muted" style="font-size:0.70rem;">MR: ${escapeHtmlRh(r.mr_no)}</div>
                                    ${r.contact_no && r.contact_no !== '-' ? `<div class="text-muted" style="font-size:0.70rem;"><i class="bi bi-telephone me-1"></i>${escapeHtmlRh(r.contact_no)}</div>` : ''}
                                </td>
                                <td><span class="badge bg-primary-subtle text-primary border border-primary-subtle" style="font-size:0.68rem;">${escapeHtmlRh(r.branch_name)}</span></td>
                                <td style="max-width:170px;">${escapeHtmlRh(r.tests_summary)}</td>
                                <td class="text-end fw-bold text-danger tabular-nums">- ${rhFmtRs(r.refund_amount)}</td>
                                <td>
                                    ${modeBadge}
                                    <div style="font-size:0.72rem;"><strong class="text-muted">Initiated:</strong> ${escapeHtmlRh(r.initiated_by)}</div>
                                    <div style="font-size:0.72rem;"><strong class="text-primary">Approved:</strong> ${escapeHtmlRh(r.approved_by)}</div>
                                </td>
                                <td style="max-width:240px;" class="text-break">${escapeHtmlRh(r.reason)}</td>
                            </tr>
                        `;
                    }).join(''));
                }

                // Render Remote Requests
                if (reqs.length === 0) {
                    $("#rhRequestsBody").html('<tr><td colspan="7" class="text-center py-4 text-muted fst-italic">No remote refund approval requests submitted yet.</td></tr>');
                } else {
                    $("#rhRequestsBody").html(reqs.map(req => {
                        let stBadge = '<span class="badge bg-secondary">' + escapeHtmlRh(req.status) + '</span>';
                        if (req.status === "Pending") stBadge = '<span class="badge bg-warning text-dark"><i class="bi bi-hourglass-split me-1"></i>Pending Admin</span>';
                        else if (req.status === "Approved") stBadge = `<span class="badge bg-success"><i class="bi bi-check-circle me-1"></i>Approved</span><div class="text-muted mt-1" style="font-size:0.66rem;">${escapeHtmlRh(req.reviewed_by || '')}<br>${escapeHtmlRh(req.reviewed_at || '')}</div>`;
                        else if (req.status === "Rejected") stBadge = `<span class="badge bg-danger"><i class="bi bi-x-circle me-1"></i>Rejected</span><div class="text-muted mt-1" style="font-size:0.66rem;">${escapeHtmlRh(req.reviewed_by || '')}<br>${escapeHtmlRh(req.reviewed_at || '')}</div>`;

                        return `
                            <tr>
                                <td>
                                    <span class="badge bg-light text-dark border font-monospace">${escapeHtmlRh(req.ref)}</span>
                                    <div class="text-muted mt-1" style="font-size:0.71rem;">Booking #${req.booking_id}</div>
                                    ${req.booking_date ? `<div class="text-muted font-monospace" style="font-size:0.65rem;">Booked: ${escapeHtmlRh(req.booking_date)}</div>` : ''}
                                </td>
                                <td class="font-monospace text-muted" style="font-size:0.73rem;">
                                    ${escapeHtmlRh(req.requested_at)}
                                    <div class="font-sans text-dark mt-1"><i class="bi bi-person me-1"></i>${escapeHtmlRh(req.requested_by)}</div>
                                </td>
                                <td>
                                    <div class="fw-bold text-dark">${escapeHtmlRh(req.patient_name)}</div>
                                    <div class="text-muted" style="font-size:0.70rem;">MR: ${escapeHtmlRh(req.mr_no)}</div>
                                    <span class="badge bg-primary-subtle text-primary border border-primary-subtle mt-1" style="font-size:0.66rem;">${escapeHtmlRh(req.branch_name)}</span>
                                </td>
                                <td style="max-width:190px;">
                                    <div>${escapeHtmlRh(req.tests_summary)}</div>
                                    ${req.cash_breakdown ? `<div class="text-warning-emphasis mt-1" style="font-size:0.69rem;"><i class="bi bi-arrow-left-right me-1"></i>${escapeHtmlRh(req.cash_breakdown)}</div>` : ''}
                                </td>
                                <td class="text-end fw-bold text-danger tabular-nums">${rhFmtRs(req.refund_amount)}</td>
                                <td style="max-width:230px;" class="text-break">
                                    <div>${escapeHtmlRh(req.reason)}</div>
                                    ${req.admin_note ? `<div class="text-primary mt-1" style="font-size:0.70rem;"><strong>Admin Note:</strong> ${escapeHtmlRh(req.admin_note)}</div>` : ''}
                                </td>
                                <td class="text-center">${stBadge}</td>
                            </tr>
                        `;
                    }).join(''));
                }
            })
            .catch(err => {
                $("#rhLoading").addClass("d-none");
                console.error("Failed to load refund history:", err);
                $("#rhRefundsBody").html('<tr><td colspan="8" class="text-center py-4 text-danger">Failed to load refund history.</td></tr>');
            });
    }

    $(document).ready(function () {
        refreshRefundHistoryBadge();

        $(document).on("click", "#btnRefundHistory", function () {
            const modalEl = document.getElementById("refundHistoryModal");
            if (modalEl) {
                bootstrap.Modal.getOrCreateInstance(modalEl).show();
                loadRefundHistoryModal();
            }
        });

        $(document).on("click", ".rh-tab-btn", function () {
            $(".rh-tab-btn").removeClass("active btn-danger").addClass("btn-outline-secondary");
            $(this).removeClass("btn-outline-secondary").addClass("active btn-danger");
            const tab = $(this).data("tab");
            if (tab === "refunds") {
                $("#rhPaneRefunds").show();
                $("#rhPaneRequests").hide();
            } else {
                $("#rhPaneRefunds").hide();
                $("#rhPaneRequests").show();
            }
        });

        $(document).on("change", "#rhDateScope, #rhBranchScope", loadRefundHistoryModal);
        let rhSearchTimer = null;
        $(document).on("input", "#rhSearchInput", function () {
            clearTimeout(rhSearchTimer);
            rhSearchTimer = setTimeout(loadRefundHistoryModal, 300);
        });

        $(document).on("click", "#btnExportRefundHistoryPDF", function () {
            if (!lastRhRefunds || lastRhRefunds.length === 0) {
                if (typeof showToastMessage === "function") showToastMessage("warning", "No completed refunds to export.");
                else Swal.fire({ icon: "info", title: "No Data", text: "No completed refunds to export.", timer: 2000, showConfirmButton: false });
                return;
            }
            const { jsPDF } = window.jspdf;
            const doc = new jsPDF({ orientation: "landscape", unit: "pt", format: "a4" });
            const pw = doc.internal.pageSize.getWidth();
            const safe = v => String(v || "").replace(/→/g, "->").replace(/—/g, "-").replace(/•/g, "|");

            doc.setFillColor(153, 27, 27);
            doc.rect(0, 0, pw, 50, "F");
            doc.setTextColor(255, 255, 255);
            doc.setFontSize(14);
            doc.setFont("helvetica", "bold");
            doc.text("TMC DIAGNOSTIC CENTER -- REFUND HISTORY REPORT", 24, 24);
            doc.setFontSize(8.5);
            doc.setFont("helvetica", "normal");
            doc.setTextColor(254, 226, 226);
            doc.text(`Branch: ${safe($("#rhBranchBadge").text())}  |  Total Refunds: ${lastRhRefunds.length}  |  Generated: ${new Date().toLocaleString()}`, 24, 40);

            let totalAmt = 0;
            const body = lastRhRefunds.map((r, idx) => {
                totalAmt += Number(r.refund_amount || 0);
                return [
                    idx + 1,
                    `${safe(r.ref)}
B#${r.booking_id}`,
                    safe(r.datetime),
                    `${safe(r.patient_name)}
MR: ${safe(r.mr_no)}
${safe(r.contact_no)}`,
                    safe(r.branch_name),
                    safe(r.tests_summary),
                    `Rs. ${Number(r.refund_amount || 0).toLocaleString()}`,
                    `${safe(r.approval_mode)}
Init: ${safe(r.initiated_by)}
Appr: ${safe(r.approved_by)}`,
                    safe(r.reason)
                ];
            });

            doc.autoTable({
                startY: 62,
                head: [["S.No", "Ref / Case", "Date & Time", "Patient", "Branch", "Tests Refunded", "Amount", "Authorization", "Reason & Breakdown"]],
                body: body,
                foot: [[
                    { content: `TOTAL REFUNDED (${lastRhRefunds.length} cases)`, colSpan: 6, styles: { halign: "right", fontStyle: "bold" } },
                    `Rs. ${totalAmt.toLocaleString()}`,
                    "",
                    ""
                ]],
                theme: "grid",
                headStyles: { fillColor: [153, 27, 27], textColor: 255, fontSize: 7.8 },
                bodyStyles: { fontSize: 7.0, textColor: 40 },
                footStyles: { fillColor: [254, 226, 226], textColor: [153, 27, 27], fontStyle: "bold", fontSize: 8 },
                margin: { left: 20, right: 20 }
            });

            doc.save(`TMC_Refund_History_${new Date().toISOString().split('T')[0]}.pdf`);
        });
    });
})();


// =========================================================================
// LIVE REMOTE REFUND APPROVAL NOTIFICATION BANNER (PERSISTENT / 30s+ SAFE)
// =========================================================================
(function () {
    const ACK_STORAGE_KEY = "tmc_ack_refund_notifs_v1";
    let knownReviewedIds = new Set();
    let initializedPoll = false;
    let pollTimerId = null;
    let localInstantBanners = [];

    function getAckSet() {
        try {
            const raw = localStorage.getItem(ACK_STORAGE_KEY);
            return new Set(JSON.parse(raw || "[]"));
        } catch (e) {
            return new Set();
        }
    }

    function addAckId(id) {
        try {
            const s = getAckSet();
            s.add(String(id));
            // Keep storage compact (last 100 dismissed IDs)
            const arr = Array.from(s).slice(-100);
            localStorage.setItem(ACK_STORAGE_KEY, JSON.stringify(arr));
        } catch (e) {}
    }

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtAmt(v) {
        return "Rs. " + Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    }

    window.showLocalInstantRefundBanner = function (info) {
        const key = "instant-" + info.booking_id + "-" + Date.now();
        localInstantBanners.push({
            key: key,
            booking_id: info.booking_id,
            patient_name: info.patient_name || "Patient",
            mr_no: info.mr_no || "-",
            refund_amount: info.refund_amount || 0,
            expiresAt: Date.now() + 45000 // at least 45 seconds unless manually dismissed
        });
        renderBanners(window._lastRefundNotifData || { pending: [], recent_reviewed: [] });
    };

    function renderBanners(data) {
        const $wrap = $("#remoteRefundBannerContainer");
        if (!$wrap.length) return;

        const ackSet = getAckSet();
        const now = Date.now();
        localInstantBanners = localInstantBanners.filter(b => b.expiresAt > now);

        const reviewed = (data.recent_reviewed || []).filter(r => !ackSet.has(String(r.id)));
        const pending = data.pending || [];

        const cards = [];

        // 1. Approved / Rejected Remote Refunds (Persistent until Dismissed!)
        reviewed.forEach(r => {
            if (r.status === "Approved") {
                cards.push(`
                    <div class="alert alert-success border-success shadow-sm d-flex align-items-center justify-content-between gap-3 py-2 px-3 mb-2" role="alert" style="border-left: 5px solid #16a34a !important;">
                        <div class="d-flex align-items-center gap-3">
                            <div class="rounded-circle bg-success text-white d-flex align-items-center justify-content-center flex-shrink-0" style="width:36px;height:36px;">
                                <i class="bi bi-check-lg fs-5"></i>
                            </div>
                            <div class="small">
                                <div class="fw-bold text-success fs-6">
                                    Patient Refund Successful &mdash; ${esc(r.patient_name)} (Booking #${r.booking_id})
                                </div>
                                <div class="text-dark">
                                    <strong>${fmtAmt(r.refund_amount)}</strong> refunded from <strong>${esc(r.branch_name)}</strong> cash drawer
                                    &bull; MR: <span class="font-monospace">${esc(r.mr_no)}</span>
                                    &bull; Approved remotely by <strong>${esc(r.reviewed_by)}</strong> (${esc(r.reviewed_at || '')})
                                    ${r.admin_note ? `<span class="ms-1 text-success-emphasis">&mdash; Note: "${esc(r.admin_note)}"</span>` : ''}
                                </div>
                            </div>
                        </div>
                        <button type="button" class="btn btn-sm btn-outline-success fw-semibold text-nowrap btn-dismiss-refund-notif" data-id="${r.id}">
                            <i class="bi bi-check2 me-1"></i>Got It
                        </button>
                    </div>
                `);
            } else if (r.status === "Rejected") {
                cards.push(`
                    <div class="alert alert-danger border-danger shadow-sm d-flex align-items-center justify-content-between gap-3 py-2 px-3 mb-2" role="alert" style="border-left: 5px solid #dc2626 !important;">
                        <div class="d-flex align-items-center gap-3">
                            <div class="rounded-circle bg-danger text-white d-flex align-items-center justify-content-center flex-shrink-0" style="width:36px;height:36px;">
                                <i class="bi bi-x-lg fs-5"></i>
                            </div>
                            <div class="small">
                                <div class="fw-bold text-danger">
                                    Refund Request Rejected (${esc(r.ref)}) &mdash; ${esc(r.patient_name)} (Booking #${r.booking_id})
                                </div>
                                <div class="text-dark">
                                    Booking remains active &bull; Rejected by <strong>${esc(r.reviewed_by)}</strong> (${esc(r.reviewed_at || '')})
                                    ${r.admin_note ? `&bull; <strong>Admin Note:</strong> "${esc(r.admin_note)}"` : ''}
                                </div>
                            </div>
                        </div>
                        <button type="button" class="btn btn-sm btn-outline-danger fw-semibold text-nowrap btn-dismiss-refund-notif" data-id="${r.id}">
                            Dismiss
                        </button>
                    </div>
                `);
            }
        });

        // 2. Local Instant PIN Refund Banner (stays 45s or until dismissed)
        localInstantBanners.forEach(b => {
            cards.push(`
                <div class="alert alert-success border-success shadow-sm d-flex align-items-center justify-content-between gap-3 py-2 px-3 mb-2" role="alert" style="border-left: 5px solid #16a34a !important;">
                    <div class="d-flex align-items-center gap-2 small">
                        <i class="bi bi-check-circle-fill text-success fs-5"></i>
                        <div>
                            <strong class="text-success">Patient Refund Successful:</strong>
                            <strong>${esc(b.patient_name)}</strong> (Booking #${b.booking_id}, MR: ${esc(b.mr_no)}) &mdash; <strong>${fmtAmt(b.refund_amount)}</strong> refunded immediately via Admin PIN.
                        </div>
                    </div>
                    <button type="button" class="btn btn-sm btn-outline-success py-0 px-2 btn-dismiss-local-refund" data-key="${b.key}">Dismiss</button>
                </div>
            `);
        });

        // 3. Pending Refund Reviewal Strip (shows while awaiting Admin reviewal)
        if (pending.length > 0) {
            const summaryTxt = pending.map(p => `<strong>${esc(p.patient_name)}</strong> (#${p.booking_id}, ${fmtAmt(p.refund_amount)} &mdash; ${esc(p.ref)})`).join(" &nbsp;|&nbsp; ");
            const isAdminRole = (typeof userRole !== "undefined" && String(userRole).toLowerCase() === "admin");
            const actionBtnHtml = isAdminRole
                ? `<a href="${window.baseUrl || ""}/admin/approvals#tab-refund-reviewals" class="btn btn-sm btn-warning fw-semibold text-dark py-0 px-2 text-nowrap shadow-sm"><i class="bi bi-box-arrow-up-right me-1"></i>Open Refund Reviewals</a>`
                : `<button type="button" class="btn btn-sm btn-outline-dark fw-semibold py-0 px-2 text-nowrap" onclick="$('#btnRefundHistory').trigger('click')"><i class="bi bi-arrow-counterclockwise me-1"></i>View Refund History</button>`;
            cards.push(`
                <div class="alert alert-warning border-warning py-2 px-3 mb-2 d-flex flex-wrap align-items-center justify-content-between gap-2 small shadow-sm" style="border-left: 5px solid #d97706 !important;">
                    <div>
                        <i class="bi bi-hourglass-split me-1 text-warning-emphasis"></i>
                        <strong>Refund Reviewal to Admin (${pending.length}):</strong> ${summaryTxt}
                    </div>
                    <div class="d-flex align-items-center gap-2 ms-auto">
                        ${actionBtnHtml}
                        <span class="text-muted text-nowrap" style="font-size:0.72rem;"><i class="bi bi-arrow-repeat me-1"></i>Auto-updating...</span>
                    </div>
                </div>
            `);
        }

        if (cards.length > 0) {
            $wrap.html(cards.join("")).show();
        } else {
            $wrap.empty().hide();
        }
    }

    window.pollRemoteRefundNotifications = function () {
        if (document.visibilityState === "hidden") return;
        axios.get((window.baseUrl || "") + "/booking/api/refund-requests/notifications")
            .then(res => {
                const d = res.data || { pending: [], recent_reviewed: [] };
                window._lastRefundNotifData = d;

                const rev = d.recent_reviewed || [];
                let hasNewlyReviewed = false;
                rev.forEach(r => {
                    if (!knownReviewedIds.has(r.id)) {
                        if (initializedPoll) hasNewlyReviewed = true;
                        knownReviewedIds.add(r.id);
                    }
                });
                initializedPoll = true;

                renderBanners(d);

                // Update Refund History badge count
                const pCnt = (d.pending || []).length;
                const $b = $("#refundHistoryPendingBadge");
                if ($b.length) {
                    if (pCnt > 0) $b.text(pCnt).removeClass("d-none");
                    else $b.addClass("d-none");
                }

                // If Admin just approved/rejected remotely while this tab was open, reload bookings table automatically!
                if (hasNewlyReviewed && typeof getAllTestBookings === "function") {
                    getAllTestBookings();
                }
            })
            .catch(err => {
                if (err.response && (err.response.status === 401 || err.response.status === 403)) {
                    if (pollTimerId) clearInterval(pollTimerId);
                }
            });
    };

    $(document).ready(function () {
        $(document).on("click", ".btn-dismiss-refund-notif", function () {
            const id = $(this).data("id");
            addAckId(id);
            renderBanners(window._lastRefundNotifData || { pending: [], recent_reviewed: [] });
        });
        $(document).on("click", ".btn-dismiss-local-refund", function () {
            const k = $(this).data("key");
            localInstantBanners = localInstantBanners.filter(b => b.key !== k);
            renderBanners(window._lastRefundNotifData || { pending: [], recent_reviewed: [] });
        });

        // Initial poll + gentle 6s polling when page is visible
        pollRemoteRefundNotifications();
        pollTimerId = setInterval(pollRemoteRefundNotifications, 6000);
        document.addEventListener("visibilitychange", () => {
            if (document.visibilityState === "visible") pollRemoteRefundNotifications();
        });
    });
})();

// =============================================================
// PERSISTENT INCOMING TRANSFER BANNER ON VIEW BOOKINGS
// (Remains visible until user explicitly clicks "Got it")
// =============================================================
(function () {
    function escT(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    window.renderIncomingTransferBanners = function (items) {
        const $wrap = $("#incomingTransferBannerContainer");
        if (!$wrap.length) return;

        const ackSet = typeof window.getIncomingTransferAckSet === "function"
            ? window.getIncomingTransferAckSet()
            : new Set();

        const unacked = (items || []).filter(it => !ackSet.has(String(it.id)));
        window._lastIncomingTransferItems = items || [];

        if (!unacked.length) {
            $wrap.hide().empty();
            return;
        }

        // Also mark visible items as toast-seen so leaving View Bookings won't re-pop old toasts
        if (typeof window.markIncomingTransferToastSeen === "function") {
            unacked.forEach(it => window.markIncomingTransferToastSeen(it.id));
        }

        const html = unacked.map(it => {
            const duePill = it.has_due
                ? `<span class="badge bg-danger text-white px-2 py-1 fw-bold" style="font-size:0.78rem;"><i class="bi bi-exclamation-circle-fill me-1"></i>Due Pending: Rs. ${Number(it.due_amount || 0).toLocaleString()}</span>`
                : `<span class="badge bg-success text-white px-2 py-1 fw-bold" style="font-size:0.78rem;"><i class="bi bi-check-circle-fill me-1"></i>Dues Cleared</span>`;
            const reasonHtml = it.reason
                ? `<span class="ms-2 text-muted small">&bull; Reason: <em>${escT(it.reason)}</em></span>`
                : "";

            return `
            <div class="incoming-transfer-banner mb-2 d-flex flex-wrap align-items-center justify-content-between gap-2" data-transfer-id="${it.id}">
                <div class="d-flex align-items-start gap-3">
                    <div class="rounded-circle d-flex align-items-center justify-content-center flex-shrink-0" style="width:38px; height:38px; background:rgba(6,182,212,0.16); color:#0891b2; font-size:1.15rem;">
                        <i class="bi bi-box-arrow-in-right"></i>
                    </div>
                    <div>
                        <div class="d-flex flex-wrap align-items-center gap-2">
                            <span class="fw-bold" style="font-size:0.95rem;">Incoming Transferred Case</span>
                            <span class="badge badge-transfer-in font-monospace" style="font-size:0.74rem;">Booking #${it.old_booking_id || it.new_booking_id}</span>
                            <span class="badge bg-secondary-subtle text-body border" style="font-size:0.72rem;">From ${escT(it.from_branch_name)}</span>
                            ${duePill}
                        </div>
                        <div class="small mt-1">
                            <strong>${escT(it.patient_name)}</strong> <span class="text-muted">(MR: ${escT(it.mr_no)})</span>
                            &bull; <span class="text-muted">Tests:</span> <strong>${escT(it.tests_summary)}</strong>
                        </div>
                        <div class="text-muted mt-1" style="font-size:0.76rem;">
                            <i class="bi bi-person-check me-1"></i>Transferred by <strong>${escT(it.transferred_by)}</strong>
                            <span class="ms-2 font-monospace"><i class="bi bi-clock me-1"></i>${escT(it.transferred_at)}</span>
                            ${reasonHtml}
                        </div>
                    </div>
                </div>
                <div class="d-flex align-items-center gap-2 ms-auto">
                    <button type="button" class="btn btn-sm btn-warning text-dark fw-bold px-3 shadow-sm btn-view-in-transfers" data-id="${it.id}" data-booking-id="${it.new_booking_id}">
                        <i class="bi bi-arrow-right-circle-fill me-1"></i>View in Appointments &amp; Transfers
                    </button>
                </div>
            </div>`;
        }).join("");

        $wrap.html(html).show();
    };

    $(document).ready(function () {
        $(document).on("click", ".btn-view-in-transfers", function () {
            const id = $(this).data("id");
            const bookingId = $(this).data("booking-id");
            if (typeof window.ackIncomingTransfer === "function") {
                window.ackIncomingTransfer(id);
            }
            window.location.href = `${baseUrl}/booking/appointments-transfers?tab=Transferred&highlight=${encodeURIComponent(bookingId || "")}`;
        });

        // If global poller already loaded items before view_booking.js finished binding, render immediately
        if (window._lastIncomingTransferItems) {
            window.renderIncomingTransferBanners(window._lastIncomingTransferItems);
        }
    });
})();
