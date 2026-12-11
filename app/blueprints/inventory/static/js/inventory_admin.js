(function () {
    "use strict";

    let overviewData = null;
    let breakdownData = null;
    let selectedCodes = new Set();

    // Branch Usage Breakdown filter state (All Branches + All Time by default)
    const bdState = {
        branchId: "",
        quickRange: "all",
        fromDate: "",
        toDate: "",
        itemType: "",
        status: "all",
        search: "",
        showLogManual: false,
    };

    const STATUS_BADGES = {
        InCentralStore: '<span class="badge bg-secondary-subtle text-secondary-emphasis border border-secondary-subtle">Central Store</span>',
        PendingApproval: '<span class="badge bg-warning text-dark"><i class="bi bi-hourglass-split me-1"></i>Pending Approval</span>',
        Issued: '<span class="badge bg-success"><i class="bi bi-check-circle me-1"></i>Issued</span>',
        Damaged: '<span class="badge bg-danger">Damaged</span>',
    };

    function esc(s) {
        return String(s == null ? "" : s)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    function fmtYMD(d) {
        if (typeof formatLocalYMD === "function") return formatLocalYMD(d);
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, "0");
        const day = String(d.getDate()).padStart(2, "0");
        return `${y}-${m}-${day}`;
    }

    function getLabToday() {
        if (typeof getGlobalLabDateObj === "function") return getGlobalLabDateObj();
        const now = new Date();
        if (now.getHours() < 4) now.setDate(now.getDate() - 1);
        return now;
    }

    function renderItemBadge(itemType, itemLabel, stickerSize) {
        const miniTag = stickerSize === "mini"
            ? ' <span class="inv-mini-pill ms-1" title="Compact Mini Vial QR">Mini QR</span>'
            : "";
        if (itemType === "MRI_FILM") {
            return `<span class="badge bg-primary">MRI Films</span>${miniTag}`;
        }
        if (itemType === "XRAY_FILM") {
            return `<span class="badge bg-info text-dark">X-Ray Films</span>${miniTag}`;
        }
        if (itemType === "MRI_CONTRAST") {
            return `<span class="badge bg-purple">MRI Contrast 20ml</span>${miniTag}`;
        }
        return `<span class="badge bg-dark"><i class="bi bi-tag-fill me-1"></i>Misc</span> <span class="fw-semibold ms-1">${esc(itemLabel)}</span>${miniTag}`;
    }

    // =========================================================================
    // SLIDING BRANCH PILL INDICATOR
    // =========================================================================
    function positionSliderThumb() {
        const slider = document.getElementById("bdBranchSlider");
        const thumb = document.getElementById("bdSliderThumb");
        if (!slider || !thumb) return;
        const activeBtn = slider.querySelector(".inv-branch-pill.active");
        if (!activeBtn) return;
        thumb.style.width = activeBtn.offsetWidth + "px";
        thumb.style.transform = `translateX(${activeBtn.offsetLeft}px)`;
    }

    function selectBreakdownBranch(branchId) {
        bdState.branchId = branchId ? String(branchId) : "";
        $("#bdBranchSlider .inv-branch-pill").removeClass("active");
        const $target = $(`#bdBranchSlider .inv-branch-pill[data-branch="${bdState.branchId}"]`);
        if ($target.length) {
            $target.addClass("active");
            if ($target[0].scrollIntoView) {
                $target[0].scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
            }
        } else {
            $('#bdBranchSlider .inv-branch-pill[data-branch=""]').addClass("active");
            bdState.branchId = "";
        }
        positionSliderThumb();
        loadBranchBreakdown();
    }

    function applyBdQuickRange(range) {
        bdState.quickRange = range;
        $(".inv-quick-chip").removeClass("active");
        $(`.inv-quick-chip[data-range="${range}"]`).addClass("active");

        const today = getLabToday();
        if (range === "all") {
            bdState.fromDate = "";
            bdState.toDate = "";
        } else if (range === "today") {
            const ymd = fmtYMD(today);
            bdState.fromDate = ymd;
            bdState.toDate = ymd;
        } else if (range === "yesterday") {
            const y = new Date(today.getTime());
            y.setDate(y.getDate() - 1);
            const ymd = fmtYMD(y);
            bdState.fromDate = ymd;
            bdState.toDate = ymd;
        } else if (range === "7days") {
            const s = new Date(today.getTime());
            s.setDate(s.getDate() - 6);
            bdState.fromDate = fmtYMD(s);
            bdState.toDate = fmtYMD(today);
        } else if (range === "month") {
            const s = new Date(today.getFullYear(), today.getMonth(), 1);
            bdState.fromDate = fmtYMD(s);
            bdState.toDate = fmtYMD(today);
        }
        $("#bdFromDate").val(bdState.fromDate);
        $("#bdToDate").val(bdState.toDate);
        loadBranchBreakdown();
    }

    function loadBranchBreakdown() {
        const params = {
            branch_id: bdState.branchId || "",
            item_type: bdState.itemType || "",
            status: bdState.status || "all",
            from_date: bdState.fromDate || "",
            to_date: bdState.toDate || "",
            search: (bdState.search || "").trim(),
        };
        axios.get("/inventory/api/branch-breakdown", { params })
            .then(res => {
                breakdownData = res.data || {};
                renderBranchBreakdown(breakdownData);
            })
            .catch(err => {
                console.error("Breakdown load error:", err);
                $("#branchMatrixBody").html('<tr><td colspan="6" class="text-center text-danger py-3">Failed to load branch breakdown.</td></tr>');
            });
    }

    function renderBranchBreakdown(d) {
        // Update sliding pill counts
        $("#bdPillCntAll").text(d.all_branches_total || 0);
        (d.branch_pills || []).forEach(p => {
            $(`#bdPillCnt_${p.branch_id}`).text(p.total_count || 0);
        });
        // Reposition slider thumb after pill counts change width
        requestAnimationFrame(positionSliderThumb);

        // Active summary subtitle
        const dateLabel = bdState.fromDate && bdState.toDate
            ? (bdState.fromDate === bdState.toDate ? bdState.fromDate : `${bdState.fromDate} → ${bdState.toDate}`)
            : (bdState.fromDate || bdState.toDate || "All Time");
        const itemLabelMap = { "": "All Items", MRI_FILM: "MRI Films", XRAY_FILM: "X-Ray Films", MRI_CONTRAST: "Contrast 20ml", MISC: "Misc Items" };
        const stLabelMap = { all: "Pending & Used", Issued: "Used Only", PendingApproval: "Pending Only" };
        $("#bdActiveSummary").text(
            `${d.selected_branch_name || "All Branches"} · ${dateLabel} · ${itemLabelMap[bdState.itemType] || "All Items"} · ${stLabelMap[bdState.status] || "Pending & Used"}`
        );

        const rows = d.branches || [];
        const cellFmt = (b, k) => {
            const pd = (b.pending && b.pending[k]) || 0;
            const is = (b.issued && b.issued[k]) || 0;
            if (pd === 0 && is === 0) return '<span class="text-muted">—</span>';
            return (pd > 0 ? `<span class="badge bg-warning text-dark px-2">${pd} Pending</span> ` : "") +
                (is > 0 ? `<span class="badge bg-success-subtle text-success border border-success-subtle px-2">${is} Used</span>` : "");
        };

        if (!rows.length) {
            $("#branchMatrixBody").html('<tr><td colspan="6" class="text-center text-muted py-3">No branch usage records match these filters.</td></tr>');
            $("#branchMatrixFoot").html("");
        } else {
            const clickable = !bdState.branchId;
            $("#branchMatrixBody").html(rows.map(b => `
                <tr class="${clickable ? 'inv-br-row-clickable' : ''}" data-click-branch="${b.branch_id}">
                    <td class="ps-3 fw-bold">
                        ${esc(b.branch_short)}
                        ${clickable ? '<i class="bi bi-chevron-right text-muted ms-1" style="font-size:0.70rem;"></i>' : ""}
                    </td>
                    <td class="text-center">${cellFmt(b, "MRI_FILM")}</td>
                    <td class="text-center">${cellFmt(b, "XRAY_FILM")}</td>
                    <td class="text-center">${cellFmt(b, "MRI_CONTRAST")}</td>
                    <td class="text-center">${cellFmt(b, "MISC")}</td>
                    <td class="text-center fw-bold">${b.total && b.total.TOTAL ? b.total.TOTAL : 0}</td>
                </tr>
            `).join(""));

            // Grand Total footer when viewing All Branches
            const gt = d.grand_totals || {};
            if (!bdState.branchId && rows.length > 1) {
                $("#branchMatrixFoot").html(`
                    <tr class="fw-bold border-top">
                        <td class="ps-3">All Branches Total</td>
                        <td class="text-center">${cellFmt(gt, "MRI_FILM")}</td>
                        <td class="text-center">${cellFmt(gt, "XRAY_FILM")}</td>
                        <td class="text-center">${cellFmt(gt, "MRI_CONTRAST")}</td>
                        <td class="text-center">${cellFmt(gt, "MISC")}</td>
                        <td class="text-center text-primary">${(gt.total && gt.total.TOTAL) || 0}</td>
                    </tr>
                `);
            } else {
                $("#branchMatrixFoot").html("");
            }
        }

        // Itemized Usage Log
        const items = d.items || [];
        $("#bdItemCount").text(d.total_items_count || items.length);
        $("#bdItemizedTitle").text(d.selected_branch_name || "All Branches");
        $("#bdItemizedShowing").text(`${items.length} entr${items.length === 1 ? "y" : "ies"}`);

        const shouldShowLog = Boolean(bdState.branchId) || bdState.showLogManual;
        $("#bdItemizedWrap").toggleClass("d-none", !shouldShowLog);
        $("#btnToggleBdLog").toggleClass("active", shouldShowLog);

        if (!items.length) {
            $("#bdItemizedBody").html('<tr><td colspan="7" class="text-center text-muted py-3 fst-italic">No scanned usage entries for this filter.</td></tr>');
        } else {
            $("#bdItemizedBody").html(items.map(it => `
                <tr>
                    <td><span class="inv-code-pill">#${esc(it.unit_code)}</span></td>
                    <td>
                        ${renderItemBadge(it.item_type, it.item_label, "standard")}
                        <span class="text-muted ms-1" style="font-size:0.71rem;">(${it.units_per_pack} ${esc(it.sub_unit)})</span>
                    </td>
                    <td class="fw-semibold">${esc(it.branch_name)}</td>
                    <td>${STATUS_BADGES[it.status] || esc(it.status)}</td>
                    <td>${esc(it.scanned_by)}</td>
                    <td class="text-nowrap text-muted">${esc(it.scanned_at)}</td>
                    <td class="small text-muted">${esc(it.technician_note || "—")}</td>
                </tr>
            `).join(""));
        }
    }

    // =========================================================================
    // EXPORT BRANCH BREAKDOWN TO PDF (jsPDF + AutoTable)
    // =========================================================================
    function exportBreakdownPdf() {
        if (!breakdownData) {
            Swal.fire("Please Wait", "Branch usage breakdown is still loading.", "info");
            return;
        }
        if (!window.jspdf || !window.jspdf.jsPDF) {
            Swal.fire("PDF Library Unavailable", "Unable to load jsPDF library. Check internet connection.", "error");
            return;
        }
        const { jsPDF } = window.jspdf;
        const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
        const d = breakdownData;

        const scopeName = d.selected_branch_name || "All Branches";
        const dateLabel = bdState.fromDate && bdState.toDate
            ? (bdState.fromDate === bdState.toDate ? bdState.fromDate : `${bdState.fromDate} to ${bdState.toDate}`)
            : (bdState.fromDate || bdState.toDate || "All Time");
        const nowStr = new Date().toLocaleString();

        // Header Banner
        doc.setFillColor(15, 23, 42);
        doc.rect(0, 0, 297, 24, "F");
        doc.setTextColor(255, 255, 255);
        doc.setFont("helvetica", "bold");
        doc.setFontSize(14);
        doc.text("TMC DIAGNOSTIC CENTER — BRANCH INVENTORY USAGE REPORT", 14, 11);
        doc.setFont("helvetica", "normal");
        doc.setFontSize(9);
        doc.setTextColor(203, 213, 225);
        doc.text(`Scope: ${scopeName}   |   Period: ${dateLabel}   |   Filter: ${$("#bdItemType option:selected").text()} / ${$("#bdStatus option:selected").text()}`, 14, 18);
        doc.text(`Generated: ${nowStr}`, 283, 18, { align: "right" });

        // Section 1: Branch Summary Matrix
        doc.setTextColor(15, 23, 42);
        doc.setFont("helvetica", "bold");
        doc.setFontSize(10.5);
        doc.text("1. Branch Usage Summary (Used / Pending)", 14, 32);

        const fmtPdfCell = (b, k) => {
            const is = (b.issued && b.issued[k]) || 0;
            const pd = (b.pending && b.pending[k]) || 0;
            if (is === 0 && pd === 0) return "0";
            if (pd > 0 && is > 0) return `${is} Used / ${pd} Pending`;
            if (pd > 0) return `${pd} Pending`;
            return `${is} Used`;
        };

        const summaryBody = (d.branches || []).map(b => [
            b.branch_short,
            fmtPdfCell(b, "MRI_FILM"),
            fmtPdfCell(b, "XRAY_FILM"),
            fmtPdfCell(b, "MRI_CONTRAST"),
            fmtPdfCell(b, "MISC"),
            String((b.total && b.total.TOTAL) || 0),
        ]);

        const gt = d.grand_totals || {};
        if ((d.branches || []).length > 1) {
            summaryBody.push([
                "ALL BRANCHES TOTAL",
                fmtPdfCell(gt, "MRI_FILM"),
                fmtPdfCell(gt, "XRAY_FILM"),
                fmtPdfCell(gt, "MRI_CONTRAST"),
                fmtPdfCell(gt, "MISC"),
                String((gt.total && gt.total.TOTAL) || 0),
            ]);
        }

        doc.autoTable({
            startY: 35,
            head: [["Branch", "MRI Films", "X-Ray Films", "MRI Contrast (20ml)", "Misc Tagged Items", "Total Items"]],
            body: summaryBody.length ? summaryBody : [["No records match current filters", "", "", "", "", "0"]],
            theme: "grid",
            headStyles: { fillColor: [37, 99, 235], textColor: 255, fontStyle: "bold", fontSize: 8.5 },
            bodyStyles: { fontSize: 8.5, textColor: [30, 41, 59] },
            alternateRowStyles: { fillColor: [248, 250, 252] },
            columnStyles: {
                0: { fontStyle: "bold" },
                1: { halign: "center" },
                2: { halign: "center" },
                3: { halign: "center" },
                4: { halign: "center" },
                5: { halign: "center", fontStyle: "bold" },
            },
            didParseCell: function (data) {
                if ((d.branches || []).length > 1 && data.section === "body" && data.row.index === summaryBody.length - 1) {
                    data.cell.styles.fillColor = [226, 232, 240];
                    data.cell.styles.fontStyle = "bold";
                }
            },
        });

        // Section 2: Itemized Usage Log
        const nextY = (doc.lastAutoTable ? doc.lastAutoTable.finalY : 60) + 9;
        doc.setFont("helvetica", "bold");
        doc.setFontSize(10.5);
        doc.setTextColor(15, 23, 42);
        const items = d.items || [];
        doc.text(`2. Itemized Usage Ledger (${items.length} record${items.length === 1 ? "" : "s"})`, 14, nextY);

        const itemRows = items.map((it, i) => [
            String(i + 1),
            `#${it.unit_code}`,
            it.item_type === "MISC" ? `[Misc] ${it.item_label}` : it.item_label,
            `${it.units_per_pack} ${it.sub_unit}`,
            it.branch_name,
            it.status === "Issued" ? "Used / Issued" : "Pending Approval",
            it.scanned_by,
            it.scanned_at,
            it.technician_note || "—",
        ]);

        doc.autoTable({
            startY: nextY + 3,
            head: [["#", "ID", "Item", "Pack / Vol", "Branch", "Status", "Scanned By", "Date & Time", "Note"]],
            body: itemRows.length ? itemRows : [["—", "—", "No itemized branch usage records in this period", "", "", "", "", "", ""]],
            theme: "striped",
            headStyles: { fillColor: [30, 41, 59], textColor: 255, fontStyle: "bold", fontSize: 8 },
            bodyStyles: { fontSize: 7.8, textColor: [30, 41, 59] },
            columnStyles: {
                0: { cellWidth: 10, halign: "center" },
                1: { cellWidth: 20, fontStyle: "bold" },
                3: { cellWidth: 24 },
                5: { cellWidth: 28 },
                7: { cellWidth: 34 },
            },
        });

        // Footer page numbers
        const pageCount = doc.internal.getNumberOfPages();
        for (let p = 1; p <= pageCount; p++) {
            doc.setPage(p);
            doc.setFontSize(8);
            doc.setTextColor(100, 116, 139);
            doc.text(`TMC Diagnostic Center — Central Store Inventory Report`, 14, 204);
            doc.text(`Page ${p} of ${pageCount}`, 283, 204, { align: "right" });
        }

        const safeScope = scopeName.replace(/[^a-zA-Z0-9]+/g, "_").replace(/^_|_$/g, "");
        const fileStamp = fmtYMD(new Date());
        doc.save(`TMC_Branch_Inventory_${safeScope}_${fileStamp}.pdf`);
    }

    // =========================================================================
    // OVERVIEW (KPIs, TRACKED UNITS, BATCHES)
    // =========================================================================
    function updateSelectionBar() {
        const cnt = selectedCodes.size;
        $("#selCountSpan").text(cnt);
        if (cnt > 0) {
            $("#selectedUnitsActions").attr("style", "display:flex !important;");
        } else {
            $("#selectedUnitsActions").attr("style", "display:none !important;");
        }
    }

    function loadOverview() {
        const params = {
            branch_id: $("#filterUnitBranch").val() || "",
            item_type: $("#filterUnitType").val() || "",
            status: $("#filterUnitStatus").val() || "all",
            search: ($("#filterUnitSearch").val() || "").trim(),
        };
        axios.get("/inventory/api/overview", { params })
            .then(res => {
                overviewData = res.data || {};
                renderAll(overviewData);
            })
            .catch(err => {
                console.error(err);
                Swal.fire("Error", err.response?.data?.error || "Failed to load inventory.", "error");
            });
    }

    function renderAll(d) {
        const cc = d.central_counts || {};
        $("#kpiCentralMri").text(cc.MRI_FILM || 0);
        $("#kpiCentralXray").text(cc.XRAY_FILM || 0);
        $("#kpiCentralContrast").text(cc.MRI_CONTRAST || 0);
        $("#kpiCentralMisc").text(cc.MISC || 0);
        $("#invPendingApprovalsBadge").text(d.pending_approvals_count || 0);

        // Units Ledger
        const units = d.units || [];
        $("#cntUnits").text(units.length);
        selectedCodes.clear();
        $("#chkSelectAllUnits").prop("checked", false);
        updateSelectionBar();

        if (!units.length) {
            $("#unitsTableBody").html('<tr><td colspan="9" class="text-center text-muted py-4">No tracked units match your filters.</td></tr>');
        } else {
            $("#unitsTableBody").html(units.map(u => {
                const printMode = u.sticker_size === "mini" ? "mini" : "a4";
                const thermMode = u.sticker_size === "mini" ? "thermal_mini" : "thermal";
                const subDetail = u.item_type === "MISC"
                    ? `${u.units_per_pack} ${esc(u.sub_unit)}`
                    : `${u.units_per_pack} ${esc(u.sub_unit)}/${esc(u.pack_noun)}`;
                return `
                    <tr>
                        <td><input type="checkbox" class="chk-unit" value="${esc(u.unit_code)}" data-id="${u.id}" data-status="${esc(u.status)}"></td>
                        <td><span class="inv-code-pill">#${esc(u.unit_code)}</span></td>
                        <td>
                            ${renderItemBadge(u.item_type, u.item_label, u.sticker_size)}
                            <div class="text-muted" style="font-size:0.70rem;">${subDetail}</div>
                        </td>
                        <td class="fw-semibold ${u.branch_id ? 'text-primary' : ''}">${esc(u.branch_name)}</td>
                        <td>${STATUS_BADGES[u.status] || esc(u.status)}</td>
                        <td class="font-monospace small">${esc(u.batch_code)}</td>
                        <td class="small">
                            <div>${esc(u.lot_number)}</div>
                            <div class="text-muted" style="font-size:0.70rem;">Exp: ${esc(u.expiry_date)}</div>
                        </td>
                        <td class="small">
                            <div>${esc(u.issued_to)}</div>
                            ${u.issued_at !== "—" ? `<div class="text-muted" style="font-size:0.68rem;">${esc(u.issued_at)}</div>` : ""}
                        </td>
                        <td class="text-end text-nowrap">
                            <a href="/inventory/stickers?codes=${encodeURIComponent(u.unit_code)}&mode=${printMode}" target="_blank" class="btn btn-outline-primary inv-action-btn" title="Print Sheet QR">
                                <i class="bi bi-qr-code"></i>
                            </a>
                            <a href="/inventory/stickers?codes=${encodeURIComponent(u.unit_code)}&mode=${thermMode}" target="_blank" class="btn btn-outline-secondary inv-action-btn" title="Print Thermal Label">
                                <i class="bi bi-printer"></i>
                            </a>
                            <button type="button" class="btn btn-outline-danger inv-action-btn btn-delete-unit"
                                    data-id="${u.id}" data-code="${esc(u.unit_code)}"
                                    data-label="${esc(u.item_label)}" data-type="${esc(u.item_type)}"
                                    data-status="${esc(u.status)}" data-branch="${esc(u.branch_name)}"
                                    title="Delete Entry">
                                <i class="bi bi-trash3"></i>
                            </button>
                        </td>
                    </tr>`;
            }).join(""));
        }

        // Batches
        const batches = d.batches || [];
        $("#cntBatches").text(batches.length);
        if (!batches.length) {
            $("#batchesTableBody").html('<tr><td colspan="8" class="text-center text-muted py-4">No stock-in batches yet. Click "Add Stock & Generate QRs" above to begin.</td></tr>');
        } else {
            $("#batchesTableBody").html(batches.map(b => {
                const isMini = b.sticker_size === "mini";
                const subDetail = b.item_type === "MISC"
                    ? `${b.units_per_pack} ${esc(b.sub_unit)}`
                    : `${b.units_per_pack} ${esc(b.sub_unit)}/${esc(b.pack_noun)}`;
                const stickerBtns = isMini
                    ? `<a href="/inventory/stickers?batch_id=${b.id}&mode=mini" target="_blank" class="btn btn-sm fw-semibold py-0 px-2" style="background:#7c3aed;color:#fff;" title="Compact Mini Vial A4 Sheet (50/page)"><i class="bi bi-droplet me-1"></i>Mini A4</a>
                       <a href="/inventory/stickers?batch_id=${b.id}&mode=thermal_mini" target="_blank" class="btn btn-sm btn-outline-secondary py-0 px-2" title="Mini Vial Thermal Label"><i class="bi bi-printer me-1"></i>Mini</a>`
                    : `<a href="/inventory/stickers?batch_id=${b.id}&mode=a4" target="_blank" class="btn btn-sm btn-outline-primary py-0 px-2" title="Standard A4 Sheet (24/page)"><i class="bi bi-grid-3x3-gap me-1"></i>A4</a>
                       <a href="/inventory/stickers?batch_id=${b.id}&mode=thermal" target="_blank" class="btn btn-sm btn-outline-secondary py-0 px-2" title="Standard Thermal Label"><i class="bi bi-printer me-1"></i>Thermal</a>`;
                return `
                <tr>
                    <td class="fw-bold font-monospace">${esc(b.batch_code)}</td>
                    <td>
                        ${renderItemBadge(b.item_type, b.item_label, b.sticker_size)}
                        <div class="text-muted" style="font-size:0.70rem;">${subDetail}</div>
                    </td>
                    <td><span class="inv-code-pill">${esc(b.code_range)}</span></td>
                    <td class="text-center fw-bold">${b.quantity}</td>
                    <td>
                        <span class="badge bg-secondary-subtle text-secondary-emphasis border border-secondary-subtle">${b.in_central} Central</span>
                        ${b.pending > 0 ? `<span class="badge bg-warning text-dark">${b.pending} Pending</span>` : ""}
                        <span class="badge bg-success">${b.issued} Used</span>
                    </td>
                    <td class="small">
                        <div>Lot: ${esc(b.lot_number)} | ${esc(b.supplier_name)}</div>
                        <div class="text-muted" style="font-size:0.70rem;">Exp: ${esc(b.expiry_date)}</div>
                    </td>
                    <td class="small"><div>${esc(b.created_by)}</div><div class="text-muted" style="font-size:0.70rem;">${esc(b.created_at)}</div></td>
                    <td class="text-end text-nowrap">
                        ${stickerBtns}
                        <button type="button" class="btn btn-sm btn-outline-danger py-0 px-2 ms-1 btn-delete-batch"
                                data-id="${b.id}" data-code="${esc(b.batch_code)}" data-qty="${b.quantity}"
                                title="Delete Entire Batch">
                            <i class="bi bi-trash3"></i>
                        </button>
                    </td>
                </tr>`;
            }).join(""));
        }
    }

    function refreshAll() {
        loadOverview();
        loadBranchBreakdown();
    }

    function applyItemTypeDefaults() {
        const val = $("#batchItemType").val();
        if (val === "MRI_CONTRAST") {
            $("#miscItemFields").addClass("d-none");
            $("#batchCustomName").prop("required", false);
            $("#batchQtyLabel").html('Quantity (Vials) <span class="text-danger">*</span>');
            $("#batchUppLabel").text("Volume per Vial (ml)");
            $("#batchUpp").val(20);
            $("#batchStickerSize").val("mini");
        } else if (val === "MISC") {
            $("#miscItemFields").removeClass("d-none");
            $("#batchCustomName").prop("required", true);
            $("#batchQtyLabel").html('Quantity (Items to Tag) <span class="text-danger">*</span>');
            $("#batchUppLabel").text("Units per Item / Pack");
            $("#batchUpp").val(1);
            $("#batchStickerSize").val("standard");
        } else {
            $("#miscItemFields").addClass("d-none");
            $("#batchCustomName").prop("required", false);
            $("#batchQtyLabel").html('Quantity (Packets) <span class="text-danger">*</span>');
            $("#batchUppLabel").text("Sheets per Packet");
            $("#batchUpp").val(100);
            $("#batchStickerSize").val("standard");
        }
    }

    function openAddModal(presetType) {
        $("#addBatchForm")[0].reset();
        $("#batchItemType").val(presetType || "MRI_FILM");
        applyItemTypeDefaults();
        if (presetType === "MISC") {
            $("#addBatchModalTitle").html('<i class="bi bi-tag-fill me-2"></i>Tag Misc / Custom Inventory Item');
        } else {
            $("#addBatchModalTitle").html('<i class="bi bi-plus-circle-fill me-2"></i>Add Stock &amp; Generate 4-Digit QRs');
        }
        bootstrap.Modal.getOrCreateInstance(document.getElementById("addBatchModal")).show();
        if (presetType === "MISC") {
            setTimeout(() => $("#batchCustomName").focus(), 250);
        }
    }

    $(document).ready(function () {
        refreshAll();
        setTimeout(positionSliderThumb, 120);
        $(window).on("resize", positionSliderThumb);

        // Sliding Branch Selector clicks
        $(document).on("click", "#bdBranchSlider .inv-branch-pill", function () {
            selectBreakdownBranch($(this).data("branch"));
        });
        // Clicking a branch row in "All Branches" mode slides to that branch
        $(document).on("click", ".inv-br-row-clickable", function () {
            const bid = $(this).data("click-branch");
            if (bid) selectBreakdownBranch(bid);
        });

        // Quick date chips in breakdown
        $(document).on("click", ".inv-quick-chip", function () {
            applyBdQuickRange($(this).data("range"));
        });

        // Manual date / item / status / search filters in breakdown
        $("#bdFromDate, #bdToDate").on("change", function () {
            bdState.fromDate = $("#bdFromDate").val() || "";
            bdState.toDate = $("#bdToDate").val() || "";
            bdState.quickRange = (!bdState.fromDate && !bdState.toDate) ? "all" : "custom";
            $(".inv-quick-chip").removeClass("active");
            if (bdState.quickRange === "all") $('.inv-quick-chip[data-range="all"]').addClass("active");
            loadBranchBreakdown();
        });
        $("#bdItemType").on("change", function () {
            bdState.itemType = $(this).val() || "";
            loadBranchBreakdown();
        });
        $("#bdStatus").on("change", function () {
            bdState.status = $(this).val() || "all";
            loadBranchBreakdown();
        });
        let bdSearchTimer = null;
        $("#bdSearch").on("input", function () {
            clearTimeout(bdSearchTimer);
            bdState.search = $(this).val() || "";
            bdSearchTimer = setTimeout(loadBranchBreakdown, 250);
        });
        $("#btnResetBdFilters").on("click", function () {
            bdState.itemType = "";
            bdState.status = "all";
            bdState.search = "";
            bdState.showLogManual = false;
            $("#bdItemType").val("");
            $("#bdStatus").val("all");
            $("#bdSearch").val("");
            bdState.branchId = "";
            $("#bdBranchSlider .inv-branch-pill").removeClass("active");
            $('#bdBranchSlider .inv-branch-pill[data-branch=""]').addClass("active");
            positionSliderThumb();
            applyBdQuickRange("all");
        });
        $("#btnToggleBdLog").on("click", function () {
            if (bdState.branchId) {
                $("#bdItemizedWrap").toggleClass("d-none");
            } else {
                bdState.showLogManual = !bdState.showLogManual;
                $("#bdItemizedWrap").toggleClass("d-none", !bdState.showLogManual);
                $(this).toggleClass("active", bdState.showLogManual);
            }
        });
        $("#btnExportBreakdownPdf").on("click", exportBreakdownPdf);

        // Units ledger filters
        $("#btnApplyUnitFilters").on("click", loadOverview);
        $("#filterUnitBranch, #filterUnitType, #filterUnitStatus").on("change", loadOverview);
        $("#filterUnitSearch").on("keypress", function (e) { if (e.which === 13) loadOverview(); });

        // Add Batch / Misc modal
        $("#batchItemType").on("change", applyItemTypeDefaults);
        $("#btnOpenAddBatchModal").on("click", () => openAddModal("MRI_FILM"));
        $("#btnOpenMiscBatchModal").on("click", () => openAddModal("MISC"));

        $("#addBatchForm").on("submit", function (e) {
            e.preventDefault();
            const itemType = $("#batchItemType").val();
            const customName = ($("#batchCustomName").val() || "").trim();
            if (itemType === "MISC" && !customName) {
                Swal.fire("Item Name Required", "Please enter a name for this Misc item.", "warning");
                return;
            }
            const $btn = $("#btnSubmitBatch").prop("disabled", true);
            axios.post("/inventory/api/batches", {
                item_type: itemType,
                custom_item_name: customName,
                custom_unit_label: ($("#batchCustomUnit").val() || "").trim(),
                sticker_size: $("#batchStickerSize").val(),
                quantity: $("#batchQty").val(),
                units_per_pack: $("#batchUpp").val(),
                lot_number: $("#batchLot").val(),
                supplier_name: $("#batchSupplier").val(),
                expiry_date: $("#batchExpiry").val(),
                unit_cost: $("#batchCost").val(),
                notes: $("#batchNotes").val(),
            })
            .then(res => {
                const d = res.data || {};
                bootstrap.Modal.getInstance(document.getElementById("addBatchModal")).hide();
                refreshAll();
                const isMini = d.sticker_size === "mini";
                const btnsHtml = isMini
                    ? `<a href="/inventory/stickers?batch_id=${d.batch_id}&mode=mini" target="_blank" class="btn btn-sm fw-semibold" style="background:#7c3aed;color:#fff;"><i class="bi bi-droplet me-1"></i>Print Mini Vial A4 (50/pg)</a>
                       <a href="/inventory/stickers?batch_id=${d.batch_id}&mode=thermal_mini" target="_blank" class="btn btn-dark btn-sm fw-semibold"><i class="bi bi-printer me-1"></i>Print Mini Thermal</a>`
                    : `<a href="/inventory/stickers?batch_id=${d.batch_id}&mode=a4" target="_blank" class="btn btn-primary btn-sm fw-semibold"><i class="bi bi-grid-3x3-gap me-1"></i>Print A4 Stickers</a>
                       <a href="/inventory/stickers?batch_id=${d.batch_id}&mode=thermal" target="_blank" class="btn btn-dark btn-sm fw-semibold"><i class="bi bi-printer me-1"></i>Print Thermal</a>`;
                Swal.fire({
                    title: "4-Digit QRs Generated!",
                    html: `<div class="small">${esc(d.message)}</div>
                           <div class="mt-3 d-flex flex-wrap justify-content-center gap-2">${btnsHtml}</div>`,
                    icon: "success",
                    confirmButtonText: "Done",
                });
            })
            .catch(err => {
                Swal.fire("Error", err.response?.data?.error || "Failed to add stock batch.", "error");
            })
            .finally(() => $btn.prop("disabled", false));
        });

        // Delete Single Unit
        $(document).on("click", ".btn-delete-unit", function () {
            const uid = $(this).data("id");
            const code = $(this).data("code");
            const label = $(this).data("label");
            const itype = $(this).data("type");
            const st = $(this).data("status");
            const branch = $(this).data("branch");

            let warnExtra = "";
            if (itype === "MRI_FILM" && (st === "Issued" || st === "PendingApproval")) {
                warnExtra = `<div class="alert alert-warning py-2 px-3 small mt-2 mb-0 text-start">
                    <i class="bi bi-exclamation-triangle-fill me-1"></i>
                    This MRI Film packet was scanned at <strong>${esc(branch)}</strong>. Deleting it will also remove its linked printer film credit.
                </div>`;
            }

            Swal.fire({
                title: `Delete Entry #${code}?`,
                html: `<div class="small">Permanently delete <strong>${esc(label)}</strong> (<code>#${esc(code)}</code>)? This cannot be undone.</div>${warnExtra}`,
                icon: "warning",
                showCancelButton: true,
                confirmButtonColor: "#dc2626",
                confirmButtonText: '<i class="bi bi-trash3 me-1"></i>Delete Entry',
                showLoaderOnConfirm: true,
                preConfirm: () => {
                    return axios.delete(`/inventory/api/units/${uid}`)
                        .then(r => r.data)
                        .catch(e => Swal.showValidationMessage(e.response?.data?.error || e.message));
                },
                allowOutsideClick: () => !Swal.isLoading(),
            }).then(res => {
                if (res.isConfirmed && res.value) {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.value.message);
                    refreshAll();
                }
            });
        });

        // Bulk Delete Selected Units
        $("#btnDeleteSelectedUnits").on("click", function () {
            if (!selectedCodes.size) return;
            const codesArr = Array.from(selectedCodes);
            Swal.fire({
                title: `Delete ${codesArr.length} Selected Entry(s)?`,
                html: `<div class="small">Permanently delete <strong>${codesArr.length}</strong> inventory unit(s) (<code>${esc(codesArr.slice(0, 8).join(", "))}${codesArr.length > 8 ? "…" : ""}</code>)? Any linked MRI printer film credits from scanned packets will also be removed.</div>`,
                icon: "warning",
                showCancelButton: true,
                confirmButtonColor: "#dc2626",
                confirmButtonText: `<i class="bi bi-trash3 me-1"></i>Delete ${codesArr.length} Entry(s)`,
                showLoaderOnConfirm: true,
                preConfirm: () => {
                    return axios.post("/inventory/api/units/bulk-delete", { unit_codes: codesArr })
                        .then(r => r.data)
                        .catch(e => Swal.showValidationMessage(e.response?.data?.error || e.message));
                },
                allowOutsideClick: () => !Swal.isLoading(),
            }).then(res => {
                if (res.isConfirmed && res.value) {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.value.message);
                    refreshAll();
                }
            });
        });

        // Delete Entire Batch
        $(document).on("click", ".btn-delete-batch", function () {
            const bid = $(this).data("id");
            const bcode = $(this).data("code");
            const qty = $(this).data("qty");
            Swal.fire({
                title: `Delete Batch ${bcode}?`,
                html: `<div class="small">Permanently delete batch <strong>${esc(bcode)}</strong> and all <strong>${qty}</strong> unit(s) inside it? Linked MRI film credits from scanned packets in this batch will also be removed.</div>`,
                icon: "warning",
                showCancelButton: true,
                confirmButtonColor: "#dc2626",
                confirmButtonText: '<i class="bi bi-trash3 me-1"></i>Delete Batch',
                showLoaderOnConfirm: true,
                preConfirm: () => {
                    return axios.delete(`/inventory/api/batches/${bid}`)
                        .then(r => r.data)
                        .catch(e => Swal.showValidationMessage(e.response?.data?.error || e.message));
                },
                allowOutsideClick: () => !Swal.isLoading(),
            }).then(res => {
                if (res.isConfirmed && res.value) {
                    if (typeof showToastMessage === "function") showToastMessage("success", res.value.message);
                    refreshAll();
                }
            });
        });

        // Checkbox selection for bulk printing / deleting
        $(document).on("change", "#chkSelectAllUnits", function () {
            const checked = $(this).is(":checked");
            $(".chk-unit").prop("checked", checked);
            selectedCodes.clear();
            if (checked) $(".chk-unit").each(function () { selectedCodes.add($(this).val()); });
            updateSelectionBar();
        });
        $(document).on("change", ".chk-unit", function () {
            const v = $(this).val();
            if ($(this).is(":checked")) selectedCodes.add(v);
            else selectedCodes.delete(v);
            updateSelectionBar();
        });

        $("#btnPrintSelectedA4").on("click", function () {
            if (!selectedCodes.size) return;
            window.open(`/inventory/stickers?codes=${encodeURIComponent(Array.from(selectedCodes).join(","))}&mode=a4`, "_blank");
        });
        $("#btnPrintSelectedMini").on("click", function () {
            if (!selectedCodes.size) return;
            window.open(`/inventory/stickers?codes=${encodeURIComponent(Array.from(selectedCodes).join(","))}&mode=mini`, "_blank");
        });
        $("#btnPrintSelectedThermal").on("click", function () {
            if (!selectedCodes.size) return;
            window.open(`/inventory/stickers?codes=${encodeURIComponent(Array.from(selectedCodes).join(","))}&mode=thermal`, "_blank");
        });
    });
})();
