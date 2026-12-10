(function () {
    "use strict";

    let currentLookupUnit = null;
    let html5QrCode = null;
    let cameraRunning = false;
    let isSubmitting = false;

    function escH(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function itemBadge(itemType, label) {
        if (itemType === "MRI_FILM") {
            return `<span class="badge" style="background:#2563eb;">${escH(label)}</span>`;
        }
        if (itemType === "XRAY_FILM") {
            return `<span class="badge bg-info text-dark">${escH(label)}</span>`;
        }
        if (itemType === "MRI_CONTRAST") {
            return `<span class="badge" style="background:#7c3aed;">${escH(label)}</span>`;
        }
        return `<span class="badge bg-dark"><i class="bi bi-tag-fill me-1"></i>${escH(label)}</span>`;
    }

    function statusBadge(status) {
        if (status === "InCentralStore" || status === "InBranchStore") return '<span class="badge bg-success-subtle text-success border border-success-subtle">Available (Central Store)</span>';
        if (status === "PendingApproval" || status === "Pending") return '<span class="badge bg-warning text-dark">Pending Approval</span>';
        if (status === "Approved" || status === "Issued") return '<span class="badge bg-success">Approved &amp; Issued</span>';
        if (status === "Rejected") return '<span class="badge bg-danger">Rejected (Returned)</span>';
        return `<span class="badge bg-secondary">${escH(status)}</span>`;
    }

    function hideAlerts() {
        $("#scanErrorAlert").addClass("d-none").text("");
        $("#scanSuccessAlert").addClass("d-none").text("");
    }

    function clearPreview() {
        currentLookupUnit = null;
        $("#scanPreviewCard").addClass("d-none").removeClass("ready blocked");
        $("#prevBlockedBox, #prevReadyBox, #prevMriCreditNotice, #btnClearLookup").addClass("d-none");
        $("#scanTechNote").val("");
    }

    function loadSummary() {
        axios.get("/inventory/api/scan/summary")
            .then(res => {
                const d = res.data || {};
                if (d.branch_name) {
                    $("#scanBranchNameLabel").text(d.branch_name);
                    $("#scanBranchBadge").text(d.branch_name);
                }
                const iss = d.branch_issued || {};
                const pnd = d.branch_pending || {};
                $("#kpiBranchMri").text(iss.MRI_FILM || 0);
                $("#kpiBranchXray").text(iss.XRAY_FILM || 0);
                $("#kpiBranchContrast").text(iss.MRI_CONTRAST || 0);
                $("#kpiBranchMisc").text(iss.MISC || 0);

                $("#kpiBranchMriSub").text((pnd.MRI_FILM || 0) > 0 ? `${pnd.MRI_FILM} pending approval` : "Adds +100 films to printer");
                $("#kpiBranchXraySub").text((pnd.XRAY_FILM || 0) > 0 ? `${pnd.XRAY_FILM} pending approval` : "Logged to your branch");
                $("#kpiBranchContrastSub").text((pnd.MRI_CONTRAST || 0) > 0 ? `${pnd.MRI_CONTRAST} pending approval` : "20ml vials tracked");
                $("#kpiBranchMiscSub").text((pnd.MISC || 0) > 0 ? `${pnd.MISC} pending approval` : "Custom tagged supplies");

                const rows = d.recent_requests || [];
                $("#scanHistoryCount").text(rows.length);
                renderHistory(rows);
            })
            .catch(err => {
                console.error("Failed to load scan summary:", err);
                const errMsg = err.response?.data?.error || "Failed to load branch scan history.";
                $("#scanHistoryBody").html(`<tr><td colspan="7" class="text-center py-3 text-danger">${escH(errMsg)}</td></tr>`);
                $("#scanHistoryMobileList").html(`<div class="text-center py-3 text-danger small">${escH(errMsg)}</div>`);
            });
    }

    function printerStatusPill(r) {
        if (!r.credits_mri_printer) return "";
        if (r.status === "Pending") {
            return `<span class="badge bg-primary-subtle text-primary border border-primary-subtle" style="font-size:0.70rem;"><i class="bi bi-lightning-charge-fill me-1"></i>+${r.units_per_pack} Films Active</span>`;
        }
        if (r.status === "Approved") {
            return `<span class="badge bg-success-subtle text-success border border-success-subtle" style="font-size:0.70rem;">+${r.units_per_pack} Films Confirmed</span>`;
        }
        if (r.status === "Rejected") {
            return `<span class="badge bg-danger-subtle text-danger border border-danger-subtle" style="font-size:0.70rem;">-${r.units_per_pack} Films Reversed</span>`;
        }
        return "";
    }

    function renderHistory(rows) {
        if (!rows.length) {
            $("#scanHistoryBody").html('<tr><td colspan="7" class="text-center py-4 text-muted fst-italic">No inventory scan-out requests submitted yet for this branch.</td></tr>');
            $("#scanHistoryMobileList").html('<div class="text-center py-4 text-muted small fst-italic">No inventory scan-out requests submitted yet for this branch.</div>');
            return;
        }

        // Desktop table rows
        $("#scanHistoryBody").html(rows.map(r => {
            const pPill = printerStatusPill(r);
            const reviewHtml = r.reviewed_by
                ? `<div class="fw-semibold">${escH(r.reviewed_by)}</div>
                   <div class="text-muted" style="font-size:0.72rem;">${escH(r.reviewed_at || "")}</div>
                   ${r.admin_note ? `<div class="small text-secondary mt-1 fst-italic">"${escH(r.admin_note)}"</div>` : ""}`
                : '<span class="text-muted fst-italic">Awaiting Admin</span>';

            return `
            <tr>
                <td class="fw-semibold text-muted">${escH(r.ref)}</td>
                <td><span class="unit-code-pill">#${escH(r.unit_code)}</span></td>
                <td>
                    ${itemBadge(r.item_type, r.item_label)}
                    <div class="text-muted" style="font-size:0.73rem;">${r.units_per_pack} ${escH(r.sub_unit)}</div>
                </td>
                <td class="text-nowrap">${escH(r.requested_at)}</td>
                <td>${r.technician_note ? escH(r.technician_note) : '<span class="text-muted">—</span>'}</td>
                <td>
                    ${statusBadge(r.status)}
                    ${pPill ? `<div class="mt-1">${pPill}</div>` : ""}
                </td>
                <td>${reviewHtml}</td>
            </tr>`;
        }).join(""));

        // Mobile card list
        $("#scanHistoryMobileList").html(rows.map(r => {
            const pPill = printerStatusPill(r);
            return `
            <div class="scan-mobile-item">
                <div class="d-flex justify-content-between align-items-center gap-2 mb-1">
                    <div class="d-flex align-items-center gap-2 flex-wrap">
                        <span class="unit-code-pill">#${escH(r.unit_code)}</span>
                        ${itemBadge(r.item_type, r.item_label)}
                    </div>
                    ${statusBadge(r.status)}
                </div>
                <div class="d-flex justify-content-between align-items-center small text-muted mt-1">
                    <span>${escH(r.ref)} &middot; ${r.units_per_pack} ${escH(r.sub_unit)}</span>
                    <span>${escH(r.requested_at)}</span>
                </div>
                ${pPill ? `<div class="mt-1">${pPill}</div>` : ""}
                ${r.technician_note ? `<div class="small mt-1"><i class="bi bi-chat-left-text me-1 text-muted"></i>${escH(r.technician_note)}</div>` : ""}
                ${r.reviewed_by ? `<div class="small text-muted mt-1">Reviewed by <strong>${escH(r.reviewed_by)}</strong>${r.admin_note ? ` — <em>"${escH(r.admin_note)}"</em>` : ""}</div>` : ""}
            </div>`;
        }).join(""));
    }

    function lookupUnit(rawCode) {
        const code = (rawCode || "").trim();
        hideAlerts();
        clearPreview();

        if (!code) {
            $("#scanErrorAlert").removeClass("d-none").text("Please scan a QR code or type a 4-digit ID first.");
            return;
        }

        const $btn = $("#btnLookupUnit");
        $btn.prop("disabled", true).html('<span class="spinner-border spinner-border-sm"></span>');

        axios.get("/inventory/api/scan/lookup", { params: { code } })
            .then(res => {
                const u = res.data || {};
                currentLookupUnit = u;

                $("#prevItemBadge").replaceWith(
                    $(itemBadge(u.item_type, u.item_label)).attr("id", "prevItemBadge")
                );
                $("#prevUnitCode").text(`#${u.unit_code}`);
                $("#prevStatusBadge").replaceWith(
                    $(statusBadge(u.status)).attr("id", "prevStatusBadge")
                );
                $("#prevTitle").text(`${u.item_label} — ${u.units_per_pack} ${u.sub_unit} (${u.pack_noun})`);
                $("#prevBranch").text(u.branch_name || "—");
                $("#prevLot").text(u.lot_number || "—");
                $("#prevExpiry").text(u.expiry_date || "—");

                const $card = $("#scanPreviewCard").removeClass("d-none ready blocked");
                $("#btnClearLookup").removeClass("d-none");

                if (u.can_request_out) {
                    $card.addClass("ready");
                    $("#prevReadyBox").removeClass("d-none");
                    if (u.credits_mri_printer) {
                        $("#prevMriCount").text(u.units_per_pack || 100);
                        $("#prevMriCreditNotice").removeClass("d-none");
                    } else {
                        $("#prevMriCreditNotice").addClass("d-none");
                    }
                    // Smooth scroll preview into view on mobile
                    if (window.innerWidth < 768) {
                        $card[0].scrollIntoView({ behavior: "smooth", block: "nearest" });
                    }
                } else {
                    $card.addClass("blocked");
                    $("#prevBlockedReason").text(u.block_reason || "This item cannot be taken right now.");
                    $("#prevBlockedBox").removeClass("d-none");
                }
            })
            .catch(err => {
                const msg = err.response?.data?.error || "Could not look up that inventory ID.";
                $("#scanErrorAlert").removeClass("d-none").text(msg);
            })
            .finally(() => {
                $btn.prop("disabled", false).html('<i class="bi bi-search me-1"></i><span>Look Up</span>');
            });
    }

    function submitScanOut() {
        if (!currentLookupUnit || !currentLookupUnit.can_request_out || isSubmitting) return;
        isSubmitting = true;
        hideAlerts();

        const $btn = $("#btnSubmitScanOut");
        $btn.prop("disabled", true).html('<span class="spinner-border spinner-border-sm me-1"></span>Submitting...');

        axios.post("/inventory/api/scan/submit", {
            code: currentLookupUnit.unit_code,
            note: ($("#scanTechNote").val() || "").trim()
        })
            .then(res => {
                const d = res.data || {};
                $("#scanSuccessAlert")
                    .removeClass("d-none")
                    .html(`<i class="bi bi-check-circle-fill me-1"></i>${escH(d.message || "Item sent for Admin approval.")}`);
                if (typeof showToastMessage === "function") {
                    showToastMessage("success", d.message || "Submitted for approval.");
                }
                clearPreview();
                $("#scanCodeInput").val("").focus();
                loadSummary();
            })
            .catch(err => {
                const msg = err.response?.data?.error || "Failed to submit scan-out request.";
                $("#scanErrorAlert").removeClass("d-none").text(msg);
            })
            .finally(() => {
                isSubmitting = false;
                $btn.prop("disabled", false).html('<i class="bi bi-check2-circle me-1"></i>Take Item &amp; Send for Approval');
            });
    }

    async function stopCamera() {
        if (html5QrCode && cameraRunning) {
            try {
                await html5QrCode.stop();
                await html5QrCode.clear();
            } catch (e) {
                console.warn("Camera stop warning:", e);
            }
        }
        cameraRunning = false;
        $("#cameraWrapper").addClass("d-none");
        $("#btnToggleCamera")
            .removeClass("btn-danger")
            .addClass("btn-outline-primary")
            .html('<i class="bi bi-camera-video me-2"></i>Start Camera QR Scanner');
    }

    async function startCamera() {
        hideAlerts();
        if (typeof Html5Qrcode === "undefined") {
            $("#scanErrorAlert").removeClass("d-none").text("Camera QR library failed to load. You can still use a USB scanner or type the 4-digit ID.");
            return;
        }
        $("#cameraWrapper").removeClass("d-none");
        $("#cameraStatusMsg").text("Starting camera...");
        $("#btnToggleCamera")
            .removeClass("btn-outline-primary")
            .addClass("btn-danger")
            .html('<i class="bi bi-stop-circle me-2"></i>Stop Camera Scanner');

        try {
            html5QrCode = new Html5Qrcode("qrReaderContainer");
            cameraRunning = true;
            const qrBoxSize = (vw, vh) => {
                const s = Math.max(150, Math.min(240, Math.floor(Math.min(vw, vh) * 0.72)));
                return { width: s, height: s };
            };
            await html5QrCode.start(
                { facingMode: "environment" },
                { fps: 10, qrbox: qrBoxSize },
                async (decodedText) => {
                    if (!decodedText) return;
                    $("#scanCodeInput").val(decodedText.trim());
                    await stopCamera();
                    lookupUnit(decodedText.trim());
                },
                () => { /* ignore frame-level scan misses */ }
            );
            $("#cameraStatusMsg").text("Point camera at the QR sticker on the packet or vial...");
        } catch (err) {
            console.error("Camera error:", err);
            await stopCamera();
            $("#scanErrorAlert")
                .removeClass("d-none")
                .text("Unable to access camera (browsers require HTTPS or localhost for camera access). You can still use a USB scanner or enter the 6-digit ID manually.");
        }
    }

    $(document).ready(function () {
        loadSummary();

        $("#btnRefreshScanSummary").on("click", loadSummary);
        $("#btnLookupUnit").on("click", function () {
            lookupUnit($("#scanCodeInput").val());
        });
        $("#scanCodeInput").on("keydown", function (e) {
            if (e.key === "Enter") {
                e.preventDefault();
                lookupUnit($(this).val());
            }
        });
        $("#scanTechNote").on("keydown", function (e) {
            if (e.key === "Enter") {
                e.preventDefault();
                submitScanOut();
            }
        });
        $("#btnSubmitScanOut").on("click", submitScanOut);
        $("#btnClearLookup").on("click", function () {
            hideAlerts();
            clearPreview();
            $("#scanCodeInput").val("").focus();
        });
        $("#btnToggleCamera").on("click", function () {
            if (cameraRunning) {
                stopCamera();
            } else {
                startCamera();
            }
        });

        $(window).on("beforeunload", function () {
            if (cameraRunning && html5QrCode) {
                try { html5QrCode.stop(); } catch (_) {}
            }
        });
    });
})();
