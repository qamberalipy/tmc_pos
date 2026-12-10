// Cached dataset & lookup maps for Admin PDF/Excel exports
let allTestRegistrationsData = [];
let testsByIdMap = {};
let departmentsMap = {};

// Load All Test Registrations
function getAllTestRegistrations() {
    myshowLoader();
    return axios.get(baseUrl + "/registrations/test-registration")
        .then(res => {
            let data = res.data || [];
            allTestRegistrationsData = data;
            testsByIdMap = {};
            data.forEach(t => {
                testsByIdMap[String(t.id)] = t;
            });

            let dtable = $("#testReg_table").DataTable({
                destroy: true,
                responsive: true,
                pageLength: 14,
                lengthChange: false
            });
            dtable.clear().draw();

            $.each(data, function (i, t) {
                let statusToggle = `
                    <label class="switch-toggle-table">
                        <input type="checkbox" ${t.is_active ? "checked" : ""} 
                               data-id="${t.id}" class="status-toggle">
                        <span class="slider-toggle round-toggle"></span>
                    </label>
                `;

                let editBtn = `
                    <button class="border btn edit-testReg" data-id="${t.id}">
                        <i class="bi-pencil-fill text-success"></i>
                    </button>
                `;

                dtable.row.add([
                    `T#${t.id}`,
                    t.test_name || "-",
                    t.sample_collection || "-",
                    t.department_id || "-",
                    t.category || "Other",
                    t.charges || "-",
                    t.max_discounted_price !== null && t.max_discounted_price !== undefined ? t.max_discounted_price : "-",
                    t.required_days == "0" ? "Same day" : (t.required_days || "-"),
                    t.sequence_no || "-",
                    t.description || "-",
                    `<div class="fw-semibold">${t.created_by || "-"}</div><div class="text-muted small font-monospace">${(typeof formatTestTimestamp === "function" ? formatTestTimestamp(t.created_at) : t.created_at) || ""}</div>`,
                    statusToggle,
                    editBtn
                ]).draw(false);
            });

            myhideLoader();
        })
        .catch(err => {
            console.error("Error fetching test registrations:", err);
            myhideLoader();
        });
}

// -----------------------------
// Edit Test Registration
// -----------------------------
$(document).on("click", ".edit-testReg", function () {
    let id = $(this).data("id");
    myshowLoader();
    axios.get(baseUrl + "/registrations/test-registration/" + id)
        .then(res => {
            let t = res.data;
            myhideLoader();
            // Fill modal fields
            $("#test_name").val(t.test_name);
            $("#sample_collection").val(t.sample_collection);
            $("#department_name").val(t.department_id); 
            $("#test_category").val(t.category || "Other");
            $("#charge").val(t.charges);
            $("#max_discounted_price").val(t.max_discounted_price !== null && t.max_discounted_price !== undefined ? t.max_discounted_price : "");
            $("#required_days").val(t.required_days);
            $("#sequence").val(t.sequence_no);
            $("#no_of_films").val(t.no_of_films);
            $("#description").val(t.description);

            // Store ID for update
            $("#update_testReg").data("id", t.id);

            $("#addtestRegModal").modal("show");
        })
        .catch(err => {
            myhideLoader(); 
            console.error("Error fetching testReg by ID:", err);
            showToastMessage("error", "Failed to fetch test details!");
        });
});

// -----------------------------
// Update Test Registration
// -----------------------------
$(document).on("click", "#update_testReg", function () {
    myshowLoader();
    let id = $(this).data("id");

    let payload = {
        test_name: $("#test_name").val().trim(),
        sample_collection: $("#sample_collection").val().trim(),
        department_id: $("#department_name").val(),
        category: $("#test_category").val(),
        charges: $("#charge").val(),
        max_discounted_price: $("#max_discounted_price").val().trim(),
        required_days: $("#required_days").val(),
        sequence_no: $("#sequence").val(),
        no_of_films: $("#no_of_films").val(),
        description: $("#description").val().trim()
    };

    if (payload.max_discounted_price !== "" && parseFloat(payload.max_discounted_price) > parseFloat(payload.charges)) {
        myhideLoader();
        showToastMessage("error", "Max Discounted Price cannot exceed Charges!");
        return;
    }

    axios.put(baseUrl + "/registrations/test-registration/" + id, payload)
        .then(res => {
            myhideLoader();
            showToastMessage("success", res.data.message || "Test Registration updated!");
            $("#addtestRegModal").modal("hide");
            getAllTestRegistrations();
        })
        .catch(err => {
            myhideLoader();
            console.error("Error updating test registration:", err);
            let msg = err.response?.data?.error || "Failed to update Test Registration!";
            showToastMessage("error", msg);
        });
});

