(function () {
    let finData = null;
    let activeTab = "daily";
    let selectedBranchId = "";
    let dailyChipFilter = "all";
    let hqTypeFilter = "ALL";

    // Online Payments Modal state & cache
    let onlineData = null;
    let onlineCacheKey = "";
    let onlineModeFilter = "ALL";
    let onlineDateFilter = null; // optional YYYY-MM-DD when opened from a specific day cell

    // Accounting Statement & Double-Entry Ledger state & cache (isolated from Tab 1 / Tab 2)
    let ledgerData = null;
    let ledgerCacheKey = "";
    let acctBranchId = "";
    let acctView = "statement";       // "statement" | "double_entry"
    let acctMode = "ALL";             // "ALL" | "CASH" | "ONLINE"
    let acctGranularity = "DAILY";    // "DAILY" | "DETAILED"
    let acctOpeningMode = "CARRY_FORWARD"; // "CARRY_FORWARD" | "ZERO"
    let selectedTAccountCode = "1010";

    // Chart.js live instances
    const charts = {
        dailyTrend: null,
        cumulative: null,
        branchOrWeekly: null,
        expenseMix: null,
        collectionMix: null
    };

    function escH(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtRs(val, showPlus = false) {
        const num = Number(val || 0);
        const absStr = Math.abs(num).toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
        if (num < 0) return `-Rs. ${absStr}`;
        if (showPlus && num > 0) return `+Rs. ${absStr}`;
        return `Rs. ${absStr}`;
    }

    function fmtNum(val) {
        const num = Number(val || 0);
        return num.toLocaleString("en-US", { minimumFractionDigits: 0, maximumFractionDigits: 2 });
    }

    function getDefaultLabMonth() {
        const now = new Date();
        if (now.getHours() < 8) now.setDate(now.getDate() - 1);
        const y = now.getFullYear();
        const m = String(now.getMonth() + 1).padStart(2, "0");
        return `${y}-${m}`;
    }

    function getTodayDateStr() {
        if (typeof getGlobalLabDate === "function") return getGlobalLabDate(0);
        const now = new Date();
        if (now.getHours() < 8) now.setDate(now.getDate() - 1);
        const y = now.getFullYear();
        const m = String(now.getMonth() + 1).padStart(2, "0");
        const d = String(now.getDate()).padStart(2, "0");
        return `${y}-${m}-${d}`;
    }

    function shiftMonth(monthStr, delta) {
        const [y, m] = (monthStr || getDefaultLabMonth()).split("-").map(Number);
        const dt = new Date(y, (m - 1) + delta, 1);
        return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
    }

    function getGeneratedStamp() {
        const d = new Date();
        const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
        let h = d.getHours();
        const ap = h >= 12 ? "PM" : "AM";
        h = h % 12 || 12;
        return `${String(d.getDate()).padStart(2, "0")}-${months[d.getMonth()]}-${d.getFullYear()} ${String(h).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")} ${ap}`;
    }

    function getSelectedBranchLabel() {
        if (!selectedBranchId) return "All Branches (Consolidated)";
        const $btn = $(`.fin-branch-btn[data-branch-id="${selectedBranchId}"]`).first();
        return $btn.data("branch-name") || $btn.text().trim() || `Branch #${selectedBranchId}`;
    }

    function syncBranchButtonsUI() {
        $(".fin-branch-btn").removeClass("active");
        $(`.fin-branch-btn[data-branch-id="${selectedBranchId}"]`).addClass("active");
    }

    function getAcctBranchLabel() {
        if (!acctBranchId) return "All Branches (Consolidated)";
        const $btn = $(`.acct-branch-btn[data-branch-id="${acctBranchId}"]`).first();
        return $btn.data("branch-name") || $btn.text().trim() || `Branch #${acctBranchId}`;
    }

    function syncAcctBranchButtonsUI() {
        $(".acct-branch-btn").removeClass("active");
        $(`.acct-branch-btn[data-branch-id="${acctBranchId}"]`).addClass("active");
    }

    function getBranchBadgeClass(branchId) {
        const palette = [
            "bg-primary-subtle text-primary border-primary-subtle",
            "bg-info-subtle text-info-emphasis border-info-subtle",
            "bg-success-subtle text-success border-success-subtle",
            "bg-warning-subtle text-warning-emphasis border-warning-subtle"
        ];
        return palette[(Number(branchId || 1) - 1) % palette.length];
    }

    // =====================================================
    // FETCH MONTHLY OVERVIEW
    // =====================================================
    function loadFinancials() {
        const month = $("#finMonthPicker").val() || getDefaultLabMonth();
        const branchId = selectedBranchId || "";
        onlineData = null;
        onlineCacheKey = "";
        ledgerData = null;
        ledgerCacheKey = "";

        $("#dailyReconBody").html('<tr><td colspan="10" class="text-center py-4 text-muted"><span class="spinner-border spinner-border-sm me-2"></span>Loading monthly financials...</td></tr>');

        axios.get("/admin/api/financials/overview", { params: { month, branch_id: branchId } })
            .then(res => {
                finData = res.data;
                renderAll();
            })
            .catch(err => {
                console.error("Error loading financials:", err);
                const msg = err.response?.data?.error || "Failed to load financials.";
                $("#dailyReconBody").html(`<tr><td colspan="10" class="text-center py-4 text-danger">${escH(msg)}</td></tr>`);
            });
    }

    function renderAll() {
        if (!finData) return;
        const branchLabel = getSelectedBranchLabel();
        $("#finSubtitle").text(`${finData.month_label} — ${branchLabel}`);
        $("#pnlPeriodSubtitle").text(`${finData.month_label} — ${branchLabel}`);
        $("#pnlTopScopeSub").text(
            selectedBranchId
                ? `Showing single-branch P&L and analytics for ${branchLabel}. Click the branch button again or "All Branches" for consolidated view.`
                : `Consolidated performance across all active branches. Record Head-Office expenses or cash-ins to update the P&L instantly.`
        );

        renderDailyTab();
        renderPnlTab();
        if (activeTab === "pnl") {
            renderCharts();
        } else if (activeTab === "accounting") {
            loadAccountingLedger();
        }
    }

    // =====================================================
    // TAB 1: DAILY BRANCH ENVELOPES & RECONCILIATION
    // =====================================================
    function getFilteredDailyRows() {
        const rows = (finData && finData.daily_rows) || [];
        if (dailyChipFilter === "pending") return rows.filter(r => !r.envelope_received);
        if (dailyChipFilter === "received") return rows.filter(r => r.envelope_received);
        if (dailyChipFilter === "adjusted") return rows.filter(r => Math.abs(r.adjustment_amount || 0) > 0.009 || (r.adjustment_note || "").length > 0);
        return rows;
    }

    function renderDailyTab() {
        const s = finData.daily_summary || {};
        const allRows = finData.daily_rows || [];

        // Top KPIs
        $("#kpiCashRev").text(fmtRs(s.cash_revenue));
        $("#kpiNonCashRevSub").text(`Online / Card: ${fmtRs(s.non_cash_revenue)} | Total: ${fmtRs(s.total_revenue)}`);

        $("#kpiCashExp").text(fmtRs(s.cash_expenses));
        $("#kpiNonCashExpSub").text(`Non-Cash: ${fmtRs(s.non_cash_expenses)} | Total: ${fmtRs(s.total_expenses)}`);

        $("#kpiActualNetCash").text(fmtRs(s.actual_net_cash));
        const adjColor = s.total_adjustments < 0 ? "text-danger fw-bold" : (s.total_adjustments > 0 ? "text-success fw-bold" : "");
        $("#kpiAdjSub").html(`System: ${fmtRs(s.system_net_cash)} &bull; Adj: <span class="${adjColor}">${fmtRs(s.total_adjustments, true)}</span>`);

        $("#kpiEnvCount").text(`${s.envelopes_received_count || 0} / ${s.envelopes_total || 0}`);
        $("#kpiEnvCashSub").html(`Received: <strong class="text-success">${fmtRs(s.envelopes_received_cash)}</strong> &bull; Pending: <strong class="text-warning">${fmtRs(s.envelopes_pending_cash)}</strong>`);

        // Online Payments Button badge
        const opCnt = s.online_payments_count || 0;
        $("#badgeOnlinePayCount").text(opCnt);
        $("#badgeOnlinePayTotal").text(fmtRs(s.non_cash_revenue));

        // Tab badge & chip counters
        const pendCnt = s.envelopes_pending_count || 0;
        $("#badgePendingEnvelopes").text(pendCnt > 0 ? `${pendCnt} pending` : "All received");
        $("#cntDailyAll").text(allRows.length);
        $("#cntDailyPending").text(pendCnt);
        $("#cntDailyReceived").text(s.envelopes_received_count || 0);
        $("#cntDailyAdjusted").text(allRows.filter(r => Math.abs(r.adjustment_amount || 0) > 0.009 || (r.adjustment_note || "").length > 0).length);

        const rows = getFilteredDailyRows();
        const $tb = $("#dailyReconBody");
        const $tf = $("#dailyReconFoot");

        if (!rows.length) {
            $tb.html('<tr><td colspan="10" class="text-center py-4 text-muted">No daily branch activity found for this filter.</td></tr>');
            $tf.addClass("d-none");
            return;
        }

        let ftCashRev = 0, ftCashExp = 0, ftSysNet = 0, ftAdj = 0, ftOnlineTr = 0, ftHeldAmt = 0, ftActualNet = 0, ftEnvRcvd = 0;

        $tb.html(rows.map((r, idx) => {
            ftCashRev += r.cash_revenue;
            ftCashExp += r.cash_expenses;
            ftSysNet += r.system_net_cash;
            ftAdj += r.adjustment_amount;
            ftOnlineTr += r.non_cash_revenue;
            ftHeldAmt += (r.held_amount || 0);
            ftActualNet += r.actual_net_cash;
            if (r.envelope_received) ftEnvRcvd += 1;

            const nonCashExpSub = r.non_cash_expenses > 0
                ? `<div class="text-muted" style="font-size:0.71rem;">Non-Cash: ${fmtRs(r.non_cash_expenses)}</div>` : "";

            // Dedicated Online Transfers column cell (clickable to inspect exact cases for that date)
            let onlineCellHtml = `<span class="text-muted small">&mdash;</span>`;
            if (r.non_cash_revenue > 0) {
                const subParts = [];
                if (r.online_revenue > 0) subParts.push(`Online: ${fmtRs(r.online_revenue)}`);
                if (r.card_revenue > 0) subParts.push(`Card: ${fmtRs(r.card_revenue)}`);
                onlineCellHtml = `
                    <div class="fw-semibold text-info online-cell-link btn-view-day-online" data-date="${r.lab_date}" data-branch="${r.branch_id}" title="Click to view online/card booking cases for ${escH(r.date_label)}">
                        ${fmtRs(r.non_cash_revenue)}
                    </div>
                    ${subParts.length > 1 ? `<div class="text-muted" style="font-size:0.68rem;">${subParts.join(" &bull; ")}</div>` : ""}
                `;
            }

            // Dedicated Held Amount column cell
            let heldCellHtml = `<span class="text-muted small">&mdash;</span>`;
            if ((r.held_amount || 0) > 0) {
                heldCellHtml = `
                    <span class="badge bg-warning-subtle text-warning-emphasis border border-warning-subtle fw-bold" title="Cash held here for transferred-out case(s) to another branch">
                        ${fmtRs(r.held_amount)}
                    </span>
                `;
            }

            let adjBadge = `<span class="text-muted small">&mdash;</span>`;
            if (r.adjustment_amount < -0.009) {
                adjBadge = `<span class="badge bg-danger-subtle text-danger border border-danger-subtle fw-bold">${fmtRs(r.adjustment_amount)} Shortage</span>`;
            } else if (r.adjustment_amount > 0.009) {
                adjBadge = `<span class="badge bg-success-subtle text-success border border-success-subtle fw-bold">${fmtRs(r.adjustment_amount, true)} Overage</span>`;
            }
            const noteLine = r.adjustment_note
                ? `<div class="text-muted text-truncate mx-auto mt-1" style="max-width:165px; font-size:0.70rem;" title="${escH(r.adjustment_note)}">${escH(r.adjustment_note)}</div>`
                : "";

            const envBtn = r.envelope_received
                ? `<button type="button" class="btn env-toggle-btn is-received btn-toggle-envelope" data-branch="${r.branch_id}" data-date="${r.lab_date}" data-received="1" title="Received by ${escH(r.envelope_received_by || 'Admin')} on ${escH(r.envelope_received_at || '')}">
                        <i class="bi bi-check-circle-fill me-1"></i>Received
                   </button>
                   ${r.envelope_received_at ? `<div class="text-muted mt-1 font-monospace" style="font-size:0.65rem;">${escH(r.envelope_received_at)}</div>` : ""}`
                : `<button type="button" class="btn env-toggle-btn is-pending btn-toggle-envelope" data-branch="${r.branch_id}" data-date="${r.lab_date}" data-received="0" title="Click to confirm physical cash envelope received">
                        <i class="bi bi-circle me-1"></i>Mark Received
                   </button>`;

            return `
                <tr>
                    <td class="tabular-nums">
                        <div class="fw-bold">${escH(r.date_label)}</div>
                        <div class="text-muted" style="font-size:0.72rem;">${escH(r.day_name)}</div>
                    </td>
                    <td>
                        <span class="badge border ${getBranchBadgeClass(r.branch_id)} px-2 py-1" style="font-size:0.76rem;">
                            ${escH(r.branch_short)}
                        </span>
                    </td>
                    <td class="text-end tabular-nums">
                        <div class="fw-semibold text-success">${fmtRs(r.cash_revenue)}</div>
                    </td>
                    <td class="text-end tabular-nums">
                        <div class="fw-semibold text-danger">${fmtRs(r.cash_expenses)}</div>
                        ${nonCashExpSub}
                    </td>
                    <td class="text-end tabular-nums fw-semibold">
                        ${fmtRs(r.system_net_cash)}
                    </td>
                    <td class="text-center">
                        <div class="d-inline-flex align-items-center gap-1">
                            ${adjBadge}
                            <button type="button" class="btn btn-sm btn-outline-secondary py-0 px-1 btn-edit-recon" data-idx="${idx}" title="Edit shortage / overage / actual envelope cash">
                                <i class="bi bi-pencil-square"></i>
                            </button>
                        </div>
                        ${noteLine}
                    </td>
                    <td class="text-end tabular-nums">${onlineCellHtml}</td>
                    <td class="text-end tabular-nums">${heldCellHtml}</td>
                    <td class="text-end tabular-nums">
                        <div class="fw-bold ${r.actual_net_cash < 0 ? 'text-danger' : 'text-primary'}">${fmtRs(r.actual_net_cash)}</div>
                    </td>
                    <td class="text-center">
                        ${envBtn}
                    </td>
                </tr>
            `;
        }).join(""));

        $("#ftCashRev").text(fmtRs(ftCashRev));
        $("#ftCashExp").text(fmtRs(ftCashExp));
        $("#ftSysNet").text(fmtRs(ftSysNet));
        $("#ftAdj").text(fmtRs(ftAdj, true)).removeClass("text-danger text-success").addClass(ftAdj < 0 ? "text-danger" : (ftAdj > 0 ? "text-success" : ""));
        $("#ftOnlineTr").text(fmtRs(ftOnlineTr));
        $("#ftHeldAmt").text(fmtRs(ftHeldAmt));
        $("#ftActualNet").text(fmtRs(ftActualNet));
        $("#ftEnvSummary").text(`${ftEnvRcvd} / ${rows.length} Rcvd`);
        $tf.removeClass("d-none");
    }

    // =====================================================
    // ONLINE & CARD PAYMENTS REGISTER MODAL
    // =====================================================
    function fetchOnlinePayments(labDateOpt = null, branchOverride = null) {
        const month = (finData && finData.month) || $("#finMonthPicker").val() || getDefaultLabMonth();
        const bid = branchOverride !== null ? String(branchOverride) : (selectedBranchId || "");
        const key = `${month}|${bid}|${labDateOpt || ""}`;

        if (onlineData && onlineCacheKey === key) {
            return Promise.resolve(onlineData);
        }

        return axios.get("/admin/api/financials/online-payments", {
            params: { month, branch_id: bid, lab_date: labDateOpt || "" }
        }).then(res => {
            onlineData = res.data;
            onlineCacheKey = key;
            return onlineData;
        });
    }

    function openOnlinePaymentsModal(labDateOpt = null, branchOverride = null) {
        onlineDateFilter = labDateOpt || null;
        onlineModeFilter = "ALL";
        $("#opSearchInput").val("");
        $(".op-mode-chip").removeClass("active btn-info text-white").addClass("btn-outline-secondary");
        $('.op-mode-chip[data-mode="ALL"]').removeClass("btn-outline-secondary").addClass("active btn-info text-white");

        if (onlineDateFilter) {
            $("#opDateFilterLabel").text(onlineDateFilter);
            $("#btnResetOnlineDateFilter").removeClass("d-none");
        } else {
            $("#btnResetOnlineDateFilter").addClass("d-none");
        }

        const scopeLbl = branchOverride
            ? ($(`.fin-branch-btn[data-branch-id="${branchOverride}"]`).first().data("branch-name") || `Branch #${branchOverride}`)
            : getSelectedBranchLabel();
        $("#onlineModalSubtitle").text(
            `${(finData && finData.month_label) || ""} — ${scopeLbl}${onlineDateFilter ? ` (Date: ${onlineDateFilter})` : ""}`
        );

        $("#onlinePaymentsBody").html('<tr><td colspan="9" class="text-center py-4 text-muted"><span class="spinner-border spinner-border-sm me-2"></span>Loading online &amp; card cases...</td></tr>');
        $("#onlinePaymentsModal").modal("show");

        fetchOnlinePayments(onlineDateFilter, branchOverride)
            .then(() => renderOnlinePaymentsModal())
            .catch(err => {
                const msg = err.response?.data?.error || "Failed to load online payments.";
                $("#onlinePaymentsBody").html(`<tr><td colspan="9" class="text-center py-4 text-danger">${escH(msg)}</td></tr>`);
            });
    }

    function getFilteredOnlineTransactions() {
        const list = (onlineData && onlineData.transactions) || [];
        const q = ($("#opSearchInput").val() || "").trim().toLowerCase();
        return list.filter(t => {
            if (onlineModeFilter !== "ALL" && (t.payment_type || "").toLowerCase() !== onlineModeFilter.toLowerCase()) {
                return false;
            }
            if (!q) return true;
            const hay = `${t.display_booking_id || ""} ${t.booking_id || ""} ${t.mr_no || ""} ${t.patient_name || ""} ${t.contact_no || ""} ${t.tests_summary || ""} ${t.branch_name || ""} ${t.booking_created_by || ""} ${t.collected_by || ""} ${t.payment_type || ""}`.toLowerCase();
            return hay.includes(q);
        });
    }

    function renderOnlinePaymentsModal() {
        const sum = (onlineData && onlineData.summary) || {};
        $("#opSumTotal").text(fmtRs(sum.total_amount));
        $("#opSumCount").text(`${sum.total_count || 0} transaction${(sum.total_count || 0) === 1 ? "" : "s"}`);
        $("#opSumOnline").text(fmtRs(sum.online_amount));
        $("#opSumOnlineCnt").text(`${sum.online_count || 0} transfer${(sum.online_count || 0) === 1 ? "" : "s"}`);
        $("#opSumCard").text(fmtRs(sum.card_amount));
        $("#opSumCardCnt").text(`${sum.card_count || 0} swipe${(sum.card_count || 0) === 1 ? "" : "s"}`);

        const bList = sum.by_branch || [];
        $("#opSumBranches").html(
            bList.length
                ? bList.map(b => `<div>${escH(b.branch_name)}: <span class="text-success">${fmtRs(b.amount)}</span> <small class="text-muted">(${b.count})</small></div>`).join("")
                : '<span class="text-muted">No non-cash collections</span>'
        );

        const items = getFilteredOnlineTransactions();
        const $tb = $("#onlinePaymentsBody");
        if (!items.length) {
            $tb.html('<tr><td colspan="9" class="text-center py-4 text-muted">No online or card payment cases found for this selection.</td></tr>');
            $("#opFooterSummary").text("Showing 0 transactions");
            return;
        }

        let filteredSum = 0;
        $tb.html(items.map((t, idx) => {
            filteredSum += Number(t.amount || 0);
            const modeCls = (t.payment_type || "").toLowerCase() === "card"
                ? "bg-purple-subtle text-primary border-primary-subtle"
                : "bg-info-subtle text-info-emphasis border-info-subtle";
            const txnBadge = t.transaction_type === "DueClearance"
                ? '<span class="badge bg-warning-subtle text-warning-emphasis border" style="font-size:0.65rem;">Due Clearance</span>'
                : (t.transaction_type === "TransferOut_Held"
                    ? '<span class="badge bg-secondary-subtle text-secondary border" style="font-size:0.65rem;">Transfer Held</span>'
                    : '<span class="badge bg-light text-dark border" style="font-size:0.65rem;">Booking</span>');
            const refTag = t.is_refunded
                ? ' <span class="badge bg-danger text-white" style="font-size:0.64rem;">REFUNDED</span>'
                : "";
            const collectorLine = (t.collected_by && t.collected_by !== t.booking_created_by)
                ? `<div class="text-muted" style="font-size:0.70rem;">Collected: ${escH(t.collected_by)}</div>`
                : "";
            const billSub = t.total_amount > 0
                ? `<div class="text-muted" style="font-size:0.68rem;">Bill: ${fmtRs(t.total_amount)}${t.due_amount > 0 ? ` &bull; Due: ${fmtRs(t.due_amount)}` : ""}</div>`
                : "";

            return `
                <tr>
                    <td class="text-muted small">${idx + 1}</td>
                    <td class="tabular-nums">
                        <div class="fw-semibold">${escH(t.date_label)}</div>
                        <div class="text-muted font-monospace" style="font-size:0.68rem;">${escH(t.payment_time)}</div>
                    </td>
                    <td>
                        <div class="fw-bold text-primary">${(t.display_booking_id || t.booking_id) ? `#${t.display_booking_id || t.booking_id}` : "—"}${refTag}</div>
                        <div class="text-muted small">${escH(t.mr_no)}</div>
                        <div class="mt-1">${txnBadge}</div>
                    </td>
                    <td>
                        <div class="fw-semibold">${escH(t.patient_name)}</div>
                        <div class="text-muted small">${escH(t.contact_no)}</div>
                    </td>
                    <td class="small" style="max-width:210px;">${escH(t.tests_summary)}</td>
                    <td>
                        <span class="badge border ${getBranchBadgeClass(t.branch_id)}" style="font-size:0.73rem;">${escH(t.branch_short)}</span>
                    </td>
                    <td class="text-center">
                        <span class="badge border ${modeCls} px-2 py-1">${escH(t.payment_type)}</span>
                    </td>
                    <td class="text-end tabular-nums">
                        <div class="fw-bold text-success">${fmtRs(t.amount)}</div>
                        ${billSub}
                    </td>
                    <td>
                        <div class="small fw-semibold"><i class="bi bi-person me-1 text-muted"></i>${escH(t.booking_created_by)}</div>
                        ${collectorLine}
                    </td>
                </tr>
            `;
        }).join(""));

        $("#opFooterSummary").html(`Showing <strong>${items.length}</strong> transaction${items.length === 1 ? "" : "s"} &bull; Total: <strong class="text-success">${fmtRs(filteredSum)}</strong>`);
    }

    // 1-Click Envelope Received Toggle
    $(document).on("click", ".btn-toggle-envelope", function () {
        const $btn = $(this);
        const branchId = $btn.data("branch");
        const labDate = $btn.data("date");
        const currentlyReceived = String($btn.data("received")) === "1";

        $btn.prop("disabled", true);
        axios.put("/admin/api/financials/reconcile", {
            branch_id: branchId,
            lab_date: labDate,
            envelope_received: !currentlyReceived
        })
            .then(() => {
                if (typeof showToastMessage === "function") {
                    showToastMessage("success", !currentlyReceived ? "Envelope marked as Received!" : "Envelope marked as Pending.");
                }
                loadFinancials();
            })
            .catch(err => {
                $btn.prop("disabled", false);
                if (typeof showToastMessage === "function") {
                    showToastMessage("error", err.response?.data?.error || "Failed to update envelope status.");
                }
            });
    });

    // Open Edit Shortage / Overage Modal
    $(document).on("click", ".btn-edit-recon", function () {
        const rows = getFilteredDailyRows();
        const r = rows[Number($(this).data("idx"))];
        if (!r) return;

        $("#recBranchId").val(r.branch_id);
        $("#recLabDate").val(r.lab_date);
        $("#recSysNetCash").val(r.system_net_cash);
        $("#recHeaderLabel").text(`${r.branch_name} — ${r.date_label}`);
        $("#recSysRev").text(fmtRs(r.cash_revenue));
        $("#recSysExp").text(fmtRs(r.cash_expenses));
        $("#recSysNetLabel").text(fmtRs(r.system_net_cash));

        $("#recActualCashInput").val(r.actual_net_cash);
        $("#recAdjInput").val(r.adjustment_amount);
        $("#recNoteInput").val(r.adjustment_note || "");
        $("#recEnvReceivedChk").prop("checked", Boolean(r.envelope_received));

        $("#reconcileModal").modal("show");
    });

    $("#recActualCashInput").on("input", function () {
        const sysNet = parseFloat($("#recSysNetCash").val()) || 0;
        const actual = parseFloat($(this).val());
        if (!isNaN(actual)) {
            $("#recAdjInput").val(Number((actual - sysNet).toFixed(2)));
        }
    });
    $("#recAdjInput").on("input", function () {
        const sysNet = parseFloat($("#recSysNetCash").val()) || 0;
        const adj = parseFloat($(this).val());
        if (!isNaN(adj)) {
            $("#recActualCashInput").val(Number((sysNet + adj).toFixed(2)));
        }
    });

    $("#btnSaveReconcile").on("click", function () {
        const $btn = $(this);
        const adj = parseFloat($("#recAdjInput").val());
        const actual = parseFloat($("#recActualCashInput").val());
        if (isNaN(adj)) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Please enter a valid amount.");
            return;
        }
        $btn.prop("disabled", true);
        axios.put("/admin/api/financials/reconcile", {
            branch_id: $("#recBranchId").val(),
            lab_date: $("#recLabDate").val(),
            adjustment_amount: adj,
            actual_envelope_cash: isNaN(actual) ? null : actual,
            adjustment_note: $("#recNoteInput").val().trim(),
            envelope_received: $("#recEnvReceivedChk").is(":checked")
        })
            .then(res => {
                $("#reconcileModal").modal("hide");
                if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Saved!");
                loadFinancials();
            })
            .catch(err => {
                if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to save reconciliation.");
            })
            .finally(() => $btn.prop("disabled", false));
    });

    // =====================================================
    // 1ST-VERSION CLEAN P&L LINE BUILDER (For Excel & PDF)
    // =====================================================
    function buildCleanPnlLines() {
        const p = (finData && finData.pnl) || {};
        const rows = [];

        rows.push({ kind: "section", label: "REVENUE & CASH INFLOWS", color: "success" });
        rows.push({ kind: "item", label: "Branch Cash Collections (Cash drawer receipts)", amount: p.branch_cash_revenue || 0 });
        rows.push({ kind: "item", label: "Branch Non-Cash Collections (Card / Online)", amount: p.branch_non_cash_revenue || 0 });
        rows.push({ kind: "item", label: "Envelope Reconciliations (Net Overages / Shortages)", amount: p.envelope_adjustments_net || 0, signed: true });
        rows.push({ kind: "item", label: `Admin / Head-Office Cash-Ins (${p.admin_cash_in_count || 0} entries)`, amount: p.admin_cash_in_total || 0 });
        rows.push({ kind: "subtotal_major", label: "Total Gross Inflows", amount: p.gross_inflows || 0, color: "success" });

        rows.push({ kind: "section", label: "EXPENDITURE & OPERATING OUTFLOWS", color: "danger" });
        rows.push({ kind: "item", label: "Branch Operating Expenses (Cash + Non-Cash)", amount: p.branch_total_expenses || 0, isExpense: true });
        (p.branch_expenses_by_head || []).forEach(h => {
            rows.push({ kind: "sub", label: h.name, amount: h.amount });
        });
        rows.push({ kind: "item", label: `Admin / Head-Office Expenses (${p.admin_expenses_count || 0} entries)`, amount: p.admin_expenses_total || 0, isExpense: true });
        (p.admin_expenses_by_category || []).forEach(c => {
            rows.push({ kind: "sub", label: c.category, amount: c.amount });
        });
        rows.push({ kind: "subtotal_major", label: "Total Monthly Expenditure", amount: p.total_expenditure || 0, color: "danger" });

        const netP = Number(p.net_profit || 0);
        rows.push({
            kind: "net",
            label: netP >= 0 ? `NET PROFIT FOR MONTH  [Margin: ${p.profit_margin_pct || 0}%]` : `NET LOSS FOR MONTH  [Margin: ${p.profit_margin_pct || 0}%]`,
            amount: netP
        });

        return rows;
    }

    // =====================================================
    // TAB 2: MONTHLY P&L (1ST VERSION), OWNER KPIS, BRANCH SUMMARY, HQ LEDGER
    // =====================================================
    function renderPnlTab() {
        const p = finData.pnl || {};
        const a = finData.analytics || {};
        const k = a.owner_kpis || {};

        $("#pnlTopMonthLabel").text(finData.month_label || "");
        $("#badgePnlMargin").text(`${p.profit_margin_pct || 0}% margin`);
        $("#pnlMarginPill").text(`Profit Margin: ${p.profit_margin_pct || 0}%`);

        // Owner KPI Strip
        const netP = Number(p.net_profit || 0);
        $("#ownerKpiNetProfit")
            .text(fmtRs(netP))
            .removeClass("text-success text-danger")
            .addClass(netP < 0 ? "text-danger" : "text-success");
        $("#ownerKpiMarginSub").text(`Profit Margin: ${p.profit_margin_pct || 0}% | Avg/Day: ${fmtRs(k.avg_daily_profit)}`);

        $("#ownerKpiNetRev").text(fmtRs(p.gross_inflows));
        $("#ownerKpiAvgDaySub").text(`Avg/Day: ${fmtRs(k.avg_daily_revenue)} (${k.active_days || 0} active days)`);

        $("#ownerKpiOpExp").text(fmtRs(p.total_expenditure));
        $("#ownerKpiExpRatioSub").text(`Expense Ratio: ${k.expense_ratio_pct || 0}% of inflows`);

        $("#ownerKpiAvgTicket").text(fmtRs(k.avg_ticket_size));
        $("#ownerKpiDiscountSub").text(`${p.bookings_count || 0} bookings • Disc: ${k.discount_rate_pct || 0}%`);

        $("#ownerKpiCollEff").text(`${k.collection_efficiency_pct || 0}%`);
        $("#ownerKpiOnlineShareSub").text(`Online/Card: ${k.online_share_pct || 0}% • Dues: ${fmtRs(p.open_dues_memo)}`);

        if (k.best_day) {
            $("#chartBestDayBadge").text(`Peak Day: ${k.best_day.label} (${fmtRs(k.best_day.revenue)})`);
        } else {
            $("#chartBestDayBadge").text("Peak Day: —");
        }

        // 1st-Version Clean P&L Statement
        $("#pnlBranchCashRev").text(fmtRs(p.branch_cash_revenue));
        $("#pnlBranchNonCashRev").text(fmtRs(p.branch_non_cash_revenue));
        $("#pnlEnvAdj")
            .text(fmtRs(p.envelope_adjustments_net, true))
            .removeClass("text-danger text-success")
            .addClass(p.envelope_adjustments_net < 0 ? "text-danger" : (p.envelope_adjustments_net > 0 ? "text-success" : ""));
        $("#pnlAdminCashInCnt").text(`(${p.admin_cash_in_count || 0} entries)`);
        $("#pnlAdminCashIn").text(fmtRs(p.admin_cash_in_total));
        $("#pnlGrossInflows").text(fmtRs(p.gross_inflows));

        $("#pnlBranchExp").text(fmtRs(p.branch_total_expenses));
        const brHeads = p.branch_expenses_by_head || [];
        $("#pnlBranchExpBreakdown").html(brHeads.map(h => `
            <div class="pnl-row pnl-sub">
                <span>&bull; ${escH(h.name)}</span>
                <span class="tabular-nums">${fmtRs(h.amount)}</span>
            </div>
        `).join(""));

        $("#pnlAdminExpCnt").text(`(${p.admin_expenses_count || 0} entries)`);
        $("#pnlAdminExp").text(fmtRs(p.admin_expenses_total));
        const admCats = p.admin_expenses_by_category || [];
        $("#pnlAdminExpBreakdown").html(admCats.map(c => `
            <div class="pnl-row pnl-sub">
                <span>&bull; ${escH(c.category)}</span>
                <span class="tabular-nums">${fmtRs(c.amount)}</span>
            </div>
        `).join(""));

        $("#pnlTotalExp").text(fmtRs(p.total_expenditure));
        $("#pnlNetProfit").text(fmtRs(p.net_profit));

        const $bl = $("#pnlBottomLine");
        if (netP >= 0) {
            $bl.removeClass("is-loss").addClass("is-profit");
            $("#pnlBottomLabel").text("NET PROFIT FOR MONTH");
        } else {
            $bl.removeClass("is-profit").addClass("is-loss");
            $("#pnlBottomLabel").text("NET LOSS FOR MONTH");
        }

        // Branch-wise performance table
        const bps = a.branch_breakdown || [];
        if (!bps.length) {
            $("#branchPerfBody").html('<tr><td colspan="5" class="text-center py-4 text-muted small">No branch activity recorded for this month.</td></tr>');
        } else {
            $("#branchPerfBody").html(bps.map(b => `
                <tr>
                    <td>
                        <span class="badge border ${getBranchBadgeClass(b.branch_id)}" style="font-size:0.74rem;">${escH(b.branch_name)}</span>
                        <div class="text-muted" style="font-size:0.68rem;">Margin: ${b.margin_pct || 0}%${Math.abs(b.adjustments) > 0.009 ? ` &bull; Adj: ${fmtRs(b.adjustments, true)}` : ""}</div>
                    </td>
                    <td class="text-end tabular-nums fw-semibold text-success">${fmtRs(b.total_revenue)}</td>
                    <td class="text-end tabular-nums text-danger">${fmtRs(b.total_expenses)}</td>
                    <td class="text-end tabular-nums fw-bold ${b.net_profit < 0 ? 'text-danger' : 'text-primary'}">${fmtRs(b.net_profit)}</td>
                    <td class="text-center small">
                        <span class="badge ${b.envelopes_received === b.envelopes_total ? 'bg-success-subtle text-success' : 'bg-warning-subtle text-warning-emphasis'} border">
                            ${b.envelopes_received}/${b.envelopes_total}
                        </span>
                    </td>
                </tr>
            `).join(""));
        }

        renderAdminEntriesTable();
    }

    function renderAdminEntriesTable() {
        const all = (finData && finData.admin_entries) || [];
        const items = hqTypeFilter === "ALL" ? all : all.filter(x => x.entry_type === hqTypeFilter);
        const $tb = $("#adminEntriesBody");

        if (!items.length) {
            $tb.html('<tr><td colspan="9" class="text-center py-4 text-muted small">No Admin expenses or cash-ins found for this filter.</td></tr>');
            return;
        }

        $tb.html(items.map(it => {
            const isIn = it.entry_type === "CASH_IN";
            const typeBadge = isIn
                ? '<span class="badge bg-success-subtle text-success border border-success-subtle">Cash-In</span>'
                : '<span class="badge bg-danger-subtle text-danger border border-danger-subtle">Expense</span>';
            const amtHtml = isIn
                ? `<span class="fw-bold text-success">+${fmtRs(it.amount)}</span>`
                : `<span class="fw-bold text-danger">-${fmtRs(it.amount)}</span>`;

            return `
                <tr>
                    <td class="tabular-nums fw-semibold">${escH(it.date_label)}</td>
                    <td>${typeBadge}</td>
                    <td class="fw-semibold">${escH(it.category)}</td>
                    <td><span class="badge bg-light text-dark border" style="font-size:0.72rem;">${escH(it.branch_name)}</span></td>
                    <td><span class="text-muted small">${escH(it.payment_method)}</span></td>
                    <td class="small text-muted" style="max-width:220px;">${escH(it.description || "-")}</td>
                    <td class="text-end tabular-nums">${amtHtml}</td>
                    <td>
                        <div class="small fw-semibold">${escH(it.created_by)}</div>
                        <div class="text-muted font-monospace" style="font-size:0.68rem;">${escH(it.created_at)}</div>
                    </td>
                    <td class="text-center text-nowrap">
                        <button type="button" class="btn btn-sm btn-outline-primary py-0 px-1 btn-edit-ae" data-id="${it.id}" title="Edit"><i class="bi bi-pencil"></i></button>
                        <button type="button" class="btn btn-sm btn-outline-danger py-0 px-1 ms-1 btn-del-ae" data-id="${it.id}" title="Delete"><i class="bi bi-trash"></i></button>
                    </td>
                </tr>
            `;
        }).join(""));
    }

    // =====================================================
    // 5 BUSINESS-OWNER CHART.JS CONFIG BUILDERS
    // (Shared between live UI & high-res light-theme PDF capture)
    // =====================================================
    function buildChartConfigs(forPrint = false) {
        const isDark = !forPrint && document.documentElement.getAttribute("data-bs-theme") === "dark";
        const gridColor = isDark ? "rgba(255,255,255,0.08)" : "rgba(15,23,42,0.08)";
        const tickColor = isDark ? "#9ca3af" : "#334155";
        const borderCard = isDark ? "#141414" : "#ffffff";

        const a = (finData && finData.analytics) || {};
        const trend = a.daily_trend || [];
        const bps = a.branch_breakdown || [];
        const weekly = a.weekly_breakdown || [];
        const expCats = a.top_expense_categories || [];
        const payMixRaw = (a.payment_mode_mix || []).filter(x => Number(x.amount || 0) > 0);

        const baseOptions = forPrint
            ? { responsive: false, animation: false, maintainAspectRatio: false }
            : { responsive: true, maintainAspectRatio: false };

        // 1. Daily Revenue vs Expenses + Net Profit Line
        const dailyTrendCfg = {
            type: "bar",
            data: {
                labels: trend.length ? trend.map(t => t.label) : ["No Data"],
                datasets: [
                    {
                        type: "bar",
                        label: "Revenue",
                        data: trend.length ? trend.map(t => t.revenue) : [0],
                        backgroundColor: "rgba(16, 185, 129, 0.80)",
                        borderRadius: 4,
                        order: 2
                    },
                    {
                        type: "bar",
                        label: "Expenses",
                        data: trend.length ? trend.map(t => t.expenses) : [0],
                        backgroundColor: "rgba(239, 68, 68, 0.78)",
                        borderRadius: 4,
                        order: 3
                    },
                    {
                        type: "line",
                        label: "Net Profit",
                        data: trend.length ? trend.map(t => t.net) : [0],
                        borderColor: "#1d4ed8",
                        backgroundColor: "#1d4ed8",
                        borderWidth: 2.2,
                        pointRadius: 3,
                        tension: 0.25,
                        fill: false,
                        order: 1
                    }
                ]
            },
            options: {
                ...baseOptions,
                plugins: {
                    legend: { labels: { color: tickColor, font: { size: forPrint ? 12 : 11 }, boxWidth: 12 } }
                },
                scales: {
                    x: { ticks: { color: tickColor, font: { size: forPrint ? 11 : 10 } }, grid: { display: false } },
                    y: { ticks: { color: tickColor, font: { size: forPrint ? 11 : 10 } }, grid: { color: gridColor }, beginAtZero: true }
                }
            }
        };

        // 2. Cumulative Month-to-Date Profit Trajectory
        const cumulativeCfg = {
            type: "line",
            data: {
                labels: trend.length ? trend.map(t => t.label) : ["No Data"],
                datasets: [{
                    label: "Cumulative Net Profit (Rs.)",
                    data: trend.length ? trend.map(t => t.cumulative_net) : [0],
                    borderColor: "#059669",
                    backgroundColor: "rgba(16, 185, 129, 0.16)",
                    borderWidth: 2.6,
                    pointRadius: 3.5,
                    pointBackgroundColor: "#059669",
                    fill: true,
                    tension: 0.3
                }]
            },
            options: {
                ...baseOptions,
                plugins: {
                    legend: { labels: { color: tickColor, font: { size: forPrint ? 12 : 11 }, boxWidth: 12 } }
                },
                scales: {
                    x: { ticks: { color: tickColor, font: { size: forPrint ? 11 : 10 } }, grid: { display: false } },
                    y: { ticks: { color: tickColor, font: { size: forPrint ? 11 : 10 } }, grid: { color: gridColor } }
                }
            }
        };

        // 3. Branch Comparison (when consolidated & >1 branch) OR Weekly Performance (when 1 branch)
        const useBranchMode = !selectedBranchId && bps.length > 1;
        const bwSource = useBranchMode ? bps : weekly;
        const bwTitle = useBranchMode ? "Branch Performance Comparison" : "Weekly Performance Breakdown";
        const branchOrWeeklyCfg = {
            type: "bar",
            data: {
                labels: bwSource.length ? bwSource.map(x => useBranchMode ? x.branch_name : x.label) : ["No Data"],
                datasets: [
                    {
                        label: "Revenue",
                        data: bwSource.length ? bwSource.map(x => useBranchMode ? x.total_revenue : x.revenue) : [0],
                        backgroundColor: "rgba(14, 165, 233, 0.82)",
                        borderRadius: 4
                    },
                    {
                        label: "Expenses",
                        data: bwSource.length ? bwSource.map(x => useBranchMode ? x.total_expenses : x.expenses) : [0],
                        backgroundColor: "rgba(239, 68, 68, 0.78)",
                        borderRadius: 4
                    },
                    {
                        label: "Net Profit",
                        data: bwSource.length ? bwSource.map(x => useBranchMode ? x.net_profit : x.net) : [0],
                        backgroundColor: "rgba(16, 185, 129, 0.85)",
                        borderRadius: 4
                    }
                ]
            },
            options: {
                ...baseOptions,
                plugins: {
                    legend: { labels: { color: tickColor, font: { size: forPrint ? 12 : 11 }, boxWidth: 12 } }
                },
                scales: {
                    x: { ticks: { color: tickColor, font: { size: forPrint ? 11 : 10 } }, grid: { display: false } },
                    y: { ticks: { color: tickColor, font: { size: forPrint ? 11 : 10 } }, grid: { color: gridColor }, beginAtZero: true }
                }
            }
        };

        // 4. Expense Breakdown Doughnut
        const expColors = ["#ef4444", "#f59e0b", "#6366f1", "#0ea5e9", "#ec4899", "#14b8a6", "#8b5cf6", "#64748b"];
        const expenseMixCfg = {
            type: "doughnut",
            data: {
                labels: expCats.length ? expCats.map(e => `${e.label} (${e.pct}%)`) : ["No Expenses"],
                datasets: [{
                    data: expCats.length ? expCats.map(e => e.amount) : [1],
                    backgroundColor: expCats.length ? expColors.slice(0, expCats.length) : ["#cbd5e1"],
                    borderWidth: 1.5,
                    borderColor: borderCard
                }]
            },
            options: {
                ...baseOptions,
                cutout: "58%",
                plugins: {
                    legend: {
                        position: "bottom",
                        labels: { color: tickColor, boxWidth: 10, font: { size: forPrint ? 10.5 : 10 } }
                    }
                }
            }
        };

        // 5. Payment Mode Mix Doughnut (Cash vs Online vs Card)
        const totalPay = payMixRaw.reduce((acc, x) => acc + Number(x.amount || 0), 0) || 0;
        const payColors = ["#10b981", "#0284c7", "#7c3aed", "#f59e0b"];
        const collectionMixCfg = {
            type: "doughnut",
            data: {
                labels: payMixRaw.length
                    ? payMixRaw.map(x => `${x.label} (${totalPay > 0 ? ((x.amount / totalPay) * 100).toFixed(1) : 0}%)`)
                    : ["No Collections"],
                datasets: [{
                    data: payMixRaw.length ? payMixRaw.map(x => x.amount) : [1],
                    backgroundColor: payMixRaw.length ? payColors.slice(0, payMixRaw.length) : ["#cbd5e1"],
                    borderWidth: 1.5,
                    borderColor: borderCard
                }]
            },
            options: {
                ...baseOptions,
                cutout: "58%",
                plugins: {
                    legend: {
                        position: "bottom",
                        labels: { color: tickColor, boxWidth: 10, font: { size: forPrint ? 10.5 : 10 } }
                    }
                }
            }
        };

        return { dailyTrendCfg, cumulativeCfg, branchOrWeeklyCfg, bwTitle, expenseMixCfg, collectionMixCfg };
    }

    function renderCharts() {
        if (typeof Chart === "undefined" || !finData || !finData.analytics) return;
        const cfgs = buildChartConfigs(false);

        $("#chartBranchWeeklyTitle").html(`<i class="bi bi-buildings me-1 text-info"></i>${escH(cfgs.bwTitle)}`);

        const mount = (key, canvasId, cfg) => {
            const el = document.getElementById(canvasId);
            if (!el) return;
            if (charts[key]) charts[key].destroy();
            charts[key] = new Chart(el, cfg);
        };

        mount("dailyTrend", "chartDailyTrend", cfgs.dailyTrendCfg);
        mount("cumulative", "chartCumulativeProfit", cfgs.cumulativeCfg);
        mount("branchOrWeekly", "chartBranchOrWeekly", cfgs.branchOrWeeklyCfg);
        mount("expenseMix", "chartExpenseMix", cfgs.expenseMixCfg);
        mount("collectionMix", "chartCollectionMix", cfgs.collectionMixCfg);
    }

    // Offscreen white-background high-DPI chart renderer for crisp PDF embedding
    function renderOffscreenChartPng(cfg, width = 760, height = 370) {
        if (typeof Chart === "undefined") return null;
        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const whiteBgPlugin = {
            id: "pdfWhiteBg",
            beforeDraw: (chart) => {
                const ctx = chart.ctx;
                ctx.save();
                ctx.fillStyle = "#ffffff";
                ctx.fillRect(0, 0, chart.width, chart.height);
                ctx.restore();
            }
        };
        const printCfg = {
            ...cfg,
            plugins: [...(cfg.plugins || []), whiteBgPlugin]
        };
        const tempChart = new Chart(canvas.getContext("2d"), printCfg);
        const dataUrl = canvas.toDataURL("image/png", 1.0);
        tempChart.destroy();
        return dataUrl;
    }

    // =====================================================
    // ADMIN HQ ENTRY CRUD HANDLERS
    // =====================================================
    $("#btnOpenAddAdminEntry").on("click", function () {
        $("#aeId").val("");
        $("#adminEntryModalTitle").html('<i class="bi bi-plus-circle me-1"></i>Record Admin Expense / Cash-In');
        $("#aeTypeExpense").prop("checked", true);
        const selMonth = $("#finMonthPicker").val() || getDefaultLabMonth();
        const todayStr = getTodayDateStr();
        $("#aeDate").val(todayStr.startsWith(selMonth) ? todayStr : `${selMonth}-01`);
        $("#aeAmount").val("");
        $("#aeCategory").val("");
        $("#aeMethod").val("Cash");
        $("#aeBranch").val(selectedBranchId || "");
        $("#aeDescription").val("");
        $("#adminEntryModal").modal("show");
    });

    $(document).on("click", ".btn-edit-ae", function () {
        const id = Number($(this).data("id"));
        const it = ((finData && finData.admin_entries) || []).find(x => x.id === id);
        if (!it) return;

        $("#aeId").val(it.id);
        $("#adminEntryModalTitle").html('<i class="bi bi-pencil-square me-1"></i>Edit Admin Entry');
        if (it.entry_type === "CASH_IN") $("#aeTypeCashIn").prop("checked", true);
        else $("#aeTypeExpense").prop("checked", true);
        $("#aeDate").val(it.entry_date);
        $("#aeAmount").val(it.amount);
        $("#aeCategory").val(it.category);
        $("#aeMethod").val(it.payment_method || "Cash");
        $("#aeBranch").val(it.branch_id || "");
        $("#aeDescription").val(it.description || "");
        $("#adminEntryModal").modal("show");
    });

    $("#btnSaveAdminEntry").on("click", function () {
        const id = $("#aeId").val();
        const payload = {
            entry_date: $("#aeDate").val(),
            entry_type: $("input[name='aeType']:checked").val(),
            category: $("#aeCategory").val().trim(),
            branch_id: $("#aeBranch").val() || null,
            payment_method: $("#aeMethod").val(),
            amount: parseFloat($("#aeAmount").val()),
            description: $("#aeDescription").val().trim()
        };

        if (!payload.entry_date || !payload.category || isNaN(payload.amount) || payload.amount <= 0) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Date, Category, and a valid Amount > 0 are required.");
            return;
        }

        const $btn = $(this);
        $btn.prop("disabled", true);
        const req = id
            ? axios.put(`/admin/api/financials/entries/${id}`, payload)
            : axios.post("/admin/api/financials/entries", payload);

        req.then(res => {
            $("#adminEntryModal").modal("hide");
            if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Saved!");
            loadFinancials();
        })
        .catch(err => {
            if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to save entry.");
        })
        .finally(() => $btn.prop("disabled", false));
    });

    $(document).on("click", ".btn-del-ae", function () {
        const id = Number($(this).data("id"));
        Swal.fire({
            title: "Delete Financial Entry?",
            text: "This entry will be removed from the Monthly P&L.",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#dc3545",
            confirmButtonText: "Yes, delete"
        }).then(r => {
            if (!r.isConfirmed) return;
            axios.delete(`/admin/api/financials/entries/${id}`)
                .then(res => {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Deleted.");
                    loadFinancials();
                })
                .catch(err => {
                    if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to delete entry.");
                });
        });
    });

    // =====================================================
    // EXCEL EXPORTS (4 Sheets: Envelopes, P&L, Online Payments, HQ Ledger)
    // =====================================================
    function exportOnlinePaymentsExcelOnly() {
        if (typeof XLSX === "undefined") return;
        const items = getFilteredOnlineTransactions();
        const wb = XLSX.utils.book_new();
        const headers = [
            "S.No", "Lab Date", "Payment Time", "Booking ID", "MR No", "Patient Name",
            "Contact No", "Tests Booked", "Branch", "Payment Mode", "Txn Type",
            "Amount Paid (Rs.)", "Total Bill (Rs.)", "Discount (Rs.)", "Due (Rs.)",
            "Created By", "Collected By", "Status"
        ];
        const rows = items.map((t, i) => [
            i + 1, t.date_label, t.payment_time, (t.display_booking_id || t.booking_id) || "-", t.mr_no, t.patient_name,
            t.contact_no, t.tests_summary, t.branch_name, t.payment_type, t.transaction_type_label,
            t.amount, t.total_amount, t.discount_amount, t.due_amount,
            t.booking_created_by, t.collected_by, t.is_refunded ? "Refunded" : "Active"
        ]);
        const ws = XLSX.utils.aoa_to_sheet([headers, ...rows]);
        ws["!cols"] = [
            { wch: 6 }, { wch: 13 }, { wch: 22 }, { wch: 11 }, { wch: 15 }, { wch: 22 },
            { wch: 15 }, { wch: 30 }, { wch: 22 }, { wch: 12 }, { wch: 16 },
            { wch: 15 }, { wch: 13 }, { wch: 12 }, { wch: 11 }, { wch: 18 }, { wch: 18 }, { wch: 11 }
        ];
        XLSX.utils.book_append_sheet(wb, ws, "Online Payments");
        XLSX.writeFile(wb, `TMC_Online_Payments_${(finData && finData.month) || "month"}.xlsx`);
    }

    $("#btnExportOnlineExcel").on("click", exportOnlinePaymentsExcelOnly);

    $("#btnExportFinExcel").on("click", function () {
        if (!finData || typeof XLSX === "undefined") {
            if (typeof showToastMessage === "function") showToastMessage("error", "Export data or Excel library not ready.");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        fetchOnlinePayments(null, null)
            .catch(() => ({ transactions: [] }))
            .then(opRes => {
                const wb = XLSX.utils.book_new();
                const branchLabel = getSelectedBranchLabel();

                // Sheet 1: Daily Branch Envelopes
                const dailyHeaders = [
                    "S.No", "Date", "Day", "Branch", "Cash Revenue (Rs.)",
                    "Cash Expenses (Rs.)", "Non-Cash Expenses (Rs.)", "Expected Envelope (Rs.)",
                    "Shortage/Overage (Rs.)", "Online Transfers (Rs.)", "Held Amount (Rs.)",
                    "Actual Net Cash (Rs.)", "Adjustment Note",
                    "Envelope Received", "Received At", "Received By"
                ];
                const dailyRows = (finData.daily_rows || []).map((r, i) => [
                    i + 1, r.date_label, r.day_name, r.branch_name, r.cash_revenue,
                    r.cash_expenses, r.non_cash_expenses, r.system_net_cash,
                    r.adjustment_amount, r.non_cash_revenue, r.held_amount || 0,
                    r.actual_net_cash, r.adjustment_note || "-",
                    r.envelope_received ? "Yes" : "Pending", r.envelope_received_at || "-", r.envelope_received_by || "-"
                ]);
                const ws1 = XLSX.utils.aoa_to_sheet([dailyHeaders, ...dailyRows]);
                ws1["!cols"] = [
                    { wch: 6 }, { wch: 13 }, { wch: 6 }, { wch: 24 }, { wch: 18 },
                    { wch: 18 }, { wch: 20 }, { wch: 20 }, { wch: 20 }, { wch: 20 }, { wch: 16 },
                    { wch: 18 }, { wch: 28 }, { wch: 16 }, { wch: 24 }, { wch: 18 }
                ];
                XLSX.utils.book_append_sheet(wb, ws1, "Daily Envelopes");

                // Sheet 2: Monthly P&L Statement (1st Version)
                const pnlLines = buildCleanPnlLines();
                const pnlAoA = [
                    ["TMC Diagnostic Center - Monthly Profit & Loss Statement", finData.month_label],
                    ["Scope", branchLabel],
                    ["Generated On", getGeneratedStamp()],
                    [],
                    ["Line Item", "Amount (Rs.)"],
                    ...pnlLines.map(r => r.kind === "section"
                        ? [r.label, ""]
                        : [r.kind === "sub" ? `    - ${r.label}` : r.label, r.amount]
                    )
                ];
                const ws2 = XLSX.utils.aoa_to_sheet(pnlAoA);
                ws2["!cols"] = [{ wch: 52 }, { wch: 18 }];
                XLSX.utils.book_append_sheet(wb, ws2, "Monthly P&L");

                // Sheet 3: Online & Card Payments
                const opList = (opRes && opRes.transactions) || [];
                const opHeaders = [
                    "S.No", "Lab Date", "Payment Time", "Booking ID", "MR No", "Patient Name",
                    "Contact", "Tests", "Branch", "Mode", "Txn Type", "Paid (Rs.)", "Created By", "Collected By"
                ];
                const opRows = opList.map((t, i) => [
                    i + 1, t.date_label, t.payment_time, (t.display_booking_id || t.booking_id) || "-", t.mr_no, t.patient_name,
                    t.contact_no, t.tests_summary, t.branch_name, t.payment_type, t.transaction_type_label,
                    t.amount, t.booking_created_by, t.collected_by
                ]);
                const ws3 = XLSX.utils.aoa_to_sheet([opHeaders, ...opRows]);
                ws3["!cols"] = [
                    { wch: 6 }, { wch: 13 }, { wch: 22 }, { wch: 11 }, { wch: 15 }, { wch: 22 },
                    { wch: 14 }, { wch: 28 }, { wch: 22 }, { wch: 11 }, { wch: 15 }, { wch: 14 }, { wch: 18 }, { wch: 18 }
                ];
                XLSX.utils.book_append_sheet(wb, ws3, "Online Payments");

                // Sheet 4: Admin HQ Ledger
                const hqHeaders = ["S.No", "Date", "Type", "Category", "Branch / Scope", "Method", "Amount (Rs.)", "Description", "Recorded By", "Recorded At"];
                const hqRows = (finData.admin_entries || []).map((it, i) => [
                    i + 1, it.date_label, it.entry_type, it.category, it.branch_name,
                    it.payment_method, it.amount, it.description || "-", it.created_by, it.created_at
                ]);
                const ws4 = XLSX.utils.aoa_to_sheet([hqHeaders, ...hqRows]);
                ws4["!cols"] = [
                    { wch: 6 }, { wch: 13 }, { wch: 11 }, { wch: 24 }, { wch: 20 },
                    { wch: 14 }, { wch: 15 }, { wch: 32 }, { wch: 18 }, { wch: 24 }
                ];
                XLSX.utils.book_append_sheet(wb, ws4, "Admin HQ Ledger");

                const scopeTag = selectedBranchId ? `_Branch${selectedBranchId}` : "_Consolidated";
                XLSX.writeFile(wb, `TMC_Financials_${finData.month}${scopeTag}.xlsx`);
            })
            .finally(() => $btn.prop("disabled", false));
    });

    // =====================================================
    // COMPREHENSIVE EXECUTIVE PDF REPORT (Landscape A4)
    // Includes: Executive KPIs + Auditor P&L + Branch Summary +
    //           5 Embedded High-Res Charts + Daily Envelopes +
    //           Online Payments Register + Admin HQ Ledger
    // =====================================================
    $("#btnExportFinPDF").on("click", function () {
        if (!finData || !window.jspdf || !window.jspdf.jsPDF) {
            if (typeof showToastMessage === "function") showToastMessage("error", "PDF library not ready.");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        const origHtml = $btn.html();
        $btn.html('<span class="spinner-border spinner-border-sm me-1"></span>Building PDF...');

        fetchOnlinePayments(null, null)
            .catch(() => ({ transactions: [], summary: {} }))
            .then(opRes => {
                const { jsPDF } = window.jspdf;
                const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
                const pw = doc.internal.pageSize.getWidth();   // 297mm
                const ph = doc.internal.pageSize.getHeight();  // 210mm
                const marginX = 10;
                const usableW = pw - marginX * 2;            // 277mm
                const branchLabel = getSelectedBranchLabel();
                const stamp = getGeneratedStamp();
                const p = finData.pnl || {};
                const s = finData.daily_summary || {};
                const a = finData.analytics || {};
                const k = a.owner_kpis || {};

                function drawHeaderBanner(subtitleText) {
                    doc.setFillColor(2, 26, 113);
                    doc.rect(0, 0, pw, 20, "F");
                    doc.setTextColor(255, 255, 255);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(13);
                    doc.text(`TMC Diagnostic Center — Executive Financial Report (${finData.month_label})`, marginX, 9);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(8.2);
                    doc.text(`Scope: ${branchLabel}   |   ${subtitleText}`, marginX, 15.5);
                    doc.text(`Generated: ${stamp}`, pw - marginX, 15.5, { align: "right" });
                }

                // -----------------------------------------------------
                // PAGE 1: EXECUTIVE KPIs + AUDITOR P&L + BRANCH SUMMARY
                // -----------------------------------------------------
                drawHeaderBanner("Section 1: Monthly Profit & Loss Statement & Branch Summary");

                // 5 Executive KPI Cards
                const kpiBoxes = [
                    { title: "TOTAL GROSS INFLOWS", val: fmtRs(p.gross_inflows), sub: `Avg/Day: ${fmtRs(k.avg_daily_revenue)}`, accent: [5, 150, 105] },
                    { title: "TOTAL EXPENDITURE", val: fmtRs(p.total_expenditure), sub: `Expense Ratio: ${k.expense_ratio_pct || 0}%`, accent: [220, 38, 38] },
                    { title: "NET PROFIT / (LOSS)", val: fmtRs(p.net_profit), sub: `Profit Margin: ${p.profit_margin_pct || 0}%`, accent: [2, 26, 113] },
                    { title: "ONLINE & CARD", val: fmtRs(s.non_cash_revenue), sub: `${s.online_payments_count || 0} txns (${k.online_share_pct || 0}% share)`, accent: [2, 132, 199] },
                    { title: "CASH ENVELOPES", val: `${s.envelopes_received_count || 0} / ${s.envelopes_total || 0} Rcvd`, sub: `Pending: ${fmtRs(s.envelopes_pending_cash)}`, accent: [217, 119, 6] }
                ];
                const gap = 3;
                const boxW = (usableW - gap * 4) / 5;
                kpiBoxes.forEach((b, idx) => {
                    const bx = marginX + idx * (boxW + gap);
                    const by = 24;
                    doc.setFillColor(248, 250, 252);
                    doc.setDrawColor(226, 232, 240);
                    doc.roundedRect(bx, by, boxW, 18, 2, 2, "FD");
                    doc.setFillColor(...b.accent);
                    doc.rect(bx, by, 1.8, 18, "F");
                    doc.setTextColor(100, 116, 139);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(6.8);
                    doc.text(b.title, bx + 4, by + 5);
                    doc.setTextColor(15, 23, 42);
                    doc.setFontSize(10.5);
                    doc.text(b.val, bx + 4, by + 11.2);
                    doc.setTextColor(100, 116, 139);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(6.8);
                    doc.text(b.sub, bx + 4, by + 15.8);
                });

                // Left Column: Monthly P&L Statement (166mm)
                const pnlLines = buildCleanPnlLines();
                const pnlBody = pnlLines.map(r => {
                    if (r.kind === "section") return [{ content: r.label, colSpan: 2, styles: { fillColor: [241, 245, 249], fontStyle: "bold", textColor: r.color === "success" ? [4, 120, 87] : [185, 28, 28], fontSize: 7.5 } }];
                    const lbl = r.kind === "sub" ? `    - ${r.label}` : r.label;
                    const amtStr = r.signed ? fmtRs(r.amount, true) : fmtRs(r.amount);
                    return [lbl, amtStr];
                });

                doc.autoTable({
                    startY: 46,
                    margin: { left: marginX, right: pw - marginX - 166, bottom: 14 },
                    tableWidth: 166,
                    head: [["Monthly Profit & Loss Statement", "Amount"]],
                    body: pnlBody,
                    theme: "grid",
                    headStyles: { fillColor: [2, 26, 113], textColor: [255, 255, 255], fontSize: 8 },
                    styles: { font: "helvetica", fontSize: 7.8, cellPadding: 2.0, valign: "middle" },
                    columnStyles: {
                        0: { cellWidth: 126 },
                        1: { cellWidth: 40, halign: "right" }
                    },
                    didParseCell: function (data) {
                        if (data.section === "body") {
                            const src = pnlLines[data.row.index];
                            if (!src) return;
                            if (src.kind === "subtotal" || src.kind === "subtotal_major") {
                                data.cell.styles.fontStyle = "bold";
                                data.cell.styles.fillColor = [248, 250, 252];
                            } else if (src.kind === "net") {
                                data.cell.styles.fontStyle = "bold";
                                data.cell.styles.fillColor = src.amount < 0 ? [254, 226, 226] : [209, 250, 229];
                                data.cell.styles.textColor = src.amount < 0 ? [153, 27, 27] : [6, 95, 70];
                                data.cell.styles.fontSize = 8.4;
                            } else if (src.kind === "sub") {
                                data.cell.styles.textColor = [71, 85, 105];
                                data.cell.styles.fontSize = 7.3;
                            }
                        }
                    }
                });

                // Right Column (x = 180mm, width = 107mm): Branch Performance + Billing & Receivables Audit Box
                const rightX = marginX + 170;
                const rightW = usableW - 170; // 107mm
                const bps = a.branch_breakdown || [];
                doc.autoTable({
                    startY: 46,
                    margin: { left: rightX, right: marginX, bottom: 14 },
                    tableWidth: rightW,
                    head: [["Branch Performance", "Revenue", "Expenses", "Net", "Env."]],
                    body: bps.length
                        ? bps.map(b => [
                            b.branch_name,
                            fmtNum(b.total_revenue),
                            fmtNum(b.total_expenses),
                            fmtNum(b.net_profit),
                            `${b.envelopes_received}/${b.envelopes_total}`
                        ])
                        : [["No branch data", "-", "-", "-", "-"]],
                    theme: "grid",
                    headStyles: { fillColor: [15, 23, 42], textColor: [255, 255, 255], fontSize: 7.4 },
                    styles: { font: "helvetica", fontSize: 7.2, cellPadding: 1.8 },
                    columnStyles: {
                        0: { cellWidth: 33 },
                        1: { cellWidth: 20, halign: "right" },
                        2: { cellWidth: 19, halign: "right" },
                        3: { cellWidth: 21, halign: "right", fontStyle: "bold" },
                        4: { cellWidth: 14, halign: "center" }
                    }
                });

                const rightNextY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 70) + 6;
                doc.autoTable({
                    startY: rightNextY,
                    margin: { left: rightX, right: marginX, bottom: 14 },
                    tableWidth: rightW,
                    head: [["Audit & Business Health Ratios", "Value"]],
                    body: [
                        ["Total Patient Bookings", String(p.bookings_count || 0)],
                        ["Gross Billed Amount", fmtRs(p.gross_billed_memo)],
                        ["Patient Discounts Granted", `${fmtRs(p.patient_discounts_memo)} (${k.discount_rate_pct || 0}%)`],
                        ["Uncollected Patient Dues", fmtRs(p.open_dues_memo)],
                        ["Collection Efficiency", `${k.collection_efficiency_pct || 0}%`],
                        ["Average Bill per Patient", fmtRs(k.avg_ticket_size)],
                        ["Average Daily Net Revenue", fmtRs(k.avg_daily_revenue)],
                        ["Average Daily Net Profit", fmtRs(k.avg_daily_profit)],
                        ["Peak Revenue Day", k.best_day ? `${k.best_day.label} (${fmtRs(k.best_day.revenue)})` : "—"],
                        ["Physical Cash Received", `${fmtRs(s.envelopes_received_cash)} (${s.envelopes_received_count || 0} env.)`],
                        ["Physical Cash Pending", `${fmtRs(s.envelopes_pending_cash)} (${s.envelopes_pending_count || 0} env.)`],
                        ["Transfer Held Cash (Origin)", fmtRs(s.held_amount)]
                    ],
                    theme: "striped",
                    headStyles: { fillColor: [30, 64, 175], textColor: [255, 255, 255], fontSize: 7.4 },
                    styles: { font: "helvetica", fontSize: 7.2, cellPadding: 1.7 },
                    columnStyles: { 0: { cellWidth: 56 }, 1: { cellWidth: 51, halign: "right", fontStyle: "bold" } }
                });

                // -----------------------------------------------------
                // PAGE 2: EMBEDDED HIGH-RES FINANCIAL ANALYTICS CHARTS
                // -----------------------------------------------------
                doc.addPage("a4", "landscape");
                drawHeaderBanner("Section 2: Visual Financial Performance Analytics");

                const printCfgs = buildChartConfigs(true);
                const imgDaily = renderOffscreenChartPng(printCfgs.dailyTrendCfg, 840, 390);
                const imgCumul = renderOffscreenChartPng(printCfgs.cumulativeCfg, 720, 390);
                const imgBw = renderOffscreenChartPng(printCfgs.branchOrWeeklyCfg, 680, 390);
                const imgExp = renderOffscreenChartPng(printCfgs.expenseMixCfg, 520, 390);
                const imgPay = renderOffscreenChartPng(printCfgs.collectionMixCfg, 460, 390);

                function drawChartCard(x, y, w, h, title, imgUrl) {
                    doc.setFillColor(255, 255, 255);
                    doc.setDrawColor(203, 213, 225);
                    doc.roundedRect(x, y, w, h, 2, 2, "FD");
                    doc.setFillColor(248, 250, 252);
                    doc.rect(x, y, w, 7.5, "F");
                    doc.setDrawColor(226, 232, 240);
                    doc.line(x, y + 7.5, x + w, y + 7.5);
                    doc.setTextColor(30, 41, 59);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(8);
                    doc.text(title, x + 3, y + 5.1);
                    if (imgUrl) {
                        doc.addImage(imgUrl, "PNG", x + 2, y + 9, w - 4, h - 11);
                    }
                }

                // Top Row: 2 Wide Charts (height 80mm)
                const row1Y = 24;
                const row1H = 80;
                drawChartCard(marginX, row1Y, 152, row1H, "Daily Revenue, Expenses & Net Profit Trend", imgDaily);
                drawChartCard(marginX + 156, row1Y, 121, row1H, "Cumulative Net Profit (Month-to-Date)", imgCumul);

                // Bottom Row: 3 Charts (height 80mm)
                const row2Y = row1Y + row1H + 5;
                const row2H = 80;
                drawChartCard(marginX, row2Y, 114, row2H, printCfgs.bwTitle, imgBw);
                drawChartCard(marginX + 118, row2Y, 84, row2H, "Expense Distribution", imgExp);
                drawChartCard(marginX + 206, row2Y, 71, row2H, "Payment Mode Mix", imgPay);

                // -----------------------------------------------------
                // PAGE 3+: DAILY BRANCH CASH ENVELOPES REGISTER
                // -----------------------------------------------------
                doc.addPage("a4", "landscape");
                drawHeaderBanner("Section 3: Daily Branch Cash Envelopes & Reconciliation Register");

                const allDailyRows = finData.daily_rows || [];
                const dailyBody = allDailyRows.length
                    ? allDailyRows.map((r, idx) => [
                        String(idx + 1),
                        `${r.date_label} (${r.day_name})`,
                        r.branch_short,
                        fmtNum(r.cash_revenue),
                        fmtNum(r.cash_expenses),
                        fmtNum(r.system_net_cash),
                        r.adjustment_amount === 0 ? "-" : `${r.adjustment_amount > 0 ? "+" : ""}${fmtNum(r.adjustment_amount)}`,
                        Number(r.non_cash_revenue || 0) > 0 ? fmtNum(r.non_cash_revenue) : "-",
                        Number(r.held_amount || 0) > 0 ? fmtNum(r.held_amount) : "-",
                        fmtNum(r.actual_net_cash),
                        r.adjustment_note || "-",
                        r.envelope_received ? `Received\n${r.envelope_received_at || ""}` : "Pending"
                    ])
                    : [["", "No daily branch records found.", "", "", "", "", "", "", "", "", "", ""]];

                doc.autoTable({
                    startY: 25,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["#", "Date", "Branch", "Cash Rev", "Cash Exp", "Expected", "Adj (+/-)", "Online Tr.", "Held Amt", "Actual Net", "Note", "Envelope"]],
                    body: dailyBody,
                    theme: "grid",
                    headStyles: { fillColor: [2, 26, 113], textColor: [255, 255, 255], fontSize: 7.2, halign: "center" },
                    styles: { font: "helvetica", fontSize: 7.1, cellPadding: 1.7, valign: "middle" },
                    columnStyles: {
                        0: { cellWidth: 8, halign: "center" },
                        1: { cellWidth: 26 },
                        2: { cellWidth: 24 },
                        3: { cellWidth: 21, halign: "right" },
                        4: { cellWidth: 21, halign: "right" },
                        5: { cellWidth: 21, halign: "right" },
                        6: { cellWidth: 19, halign: "right" },
                        7: { cellWidth: 20, halign: "right" },
                        8: { cellWidth: 20, halign: "right" },
                        9: { cellWidth: 22, halign: "right", fontStyle: "bold" },
                        10: { cellWidth: 41 },
                        11: { cellWidth: 34, halign: "center" }
                    },
                    foot: [[
                        "", "TOTALS", `${s.envelopes_received_count || 0}/${s.envelopes_total || 0} Rcvd`,
                        fmtNum(s.cash_revenue), fmtNum(s.cash_expenses), fmtNum(s.system_net_cash),
                        fmtNum(s.total_adjustments), fmtNum(s.non_cash_revenue), fmtNum(s.held_amount),
                        fmtNum(s.actual_net_cash), "", ""
                    ]],
                    footStyles: { fillColor: [238, 242, 255], textColor: [15, 23, 42], fontStyle: "bold", fontSize: 7.2, halign: "right" }
                });

                // -----------------------------------------------------
                // SECTION 4: ONLINE & CARD PAYMENTS REGISTER
                // -----------------------------------------------------
                const opList = (opRes && opRes.transactions) || [];
                const opSum = (opRes && opRes.summary) || {};
                let nextY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 30) + 10;
                if (nextY > ph - 55) {
                    doc.addPage("a4", "landscape");
                    drawHeaderBanner("Section 4: Online & Card Payments Register");
                    nextY = 26;
                } else {
                    doc.setTextColor(2, 26, 113);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(9.5);
                    doc.text(`Online & Card Payments Register (${opList.length} transactions — Total: ${fmtRs(opSum.total_amount || 0)})`, marginX, nextY);
                    nextY += 3;
                }

                doc.autoTable({
                    startY: nextY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["#", "Date & Time", "Booking / MR", "Patient", "Tests", "Branch", "Mode", "Type", "Amount (Rs.)", "Created By"]],
                    body: opList.length
                        ? opList.map((t, i) => [
                            String(i + 1),
                            `${t.date_label}\n${t.payment_time}`,
                            `${(t.display_booking_id || t.booking_id) ? `#${t.display_booking_id || t.booking_id}` : "-"}\n${t.mr_no}${t.is_refunded ? " [REFUNDED]" : ""}`,
                            `${t.patient_name}\n${t.contact_no}`,
                            t.tests_summary,
                            t.branch_short,
                            t.payment_type,
                            t.transaction_type_label,
                            fmtNum(t.amount),
                            t.booking_created_by
                        ])
                        : [["", "No online or card payment transactions recorded in this period.", "", "", "", "", "", "", "", ""]],
                    theme: "grid",
                    headStyles: { fillColor: [8, 145, 178], textColor: [255, 255, 255], fontSize: 7.2 },
                    styles: { font: "helvetica", fontSize: 7, cellPadding: 1.6, valign: "middle" },
                    columnStyles: {
                        0: { cellWidth: 8, halign: "center" },
                        1: { cellWidth: 31 },
                        2: { cellWidth: 26 },
                        3: { cellWidth: 34 },
                        4: { cellWidth: 52 },
                        5: { cellWidth: 26 },
                        6: { cellWidth: 16, halign: "center" },
                        7: { cellWidth: 24 },
                        8: { cellWidth: 24, halign: "right", fontStyle: "bold" },
                        9: { cellWidth: 36 }
                    }
                });

                // -----------------------------------------------------
                // SECTION 5: ADMIN HEAD-OFFICE EXPENSES & CASH-INS LEDGER
                // -----------------------------------------------------
                const admList = finData.admin_entries || [];
                nextY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 30) + 10;
                if (nextY > ph - 50) {
                    doc.addPage("a4", "landscape");
                    drawHeaderBanner("Section 5: Admin Head-Office Expenses & Cash-Ins Ledger");
                    nextY = 26;
                } else {
                    doc.setTextColor(2, 26, 113);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(9.5);
                    doc.text(`Admin Head-Office Expenses & Cash-Ins Ledger (${admList.length} entries)`, marginX, nextY);
                    nextY += 3;
                }

                doc.autoTable({
                    startY: nextY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["#", "Date", "Type", "Category", "Branch / Scope", "Method", "Description", "Amount (Rs.)", "Recorded By"]],
                    body: admList.length
                        ? admList.map((it, i) => [
                            String(i + 1),
                            it.date_label,
                            it.entry_type === "CASH_IN" ? "Cash-In" : "Expense",
                            it.category,
                            it.branch_name,
                            it.payment_method,
                            it.description || "-",
                            `${it.entry_type === "CASH_IN" ? "+" : "-"}${fmtNum(it.amount)}`,
                            `${it.created_by}\n${it.created_at}`
                        ])
                        : [["", "No Admin Head-Office expenses or cash-ins recorded in this period.", "", "", "", "", "", "", ""]],
                    theme: "grid",
                    headStyles: { fillColor: [30, 41, 59], textColor: [255, 255, 255], fontSize: 7.2 },
                    styles: { font: "helvetica", fontSize: 7.1, cellPadding: 1.7, valign: "middle" },
                    columnStyles: {
                        0: { cellWidth: 8, halign: "center" },
                        1: { cellWidth: 24 },
                        2: { cellWidth: 18, halign: "center" },
                        3: { cellWidth: 38 },
                        4: { cellWidth: 32 },
                        5: { cellWidth: 22 },
                        6: { cellWidth: 74 },
                        7: { cellWidth: 25, halign: "right", fontStyle: "bold" },
                        8: { cellWidth: 36 }
                    }
                });

                // Page numbers & confidentiality footer on every page
                const totalPages = doc.internal.getNumberOfPages();
                for (let i = 1; i <= totalPages; i++) {
                    doc.setPage(i);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(7.6);
                    doc.setTextColor(110, 110, 110);
                    doc.text(`TMC Diagnostic Center — Confidential Executive Financial Report (${finData.month_label} | ${branchLabel})`, marginX, ph - 5.5);
                    doc.text(`Page ${i} of ${totalPages}`, pw - marginX, ph - 5.5, { align: "right" });
                }

                const scopeTag = selectedBranchId ? `_Branch${selectedBranchId}` : "_Consolidated";
                doc.save(`TMC_Financial_Report_${finData.month}${scopeTag}.pdf`);
            })
            .catch(err => {
                console.error("PDF generation failed:", err);
                if (typeof showToastMessage === "function") showToastMessage("error", "Failed to build PDF report.");
            })
            .finally(() => {
                $btn.prop("disabled", false).html(origHtml);
            });
    });

    // =====================================================
    // ACCOUNTING STATEMENT (BANK-STYLE) & DOUBLE-ENTRY LEDGER
    // =====================================================
    function getMonthBoundsStr(monthStr, capAtToday = false) {
        const ym = monthStr || getDefaultLabMonth();
        const [y, m] = ym.split("-").map(Number);
        const lastDom = new Date(y, m, 0).getDate();
        const mm = String(m).padStart(2, "0");
        let toStr = `${y}-${mm}-${String(lastDom).padStart(2, "0")}`;
        if (capAtToday && ym === getDefaultLabMonth()) {
            const todayStr = getTodayDateStr();
            if (todayStr < toStr) toStr = todayStr;
        }
        return {
            from: `${y}-${mm}-01`,
            to: toStr
        };
    }

    function syncAcctDatesToMonth(monthStr) {
        const targetYm = monthStr || $("#finMonthPicker").val() || getDefaultLabMonth();
        const bounds = getMonthBoundsStr(targetYm, true);
        $("#acctFromDate").val(bounds.from);
        $("#acctToDate").val(bounds.to);
        $("#acctQuickRangeSelect").val(targetYm === getDefaultLabMonth() ? "this_month" : "custom");
    }

    function getRangeFileTag(data) {
        const f = data && data.from_date ? data.from_date : (data && data.month ? data.month : getDefaultLabMonth());
        const t = data && data.to_date ? data.to_date : f;
        return f === t ? f : `${f}_to_${t}`;
    }

    function loadAccountingLedger(force = false) {
        const month = (finData && finData.month) || $("#finMonthPicker").val() || getDefaultLabMonth();
        if (!$("#acctFromDate").val() || !$("#acctToDate").val()) {
            syncAcctDatesToMonth(month);
        }
        const fromDate = $("#acctFromDate").val() || "";
        const toDate = $("#acctToDate").val() || "";
        const branchId = acctBranchId || "";
        const cacheKey = `${month}|${fromDate}|${toDate}|${branchId}|${acctMode}|${acctGranularity}|${acctOpeningMode}`;

        if (!force && ledgerData && ledgerCacheKey === cacheKey) {
            renderAccountingLedger();
            return Promise.resolve(ledgerData);
        }

        $("#acctStatementBody").html('<tr><td colspan="9" class="text-center py-4 text-muted small"><span class="spinner-border spinner-border-sm me-2"></span>Building cash-basis accounting statement...</td></tr>');
        $("#acctTrialBody").html('<tr><td colspan="6" class="text-center py-4 text-muted small"><span class="spinner-border spinner-border-sm me-2"></span>Computing trial balance...</td></tr>');

        return axios.get("/admin/api/financials/accounting-ledger", {
            params: {
                month,
                from_date: fromDate,
                to_date: toDate,
                branch_id: branchId,
                account_mode: acctMode,
                granularity: acctGranularity,
                opening_mode: acctOpeningMode
            }
        }).then(res => {
            ledgerData = res.data;
            ledgerCacheKey = cacheKey;
            renderAccountingLedger();
            return ledgerData;
        }).catch(err => {
            console.error("Error loading accounting ledger:", err);
            const msg = err.response?.data?.error || "Failed to load accounting ledger.";
            $("#acctStatementBody").html(`<tr><td colspan="9" class="text-center py-4 text-danger small">${escH(msg)}</td></tr>`);
            $("#acctTrialBody").html(`<tr><td colspan="6" class="text-center py-4 text-danger small">${escH(msg)}</td></tr>`);
        });
    }

    function renderAccountingLedger() {
        if (!ledgerData) return;
        const s = ledgerData.summary || {};
        const tb = ledgerData.trial_balance || {};
        const custody = ledgerData.cash_custody || {};
        const ib = ledgerData.inter_branch_summary || {};
        const flags = ledgerData.audit_flags || [];

        if (tb.is_balanced) {
            $("#acctBalancedBadge")
                .removeClass("bg-danger-subtle text-danger border-danger-subtle")
                .addClass("bg-success-subtle text-success border-success-subtle")
                .html('<i class="bi bi-check-circle-fill me-1"></i>Balanced &bull; Dr = Cr');
            $("#badgeAcctTab").text("Balanced").removeClass("bg-danger").addClass("bg-primary");
        } else {
            $("#acctBalancedBadge")
                .removeClass("bg-success-subtle text-success border-success-subtle")
                .addClass("bg-danger-subtle text-danger border-danger-subtle")
                .html('<i class="bi bi-exclamation-triangle-fill me-1"></i>Check Balance');
            $("#badgeAcctTab").text("Check").removeClass("bg-primary").addClass("bg-danger");
        }

        const openShown = acctMode === "CASH"
            ? Number(s.opening_cash || 0)
            : (acctMode === "ONLINE" ? Number(s.opening_online || 0) : Number(s.opening_combined || 0));
        $("#acctSumOpening")
            .text(fmtRs(openShown))
            .removeClass("text-secondary text-success text-danger")
            .addClass(openShown < 0 ? "text-danger" : (openShown > 0 ? "text-success" : "text-secondary"));
        $("#acctSumOpeningSub").text(`Cash: ${fmtRs(s.opening_cash)} • Bank: ${fmtRs(s.opening_online)}`);

        const cNet = Number(s.cash_closing || 0);
        $("#acctSumCashNet")
            .text(fmtRs(cNet))
            .removeClass("text-success text-danger")
            .addClass(cNet < 0 ? "text-danger" : "text-success");
        $("#acctSumCashSub").text(`In: ${fmtRs(s.cash_in)} • Out: ${fmtRs(s.cash_out)} • Period: ${fmtRs(s.cash_period_net, true)}`);

        const oNet = Number(s.online_closing || 0);
        $("#acctSumOnlineNet")
            .text(fmtRs(oNet))
            .removeClass("text-info text-danger")
            .addClass(oNet < 0 ? "text-danger" : "text-info");
        $("#acctSumOnlineSub").text(`In: ${fmtRs(s.online_in)} • Out: ${fmtRs(s.online_out)} • Period: ${fmtRs(s.online_period_net, true)}`);

        const combNet = Number(s.combined_closing || 0);
        $("#acctSumCombinedNet")
            .text(fmtRs(combNet))
            .removeClass("text-primary text-danger")
            .addClass(combNet < 0 ? "text-danger" : "text-primary");
        $("#acctSumCombinedSub").text(`Period Net: ${fmtRs(s.combined_period_net, true)} • In: ${fmtRs(s.combined_in)}`);

        // Slim Compact Insights Strip Pills
        const envPendCnt = Number(custody.envelopes_pending_count || 0);
        const hqVaultVal = custody.hq_implied_vault_cash ?? (Number(s.cash_closing || 0) - Number(custody.envelopes_pending_cash || 0));
        $("#acctCustodyPill")
            .text(envPendCnt > 0 ? `${fmtRs(custody.envelopes_pending_cash)} (${envPendCnt} pending)` : `All Received (${fmtRs(custody.envelopes_received_cash)})`)
            .removeClass("text-warning-emphasis text-success")
            .addClass(envPendCnt > 0 ? "text-warning-emphasis" : "text-success")
            .attr("title", `HQ Vault: ${fmtRs(hqVaultVal)} • Pending at Branches: ${fmtRs(custody.envelopes_pending_cash)} • Received: ${fmtRs(custody.envelopes_received_cash)} (${custody.envelopes_received_count || 0}/${custody.envelopes_total || 0})`);

        const ibPendCnt = Number(ib.pending_count || 0);
        const ibNetVal = Number(ib.net_total ?? ib.pending_total ?? 0);
        const pairsTxt = (ib.pairwise_balances || []).map(p => `${p.from_branch} → ${p.to_branch}: ${fmtRs(p.amount)}`).join(" | ");
        $("#acctInterBranchPill")
            .text(ibPendCnt > 0 ? `${fmtRs(ibNetVal)} net (${ibPendCnt} open)` : "Settled (Rs. 0)")
            .removeClass("text-primary text-success")
            .addClass(ibPendCnt > 0 ? "text-primary" : "text-success");
        $("#acctInterBranchPillWrap").attr("title", pairsTxt ? `Net: ${fmtRs(ibNetVal)} (Gross: ${fmtRs(ib.pending_total || 0)}) | ${pairsTxt}` : "All branch transfers & refunds settled");

        $("#acctAuditFlagsPill")
            .text(`${flags.length} Flag${flags.length === 1 ? "" : "s"}`)
            .removeClass("text-danger text-success")
            .addClass(flags.length > 0 ? "text-danger" : "text-success");

        if (flags.length > 0) {
            $("#acctAuditFlagsList").html(flags.map(f => {
                const sevCls = f.severity === "high" ? "bg-danger text-white" : (f.severity === "warning" ? "bg-warning text-dark" : "bg-info text-dark");
                const isRowRef = /^(EXP|REF|HQ|BK)-/i.test(String(f.ref_no || "").trim());
                const refHtml = isRowRef
                    ? `<button type="button" class="btn btn-link btn-sm p-0 align-baseline font-monospace text-decoration-underline me-1 acct-audit-ref-btn" data-ref="${escH(f.ref_no)}" title="Filter statement for ${escH(f.ref_no)}">[${escH(f.ref_no)}]</button>`
                    : `<span class="font-monospace text-muted small me-1">[${escH(f.ref_no)}]</span>`;
                return `
                    <div class="d-flex flex-wrap align-items-start justify-content-between gap-2 py-1 border-bottom">
                        <div>
                            <span class="badge ${sevCls} me-1">${escH(f.category)}</span>
                            ${refHtml}
                            <span>${escH(f.detail)}</span>
                        </div>
                        <span class="fw-bold tabular-nums text-nowrap">${fmtRs(f.amount)}</span>
                    </div>
                `;
            }).join(""));
        } else {
            $("#acctAuditFlagsList").html('<div class="text-success small"><i class="bi bi-check-circle me-1"></i>No audit control warnings flagged for this period.</div>');
        }

        renderBankStatementTable();
        renderTrialBalanceAndTAccount();
    }

    function getFilteredStatementRows() {
        const rows = (ledgerData && ledgerData.statement_rows) || [];
        const q = ($("#acctSearchInput").val() || "").trim().toLowerCase();
        if (!q) return rows;
        return rows.filter(r => {
            const hay = `${r.date_label || ""} ${r.ref_no || ""} ${r.branch_short || ""} ${r.category || ""} ${r.particulars || ""} ${r.payment_method || ""} ${r.recorded_by || ""} ${r.debit_account || ""} ${r.credit_account || ""}`.toLowerCase();
            return hay.includes(q);
        });
    }

    function renderBankStatementTable() {
        if (!ledgerData) return;
        const s = ledgerData.summary || {};
        const q = ($("#acctSearchInput").val() || "").trim();
        const rows = getFilteredStatementRows();
        const $tb = $("#acctStatementBody");
        const $tf = $("#acctStatementFoot");

        const openDate = ledgerData.from_date || `${ledgerData.month || ""}-01`;
        const openBal = Number(s.statement_opening_balance ?? ledgerData.opening_balance ?? 0);
        const periodLbl = ledgerData.period_label || ledgerData.month_label || "Period";
        const bookLabel = acctMode === "CASH" ? "Cash Book (1010)" : (acctMode === "ONLINE" ? "Bank / Online (1020)" : "Combined Cash + Bank");
        const openingRow = q
            ? ""
            : `<tr class="acct-opening-row">
                    <td class="tabular-nums">${escH(openDate)}</td>
                    <td class="font-monospace small">OPEN</td>
                    <td><span class="badge bg-secondary-subtle text-secondary border" style="font-size:0.70rem;">All</span></td>
                    <td>Opening Balance</td>
                    <td>Start of ${escH(periodLbl)} (${escH(bookLabel)})</td>
                    <td class="text-center text-muted">—</td>
                    <td class="text-end tabular-nums text-muted">—</td>
                    <td class="text-end tabular-nums text-muted">—</td>
                    <td class="text-end tabular-nums">${fmtRs(openBal)}</td>
                </tr>`;

        if (!rows.length) {
            $tb.html(openingRow + '<tr><td colspan="9" class="text-center py-4 text-muted small">No cash-basis accounting movements found for this selection.</td></tr>');
            $tf.html("");
            return;
        }

        let filtDr = 0;
        let filtCr = 0;
        const bodyHtml = rows.map(r => {
            filtDr += Number(r.debit || 0);
            filtCr += Number(r.credit || 0);

            const modeBadge = r.book === "CASH"
                ? `<span class="badge bg-success-subtle text-success border border-success-subtle" style="font-size:0.70rem;">${escH(r.payment_method)}</span>`
                : `<span class="badge bg-info-subtle text-info-emphasis border border-info-subtle" style="font-size:0.70rem;">${escH(r.payment_method)}</span>`;

            const drCell = r.debit > 0
                ? `<span class="fw-semibold text-danger">${fmtRs(r.debit)}</span>`
                : `<span class="text-muted">—</span>`;
            const crCell = r.credit > 0
                ? `<span class="fw-semibold text-success">${fmtRs(r.credit)}</span>`
                : `<span class="text-muted">—</span>`;

            const balVal = Number(r.running_balance || 0);
            const balCell = `<span class="fw-bold ${balVal < 0 ? "text-danger" : "text-primary"}">${fmtRs(balVal)}</span>`;

            return `
                <tr>
                    <td class="tabular-nums text-nowrap">
                        <div class="fw-semibold">${escH(r.date_label)}</div>
                        <div class="text-muted" style="font-size:0.68rem;">${escH(r.time_label)}</div>
                    </td>
                    <td class="font-monospace small text-nowrap">${escH(r.ref_no)}</td>
                    <td class="text-nowrap">
                        <span class="badge border ${r.branch_id ? getBranchBadgeClass(r.branch_id) : "bg-secondary-subtle text-secondary border-secondary-subtle"}" style="font-size:0.70rem;">
                            ${escH(r.branch_short)}
                        </span>
                    </td>
                    <td>
                        <div class="fw-semibold">${escH(r.category)}</div>
                        <div class="text-muted" style="font-size:0.68rem;">${escH(r.recorded_by)}</div>
                    </td>
                    <td style="min-width:210px;">
                        <div>${escH(r.particulars)}</div>
                    </td>
                    <td class="text-center text-nowrap">${modeBadge}</td>
                    <td class="text-end tabular-nums text-nowrap">${drCell}</td>
                    <td class="text-end tabular-nums text-nowrap">${crCell}</td>
                    <td class="text-end tabular-nums text-nowrap">${q ? '<span class="text-muted small" title="Running balance shown when unfiltered">—</span>' : balCell}</td>
                </tr>
            `;
        }).join("");

        $tb.html(openingRow + bodyHtml);

        if (q) {
            const filtNet = filtCr - filtDr;
            $tf.html(`
                <tr class="acct-closing-row">
                    <td colspan="6">Filtered Subtotal (${rows.length} of ${s.statement_row_count || rows.length} rows matching "${escH(q)}")</td>
                    <td class="text-end tabular-nums text-danger">${fmtRs(filtDr)}</td>
                    <td class="text-end tabular-nums text-success">${fmtRs(filtCr)}</td>
                    <td class="text-end tabular-nums ${filtNet < 0 ? "text-danger" : "text-primary"}">${fmtRs(filtNet, true)}</td>
                </tr>
            `);
        } else {
            const closeVal = Number(s.statement_closing_balance || 0);
            $tf.html(`
                <tr class="acct-closing-row">
                    <td colspan="6">Closing Balance — ${escH(periodLbl)} (${rows.length} statement lines)</td>
                    <td class="text-end tabular-nums text-danger">${fmtRs(s.statement_total_debits)}</td>
                    <td class="text-end tabular-nums text-success">${fmtRs(s.statement_total_credits)}</td>
                    <td class="text-end tabular-nums ${closeVal < 0 ? "text-danger" : "text-primary"}">${fmtRs(closeVal)}</td>
                </tr>
            `);
        }
    }

    function renderTrialBalanceAndTAccount() {
        if (!ledgerData) return;
        const tb = ledgerData.trial_balance || {};
        const accounts = tb.accounts || [];
        const q = ($("#acctSearchInput").val() || "").trim().toLowerCase();

        const filteredAccounts = q
            ? accounts.filter(a => `${a.code} ${a.name} ${a.type}`.toLowerCase().includes(q))
            : accounts;

        $("#tbAccountCountBadge").text(`${accounts.length} accounts`);

        if (!filteredAccounts.length) {
            $("#acctTrialBody").html('<tr><td colspan="6" class="text-center py-4 text-muted small">No matching accounts.</td></tr>');
        } else {
            if (!accounts.some(a => a.code === selectedTAccountCode)) {
                selectedTAccountCode = accounts[0].code;
            }
            $("#acctTrialBody").html(filteredAccounts.map(a => {
                const isSel = a.code === selectedTAccountCode;
                const typeCls = a.type === "Asset"
                    ? "bg-primary-subtle text-primary border-primary-subtle"
                    : (a.type === "Revenue"
                        ? "bg-success-subtle text-success border-success-subtle"
                        : "bg-danger-subtle text-danger border-danger-subtle");
                return `
                    <tr class="tb-row-clickable ${isSel ? "is-selected" : ""}" data-acct-code="${escH(a.code)}">
                        <td class="font-monospace fw-bold">${escH(a.code)}</td>
                        <td>
                            <div class="fw-semibold">${escH(a.name)}</div>
                            <div class="text-muted" style="font-size:0.68rem;">${a.txn_count} postings</div>
                        </td>
                        <td><span class="badge border ${typeCls}" style="font-size:0.68rem;">${escH(a.type)}</span></td>
                        <td class="text-end tabular-nums">${a.total_debit > 0 ? fmtRs(a.total_debit) : '<span class="text-muted">—</span>'}</td>
                        <td class="text-end tabular-nums">${a.total_credit > 0 ? fmtRs(a.total_credit) : '<span class="text-muted">—</span>'}</td>
                        <td class="text-end tabular-nums fw-bold">${fmtRs(a.closing_balance)} <span class="small text-muted">${escH(a.closing_side)}</span></td>
                    </tr>
                `;
            }).join(""));
        }

        const balTag = tb.is_balanced
            ? '<span class="badge bg-success-subtle text-success border border-success-subtle">BALANCED</span>'
            : '<span class="badge bg-danger text-white">UNBALANCED</span>';

        $("#acctTrialFoot").html(`
            <tr class="acct-closing-row">
                <td colspan="3">TRIAL BALANCE TOTAL</td>
                <td class="text-end tabular-nums">${fmtRs(tb.total_debit)}</td>
                <td class="text-end tabular-nums">${fmtRs(tb.total_credit)}</td>
                <td class="text-end">${balTag}</td>
            </tr>
        `);

        renderTAccountDetail(selectedTAccountCode);
    }

    function renderTAccountDetail(code) {
        if (!ledgerData) return;
        const ledgers = ledgerData.account_ledgers || {};
        const acc = ledgers[code];
        if (!acc) {
            $("#tAcctHeaderTitle").text("Select an Account");
            $("#tAcctHeaderMeta").text("");
            $("#tAcctClosingBadge").text("Closing: Rs. 0");
            $("#acctTAccountBody").html('<tr><td colspan="8" class="text-center py-4 text-muted small">Click any account row in the Trial Balance to inspect its Dr/Cr ledger.</td></tr>');
            return;
        }

        $("#tAcctHeaderTitle").text(`${acc.code} — ${acc.name}`);
        $("#tAcctHeaderMeta").text(`${acc.type} (${acc.normal} normal) • Opening: ${fmtRs(acc.opening_balance)}`);
        $("#tAcctClosingBadge").text(`Closing: ${fmtRs(acc.closing_balance)} ${acc.closing_side}`);

        const q = ($("#acctSearchInput").val() || "").trim().toLowerCase();
        const rawEntries = acc.entries || [];
        const entries = q
            ? rawEntries.filter(e => `${e.date_label} ${e.ref_no} ${e.branch_short} ${e.contra_account} ${e.particulars} ${e.payment_method}`.toLowerCase().includes(q))
            : rawEntries;

        const openDate = ledgerData.from_date || `${ledgerData.month || ""}-01`;
        const periodLbl = ledgerData.period_label || ledgerData.month_label || "Period";
        const openHtml = q
            ? ""
            : `<tr class="acct-opening-row">
                    <td>${escH(openDate)}</td>
                    <td class="font-monospace small">OPEN</td>
                    <td>—</td>
                    <td>Opening Balance</td>
                    <td>Start of ${escH(periodLbl)}</td>
                    <td class="text-end tabular-nums">—</td>
                    <td class="text-end tabular-nums">—</td>
                    <td class="text-end tabular-nums">${fmtRs(acc.opening_balance)}</td>
                </tr>`;

        if (!entries.length) {
            $("#acctTAccountBody").html(openHtml + '<tr><td colspan="8" class="text-center py-4 text-muted small">No ledger postings for this account in the selected scope.</td></tr>');
            return;
        }

        const rowsHtml = entries.map(e => `
            <tr>
                <td class="tabular-nums text-nowrap">${escH(e.date_label)}</td>
                <td class="font-monospace small text-nowrap">${escH(e.ref_no)}</td>
                <td class="text-nowrap"><span class="badge bg-light text-dark border" style="font-size:0.68rem;">${escH(e.branch_short)}</span></td>
                <td class="small text-muted">${escH(e.contra_account)}</td>
                <td class="small">${escH(e.particulars)} <span class="text-muted">(${escH(e.payment_method)})</span></td>
                <td class="text-end tabular-nums text-nowrap">${e.debit > 0 ? `<span class="fw-semibold text-primary">${fmtRs(e.debit)}</span>` : '<span class="text-muted">—</span>'}</td>
                <td class="text-end tabular-nums text-nowrap">${e.credit > 0 ? `<span class="fw-semibold text-success">${fmtRs(e.credit)}</span>` : '<span class="text-muted">—</span>'}</td>
                <td class="text-end tabular-nums fw-bold text-nowrap">${fmtRs(e.running_balance)} <span class="small text-muted">${escH(e.running_side)}</span></td>
            </tr>
        `).join("");

        const closeHtml = q
            ? ""
            : `<tr class="acct-closing-row">
                    <td colspan="5">Account Closing Totals (${entries.length} postings)</td>
                    <td class="text-end tabular-nums">${fmtRs(acc.total_debit)}</td>
                    <td class="text-end tabular-nums">${fmtRs(acc.total_credit)}</td>
                    <td class="text-end tabular-nums">${fmtRs(acc.closing_balance)} ${escH(acc.closing_side)}</td>
                </tr>`;

        $("#acctTAccountBody").html(openHtml + rowsHtml + closeHtml);
    }

    // Filtered Statement Export -> Excel (2 Sheets)
    $("#btnExportLedgerExcel").on("click", function () {
        if (typeof XLSX === "undefined") {
            if (typeof showToastMessage === "function") showToastMessage("error", "Excel library not loaded.");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        loadAccountingLedger(false)
            .then(data => {
                if (!data) return;
                const wb = XLSX.utils.book_new();
                const s = data.summary || {};
                const tb = data.trial_balance || {};
                const branchLabel = getAcctBranchLabel();
                const periodLbl = data.period_label || data.month_label || "";
                const openDate = data.from_date || `${data.month}-01`;
                const bookLabel = acctMode === "CASH" ? "Cash Book (1010)" : (acctMode === "ONLINE" ? "Bank / Online (1020)" : "All Accounts (Combined)");
                const granLabel = acctGranularity === "DAILY" ? "Daily Branch Totals" : "Detailed Entries";

                const openBal = Number(s.statement_opening_balance ?? data.opening_balance ?? 0);
                const openModeLbl = data.opening_mode === "ZERO" ? "Starts Rs. 0" : "Carry Forward";
                const stmtRows = getFilteredStatementRows();
                const aoa1 = [
                    ["TMC Diagnostic Center - Cash-Basis Accounting Statement", periodLbl],
                    ["Scope", branchLabel],
                    ["Book / Mode", bookLabel],
                    ["Granularity", granLabel],
                    ["Opening Balance Mode", openModeLbl],
                    ["Generated On", getGeneratedStamp()],
                    [],
                    ["Date", "Ref #", "Branch", "Account / Category", "Particulars", "Payment Mode", "Recorded By", "Debit (OUT Rs.)", "Credit (IN Rs.)", "Running Balance (Rs.)"],
                    [openDate, "OPEN", "All", "Opening Balance", `Start of ${periodLbl} (${openModeLbl})`, "-", "-", 0, 0, openBal],
                    ...stmtRows.map(r => [
                        r.date_label, r.ref_no, r.branch_short, r.category, r.particulars,
                        r.payment_method, r.recorded_by, r.debit, r.credit, r.running_balance
                    ]),
                    ["CLOSING", "", "", "Closing Balance", `${stmtRows.length} transactions`, "", "", s.statement_total_debits, s.statement_total_credits, s.statement_closing_balance]
                ];
                const ws1 = XLSX.utils.aoa_to_sheet(aoa1);
                ws1["!cols"] = [
                    { wch: 13 }, { wch: 18 }, { wch: 18 }, { wch: 24 }, { wch: 44 },
                    { wch: 14 }, { wch: 18 }, { wch: 16 }, { wch: 16 }, { wch: 20 }
                ];
                XLSX.utils.book_append_sheet(wb, ws1, "Accounting Statement");

                const aoa2 = [
                    ["TMC Diagnostic Center - Double-Entry Trial Balance (Cash-Basis)", periodLbl],
                    ["Scope", branchLabel],
                    ["Verification", tb.is_balanced ? "BALANCED (Total Debits = Total Credits)" : "UNBALANCED"],
                    [],
                    ["Code", "Account Name", "Type", "Normal Side", "Total Debit (Rs.)", "Total Credit (Rs.)", "Closing Balance (Rs.)", "Dr/Cr"],
                    ...(tb.accounts || []).map(a => [
                        a.code, a.name, a.type, a.normal, a.total_debit, a.total_credit, a.closing_balance, a.closing_side
                    ]),
                    ["TOTAL", "ALL ACCOUNTS", "", "", tb.total_debit, tb.total_credit, 0, tb.is_balanced ? "BALANCED" : "DIFF"]
                ];
                const ws2 = XLSX.utils.aoa_to_sheet(aoa2);
                ws2["!cols"] = [
                    { wch: 8 }, { wch: 32 }, { wch: 12 }, { wch: 12 }, { wch: 18 }, { wch: 18 }, { wch: 20 }, { wch: 10 }
                ];
                XLSX.utils.book_append_sheet(wb, ws2, "Trial Balance");

                const scopeTag = acctBranchId ? `_Branch${acctBranchId}` : "_Consolidated";
                XLSX.writeFile(wb, `TMC_Accounting_Statement_${getRangeFileTag(data)}${scopeTag}.xlsx`);
            })
            .finally(() => $btn.prop("disabled", false));
    });

    // Filtered Statement Export -> Landscape A4 PDF
    $("#btnExportLedgerPdf").on("click", function () {
        if (!window.jspdf || !window.jspdf.jsPDF) {
            if (typeof showToastMessage === "function") showToastMessage("error", "PDF library not loaded.");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        const origHtml = $btn.html();
        $btn.html('<span class="spinner-border spinner-border-sm me-1"></span>PDF...');

        loadAccountingLedger(false)
            .then(data => {
                if (!data) return;
                const { jsPDF } = window.jspdf;
                const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
                const pw = doc.internal.pageSize.getWidth();
                const ph = doc.internal.pageSize.getHeight();
                const marginX = 10;
                const usableW = pw - marginX * 2;
                const s = data.summary || {};
                const tb = data.trial_balance || {};
                const periodLbl = data.period_label || data.month_label || "";
                const openDate = data.from_date || `${data.month}-01`;
                const branchLabel = getAcctBranchLabel();
                const stamp = getGeneratedStamp();
                const bookLabel = acctMode === "CASH" ? "Cash Book (1010)" : (acctMode === "ONLINE" ? "Bank / Online (1020)" : "All Accounts (Combined)");
                const granLabel = acctGranularity === "DAILY" ? "Daily Branch Totals" : "Detailed Entries";

                function drawLedgerHeader(sub) {
                    doc.setFillColor(2, 26, 113);
                    doc.rect(0, 0, pw, 20, "F");
                    doc.setTextColor(255, 255, 255);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(12.5);
                    doc.text(`TMC Diagnostic Center - Accounting Statement (${periodLbl})`, marginX, 8.8);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(8);
                    doc.text(`Scope: ${branchLabel}  |  ${sub}`, marginX, 15.2);
                    doc.text(`Generated: ${stamp}`, pw - marginX, 15.2, { align: "right" });
                }

                const openBal = Number(s.statement_opening_balance ?? data.opening_balance ?? 0);
                const openModeLbl = data.opening_mode === "ZERO" ? "Starts Rs. 0" : "Carry Forward";
                drawLedgerHeader(`${bookLabel}  |  ${granLabel}  |  Cash-Basis (${openModeLbl})`);

                const cards = [
                    { t: "OPENING BALANCE", v: fmtRs(openBal), sub: `From ${openDate} (${openModeLbl})`, c: [71, 85, 105] },
                    { t: "TOTAL CREDITS (IN)", v: fmtRs(s.statement_total_credits), sub: `${bookLabel}`, c: [5, 150, 105] },
                    { t: "TOTAL DEBITS (OUT)", v: fmtRs(s.statement_total_debits), sub: `${granLabel}`, c: [220, 38, 38] },
                    { t: "CLOSING BALANCE", v: fmtRs(s.statement_closing_balance), sub: `Combined Net: ${fmtRs(s.combined_closing)}`, c: [2, 26, 113] }
                ];
                const gap = 3;
                const boxW = (usableW - gap * 3) / 4;
                cards.forEach((b, i) => {
                    const bx = marginX + i * (boxW + gap);
                    const by = 24;
                    doc.setFillColor(248, 250, 252);
                    doc.setDrawColor(226, 232, 240);
                    doc.roundedRect(bx, by, boxW, 17, 2, 2, "FD");
                    doc.setFillColor(...b.c);
                    doc.rect(bx, by, 1.8, 17, "F");
                    doc.setTextColor(100, 116, 139);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(6.8);
                    doc.text(b.t, bx + 4, by + 4.8);
                    doc.setTextColor(15, 23, 42);
                    doc.setFontSize(10.2);
                    doc.text(b.v, bx + 4, by + 10.6);
                    doc.setTextColor(100, 116, 139);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(6.8);
                    doc.text(b.sub, bx + 4, by + 15);
                });

                const stmtRows = getFilteredStatementRows();
                const stmtBody = [
                    [openDate, "OPEN", "All", "Opening Balance", `Start of ${periodLbl}`, "-", "-", "-", fmtNum(openBal)],
                    ...stmtRows.map(r => [
                        r.date_label,
                        r.ref_no,
                        r.branch_short,
                        r.category,
                        r.particulars,
                        r.payment_method,
                        r.debit > 0 ? fmtNum(r.debit) : "-",
                        r.credit > 0 ? fmtNum(r.credit) : "-",
                        fmtNum(r.running_balance)
                    ])
                ];

                doc.autoTable({
                    startY: 45,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date", "Ref #", "Branch", "Category", "Particulars", "Mode", "Debit (OUT)", "Credit (IN)", "Balance"]],
                    body: stmtBody,
                    foot: [[
                        "CLOSING", "", "", "", `Closing Balance (${stmtRows.length} entries)`, "",
                        fmtNum(s.statement_total_debits), fmtNum(s.statement_total_credits), fmtNum(s.statement_closing_balance)
                    ]],
                    theme: "grid",
                    headStyles: { fillColor: [2, 26, 113], textColor: [255, 255, 255], fontSize: 7.2 },
                    footStyles: { fillColor: [238, 242, 255], textColor: [15, 23, 42], fontStyle: "bold", fontSize: 7.3 },
                    styles: { font: "helvetica", fontSize: 7, cellPadding: 1.7, valign: "middle" },
                    columnStyles: {
                        0: { cellWidth: 23 },
                        1: { cellWidth: 26 },
                        2: { cellWidth: 24 },
                        3: { cellWidth: 32 },
                        4: { cellWidth: 79 },
                        5: { cellWidth: 21, halign: "center" },
                        6: { cellWidth: 23, halign: "right" },
                        7: { cellWidth: 23, halign: "right" },
                        8: { cellWidth: 26, halign: "right", fontStyle: "bold" }
                    }
                });

                doc.addPage("a4", "landscape");
                drawLedgerHeader("Double-Entry Trial Balance (Cash-Basis Verification)");
                const accts = tb.accounts || [];
                doc.autoTable({
                    startY: 25,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Code", "Account Name", "Type", "Postings", "Total Debit (Dr Rs.)", "Total Credit (Cr Rs.)", "Closing Balance (Rs.)"]],
                    body: accts.map(a => [
                        a.code,
                        a.name,
                        a.type,
                        String(a.txn_count),
                        a.total_debit > 0 ? fmtNum(a.total_debit) : "-",
                        a.total_credit > 0 ? fmtNum(a.total_credit) : "-",
                        `${fmtNum(a.closing_balance)} ${a.closing_side}`
                    ]),
                    foot: [[
                        "TOTAL", "TRIAL BALANCE VERIFICATION", "", "",
                        fmtNum(tb.total_debit), fmtNum(tb.total_credit),
                        tb.is_balanced ? "BALANCED (Dr = Cr)" : "CHECK"
                    ]],
                    theme: "grid",
                    headStyles: { fillColor: [15, 23, 42], textColor: [255, 255, 255], fontSize: 8 },
                    footStyles: { fillColor: [209, 250, 229], textColor: [6, 95, 70], fontStyle: "bold", fontSize: 8 },
                    styles: { font: "helvetica", fontSize: 8, cellPadding: 2.2 },
                    columnStyles: {
                        0: { cellWidth: 18, fontStyle: "bold" },
                        1: { cellWidth: 92 },
                        2: { cellWidth: 28 },
                        3: { cellWidth: 22, halign: "center" },
                        4: { cellWidth: 38, halign: "right" },
                        5: { cellWidth: 38, halign: "right" },
                        6: { cellWidth: 41, halign: "right", fontStyle: "bold" }
                    }
                });

                const totalPages = doc.internal.getNumberOfPages();
                for (let i = 1; i <= totalPages; i++) {
                    doc.setPage(i);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(7.6);
                    doc.setTextColor(110, 110, 110);
                    doc.text(`TMC Diagnostic Center - Accounting Statement & Double-Entry Ledger (${periodLbl} | ${branchLabel})`, marginX, ph - 5.5);
                    doc.text(`Page ${i} of ${totalPages}`, pw - marginX, ph - 5.5, { align: "right" });
                }

                const scopeTag = acctBranchId ? `_Branch${acctBranchId}` : "_Consolidated";
                doc.save(`TMC_Accounting_Statement_${getRangeFileTag(data)}${scopeTag}.pdf`);
            })
            .catch(err => {
                console.error("Ledger PDF failed:", err);
                if (typeof showToastMessage === "function") showToastMessage("error", "Failed to build accounting PDF.");
            })
            .finally(() => {
                $btn.prop("disabled", false).html(origHtml);
            });
    });

    // =====================================================
    // TOTAL ACCOUNTING REPORT EXPORTS (COMPLETE ACCOUNTANT BINDER)
    // =====================================================
    function fetchTotalAccountingReport() {
        const month = (finData && finData.month) || $("#finMonthPicker").val() || getDefaultLabMonth();
        const fromDate = $("#acctFromDate").val() || "";
        const toDate = $("#acctToDate").val() || "";
        const branchId = acctBranchId || "";
        return axios.get("/admin/api/financials/total-accounting-report", {
            params: {
                month,
                from_date: fromDate,
                to_date: toDate,
                branch_id: branchId,
                granularity: acctGranularity,
                opening_mode: acctOpeningMode
            }
        }).then(res => res.data);
    }

    $("#btnExportTotalAcctExcel").on("click", function () {
        if (typeof XLSX === "undefined") {
            if (typeof showToastMessage === "function") showToastMessage("error", "Excel library not loaded.");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        const origHtml = $btn.html();
        $btn.html('<span class="spinner-border spinner-border-sm me-1"></span>Excel...');

        fetchTotalAccountingReport()
            .then(rep => {
                if (!rep) return;
                const wb = XLSX.utils.book_new();
                const s = rep.summary || {};
                const inc = rep.income_statement || {};
                const bm = rep.billing_memo || {};
                const tb = rep.trial_balance || {};
                const custody = rep.cash_custody || {};
                const ib = rep.inter_branch_summary || {};
                const flags = rep.audit_flags || [];
                const periodLbl = rep.period_label || "";
                const openDate = rep.from_date || "";
                const openModeLbl = rep.opening_mode === "ZERO" ? "Reset Rs. 0" : "Carry Forward";

                // Sheet 1: Summary, Cash-Basis P&L, Billing Memo & Branch Breakdown
                const s1Rows = [
                    ["TMC DIAGNOSTIC CENTER - COMPLETE ACCOUNTING REPORT", periodLbl],
                    ["Branch Scope", rep.branch_label],
                    ["Opening Balance Mode", openModeLbl],
                    ["Grouping", rep.granularity === "DAILY" ? "Daily Branch Totals" : "Detailed Entries"],
                    ["Trial Balance Status", tb.is_balanced ? "BALANCED (Dr = Cr)" : "CHECK"],
                    ["Data As Of", getGeneratedStamp()],
                    [],
                    ["OPENING BALANCES", "Cash (Rs.)", "Bank / Online (Rs.)", "Combined (Rs.)"],
                    [`Balance Carried Forward (Before ${openDate})`, s.opening_cash || 0, s.opening_online || 0, s.opening_combined || 0],
                    [],
                    ["CASH-BASIS INCOME STATEMENT (PERIOD P&L)", "Cash (Rs.)", "Bank / Online (Rs.)", "Total (Rs.)"],
                    ["Initial Booking Collections", inc.initial_cash, inc.initial_online, (inc.initial_cash || 0) + (inc.initial_online || 0)],
                    ["Due Clearance Collections", inc.due_clearance_cash, inc.due_clearance_online, (inc.due_clearance_cash || 0) + (inc.due_clearance_online || 0)],
                    ["Transfer Held Collections", inc.transfer_held_cash, inc.transfer_held_online, (inc.transfer_held_cash || 0) + (inc.transfer_held_online || 0)],
                    ["Total Branch Patient Receipts", (inc.initial_cash || 0) + (inc.due_clearance_cash || 0) + (inc.transfer_held_cash || 0), (inc.initial_online || 0) + (inc.due_clearance_online || 0) + (inc.transfer_held_online || 0), inc.branch_total_revenue],
                    ["Admin / Head-Office Cash-Ins", inc.hq_cash_in_cash, inc.hq_cash_in_online, inc.hq_cash_in_total],
                    ["Cash Drawer Overages", inc.drawer_overages, 0, inc.drawer_overages],
                    ["TOTAL GROSS RECEIPTS (INFLOWS)", s.cash_in, s.online_in, inc.gross_receipts],
                    [],
                    ["Branch Operating Expenses", "-", "-", inc.branch_op_expenses],
                    ["Referral Commissions & Shares", "-", "-", inc.referral_commissions],
                    ["Patient Refunds Paid", "-", "-", inc.patient_refunds],
                    ["Total Branch Outflows (Cash vs Online)", inc.branch_cash_expenses, inc.branch_online_expenses, inc.branch_total_expenses],
                    ["Admin / HQ Expenses & Payroll", inc.hq_expenses_cash, inc.hq_expenses_online, inc.hq_expenses_total],
                    ["Cash Drawer Shortages", inc.drawer_shortages, 0, inc.drawer_shortages],
                    ["TOTAL GROSS PAYMENTS (OUTFLOWS)", s.cash_out, s.online_out, inc.gross_payments],
                    ["PERIOD NET SURPLUS / (DEFICIT)", s.cash_period_net, s.online_period_net, inc.net_surplus_deficit],
                    ["CLOSING BALANCE (OPENING + PERIOD NET)", s.cash_closing, s.online_closing, s.combined_closing],
                    [],
                    ["CASH CUSTODY & INTER-BRANCH SUMMARY", "Amount (Rs.)"],
                    ["Cash Handed In to HQ (Received Envelopes)", custody.envelopes_received_cash || 0],
                    ["Cash Still Pending in Branch Envelopes", custody.envelopes_pending_cash || 0],
                    ["Pending Inter-Branch IOUs (Who Owes Whom)", ib.pending_total || 0],
                    ["Audit & Control Flags Count", flags.length],
                    [],
                    ["BILLING, DISCOUNTS & RECEIVABLES AUDIT MEMO", "Value"],
                    ["Patient Bookings Count", bm.bookings_count],
                    ["Gross Billed Amount (Rs.)", bm.gross_billed],
                    ["Patient Discounts Granted (Rs.)", bm.patient_discounts],
                    ["Net Billable Revenue (Rs.)", bm.net_billable],
                    ["Uncollected Open Dues (Rs.)", bm.open_dues],
                    ["Collection Efficiency (%)", bm.collection_efficiency_pct],
                    ["Average Ticket Size (Rs.)", bm.avg_ticket_size],
                    [],
                    ["BRANCH-WISE SUMMARY", "Cash In", "Online In", "Total In", "Cash Out", "Online Out", "Total Out", "Drawer Adj", "Net Cash", "Net Online", "Combined Net", "Envelopes"],
                    ...(rep.branch_summary || []).map(b => [
                        b.branch_name, b.cash_in, b.online_in, b.total_in,
                        b.cash_out, b.online_out, b.total_out, b.adjustments,
                        b.net_cash, b.net_online, b.combined_net, `${b.envelopes_received}/${b.envelopes_total}`
                    ])
                ];
                const ws1 = XLSX.utils.aoa_to_sheet(s1Rows);
                ws1["!cols"] = [{ wch: 42 }, { wch: 15 }, { wch: 16 }, { wch: 16 }, { wch: 14 }, { wch: 14 }, { wch: 14 }, { wch: 13 }, { wch: 15 }, { wch: 15 }, { wch: 16 }, { wch: 12 }];
                XLSX.utils.book_append_sheet(wb, ws1, "1_Summary_PnL");

                // Sheet 2: Trial Balance
                const ws2 = XLSX.utils.aoa_to_sheet([
                    ["DOUBLE-ENTRY TRIAL BALANCE", periodLbl, rep.branch_label],
                    [],
                    ["Code", "Account Name", "Type", "Normal", "Postings", "Total Debit (Dr Rs.)", "Total Credit (Cr Rs.)", "Closing Balance (Rs.)", "Side"],
                    ...(tb.accounts || []).map(a => [a.code, a.name, a.type, a.normal, a.txn_count, a.total_debit, a.total_credit, a.closing_balance, a.closing_side]),
                    ["TOTAL", "TRIAL BALANCE", "", "", "", tb.total_debit, tb.total_credit, 0, tb.is_balanced ? "BALANCED" : "DIFF"]
                ]);
                ws2["!cols"] = [{ wch: 8 }, { wch: 32 }, { wch: 11 }, { wch: 9 }, { wch: 10 }, { wch: 18 }, { wch: 18 }, { wch: 20 }, { wch: 10 }];
                XLSX.utils.book_append_sheet(wb, ws2, "2_Trial_Balance");

                function makeBookSheet(bookObj, title) {
                    const ob = Number(bookObj.opening_balance || 0);
                    return [
                        [title, periodLbl, rep.branch_label],
                        [],
                        ["Date", "Ref #", "Branch", "Category", "Particulars", "Mode", "Recorded By", "Debit (OUT Rs.)", "Credit (IN Rs.)", "Balance (Rs.)"],
                        [openDate, "OPEN", "All", "Opening Balance", `Start of ${periodLbl} (${openModeLbl})`, "-", "-", 0, 0, ob],
                        ...(bookObj.rows || []).map(r => [r.date_label, r.ref_no, r.branch_short, r.category, r.particulars, r.payment_method, r.recorded_by, r.debit, r.credit, r.running_balance]),
                        ["CLOSING", "", "", "Closing Balance", `${(bookObj.rows || []).length} entries`, "", "", bookObj.total_debits, bookObj.total_credits, bookObj.closing_balance]
                    ];
                }
                const bookCols = [{ wch: 13 }, { wch: 18 }, { wch: 18 }, { wch: 24 }, { wch: 44 }, { wch: 13 }, { wch: 18 }, { wch: 15 }, { wch: 15 }, { wch: 17 }];

                const ws3 = XLSX.utils.aoa_to_sheet(makeBookSheet(rep.cash_book || {}, "CASH BOOK STATEMENT (1010 CASH-IN-HAND)"));
                ws3["!cols"] = bookCols;
                XLSX.utils.book_append_sheet(wb, ws3, "3_Cash_Book_1010");

                const ws4 = XLSX.utils.aoa_to_sheet(makeBookSheet(rep.bank_book || {}, "BANK & ONLINE STATEMENT (1020)"));
                ws4["!cols"] = bookCols;
                XLSX.utils.book_append_sheet(wb, ws4, "4_Bank_Book_1020");

                const ws5 = XLSX.utils.aoa_to_sheet(makeBookSheet(rep.combined_statement || {}, "COMBINED ACCOUNTING STATEMENT"));
                ws5["!cols"] = bookCols;
                XLSX.utils.book_append_sheet(wb, ws5, "5_Combined_Statement");

                // Sheet 6: Category-Wise Expense Schedule
                const ws6 = XLSX.utils.aoa_to_sheet([
                    ["CATEGORY-WISE EXPENDITURE SCHEDULE", periodLbl, rep.branch_label],
                    [],
                    ["Scope", "Category / Expense Head", "Entries", "Cash (Rs.)", "Bank / Online (Rs.)", "Total (Rs.)", "% Share"],
                    ...(rep.expense_schedule || []).map(x => [x.scope_type, x.category, x.count, x.cash_amount, x.online_amount, x.total_amount, x.pct_of_total])
                ]);
                ws6["!cols"] = [{ wch: 14 }, { wch: 30 }, { wch: 9 }, { wch: 15 }, { wch: 17 }, { wch: 16 }, { wch: 10 }];
                XLSX.utils.book_append_sheet(wb, ws6, "6_Expense_Schedule");

                // Sheet 7: Branch Expenses Register
                const ws7 = XLSX.utils.aoa_to_sheet([
                    ["BRANCH OPERATING EXPENSES REGISTER", periodLbl],
                    [],
                    ["Date", "Time", "Ref #", "Branch", "Expense Head", "Paid To", "Method", "Description", "Recorded By", "Amount (Rs.)"],
                    ...(rep.branch_expenses_register || []).map(x => [x.date_label, x.time_label, x.ref_no, x.branch_short, x.expense_head, x.paid_to, x.payment_method, x.description, x.recorded_by, x.amount])
                ]);
                ws7["!cols"] = [{ wch: 13 }, { wch: 11 }, { wch: 12 }, { wch: 18 }, { wch: 22 }, { wch: 20 }, { wch: 12 }, { wch: 34 }, { wch: 18 }, { wch: 15 }];
                XLSX.utils.book_append_sheet(wb, ws7, "7_Branch_Expenses");

                // Sheet 8: HQ Entries Register
                const ws8 = XLSX.utils.aoa_to_sheet([
                    ["ADMIN HEAD-OFFICE ENTRIES REGISTER", periodLbl],
                    [],
                    ["Date", "Ref #", "Type", "Direction", "Category", "Branch Scope", "Method", "Description", "Recorded By", "Amount (Rs.)"],
                    ...(rep.hq_entries_register || []).map(x => [x.date_label, x.ref_no, x.entry_type, x.entry_type_code === "CASH_IN" ? "IN" : "OUT", x.category, x.branch_name, x.payment_method, x.description, x.recorded_by, x.amount])
                ]);
                ws8["!cols"] = [{ wch: 13 }, { wch: 13 }, { wch: 11 }, { wch: 10 }, { wch: 24 }, { wch: 18 }, { wch: 14 }, { wch: 36 }, { wch: 18 }, { wch: 15 }];
                XLSX.utils.book_append_sheet(wb, ws8, "8_HQ_Entries");

                // Sheet 9: Daily Reconciliations Register
                const ws9 = XLSX.utils.aoa_to_sheet([
                    ["DAILY CASH ENVELOPES & RECONCILIATIONS", periodLbl],
                    [],
                    ["Date", "Branch", "Cash In (Rs.)", "Cash Out (Rs.)", "System Net (Rs.)", "Adjustment (+/-)", "Actual Net Cash (Rs.)", "Online In (Rs.)", "Note", "Custody Status", "Received At", "Received By"],
                    ...(rep.reconciliations_register || []).map(x => [x.date_label, x.branch_short, x.cash_in, x.cash_out, x.system_net_cash, x.adjustment_amount, x.actual_net_cash, x.online_in, x.adjustment_note, x.custody_status || (x.envelope_received ? "Handed In to HQ" : "Pending at Branch"), x.envelope_received_at, x.envelope_received_by])
                ]);
                ws9["!cols"] = [{ wch: 13 }, { wch: 18 }, { wch: 14 }, { wch: 14 }, { wch: 15 }, { wch: 15 }, { wch: 17 }, { wch: 14 }, { wch: 26 }, { wch: 20 }, { wch: 20 }, { wch: 16 }];
                XLSX.utils.book_append_sheet(wb, ws9, "9_Reconciliations");

                // Sheet 10: Non-Cash (Online & Card) Audit Register
                const ws10 = XLSX.utils.aoa_to_sheet([
                    ["ONLINE & CARD PATIENT RECEIPTS REGISTER (Lab Day: 08:00 AM - 04:00 AM+1 PKT)", periodLbl],
                    [],
                    ["Date", "Payment Time", "Ref #", "Booking #", "MR No", "Patient", "Tests", "Branch", "Mode", "Txn Type", "Collected By", "Amount (Rs.)", "Status"],
                    ...(rep.online_receipts_register || []).map(x => [x.date_label, x.payment_time, x.ref_no, x.booking_ref, x.mr_no, x.patient_name, x.tests_summary, x.branch_short, x.payment_type, x.transaction_type, x.collected_by, x.amount, x.is_refunded ? "Refunded" : "Active"])
                ]);
                ws10["!cols"] = [{ wch: 13 }, { wch: 20 }, { wch: 11 }, { wch: 11 }, { wch: 14 }, { wch: 22 }, { wch: 28 }, { wch: 18 }, { wch: 11 }, { wch: 15 }, { wch: 18 }, { wch: 14 }, { wch: 11 }];
                XLSX.utils.book_append_sheet(wb, ws10, "10_Online_Receipts");

                // Sheet 11: General Ledger
                const glRows = [["GENERAL LEDGER - ALL DOUBLE-ENTRY ACCOUNT POSTINGS", periodLbl], [], ["Acct Code", "Account Name", "Date", "Ref #", "Branch", "Contra Account", "Particulars", "Mode", "Debit (Rs.)", "Credit (Rs.)", "Running Balance (Rs.)", "Side"]];
                Object.values(rep.account_ledgers || {}).forEach(acc => {
                    (acc.entries || []).forEach(e => {
                        glRows.push([acc.code, acc.name, e.date_label, e.ref_no, e.branch_short, e.contra_account, e.particulars, e.payment_method, e.debit, e.credit, e.running_balance, e.running_side]);
                    });
                });
                const ws11 = XLSX.utils.aoa_to_sheet(glRows);
                ws11["!cols"] = [{ wch: 10 }, { wch: 28 }, { wch: 13 }, { wch: 20 }, { wch: 16 }, { wch: 28 }, { wch: 38 }, { wch: 12 }, { wch: 14 }, { wch: 14 }, { wch: 17 }, { wch: 7 }];
                XLSX.utils.book_append_sheet(wb, ws11, "11_General_Ledger");

                // Sheet 12: Inter-Branch IOUs, Pending Envelopes, Voided Vouchers & Audit Controls
                const voidList = rep.voided_vouchers || [];
                const s12Rows = [
                    ["INTER-BRANCH RECEIVABLES / PAYABLES (WHO OWES WHOM)", periodLbl],
                    ["Net Pairwise IOUs (Rs.)", ib.net_total ?? ib.pending_total ?? 0, "Gross Open Items (Rs.)", ib.pending_total ?? 0],
                    [],
                    ["Branch Owes (From)", "Owed To Branch (To)", "Open Cases", "Net Amount Owed (Rs.)"],
                    ...(ib.pairwise_balances || []).map(p => [p.from_branch, p.to_branch, p.count, p.amount]),
                    [],
                    ["ITEMIZED INTER-BRANCH SETTLEMENTS"],
                    ["Date", "Type", "Booking", "Patient", "Branch Owes", "Owed To", "Amount (Rs.)", "Status", "Description"],
                    ...(ib.items || []).map(x => [x.date_label, x.entry_type, x.booking_ref, x.patient_name, x.from_branch, x.to_branch, x.amount, x.status, x.description]),
                    [],
                    ["CASH CUSTODY SPLIT & PENDING ENVELOPES"],
                    ["HQ Implied Vault Cash (Rs.)", custody.hq_implied_vault_cash ?? 0, "Pending Branch Envelopes (Rs.)", custody.envelopes_pending_cash ?? 0, "Branch Float / Deficit (Rs.)", custody.envelopes_deficit_cash ?? 0],
                    ["Date", "Branch", "Cash in Envelope (Rs.)", "Custody Status"],
                    ...(custody.pending_envelopes || []).map(e => [e.date_label, e.branch_short, e.actual_net_cash, e.custody_status || "Pending at Branch"]),
                    [],
                    ["VOIDED / DELETED VOUCHERS REGISTER"],
                    ["Ref #", "Date", "Branch", "Category", "Amount (Rs.)", "Reason / Detail"],
                    ...(voidList.length ? voidList.map(v => [v.ref_no, v.date_label, v.branch_short, v.category, v.amount, v.detail]) : [["-", "-", "-", "No deleted vouchers in this period", 0, "-"]]),
                    [],
                    ["AUDIT CONTROLS & SEGREGATION-OF-DUTIES FLAGS"],
                    ["Severity", "Flag Category", "Ref #", "Date", "Branch", "Amount (Rs.)", "Detail"],
                    ...(flags || []).map(f => [f.severity.toUpperCase(), f.category, f.ref_no, f.date_label, f.branch_short, f.amount, f.detail])
                ];
                const ws12 = XLSX.utils.aoa_to_sheet(s12Rows);
                ws12["!cols"] = [{ wch: 22 }, { wch: 24 }, { wch: 14 }, { wch: 22 }, { wch: 18 }, { wch: 16 }, { wch: 52 }, { wch: 11 }, { wch: 42 }];
                XLSX.utils.book_append_sheet(wb, ws12, "12_InterBranch_Audit");

                const scopeTag = acctBranchId ? `_Branch${acctBranchId}` : "_Consolidated";
                XLSX.writeFile(wb, `TMC_Total_Accounting_Pack_${getRangeFileTag(rep)}${scopeTag}.xlsx`);
            })
            .catch(err => {
                console.error("Total Accounting Excel failed:", err);
                if (typeof showToastMessage === "function") showToastMessage("error", "Failed to build Total Accounting Excel.");
            })
            .finally(() => $btn.prop("disabled", false).html(origHtml));
    });

    $("#btnExportTotalAcctPdf").on("click", function () {
        if (!window.jspdf || !window.jspdf.jsPDF) {
            if (typeof showToastMessage === "function") showToastMessage("error", "PDF library not loaded.");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        const origHtml = $btn.html();
        $btn.html('<span class="spinner-border spinner-border-sm me-1"></span>Building Report...');

        fetchTotalAccountingReport()
            .then(rep => {
                if (!rep) return;
                const { jsPDF } = window.jspdf;
                const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
                const pw = doc.internal.pageSize.getWidth();
                const ph = doc.internal.pageSize.getHeight();
                const marginX = 10;
                const usableW = pw - marginX * 2;
                const s = rep.summary || {};
                const inc = rep.income_statement || {};
                const bm = rep.billing_memo || {};
                const tb = rep.trial_balance || {};
                const custody = rep.cash_custody || {};
                const ib = rep.inter_branch_summary || {};
                const flags = rep.audit_flags || [];
                const cashBk = rep.cash_book || {};
                const bankBk = rep.bank_book || {};
                const periodLbl = rep.period_label || "";
                const openDate = rep.from_date || "";
                const openModeLbl = rep.opening_mode === "ZERO" ? "Starts Rs. 0" : "Carry Forward";
                const stamp = getGeneratedStamp();

                function drawTotalBanner(sectionTitle) {
                    doc.setFillColor(2, 26, 113);
                    doc.rect(0, 0, pw, 20, "F");
                    doc.setTextColor(255, 255, 255);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(12.5);
                    doc.text(`TMC Diagnostic Center - Complete Accounting Report (${periodLbl})`, marginX, 8.8);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(8);
                    doc.text(`Scope: ${rep.branch_label}  |  ${openModeLbl}  |  ${sectionTitle}`, marginX, 15.2);
                    doc.text(`Data As Of: ${stamp}`, pw - marginX, 15.2, { align: "right" });
                }

                function ensureSpace(minNeeded, sectionTitle) {
                    const curY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 30) + 9;
                    if (curY > ph - minNeeded) {
                        doc.addPage("a4", "landscape");
                        drawTotalBanner(sectionTitle);
                        return 25;
                    }
                    doc.setTextColor(2, 26, 113);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(9.5);
                    doc.text(sectionTitle, marginX, curY);
                    return curY + 3;
                }

                // -----------------------------------------------------
                // PAGE 1: EXECUTIVE SUMMARY + CASH-BASIS P&L + BRANCH & BILLING MEMO
                // -----------------------------------------------------
                drawTotalBanner("Section 1: Cash-Basis Operating & Cash Flow Summary, Branch Summary & Custody Audit");

                const ibNetTot = Number(ib.net_total ?? ib.pending_total ?? 0);
                const hqVaultCash = Number(custody.hq_implied_vault_cash ?? (Number(cashBk.closing_balance || 0) - Number(custody.envelopes_pending_cash || 0)));
                const kpiBoxes = [
                    { t: "OPENING BALANCE", v: fmtRs(s.opening_combined || 0), sub: `Cash: ${fmtRs(s.opening_cash)} | Bank: ${fmtRs(s.opening_online)}`, c: [71, 85, 105] },
                    { t: "PERIOD RECEIPTS (IN)", v: fmtRs(inc.gross_receipts), sub: `Cash: ${fmtRs(s.cash_in)} | Bank: ${fmtRs(s.online_in)}`, c: [5, 150, 105] },
                    { t: "PERIOD PAYMENTS (OUT)", v: fmtRs(inc.gross_payments), sub: `Cash: ${fmtRs(s.cash_out)} | Bank: ${fmtRs(s.online_out)}`, c: [220, 38, 38] },
                    { t: "PERIOD NET CASH FLOW", v: fmtRs(inc.net_surplus_deficit), sub: `Margin: ${inc.profit_margin_pct}% | Exp Ratio: ${inc.expense_ratio_pct}%`, c: [2, 26, 113] },
                    { t: "CLOSING CASH & BANK", v: `${fmtRs(cashBk.closing_balance)} / ${fmtRs(bankBk.closing_balance)}`, sub: `Pend Env: ${fmtRs(custody.envelopes_pending_cash)} | Net IOUs: ${fmtRs(ibNetTot)}`, c: [2, 132, 199] }
                ];
                const gap = 3;
                const boxW = (usableW - gap * 4) / 5;
                kpiBoxes.forEach((b, idx) => {
                    const bx = marginX + idx * (boxW + gap);
                    const by = 24;
                    doc.setFillColor(248, 250, 252);
                    doc.setDrawColor(226, 232, 240);
                    doc.roundedRect(bx, by, boxW, 18, 2, 2, "FD");
                    doc.setFillColor(...b.c);
                    doc.rect(bx, by, 1.8, 18, "F");
                    doc.setTextColor(100, 116, 139);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(6.5);
                    doc.text(b.t, bx + 3.5, by + 4.8);
                    doc.setTextColor(15, 23, 42);
                    doc.setFontSize(9.2);
                    doc.text(b.v, bx + 3.5, by + 10.8);
                    doc.setTextColor(100, 116, 139);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(6.2);
                    doc.text(b.sub, bx + 3.5, by + 15.6);
                });

                const pnlTableBody = [
                    [{ content: `OPENING BALANCE (${openModeLbl})`, styles: { fontStyle: "bold", fillColor: [241, 245, 249] } }, fmtNum(s.opening_cash || 0), fmtNum(s.opening_online || 0), { content: fmtNum(s.opening_combined || 0), styles: { fontStyle: "bold", fillColor: [241, 245, 249] } }],
                    [{ content: "RECEIPTS & INFLOWS (CASH-BASIS)", colSpan: 4, styles: { fillColor: [241, 245, 249], fontStyle: "bold", textColor: [4, 120, 87], fontSize: 7.4 } }],
                    ["Initial Booking Collections", fmtNum(inc.initial_cash), fmtNum(inc.initial_online), fmtNum((inc.initial_cash || 0) + (inc.initial_online || 0))],
                    ["Due Clearance Collections", fmtNum(inc.due_clearance_cash), fmtNum(inc.due_clearance_online), fmtNum((inc.due_clearance_cash || 0) + (inc.due_clearance_online || 0))],
                    ["Inter-Branch Held Cash (Liability)", fmtNum(inc.transfer_held_cash), fmtNum(inc.transfer_held_online), fmtNum((inc.transfer_held_cash || 0) + (inc.transfer_held_online || 0))],
                    ["Admin / Head-Office Cash-Ins", fmtNum(inc.hq_cash_in_cash), fmtNum(inc.hq_cash_in_online), fmtNum(inc.hq_cash_in_total)],
                    ["Cash Drawer Overages", fmtNum(inc.drawer_overages), "-", fmtNum(inc.drawer_overages)],
                    [{ content: "TOTAL GROSS RECEIPTS", styles: { fontStyle: "bold", fillColor: [248, 250, 252] } }, fmtNum(s.cash_in), fmtNum(s.online_in), { content: fmtNum(inc.gross_receipts), styles: { fontStyle: "bold", fillColor: [248, 250, 252] } }],
                    [{ content: "PAYMENTS & OUTFLOWS (CASH-BASIS)", colSpan: 4, styles: { fillColor: [241, 245, 249], fontStyle: "bold", textColor: [185, 28, 28], fontSize: 7.4 } }],
                    ["Branch Operating Expenses", "-", "-", fmtNum(inc.branch_op_expenses)],
                    ["Referral Commissions & Shares", "-", "-", fmtNum(inc.referral_commissions)],
                    ["Employee Advances Receivable (Asset)", "-", "-", fmtNum(inc.employee_advances || 0)],
                    ["Less: Patient Refunds (Contra-Rev)", "-", "-", fmtNum(inc.patient_refunds)],
                    ["Branch Total Outflows (Cash vs Bank)", fmtNum(inc.branch_cash_expenses), fmtNum(inc.branch_online_expenses), fmtNum(inc.branch_total_expenses)],
                    ["Admin / Head-Office Expenses & Payroll", fmtNum(inc.hq_expenses_cash), fmtNum(inc.hq_expenses_online), fmtNum(inc.hq_expenses_total)],
                    ["Cash Drawer Shortages", fmtNum(inc.drawer_shortages), "-", fmtNum(inc.drawer_shortages)],
                    [{ content: "TOTAL GROSS PAYMENTS", styles: { fontStyle: "bold", fillColor: [248, 250, 252] } }, fmtNum(s.cash_out), fmtNum(s.online_out), { content: fmtNum(inc.gross_payments), styles: { fontStyle: "bold", fillColor: [248, 250, 252] } }],
                    [
                        { content: inc.net_surplus_deficit >= 0 ? "PERIOD NET SURPLUS" : "PERIOD NET DEFICIT", styles: { fontStyle: "bold", fillColor: [248, 250, 252] } },
                        { content: fmtNum(s.cash_period_net), styles: { fontStyle: "bold", fillColor: [248, 250, 252] } },
                        { content: fmtNum(s.online_period_net), styles: { fontStyle: "bold", fillColor: [248, 250, 252] } },
                        { content: fmtNum(inc.net_surplus_deficit), styles: { fontStyle: "bold", fillColor: [248, 250, 252] } }
                    ],
                    [
                        { content: "CLOSING BALANCE (OPEN + PERIOD NET)", styles: { fontStyle: "bold", fillColor: s.combined_closing >= 0 ? [209, 250, 229] : [254, 226, 226] } },
                        { content: fmtNum(s.cash_closing), styles: { fontStyle: "bold", fillColor: s.combined_closing >= 0 ? [209, 250, 229] : [254, 226, 226] } },
                        { content: fmtNum(s.online_closing), styles: { fontStyle: "bold", fillColor: s.combined_closing >= 0 ? [209, 250, 229] : [254, 226, 226] } },
                        { content: fmtNum(s.combined_closing), styles: { fontStyle: "bold", fillColor: s.combined_closing >= 0 ? [209, 250, 229] : [254, 226, 226] } }
                    ]
                ];

                doc.autoTable({
                    startY: 46,
                    margin: { left: marginX, right: pw - marginX - 152, bottom: 14 },
                    tableWidth: 152,
                    head: [["Cash-Basis Income Statement", "Cash (Rs.)", "Bank (Rs.)", "Total (Rs.)"]],
                    body: pnlTableBody,
                    theme: "grid",
                    headStyles: { fillColor: [2, 26, 113], textColor: [255, 255, 255], fontSize: 7.4 },
                    styles: { font: "helvetica", fontSize: 6.9, cellPadding: 1.5 },
                    columnStyles: {
                        0: { cellWidth: 74 },
                        1: { cellWidth: 26, halign: "right" },
                        2: { cellWidth: 26, halign: "right" },
                        3: { cellWidth: 26, halign: "right", fontStyle: "bold" }
                    }
                });

                const rightX = marginX + 156;
                const rightW = usableW - 156;
                const bsList = rep.branch_summary || [];
                doc.autoTable({
                    startY: 46,
                    margin: { left: rightX, right: marginX, bottom: 14 },
                    tableWidth: rightW,
                    head: [["Branch", "Total In", "Total Out", "Adj", "Net Cash", "Net Bank", "Combined", "Env."]],
                    body: bsList.length
                        ? bsList.map(b => [
                            b.branch_name, fmtNum(b.total_in), fmtNum(b.total_out), fmtNum(b.adjustments),
                            fmtNum(b.net_cash), fmtNum(b.net_online), fmtNum(b.combined_net),
                            `${b.envelopes_received}/${b.envelopes_total}`
                        ])
                        : [["No branch activity", "-", "-", "-", "-", "-", "-", "-"]],
                    theme: "grid",
                    headStyles: { fillColor: [15, 23, 42], textColor: [255, 255, 255], fontSize: 6.9 },
                    styles: { font: "helvetica", fontSize: 6.8, cellPadding: 1.55 },
                    columnStyles: {
                        0: { cellWidth: 26 },
                        1: { cellWidth: 16, halign: "right" },
                        2: { cellWidth: 16, halign: "right" },
                        3: { cellWidth: 12, halign: "right" },
                        4: { cellWidth: 15, halign: "right" },
                        5: { cellWidth: 14, halign: "right" },
                        6: { cellWidth: 15, halign: "right", fontStyle: "bold" },
                        7: { cellWidth: 7, halign: "center" }
                    }
                });

                const bmStartY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 80) + 5;
                doc.autoTable({
                    startY: bmStartY,
                    margin: { left: rightX, right: marginX, bottom: 14 },
                    tableWidth: rightW,
                    head: [["Billing, Receivables & Cash Custody Summary", "Value"]],
                    body: [
                        ["Total Bookings Created in Period", String(bm.bookings_count || 0)],
                        ["Gross Billed Test Charges", fmtRs(bm.gross_billed)],
                        ["Patient Discounts Granted", `${fmtRs(bm.patient_discounts)} (${bm.discount_rate_pct || 0}%)`],
                        ["Uncollected Open Patient Dues", fmtRs(bm.open_dues)],
                        ["Billing Settlement % (Billed - Dues)", `${bm.collection_efficiency_pct || 0}%`],
                        ["Period Cash Collection % (Receipts / Net)", `${bm.period_cash_collection_pct || 0}% (${fmtRs(bm.period_booking_receipts || 0)})`],
                        ["HQ Vault Cash (Closing - Pending Env.)", fmtRs(hqVaultCash)],
                        ["Cash Handed In to HQ (Received Env.)", `${fmtRs(custody.envelopes_received_cash || 0)} (${custody.envelopes_received_count || 0} env.)`],
                        ["Pending Branch Envelopes (In Transit)", `${fmtRs(custody.envelopes_pending_cash || 0)} (${custody.envelopes_pending_count || 0} env.)`],
                        ["Net Inter-Branch IOUs (Gross)", `${fmtRs(ibNetTot)} (Gross: ${fmtRs(ib.pending_total || 0)})`]
                    ],
                    theme: "striped",
                    headStyles: { fillColor: [30, 64, 175], textColor: [255, 255, 255], fontSize: 7.2 },
                    styles: { font: "helvetica", fontSize: 7, cellPadding: 1.55 },
                    columnStyles: { 0: { cellWidth: 74 }, 1: { cellWidth: rightW - 74, halign: "right", fontStyle: "bold" } }
                });

                // -----------------------------------------------------
                // PAGE 2: DOUBLE-ENTRY TRIAL BALANCE + CATEGORY EXPENSE SCHEDULE
                // -----------------------------------------------------
                doc.addPage("a4", "landscape");
                drawTotalBanner("Section 2: Double-Entry Trial Balance & Category-Wise Expense Schedule");
                const accts = tb.accounts || [];
                doc.autoTable({
                    startY: 25,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Code", "Account Name", "Type", "Normal", "Postings", "Total Debit (Dr Rs.)", "Total Credit (Cr Rs.)", "Period Net"]],
                    body: accts.map(a => [
                        a.code, a.name, a.type, a.normal, String(a.txn_count),
                        a.total_debit > 0 ? fmtNum(a.total_debit) : "-",
                        a.total_credit > 0 ? fmtNum(a.total_credit) : "-",
                        `${fmtNum(a.closing_balance)} ${a.closing_side}`
                    ]),
                    foot: [[
                        "TOTAL", "DOUBLE-ENTRY TRIAL BALANCE VERIFICATION", "", "", "",
                        fmtNum(tb.total_debit), fmtNum(tb.total_credit),
                        tb.is_balanced ? "BALANCED (Dr = Cr)" : "CHECK"
                    ]],
                    theme: "grid",
                    headStyles: { fillColor: [15, 23, 42], textColor: [255, 255, 255], fontSize: 7.5 },
                    footStyles: { fillColor: [209, 250, 229], textColor: [6, 95, 70], fontStyle: "bold", fontSize: 7.6 },
                    styles: { font: "helvetica", fontSize: 7.3, cellPadding: 1.8 },
                    columnStyles: {
                        0: { cellWidth: 16, fontStyle: "bold" },
                        1: { cellWidth: 82 },
                        2: { cellWidth: 24 },
                        3: { cellWidth: 18, halign: "center" },
                        4: { cellWidth: 20, halign: "center" },
                        5: { cellWidth: 38, halign: "right" },
                        6: { cellWidth: 38, halign: "right" },
                        7: { cellWidth: 41, halign: "right", fontStyle: "bold" }
                    }
                });

                const sched = rep.expense_schedule || [];
                const schedY = ensureSpace(55, "Category-Wise Expenditure Schedule (Branch + Head Office)");
                doc.autoTable({
                    startY: schedY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Scope", "Category / Expense Head", "Count", "Cash Paid (Rs.)", "Bank / Online Paid (Rs.)", "Total Expense (Rs.)", "% Share"]],
                    body: sched.length
                        ? sched.map(x => [x.scope_type, x.category, String(x.count), fmtNum(x.cash_amount), fmtNum(x.online_amount), fmtNum(x.total_amount), `${x.pct_of_total}%`])
                        : [["-", "No expenditure recorded in this period.", "0", "0", "0", "0", "0%"]],
                    theme: "grid",
                    headStyles: { fillColor: [185, 28, 28], textColor: [255, 255, 255], fontSize: 7.3 },
                    styles: { font: "helvetica", fontSize: 7.1, cellPadding: 1.7 },
                    columnStyles: {
                        0: { cellWidth: 28 },
                        1: { cellWidth: 88 },
                        2: { cellWidth: 18, halign: "center" },
                        3: { cellWidth: 36, halign: "right" },
                        4: { cellWidth: 39, halign: "right" },
                        5: { cellWidth: 40, halign: "right", fontStyle: "bold" },
                        6: { cellWidth: 28, halign: "right" }
                    }
                });

                // -----------------------------------------------------
                // SECTION 3: CASH BOOK (1010)
                // -----------------------------------------------------
                doc.addPage("a4", "landscape");
                drawTotalBanner(`Section 3: Cash Book Statement (1010 Cash-in-Hand) - Closing: ${fmtRs(cashBk.closing_balance)}`);
                const cashRows = cashBk.rows || [];
                doc.autoTable({
                    startY: 25,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date", "Ref #", "Branch", "Category", "Particulars", "Debit (OUT)", "Credit (IN)", "Cash Balance"]],
                    body: [
                        [openDate, "OPEN", "All", "Opening Balance", `Start of ${periodLbl} (${openModeLbl})`, "-", "-", fmtNum(cashBk.opening_balance || 0)],
                        ...cashRows.map(r => [
                            r.date_label, r.ref_no, r.branch_short, r.category, r.particulars,
                            r.debit > 0 ? fmtNum(r.debit) : "-", r.credit > 0 ? fmtNum(r.credit) : "-", fmtNum(r.running_balance)
                        ])
                    ],
                    foot: [["CLOSING", "", "", "", `Cash Book Closing Balance (${cashRows.length} entries)`, fmtNum(cashBk.total_debits), fmtNum(cashBk.total_credits), fmtNum(cashBk.closing_balance)]],
                    theme: "grid",
                    headStyles: { fillColor: [5, 150, 105], textColor: [255, 255, 255], fontSize: 7.2 },
                    footStyles: { fillColor: [209, 250, 229], textColor: [6, 95, 70], fontStyle: "bold", fontSize: 7.3 },
                    styles: { font: "helvetica", fontSize: 6.9, cellPadding: 1.6 },
                    columnStyles: {
                        0: { cellWidth: 23 }, 1: { cellWidth: 26 }, 2: { cellWidth: 24 }, 3: { cellWidth: 34 },
                        4: { cellWidth: 96 }, 5: { cellWidth: 23, halign: "right" }, 6: { cellWidth: 23, halign: "right" }, 7: { cellWidth: 28, halign: "right", fontStyle: "bold" }
                    }
                });

                // -----------------------------------------------------
                // SECTION 4: BANK & ONLINE STATEMENT (1020)
                // -----------------------------------------------------
                doc.addPage("a4", "landscape");
                drawTotalBanner(`Section 4: Bank & Online Statement (1020 Bank Accounts) - Closing: ${fmtRs(bankBk.closing_balance)}`);
                const bankRows = bankBk.rows || [];
                doc.autoTable({
                    startY: 25,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date", "Ref #", "Branch", "Category", "Particulars", "Mode", "Debit (OUT)", "Credit (IN)", "Bank Balance"]],
                    body: [
                        [openDate, "OPEN", "All", "Opening Balance", `Start of ${periodLbl} (${openModeLbl})`, "-", "-", "-", fmtNum(bankBk.opening_balance || 0)],
                        ...bankRows.map(r => [
                            r.date_label, r.ref_no, r.branch_short, r.category, r.particulars, r.payment_method,
                            r.debit > 0 ? fmtNum(r.debit) : "-", r.credit > 0 ? fmtNum(r.credit) : "-", fmtNum(r.running_balance)
                        ])
                    ],
                    foot: [["CLOSING", "", "", "", `Bank / Online Closing Balance (${bankRows.length} entries)`, "", fmtNum(bankBk.total_debits), fmtNum(bankBk.total_credits), fmtNum(bankBk.closing_balance)]],
                    theme: "grid",
                    headStyles: { fillColor: [8, 145, 178], textColor: [255, 255, 255], fontSize: 7.2 },
                    footStyles: { fillColor: [224, 242, 254], textColor: [12, 74, 110], fontStyle: "bold", fontSize: 7.3 },
                    styles: { font: "helvetica", fontSize: 6.9, cellPadding: 1.6 },
                    columnStyles: {
                        0: { cellWidth: 23 }, 1: { cellWidth: 25 }, 2: { cellWidth: 23 }, 3: { cellWidth: 32 },
                        4: { cellWidth: 80 }, 5: { cellWidth: 20, halign: "center" }, 6: { cellWidth: 23, halign: "right" }, 7: { cellWidth: 23, halign: "right" }, 8: { cellWidth: 28, halign: "right", fontStyle: "bold" }
                    }
                });

                // -----------------------------------------------------
                // SECTION 5: BRANCH EXPENSES REGISTER + HQ ENTRIES REGISTER
                // -----------------------------------------------------
                doc.addPage("a4", "landscape");
                drawTotalBanner("Section 5: Itemized Branch Expenses & Head-Office Entries");
                const brExps = rep.branch_expenses_register || [];
                doc.autoTable({
                    startY: 25,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date", "Ref #", "Branch", "Expense Head", "Paid To", "Mode", "Description", "Recorded By", "Amount (Rs.)"]],
                    body: brExps.length
                        ? brExps.map(x => [x.date_label, x.ref_no, x.branch_short, x.expense_head, x.paid_to, x.payment_method, x.description, x.recorded_by, fmtNum(x.amount)])
                        : [["-", "-", "-", "No branch expenses recorded in this period.", "-", "-", "-", "-", "0"]],
                    theme: "grid",
                    headStyles: { fillColor: [185, 28, 28], textColor: [255, 255, 255], fontSize: 7.1 },
                    styles: { font: "helvetica", fontSize: 6.9, cellPadding: 1.55 },
                    columnStyles: {
                        0: { cellWidth: 23 }, 1: { cellWidth: 19 }, 2: { cellWidth: 25 }, 3: { cellWidth: 36 },
                        4: { cellWidth: 32 }, 5: { cellWidth: 18, halign: "center" }, 6: { cellWidth: 68 }, 7: { cellWidth: 31 }, 8: { cellWidth: 25, halign: "right", fontStyle: "bold" }
                    }
                });

                const hqList = rep.hq_entries_register || [];
                const hqY = ensureSpace(50, `Admin Head-Office Expenses & Cash-Ins Register (${hqList.length} entries)`);
                doc.autoTable({
                    startY: hqY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date", "Ref #", "Direction", "Category", "Branch Scope", "Mode", "Description", "Recorded By", "Amount (Rs.)"]],
                    body: hqList.length
                        ? hqList.map(x => [x.date_label, x.ref_no, x.entry_type_code === "CASH_IN" ? "Cash-In (IN)" : "Expense (OUT)", x.category, x.branch_name, x.payment_method, x.description, x.recorded_by, fmtNum(x.amount)])
                        : [["-", "-", "-", "No Admin HQ entries recorded in this period.", "-", "-", "-", "-", "0"]],
                    theme: "grid",
                    headStyles: { fillColor: [30, 41, 59], textColor: [255, 255, 255], fontSize: 7.1 },
                    styles: { font: "helvetica", fontSize: 6.9, cellPadding: 1.55 },
                    columnStyles: {
                        0: { cellWidth: 23 }, 1: { cellWidth: 21 }, 2: { cellWidth: 24, halign: "center" }, 3: { cellWidth: 36 },
                        4: { cellWidth: 29 }, 5: { cellWidth: 20, halign: "center" }, 6: { cellWidth: 68 }, 7: { cellWidth: 31 }, 8: { cellWidth: 25, halign: "right", fontStyle: "bold" }
                    }
                });

                // -----------------------------------------------------
                // SECTION 6: RECONCILIATIONS + ONLINE AUDIT + INTER-BRANCH + AUDIT CONTROLS
                // -----------------------------------------------------
                const recY = ensureSpace(55, "Section 6: Daily Cash Envelope Reconciliations & Adjustments Register");
                const recs = rep.reconciliations_register || [];
                doc.autoTable({
                    startY: recY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date", "Branch", "Cash In", "Cash Out", "Expected Net", "Adj (+/-)", "Actual Cash", "Online In", "Note", "Envelope"]],
                    body: recs.length
                        ? recs.map(x => [
                            x.date_label, x.branch_short, fmtNum(x.cash_in), fmtNum(x.cash_out), fmtNum(x.system_net_cash),
                            x.adjustment_amount === 0 ? "-" : `${x.adjustment_amount > 0 ? "+" : ""}${fmtNum(x.adjustment_amount)}`,
                            fmtNum(x.actual_net_cash), fmtNum(x.online_in), x.adjustment_note,
                            x.custody_status || (x.envelope_received ? `Handed In (${x.envelope_received_by})` : "Pending at Branch")
                        ])
                        : [["-", "-", "-", "-", "No daily drawer records.", "-", "-", "-", "-", "-"]],
                    theme: "grid",
                    headStyles: { fillColor: [2, 26, 113], textColor: [255, 255, 255], fontSize: 7 },
                    styles: { font: "helvetica", fontSize: 6.8, cellPadding: 1.5 },
                    columnStyles: {
                        0: { cellWidth: 23 }, 1: { cellWidth: 24 }, 2: { cellWidth: 22, halign: "right" }, 3: { cellWidth: 22, halign: "right" },
                        4: { cellWidth: 23, halign: "right" }, 5: { cellWidth: 20, halign: "right" }, 6: { cellWidth: 23, halign: "right", fontStyle: "bold" },
                        7: { cellWidth: 22, halign: "right" }, 8: { cellWidth: 55 }, 9: { cellWidth: 43 }
                    }
                });

                const opList = rep.online_receipts_register || [];
                const opY = ensureSpace(55, `Non-Cash (Online & Card) Patient Receipts Audit Register (${opList.length} receipts | Lab Day: 08:00 AM - 04:00 AM+1 PKT)`);
                doc.autoTable({
                    startY: opY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Date & Time", "Ref / Booking", "MR No", "Patient", "Tests", "Branch", "Mode", "Collected By", "Amount (Rs.)"]],
                    body: opList.length
                        ? opList.map(x => [
                            x.payment_time, `${x.ref_no} / ${x.booking_ref}${x.is_refunded ? " [REF]" : ""}`, x.mr_no,
                            x.patient_name, x.tests_summary, x.branch_short, x.payment_type, x.collected_by, fmtNum(x.amount)
                        ])
                        : [["-", "-", "-", "No online or card receipts in this period.", "-", "-", "-", "-", "0"]],
                    theme: "grid",
                    headStyles: { fillColor: [8, 145, 178], textColor: [255, 255, 255], fontSize: 7 },
                    styles: { font: "helvetica", fontSize: 6.8, cellPadding: 1.5 },
                    columnStyles: {
                        0: { cellWidth: 33 }, 1: { cellWidth: 27 }, 2: { cellWidth: 23 }, 3: { cellWidth: 36 },
                        4: { cellWidth: 58 }, 5: { cellWidth: 24 }, 6: { cellWidth: 18, halign: "center" }, 7: { cellWidth: 33 }, 8: { cellWidth: 25, halign: "right", fontStyle: "bold" }
                    }
                });

                // Inter-Branch IOUs (Who Owes Whom)
                const ibPairs = ib.pairwise_balances || [];
                const ibItems = ib.items || [];
                const ibY = ensureSpace(55, `Section 7: Inter-Branch Receivables & Payables (Net IOUs: ${fmtRs(ibNetTot)} | Gross Open: ${fmtRs(ib.pending_total || 0)})`);
                doc.autoTable({
                    startY: ibY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Branch That Owes", "Owed To Branch", "Type", "Date", "Booking", "Patient", "Status", "Detail", "Amount (Rs.)"]],
                    body: ibItems.length
                        ? ibItems.map(x => [x.from_branch, x.to_branch, x.entry_type, x.date_label, x.booking_ref, x.patient_name, x.status, x.description, fmtNum(x.amount)])
                        : [["-", "-", "-", "-", "-", "All inter-branch transfers and cross-branch refunds are settled.", "-", "-", "0"]],
                    foot: ibPairs.length
                        ? [["NET PAIRWISE SUMMARY", ibPairs.map(p => `${p.from_branch} -> ${p.to_branch}: ${fmtRs(p.amount)}`).join(" | "), "", "", "", "", "", "", fmtNum(ibNetTot)]]
                        : undefined,
                    theme: "grid",
                    headStyles: { fillColor: [79, 70, 229], textColor: [255, 255, 255], fontSize: 7 },
                    footStyles: { fillColor: [238, 242, 255], textColor: [30, 27, 75], fontStyle: "bold", fontSize: 7 },
                    styles: { font: "helvetica", fontSize: 6.8, cellPadding: 1.5 },
                    columnStyles: {
                        0: { cellWidth: 28 }, 1: { cellWidth: 28 }, 2: { cellWidth: 30 }, 3: { cellWidth: 22 },
                        4: { cellWidth: 17 }, 5: { cellWidth: 31 }, 6: { cellWidth: 16, halign: "center" }, 7: { cellWidth: 80 }, 8: { cellWidth: 25, halign: "right", fontStyle: "bold" }
                    }
                });

                // Audit Controls & Segregation-of-Duties Review
                const afY = ensureSpace(50, `Section 8: Audit Controls & Segregation-of-Duties Flags (${flags.length} flag(s))`);
                doc.autoTable({
                    startY: afY,
                    margin: { left: marginX, right: marginX, bottom: 14 },
                    head: [["Severity", "Control Flag", "Ref #", "Date", "Branch", "Amount (Rs.)", "Audit Finding / Recommended Action"]],
                    body: flags.length
                        ? flags.map(f => [f.severity.toUpperCase(), f.category, f.ref_no, f.date_label, f.branch_short, fmtNum(f.amount), f.detail])
                        : [["OK", "No Control Exceptions", "-", "-", "-", "0", "No negative cash, self-approved transactions, or pending envelope exceptions detected."]],
                    theme: "grid",
                    headStyles: { fillColor: [185, 28, 28], textColor: [255, 255, 255], fontSize: 7 },
                    styles: { font: "helvetica", fontSize: 6.8, cellPadding: 1.5 },
                    columnStyles: {
                        0: { cellWidth: 19, halign: "center", fontStyle: "bold" }, 1: { cellWidth: 42, fontStyle: "bold" },
                        2: { cellWidth: 22 }, 3: { cellWidth: 22 }, 4: { cellWidth: 26 }, 5: { cellWidth: 24, halign: "right" }, 6: { cellWidth: 122 }
                    }
                });

                const voidListPdf = rep.voided_vouchers || [];
                if (voidListPdf.length > 0) {
                    const vvY = ensureSpace(45, `Section 8b: Voided / Deleted Vouchers Register (${voidListPdf.length} deleted)`);
                    doc.autoTable({
                        startY: vvY,
                        margin: { left: marginX, right: marginX, bottom: 14 },
                        head: [["Ref #", "Date", "Branch", "Category", "Amount (Rs.)", "Reason / Detail"]],
                        body: voidListPdf.map(v => [v.ref_no, v.date_label, v.branch_short, v.category, fmtNum(v.amount), v.detail]),
                        theme: "grid",
                        headStyles: { fillColor: [71, 85, 105], textColor: [255, 255, 255], fontSize: 7 },
                        styles: { font: "helvetica", fontSize: 6.8, cellPadding: 1.5 },
                        columnStyles: {
                            0: { cellWidth: 22, fontStyle: "bold" }, 1: { cellWidth: 24 }, 2: { cellWidth: 30 },
                            3: { cellWidth: 45 }, 4: { cellWidth: 26, halign: "right" }, 5: { cellWidth: 130 }
                        }
                    });
                }

                // Auditor / Accountant Sign-Off Block
                let signY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 160) + 14;
                if (signY > ph - 32) {
                    doc.addPage("a4", "landscape");
                    drawTotalBanner("Accountant Verification & Sign-Off");
                    signY = 42;
                }
                const sigW = (usableW - 20) / 3;
                ["Prepared By (System / Admin)", "Verified By (Accountant / CA)", "Approved By (Director)"].forEach((lbl, idx) => {
                    const sx = marginX + idx * (sigW + 10);
                    doc.setDrawColor(148, 163, 184);
                    doc.line(sx, signY + 12, sx + sigW, signY + 12);
                    doc.setFont("helvetica", "bold");
                    doc.setFontSize(8);
                    doc.setTextColor(51, 65, 85);
                    doc.text(lbl, sx, signY + 16.5);
                });

                const totalPages = doc.internal.getNumberOfPages();
                for (let i = 1; i <= totalPages; i++) {
                    doc.setPage(i);
                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(7.6);
                    doc.setTextColor(110, 110, 110);
                    doc.text(`TMC Diagnostic Center - Complete Accounting Report (${periodLbl} | ${rep.branch_label})`, marginX, ph - 5.5);
                    doc.text(`Page ${i} of ${totalPages}`, pw - marginX, ph - 5.5, { align: "right" });
                }

                const scopeTag = acctBranchId ? `_Branch${acctBranchId}` : "_Consolidated";
                doc.save(`TMC_Total_Accounting_Report_${getRangeFileTag(rep)}${scopeTag}.pdf`);
            })
            .catch(err => {
                console.error("Total Accounting PDF failed:", err);
                if (typeof showToastMessage === "function") showToastMessage("error", "Failed to build Total Accounting PDF.");
            })
            .finally(() => $btn.prop("disabled", false).html(origHtml));
    });

    // =====================================================
    // TAB, BRANCH BUTTON & FILTER BINDINGS
    // =====================================================
    $(document).ready(function () {
        const initMonth = getDefaultLabMonth();
        $("#finMonthPicker").val(initMonth);
        syncAcctDatesToMonth(initMonth);

        // Apply optional global search deep-link (?tab=accounting&q=HQ-xx&date=YYYY-MM-DD)
        (function applyAcctDeepLink() {
            const params = new URLSearchParams(window.location.search);
            if ((params.get("tab") || "").trim() === "accounting") {
                activeTab = "accounting";
                $(".fin-tab-pill").removeClass("active");
                $("#tabAccountingLedger").addClass("active");
                $("#paneDailyRecon, #paneMonthlyPnl").hide();
                $("#paneAccountingLedger").show();

                acctGranularity = "DETAILED";
                $("#acctGranularitySelect").val("DETAILED");

                const qParam = (params.get("q") || "").trim();
                if (qParam) $("#acctSearchInput").val(qParam);

                const dtParam = (params.get("date") || "").trim();
                if (/^\d{4}-\d{2}-\d{2}$/.test(dtParam)) {
                    $("#acctFromDate").val(dtParam);
                    $("#acctToDate").val(dtParam);
                    $("#acctQuickRangeSelect").val("custom");
                }
            }
        })();

        // Primary 3-tab switch
        $(".fin-tab-pill").on("click", function () {
            $(".fin-tab-pill").removeClass("active");
            $(this).addClass("active");
            activeTab = $(this).data("tab");
            $("#paneDailyRecon").hide();
            $("#paneMonthlyPnl").hide();
            $("#paneAccountingLedger").hide();

            if (activeTab === "daily") {
                $("#paneDailyRecon").show();
            } else if (activeTab === "pnl") {
                $("#paneMonthlyPnl").show();
                renderCharts();
            } else if (activeTab === "accounting") {
                $("#paneAccountingLedger").show();
                loadAccountingLedger();
            }
        });

        // Interactive Branch Buttons (synced across ALL 3 tabs; re-clicking active branch returns to Consolidated)
        $(document).on("click", ".fin-branch-btn", function () {
            const clickedId = String($(this).data("branch-id") ?? "");
            if (clickedId !== "" && clickedId === selectedBranchId) {
                selectedBranchId = "";
            } else {
                selectedBranchId = clickedId;
            }
            syncBranchButtonsUI();
            loadFinancials();
        });

        // Tab 1 Online Payments Modal Triggers
        $("#btnViewOnlinePayments").on("click", function () {
            openOnlinePaymentsModal(null, null);
        });
        $(document).on("click", ".btn-view-day-online", function () {
            const labDate = $(this).data("date");
            const bid = $(this).data("branch");
            openOnlinePaymentsModal(labDate, bid);
        });
        $("#btnResetOnlineDateFilter").on("click", function () {
            openOnlinePaymentsModal(null, null);
        });
        $(".op-mode-chip").on("click", function () {
            $(".op-mode-chip").removeClass("active btn-info text-white").addClass("btn-outline-secondary");
            $(this).removeClass("btn-outline-secondary").addClass("active btn-info text-white");
            onlineModeFilter = $(this).data("mode");
            renderOnlinePaymentsModal();
        });
        $("#opSearchInput").on("input", renderOnlinePaymentsModal);

        // Daily & HQ filter chips
        $(".daily-filter-chip").on("click", function () {
            $(".daily-filter-chip").removeClass("active btn-primary").addClass("btn-outline-secondary");
            $(this).removeClass("btn-outline-secondary").addClass("active btn-primary");
            dailyChipFilter = $(this).data("filter");
            renderDailyTab();
        });

        $(".hq-filter-chip").on("click", function () {
            $(".hq-filter-chip").removeClass("active btn-dark").addClass("btn-outline-secondary");
            $(this).removeClass("btn-outline-secondary").addClass("active btn-dark");
            hqTypeFilter = $(this).data("type");
            renderAdminEntriesTable();
        });

        $("#finMonthPicker").on("change", function () {
            loadFinancials();
        });

        // Accounting Tab Independent Branch Selector (isolated from Tab 1 / Tab 2)
        $(document).on("click", ".acct-branch-btn", function () {
            const clickedId = String($(this).data("branch-id") ?? "");
            if (clickedId !== "" && clickedId === acctBranchId) {
                acctBranchId = "";
            } else {
                acctBranchId = clickedId;
            }
            syncAcctBranchButtonsUI();
            loadAccountingLedger(true);
        });

        // Accounting Date Range Filter & Compact Quick-Range Dropdown
        function fmtYmd(dt) {
            return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
        }

        $("#acctQuickRangeSelect").on("change", function () {
            const rk = $(this).val();
            if (rk === "custom") return;
            const todayStr = getTodayDateStr();
            const [ty, tm, td] = todayStr.split("-").map(Number);

            if (rk === "today") {
                $("#acctFromDate").val(todayStr);
                $("#acctToDate").val(todayStr);
            } else if (rk === "last7") {
                const startDt = new Date(ty, tm - 1, td - 6);
                $("#acctFromDate").val(fmtYmd(startDt));
                $("#acctToDate").val(todayStr);
            } else if (rk === "this_month") {
                const b = getMonthBoundsStr(`${ty}-${String(tm).padStart(2, "0")}`, true);
                $("#acctFromDate").val(b.from);
                $("#acctToDate").val(b.to);
            } else if (rk === "last_month") {
                const prevM = shiftMonth(`${ty}-${String(tm).padStart(2, "0")}`, -1);
                const b = getMonthBoundsStr(prevM, false);
                $("#acctFromDate").val(b.from);
                $("#acctToDate").val(b.to);
            } else if (rk === "ytd") {
                $("#acctFromDate").val(`${ty}-01-01`);
                $("#acctToDate").val(todayStr);
            }
            loadAccountingLedger(true);
        });

        $("#acctFromDate, #acctToDate").on("change", function () {
            $("#acctQuickRangeSelect").val("custom");
            if ($("#acctFromDate").val() && $("#acctToDate").val()) {
                loadAccountingLedger(true);
            }
        });

        $("#acctOpeningModeSelect").on("change", function () {
            acctOpeningMode = $(this).val() || "CARRY_FORWARD";
            loadAccountingLedger(true);
        });

        $("#acctGranularitySelect").on("change", function () {
            acctGranularity = $(this).val() || "DAILY";
            loadAccountingLedger(false);
        });

        $("#acctAuditPillBtn").on("click", function () {
            $("#acctAuditFlagsDrawer").toggleClass("d-none");
        });
        $("#btnCloseAuditDrawer").on("click", function () {
            $("#acctAuditFlagsDrawer").addClass("d-none");
        });

        // Accounting Statement & Double-Entry Controls
        $(document).on("click", ".acct-view-btn", function () {
            $(".acct-view-btn").removeClass("active");
            $(this).addClass("active");
            acctView = $(this).data("acct-view") || "statement";
            if (acctView === "statement") {
                $("#acctDoubleEntryPane").addClass("d-none");
                $("#acctStatementPane").removeClass("d-none");
                $("#acctBookFilterGroup").removeClass("d-none");
            } else {
                $("#acctStatementPane").addClass("d-none");
                $("#acctDoubleEntryPane").removeClass("d-none");
                $("#acctBookFilterGroup").addClass("d-none");
            }
            loadAccountingLedger(false);
        });

        $(document).on("click", ".acct-book-btn", function () {
            $(".acct-book-btn").removeClass("active btn-primary").addClass("btn-outline-secondary");
            $(this).removeClass("btn-outline-secondary").addClass("active btn-primary");
            acctMode = $(this).data("book") || "ALL";
            loadAccountingLedger(false);
        });

        $(document).on("click", ".tb-row-clickable", function () {
            selectedTAccountCode = String($(this).data("acct-code") || "1010");
            $(".tb-row-clickable").removeClass("is-selected");
            $(this).addClass("is-selected");
            renderTAccountDetail(selectedTAccountCode);
        });

        $(document).on("click", ".acct-audit-ref-btn", function () {
            const ref = String($(this).data("ref") || "").trim();
            if (!ref) return;
            acctView = "statement";
            $(".acct-view-btn").removeClass("active");
            $('.acct-view-btn[data-acct-view="statement"]').addClass("active");
            $("#acctDoubleEntryPane").addClass("d-none");
            $("#acctStatementPane").removeClass("d-none");
            $("#acctBookFilterGroup").removeClass("d-none");

            $("#acctSearchInput").val(ref);
            $("#acctAuditFlagsDrawer").addClass("d-none");

            if (acctGranularity !== "DETAILED") {
                acctGranularity = "DETAILED";
                $("#acctGranularitySelect").val("DETAILED");
                loadAccountingLedger(true);
            } else {
                renderBankStatementTable();
            }
        });

        $("#acctSearchInput").on("input", function () {
            if (!ledgerData) return;
            renderBankStatementTable();
            renderTrialBalanceAndTAccount();
        });
        $("#btnRefreshFin").on("click", loadFinancials);
        $("#btnPrevMonth").on("click", function () {
            const nm = shiftMonth($("#finMonthPicker").val(), -1);
            $("#finMonthPicker").val(nm);
            loadFinancials();
        });
        $("#btnNextMonth").on("click", function () {
            const nm = shiftMonth($("#finMonthPicker").val(), 1);
            $("#finMonthPicker").val(nm);
            loadFinancials();
        });

        loadFinancials();
    });
})();
