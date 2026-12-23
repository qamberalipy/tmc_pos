let branchAdvanceEmployees = [];
let branchEmployeesById = {};
let advanceExpenseHeadId = null;
let advanceExpenseHeadIds = [];
let overtimeExpenseHeadId = null;
let overtimeExpenseHeadIds = [];

// Photo attachment state for Add/Edit Expense form
let pendingFormPhotoFile = null;
let existingFormPhotoUrl = null;
let removeExistingFormPhoto = false;

// Photo attachment state for Attach-Later modal
let pendingLaterPhotoFile = null;

// Live camera state
let cameraStream = null;
let cameraTarget = "form"; // "form" | "later"
let cameraFacingMode = "environment";

// Photo viewer modal state
let viewerExpenseId = null;

// Admin History modal state
let currentHistAction = "all";

// Group expenses table by Expense Head (default ON)
let groupExpensesByHead = true;

$(document).on("click", "#btnExpGroupHead", function () {
    if (groupExpensesByHead) return;
    groupExpensesByHead = true;
    $("#btnExpGroupHead").removeClass("btn-outline-secondary").addClass("btn-primary");
    $("#btnExpChrono").removeClass("btn-primary").addClass("btn-outline-secondary");
    if ($.fn.DataTable.isDataTable("#expense_table")) {
        $("#expense_table").DataTable().order([[1, "asc"], [9, "desc"]]).draw();
    }
});

$(document).on("click", "#btnExpChrono", function () {
    if (!groupExpensesByHead) return;
    groupExpensesByHead = false;
    $("#btnExpChrono").removeClass("btn-outline-secondary").addClass("btn-primary");
    $("#btnExpGroupHead").removeClass("btn-primary").addClass("btn-outline-secondary");
    if ($.fn.DataTable.isDataTable("#expense_table")) {
        $("#expense_table").DataTable().order([[9, "desc"]]).draw();
    }
});