// -----------------------------
// Toggle Status
// -----------------------------
$(document).on("change", ".status-toggle", function () {
    let id = $(this).data("id");
    let isActive = $(this).is(":checked");
    myshowLoader();
    axios.patch(baseUrl + "/registrations/test-registration/" + id + "/status", { is_active: isActive })
        .then(res => {
            myhideLoader();
            showToastMessage("success", res.data.message);
            getAllTestRegistrations();
        })
        .catch(err => {
            myhideLoader(); 
            console.error("Error toggling status:", err);
            showToastMessage("error", "Failed to update status!");
        });
});

// -----------------------------
// Init
// -----------------------------
function getAllDepartmentsList() {
    return axios.get(baseUrl + '/admin/department/list')
      .then(res => {
          let departments = res.data || [];
          departmentsMap = {};
          let $departmentSelect = $('#department_name');
          $departmentSelect.empty();
          if (!departments.length) {
              $departmentSelect.append('<option value="">No Department Found</option>').prop('disabled', true);
              return;
          }
          $departmentSelect.append('<option value="">Select Department</option>').prop('disabled', false);
          $.each(departments, (i, department) => {
              departmentsMap[String(department.id)] = department.name;
              $departmentSelect.append(`<option value="${department.id}">${department.name}</option>`);
          });
      });
}

// -----------------------------
// Admin Export Helpers (Excel & PDF)
// -----------------------------
function getExportableTests() {
    if ($.fn.DataTable.isDataTable("#testReg_table")) {
        const dt = $("#testReg_table").DataTable();
        const rowsData = dt.rows({ search: "applied", order: "applied" }).data().toArray();
        const matched = [];
        rowsData.forEach(row => {
            const rawId = String(row[0] || "").replace(/^T#/i, "").trim();
            if (testsByIdMap[rawId]) {
                matched.push(testsByIdMap[rawId]);
            }
        });
        return {
            tests: matched,
            searchQuery: (dt.search() || "").trim()
        };
    }
    return {
        tests: allTestRegistrationsData || [],
        searchQuery: ""
    };
}

function resolveDepartmentName(deptId) {
    if (deptId === null || deptId === undefined || deptId === "") return "-";
    return departmentsMap[String(deptId)] || String(deptId);
}

function formatRequiredDays(val) {
    if (val === null || val === undefined || val === "") return "-";
    if (String(val) === "0") return "Same day";
    return String(val);
}

function formatTestTimestamp(val) {
    if (!val) return "";
    const d = new Date(val);
    if (isNaN(d.getTime())) return String(val);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const dd = String(d.getDate()).padStart(2, "0");
    const mmm = months[d.getMonth()];
    const yyyy = d.getFullYear();
    let hours = d.getHours();
    const ampm = hours >= 12 ? "PM" : "AM";
    hours = hours % 12 || 12;
    const hh = String(hours).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    const ss = String(d.getSeconds()).padStart(2, "0");
    return `${dd}-${mmm}-${yyyy} ${hh}:${mm}:${ss} ${ampm}`;
}

function getExportFileDateStamp() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
}

function getGeneratedNowLabel() {
    return new Date().toLocaleString("en-GB", {
        day: "2-digit",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: true
    });
}

