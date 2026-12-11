// Cached dataset & lookup map for Admin PDF/Excel exports
let allReferredData = [];
let referredByIdMap = {};
let activeReferredTab = "all";

function escapeAttrHtml(str) {
    return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
}

// Open modal for adding new referred
$(document).on("click", "#trigger_add_referred", function () {
    $("#referred_form")[0].reset();
    $("#referred_id").val("");
    $("#discount_value").prop("disabled", true);
    if (activeReferredTab === "doctor") {
        $("#referred_type").val("true");
    } else if (activeReferredTab === "non_doctor") {
        $("#referred_type").val("false");
    } else {
        $("#referred_type").val("");
    }
    $("#referredModalLabel").text("Add Referred");
    $("#referredModal").modal("show");
});

// Switch between All / Referred Dr. / Non-Dr. tabs
$(document).on("click", ".ref-tab-btn", function () {
    const nextTab = $(this).data("tab") || "all";
    if (nextTab === activeReferredTab) return;
    activeReferredTab = nextTab;
    $(".ref-tab-btn").removeClass("active").attr("aria-selected", "false");
    $(this).addClass("active").attr("aria-selected", "true");
    renderReferredTable();
});

// Render table for the active tab & update live tab counters
function renderReferredTable() {
    const allCount = allReferredData.length;
    const doctorCount = allReferredData.filter(r => Boolean(r.is_doctor)).length;
    const nonDoctorCount = allCount - doctorCount;

    $("#refCntAll").text(allCount);
    $("#refCntDoctor").text(doctorCount);
    $("#refCntNonDoctor").text(nonDoctorCount);

    let filtered = allReferredData;
    if (activeReferredTab === "doctor") {
        filtered = allReferredData.filter(r => Boolean(r.is_doctor));
    } else if (activeReferredTab === "non_doctor") {
        filtered = allReferredData.filter(r => !r.is_doctor);
    }

    let dtable = $("#referred_table").DataTable({
        destroy: true,
        responsive: true,
        pageLength: 14,
        lengthChange: false
    });
    dtable.clear();

    const isAdmin = Boolean(window.IS_ADMIN_USER);

    $.each(filtered, function (i, r) {
        let type = r.is_doctor ? "Doctor" : "Non-Doctor";
        let statusToggle = `
            <label class="switch-toggle-table">
                <input type="checkbox" ${r.is_active ? "checked" : ""} 
                       data-id="${r.id}" class="status-toggle">
                <span class="slider-toggle round-toggle"></span>
            </label>
        `;
        let editBtn = `
            <button class="border btn btn-sm edit-referred" data-id="${r.id}" title="Edit Referred Person">
                <i class="bi-pencil-fill text-success"></i>
            </button>
        `;
        let deleteBtn = isAdmin ? `
            <button class="border btn btn-sm delete-referred" data-id="${r.id}" data-name="${escapeAttrHtml(r.name)}" title="Delete Referred Person">
                <i class="bi-trash-fill text-danger"></i>
            </button>
        ` : "";
        let actionsHtml = `<div class="d-inline-flex align-items-center gap-1">${editBtn}${deleteBtn}</div>`;

        dtable.row.add([
            `R#${r.id}`,
            r.name,
            type,
            r.contact_no || "-",
            r.location || "-",
            statusToggle,
            actionsHtml
        ]);
    });

    dtable.draw(false);
}

// Load all referred persons
function getAllReferred() {
    myshowLoader();
    return axios.get(baseUrl + "/registrations/referred")
        .then(res => {
            let data = res.data || [];
            allReferredData = data;
            referredByIdMap = {};
            data.forEach(r => {
                referredByIdMap[String(r.id)] = r;
            });

            renderReferredTable();
            myhideLoader();
        })
        .catch(err => {
            console.error("Error fetching referred:", err);
            myhideLoader();
        });
}