function escExpH(s) {
    return String(s == null ? "" : s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function loadBranchEmployeesForAdvance(preselectEmployeeId = "") {
    return axios.get(`${baseUrl}/transactions/api/branch-employees`)
        .then(function (res) {
            const d = res.data || {};
            advanceExpenseHeadId = d.advance_expense_head_id ? String(d.advance_expense_head_id) : null;
            advanceExpenseHeadIds = (d.advance_expense_head_ids || []).map(String);
            if (advanceExpenseHeadId && !advanceExpenseHeadIds.includes(advanceExpenseHeadId)) {
                advanceExpenseHeadIds.push(advanceExpenseHeadId);
            }
            overtimeExpenseHeadId = d.overtime_expense_head_id ? String(d.overtime_expense_head_id) : null;
            overtimeExpenseHeadIds = (d.overtime_expense_head_ids || []).map(String);
            if (overtimeExpenseHeadId && !overtimeExpenseHeadIds.includes(overtimeExpenseHeadId)) {
                overtimeExpenseHeadIds.push(overtimeExpenseHeadId);
            }
            branchAdvanceEmployees = d.employees || [];
            branchEmployeesById = {};
            const $sel = $("#advance_employee_id");
            const currentVal = preselectEmployeeId ? String(preselectEmployeeId) : String($sel.val() || "");
            $sel.html('<option value="">-- Select Employee --</option>');
            branchAdvanceEmployees.forEach(function (e) {
                branchEmployeesById[String(e.id)] = e;
                const label = e.designation ? `${e.name} (${e.designation})` : e.name;
                $sel.append(`<option value="${e.id}" data-name="${e.name.replace(/"/g, '&quot;')}">${escExpH(label)}</option>`);
            });
            if (currentVal) {
                $sel.val(currentVal);
            }
        })
        .catch(function (err) {
            console.warn("Could not load branch employees for advances/overtime:", err);
        });
}

function isSelectedHeadSalaryAdvance() {
    const val = String($("#expense_head_id").val() || "");
    const txt = ($("#expense_head_id option:selected").text() || "").trim().toLowerCase();
    if (!val) return false;
    return advanceExpenseHeadIds.includes(val)
        || (advanceExpenseHeadId && val === advanceExpenseHeadId)
        || (txt.includes("advance") && !txt.includes("overtime"));
}

function isSelectedHeadOvertime() {
    const val = String($("#expense_head_id").val() || "");
    const txt = ($("#expense_head_id option:selected").text() || "").trim().toLowerCase();
    if (!val) return false;
    return overtimeExpenseHeadIds.includes(val)
        || (overtimeExpenseHeadId && val === overtimeExpenseHeadId)
        || txt.includes("overtime");
}

let expOtPayoutChoice = "CASH_EXPENSE"; // "CASH_EXPENSE" | "MONTH_END_REQUEST"
let expOtCalcMode = "AUTO"; // "AUTO" | "MANUAL"

function expFmtDur(hrsFloat) {
    const mins = Math.round((Number(hrsFloat) || 0) * 60);
    if (mins <= 0) return "0m";
    const h = Math.floor(mins / 60);
    const m = mins % 60;
    if (h > 0 && m > 0) return `${h}h ${m}m`;
    if (h > 0) return `${h} hr${h === 1 ? "" : "s"}`;
    return `${m} mins`;
}

function getExpenseSelectedOtHours() {
    let h = parseInt($("#expOtHoursSel").val(), 10);
    let m = parseInt($("#expOtMinsSel").val(), 10);
    h = isNaN(h) ? 0 : Math.max(0, Math.min(24, h));
    m = isNaN(m) ? 0 : Math.max(0, Math.min(59, m));
    return Math.round((h + m / 60) * 10000) / 10000;
}

function setExpOtPayoutChoice(choice) {
    expOtPayoutChoice = choice;
    const isMonthEnd = choice === "MONTH_END_REQUEST";

    $(".exp-ot-payout-btn").each(function () {
        const active = $(this).data("payout") === choice;
        $(this)
            .toggleClass("btn-primary", active && !isMonthEnd)
            .toggleClass("btn-success", active && isMonthEnd)
            .toggleClass("btn-outline-secondary", !active);
    });

    $("#emp_exp_hint").hide();

    if (isMonthEnd) {
        // Hide cash fields so zero cash leaves the counter drawer
        $("#expAmountGroup, #expPaymentMethodGroup, #expRefNoGroup").hide();
        $("#amount, #payment_method, #approved_by").prop("required", false);
        $("#save_expense").text("Send Request to Admin");
    } else {
        $("#expAmountGroup, #expPaymentMethodGroup, #expRefNoGroup").show();
        $("#amount, #payment_method, #approved_by").prop("required", true);
        $("#expAmountManualHint").show();
        $("#save_expense").text("Save & Notify Admin");
    }

    updateExpenseOvertimeCalculation(!isMonthEnd);
}

function updateExpenseOvertimeCalculation(autoFillAmount = true) {
    if (!isSelectedHeadOvertime()) return;
    const empId = String($("#advance_employee_id").val() || "");
    const emp = branchEmployeesById[empId];

    const mult = emp ? Number(emp.overtime_multiplier || 1.5) : 1.5;
    const rate = emp ? Number(emp.hourly_ot_rate || 0) : 0;
    const hrs = getExpenseSelectedOtHours();
    const hasHrs = hrs > 0;
    const calcAmt = (emp && hasHrs && rate > 0) ? Math.round(rate * hrs) : 0;

    if (expOtPayoutChoice === "CASH_EXPENSE") {
        if (!emp) {
            $("#amount").attr("placeholder", "Select an employee above to auto-fill...");
            if (autoFillAmount) $("#amount").val("");
            $("#expAmountManualHint").html('<span class="text-primary fw-semibold">Select an employee above to auto-calculate at 1.5&times;.</span>').show();
        } else {
            $("#amount").attr("placeholder", "");
            if (autoFillAmount) {
                expOtCalcMode = "AUTO";
                $("#amount").val(calcAmt > 0 ? calcAmt : "");
            }
            $("#expAmountManualHint").html("Auto-filled at 1.5&times; &mdash; edit manually if needed.").show();
        }
    }

    // Subtle 1-line formula only — NEVER expose hourly Rupee rate to staff
    const multLabel = mult === 1.5 ? "1.5&times;" : `${mult}&times;`;
    if (expOtPayoutChoice === "MONTH_END_REQUEST") {
        $("#expOtFormulaBox").html(
            `<i class="bi bi-send-check text-success me-1"></i>No cash paid today &bull; Sent to Admin (Hourly Rate &times; ${multLabel} &times; OT Hours)`
        );
    } else {
        $("#expOtFormulaBox").html(
            `<i class="bi bi-info-circle text-primary me-1"></i>Calculated as Hourly Rate &times; ${multLabel} &times; OT Hours &bull; Sent to Admin for review`
        );
    }
}

function toggleEmployeeAdvanceField(preselectEmployeeId = "", prefillHours = "") {
    const isAdv = isSelectedHeadSalaryAdvance();
    const isOt = isSelectedHeadOvertime();
    const $grp = $("#employee_advance_group");
    const isEditing = Boolean($("#expense_id").val());

    if (isAdv || isOt) {
        $grp.slideDown(120);
        $("#advance_employee_id").prop("required", true);
        if (!branchAdvanceEmployees.length) {
            loadBranchEmployeesForAdvance(preselectEmployeeId || "");
        } else if (preselectEmployeeId) {
            $("#advance_employee_id").val(String(preselectEmployeeId));
        }

        if (isOt) {
            $grp.removeClass("border-warning bg-warning-subtle").addClass("bg-light");
            $("#emp_exp_hint").hide();
            $("#overtime_calc_panel").show();

            // When editing an existing cash expense, keep Pay Cash Today active
            $(".exp-ot-payout-btn[data-payout='MONTH_END_REQUEST']").prop("disabled", isEditing);

            if (prefillHours !== "" && prefillHours !== null && prefillHours !== undefined) {
                const totalMins = Math.round(parseFloat(prefillHours) * 60);
                const h = Math.floor(totalMins / 60);
                const m = totalMins % 60;
                $("#expOtHoursSel").val(String(Math.min(24, h)));
                $("#expOtMinsSel").val(String(m));
                setExpOtPayoutChoice("CASH_EXPENSE");
                updateExpenseOvertimeCalculation(false);
            } else {
                $("#expOtHoursSel").val("1");
                $("#expOtMinsSel").val("0");
                setExpOtPayoutChoice("CASH_EXPENSE");
            }
        } else {
            $grp.removeClass("bg-light").addClass("border-warning bg-warning-subtle");
            $("#emp_exp_hint").text("Deducted from this employee's monthly salary.").show();
            $("#overtime_calc_panel").hide();
            $("#expAmountGroup, #expPaymentMethodGroup, #expRefNoGroup").show();
            $("#amount, #payment_method").prop("required", true);
            $("#expAmountManualHint").hide();
            $("#save_expense").text("Save");
        }
    } else {
        $grp.slideUp(120);
        $("#advance_employee_id").prop("required", false).val("");
        $("#overtime_calc_panel").hide();
        $("#expAmountGroup, #expPaymentMethodGroup, #expRefNoGroup").show();
        $("#amount, #payment_method").prop("required", true);
        $("#expAmountManualHint").hide();
        $("#save_expense").text("Save");
    }
}

$(document).on("change", "#expense_head_id", function () {
    toggleEmployeeAdvanceField("", "");
});

$(document).on("change", "#advance_employee_id", function () {
    const empName = $(this).find("option:selected").data("name") || "";
    if (empName) {
        $("#paid_to").val(empName);
    }
    updateExpenseOvertimeCalculation(expOtPayoutChoice === "CASH_EXPENSE");
});

$(document).on("click", ".exp-ot-payout-btn", function () {
    if ($(this).prop("disabled")) return;
    setExpOtPayoutChoice($(this).data("payout"));
});

$(document).on("input change", "#expOtHoursSel, #expOtMinsSel", function () {
    updateExpenseOvertimeCalculation(expOtPayoutChoice === "CASH_EXPENSE");
});

$(document).on("input", "#amount", function () {
    if (isSelectedHeadOvertime() && expOtPayoutChoice === "CASH_EXPENSE") {
        const hrs = getExpenseSelectedOtHours();
        const emp = branchEmployeesById[String($("#advance_employee_id").val() || "")];
        if (emp && hrs > 0) {
            const autoAmt = Math.round(Number(emp.hourly_ot_rate || 0) * hrs);
            const curAmt = parseFloat($(this).val());
            expOtCalcMode = (!isNaN(curAmt) && Math.abs(curAmt - autoAmt) > 1) ? "MANUAL" : "AUTO";
            updateExpenseOvertimeCalculation(false);
        }
    }
});

// =============================================================
// PHOTO PREVIEW HELPERS (ADD/EDIT FORM + ATTACH LATER)
// =============================================================
function resetFormPhotoUI() {
    pendingFormPhotoFile = null;
    existingFormPhotoUrl = null;
    removeExistingFormPhoto = false;
    $("#expense_photo_file").val("");
    $("#expense_photo_camera_fallback").val("");
    $("#expense_photo_preview_img").attr("src", "");
    $("#expense_photo_preview_wrap").addClass("d-none");
}

function showFormPhotoPreview(srcUrl, statusText) {
    $("#expense_photo_preview_img").attr("src", srcUrl);
    $("#expense_photo_status_text").text(statusText);
    $("#expense_photo_preview_wrap").removeClass("d-none");
}

function setFormPhotoFile(file) {
    if (!file) return;
    pendingFormPhotoFile = file;
    removeExistingFormPhoto = false;
    const objUrl = URL.createObjectURL(file);
    const kb = Math.max(1, Math.round(file.size / 1024));
    showFormPhotoPreview(objUrl, `${file.name || "Captured photo"} (${kb} KB) — ready to upload`);
}

function setLaterPhotoFile(file) {
    if (!file) return;
    pendingLaterPhotoFile = file;
    const objUrl = URL.createObjectURL(file);
    const kb = Math.max(1, Math.round(file.size / 1024));
    $("#attachLaterPreviewImg").attr("src", objUrl);
    $("#attachLaterFileName").text(`${file.name || "Captured photo"} (${kb} KB)`);
    $("#attachLaterPreviewWrap").removeClass("d-none");
    $("#btnSaveAttachLater").prop("disabled", false);
}

// Form photo buttons
$(document).on("click", "#btnChooseExpensePhoto", function () {
    $("#expense_photo_file").val("").trigger("click");
});
$(document).on("change", "#expense_photo_file", function () {
    if (this.files && this.files[0]) setFormPhotoFile(this.files[0]);
});
$(document).on("change", "#expense_photo_camera_fallback", function () {
    if (this.files && this.files[0]) setFormPhotoFile(this.files[0]);
});
$(document).on("click", "#btnCaptureExpensePhoto", function () {
    openLiveCamera("form");
});
$(document).on("click", "#btnRemoveFormPhoto", function () {
    pendingFormPhotoFile = null;
    if (existingFormPhotoUrl) {
        removeExistingFormPhoto = true;
        existingFormPhotoUrl = null;
    }
    $("#expense_photo_file").val("");
    $("#expense_photo_camera_fallback").val("");
    $("#expense_photo_preview_img").attr("src", "");
    $("#expense_photo_preview_wrap").addClass("d-none");
});
$(document).on("click", "#btnViewFormPhotoFull, #expense_photo_preview_img", function () {
    const src = $("#expense_photo_preview_img").attr("src");
    if (src) openPhotoViewer(src, "Receipt Preview", null);
});

// Attach-Later modal buttons
$(document).on("click", ".attach-photo-later", function () {
    const expId = $(this).data("id");
    const label = $(this).data("label") || `Expense #${expId}`;
    pendingLaterPhotoFile = null;
    $("#attachLaterExpenseId").val(expId);
    $("#attachLaterTitle").text(label);
    $("#attachLaterFileInput").val("");
    $("#attachLaterCameraFallback").val("");
    $("#attachLaterPreviewWrap").addClass("d-none");
    $("#btnSaveAttachLater").prop("disabled", true);
    $("#attachPhotoLaterModal").modal("show");
});
$(document).on("click", "#btnAttachLaterChoose", function () {
    $("#attachLaterFileInput").val("").trigger("click");
});
$(document).on("change", "#attachLaterFileInput", function () {
    if (this.files && this.files[0]) setLaterPhotoFile(this.files[0]);
});
$(document).on("change", "#attachLaterCameraFallback", function () {
    if (this.files && this.files[0]) setLaterPhotoFile(this.files[0]);
});
$(document).on("click", "#btnAttachLaterCamera", function () {
    openLiveCamera("later");
});
$(document).on("click", "#btnSaveAttachLater", function () {
    const expId = $("#attachLaterExpenseId").val();
    if (!expId || !pendingLaterPhotoFile) return;

    const $btn = $(this);
    $btn.prop("disabled", true).html('<span class="spinner-border spinner-border-sm me-1"></span>Uploading...');

    uploadExpensePhotoFile(expId, pendingLaterPhotoFile)
        .then(res => {
            showToastMessage("success", res.data?.message || "Receipt photo attached!");
            $("#attachPhotoLaterModal").modal("hide");
            pendingLaterPhotoFile = null;
            getAllExpenses();
            if ($("#expenseHistoryModal").hasClass("show")) loadExpenseHistory();
        })
        .catch(err => {
            showToastMessage("error", err.response?.data?.error || "Failed to upload receipt photo.");
        })
        .finally(() => {
            $btn.prop("disabled", false).html('<i class="bi bi-cloud-arrow-up me-1"></i>Save Receipt Photo');
        });
});

function uploadExpensePhotoFile(expenseId, fileOrBlob) {
    const fd = new FormData();
    const fname = fileOrBlob.name || `receipt_${expenseId}.jpg`;
    fd.append("photo", fileOrBlob, fname);
    return axios.post(`${baseUrl}/transactions/expenses/${expenseId}/photo`, fd, {
        headers: { "Content-Type": "multipart/form-data" }
    });
}

// =============================================================
// LIVE CAMERA CAPTURE (Webcam + Mobile Rear Camera + Fallback)
// =============================================================
function stopLiveCameraStream() {
    if (cameraStream) {
        cameraStream.getTracks().forEach(t => t.stop());
        cameraStream = null;
    }
    const video = document.getElementById("expenseCameraVideo");
    if (video) video.srcObject = null;
}

async function startCameraStream() {
    stopLiveCameraStream();
    $("#expenseCameraError").addClass("d-none").text("");
    const video = document.getElementById("expenseCameraVideo");

    try {
        cameraStream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: { ideal: cameraFacingMode }, width: { ideal: 1280 }, height: { ideal: 960 } },
            audio: false
        });
        video.srcObject = cameraStream;
        await video.play();
    } catch (err) {
        // Fallback to any available camera
        try {
            cameraStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
            video.srcObject = cameraStream;
            await video.play();
        } catch (err2) {
            console.warn("Live camera unavailable, falling back to native file/camera input:", err2);
            $("#expenseCameraModal").modal("hide");
            if (cameraTarget === "later") {
                $("#attachLaterCameraFallback").val("").trigger("click");
            } else {
                $("#expense_photo_camera_fallback").val("").trigger("click");
            }
        }
    }
}