// Export to Excel (Admin Only)
$(document).on("click", "#btnExportTestsExcel", function () {
    if (typeof XLSX === "undefined") {
        showToastMessage("error", "Excel export library failed to load. Please refresh the page.");
        return;
    }
    const { tests } = getExportableTests();
    if (!tests.length) {
        showToastMessage("warning", "No test records available to export.");
        return;
    }

    const headers = [
        "S.No",
        "Test ID",
        "Test Name",
        "Department",
        "Category",
        "Charges (Rs.)",
        "Max Disc. Price (Rs.)",
        "No. of Films",
        "Required Days",
        "Sample Collection",
        "Seq No",
        "Description",
        "Status",
        "Created By",
        "Created At"
    ];

    const rows = tests.map((t, idx) => {
        const numericCharge = t.charges !== null && t.charges !== undefined && t.charges !== "" && !isNaN(Number(t.charges))
            ? Number(t.charges)
            : 0;
        const maxDiscPrice = t.max_discounted_price !== null && t.max_discounted_price !== undefined && t.max_discounted_price !== "" && !isNaN(Number(t.max_discounted_price))
            ? Number(t.max_discounted_price)
            : "-";
        const numericFilms = t.no_of_films !== null && t.no_of_films !== undefined && t.no_of_films !== "" && !isNaN(Number(t.no_of_films))
            ? Number(t.no_of_films)
            : 0;
        return [
            idx + 1,
            `T#${t.id}`,
            t.test_name || "-",
            resolveDepartmentName(t.department_id),
            t.category || "Other",
            numericCharge,
            maxDiscPrice,
            numericFilms,
            formatRequiredDays(t.required_days),
            t.sample_collection || "-",
            t.sequence_no !== null && t.sequence_no !== undefined && t.sequence_no !== "" ? t.sequence_no : "-",
            t.description || "-",
            t.is_active ? "Active" : "Inactive",
            t.created_by || "-",
            formatTestTimestamp(t.created_at) || "-"
        ];
    });

    const worksheet = XLSX.utils.aoa_to_sheet([headers, ...rows]);
    worksheet["!cols"] = [
        { wch: 7 },   // S.No
        { wch: 10 },  // Test ID
        { wch: 36 },  // Test Name
        { wch: 22 },  // Department
        { wch: 15 },  // Category
        { wch: 14 },  // Charges (Rs.)
        { wch: 19 },  // Max Disc. Price (Rs.)
        { wch: 12 },  // No. of Films
        { wch: 14 },  // Required Days
        { wch: 20 },  // Sample Collection
        { wch: 10 },  // Seq No
        { wch: 34 },  // Description
        { wch: 11 },  // Status
        { wch: 18 },  // Created By
        { wch: 24 }   // Created At
    ];

    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, worksheet, "Test Registrations");
    XLSX.writeFile(workbook, `TMC_Test_Registrations_${getExportFileDateStamp()}.xlsx`);
});