// Save referred (Create or Update)
$(document).on("submit", "#referred_form", function (e) {
    e.preventDefault();
    myshowLoader();

    let id = $("#referred_id").val();
    let payload = {
        name: $("#doctor_name").val().trim(),
        contact_no: $("#contact_no").val().trim(),
        specialization: $("#specialization").val().trim(),
        location: $("#location").val().trim(),
        is_doctor: $("#referred_type").val() === "true",
        discount_to_patient: {
            give_discount: $("#give_discount").is(":checked"),
            value: parseFloat($("#discount_value").val()) || 0
        },
    };

    if (!payload.name) {
        myhideLoader();
        showToastMessage("error", "Name is required!");
        return;
    }
    if (payload.contact_no.length !== 11) {
        myhideLoader();
        showToastMessage("error", "Contact No must be exactly 11 digits!");
        return;
    }

    let request = id
        ? axios.put(`${baseUrl}/registrations/referred/${id}`, payload)
        : axios.post(`${baseUrl}/registrations/referred`, payload);

    request.then(res => {
        showToastMessage("success", res.data.message || "Saved successfully!");
        $("#referredModal").modal("hide");
        getAllReferred();
    })
    .catch(err => {
        console.error("Error saving referred:", err);
        showToastMessage("error", err.response?.data?.error || "Something went wrong!");
    })
    .finally(() => {
        myhideLoader();
    });
});

// Edit referred
$(document).on("click", ".edit-referred", function () {
    let id = $(this).data("id");
    myshowLoader();

    axios.get(`${baseUrl}/registrations/referred/${id}`)
        .then(res => {
            const r = res.data;

            $("#referred_id").val(r.id);
            $("#doctor_name").val(r.name);
            $("#contact_no").val(r.contact_no);
            $("#specialization").val(r.specialization);
            $("#location").val(r.location);
            $("#referred_type").val(r.is_doctor ? "true" : "false");
            $("#give_discount").prop("checked", r.discount_to_patient?.give_discount);
            $("#discount_value").val(r.discount_to_patient?.value || 0);

            $("#referredModalLabel").text("Edit Referred");
            $("#referredModal").modal("show");
        })
        .catch(err => {
            console.error(err);
            showToastMessage("error", "Failed to load referred data!");
        })
        .finally(() => {
            myhideLoader();
        });
});

// Toggle status
$(document).on("change", ".status-toggle", function () {
    let id = $(this).data("id");
    let newStatus = $(this).is(":checked");
    let $checkbox = $(this);

    Swal.fire({
        title: "Are you sure?",
        text: `This referred will be ${newStatus ? "activated" : "deactivated"}!`,
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#28a745",
        cancelButtonColor: "#212529",
        confirmButtonText: `Yes, ${newStatus ? "activate" : "deactivate"} it!`
    }).then(result => {
        if (result.isConfirmed) {
            axios.patch(`${baseUrl}/registrations/referred/${id}/status`, { is_active: newStatus })
                .then(res => {
                    if (referredByIdMap[String(id)]) {
                        referredByIdMap[String(id)].is_active = newStatus;
                    }
                    showToastMessage("success", res.data.message || "Status updated!");
                })
                .catch(err => {
                    console.error(err);
                    showToastMessage("error", "Failed to update status!");
                    $checkbox.prop("checked", !newStatus);
                });
        } else {
            $checkbox.prop("checked", !newStatus);
        }
    });
});

// Delete referred (Admin Only)
$(document).on("click", ".delete-referred", function () {
    if (!window.IS_ADMIN_USER) return;
    let id = $(this).data("id");
    let name = $(this).data("name") || `R#${id}`;

    Swal.fire({
        title: "Delete Referred Person?",
        text: `Are you sure you want to permanently delete "${name}" (R#${id})? This action cannot be undone.`,
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#dc3545",
        cancelButtonColor: "#6c757d",
        confirmButtonText: "Yes, delete"
    }).then(result => {
        if (result.isConfirmed) {
            myshowLoader();
            axios.delete(`${baseUrl}/registrations/referred/${id}`)
                .then(res => {
                    showToastMessage("success", res.data.message || "Referred person deleted!");
                    getAllReferred();
                })
                .catch(err => {
                    console.error("Error deleting referred:", err);
                    showToastMessage("error", err.response?.data?.error || "Failed to delete referred person!");
                    myhideLoader();
                });
        }
    });
});