function openLiveCamera(target) {
    cameraTarget = target || "form";
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        if (cameraTarget === "later") {
            $("#attachLaterCameraFallback").val("").trigger("click");
        } else {
            $("#expense_photo_camera_fallback").val("").trigger("click");
        }
        return;
    }
    $("#expenseCameraModal").modal("show");
    startCameraStream();
}

$(document).on("click", "#btnSwitchExpenseCamera", function () {
    cameraFacingMode = cameraFacingMode === "environment" ? "user" : "environment";
    startCameraStream();
});

$(document).on("click", "#btnCloseCameraModal, #btnCancelCameraModal", function () {
    stopLiveCameraStream();
    $("#expenseCameraModal").modal("hide");
});

$("#expenseCameraModal").on("hidden.bs.modal", function () {
    stopLiveCameraStream();
});

$(document).on("click", "#btnSnapExpensePhoto", function () {
    const video = document.getElementById("expenseCameraVideo");
    const canvas = document.getElementById("expenseCameraCanvas");
    if (!video || !video.videoWidth) {
        showToastMessage("error", "Camera is still starting. Please wait a second.");
        return;
    }
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    canvas.toBlob(function (blob) {
        if (!blob) {
            showToastMessage("error", "Failed to capture image.");
            return;
        }
        const capturedFile = new File([blob], `receipt_${Date.now()}.jpg`, { type: "image/jpeg" });
        stopLiveCameraStream();
        $("#expenseCameraModal").modal("hide");
        if (cameraTarget === "later") {
            setLaterPhotoFile(capturedFile);
        } else {
            setFormPhotoFile(capturedFile);
        }
    }, "image/jpeg", 0.88);
});

// =============================================================
// PHOTO LIGHTBOX VIEWER
// =============================================================
function openPhotoViewer(url, title, expenseIdForActions) {
    viewerExpenseId = expenseIdForActions || null;
    $("#photoViewerTitle").text(title || "Expense Receipt");
    $("#photoViewerImg").attr("src", url);
    $("#photoViewerOpenOriginal").attr("href", url);
    if (viewerExpenseId) {
        $("#btnViewerReplacePhoto, #btnViewerRemovePhoto").removeClass("d-none");
    } else {
        $("#btnViewerReplacePhoto, #btnViewerRemovePhoto").addClass("d-none");
    }
    $("#expensePhotoViewerModal").modal("show");
}

$(document).on("click", ".view-expense-photo", function () {
    const url = $(this).data("url");
    const expId = $(this).data("id") || null;
    const label = $(this).data("label") || (expId ? `Expense #${expId} Receipt` : "Expense Receipt");
    if (url) openPhotoViewer(url, label, expId);
});

$(document).on("click", "#btnViewerReplacePhoto", function () {
    if (!viewerExpenseId) return;
    const id = viewerExpenseId;
    $("#expensePhotoViewerModal").modal("hide");
    pendingLaterPhotoFile = null;
    $("#attachLaterExpenseId").val(id);
    $("#attachLaterTitle").text(`Replace Photo — Expense #${id}`);
    $("#attachLaterFileInput").val("");
    $("#attachLaterCameraFallback").val("");
    $("#attachLaterPreviewWrap").addClass("d-none");
    $("#btnSaveAttachLater").prop("disabled", true);
    $("#attachPhotoLaterModal").modal("show");
});

