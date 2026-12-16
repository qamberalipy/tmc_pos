$(document).ready(function () {

    let initial_from_date = $("#from_date").val();
    let initial_to_date = $("#to_date").val();

    // Auto-fill date if empty (Lab Day aware)
    if (!initial_from_date || !initial_to_date) {
        let today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
        let prior = new Date(today);
        prior.setDate(today.getDate() - 30);

        $("#from_date").val(formatDate(prior));
        $("#to_date").val(formatDate(today));
    }

    let lastReportData = [];
    let showEvents = false;
    let sortOrder = "desc";

    loadDashboardData();

    $("#btnViewDateOnly").on("click", function () {
        showEvents = false;
        $("#btnViewDateOnly").removeClass("btn-outline-primary").addClass("btn-primary");
        $("#btnViewDateEvents").removeClass("btn-primary").addClass("btn-outline-primary");
        renderInventoryReport();
    });

    $("#btnViewDateEvents").on("click", function () {
        showEvents = true;
        $("#btnViewDateEvents").removeClass("btn-outline-primary").addClass("btn-primary");
        $("#btnViewDateOnly").removeClass("btn-primary").addClass("btn-outline-primary");
        renderInventoryReport();
    });

    $("#btnToggleSortOrder").on("click", function () {
        sortOrder = sortOrder === "desc" ? "asc" : "desc";
        $(this).attr("data-order", sortOrder);
        if (sortOrder === "desc") {
            $(this).html('<i class="bi bi-sort-down me-1"></i>Newest First');
        } else {
            $(this).html('<i class="bi bi-sort-up me-1"></i>Oldest First');
        }
        renderInventoryReport();
    });


    // --------------------------- 
    // Add Films
    // ---------------------------
    // --------------------------- 
    // Reset / Deduct Films (NEW)
    // ---------------------------
    $("#BtnResetFilms").on("click", function () {
        var qty = parseInt($("#reset_films_qty").val(), 10);
        var reason = $("#reset_reason").val() || "Manual Reset";

        if (!Number.isFinite(qty) || qty <= 0) {
            showToastMessage("error", "Please enter a valid number of films to reset.");
            return;
        }

        myshowLoader();
        axios.post(baseUrl + "/booking/inventory/", {
            quantity: qty,
            transaction_type: "OUT",
            reason: reason
        })
            .then(res => {
                showToastMessage("success", res.data?.message || "Films reset successfully");
                $("#reset_films_qty").val("");
                $("#reset_reason").val("");
                $("#resetFilmModal").modal("hide");
                let todayObj = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
                const todayStr = formatDate(todayObj);
                if ($("#to_date").val() < todayStr) $("#to_date").val(todayStr);
                loadDashboardData();
                if (typeof window.refreshLowFilmAlerts === "function") window.refreshLowFilmAlerts();
            })
            .catch(err => {
                showToastMessage("error", err.response?.data?.message || err.message);
            })
            .finally(() => myhideLoader());
    });

    
    // ---------------------------
    // Admin-Only: Wipe All Film Inventory Audit Data (Password + Reconfirmation)
    // ---------------------------
    $("#btnWipeFilmAudit").on("click", async function () {
        // Step 1: Ask Scope + Admin Account Password
        const step1 = await Swal.fire({
            icon: "warning",
            title: "Wipe Film Inventory Audit Data",
            html: `
                <div class="text-start small">
                    <div class="alert alert-danger py-2 px-2 mb-3" style="font-size:0.78rem;">
                        <i class="bi bi-exclamation-triangle-fill me-1"></i>
                        This will permanently delete <strong>all Film Inventory Audit transactions (IN, OUT, ADJUST)</strong> and reset film stock balances to 0.
                    </div>
                    <div class="mb-2">
                        <label class="form-label fw-bold mb-1" for="swalWipeFilmScope">Scope to Wipe</label>
                        <select id="swalWipeFilmScope" class="form-select form-select-sm">
                            <option value="branch" selected>Current Branch Only</option>
                            <option value="all">All Branches (Entire Film Audit)</option>
                        </select>
                    </div>
                    <div class="mb-1">
                        <label class="form-label fw-bold mb-1" for="swalWipeFilmPwd">Enter Admin Password <span class="text-danger">*</span></label>
                        <input type="password" id="swalWipeFilmPwd" class="form-control form-control-sm" placeholder="Your Admin login password" autocomplete="current-password">
                    </div>
                </div>
            `,
            showCancelButton: true,
            confirmButtonColor: "#dc2626",
            cancelButtonColor: "#64748b",
            confirmButtonText: "Continue &rarr;",
            focusConfirm: false,
            preConfirm: () => {
                const pwd = (document.getElementById("swalWipeFilmPwd")?.value || "").trim();
                const scope = document.getElementById("swalWipeFilmScope")?.value || "branch";
                if (!pwd) {
                    Swal.showValidationMessage("Admin password is required.");
                    return false;
                }
                return { password: pwd, scope };
            }
        });

        if (!step1.isConfirmed || !step1.value) return;
        const { password, scope } = step1.value;
        const scopeText = scope === "all" ? "ALL BRANCHES" : "CURRENT BRANCH";

        // Step 2: Explicit Final Reconfirmation
        const step2 = await Swal.fire({
            icon: "error",
            title: "Final Confirmation",
            html: `Are you <strong>100% sure</strong> you want to permanently wipe all Film Inventory Audit data for <strong>${scopeText}</strong>?<br><br><span class="text-danger small fw-bold">This action cannot be undone.</span>`,
            showCancelButton: true,
            confirmButtonColor: "#991b1b",
            cancelButtonColor: "#64748b",
            confirmButtonText: '<i class="bi bi-trash3-fill me-1"></i>Yes, Wipe Film Audit',
            cancelButtonText: "No, Cancel"
        });

        if (!step2.isConfirmed) return;

        myshowLoader();
        axios.post(baseUrl + "/booking/api/inventory/wipe", { password, scope })
            .then(res => {
                showToastMessage("success", res.data?.message || "Film Inventory Audit wiped.");
                loadDashboardData();
                if (typeof window.refreshLowFilmAlerts === "function") window.refreshLowFilmAlerts();
            })
            .catch(err => {
                Swal.fire({
                    icon: "error",
                    title: "Wipe Failed",
                    text: err.response?.data?.error || err.message || "Failed to wipe Film Inventory Audit.",
                    confirmButtonColor: "#dc2626"
                });
            })
            .finally(() => myhideLoader());
    });

    $("#Addfilms").on("click", function () {
        var qty = parseInt($("#no_of_films").val(), 10);
        if (!Number.isFinite(qty) || qty <= 0) {
            showToastMessage("error", "Please enter a valid number of films.");
            return;
        }
        var reason = ($("#add_films_reason").val() || "").trim();

        myshowLoader();
        axios.post(baseUrl + "/booking/inventory/", {
            quantity: qty,
            transaction_type: "IN",
            reason: reason
        })
            .then(res => {
                showToastMessage("success", res.data?.message || "Films added successfully.");
                $("#no_of_films").val("");
                $("#add_films_reason").val("");
                $("#addfilmModal").modal("hide");
                let todayObj = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
                const todayStr = formatDate(todayObj);
                if ($("#to_date").val() < todayStr) $("#to_date").val(todayStr);
                loadDashboardData();
                if (typeof window.refreshLowFilmAlerts === "function") window.refreshLowFilmAlerts();
            })
            .catch(err => {
                showToastMessage("error", err.response?.data?.message || err.message);
            })
            .finally(() => myhideLoader());
    });


    // ---------------------------
    // Quick Range Buttons
    // ---------------------------
    $(".range-btn").on("click", function () {
        $(".range-btn").removeClass("active");
        $(this).addClass("active");

        let text = $(this).text().trim();
        let today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
        let from_date, to_date;

        if (text === "Today") {
            from_date = formatDate(today);
            to_date = formatDate(today);
        } else if (text === "Yesterday") {
            let y = new Date(today);
            y.setDate(y.getDate() - 1);
            from_date = formatDate(y);
            to_date = formatDate(y);
        } else if (text === "Last 7 Days") {
            let p7 = new Date(today);
            p7.setDate(p7.getDate() - 6);
            to_date = formatDate(today);
            from_date = formatDate(p7);
        } else if (text === "Last 30 Days") {
            let p30 = new Date(today);
            p30.setDate(p30.getDate() - 30);
            to_date = formatDate(today);
            from_date = formatDate(p30);
        } else if (text === "This Month") {
            let first = new Date(today.getFullYear(), today.getMonth(), 1);
            from_date = formatDate(first);
            to_date = formatDate(today);
        } else if (text === "Custom Range") {
            return;
        }

        $("#from_date").val(from_date);
        $("#to_date").val(to_date);

        loadDashboardData();
    });

    $("#searchBtn").on("click", function () {
        loadDashboardData();
    });


    // =============================================================
    // LOAD DATA MAIN FUNCTION
    // =============================================================
    async function loadDashboardData() {
        myshowLoader();

        let from_date = $("#from_date").val();
        let to_date = $("#to_date").val();

        try {
            const [summaryRes, tableRes] = await Promise.all([
                axios.get(baseUrl + "/booking/inventory/summary", { params: { from_date, to_date } }),
                axios.get(baseUrl + "/booking/get-film-inventory-report", { params: { from_date, to_date } })
            ]);

            // Summary
            $("#total_in").text(summaryRes.data.total_in);
            $("#total_out").text(summaryRes.data.total_out);
            $("#balance").text(summaryRes.data.balance);

            // Table
            lastReportData = tableRes.data.data || [];
            renderInventoryReport();

        } catch (err) {
            console.log(err);
            showToastMessage("error", "Error loading dashboard");
        } finally {
            myhideLoader();
        }
    }


    // =============================================================
    // INVENTORY REPORT TABLE (DATE-WISE / EVENTS + SORT SUPPORT)
    // =============================================================
    function renderInventoryReport() {
        const tbody = $("#inventory_body");
        tbody.empty();

        if (!lastReportData || !lastReportData.length) {
            tbody.append('<tr><td colspan="5" class="text-center text-muted py-3">No film inventory records found for this range.</td></tr>');
            return;
        }

        // Group rows by iso_date so yellow event rows stay attached to their date
        const groupsMap = new Map();
        lastReportData.forEach(row => {
            const key = row.iso_date || row.date;
            if (!groupsMap.has(key)) {
                groupsMap.set(key, { iso: key, packets: [], normals: [] });
            }
            const g = groupsMap.get(key);
            if (row.type === "packet") g.packets.push(row);
            else g.normals.push(row);
        });

        const sortedGroups = Array.from(groupsMap.values()).sort((a, b) => {
            return sortOrder === "asc"
                ? a.iso.localeCompare(b.iso)
                : b.iso.localeCompare(a.iso);
        });

        sortedGroups.forEach(group => {
            if (showEvents) {
                group.packets.forEach(row => {
                    const safeMsg = $("<div>").text(`${row.date} — ${row.message}`).html();
                    tbody.append(`
                        <tr style="background:#fef08a; color:#111827; font-weight:bold;">
                            <td colspan="5" style="background:#fef08a; color:#111827;">${safeMsg}</td>
                        </tr>
                    `);
                });
            }
            group.normals.forEach(row => {
                tbody.append(`
                    <tr>
                        <td>${row.date}</td>
                        <td>${row.opening}</td>
                        <td>${row.closing}</td>
                        <td>${row.used}</td>
                        <td>${row.total_use}</td>
                    </tr>
                `);
            });
        });
    }


    // =============================================================
    // EXCEL EXPORT (SheetJS)
    // =============================================================
    $("#exportExcel").on("click", function () {
        let table = document.getElementById("inventory_report");
        let wb = XLSX.utils.table_to_book(table, { sheet: "Inventory Report" });
        XLSX.writeFile(wb, "MRI_Inventory_Report.xlsx");
    });


    // =============================================================
    // PDF EXPORT (jsPDF + autoTable)
    // =============================================================
    $("#exportPDF").on("click", function () {
        const { jsPDF } = window.jspdf;
        let doc = new jsPDF("landscape");

        doc.text("MRI Inventory Report", 14, 15);

        doc.autoTable({
            html: "#inventory_report",
            startY: 20,
            theme: "grid",
            styles: { fontSize: 8 }
        });

        doc.save("MRI_Inventory_Report.pdf");
    });


    // Helper (local calendar YYYY-MM-DD, never UTC shifted)
    function formatDate(dateObj) {
        let d = new Date(dateObj);
        let y = d.getFullYear();
        let m = String(d.getMonth() + 1).padStart(2, "0");
        let day = String(d.getDate()).padStart(2, "0");
        return `${y}-${m}-${day}`;
    }

});
