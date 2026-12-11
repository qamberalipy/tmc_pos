$(document).ready(function () {
    // --- Utility stubs (match the rest of the app) ---
    if (typeof window.myshowLoader !== "function") window.myshowLoader = function () {};
    if (typeof window.myhideLoader !== "function") window.myhideLoader = function () {};
    if (typeof window.showToastMessage !== "function") window.showToastMessage = function (t, m) { console.log(t, m); };

    const baseUrl = window.baseUrl || "";
    const cfg = window.MEL_CONFIG || { isAdmin: false, currentBranchId: null };
    let lastData = null; // keep last fetched data for export
    let selectedBranchId = ""; // Admin defaults to All Branches (Consolidated)
    let pendingHighlightRef = ""; // Optional ?highlight=EXP-xx from global search

    function escH(str) {
        return String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    // --- Default month to current lab-day (shift back 1 day if local hour < 4) ---
    (function initMonth() {
        const now = new Date();
        if (now.getHours() < 4) {
            now.setDate(now.getDate() - 1);
        }
        const mm = ("0" + (now.getMonth() + 1)).slice(-2);
        $("#monthPicker").val(now.getFullYear() + "-" + mm);
    })();

    function syncBranchButtonsUI() {
        $(".mel-branch-btn").removeClass("active");
        $(`.mel-branch-btn[data-branch-id="${selectedBranchId}"]`).addClass("active");
    }

    // --- Events ---
    $("#searchBtn").on("click", loadReport);
    $("#monthPicker").on("change", function () {
        if (!$("#expenseHeadSelect").val()) {
            loadReport();
        }
    });

    $("#expenseHeadSelect").on("change", function () {
        const headId = $(this).val();
        const isHeadMode = !!headId;
        $("#monthPicker").prop("disabled", isHeadMode);
        $("#melAllDatesBadge").toggleClass("d-none", !isHeadMode);
        loadReport();
    });

    $(document).on("click", ".mel-branch-btn", function () {
        const clickedId = String($(this).data("branch-id") ?? "");
        if (clickedId !== "" && clickedId === selectedBranchId) {
            selectedBranchId = "";
        } else {
            selectedBranchId = clickedId;
        }
        syncBranchButtonsUI();
        loadReport();
    });

    $(document).on("click", ".mel-head-link", function () {
        const hid = String($(this).data("head-id") || "");
        if (!hid) return;
        $("#expenseHeadSelect").val(hid).trigger("change");
    });

    // =============== FETCH & RENDER ===============
    function loadReport() {
        const month = $("#monthPicker").val();
        const expenseHeadId = $("#expenseHeadSelect").val() || "";

        if (!expenseHeadId && !month) {
            showToastMessage("error", "Please select a month or an expense head.");
            return;
        }

        const params = {};
        if (month) params.month = month;
        if (expenseHeadId) params.expense_head_id = expenseHeadId;
        if (cfg.isAdmin && selectedBranchId) params.branch_id = selectedBranchId;

        myshowLoader();
        axios.get(baseUrl + "/transactions/monthly-expense-log/data", { params })
            .then(res => {
                lastData = res.data;
                renderReport(lastData);
            })
            .catch(err => {
                console.error("Failed to load expense log:", err);
                showToastMessage("error", "Failed to load report data.");
                $("#reportRoot").html('<div class="mel-empty">Error loading data.</div>');
            })
            .finally(() => myhideLoader());
    }

    function fmtMoney(n) {
        return "Rs. " + Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }

    function fmtMonthLabel(monthStr) {
        if (!monthStr) return "";
        const [y, m] = monthStr.split("-");
        const months = ["January","February","March","April","May","June","July","August","September","October","November","December"];
        return (months[parseInt(m, 10) - 1] || m) + " " + y;
    }

    function fmtDateLabel(dateStr) {
        const d = new Date(dateStr + "T00:00:00");
        return d.toLocaleDateString("en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" });
    }

    function getReportHeading(data) {
        if (data.all_dates) {
            return {
                title: `EXPENSE HEAD REPORT &mdash; ${escH(data.expense_head_name || "Expense Head")} (${escH(data.branch || "Branch")})`,
                subtitle: escH(data.date_range_label || "All Dates"),
                plainTitle: `EXPENSE HEAD REPORT — ${data.expense_head_name || "Expense Head"} (${data.branch || "Branch"})`,
                plainSubtitle: data.date_range_label || "All Dates"
            };
        }
        const mLbl = fmtMonthLabel(data.month);
        return {
            title: `MONTHLY EXPENSE REPORT &mdash; ${escH(data.branch || "Branch")}`,
            subtitle: escH(mLbl),
            plainTitle: `MONTHLY EXPENSE REPORT — ${data.branch || "Branch"}`,
            plainSubtitle: mLbl
        };
    }

    // =============== RENDER ===============
    function renderReport(data) {
        const root = $("#reportRoot").empty();
        if (!data || !data.days || data.days.length === 0) {
            const emptyMsg = data && data.all_dates
                ? `No expenses found for <strong>${escH(data.expense_head_name || "this expense head")}</strong> across all dates.`
                : "No expenses found for this period.";
            root.html(`<div class="mel-empty"><i class="bi bi-inbox" style="font-size:2.5rem;"></i><p class="mt-2">${emptyMsg}</p></div>`);
            return;
        }

        const hdr = getReportHeading(data);
        root.append(`<div class="mel-title">${hdr.title}</div>`);
        root.append(`<div class="mel-subtitle">${hdr.subtitle}</div>`);

        // --- Summary Cards ---
        const totalLabel = data.all_dates ? "Total Head Expenses (All Dates)" : "Total Month Expenses";
        root.append(`
            <div class="mel-summary-cards">
                <div class="mel-card mel-card-1">
                    <div class="label">${totalLabel}</div>
                    <div class="value">${fmtMoney(data.total_expenses)}</div>
                </div>
                <div class="mel-card mel-card-2">
                    <div class="label">Daily Average Spend</div>
                    <div class="value">${fmtMoney(data.daily_average)}</div>
                </div>
                <div class="mel-card mel-card-3">
                    <div class="label">Total Transactions</div>
                    <div class="value">${data.total_transactions}</div>
                </div>
            </div>
        `);

        // --- Consolidated Branch Breakdown (Admin) ---
        if (data.is_consolidated && data.branch_breakdown && data.branch_breakdown.length > 0) {
            root.append('<div class="mel-section-title"><i class="bi bi-building me-1"></i>Branch Breakdown</div>');
            let brHtml = `<table class="mel-table"><thead><tr>
                <th>Branch</th><th>Transactions</th><th>Total Spending</th><th>% of Total</th>
            </tr></thead><tbody>`;
            data.branch_breakdown.forEach(b => {
                brHtml += `<tr>
                    <td class="text-start fw-semibold">${escH(b.branch)}</td>
                    <td>${b.count}</td>
                    <td class="text-end fw-semibold">${fmtMoney(b.total)}</td>
                    <td>${b.pct}%</td>
                </tr>`;
            });
            brHtml += `</tbody></table>`;
            root.append(brHtml);
        }

        // --- Head Breakdown (Monthly view only; clickable to drill into All Dates) ---
        if (!data.all_dates && data.head_breakdown && data.head_breakdown.length > 0) {
            root.append('<div class="mel-section-title">Expense Head Breakdown <span class="text-muted fw-normal small ms-1">(click any head to view all dates)</span></div>');
            let headHtml = `<table class="mel-table"><thead><tr>
                <th>Expense Head</th><th>Count</th><th>Total Spending</th><th>% of Total</th><th>Daily Average</th>
            </tr></thead><tbody>`;
            data.head_breakdown.forEach(h => {
                headHtml += `<tr>
                    <td class="text-start">
                        <button type="button" class="mel-head-link" data-head-id="${escH(h.head_id)}">${escH(h.head)}</button>
                    </td>
                    <td>${h.count}</td>
                    <td class="text-end">${fmtMoney(h.total)}</td>
                    <td>${h.pct}%</td>
                    <td class="text-end">${fmtMoney(h.avg)}</td>
                </tr>`;
            });
            headHtml += `</tbody></table>`;
            root.append(headHtml);
        }

        // --- Day-grouped sections ---
        root.append('<div class="mel-section-title">Daily Expense Detail</div>');
        let globalSno = 1;
        const showBranchCol = !!data.is_consolidated;
        const labelColspan = showBranchCol ? 6 : 5;

        data.days.forEach(day => {
            root.append(`<div class="mel-day-header"><i class="bi bi-calendar3"></i> ${escH(fmtDateLabel(day.date))}</div>`);
            let tbl = `<table class="mel-table"><thead><tr>
                <th style="width:50px;">S.No</th>
                <th style="width:82px;">Ref #</th>
                <th>Date</th>
                ${showBranchCol ? "<th>Branch</th>" : ""}
                <th>Expense Head</th>
                <th>Expense Detail</th>
                <th>Amount</th>
                <th>Paid To</th>
                <th>Created By</th>
                <th>Approved By</th>
            </tr></thead><tbody>`;

            day.rows.forEach(r => {
                tbl += `<tr data-ref="${escH(r.ref_no)}">
                    <td>${globalSno++}</td>
                    <td class="font-monospace small">${escH(r.ref_no)}</td>
                    <td>${escH(r.date)}</td>
                    ${showBranchCol ? `<td>${escH(r.branch_short || r.branch)}</td>` : ""}
                    <td class="text-start">${escH(r.expense_head)}</td>
                    <td class="text-start">${escH(r.detail)}</td>
                    <td class="text-end">${fmtMoney(r.amount)}</td>
                    <td>${escH(r.paid_to)}</td>
                    <td style="font-size:0.8rem;">${escH(r.created_by || "-")}</td>
                    <td style="font-size:0.8rem;">${escH(r.approved_by || "-")}</td>
                </tr>`;
            });

            tbl += `<tr class="mel-subtotal-row">
                <td colspan="${labelColspan}" class="text-end">Total ${escH(fmtDateLabel(day.date))} Expenditure</td>
                <td class="text-end">${fmtMoney(day.total)}</td>
                <td colspan="3"></td>
            </tr>`;
            tbl += `</tbody></table>`;
            root.append(tbl);
        });

        // --- Grand total row ---
        const grandLabel = data.all_dates
            ? `Total ${escH(data.expense_head_name || "Expense Head")} Expenses (All Dates)`
            : "Total Monthly Expenses";
        root.append(`<table class="mel-table mb-0"><tbody>
            <tr class="mel-grand-total-row">
                <td class="text-start px-3" style="border:none;">${grandLabel}</td>
                <td class="text-end px-3" style="border:none;width:190px;">${fmtMoney(data.total_expenses)}</td>
            </tr>
        </tbody></table>`);

        if (pendingHighlightRef) {
            const targetRef = pendingHighlightRef;
            pendingHighlightRef = "";
            const $targetRow = root.find("tr").filter((_, el) => $(el).attr("data-ref") === targetRef).first();
            if ($targetRow.length) {
                $targetRow.css({
                    outline: "2px solid #2563eb",
                    backgroundColor: "rgba(37, 99, 235, 0.14)"
                });
                if ($targetRow[0].scrollIntoView) {
                    setTimeout(() => $targetRow[0].scrollIntoView({ behavior: "smooth", block: "center" }), 120);
                }
            }
        }
    }

    // =============== PDF (Print View) ===============
    $(document).on("click", "#btnPrintPdf", function () {
        if (!lastData || !lastData.days || lastData.days.length === 0) {
            showToastMessage("error", "No data loaded yet.");
            return;
        }
        const d = lastData;
        const hdr = getReportHeading(d);
        const showBranchCol = !!d.is_consolidated;
        const labelColspan = showBranchCol ? 6 : 5;
        const totalColCount = showBranchCol ? 10 : 9;

        let branchSection = "";
        if (d.is_consolidated && d.branch_breakdown && d.branch_breakdown.length > 0) {
            const bRows = d.branch_breakdown.map(b =>
                `<tr><td style="text-align:left">${escH(b.branch)}</td><td>${b.count}</td><td style="text-align:right">${fmtMoney(b.total)}</td><td>${b.pct}%</td></tr>`
            ).join("");
            branchSection = `
                <h4>Branch Breakdown</h4>
                <table><thead><tr><th>Branch</th><th>Transactions</th><th>Total Spending</th><th>% of Total</th></tr></thead>
                <tbody>${bRows}</tbody></table>
            `;
        }

        let headSection = "";
        if (!d.all_dates && d.head_breakdown && d.head_breakdown.length > 0) {
            const headRows = d.head_breakdown.map(h =>
                `<tr><td style="text-align:left">${escH(h.head)}</td><td>${h.count}</td><td style="text-align:right">${fmtMoney(h.total)}</td><td>${h.pct}%</td><td style="text-align:right">${fmtMoney(h.avg)}</td></tr>`
            ).join("");
            headSection = `
                <h4>Expense Head Breakdown</h4>
                <table><thead><tr><th>Expense Head</th><th>Count</th><th>Total Spending</th><th>% of Total</th><th>Daily Average</th></tr></thead>
                <tbody>${headRows}</tbody></table>
            `;
        }

        let sno = 1;
        const dayBlocks = d.days.map(day => {
            const rows = day.rows.map(r =>
                `<tr><td>${sno++}</td><td>${escH(r.ref_no)}</td><td>${escH(r.date)}</td>${showBranchCol ? `<td>${escH(r.branch_short || r.branch)}</td>` : ""}<td style="text-align:left">${escH(r.expense_head)}</td><td style="text-align:left">${escH(r.detail)}</td><td style="text-align:right">${fmtMoney(r.amount)}</td><td>${escH(r.paid_to)}</td><td style="font-size:0.8rem">${escH(r.created_by || "-")}</td><td style="font-size:0.8rem">${escH(r.approved_by || "-")}</td></tr>`
            ).join("");
            return `
                <tr style="background:#e0e7ff;"><td colspan="${totalColCount}" style="font-weight:bold;text-align:left;padding:8px;">${escH(fmtDateLabel(day.date))}</td></tr>
                ${rows}
                <tr style="background:#fef3c7;font-weight:bold;"><td colspan="${labelColspan}" style="text-align:right">Total ${escH(fmtDateLabel(day.date))} Expenditure</td><td style="text-align:right">${fmtMoney(day.total)}</td><td colspan="3"></td></tr>
            `;
        }).join("");

        const totalLabel = d.all_dates ? "Total Head Expenses (All Dates)" : "Total Month Expenses";
        const grandLabel = d.all_dates ? `Total ${escH(d.expense_head_name || "Head")} Expenses (All Dates)` : "Total Monthly Expenses";

        const win = window.open("", "_blank");
        win.document.write(`<html><head><title>${escH(hdr.plainTitle)}</title>
        <style>
            @page { size: landscape; margin: 10mm; }
            body { font-family: Arial, sans-serif; padding: 12px; font-size: 12px; }
            h2 { margin: 0 0 2px; text-align: center; }
            .meta { text-align: center; color: #555; margin-bottom: 14px; }
            table { width: 100%; border-collapse: collapse; margin-bottom: 12px; }
            th, td { border: 1px solid #999; padding: 5px 7px; text-align: center; }
            thead th { background: #f1f1f1; }
            .summary { display: flex; gap: 20px; margin-bottom: 14px; }
            .summary div { flex: 1; border: 1px solid #ccc; border-radius: 6px; padding: 10px; text-align: center; }
            .summary .val { font-size: 1.2rem; font-weight: bold; }
            .summary .lbl { font-size: 0.75rem; color: #666; text-transform: uppercase; }
            .grand-row td { background: #1e3a5f; color: #fff; font-weight: bold; font-size: 0.95rem; }
        </style></head><body>
        <h2>${hdr.title}</h2>
        <div class="meta">${hdr.subtitle}</div>

        <div class="summary">
            <div><div class="lbl">${totalLabel}</div><div class="val">${fmtMoney(d.total_expenses)}</div></div>
            <div><div class="lbl">Daily Average Spend</div><div class="val">${fmtMoney(d.daily_average)}</div></div>
            <div><div class="lbl">Total Transactions</div><div class="val">${d.total_transactions}</div></div>
        </div>

        ${branchSection}
        ${headSection}

        <h4>Daily Expense Detail</h4>
        <table><thead><tr><th style="width:40px">S.No</th><th>Ref #</th><th>Date</th>${showBranchCol ? "<th>Branch</th>" : ""}<th>Expense Head</th><th>Expense Detail</th><th>Amount</th><th>Paid To</th><th>Created By</th><th>Approved By</th></tr></thead>
        <tbody>${dayBlocks}
        <tr class="grand-row"><td colspan="${labelColspan}" style="text-align:right;border:none;">${grandLabel}</td><td style="text-align:right;border:none;">${fmtMoney(d.total_expenses)}</td><td colspan="3" style="border:none;"></td></tr>
        </tbody></table>

        </body></html>`);
        win.document.close();
        win.onload = () => win.print();
    });

    // =============== EXCEL (SheetJS) ===============
    $(document).on("click", "#btnExportExcel", function () {
        if (!lastData || !lastData.days || lastData.days.length === 0) {
            showToastMessage("error", "No data loaded yet.");
            return;
        }
        const d = lastData;
        const hdr = getReportHeading(d);
        const showBranchCol = !!d.is_consolidated;
        const aoa = [];

        aoa.push([hdr.plainTitle]);
        aoa.push([d.all_dates ? `Period: ${hdr.plainSubtitle}` : `Month: ${hdr.plainSubtitle}`]);
        aoa.push([]);

        const totalLabel = d.all_dates ? "Total Head Expenses (All Dates)" : "Total Month Expenses";
        aoa.push([totalLabel, d.total_expenses, "", "Daily Average Spend", d.daily_average, "", "Total Transactions", d.total_transactions]);
        aoa.push([]);

        if (d.is_consolidated && d.branch_breakdown && d.branch_breakdown.length > 0) {
            aoa.push(["Branch", "Transactions", "Total Spending", "% of Total"]);
            d.branch_breakdown.forEach(b => {
                aoa.push([b.branch, b.count, b.total, b.pct + "%"]);
            });
            aoa.push([]);
        }

        if (!d.all_dates && d.head_breakdown && d.head_breakdown.length > 0) {
            aoa.push(["Expense Head", "Count", "Total Spending", "% of Total", "Daily Average"]);
            d.head_breakdown.forEach(h => {
                aoa.push([h.head, h.count, h.total, h.pct + "%", h.avg]);
            });
            aoa.push([]);
        }

        const detailHeader = showBranchCol
            ? ["S.No", "Ref #", "Date", "Branch", "Expense Head", "Expense Detail", "Amount", "Paid To", "Created By", "Approved By"]
            : ["S.No", "Ref #", "Date", "Expense Head", "Expense Detail", "Amount", "Paid To", "Created By", "Approved By"];
        aoa.push(detailHeader);

        let sno = 1;
        d.days.forEach(day => {
            day.rows.forEach(r => {
                if (showBranchCol) {
                    aoa.push([sno++, r.ref_no, r.date, r.branch_short || r.branch, r.expense_head, r.detail, r.amount, r.paid_to, r.created_by || "-", r.approved_by || "-"]);
                } else {
                    aoa.push([sno++, r.ref_no, r.date, r.expense_head, r.detail, r.amount, r.paid_to, r.created_by || "-", r.approved_by || "-"]);
                }
            });
            if (showBranchCol) {
                aoa.push(["", "", "", "", "", "Total " + day.date + " Expenditure", day.total, "", "", ""]);
            } else {
                aoa.push(["", "", "", "", "Total " + day.date + " Expenditure", day.total, "", "", ""]);
            }
        });

        aoa.push([]);
        const grandLabel = d.all_dates ? `Total ${d.expense_head_name || "Expense Head"} Expenses (All Dates)` : "Total Monthly Expenses";
        if (showBranchCol) {
            aoa.push(["", "", "", "", "", grandLabel, d.total_expenses, "", "", ""]);
        } else {
            aoa.push(["", "", "", "", grandLabel, d.total_expenses, "", "", ""]);
        }

        const ws = XLSX.utils.aoa_to_sheet(aoa);
        const wb = XLSX.utils.book_new();
        XLSX.utils.book_append_sheet(wb, ws, d.all_dates ? "Expense Head Log" : "Monthly Expense Log");

        const scopeSlug = d.is_consolidated
            ? "Consolidated"
            : String(d.branch || "Branch").replace(/[^a-zA-Z0-9]+/g, "_").replace(/^_|_$/g, "");
        if (d.all_dates) {
            const headSlug = String(d.expense_head_name || "Head").replace(/[^a-zA-Z0-9]+/g, "_").replace(/^_|_$/g, "");
            XLSX.writeFile(wb, `Expense_Head_${headSlug}_AllDates_${scopeSlug}.xlsx`);
        } else {
            XLSX.writeFile(wb, `Monthly_Expense_Log_${d.month}_${scopeSlug}.xlsx`);
        }
    });

    // Apply optional deep-link params (?expense_head_id=...&branch_id=...&highlight=EXP-...)
    (function applyDeepLinkParams() {
        const params = new URLSearchParams(window.location.search);
        const paramBranch = (params.get("branch_id") || "").trim();
        const paramHead = (params.get("expense_head_id") || "").trim();
        const paramHighlight = (params.get("highlight") || "").trim();

        if (cfg.isAdmin && paramBranch) {
            selectedBranchId = paramBranch;
            syncBranchButtonsUI();
        }
        if (paramHead) {
            $("#expenseHeadSelect").val(paramHead);
            $("#monthPicker").prop("disabled", true);
            $("#melAllDatesBadge").removeClass("d-none");
        }
        if (paramHighlight) {
            pendingHighlightRef = paramHighlight;
        }
    })();

    // Auto-load report on initial open
    loadReport();
});