$(document).on("click", "#btnViewerRemovePhoto", function () {
    if (!viewerExpenseId) return;
    const id = viewerExpenseId;
    Swal.fire({
        icon: "warning",
        title: "Remove receipt photo?",
        text: "This will detach the receipt photo from Expense #" + id + " (the action is logged in Expense History).",
        showCancelButton: true,
        confirmButtonColor: "#dc3545",
        confirmButtonText: "Yes, Remove Photo"
    }).then(r => {
        if (!r.isConfirmed) return;
        axios.delete(`${baseUrl}/transactions/expenses/${id}/photo`)
            .then(res => {
                showToastMessage("success", res.data?.message || "Receipt photo removed.");
                $("#expensePhotoViewerModal").modal("hide");
                getAllExpenses();
            })
            .catch(err => {
                showToastMessage("error", err.response?.data?.error || "Failed to remove photo.");
            });
    });
});

// =============================================================
// ADD / EDIT / DELETE / LOAD EXPENSES
// =============================================================
$(document).on("click", "#trigger_add_expense", function () {
    $("#expense_form")[0].reset();
    $("#expense_id").val("");
    $("#approved_by").val("");
    $("#advance_employee_id").val("");
    $("#employee_advance_group").hide();
    $("#advance_employee_id").prop("required", false);
    resetFormPhotoUI();
    $("#expenseModalLabel").text("Add Expense");
    $("#expenseModal").modal("show");
    $('#payment_method').val('Cash').trigger('change');
});

function formatDateTimeWithSeconds(dateStr) {
    if (!dateStr) return "-";
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return dateStr;
    const pad = (n) => String(n).padStart(2, '0');
    const yyyy = d.getFullYear();
    const mm = pad(d.getMonth() + 1);
    const dd = pad(d.getDate());
    let hours = d.getHours();
    const minutes = pad(d.getMinutes());
    const seconds = pad(d.getSeconds());
    const ampm = hours >= 12 ? 'PM' : 'AM';
    hours = hours % 12;
    hours = hours ? hours : 12;
    const strHours = pad(hours);
    return `${dd}-${mm}-${yyyy} ${strHours}:${minutes}:${seconds} ${ampm}`;
}

function loadExpenseHeads() {
    const $select = $("#expense_head_id");
    $select.html('<option value="">Loading...</option>');
    axios.get(`${baseUrl}/registrations/expense-head/list`)
        .then(function (response) {
            const data = response.data;
            if (!data || data.length === 0) {
                $select.html('<option value="">--No Record--</option>');
                return;
            }
            $select.html('<option value="">--Select Expense Head--</option>');
            const $filter = $("#filter_expense_head");
            $filter.html('<option value="">All</option>');
            const isStaffRole = (typeof userRole !== "undefined" && String(userRole).toLowerCase() === "staff");
            data.forEach(function (item) {
                const nmLower = String(item.name || "").toLowerCase();
                const isSystemManaged = nmLower.includes("refund") || nmLower.includes("referred share") || nmLower.includes("referral share") || nmLower.includes("commission");
                if (!(isStaffRole && isSystemManaged)) {
                    $select.append(`<option value="${item.id}">${escExpH(item.name)}</option>`);
                }
                $filter.append(`<option value="${item.id}">${escExpH(item.name)}</option>`);
            });
        })
        .catch(function (error) {
            console.error("Error loading expense heads:", error);
            $select.html('<option value="">Error loading data</option>');
        });
}

function getAllExpenses() {
    myshowLoader();

    const params = {
        from_date: $("#from_date").val(),
        to_date: $("#to_date").val(),
        expense_head_id: $("#filter_expense_head").val()
    };

    return axios.get(`${baseUrl}/transactions/expenses`, { params: params })
        .then(res => {
            let data = res.data;
            window.__lastExpenseData = data;
            let dtable = $("#expense_table").DataTable({
                pageLength: 14,
                lengthChange: false,
                destroy: true,
                responsive: true,
                order: groupExpensesByHead ? [[1, "asc"], [9, "desc"]] : [[9, "desc"]],
                drawCallback: function () {
                    const api = this.api();
                    const $tbody = $(api.table().body());
                    $tbody.find("tr.exp-head-bundle-start").removeClass("exp-head-bundle-start");
                    if (!groupExpensesByHead) return;

                    const pageNodes = api.rows({ page: "current" }).nodes();
                    const pageData = api.rows({ page: "current" }).data();
                    let lastHead = null;

                    for (let idx = 0; idx < pageData.length; idx++) {
                        const headName = String(pageData[idx][1] || "-");
                        if (idx > 0 && headName !== lastHead) {
                            $(pageNodes[idx]).addClass("exp-head-bundle-start");
                        }
                        lastHead = headName;
                    }
                }
            });
            dtable.clear().draw();

            $.each(data, function (i, exp) {
                const expLabel = `Expense #${exp.id} — ${exp.expense_head || "Expense"} (Rs. ${exp.amount})`;
                let receiptCell = "";
                if (exp.receipt_photo_url) {
                    receiptCell = `
                        <button type="button" class="btn btn-sm btn-outline-success py-0 px-2 view-expense-photo"
                                data-url="${escExpH(exp.receipt_photo_url)}" data-id="${exp.id}" data-label="${escExpH(expLabel)}"
                                title="View Receipt Photo">
                            <i class="bi bi-image-fill me-1"></i>View
                        </button>`;
                } else {
                    receiptCell = `
                        <button type="button" class="btn btn-sm btn-outline-secondary py-0 px-2 attach-photo-later"
                                data-id="${exp.id}" data-label="${escExpH(expLabel)}"
                                title="Attach or Capture Receipt Photo">
                            <i class="bi bi-camera me-1"></i>Attach
                        </button>`;
                }

                let editBtn = `
                    <button class="border-0 btn btn-sm edit-expense" data-id="${exp.id}" title="Edit">
                        <i class="bi bi-pencil-fill text-success"></i>
                    </button>
                `;
                let deleteBtn = `
                    <button class="border-0 btn btn-sm delete-expense" data-id="${exp.id}" title="Delete">
                        <i class="bi bi-trash-fill text-danger"></i>
                    </button>
                `;

                const tsMs = exp.created_at ? new Date(exp.created_at).getTime() : 0;
                const sortKey = String(isNaN(tsMs) ? 0 : tsMs).padStart(15, "0");
                const createdCell = `
                    <span class="d-none">${sortKey}</span>
                    <div class="fw-semibold" style="font-size:0.82rem; line-height:1.25;">
                        <i class="bi bi-person-fill text-primary me-1"></i>${escExpH(exp.created_by || "-")}
                    </div>
                    <div class="text-muted" style="font-size:0.76rem;">
                        ${escExpH(formatDateTimeWithSeconds(exp.created_at) || "-")}
                    </div>
                `;

                dtable.row.add([
                    exp.id,
                    escExpH(exp.expense_head || "-"),
                    exp.amount || "-",
                    escExpH(exp.paid_to || "-"),
                    escExpH(exp.description || "-"),
                    escExpH(exp.payment_method || "-"),
                    escExpH(exp.branch || "-"),
                    escExpH(exp.approved_by || exp.created_by || "-"),
                    receiptCell,
                    createdCell,
                    `${editBtn} ${deleteBtn}`
                ]).draw(false);
            });

            myhideLoader();
        })
        .catch(err => {
            console.error("Error fetching expenses:", err);
            showToastMessage("error", err.response?.data?.error || "Failed to load expenses!");
            myhideLoader();
        });
}