// Export to PDF (Admin Only)
$(document).on("click", "#btnExportTestsPDF", function () {
    if (!window.jspdf || !window.jspdf.jsPDF) {
        showToastMessage("error", "PDF export library failed to load. Please refresh the page.");
        return;
    }
    const { tests, searchQuery } = getExportableTests();
    if (!tests.length) {
        showToastMessage("warning", "No test records available to export.");
        return;
    }

    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();

    const activeCount = tests.filter(t => t.is_active).length;
    const inactiveCount = tests.length - activeCount;

    // Header Banner
    doc.setFillColor(2, 26, 113);
    doc.rect(0, 0, pageWidth, 22, "F");

    doc.setTextColor(255, 255, 255);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(14);
    doc.text("TMC Diagnostic Center - Test Registration Catalog", 10, 10);

    doc.setFont("helvetica", "normal");
    doc.setFontSize(8.5);
    let subtitle = `Generated On: ${getGeneratedNowLabel()}   |   Total Tests: ${tests.length} (Active: ${activeCount}, Inactive: ${inactiveCount})`;
    if (searchQuery) {
        subtitle += `   |   Filter: "${searchQuery}"`;
    }
    doc.text(subtitle, 10, 17);

    const CREATED_BY_COL = 13;

    const bodyRows = tests.map((t, idx) => {
        const chargeNum = t.charges !== null && t.charges !== undefined && t.charges !== "" && !isNaN(Number(t.charges))
            ? Number(t.charges).toLocaleString("en-US")
            : "-";
        const maxDiscNum = t.max_discounted_price !== null && t.max_discounted_price !== undefined && t.max_discounted_price !== "" && !isNaN(Number(t.max_discounted_price))
            ? Number(t.max_discounted_price).toLocaleString("en-US")
            : "-";
        const filmsVal = t.no_of_films !== null && t.no_of_films !== undefined && t.no_of_films !== ""
            ? String(t.no_of_films)
            : "0";
        const creatorName = t.created_by || "-";
        const createdStamp = formatTestTimestamp(t.created_at);
        const createdCell = createdStamp ? `${creatorName}\n${createdStamp}` : creatorName;
        return [
            String(idx + 1),
            `T#${t.id}`,
            t.test_name || "-",
            resolveDepartmentName(t.department_id),
            t.category || "Other",
            chargeNum,
            maxDiscNum,
            filmsVal,
            formatRequiredDays(t.required_days),
            t.sample_collection || "-",
            t.sequence_no !== null && t.sequence_no !== undefined && t.sequence_no !== "" ? String(t.sequence_no) : "-",
            t.description || "-",
            t.is_active ? "Active" : "Inactive",
            createdCell
        ];
    });

    doc.autoTable({
        startY: 26,
        margin: { left: 10, right: 10, bottom: 14 },
        head: [[
            "S.No",
            "Test ID",
            "Test Name",
            "Department",
            "Category",
            "Charges (Rs.)",
            "Max Disc. Price",
            "Films",
            "Req. Days",
            "Sample Coll.",
            "Seq No",
            "Description",
            "Status",
            "Created By"
        ]],
        body: bodyRows,
        theme: "grid",
        headStyles: {
            fillColor: [2, 26, 113],
            textColor: [255, 255, 255],
            fontStyle: "bold",
            fontSize: 7.5,
            halign: "center",
            valign: "middle"
        },
        styles: {
            font: "helvetica",
            fontSize: 7.5,
            cellPadding: 2,
            valign: "middle",
            overflow: "linebreak",
            textColor: [30, 30, 30]
        },
        alternateRowStyles: {
            fillColor: [246, 248, 252]
        },
        columnStyles: {
            0: { cellWidth: 9, halign: "center" },
            1: { cellWidth: 13, halign: "center" },
            2: { cellWidth: 40, halign: "left" },
            3: { cellWidth: 23, halign: "left" },
            4: { cellWidth: 18, halign: "left" },
            5: { cellWidth: 20, halign: "right" },
            6: { cellWidth: 20, halign: "right" },
            7: { cellWidth: 10, halign: "center" },
            8: { cellWidth: 15, halign: "center" },
            9: { cellWidth: 19, halign: "left" },
            10: { cellWidth: 12, halign: "center" },
            11: { cellWidth: 33, halign: "left" },
            12: { cellWidth: 14, halign: "center" },
            13: { cellWidth: 31, halign: "left" }
        },
        didParseCell: function (data) {
            if (data.section === "body" && data.column.index === 12) {
                if (data.cell.raw === "Active") {
                    data.cell.styles.textColor = [22, 128, 61];
                    data.cell.styles.fontStyle = "bold";
                } else {
                    data.cell.styles.textColor = [185, 28, 28];
                    data.cell.styles.fontStyle = "bold";
                }
            }
        },
        willDrawCell: function (data) {
            if (data.section === "body" && data.column.index === CREATED_BY_COL) {
                data.cell.text = [];
            }
        },
        didDrawCell: function (data) {
            if (data.section === "body" && data.column.index === CREATED_BY_COL) {
                const raw = String(data.cell.raw || "-");
                const parts = raw.split("\n");
                const nameLine = parts[0] || "-";
                const dateLine = parts[1] || "";

                const padX = 2;
                const maxWidth = data.cell.width - padX * 2;
                const x = data.cell.x + padX;
                const centerY = data.cell.y + data.cell.height / 2;

                doc.setFont("helvetica", "normal");
                doc.setFontSize(7.5);
                doc.setTextColor(30, 30, 30);
                const wrappedName = doc.splitTextToSize(nameLine, maxWidth);

                if (dateLine) {
                    const nameHeight = wrappedName.length * 3.0;
                    const dateHeight = 2.3;
                    const gap = 0.8;
                    const totalH = nameHeight + gap + dateHeight;
                    let curY = centerY - totalH / 2 + 2.2;

                    doc.text(wrappedName, x, curY);
                    curY += nameHeight + gap;

                    doc.setFont("helvetica", "normal");
                    doc.setFontSize(5.6);
                    doc.setTextColor(135, 140, 150);
                    const wrappedDate = doc.splitTextToSize(dateLine, maxWidth);
                    doc.text(wrappedDate, x, curY);
                } else {
                    const nameHeight = wrappedName.length * 3.0;
                    const curY = centerY - nameHeight / 2 + 2.2;
                    doc.text(wrappedName, x, curY);
                }
            }
        }
    });

    const totalPages = doc.internal.getNumberOfPages();
    for (let i = 1; i <= totalPages; i++) {
        doc.setPage(i);
        doc.setFont("helvetica", "normal");
        doc.setFontSize(8);
        doc.setTextColor(100, 100, 100);
        doc.text("TMC Diagnostic Center - Confidential Test Tariff & Catalog", 10, pageHeight - 6);
        doc.text(`Page ${i} of ${totalPages}`, pageWidth - 10, pageHeight - 6, { align: "right" });
    }

    doc.save(`TMC_Test_Registrations_${getExportFileDateStamp()}.pdf`);
});

$(document).ready(function () {
    Promise.all([
        getAllDepartmentsList(),
        getAllTestRegistrations()
    ])
    .then(() => {
        console.log("All data loaded successfully!");
    })
    .catch(err => {
        console.error("Error during page load:", err);
    });
});