// -----------------------------
// Admin Export Helpers (Excel & PDF)
// -----------------------------
function getExportableReferred() {
    if ($.fn.DataTable.isDataTable("#referred_table")) {
        const dt = $("#referred_table").DataTable();
        const rowsData = dt.rows({ search: "applied", order: "applied" }).data().toArray();
        const matched = [];
        rowsData.forEach(row => {
            const rawId = String(row[0] || "").replace(/^R#/i, "").trim();
            if (referredByIdMap[rawId]) {
                matched.push(referredByIdMap[rawId]);
            }
        });
        return {
            items: matched,
            searchQuery: (dt.search() || "").trim()
        };
    }
    return {
        items: allReferredData || [],
        searchQuery: ""
    };
}

function formatReferredSubtleDateTime(val) {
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

function getReferredExportFileDateStamp() {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
}

function formatDiscountLabel(disc) {
    if (!disc || !disc.give_discount) return "No";
    const val = disc.value !== null && disc.value !== undefined && disc.value !== "" ? disc.value : 0;
    return `Yes (${val})`;
}

// Export Referred Persons to Excel (Admin Only)
$(document).on("click", "#btnExportReferredExcel", function () {
    if (typeof XLSX === "undefined") {
        showToastMessage("error", "Excel export library failed to load. Please refresh the page.");
        return;
    }
    const { items } = getExportableReferred();
    if (!items.length) {
        showToastMessage("warning", "No referred person records available to export.");
        return;
    }

    const headers = [
        "S.No",
        "Ref ID",
        "Name",
        "Type",
        "Contact No",
        "Specialization",
        "Location",
        "Branch",
        "Give Patient Discount",
        "Discount Value",
        "Status",
        "Created By",
        "Created At"
    ];

    const rows = items.map((r, idx) => {
        const disc = r.discount_to_patient || {};
        const giveDisc = Boolean(disc.give_discount);
        const discVal = giveDisc && disc.value !== null && disc.value !== undefined && !isNaN(Number(disc.value))
            ? Number(disc.value)
            : 0;
        return [
            idx + 1,
            `R#${r.id}`,
            r.name || "-",
            r.is_doctor ? "Doctor" : "Non-Doctor",
            r.contact_no || "-",
            r.specialization || "-",
            r.location || "-",
            r.branch || "-",
            giveDisc ? "Yes" : "No",
            discVal,
            r.is_active ? "Active" : "Inactive",
            r.created_by || "-",
            formatReferredSubtleDateTime(r.created_at) || "-"
        ];
    });

    const worksheet = XLSX.utils.aoa_to_sheet([headers, ...rows]);
    worksheet["!cols"] = [
        { wch: 7 },   // S.No
        { wch: 10 },  // Ref ID
        { wch: 30 },  // Name
        { wch: 13 },  // Type
        { wch: 16 },  // Contact No
        { wch: 24 },  // Specialization
        { wch: 26 },  // Location
        { wch: 20 },  // Branch
        { wch: 20 },  // Give Patient Discount
        { wch: 15 },  // Discount Value
        { wch: 11 },  // Status
        { wch: 20 },  // Created By
        { wch: 25 }   // Created At
    ];

    const workbook = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(workbook, worksheet, "Referred Persons");
    const tabFileSuffix = activeReferredTab === "doctor"
        ? "Referred_Doctors"
        : (activeReferredTab === "non_doctor" ? "Referred_Non_Doctors" : "Referred_Persons");
    XLSX.writeFile(workbook, `TMC_${tabFileSuffix}_${getReferredExportFileDateStamp()}.xlsx`);
});

// Export Referred Persons to PDF (Admin Only)
$(document).on("click", "#btnExportReferredPDF", function () {
    if (!window.jspdf || !window.jspdf.jsPDF) {
        showToastMessage("error", "PDF export library failed to load. Please refresh the page.");
        return;
    }
    const { items, searchQuery } = getExportableReferred();
    if (!items.length) {
        showToastMessage("warning", "No referred person records available to export.");
        return;
    }

    const { jsPDF } = window.jspdf;
    const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
    const pageWidth = doc.internal.pageSize.getWidth();
    const pageHeight = doc.internal.pageSize.getHeight();

    const doctorCount = items.filter(r => r.is_doctor).length;
    const nonDoctorCount = items.length - doctorCount;
    const activeCount = items.filter(r => r.is_active).length;
    const inactiveCount = items.length - activeCount;

    // Header Banner
    doc.setFillColor(2, 26, 113);
    doc.rect(0, 0, pageWidth, 22, "F");

    doc.setTextColor(255, 255, 255);
    doc.setFont("helvetica", "bold");
    doc.setFontSize(14);
    doc.text("TMC Diagnostic Center - Referred Person Directory", 10, 10);

    doc.setFont("helvetica", "normal");
    doc.setFontSize(8.5);
    const tabLabel = activeReferredTab === "doctor"
        ? "Referred Dr."
        : (activeReferredTab === "non_doctor" ? "Non-Dr." : "All");
    let subtitle = `Generated On: ${formatReferredSubtleDateTime(new Date())}   |   Tab: ${tabLabel}   |   Total: ${items.length} (Doctors: ${doctorCount}, Non-Doctors: ${nonDoctorCount} | Active: ${activeCount}, Inactive: ${inactiveCount})`;
    if (searchQuery) {
        subtitle += `   |   Filter: "${searchQuery}"`;
    }
    doc.text(subtitle, 10, 17);

    const CREATED_BY_COL = 10;

    const bodyRows = items.map((r, idx) => {
        const creatorName = r.created_by || "-";
        const createdStamp = formatReferredSubtleDateTime(r.created_at);
        const createdCell = createdStamp ? `${creatorName}\n${createdStamp}` : creatorName;
        return [
            String(idx + 1),
            `R#${r.id}`,
            r.name || "-",
            r.is_doctor ? "Doctor" : "Non-Doctor",
            r.contact_no || "-",
            r.specialization || "-",
            r.location || "-",
            r.branch || "-",
            formatDiscountLabel(r.discount_to_patient),
            r.is_active ? "Active" : "Inactive",
            createdCell
        ];
    });

    doc.autoTable({
        startY: 26,
        margin: { left: 10, right: 10, bottom: 14 },
        head: [[
            "S.No",
            "Ref ID",
            "Name",
            "Type",
            "Contact No",
            "Specialization",
            "Location",
            "Branch",
            "Pt. Discount",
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
            0: { cellWidth: 10, halign: "center" },
            1: { cellWidth: 14, halign: "center" },
            2: { cellWidth: 42, halign: "left" },
            3: { cellWidth: 20, halign: "center" },
            4: { cellWidth: 26, halign: "center" },
            5: { cellWidth: 34, halign: "left" },
            6: { cellWidth: 34, halign: "left" },
            7: { cellWidth: 26, halign: "left" },
            8: { cellWidth: 22, halign: "center" },
            9: { cellWidth: 16, halign: "center" },
            10: { cellWidth: 33, halign: "left" }
        },
        didParseCell: function (data) {
            if (data.section === "body" && data.column.index === 9) {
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
        doc.text("TMC Diagnostic Center - Confidential Referred Persons Directory", 10, pageHeight - 6);
        doc.text(`Page ${i} of ${totalPages}`, pageWidth - 10, pageHeight - 6, { align: "right" });
    }

    const pdfTabSuffix = activeReferredTab === "doctor"
        ? "Referred_Doctors"
        : (activeReferredTab === "non_doctor" ? "Referred_Non_Doctors" : "Referred_Persons");
    doc.save(`TMC_${pdfTabSuffix}_${getReferredExportFileDateStamp()}.pdf`);
});

// Init
$(document).ready(function () {
    getAllReferred();
    $('#discount_value').prop('disabled', true);
      $('#give_discount').on('change', function () {
    if ($(this).is(':checked')) {
      $('#discount_value').prop('disabled', false);
    } else {
      $('#discount_value').prop('disabled', true).val('');
    }
  });
});