// Handle Delete (Soft Delete with optional reason recorded in Admin History)
$(document).on("click", ".delete-expense", function () {
    let expId = $(this).data("id");

    Swal.fire({
        title: "Delete Expense #" + expId + "?",
        html: `
            <div class="text-start small">
                <p class="mb-2 text-muted">This expense will be soft-deleted and hidden from the active list. This deletion is recorded in Admin Expense History.</p>
                <label class="form-label fw-semibold mb-1" for="swalDeleteExpReason">Reason for deletion (Optional)</label>
                <input type="text" id="swalDeleteExpReason" class="form-control form-control-sm" placeholder="e.g. Duplicate entry, wrong amount">
            </div>
        `,
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#dc3545",
        cancelButtonColor: "#212529",
        confirmButtonText: "Yes, delete it!",
        preConfirm: () => {
            return { reason: (document.getElementById("swalDeleteExpReason")?.value || "").trim() };
        }
    }).then(result => {
        if (result.isConfirmed) {
            axios.patch(`${baseUrl}/transactions/expenses/${expId}/deleted`, {
                is_deleted: true,
                reason: result.value?.reason || ""
            })
            .then(res => {
                showToastMessage("success", res.data.message || "Expense deleted successfully!");
                getAllExpenses();
            })
            .catch(err => {
                console.error(err);
                showToastMessage("error", err.response?.data?.error || "Failed to delete expense!");
            });
        }
    });
});

// Save (Create or Update) Expense + Optional Photo Upload/Removal
$(document).on("submit", "#expense_form", async function (e) {
    e.preventDefault();
    myshowLoader();

    let expId = $("#expense_id").val();
    let expense_head_id = $("#expense_head_id").val().trim();
    let amount = $("#amount").val().trim();
    let description = $("#description").val().trim();
    let ref_no = $("#ref_no").val().trim();
    let payment_method = $("#payment_method").val();
    let paid_to = $("#paid_to").val().trim();
    let approved_by = $("#approved_by").val().trim();
    let employee_id = $("#advance_employee_id").val() || null;

    if (!expense_head_id) { myhideLoader(); showToastMessage("error", "Expense Head is required!"); return; }
    if (isSelectedHeadSalaryAdvance() && !employee_id) {
        myhideLoader();
        showToastMessage("error", "Please select an employee for Employee Salary Advance!");
        return;
    }
    if (isSelectedHeadOvertime() && !employee_id) {
        myhideLoader();
        showToastMessage("error", "Please select an employee for Employee Overtime!");
        return;
    }

    // Option 2: Month-End Overtime Request (sends directly to Admin Approvals — NO cash expense!)
    if (isSelectedHeadOvertime() && !expId && expOtPayoutChoice === "MONTH_END_REQUEST") {
        let otHrs = getExpenseSelectedOtHours();
        if (!otHrs || otHrs <= 0) {
            myhideLoader();
            showToastMessage("error", "Please select overtime duration (hours / minutes).");
            return;
        }
        try {
            const reqRes = await axios.post(`${baseUrl}/transactions/api/overtime-request`, {
                employee_id: parseInt(employee_id),
                hours: otHrs,
                reason: description || ""
            });
            resetFormPhotoUI();
            $("#expenseModal").modal("hide");
            if (typeof Swal !== "undefined") {
                Swal.fire({
                    icon: "success",
                    title: "Request Sent to Admin",
                    text: reqRes.data?.message || "Month-end overtime request has been sent to Admin for review & approval.",
                    confirmButtonColor: "#0f172a"
                });
            } else {
                showToastMessage("success", reqRes.data?.message || "Month-end overtime request sent to Admin!");
            }
        } catch (err) {
            showToastMessage("error", err.response?.data?.error || "Failed to send overtime request.");
        } finally {
            myhideLoader();
        }
        return;
    }

    if (!amount || isNaN(amount) || parseInt(amount) <= 0) { myhideLoader(); showToastMessage("error", "Valid Amount is required!"); return; }
    if (!payment_method) { myhideLoader(); showToastMessage("error", "Payment Method is required!"); return; }
    if (!approved_by) { myhideLoader(); showToastMessage("error", "Approved By is required!"); $("#approved_by").focus(); return; }

    let isEmpLinked = isSelectedHeadSalaryAdvance() || isSelectedHeadOvertime();
    let otHoursVal = isSelectedHeadOvertime() ? getExpenseSelectedOtHours() : null;
    let otCalcMode = isSelectedHeadOvertime() ? expOtCalcMode : null;

    let payload = {
        expense_head_id: parseInt(expense_head_id),
        employee_id: isEmpLinked ? parseInt(employee_id) : null,
        overtime_hours: otHoursVal,
        overtime_calc_mode: otCalcMode,
        amount: parseInt(amount),
        description: description || "",
        ref_no: ref_no || "",
        payment_method: payment_method,
        paid_to: paid_to || "",
        approved_by: approved_by || ""
    };

    try {
        let res;
        let savedId = expId ? parseInt(expId) : null;
        if (expId) {
            res = await axios.put(`${baseUrl}/transactions/expenses/${expId}`, payload);
        } else {
            res = await axios.post(`${baseUrl}/transactions/expenses`, payload);
            savedId = res.data?.id;
        }

        // Upload new/captured photo if attached
        if (savedId && pendingFormPhotoFile) {
            try {
                await uploadExpensePhotoFile(savedId, pendingFormPhotoFile);
            } catch (photoErr) {
                console.error("Photo upload error:", photoErr);
                showToastMessage("warning", "Expense saved, but receipt photo upload failed: " + (photoErr.response?.data?.error || "Try attaching later."));
            }
        } else if (savedId && expId && removeExistingFormPhoto) {
            try {
                await axios.delete(`${baseUrl}/transactions/expenses/${savedId}/photo`);
            } catch (remErr) {
                console.warn("Failed to remove old photo:", remErr);
            }
        }

        resetFormPhotoUI();
        $("#expenseModal").modal("hide");
        getAllExpenses();

        if (res.data?.review_sent_to_admin && typeof Swal !== "undefined") {
            Swal.fire({
                icon: "info",
                title: "Expense Saved — Reviewal Sent to Admin",
                text: res.data?.message || "Cash overtime expense has been recorded and sent to Admin for review.",
                confirmButtonColor: "#0f172a"
            });
        } else {
            showToastMessage("success", res.data?.message || "Saved successfully!");
        }
    } catch (err) {
        console.error(err);
        showToastMessage("error", err.response?.data?.error || "Something went wrong!");
    } finally {
        myhideLoader();
    }
});

// Load Expense into form for editing
$(document).on("click", ".edit-expense", function () {
    let expId = $(this).data("id");
    myshowLoader();
    resetFormPhotoUI();

    axios.get(`${baseUrl}/transactions/expenses/${expId}`)
        .then(res => {
            const exp = res.data;
            $("#expenseModalLabel").text("Edit Expense #" + exp.id);
            $("#expense_id").val(exp.id);
            $("#expense_head_id").val(exp.expense_head_id);
            toggleEmployeeAdvanceField(exp.employee_id || "", exp.overtime_hours != null ? exp.overtime_hours : "");
            $("#amount").val(exp.amount);
            $("#payment_method").val(exp.payment_method);
            $("#ref_no").val(exp.ref_no === "-" ? "" : exp.ref_no);
            $("#paid_to").val(exp.paid_to === "-" ? "" : exp.paid_to);
            $("#approved_by").val(exp.approved_by || "");
            $("#description").val(exp.description === "-" ? "" : exp.description);

            if (exp.receipt_photo_url) {
                existingFormPhotoUrl = exp.receipt_photo_url;
                showFormPhotoPreview(exp.receipt_photo_url, "Current attached receipt photo");
            }
            $("#expenseModal").modal("show");
        })
        .catch(err => {
            console.error(err);
            showToastMessage("error", err.response?.data?.error || "Failed to load expense data!");
        })
        .finally(() => {
            myhideLoader();
        });
});

