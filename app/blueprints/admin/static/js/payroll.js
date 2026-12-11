(function () {
    let payrollData = null;
    let activeTab = "payroll";
    let selectedBranchId = "";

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

    function getTodayDateStr() {
        if (typeof getGlobalLabDate === "function") return getGlobalLabDate(0);
        const now = new Date();
        if (now.getHours() < 8) now.setDate(now.getDate() - 1);
        return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    }

    // ---- Time & Duration Helpers ----
    function to12h(hhmm) {
        if (!hhmm || !hhmm.includes(":")) return "";
        const [hRaw, mRaw] = hhmm.split(":").map(Number);
        if (isNaN(hRaw) || isNaN(mRaw)) return "";
        const ampm = hRaw >= 12 ? "PM" : "AM";
        const h12 = (hRaw % 12) || 12;
        return `${String(h12).padStart(2, "0")}:${String(mRaw).padStart(2, "0")} ${ampm}`;
    }

    function from12hOr24h(token) {
        if (!token) return null;
        const m = String(token).trim().match(/^(\d{1,2}):(\d{2})\s*(AM|PM)?$/i);
        if (!m) return null;
        let h = parseInt(m[1], 10);
        const min = parseInt(m[2], 10);
        const mer = (m[3] || "").toUpperCase();
        if (mer === "PM" && h < 12) h += 12;
        if (mer === "AM" && h === 12) h = 0;
        if (h < 0 || h > 23 || min < 0 || min > 59) return null;
        return `${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
    }

    function parseShiftRange(str) {
        if (!str) return null;
        const parts = String(str).split(/\s*[-–—to]+\s*/i);
        if (parts.length < 2) return null;
        const start = from12hOr24h(parts[0]);
        const end = from12hOr24h(parts[1]);
        if (!start || !end) return null;
        return { start, end };
    }

    function diffTimeMinutes(startHHMM, endHHMM) {
        if (!startHHMM || !endHHMM) return 0;
        const [sh, sm] = startHHMM.split(":").map(Number);
        const [eh, em] = endHHMM.split(":").map(Number);
        if ([sh, sm, eh, em].some(isNaN)) return 0;
        let diff = (eh * 60 + em) - (sh * 60 + sm);
        if (diff <= 0) diff += 24 * 60; // overnight shift support
        return diff;
    }

    function addHoursToTime(startHHMM, addHrs) {
        const [sh, sm] = (startHHMM || "09:00").split(":").map(Number);
        const totalMins = ((sh * 60 + sm) + Math.round((addHrs || 8) * 60)) % (24 * 60);
        const eh = Math.floor(totalMins / 60);
        const em = totalMins % 60;
        return `${String(eh).padStart(2, "0")}:${String(em).padStart(2, "0")}`;
    }

    function fmtDurHours(hoursFloat) {
        const totalMins = Math.round((Number(hoursFloat) || 0) * 60);
        if (totalMins <= 0) return "0m";
        const h = Math.floor(totalMins / 60);
        const m = totalMins % 60;
        if (h > 0 && m > 0) return `${h}h ${m}m`;
        if (h > 0) return `${h} hr${h === 1 ? "" : "s"}`;
        return `${m} mins`;
    }

    function loadPayroll() {
        const includeInactive = $("#chkShowInactive").is(":checked");
        $("#payrollBranchSections").html('<div class="text-center py-4 text-muted"><span class="spinner-border spinner-border-sm me-2"></span>Loading current salary cycle...</div>');

        axios.get("/admin/api/payroll/overview", {
            params: {
                branch_id: selectedBranchId || "",
                include_inactive: includeInactive ? "true" : "false"
            }
        })
            .then(res => {
                payrollData = res.data;
                renderAll();
            })
            .catch(err => {
                console.error("Error loading payroll:", err);
                const msg = err.response?.data?.error || "Failed to load payroll.";
                $("#payrollBranchSections").html(`<div class="alert alert-danger">${escH(msg)}</div>`);
            });
    }

    function renderAll() {
        if (!payrollData) return;
        const s = payrollData.summary || {};

        $("#prCycleBannerLabel").text(`Suggested Period: ${payrollData.suggested_cycle_label || "Current Cycle"}`);
        $("#kpiPrGross").text(fmtRs(s.total_gross_salary));
        $("#kpiPrEmpSub").text(`${s.total_employees || 0} active employee${(s.total_employees || 0) === 1 ? "" : "s"}`);
        $("#kpiPrAdvances").text(fmtRs(s.total_advances));
        $("#kpiPrDispatchable").text(fmtRs(s.total_dispatchable));
        $("#kpiPrOvertime").text(fmtRs(s.total_accrued_overtime || 0, true));
        $("#kpiPrOvertimeSub").text(`Accrued to Salary • Cash OT (31d): ${fmtRs(s.total_cash_overtime || 0)}`);

        $("#badgeOpenCycleDisp").text(fmtRs(s.total_dispatchable));
        $("#badgeOvertimeCount").text(s.overtime_history_count || 0);
        $("#badgeHistoryCount").text(s.issued_history_count || 0);

        const totalActiveDir = (payrollData.directory_by_branch || []).reduce((acc, b) => acc + (b.active_count || 0), 0);
        $("#badgeTotalEmployees").text(totalActiveDir);
        $("#badgeIncrementCount").text((payrollData.increment_history || []).length);

        renderPayrollTab();
        renderOvertimeHistoryTab();
        renderIssuedHistoryTab();
        renderDirectoryTab();
        renderIncrementHistoryTab();
    }

    // =====================================================
    // TAB 1: CURRENT OPEN SALARY CYCLE (BY BRANCH)
    // =====================================================
    function renderPayrollTab() {
        const branches = (payrollData && payrollData.payroll_by_branch) || [];
        const $wrap = $("#payrollBranchSections");

        if (!branches.length) {
            $wrap.html('<div class="alert alert-light border text-center text-muted py-4">No active branches found.</div>');
            return;
        }

        const html = branches.map((b, bIdx) => {
            const accentCls = `branch-accent-${bIdx % 4}`;
            const cyclePill = b.last_issued_at
                ? `<span class="badge bg-info-subtle text-info-emphasis border border-info-subtle px-2 py-1" title="Advances taken after this time are included in this cycle">
                        <i class="bi bi-clock-history me-1"></i>Last Paid: ${escH(b.last_issued_at)} (${escH(b.last_cycle_label || "")})
                   </span>`
                : `<span class="badge bg-warning-subtle text-warning-emphasis border border-warning-subtle px-2 py-1">
                        <i class="bi bi-stars me-1"></i>Open Cycle (All Pending Advances)
                   </span>`;

            const branchActionBtn = b.employees_count > 0
                ? `<button type="button" class="btn btn-sm btn-outline-success fw-semibold btn-issue-single-branch" data-branch-id="${b.branch_id}">
                        <i class="bi bi-check2-circle me-1"></i>Issue ${escH(b.branch_short)}
                   </button>`
                : "";

            let bodyHtml = "";
            if (!b.employees.length) {
                bodyHtml = `<tr><td colspan="7" class="text-center py-3 text-muted small fst-italic">No active employees in ${escH(b.branch_name)}. Add employees in the Employees tab.</td></tr>`;
            } else {
                bodyHtml = b.employees.map((e, idx) => {
                    let advCell = '<span class="text-muted small">None</span>';
                    if (e.advances && e.advances.length) {
                        advCell = e.advances.map(a => `
                            <div class="adv-item-chip">
                                <div>
                                    <strong class="text-danger">${fmtRs(a.amount)}</strong>
                                    <span class="text-muted ms-1 font-monospace" style="font-size:0.69rem;">${escH(a.date_time)}</span>
                                </div>
                                <div class="text-muted" style="font-size:0.69rem;">
                                    <i class="bi bi-person me-1"></i>By: <strong>${escH(a.issued_by)}</strong>
                                    ${a.description ? ` &bull; ${escH(a.description)}` : ""}
                                </div>
                            </div>
                        `).join("");
                    }

                    let otCell = "";
                    if (e.accrued_overtime && e.accrued_overtime.length) {
                        otCell += `<div class="fw-bold text-primary tabular-nums">+${fmtRs(e.accrued_overtime_total)}</div>`;
                        otCell += `<div class="text-muted" style="font-size:0.68rem;">${e.accrued_overtime.length} accrued entry(ies)</div>`;
                    } else {
                        otCell += '<span class="text-muted small">Rs. 0</span>';
                    }
                    if (e.cash_overtime_total > 0) {
                        otCell += `<div class="mt-1"><span class="badge bg-info-subtle text-info-emphasis border border-info-subtle" style="font-size:0.65rem;" title="Already paid from branch cash drawer (not added to month-end salary)">Cash OT: ${fmtRs(e.cash_overtime_total)}</span></div>`;
                    }

                    const excessWarn = (e.excess_advance || 0) > 0
                        ? `<div class="text-danger fw-semibold" style="font-size:0.69rem;"><i class="bi bi-exclamation-triangle-fill me-1"></i>Advance exceeds salary by ${fmtRs(e.excess_advance)}</div>`
                        : "";

                    return `
                        <tr>
                            <td class="text-muted small">${idx + 1}</td>
                            <td>
                                <div class="fw-bold">${escH(e.name)}</div>
                                <div class="text-muted small">${escH(e.designation || "Staff")} &bull; <span class="tabular-nums">${e.daily_working_hours}h/d (${fmtRs(e.hourly_ot_rate)}/hr)</span></div>
                            </td>
                            <td class="text-end tabular-nums fw-semibold">${fmtRs(e.original_salary)}</td>
                            <td class="text-end">
                                ${otCell}
                                <div class="mt-1">
                                    <button type="button" class="btn btn-xs btn-sm btn-outline-primary py-0 px-2 btn-quick-ot" style="font-size:0.68rem;" data-emp-id="${e.employee_id}">
                                        <i class="bi bi-plus-circle me-1"></i>OT
                                    </button>
                                </div>
                            </td>
                            <td style="min-width:220px;">${advCell}</td>
                            <td class="text-end tabular-nums ${e.advances_total > 0 ? 'text-danger fw-semibold' : 'text-muted'}">
                                ${e.advances_total > 0 ? `-${fmtRs(e.advances_total)}` : "Rs. 0"}
                            </td>
                            <td class="text-end tabular-nums">
                                <div class="fw-bold text-success fs-6">${fmtRs(e.dispatchable_salary)}</div>
                                ${excessWarn}
                            </td>
                        </tr>
                    `;
                }).join("");
            }

            const footHtml = b.employees.length ? `
                <tfoot>
                    <tr>
                        <td colspan="2" class="text-uppercase small">${escH(b.branch_short)} Subtotal (${b.employees_count} Staff)</td>
                        <td class="text-end tabular-nums text-primary">${fmtRs(b.gross_total)}</td>
                        <td class="text-end tabular-nums text-primary">${b.overtime_accrued_total > 0 ? `+${fmtRs(b.overtime_accrued_total)}` : "Rs. 0"}</td>
                        <td class="small text-muted">Base + Accrued OT &minus; Advances</td>
                        <td class="text-end tabular-nums text-danger">${b.advances_total > 0 ? `-${fmtRs(b.advances_total)}` : "Rs. 0"}</td>
                        <td class="text-end tabular-nums text-success fs-6">${fmtRs(b.dispatchable_total)}</td>
                    </tr>
                </tfoot>` : "";

            return `
                <div class="branch-section-card ${accentCls}">
                    <div class="branch-section-head">
                        <div class="d-flex flex-wrap align-items-center gap-2">
                            <h6 class="fw-bold mb-0"><i class="bi bi-building me-1 text-primary"></i>${escH(b.branch_name)}</h6>
                            <span class="badge bg-primary-subtle text-primary border border-primary-subtle">${b.employees_count} Staff</span>
                            ${cyclePill}
                        </div>
                        <div class="d-flex flex-wrap align-items-center gap-2">
                            <span class="small text-muted">Dispatchable: <strong class="text-success tabular-nums">${fmtRs(b.dispatchable_total)}</strong></span>
                            ${branchActionBtn}
                        </div>
                    </div>
                    <div class="table-responsive">
                        <table class="table table-hover align-middle mb-0 pr-table">
                            <thead class="table-light">
                                <tr>
                                    <th style="width:36px;">#</th>
                                    <th>Employee &amp; Schedule</th>
                                    <th class="text-end">Base Salary</th>
                                    <th class="text-end">Overtime (+)</th>
                                    <th>Unsettled Advances</th>
                                    <th class="text-end">Advances (&minus;)</th>
                                    <th class="text-end">Dispatchable Salary</th>
                                </tr>
                            </thead>
                            <tbody>${bodyHtml}</tbody>
                            ${footHtml}
                        </table>
                    </div>
                </div>
            `;
        }).join("");

        $wrap.html(html);
    }

    // =====================================================
    // TAB 2: OVERTIME LOG (BOTH SAME-DAY CASH & MONTH-END PAYROLL)
    // =====================================================
    function renderOvertimeHistoryTab() {
        const all = (payrollData && payrollData.overtime_history) || [];
        const q = ($("#otSearchInput").val() || "").trim().toLowerCase();
        const rows = all.filter(r => {
            if (!q) return true;
            return `${r.employee_name} ${r.branch_name} ${r.payout_mode} ${r.formula} ${r.reason} ${r.logged_by}`.toLowerCase().includes(q);
        });

        const $tb = $("#overtimeHistoryBody");
        if (!rows.length) {
            $tb.html('<tr><td colspan="7" class="text-center py-4 text-muted small">No overtime entries recorded yet.</td></tr>');
            return;
        }

        $tb.html(rows.map(r => {
            const modeBadge = r.payout_mode === "CASH_EXPENSE"
                ? '<span class="badge bg-primary-subtle text-primary border border-primary-subtle"><i class="bi bi-cash-coin me-1"></i>Same-Day Cash Expense</span>'
                : '<span class="badge bg-success-subtle text-success border border-success-subtle"><i class="bi bi-calendar-plus me-1"></i>Month-End Salary (+)</span>';
            const hrsTxt = r.hours != null ? fmtDurHours(r.hours) : "Flat";
            const calcBadge = r.calculation_mode === "MANUAL"
                ? '<span class="badge bg-warning-subtle text-warning-emphasis border" style="font-size:0.64rem;">Manual</span>'
                : '<span class="badge bg-info-subtle text-info-emphasis border" style="font-size:0.64rem;">Auto</span>';
            const statusCol = r.is_settled
                ? '<span class="badge bg-success"><i class="bi bi-check2 me-1"></i>Paid in Payroll</span>'
                : (r.approval_status === "PENDING"
                    ? `<a href="/admin/approvals#tab-overtime-reviews" class="badge bg-warning text-dark text-decoration-none me-1"><i class="bi bi-hourglass-split me-1"></i>Pending Review</a><button type="button" class="btn btn-sm btn-outline-danger py-0 px-1 btn-delete-ot" data-id="${r.id}" data-name="${escH(r.employee_name)}" data-amount="${r.amount}" title="Delete Overtime"><i class="bi bi-trash"></i></button>`
                    : (r.approval_status === "REJECTED"
                        ? '<span class="badge bg-danger"><i class="bi bi-x-lg me-1"></i>Rejected</span>'
                        : (r.payout_mode === "CASH_EXPENSE"
                            ? `<span class="badge bg-light text-dark border me-1">Paid Cash</span><button type="button" class="btn btn-sm btn-outline-danger py-0 px-1 btn-delete-ot" data-id="${r.id}" data-name="${escH(r.employee_name)}" data-amount="${r.amount}" title="Delete Overtime &amp; Linked Cash Expense"><i class="bi bi-trash"></i></button>`
                            : `<span class="badge bg-success-subtle text-success border border-success-subtle me-1">Approved</span><button type="button" class="btn btn-sm btn-outline-danger py-0 px-1 btn-delete-ot" data-id="${r.id}" data-name="${escH(r.employee_name)}" data-amount="${r.amount}" title="Delete Overtime Entry"><i class="bi bi-trash"></i></button>`)));

            return `
                <tr>
                    <td class="tabular-nums fw-semibold small">${escH(r.work_date)}</td>
                    <td>
                        <div class="fw-bold">${escH(r.employee_name)}</div>
                        <div class="text-muted small">${escH(r.branch_name)} &bull; By ${escH(r.logged_by)}</div>
                    </td>
                    <td>${modeBadge}</td>
                    <td class="text-center tabular-nums">
                        <div class="fw-semibold">${escH(hrsTxt)}</div>
                        <div>${calcBadge}</div>
                    </td>
                    <td class="small" style="max-width:340px;">
                        <div class="text-muted font-monospace" style="font-size:0.71rem;">${escH(r.formula || "—")}</div>
                        ${r.reason ? `<div class="mt-1">${escH(r.reason)}</div>` : ""}
                    </td>
                    <td class="text-end tabular-nums fw-bold text-primary">${fmtRs(r.amount)}</td>
                    <td class="text-center text-nowrap">${statusCol}</td>
                </tr>
            `;
        }).join(""));
    }

    // =====================================================
    // TAB 3: PAST ISSUED PAYOUTS HISTORY
    // =====================================================
    function renderIssuedHistoryTab() {
        const list = (payrollData && payrollData.issued_history) || [];
        const $tb = $("#issuedHistoryBody");
        if (!list.length) {
            $tb.html('<tr><td colspan="9" class="text-center py-4 text-muted small">No salary payouts have been issued yet.</td></tr>');
            return;
        }
        $tb.html(list.map(it => `
            <tr>
                <td>
                    <div class="fw-bold">${escH(it.cycle_label)}</div>
                    <div class="text-muted" style="font-size:0.69rem;">Cycle Start: ${escH(it.cycle_start_at)}</div>
                </td>
                <td><span class="badge bg-primary-subtle text-primary border border-primary-subtle">${escH(it.branch_short)}</span></td>
                <td>
                    <div class="fw-semibold small">${escH(it.issued_by)}</div>
                    <div class="text-muted font-monospace" style="font-size:0.69rem;">${escH(it.issued_at)}</div>
                </td>
                <td class="text-center fw-semibold">${it.employees_count}</td>
                <td class="text-end tabular-nums">${fmtRs(it.gross_salary_total)}</td>
                <td class="text-end tabular-nums ${it.advances_deducted_total > 0 ? 'text-danger fw-semibold' : 'text-muted'}">
                    ${it.advances_deducted_total > 0 ? `-${fmtRs(it.advances_deducted_total)}` : "Rs. 0"}
                </td>
                <td class="text-end tabular-nums fw-bold text-success">${fmtRs(it.net_dispatchable_total)}</td>
                <td><span class="badge bg-light text-dark border">${escH(it.payment_method)}</span></td>
                <td class="text-center text-nowrap">
                    <a href="/admin/payroll/dispatch-sheet?issuance_id=${it.id}" target="_blank" class="btn btn-sm btn-outline-dark py-0 px-2" title="Re-print Frozen Accountant Dispatch Sheet">
                        <i class="bi bi-printer-fill me-1"></i>Sheet
                    </a>
                    <button type="button" class="btn btn-sm btn-outline-danger py-0 px-2 ms-1 btn-reverse-issuance" data-id="${it.id}" data-branch="${escH(it.branch_short)}" data-label="${escH(it.cycle_label)}" title="Reverse payout, remove from Financials &amp; restore advances to Open Cycle">
                        <i class="bi bi-arrow-counterclockwise"></i>
                    </button>
                </td>
            </tr>
        `).join(""));
    }

    // =====================================================
    // TAB 3: EMPLOYEES DIRECTORY (BY BRANCH)
    // =====================================================
    function renderDirectoryTab() {
        const branches = (payrollData && payrollData.directory_by_branch) || [];
        const q = ($("#empSearchInput").val() || "").trim().toLowerCase();
        const $wrap = $("#directoryBranchSections");

        const html = branches.map((b, bIdx) => {
            const accentCls = `branch-accent-${bIdx % 4}`;
            const emps = (b.employees || []).filter(e => {
                if (!q) return true;
                return `${e.name} ${e.designation} ${e.phone} ${e.cnic} ${e.branch_name}`.toLowerCase().includes(q);
            });

            const rowsHtml = emps.length
                ? emps.map((e, idx) => `
                    <tr class="${e.is_active ? "" : "opacity-50"}">
                        <td class="text-muted small">${idx + 1}</td>
                        <td>
                            <div class="fw-bold">${escH(e.name)} ${!e.is_active ? '<span class="badge bg-secondary ms-1" style="font-size:0.64rem;">Inactive</span>' : ""}</div>
                            <div class="text-muted small">${escH(e.designation || "—")}</div>
                        </td>
                        <td class="small">
                            <div>${escH(e.phone || "—")}</div>
                            ${e.cnic ? `<div class="text-muted font-monospace" style="font-size:0.70rem;">${escH(e.cnic)}</div>` : ""}
                        </td>
                        <td class="small">
                            <div class="fw-semibold tabular-nums">${e.daily_working_hours}h/day &bull; ${e.working_days_per_month}d/mo</div>
                            <div class="text-primary small tabular-nums" title="${escH(e.ot_formula_admin || '')}">OT: ${fmtRs(e.hourly_ot_rate)}/hr${e.overtime_multiplier !== 1 ? ` (${e.overtime_multiplier}x)` : ""}</div>
                            ${e.shift_timing ? `<div class="text-muted" style="font-size:0.69rem;"><i class="bi bi-clock me-1"></i>${escH(e.shift_timing)}</div>` : ""}
                        </td>
                        <td class="text-end tabular-nums fw-bold text-primary">${fmtRs(e.base_salary)}</td>
                        <td class="text-end tabular-nums ${e.pending_advances > 0 ? 'text-danger fw-semibold' : 'text-muted'}">
                            ${e.pending_advances > 0 ? fmtRs(e.pending_advances) : "—"}
                        </td>
                        <td class="text-center text-nowrap">
                            ${e.is_active ? `<button type="button" class="btn btn-sm btn-outline-info text-dark fw-semibold py-0 px-2 me-1 btn-quick-ot" data-emp-id="${e.id}" title="Log Overtime"><i class="bi bi-clock me-1"></i>OT</button>` : ""}
                            <button type="button" class="btn btn-sm btn-outline-warning text-dark fw-semibold py-0 px-2 btn-indiv-increment"
                                data-id="${e.id}" data-name="${escH(e.name)}" data-salary="${e.base_salary}" title="Give Individual Salary Increment">
                                <i class="bi bi-graph-up-arrow me-1"></i>Increment
                            </button>
                            <button type="button" class="btn btn-sm btn-outline-primary py-0 px-1 ms-1 btn-edit-emp" data-id="${e.id}" title="Edit Employee">
                                <i class="bi bi-pencil"></i>
                            </button>
                            <button type="button" class="btn btn-sm ${e.is_active ? 'btn-outline-danger' : 'btn-outline-success'} py-0 px-1 ms-1 btn-toggle-emp"
                                data-id="${e.id}" data-active="${e.is_active ? 1 : 0}" data-name="${escH(e.name)}"
                                title="${e.is_active ? 'Deactivate Employee' : 'Reactivate Employee'}">
                                <i class="bi ${e.is_active ? 'bi-person-slash' : 'bi-person-check'}"></i>
                            </button>
                        </td>
                    </tr>
                `).join("")
                : `<tr><td colspan="7" class="text-center py-3 text-muted small fst-italic">No employees in ${escH(b.branch_name)} yet.</td></tr>`;

            return `
                <div class="branch-section-card ${accentCls}">
                    <div class="branch-section-head">
                        <div class="d-flex flex-wrap align-items-center gap-2">
                            <h6 class="fw-bold mb-0"><i class="bi bi-building me-1 text-primary"></i>${escH(b.branch_name)}</h6>
                            <span class="badge bg-info-subtle text-info-emphasis border border-info-subtle">${b.active_count} Active</span>
                            <span class="badge bg-success-subtle text-success border border-success-subtle">Payroll: ${fmtRs(b.monthly_salary_total)}/mo</span>
                        </div>
                        <div class="d-flex flex-wrap gap-2">
                            <button type="button" class="btn btn-sm btn-outline-warning text-dark fw-semibold btn-branch-increment" data-branch-id="${b.branch_id}">
                                <i class="bi bi-graph-up-arrow me-1"></i>Branch Increment
                            </button>
                            <button type="button" class="btn btn-sm btn-outline-primary fw-semibold btn-add-emp-branch" data-branch-id="${b.branch_id}">
                                <i class="bi bi-person-plus me-1"></i>Add to ${escH(b.branch_short)}
                            </button>
                        </div>
                    </div>
                    <div class="table-responsive">
                        <table class="table table-hover align-middle mb-0 pr-table">
                            <thead class="table-light">
                                <tr>
                                    <th style="width:36px;">#</th>
                                    <th>Employee &amp; Designation</th>
                                    <th>Contact / CNIC</th>
                                    <th>Working Hours &amp; OT Rate</th>
                                    <th class="text-end">Base Salary</th>
                                    <th class="text-end">Pending Advances</th>
                                    <th class="text-center">Actions</th>
                                </tr>
                            </thead>
                            <tbody>${rowsHtml}</tbody>
                        </table>
                    </div>
                </div>
            `;
        }).join("");

        $wrap.html(html);
    }

    // =====================================================
    // TAB 4: INCREMENT HISTORY
    // =====================================================
    function renderIncrementHistoryTab() {
        const all = (payrollData && payrollData.increment_history) || [];
        const q = ($("#incSearchInput").val() || "").trim().toLowerCase();
        const rows = all.filter(r => {
            if (!q) return true;
            return `${r.employee_name} ${r.branch_name} ${r.scope} ${r.note} ${r.applied_by}`.toLowerCase().includes(q);
        });

        const $tb = $("#incrementHistoryBody");
        if (!rows.length) {
            $tb.html('<tr><td colspan="9" class="text-center py-4 text-muted small">No salary increments recorded yet.</td></tr>');
            return;
        }

        $tb.html(rows.map(r => {
            const scopeBadge = r.scope === "ALL"
                ? '<span class="badge bg-primary-subtle text-primary border">Joint (All)</span>'
                : (r.scope === "BRANCH"
                    ? '<span class="badge bg-info-subtle text-info-emphasis border">Joint (Branch)</span>'
                    : '<span class="badge bg-light text-dark border">Individual</span>');
            const incLabel = r.increment_mode === "PERCENT"
                ? `${r.increment_value > 0 ? "+" : ""}${r.increment_value}%`
                : fmtRs(r.increment_value, true);
            const deltaCls = r.delta_amount >= 0 ? "text-success" : "text-danger";

            return `
                <tr>
                    <td class="tabular-nums fw-semibold">${escH(r.effective_date)}</td>
                    <td>
                        <div class="fw-bold">${escH(r.employee_name)}</div>
                        <div class="text-muted small">${escH(r.designation || "")}</div>
                    </td>
                    <td><span class="badge bg-light text-dark border">${escH(r.branch_name)}</span></td>
                    <td class="text-center">${scopeBadge}</td>
                    <td class="text-center fw-bold text-primary">${escH(incLabel)}</td>
                    <td class="text-end tabular-nums text-muted">${fmtRs(r.previous_salary)}</td>
                    <td class="text-end tabular-nums fw-bold ${deltaCls}">${fmtRs(r.delta_amount, true)}</td>
                    <td class="text-end tabular-nums fw-bold">${fmtRs(r.new_salary)}</td>
                    <td class="small">
                        <div>${escH(r.note || "—")}</div>
                        <div class="text-muted" style="font-size:0.69rem;">By ${escH(r.applied_by)} &bull; ${escH(r.created_at)}</div>
                    </td>
                </tr>
            `;
        }).join(""));
    }

    // =====================================================
    // EMPLOYEE ADD / EDIT / TOGGLE + SHIFT TIME PICKERS + AUTO OT RATE
    // =====================================================
    function findEmployeeById(id) {
        const branches = (payrollData && payrollData.directory_by_branch) || [];
        for (const b of branches) {
            const found = (b.employees || []).find(e => e.id === Number(id));
            if (found) return found;
        }
        return null;
    }

    function syncEmpPresetChips(hrs) {
        $(".emp-shift-preset").removeClass("active");
        $(`.emp-shift-preset[data-hours="${Number(hrs)}"]`).addClass("active");
    }

    function updateEmpOtFormulaPreview() {
        const sal = parseFloat($("#empSalary").val()) || 0;
        const hrs = parseFloat($("#empDailyHours").val()) || 8;
        const days = parseInt($("#empWorkingDays").val(), 10) || 30;
        const mult = parseFloat($("#empOtMultiplier").val()) || 1.5;
        const customRaw = $("#empCustomOtRate").val().trim();
        const customVal = customRaw !== "" ? parseFloat(customRaw) : null;
        const startT = $("#empShiftStart").val();
        const endT = $("#empShiftEnd").val();
        const shiftTxt = (startT && endT) ? `${to12h(startT)} – ${to12h(endT)}` : `${hrs} hrs/day`;

        syncEmpPresetChips(hrs);

        if (customVal !== null && !isNaN(customVal) && customVal > 0) {
            $("#empOtFormulaText").html(
                `<strong>Custom Fixed Rate</strong> (overrides auto formula) &bull; Shift: ${escH(shiftTxt)} (${hrs}h/d)`
            );
            $("#empOtRateHero").text(`Rs. ${Math.round(customVal).toLocaleString()} / hr`);
            return;
        }

        const safeHrs = hrs > 0 ? hrs : 8;
        const safeDays = days > 0 ? days : 30;
        const otHourly = (sal / safeDays / safeHrs) * mult;
        const multTxt = Math.abs(mult - 1) > 0.001 ? ` × ${mult}x` : "";
        $("#empOtFormulaText").html(
            `Rs. ${Math.round(sal).toLocaleString()} &divide; ${safeDays} days &divide; ${safeHrs} hrs${multTxt} ` +
            `<span class="text-muted">(${escH(shiftTxt)})</span>`
        );
        $("#empOtRateHero").text(`Rs. ${otHourly.toFixed(0)} / hr`);
    }

    // Quick shift length presets (8h / 10h / 12h)
    $(document).on("click", ".emp-shift-preset", function () {
        const hrs = parseFloat($(this).data("hours")) || 8;
        const startT = $("#empShiftStart").val() || "09:00";
        $("#empShiftStart").val(startT);
        $("#empShiftEnd").val(addHoursToTime(startT, hrs));
        $("#empDailyHours").val(hrs);
        updateEmpOtFormulaPreview();
    });

    // Shift Start / End time pickers auto-calculate Hours / Day
    $("#empShiftStart, #empShiftEnd").on("change", function () {
        const s = $("#empShiftStart").val();
        const e = $("#empShiftEnd").val();
        if (s && e) {
            const mins = diffTimeMinutes(s, e);
            const hrs = Math.round((mins / 60) * 100) / 100;
            if (hrs > 0 && hrs <= 24) {
                $("#empDailyHours").val(hrs);
            }
        }
        updateEmpOtFormulaPreview();
    });

    // Direct Hours/Day edit updates End Time cleanly
    $("#empDailyHours").on("input change", function () {
        const hrs = parseFloat($(this).val());
        const s = $("#empShiftStart").val();
        if (s && !isNaN(hrs) && hrs > 0 && hrs <= 24) {
            $("#empShiftEnd").val(addHoursToTime(s, hrs));
        }
        updateEmpOtFormulaPreview();
    });

    $("#empSalary, #empWorkingDays, #empOtMultiplier, #empCustomOtRate").on("input change", updateEmpOtFormulaPreview);

    function openAddEmployeeModal(presetBranchId = "") {
        $("#empId").val("");
        $("#employeeModalTitle").html('<i class="bi bi-person-plus-fill text-primary me-2"></i>Add Employee');
        $("#empName, #empDesignation, #empPhone, #empCnic, #empNotes, #empSalary, #empCustomOtRate").val("");
        $("#empShiftStart").val("09:00");
        $("#empShiftEnd").val("17:00");
        $("#empDailyHours").val("8");
        $("#empWorkingDays").val("30");
        $("#empOtMultiplier").val("1.5");
        $("#empJoiningDate").val(getTodayDateStr());
        $("#empAdvancedOtWrap").removeClass("show");
        const bToUse = presetBranchId || selectedBranchId || $("#empBranch option:first").val();
        if (bToUse) $("#empBranch").val(String(bToUse));
        updateEmpOtFormulaPreview();
        $("#employeeModal").modal("show");
    }

    $("#btnOpenAddEmployee").on("click", () => openAddEmployeeModal(""));
    $(document).on("click", ".btn-add-emp-branch", function () {
        openAddEmployeeModal(String($(this).data("branch-id") || ""));
    });

    $(document).on("click", ".btn-edit-emp", function () {
        const emp = findEmployeeById($(this).data("id"));
        if (!emp) return;
        $("#empId").val(emp.id);
        $("#employeeModalTitle").html('<i class="bi bi-pencil-square text-primary me-2"></i>Edit Employee');
        $("#empName").val(emp.name);
        $("#empDesignation").val(emp.designation || "");
        $("#empBranch").val(String(emp.branch_id));
        $("#empSalary").val(emp.base_salary);
        $("#empPhone").val(emp.phone || "");
        $("#empCnic").val(emp.cnic || "");
        $("#empJoiningDate").val(emp.joining_date || "");
        const hrs = emp.daily_working_hours != null ? emp.daily_working_hours : 8;
        $("#empDailyHours").val(hrs);
        $("#empWorkingDays").val(emp.working_days_per_month != null ? emp.working_days_per_month : 30);
        const mult = emp.overtime_multiplier != null ? emp.overtime_multiplier : 1.5;
        $("#empOtMultiplier").val(String(mult));
        $("#empCustomOtRate").val(emp.custom_overtime_rate != null ? emp.custom_overtime_rate : "");

        // Parse saved shift_timing into Start & End pickers
        const parsedShift = parseShiftRange(emp.shift_timing);
        if (parsedShift) {
            $("#empShiftStart").val(parsedShift.start);
            $("#empShiftEnd").val(parsedShift.end);
        } else {
            $("#empShiftStart").val("09:00");
            $("#empShiftEnd").val(addHoursToTime("09:00", hrs));
        }

        // Only expand Advanced OT override if employee uses custom rate or non-1.5x multiplier
        if ((emp.custom_overtime_rate && emp.custom_overtime_rate > 0) || Math.abs(mult - 1.5) > 0.001) {
            $("#empAdvancedOtWrap").addClass("show");
        } else {
            $("#empAdvancedOtWrap").removeClass("show");
        }

        $("#empNotes").val(emp.notes || "");
        updateEmpOtFormulaPreview();
        $("#employeeModal").modal("show");
    });

    $("#btnSaveEmployee").on("click", function () {
        const id = $("#empId").val();
        const customOtRaw = $("#empCustomOtRate").val().trim();
        const sTime = $("#empShiftStart").val();
        const eTime = $("#empShiftEnd").val();
        const shiftTimingStr = (sTime && eTime) ? `${to12h(sTime)} - ${to12h(eTime)}` : "";

        const payload = {
            name: $("#empName").val().trim(),
            designation: $("#empDesignation").val().trim(),
            branch_id: $("#empBranch").val(),
            base_salary: parseFloat($("#empSalary").val()),
            phone: $("#empPhone").val().trim(),
            cnic: $("#empCnic").val().trim(),
            joining_date: $("#empJoiningDate").val() || null,
            daily_working_hours: parseFloat($("#empDailyHours").val()) || 8,
            working_days_per_month: parseInt($("#empWorkingDays").val(), 10) || 30,
            overtime_multiplier: parseFloat($("#empOtMultiplier").val()) || 1,
            shift_timing: shiftTimingStr,
            custom_overtime_rate: customOtRaw !== "" ? parseFloat(customOtRaw) : null,
            notes: $("#empNotes").val().trim()
        };

        if (!payload.name || !payload.branch_id || isNaN(payload.base_salary) || payload.base_salary < 0) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Name, Branch, and a valid Salary are required.");
            return;
        }

        const $btn = $(this).prop("disabled", true);
        const req = id
            ? axios.put(`/admin/api/payroll/employees/${id}`, payload)
            : axios.post("/admin/api/payroll/employees", payload);

        req.then(res => {
            $("#employeeModal").modal("hide");
            if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Saved!");
            loadPayroll();
        })
        .catch(err => {
            if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to save employee.");
        })
        .finally(() => $btn.prop("disabled", false));
    });

    // =====================================================
    // LOG EMPLOYEE OVERTIME MODAL (CLEAN & DIRECT)
    // =====================================================
    let otCalcMode = "AUTO";        // "AUTO" | "MANUAL"
    let otPayoutMode = "PAYROLL_ACCRUED"; // "PAYROLL_ACCRUED" | "CASH_EXPENSE"

    function getAllActiveEmployeesFlat() {
        const list = [];
        ((payrollData && payrollData.directory_by_branch) || []).forEach(b => {
            (b.employees || []).forEach(e => {
                if (e.is_active) list.push(e);
            });
        });
        return list;
    }

    function getSelectedOtHours() {
        let h = parseInt($("#otHoursSel").val(), 10);
        let m = parseInt($("#otMinsSel").val(), 10);
        h = isNaN(h) ? 0 : Math.max(0, Math.min(24, h));
        m = isNaN(m) ? 0 : Math.max(0, Math.min(59, m));
        return Math.round((h + m / 60) * 10000) / 10000;
    }

    function updateOvertimeModalCalc(autoFillAmount = true) {
        const empId = $("#otEmployeeSelect").val();
        const emp = findEmployeeById(empId);
        const $box = $("#otModalFormulaBox");

        if (!emp) {
            if (autoFillAmount) $("#otAmountInput").val("");
            $box.html('<i class="bi bi-info-circle me-1"></i>Formula: Hourly Rate &times; 1.5 &times; OT Hours &mdash; edit amount directly to override.');
            return;
        }

        const rate = Number(emp.hourly_ot_rate || 0);
        const mult = Number(emp.overtime_multiplier || 1.5);
        const hrs = getSelectedOtHours();
        const autoAmt = (hrs > 0 && rate > 0) ? Math.round(rate * hrs) : 0;

        if (autoFillAmount) {
            otCalcMode = "AUTO";
            $("#otAmountInput").val(autoAmt > 0 ? autoAmt : "");
        }

        const curAmt = parseFloat($("#otAmountInput").val()) || 0;
        const multTxt = `${mult}&times;`;
        if (otCalcMode === "MANUAL" && curAmt > 0 && Math.abs(curAmt - autoAmt) > 1) {
            $box.html(
                `<i class="bi bi-pencil-square text-warning-emphasis me-1"></i>Manual override: <strong>${fmtRs(curAmt)}</strong> ` +
                `<span class="text-muted">(${multTxt} auto for ${fmtDurHours(hrs)}: ${fmtRs(autoAmt)})</span>`
            );
        } else if (hrs > 0 && rate > 0) {
            $box.html(
                `<i class="bi bi-info-circle text-primary me-1"></i>${escH(emp.ot_formula_admin || `Hourly Rate × ${mult}`)} &times; ${fmtDurHours(hrs)} = <strong class="text-success">${fmtRs(autoAmt)}</strong>`
            );
        } else {
            $box.html(`<i class="bi bi-info-circle me-1"></i>Enter duration or type a manual Rupee amount.`);
        }
    }

    function setOtPayoutMode(mode) {
        otPayoutMode = mode;
        const isCash = mode === "CASH_EXPENSE";
        $(".ot-admin-payout-btn").each(function () {
            const active = $(this).data("payout") === mode;
            $(this)
                .toggleClass("btn-success", active && !isCash)
                .toggleClass("btn-primary", active && isCash)
                .toggleClass("btn-outline-secondary", !active);
        });
        $("#otPaymentMethodWrap").toggle(isCash);
    }

    function openOvertimeModal(presetEmpId = "") {
        const emps = getAllActiveEmployeesFlat();
        const $sel = $("#otEmployeeSelect");
        if (!emps.length) {
            if (typeof showToastMessage === "function") showToastMessage("error", "No active employees found. Please add employees first.");
            return;
        }
        $sel.html(
            '<option value="">-- Select Employee --</option>' +
            emps.map(e =>
                `<option value="${e.id}">${escH(e.name)} (${escH(e.branch_short || e.branch_name)})</option>`
            ).join("")
        );
        if (presetEmpId) $sel.val(String(presetEmpId));

        $("#otWorkDate").val((payrollData && payrollData.today_str) || getTodayDateStr());
        $("#otHoursSel").val("1");
        $("#otMinsSel").val("0");
        $("#otPaymentMethod").val("Cash");
        $("#otReasonInput").val("");

        setOtPayoutMode("PAYROLL_ACCRUED");
        updateOvertimeModalCalc(true);
        $("#overtimeModal").modal("show");
    }

    $("#btnOpenLogOvertimeTop, #btnOpenLogOvertime, #btnOpenLogOvertimeTab").on("click", () => openOvertimeModal(""));
    $(document).on("click", ".btn-quick-ot", function () {
        openOvertimeModal(String($(this).data("emp-id") || ""));
    });

    $(document).on("click", ".ot-admin-payout-btn", function () {
        setOtPayoutMode($(this).data("payout"));
    });

    $("#otEmployeeSelect, #otHoursSel, #otMinsSel").on("input change", function () {
        updateOvertimeModalCalc(true);
    });

    $("#otAmountInput").on("input", function () {
        const emp = findEmployeeById($("#otEmployeeSelect").val());
        const hrs = getSelectedOtHours();
        const curAmt = parseFloat($(this).val());
        if (emp && hrs > 0 && !isNaN(curAmt)) {
            const autoAmt = Math.round(Number(emp.hourly_ot_rate || 0) * hrs);
            otCalcMode = Math.abs(curAmt - autoAmt) > 1 ? "MANUAL" : "AUTO";
        } else {
            otCalcMode = "MANUAL";
        }
        updateOvertimeModalCalc(false);
    });

    $("#btnSaveOvertime").on("click", function () {
        const empId = $("#otEmployeeSelect").val();
        if (!empId) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Please select an employee.");
            return;
        }
        const hoursVal = getSelectedOtHours();
        const amountVal = parseFloat($("#otAmountInput").val());
        if (isNaN(amountVal) || amountVal <= 0) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Please enter a valid overtime amount (> Rs. 0).");
            return;
        }

        const payload = {
            employee_id: Number(empId),
            payout_mode: otPayoutMode,
            calculation_mode: otCalcMode,
            work_date: $("#otWorkDate").val() || getTodayDateStr(),
            hours: hoursVal > 0 ? hoursVal : null,
            amount: amountVal,
            payment_method: $("#otPaymentMethod").val() || "Cash",
            reason: $("#otReasonInput").val().trim()
        };

        const $btn = $(this).prop("disabled", true);
        axios.post("/admin/api/payroll/overtime", payload)
            .then(res => {
                $("#overtimeModal").modal("hide");
                if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Overtime saved!");
                loadPayroll();
            })
            .catch(err => {
                if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to save overtime.");
            })
            .finally(() => $btn.prop("disabled", false));
    });

    $(document).on("click", ".btn-delete-ot", function () {
        const id = $(this).data("id");
        const name = $(this).data("name") || "Employee";
        const amt = $(this).data("amount") || 0;
        Swal.fire({
            title: `Delete Overtime for ${name}?`,
            text: `This will remove the ${fmtRs(amt)} overtime entry (and its linked Cash Expense if paid same-day).`,
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#dc2626",
            confirmButtonText: "Yes, Delete"
        }).then(r => {
            if (!r.isConfirmed) return;
            axios.delete(`/admin/api/payroll/overtime/${id}`)
                .then(res => {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Deleted.");
                    loadPayroll();
                })
                .catch(err => {
                    if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to delete overtime.");
                });
        });
    });

    $(document).on("click", ".btn-toggle-emp", function () {
        const id = $(this).data("id");
        const isActive = String($(this).data("active")) === "1";
        const name = $(this).data("name");
        Swal.fire({
            title: isActive ? `Deactivate ${name}?` : `Reactivate ${name}?`,
            text: isActive ? "Inactive employees won't appear in salary cycles or counter advance dropdown." : "Employee will be restored to active payroll.",
            icon: "question",
            showCancelButton: true,
            confirmButtonColor: isActive ? "#dc2626" : "#059669",
            confirmButtonText: isActive ? "Yes, Deactivate" : "Yes, Reactivate"
        }).then(r => {
            if (!r.isConfirmed) return;
            axios.put(`/admin/api/payroll/employees/${id}`, { is_active: !isActive })
                .then(res => {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Updated.");
                    loadPayroll();
                })
                .catch(err => {
                    if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed.");
                });
        });
    });

    // =====================================================
    // INDIVIDUAL & JOINT SALARY INCREMENT MODAL
    // =====================================================
    function updateIncrementPreview() {
        const scope = $("#incScope").val();
        const mode = $("input[name='incMode']:checked").val();
        const val = parseFloat($("#incValueInput").val());
        const $box = $("#incPreviewBox");

        if (isNaN(val) || val === 0) {
            $box.hide();
            return;
        }

        if (scope === "INDIVIDUAL") {
            const curr = parseFloat($("#incTargetCurrSal").data("val") || 0);
            const delta = mode === "PERCENT" ? Math.round(curr * val / 100) : val;
            const next = Math.max(0, curr + delta);
            $box.html(`<strong>Preview:</strong> ${fmtRs(curr)} &rarr; <strong>${fmtRs(next)}</strong> (${fmtRs(delta, true)})`).show();
        } else {
            const selVal = $("#incJointScopeSelect").val() || "ALL";
            const branches = (payrollData && payrollData.directory_by_branch) || [];
            let targetEmps = [];
            branches.forEach(b => {
                if (selVal === "ALL" || selVal === `BRANCH:${b.branch_id}`) {
                    targetEmps = targetEmps.concat((b.employees || []).filter(e => e.is_active));
                }
            });
            const totDelta = targetEmps.reduce((acc, e) => {
                const d = mode === "PERCENT" ? Math.round((e.base_salary || 0) * val / 100) : val;
                return acc + d;
            }, 0);
            $box.html(`<strong>Preview:</strong> Applies to <strong>${targetEmps.length}</strong> active employee(s). Monthly payroll impact: <strong>${fmtRs(totDelta, true)}</strong>`).show();
        }
    }

    $(document).on("click", ".btn-indiv-increment", function () {
        const id = $(this).data("id");
        const name = $(this).data("name");
        const sal = Number($(this).data("salary") || 0);
        $("#incScope").val("INDIVIDUAL");
        $("#incEmployeeId").val(id);
        $("#incModalTitle").html('<i class="bi bi-graph-up-arrow me-1"></i>Individual Salary Increment');
        $("#incIndividualBanner").show();
        $("#incJointControls").hide();
        $("#incTargetEmpName").text(name);
        $("#incTargetCurrSal").text(fmtRs(sal)).data("val", sal);
        $("#incModePercent").prop("checked", true).trigger("change");
        $("#incValueInput").val("");
        $("#incEffectiveDate").val(getTodayDateStr());
        $("#incNoteInput").val("");
        $("#incPreviewBox").hide();
        $("#incrementModal").modal("show");
    });

    function openJointIncrementModal(presetBranchId = "") {
        $("#incScope").val("JOINT");
        $("#incEmployeeId").val("");
        $("#incModalTitle").html('<i class="bi bi-graph-up-arrow me-1"></i>Joint / Bulk Salary Increment');
        $("#incIndividualBanner").hide();
        $("#incJointControls").show();
        $("#incJointScopeSelect").val(presetBranchId ? `BRANCH:${presetBranchId}` : "ALL");
        $("#incModePercent").prop("checked", true).trigger("change");
        $("#incValueInput").val("");
        $("#incEffectiveDate").val(getTodayDateStr());
        $("#incNoteInput").val("");
        $("#incPreviewBox").hide();
        $("#incrementModal").modal("show");
    }

    $("#btnOpenJointIncrement").on("click", () => openJointIncrementModal(selectedBranchId || ""));
    $(document).on("click", ".btn-branch-increment", function () {
        openJointIncrementModal(String($(this).data("branch-id") || ""));
    });

    $("input[name='incMode']").on("change", function () {
        const isPct = $(this).val() === "PERCENT";
        $("#incValueLabel").text(isPct ? "Increment Percentage (%)" : "Fixed Amount Increase (Rs.)");
        $("#incValueInput").attr("placeholder", isPct ? "e.g. 10" : "e.g. 5000");
        updateIncrementPreview();
    });
    $("#incValueInput, #incJointScopeSelect").on("input change", updateIncrementPreview);

    $("#btnApplyIncrement").on("click", function () {
        const mode = $("input[name='incMode']:checked").val();
        const val = parseFloat($("#incValueInput").val());
        if (isNaN(val) || val === 0) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Enter a valid non-zero increment value.");
            return;
        }

        const payload = {
            increment_mode: mode,
            increment_value: val,
            effective_date: $("#incEffectiveDate").val() || getTodayDateStr(),
            note: $("#incNoteInput").val().trim()
        };

        if ($("#incScope").val() === "INDIVIDUAL") {
            payload.scope = "INDIVIDUAL";
            payload.employee_id = $("#incEmployeeId").val();
        } else {
            const selVal = $("#incJointScopeSelect").val() || "ALL";
            if (selVal.startsWith("BRANCH:")) {
                payload.scope = "BRANCH";
                payload.branch_id = selVal.split(":")[1];
            } else {
                payload.scope = "ALL";
            }
        }

        const $btn = $(this).prop("disabled", true);
        axios.post("/admin/api/payroll/increments", payload)
            .then(res => {
                $("#incrementModal").modal("hide");
                if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Increment applied!");
                loadPayroll();
            })
            .catch(err => {
                if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to apply increment.");
            })
            .finally(() => $btn.prop("disabled", false));
    });

    // =====================================================
    // ISSUE SALARIES -> SETTLE ADVANCES, RESET CYCLE & POST TO FINANCIALS
    // =====================================================
    function openIssueModal(branchIdOpt = "") {
        if (!payrollData) return;
        const targetBid = branchIdOpt || selectedBranchId || "";
        $("#issueBranchIdFilter").val(targetBid);

        const branches = (payrollData.payroll_by_branch || []).filter(b =>
            (!targetBid || String(b.branch_id) === String(targetBid)) && b.employees_count > 0
        );

        let totDispToPost = 0;
        const rowsHtml = branches.map(b => {
            totDispToPost += Number(b.dispatchable_total || 0);
            const otAcc = Number(b.overtime_accrued_total || 0);
            return `
                <tr>
                    <td class="fw-semibold">${escH(b.branch_name)}</td>
                    <td class="text-center">${b.employees_count}</td>
                    <td class="text-end tabular-nums">${fmtRs(b.gross_total)}</td>
                    <td class="text-end tabular-nums text-primary fw-semibold">${otAcc > 0 ? `+${fmtRs(otAcc)}` : "Rs. 0"}</td>
                    <td class="text-end tabular-nums text-danger">${b.advances_total > 0 ? `-${fmtRs(b.advances_total)}` : "Rs. 0"}</td>
                    <td class="text-end tabular-nums fw-bold text-success">${fmtRs(b.dispatchable_total)}</td>
                    <td class="text-center"><span class="badge bg-success">Settle &amp; Reset Cycle</span></td>
                </tr>
            `;
        }).join("");

        $("#issuePreviewBody").html(
            rowsHtml || '<tr><td colspan="7" class="text-center text-muted py-3">No active employees to issue salaries for.</td></tr>'
        );

        if (branches.length > 0) {
            $("#issuePreviewBody").append(`
                <tr class="table-light fw-bold">
                    <td colspan="5">Total Net Dispatchable Salary to Post in Financials (${branches.length} branch)</td>
                    <td class="text-end tabular-nums text-success fs-6">${fmtRs(totDispToPost)}</td>
                    <td></td>
                </tr>
            `);
            $("#btnConfirmIssueSalaries").prop("disabled", false);
        } else {
            $("#btnConfirmIssueSalaries").prop("disabled", true);
        }

        function defaultPostingDateForMonth(ym) {
            const todayStr = payrollData.today_str || getTodayDateStr();
            const curYm = todayStr.slice(0, 7);
            if (ym && ym < curYm && /^\d{4}-\d{2}$/.test(ym)) {
                const [y, m] = ym.split("-").map(Number);
                const lastD = new Date(y, m, 0).getDate();
                return `${y}-${String(m).padStart(2, "0")}-${String(lastD).padStart(2, "0")}`;
            }
            return todayStr;
        }

        const initYm = payrollData.suggested_month || (payrollData.today_str || getTodayDateStr()).slice(0, 7);
        $("#issueSalaryMonthInput").val(initYm);
        $("#issueCycleLabelInput").val(payrollData.suggested_cycle_label || "");
        $("#issueDateInput").val(defaultPostingDateForMonth(initYm));
        $("#issuePaymentMethod").val("Cash");
        $("#issueNotesInput").val("");
        $("#issueSalariesModal").modal("show");
    }

    $("#issueSalaryMonthInput").on("change", function () {
        const ym = ($(this).val() || "").trim();
        if (!/^\d{4}-\d{2}$/.test(ym)) return;
        const [y, m] = ym.split("-").map(Number);
        const dt = new Date(y, m - 1, 1);
        const monthNames = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
        $("#issueCycleLabelInput").val(`${monthNames[dt.getMonth()]} ${y}`);
        const todayStr = (payrollData && payrollData.today_str) || getTodayDateStr();
        const curYm = todayStr.slice(0, 7);
        if (ym < curYm) {
            const lastD = new Date(y, m, 0).getDate();
            $("#issueDateInput").val(`${y}-${String(m).padStart(2, "0")}-${String(lastD).padStart(2, "0")}`);
        } else {
            $("#issueDateInput").val(todayStr);
        }
    });

    $("#btnOpenIssueAllModal").on("click", () => openIssueModal(""));
    $(document).on("click", ".btn-issue-single-branch", function () {
        openIssueModal(String($(this).data("branch-id") || ""));
    });

    $("#btnConfirmIssueSalaries").on("click", function () {
        const cycleLabel = $("#issueCycleLabelInput").val().trim();
        if (!cycleLabel) {
            if (typeof showToastMessage === "function") showToastMessage("error", "Please enter a Salary Period Label (e.g. November 2026).");
            return;
        }
        const $btn = $(this).prop("disabled", true);
        axios.post("/admin/api/payroll/issue", {
            month: $("#issueSalaryMonthInput").val() || (payrollData && payrollData.suggested_month) || "",
            cycle_label: cycleLabel,
            branch_id: $("#issueBranchIdFilter").val() || null,
            issue_date: $("#issueDateInput").val() || getTodayDateStr(),
            payment_method: $("#issuePaymentMethod").val(),
            notes: $("#issueNotesInput").val().trim()
        })
            .then(res => {
                $("#issueSalariesModal").modal("hide");
                if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Salaries issued!");
                loadPayroll();
            })
            .catch(err => {
                if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to issue salaries.");
            })
            .finally(() => $btn.prop("disabled", false));
    });

    $(document).on("click", ".btn-reverse-issuance", function () {
        const id = $(this).data("id");
        const branchName = $(this).data("branch");
        const label = $(this).data("label") || "";
        Swal.fire({
            title: `Reverse ${branchName} (${label}) Payout?`,
            text: "This removes the linked Staff Salaries expense from Financials and restores all deducted advances back to the Current Open Cycle.",
            icon: "warning",
            showCancelButton: true,
            confirmButtonColor: "#dc2626",
            confirmButtonText: "Yes, Reverse Payout"
        }).then(r => {
            if (!r.isConfirmed) return;
            axios.post(`/admin/api/payroll/issuances/${id}/reverse`)
                .then(res => {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.data.message || "Reversed.");
                    loadPayroll();
                })
                .catch(err => {
                    if (typeof showToastMessage === "function") showToastMessage("error", err.response?.data?.error || "Failed to reverse.");
                });
        });
    });

    // =====================================================
    // PRINT ACCOUNTANT DISPATCH SHEET & EXCEL EXPORT
    // =====================================================
    $("#btnPrintDispatchSheet").on("click", function () {
        const url = `/admin/payroll/dispatch-sheet?branch_id=${encodeURIComponent(selectedBranchId || "")}`;
        window.open(url, "_blank");
    });

    $("#btnExportPayrollExcel").on("click", function () {
        if (!payrollData || typeof XLSX === "undefined") return;
        const wb = XLSX.utils.book_new();
        const headers = [
            "Branch", "S.No", "Employee Name", "Designation",
            "Schedule & OT Rate", "Original Salary (Rs.)",
            "Accrued OT (+Rs.)", "Unsettled Advances (Date/Time & Issued By)",
            "Total Advances (-Rs.)", "Dispatchable Salary (Rs.)"
        ];
        const rows = [];
        (payrollData.payroll_by_branch || []).forEach(b => {
            (b.employees || []).forEach((e, idx) => {
                const advTxt = (e.advances || []).map(a => `Rs.${a.amount} (${a.date_time}, By: ${a.issued_by})`).join(" | ") || "None";
                const schedTxt = `${e.daily_working_hours || 8}h/d x ${e.working_days_per_month || 30}d (Rs.${Number(e.hourly_ot_rate || 0).toFixed(0)}/hr)`;
                rows.push([
                    b.branch_name, idx + 1, e.name, e.designation || "-",
                    schedTxt, e.original_salary, e.accrued_overtime_total || 0,
                    advTxt, e.advances_total, e.dispatchable_salary
                ]);
            });
        });
        const ws = XLSX.utils.aoa_to_sheet([headers, ...rows]);
        ws["!cols"] = [
            { wch: 24 }, { wch: 6 }, { wch: 24 }, { wch: 20 },
            { wch: 24 }, { wch: 18 }, { wch: 16 },
            { wch: 46 }, { wch: 18 }, { wch: 20 }
        ];
        XLSX.utils.book_append_sheet(wb, ws, "Current Open Cycle");
        XLSX.writeFile(wb, `TMC_Payroll_OpenCycle_${getTodayDateStr()}.xlsx`);
    });

    // =====================================================
    // BIOMETRIC ATTENDANCE MACHINE TAB
    // =====================================================
    function loadAttendanceTab() {
        const dateVal = $("#attDateInput").val() || getTodayDateStr();
        $("#attDateInput").val(dateVal);
        axios.get("/admin/api/payroll/attendance/overview", {
            params: { branch_id: selectedBranchId || "", date: dateVal }
        }).then(res => {
            const d = res.data || {};
            const sum = d.summary || {};
            $("#attActiveMachines").text(sum.devices_active || 0);
            $("#attPresentCount").text(sum.present || 0);
            $("#attAbsentCount").text(sum.absent || 0);
            $("#badgeAttendanceDevices").text(sum.devices_total || 0);

            const devices = d.devices || [];
            if (!devices.length) {
                $("#attDevicesBody").html('<tr><td colspan="8" class="text-center py-4 text-muted">No biometric machines registered yet. Click "Add Biometric Machine" to generate an API key.</td></tr>');
            } else {
                $("#attDevicesBody").html(devices.map(dev => `
                    <tr>
                        <td class="fw-semibold">${escH(dev.name)}</td>
                        <td>${escH(dev.branch_name)}</td>
                        <td><span class="small">${escH(dev.device_model || "-")}</span>${dev.device_serial ? `<div class="text-muted" style="font-size:0.72rem;">S/N: ${escH(dev.device_serial)}</div>` : ""}</td>
                        <td><code>${escH(dev.ip_address || "-")}:${escH(dev.port || 4370)}</code></td>
                        <td>
                            <div class="d-flex align-items-center gap-1">
                                <code class="small text-truncate" style="max-width:150px;">${escH(dev.api_key)}</code>
                                <button type="button" class="btn btn-xs btn-outline-secondary btn-copy-bio-key" data-key="${escH(dev.api_key)}" title="Copy API Key"><i class="bi bi-clipboard"></i></button>
                            </div>
                        </td>
                        <td class="small">${escH(dev.last_sync_at)}</td>
                        <td>${dev.is_active ? '<span class="badge bg-success-subtle text-success">Active</span>' : '<span class="badge bg-secondary-subtle text-secondary">Disabled</span>'}</td>
                        <td class="text-center">
                            <button type="button" class="btn btn-sm btn-outline-secondary btn-toggle-bio-dev me-1" data-id="${dev.id}" title="Toggle Active"><i class="bi bi-power"></i></button>
                            <button type="button" class="btn btn-sm btn-outline-danger btn-del-bio-dev" data-id="${dev.id}" title="Delete"><i class="bi bi-trash"></i></button>
                        </td>
                    </tr>
                `).join(""));
            }

            const daily = d.daily_attendance || [];
            if (!daily.length) {
                $("#attDailyBody").html('<tr><td colspan="8" class="text-center py-4 text-muted">No active employees in selected branch.</td></tr>');
            } else {
                $("#attDailyBody").html(daily.map(row => {
                    const badgeCls = row.status === "Present" ? "bg-success-subtle text-success" : (row.status === "Single Punch" ? "bg-warning-subtle text-warning" : "bg-secondary-subtle text-secondary");
                    return `
                        <tr>
                            <td><div class="fw-semibold">${escH(row.name)}</div><div class="text-muted" style="font-size:0.74rem;">${escH(row.designation)}</div></td>
                            <td>${escH(row.branch_name)}</td>
                            <td>
                                <div class="input-group input-group-sm" style="max-width:170px;">
                                    <input type="text" class="form-control bio-badge-input" data-emp-id="${row.employee_id}" value="${escH(row.biometric_user_id)}" placeholder="e.g. 101">
                                    <button type="button" class="btn btn-outline-primary btn-save-bio-badge" data-emp-id="${row.employee_id}" title="Save Badge ID"><i class="bi bi-check-lg"></i></button>
                                </div>
                            </td>
                            <td class="small">${escH(row.shift_timing)}</td>
                            <td class="small fw-semibold">${escH(row.check_in || "-")}</td>
                            <td class="small fw-semibold">${escH(row.check_out || "-")}</td>
                            <td class="small">${row.worked_hours != null ? `${row.worked_hours} hrs` : "-"}</td>
                            <td><span class="badge ${badgeCls}">${escH(row.status)}</span></td>
                        </tr>
                    `;
                }).join(""));
            }

            const punches = d.recent_punches || [];
            if (!punches.length) {
                $("#attPunchesBody").html('<tr><td colspan="6" class="text-center py-4 text-muted">No attendance punches recorded yet.</td></tr>');
            } else {
                $("#attPunchesBody").html(punches.map(p => `
                    <tr>
                        <td class="small">${escH(p.punch_time)}</td>
                        <td class="fw-semibold">${escH(p.employee_name)}</td>
                        <td><code>${escH(p.biometric_user_id)}</code></td>
                        <td class="small">${escH(p.device_name)} (${escH(p.branch_name)})</td>
                        <td><span class="badge bg-info-subtle text-info">${escH(p.punch_type)}</span></td>
                        <td class="small">${escH(p.verify_mode)} <span class="text-muted">(${escH(p.source)})</span></td>
                    </tr>
                `).join(""));
            }
        }).catch(() => {
            if (typeof toastr !== "undefined") toastr.error("Failed to load attendance data.");
        });
    }

    $(document).on("click", ".btn-copy-bio-key", function () {
        const key = $(this).data("key");
        if (navigator.clipboard && key) {
            navigator.clipboard.writeText(key);
            if (typeof toastr !== "undefined") toastr.success("Machine API key copied.");
        }
    });

    $(document).on("click", ".btn-save-bio-badge", function () {
        const empId = $(this).data("emp-id");
        const val = $(`.bio-badge-input[data-emp-id="${empId}"]`).val();
        axios.put(`/admin/api/payroll/attendance/employees/${empId}/biometric-id`, { biometric_user_id: val })
            .then(() => {
                if (typeof toastr !== "undefined") toastr.success("Biometric badge ID saved.");
                loadAttendanceTab();
            })
            .catch(err => {
                if (typeof toastr !== "undefined") toastr.error(err?.response?.data?.error || "Failed to save badge ID.");
            });
    });

    $(document).on("click", ".btn-toggle-bio-dev", function () {
        const id = $(this).data("id");
        axios.post(`/admin/api/payroll/attendance/devices/${id}/toggle`).then(loadAttendanceTab);
    });

    $(document).on("click", ".btn-del-bio-dev", function () {
        const id = $(this).data("id");
        if (!confirm("Remove this biometric machine?")) return;
        axios.delete(`/admin/api/payroll/attendance/devices/${id}`).then(() => {
            if (typeof toastr !== "undefined") toastr.success("Machine removed.");
            loadAttendanceTab();
        });
    });

    $("#btnOpenAddDeviceModal").on("click", function () {
        $("#bioDevName, #bioDevModel, #bioDevSerial, #bioDevIp").val("");
        $("#bioDevPort").val("4370");
        if (selectedBranchId) $("#bioDevBranch").val(selectedBranchId);
        bootstrap.Modal.getOrCreateInstance(document.getElementById("biometricDeviceModal")).show();
    });

    $("#btnSaveBioDevice").on("click", function () {
        axios.post("/admin/api/payroll/attendance/devices", {
            name: $("#bioDevName").val(),
            branch_id: $("#bioDevBranch").val(),
            device_model: $("#bioDevModel").val(),
            device_serial: $("#bioDevSerial").val(),
            ip_address: $("#bioDevIp").val(),
            port: $("#bioDevPort").val()
        }).then(() => {
            bootstrap.Modal.getOrCreateInstance(document.getElementById("biometricDeviceModal")).hide();
            if (typeof toastr !== "undefined") toastr.success("Biometric machine registered.");
            loadAttendanceTab();
        }).catch(err => {
            if (typeof toastr !== "undefined") toastr.error(err?.response?.data?.error || "Failed to register machine.");
        });
    });

    $("#btnOpenManualPunchModal").on("click", function () {
        const emps = (payrollData && payrollData.employees) ? payrollData.employees.filter(e => e.is_active) : [];
        $("#punchEmpSelect").html(emps.map(e => `<option value="${e.id}">${escH(e.name)} (${escH(e.branch_name || "")})</option>`).join(""));
        const now = new Date();
        const localIso = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
        $("#punchTimeInput").val(localIso);
        bootstrap.Modal.getOrCreateInstance(document.getElementById("manualPunchModal")).show();
    });

    $("#btnSaveManualPunch").on("click", function () {
        axios.post("/admin/api/payroll/attendance/punches", {
            employee_id: $("#punchEmpSelect").val(),
            punch_type: $("#punchTypeSelect").val(),
            punch_time: $("#punchTimeInput").val()
        }).then(() => {
            bootstrap.Modal.getOrCreateInstance(document.getElementById("manualPunchModal")).hide();
            if (typeof toastr !== "undefined") toastr.success("Attendance punch saved.");
            loadAttendanceTab();
        }).catch(err => {
            if (typeof toastr !== "undefined") toastr.error(err?.response?.data?.error || "Failed to record punch.");
        });
    });

    $("#attDateInput").on("change", loadAttendanceTab);

    // =====================================================
    // TAB & FILTER BINDINGS
    // =====================================================
    $(document).ready(function () {
        $(".pr-tab-pill").on("click", function () {
            $(".pr-tab-pill").removeClass("active");
            $(this).addClass("active");
            activeTab = $(this).data("tab");
            $("#panePayroll, #paneOvertime, #paneHistory, #paneDirectory, #paneIncrements, #paneAttendance").hide();
            if (activeTab === "payroll") $("#panePayroll").show();
            else if (activeTab === "overtime") $("#paneOvertime").show();
            else if (activeTab === "history") $("#paneHistory").show();
            else if (activeTab === "directory") $("#paneDirectory").show();
            else if (activeTab === "attendance") { $("#paneAttendance").show(); loadAttendanceTab(); }
            else $("#paneIncrements").show();
        });

        $(document).on("click", ".pr-branch-btn", function () {
            const clicked = String($(this).data("branch-id") ?? "");
            if (clicked !== "" && clicked === selectedBranchId) selectedBranchId = "";
            else selectedBranchId = clicked;
            $(".pr-branch-btn").removeClass("active");
            $(`.pr-branch-btn[data-branch-id="${selectedBranchId}"]`).addClass("active");
            loadPayroll();
            if (activeTab === "attendance") loadAttendanceTab();
        });

        $("#btnPrRefresh").on("click", loadPayroll);
        $("#chkShowInactive").on("change", loadPayroll);
        $("#empSearchInput").on("input", renderDirectoryTab);
        $("#incSearchInput").on("input", renderIncrementHistoryTab);
        $("#otSearchInput").on("input", renderOvertimeHistoryTab);

        loadPayroll();
    });
})();