// =============================================================
// ADMIN ONLY: EXPENSE AUDIT HISTORY LOG MODAL
// =============================================================
function histActionBadge(action) {
    if (action === "CREATED") return '<span class="badge bg-success"><i class="bi bi-plus-circle me-1"></i>Created</span>';
    if (action === "UPDATED") return '<span class="badge bg-primary"><i class="bi bi-pencil me-1"></i>Edited</span>';
    if (action === "DELETED") return '<span class="badge bg-danger"><i class="bi bi-trash3 me-1"></i>Deleted</span>';
    if (action === "RESTORED") return '<span class="badge bg-info text-dark"><i class="bi bi-arrow-counterclockwise me-1"></i>Restored</span>';
    if (action === "PHOTO_ATTACHED") return '<span class="badge" style="background:#7c3aed;"><i class="bi bi-camera-fill me-1"></i>Photo Attached</span>';
    if (action === "PHOTO_REMOVED") return '<span class="badge bg-secondary"><i class="bi bi-image-alt me-1"></i>Photo Removed</span>';
    return `<span class="badge bg-secondary">${escExpH(action)}</span>`;
}

function loadExpenseHistory() {
    const params = {
        action: currentHistAction,
        branch_id: $("#histFilterBranch").val() || "",
        from_date: $("#histFromDate").val() || "",
        to_date: $("#histToDate").val() || "",
        search: ($("#histSearch").val() || "").trim()
    };

    $("#expenseHistoryBody").html('<tr><td colspan="6" class="text-center py-4 text-muted"><span class="spinner-border spinner-border-sm me-2"></span>Loading expense history...</td></tr>');

    axios.get(`${baseUrl}/transactions/api/expense-history`, { params })
        .then(res => {
            const d = res.data || {};
            const c = d.counts || {};
            $("#histCntAll").text(c.all || 0);
            $("#histCntCreated").text(c.created || 0);
            $("#histCntUpdated").text(c.updated || 0);
            $("#histCntDeleted").text(c.deleted || 0);
            $("#histCntRestored").text(c.restored || 0);
            $("#histCntPhoto").text(c.photo || 0);

            const items = d.items || [];
            if (!items.length) {
                $("#expenseHistoryBody").html('<tr><td colspan="6" class="text-center py-4 text-muted fst-italic">No expense history records found for this filter.</td></tr>');
                return;
            }

            $("#expenseHistoryBody").html(items.map(it => {
                const rowClass = it.action === "DELETED" ? "table-danger" : "";
                const statusPill = it.current_is_deleted
                    ? '<span class="badge bg-danger-subtle text-danger border border-danger-subtle ms-1" style="font-size:0.68rem;">Deleted</span>'
                    : '<span class="badge bg-success-subtle text-success border border-success-subtle ms-1" style="font-size:0.68rem;">Active</span>';

                const photoBtn = it.photo_url
                    ? `<button type="button" class="btn btn-sm btn-outline-success py-0 px-2 mt-1 view-expense-photo"
                               data-url="${escExpH(it.photo_url)}" data-label="Expense #${it.expense_id} Receipt">
                           <i class="bi bi-image-fill me-1"></i>View Receipt
                       </button>`
                    : "";

                const restoreBtn = (it.action === "DELETED" && it.current_is_deleted)
                    ? `<button type="button" class="btn btn-sm btn-outline-primary py-0 px-2 mt-1 ms-1 btn-restore-expense"
                               data-id="${it.expense_id}">
                           <i class="bi bi-arrow-counterclockwise me-1"></i>Restore
                       </button>`
                    : "";

                return `
                <tr class="${rowClass}">
                    <td class="text-nowrap font-monospace" style="font-size:0.78rem;">${escExpH(it.created_at)}</td>
                    <td>${histActionBadge(it.action)}</td>
                    <td>
                        <div class="fw-bold">#${it.expense_id} ${statusPill}</div>
                        <div class="text-muted" style="font-size:0.75rem;">${escExpH(it.branch_name)}</div>
                    </td>
                    <td>
                        <div class="fw-semibold">${escExpH(it.expense_head)}</div>
                        <div class="fw-bold text-danger">Rs. ${Number(it.amount || 0).toLocaleString()} <span class="text-muted fw-normal">(${escExpH(it.payment_method)})</span></div>
                        ${it.paid_to && it.paid_to !== "-" ? `<div class="text-muted" style="font-size:0.73rem;">To: ${escExpH(it.paid_to)}</div>` : ""}
                    </td>
                    <td>
                        <div class="fw-semibold">${escExpH(it.actor_name)}</div>
                        ${it.actor_role ? `<span class="badge bg-secondary-subtle text-secondary-emphasis text-capitalize" style="font-size:0.68rem;">${escExpH(it.actor_role)}</span>` : ""}
                    </td>
                    <td>
                        <div>${escExpH(it.details || "-")}</div>
                        ${it.description ? `<div class="text-muted fst-italic" style="font-size:0.74rem;">Note: ${escExpH(it.description)}</div>` : ""}
                        <div>${photoBtn}${restoreBtn}</div>
                    </td>
                </tr>`;
            }).join(""));
        })
        .catch(err => {
            console.error("Failed to load expense history:", err);
            $("#expenseHistoryBody").html(`<tr><td colspan="6" class="text-center py-4 text-danger">${escExpH(err.response?.data?.error || "Failed to load expense history.")}</td></tr>`);
        });
}

$(document).on("click", "#btnOpenExpenseHistory", function () {
    $("#expenseHistoryModal").modal("show");
    loadExpenseHistory();
});

$(document).on("click", ".hist-action-chip", function () {
    $(".hist-action-chip").removeClass("active");
    $(this).addClass("active");
    currentHistAction = $(this).data("act") || "all";
    loadExpenseHistory();
});

$(document).on("change", "#histFilterBranch, #histFromDate, #histToDate", loadExpenseHistory);
$(document).on("click", "#btnRefreshExpenseHistory", loadExpenseHistory);
let histSearchTimer = null;
$(document).on("input", "#histSearch", function () {
    clearTimeout(histSearchTimer);
    histSearchTimer = setTimeout(loadExpenseHistory, 280);
});

$(document).on("click", ".btn-restore-expense", function () {
    const expId = $(this).data("id");
    Swal.fire({
        icon: "question",
        title: "Restore Expense #" + expId + "?",
        text: "This will restore the deleted expense and re-add its cash impact to the branch ledger.",
        showCancelButton: true,
        confirmButtonColor: "#0d6efd",
        confirmButtonText: "Yes, Restore"
    }).then(r => {
        if (!r.isConfirmed) return;
        axios.patch(`${baseUrl}/transactions/expenses/${expId}/deleted`, { is_deleted: false })
            .then(res => {
                showToastMessage("success", res.data?.message || "Expense restored!");
                loadExpenseHistory();
                getAllExpenses();
            })
            .catch(err => {
                showToastMessage("error", err.response?.data?.error || "Failed to restore expense.");
            });
    });
});

// =============================================================
// DATE FILTERS & INITIAL LOAD (8:00 AM -> 4:00 AM Lab Day Aware)
// =============================================================
function getTodayDate() {
    if (typeof getGlobalLabDate === "function") return getGlobalLabDate(0);
    const today = new Date();
    if (today.getHours() < 8) today.setDate(today.getDate() - 1);
    const yyyy = today.getFullYear();
    const mm = String(today.getMonth() + 1).padStart(2, '0');
    const dd = String(today.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
}

$(document).on("click", ".date-quick-btn", function() {
    $(".date-quick-btn").removeClass("active btn-outline-primary").addClass("btn-outline-secondary");
    $(this).removeClass("btn-outline-secondary").addClass("active btn-outline-primary");

    const range = $(this).data("range");
    const today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
    let fromDate = new Date(today);
    let toDate = new Date(today);

    if (range === "yesterday") {
        fromDate.setDate(today.getDate() - 1);
        toDate.setDate(today.getDate() - 1);
    } else if (range === "7days") {
        fromDate.setDate(today.getDate() - 6);
    } else if (range === "month") {
        fromDate = new Date(today.getFullYear(), today.getMonth(), 1);
    }

    const formatDateVal = (d) => {
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, '0');
        const day = String(d.getDate()).padStart(2, '0');
        return `${y}-${m}-${day}`;
    };

    $("#from_date").val(formatDateVal(fromDate));
    $("#to_date").val(formatDateVal(toDate));
    getAllExpenses();
});

$(document).ready(function () {
    const today = getTodayDate();
    $("#from_date").val(today);
    $("#to_date").val(today);

    loadExpenseHeads();
    loadBranchEmployeesForAdvance();
    getAllExpenses();

    // Title-Case auto-capitalization (first letter + after every space) & disable browser suggestions on all typable fields
    function applyExpTitleCase(el) {
        const val = el.value;
        if (!val) return;
        const formatted = val.replace(/(^|\s)([a-z])/g, function (_, sep, ch) {
            return sep + ch.toUpperCase();
        });
        if (formatted !== val) {
            const start = el.selectionStart;
            const end = el.selectionEnd;
            el.value = formatted;
            try { el.setSelectionRange(start, end); } catch (_) {}
        }
    }

    $(document).on("input", ".exp-titlecase-input, .dataTables_filter input[type='search']", function () {
        applyExpTitleCase(this);
    });

    $(document).on("focus", ".exp-titlecase-input, .dataTables_filter input[type='search'], #amount", function () {
        $(this).attr({
            autocomplete: "off",
            autocorrect: "off",
            spellcheck: "false"
        });
    });
});

function getOrderedExpensesForExport(rawRows) {
    const list = (rawRows || []).slice();
    if (!groupExpensesByHead) return list;
    return list.sort((a, b) => {
        const ha = String(a.expense_head || "-").toLowerCase();
        const hb = String(b.expense_head || "-").toLowerCase();
        if (ha < hb) return -1;
        if (ha > hb) return 1;
        const ta = a.created_at ? new Date(a.created_at).getTime() : 0;
        const tb = b.created_at ? new Date(b.created_at).getTime() : 0;
        return tb - ta;
    });
}

// =============== PDF (Print View) ===============
$(document).on("click", "#btnPrintPdf", function () {
    if (!window.__lastExpenseData || window.__lastExpenseData.length === 0) {
        showToastMessage("error", "No data loaded yet.");
        return;
    }
    const rows = getOrderedExpensesForExport(window.__lastExpenseData);
    const from = $("#from_date").val() || "All", to = $("#to_date").val() || "All";
    const branchSet = [...new Set(rows.map(r => r.branch).filter(Boolean))];
    const branch = branchSet.length === 1 ? branchSet[0] : "All Branches";
    const printedAt = formatDateTimeWithSeconds(new Date().toISOString());

    let total = 0;
    let cashTotal = 0;
    let onlineOtherTotal = 0;
    const headSubtotals = {};

    rows.forEach(r => {
        const amt = parseFloat(r.amount) || 0;
        const pm = String(r.payment_method || "Cash").toLowerCase();
        total += amt;
        if (pm.includes("cash")) cashTotal += amt;
        else onlineOtherTotal += amt;

        const h = r.expense_head || "-";
        if (!headSubtotals[h]) headSubtotals[h] = { name: h, count: 0, total: 0 };
        headSubtotals[h].count += 1;
        headSubtotals[h].total += amt;
    });

    const summaryPillsHtml = Object.values(headSubtotals)
        .sort((a, b) => b.total - a.total)
        .map(st => `
            <div class="head-pill">
                <span class="hp-name">${escExpH(st.name)}</span>
                <span class="hp-cnt">${st.count}</span>
                <span class="hp-amt">Rs. ${st.total.toLocaleString()}</span>
            </div>
        `).join("");

    let lastHead = null;
    let bodyRows = rows.map((r, i) => {
        const h = r.expense_head || "-";
        const isBundleStart = (groupExpensesByHead && i > 0 && h !== lastHead);
        lastHead = h;
        const pm = r.payment_method || "Cash";
        const isCash = pm.toLowerCase().includes("cash");
        const pmBadge = `<span class="pm-pill ${isCash ? 'pm-cash' : 'pm-online'}">${escExpH(pm)}</span>`;
        return `
        <tr class="${isBundleStart ? 'bundle-start' : ''}">
            <td class="c-idx">${i + 1}</td>
            <td class="c-head">${escExpH(h)}</td>
            <td class="c-amt">${Number(r.amount || 0).toLocaleString(undefined, { minimumFractionDigits: 2 })}</td>
            <td>${escExpH(r.paid_to || "-")}</td>
            <td class="c-desc">${escExpH(r.description || "-")}</td>
            <td class="c-ctr">${pmBadge}</td>
            <td>${escExpH(r.branch || "-")}</td>
            <td>${escExpH(r.approved_by || r.created_by || "-")}</td>
            <td class="c-created">
                <div class="cr-name">${escExpH(r.created_by || "-")}</div>
                <div class="cr-time">${formatDateTimeWithSeconds(r.created_at) || "-"}</div>
            </td>
        </tr>`;
    }).join("");

    const win = window.open("", "_blank");
    win.document.write(`<html><head><title>Expense Report — ${escExpH(branch)}</title>
    <style>
        @page { size: landscape; margin: 10mm; }
        * { box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', Arial, sans-serif;
            color: #0f172a;
            margin: 0;
            padding: 10px 14px;
            font-size: 11px;
            background: #ffffff;
        }
        .masthead {
            background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
            color: #ffffff;
            border-radius: 10px;
            padding: 14px 18px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 12px;
        }
        .mh-brand { font-size: 10px; letter-spacing: 1.4px; text-transform: uppercase; opacity: 0.8; font-weight: 700; }
        .mh-title { font-size: 18px; font-weight: 800; margin: 2px 0; }
        .mh-sub { font-size: 11px; opacity: 0.9; }
        .mh-right { text-align: right; font-size: 10.5px; line-height: 1.5; }
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 10px;
            margin-bottom: 12px;
        }
        .kpi-card {
            border: 1px solid #e2e8f0;
            border-radius: 8px;
            padding: 9px 12px;
            background: #f8fafc;
        }
        .kpi-card.is-grand {
            background: #eff6ff;
            border-color: #bfdbfe;
        }
        .kpi-lbl { font-size: 9.5px; text-transform: uppercase; letter-spacing: 0.6px; color: #64748b; font-weight: 700; }
        .kpi-val { font-size: 15px; font-weight: 800; color: #0f172a; margin-top: 3px; font-variant-numeric: tabular-nums; }
        .kpi-card.is-grand .kpi-val { color: #1d4ed8; }
        .head-strip {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
            margin-bottom: 12px;
            align-items: center;
        }
        .head-strip-lbl { font-size: 10px; font-weight: 700; color: #475569; text-transform: uppercase; margin-right: 4px; }
        .head-pill {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #f1f5f9;
            border: 1px solid #cbd5e1;
            border-radius: 999px;
            padding: 3px 9px;
            font-size: 10px;
        }
        .hp-name { font-weight: 700; color: #1e293b; }
        .hp-cnt { background: #e2e8f0; color: #334155; border-radius: 999px; padding: 0 5px; font-weight: 700; font-size: 9px; }
        .hp-amt { font-weight: 700; color: #0f172a; font-variant-numeric: tabular-nums; }
        table { width: 100%; border-collapse: collapse; border: 1px solid #cbd5e1; }
        thead th {
            background: #f1f5f9;
            color: #334155;
            font-size: 10px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.4px;
            padding: 7px 7px;
            border-bottom: 2px solid #cbd5e1;
            border-right: 1px solid #e2e8f0;
            text-align: left;
        }
        thead th.c-amt, thead th.c-ctr, thead th.c-idx { text-align: center; }
        tbody td {
            padding: 6px 7px;
            border-bottom: 1px solid #e2e8f0;
            border-right: 1px solid #f1f5f9;
            vertical-align: middle;
        }
        tbody tr:nth-child(even) { background: #fafcff; }
        tbody tr.bundle-start td { border-top: 2px solid #94a3b8; }
        .c-idx { text-align: center; color: #64748b; font-weight: 600; width: 32px; }
        .c-head { font-weight: 700; color: #0f172a; }
        .c-amt { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; white-space: nowrap; }
        .c-desc { max-width: 220px; color: #334155; }
        .c-ctr { text-align: center; }
        .cr-name { font-weight: 600; color: #0f172a; font-size: 10.5px; }
        .cr-time { color: #64748b; font-size: 9.5px; white-space: nowrap; }
        .pm-pill {
            display: inline-block;
            padding: 2px 7px;
            border-radius: 999px;
            font-size: 9.5px;
            font-weight: 700;
        }
        .pm-cash { background: #dcfce7; color: #15803d; }
        .pm-online { background: #dbeafe; color: #1d4ed8; }
        .grand-row td {
            background: #0f172a !important;
            color: #ffffff;
            font-weight: 800;
            font-size: 12px;
            padding: 8px 10px;
            border-top: 2px solid #0f172a;
        }
        .footer-note {
            margin-top: 10px;
            display: flex;
            justify-content: space-between;
            font-size: 9.5px;
            color: #64748b;
        }
        @media print {
            body { -webkit-print-color-adjust: exact; print-color-adjust: exact; padding: 0; }
        }
    </style></head><body>
    <div class="masthead">
        <div>
            <div class="mh-brand">TMC Diagnostic Center</div>
            <div class="mh-title">Expense Report &mdash; ${escExpH(branch)}</div>
            <div class="mh-sub">Period: <strong>${escExpH(from)}</strong> to <strong>${escExpH(to)}</strong> &bull; Order: ${groupExpensesByHead ? 'Bundled by Expense Head' : 'Chronological'}</div>
        </div>
        <div class="mh-right">
            <div><strong>Printed At:</strong> ${escExpH(printedAt)}</div>
            <div><strong>Total Records:</strong> ${rows.length}</div>
        </div>
    </div>

    <div class="kpi-grid">
        <div class="kpi-card">
            <div class="kpi-lbl">Total Entries</div>
            <div class="kpi-val">${rows.length}</div>
        </div>
        <div class="kpi-card">
            <div class="kpi-lbl">Cash Paid</div>
            <div class="kpi-val">Rs. ${cashTotal.toLocaleString(undefined, { minimumFractionDigits: 2 })}</div>
        </div>
        <div class="kpi-card">
            <div class="kpi-lbl">Online / Other</div>
            <div class="kpi-val">Rs. ${onlineOtherTotal.toLocaleString(undefined, { minimumFractionDigits: 2 })}</div>
        </div>
        <div class="kpi-card is-grand">
            <div class="kpi-lbl">Grand Total</div>
            <div class="kpi-val">Rs. ${total.toLocaleString(undefined, { minimumFractionDigits: 2 })}</div>
        </div>
    </div>

    <div class="head-strip">
        <span class="head-strip-lbl">By Head:</span>
        ${summaryPillsHtml}
    </div>

    <table>
        <thead>
            <tr>
                <th class="c-idx">#</th>
                <th>Expense Head</th>
                <th class="c-amt">Amount (Rs.)</th>
                <th>Paid To</th>
                <th>Description</th>
                <th class="c-ctr">Method</th>
                <th>Branch</th>
                <th>Approved By</th>
                <th>Created By / At</th>
            </tr>
        </thead>
        <tbody>
            ${bodyRows}
            <tr class="grand-row">
                <td colspan="2" style="text-align:right;">Grand Total</td>
                <td style="text-align:right; font-variant-numeric: tabular-nums;">Rs. ${total.toLocaleString(undefined, { minimumFractionDigits: 2 })}</td>
                <td colspan="6"></td>
            </tr>
        </tbody>
    </table>

    <div class="footer-note">
        <span>Generated from TMC POS Expenses Ledger</span>
        <span>${groupExpensesByHead ? 'Bundled by Expense Head' : 'Sorted Chronologically'}</span>
    </div>
    <script>window.onload = () => window.print();<` + `/script>
    </body></html>`);
    win.document.close();
});

// =============== EXCEL (SheetJS) ===============
$(document).on("click", "#btnExportExcel", function () {
    if (!window.__lastExpenseData || window.__lastExpenseData.length === 0) {
        showToastMessage("error", "No data loaded yet.");
        return;
    }
    const rows = getOrderedExpensesForExport(window.__lastExpenseData);
    const from = $("#from_date").val() || "All", to = $("#to_date").val() || "All";
    const branch = rows[0]?.branch || "All Branches";
    const total = rows.reduce((s, r) => s + (parseFloat(r.amount) || 0), 0);
    const aoa = [];

    aoa.push(["EXPENSE REPORT — " + branch]);
    aoa.push(["From: " + from + "  |  To: " + to]);
    aoa.push([]);
    aoa.push(["S.No", "Expense Head", "Amount", "Paid To", "Description", "Payment Method", "Branch", "Approved By", "Created By", "Receipt URL", "Created At"]);

    rows.forEach((r, i) => {
        aoa.push([
            i + 1,
            r.expense_head || "-",
            parseFloat(r.amount) || 0,
            r.paid_to || "-",
            r.description || "-",
            r.payment_method || "-",
            r.branch || "-",
            r.approved_by || r.created_by || "-",
            r.created_by || "-",
            r.receipt_photo_url || "-",
            formatDateTimeWithSeconds(r.created_at) || "-"
        ]);
    });

    aoa.push([]);
    aoa.push(["", "Grand Total", total, "", "", "", "", "", "", "", ""]);

    const ws = XLSX.utils.aoa_to_sheet(aoa);
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "Expenses");
    XLSX.writeFile(wb, `Expense_Report_${from}_to_${to}.xlsx`);
});
