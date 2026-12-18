// -------------------------------
// Global State
// -------------------------------
const bookingState = {
    tests: [],   // {id, name, rate, qty, days, sample, films, discount}
    discount: { type: "Amount", value: 0 },
    totals: { tests: 0, amount: 0, totalDiscount: 0, net: 0, reportingDate: "", films: 0 }
};

// -------------------------------
// Initial Load
// -------------------------------
$(document).ready(function () {
    loadDropdowns();

    $("#age").on("input", function () {
        if (parseFloat($(this).val()) < 0) $(this).val(0);
    });

    // Bind add test button
    $("#add_test_btn").on("click", function () {
        let testId = $("#select_test").val();
        addTestToState(testId);
    });

    // Bind discount changes
    $("#discount_type").on("change", function () {
        const newType = $(this).val();
        const oldType = bookingState.discount.type;
        let val = parseFloat($("#discount_value").val()) || 0;
        const gross = bookingState.totals.amount || 0;

        if (oldType !== newType && gross > 0) {
            if (oldType === "Amount" && newType === "Percentage") {
                val = Math.min(100, Math.max(0, (bookingState.totals.totalDiscount / gross) * 100));
            } else if (oldType === "Percentage" && newType === "Amount") {
                val = bookingState.totals.totalDiscount || 0;
            }
        }
        bookingState.discount.type = newType;
        bookingState.discount.value = val;
        $("#discount_value").val(val > 0 ? val.toFixed(2) : "");
        if (newType === "Percentage") {
            applyPercentageToTests(val);
        }
        validateDiscountValue();
        recalcState();
        renderBooking();
    });

    $("#discount_value").on("input", function () {
        bookingState.discount.type = $("#discount_type").val();
        bookingState.discount.value = parseFloat($(this).val()) || 0;
        if (bookingState.discount.type === "Percentage") {
            applyPercentageToTests(bookingState.discount.value);
        } else if (bookingState.tests.length === 1) {
            const lineGross = (bookingState.tests[0].qty || 1) * (bookingState.tests[0].rate || 0);
            bookingState.tests[0].discount = Math.min(lineGross, Math.max(0, bookingState.discount.value));
        }
        validateDiscountValue();
        recalcState();
        renderBooking();
    });

    // Bind receivable changes (dues calculation)
    $("#net_receivable").on("input", function () {
        handleReceivableChange();
    });

    // ============================================
    // Contact No Formatting (03XX XXXXXXX)
    // ============================================
    
    // 1. Auto-add '03' on focus if empty
    $("#contact_no").on("focus", function () {
        if ($(this).val().trim() === "") {
            $(this).val("03");
        }
    });

    // 2. Handle Input Masking (Digits Only, Max 11, Space after 4th)
    $("#contact_no").on("input", function () {
        let val = $(this).val();

        // Remove all non-numeric characters
        val = val.replace(/\D/g, '');

        // Ensure it always starts with 03 if there is data
        if (val.length > 0 && !val.startsWith("03")) {
             val = "03" + val; 
        }

        // Limit to 11 digits
        if (val.length > 11) {
            val = val.substring(0, 11);
        }

        // Add the space after the 4th digit
        if (val.length > 4) {
            val = val.substring(0, 4) + " " + val.substring(4);
        }

        // Update the field
        $(this).val(val);
    });

    // 3. Clean up on blur
    $("#contact_no").on("blur", function () {
        if ($(this).val() === "03") {
            $(this).val("");
        }
    });

    // ============================================
    // Auto-Select Gender based on Title
    // ============================================
    $("#patient_title").on("change", function () {
        const title = ($(this).val() || "").toLowerCase();
        const $gender = $("#gender");

        if (["mr", "master"].includes(title)) {
            $gender.val("male").removeClass("input-error").trigger("change");
        } else if (["mrs", "ms", "miss", "baby"].includes(title)) {
            $gender.val("female").removeClass("input-error").trigger("change");
        } else {
            // Gender-neutral titles (Baby of, Dr., Capt., Prof.): clear so staff picks Male/Female intentionally
            $gender.val("").trigger("change").focus();
        }
    });

    // ============================================
    // Find Existing Patient Logic (Search & Fill)
    // ============================================

    // 1. Open Modal and Focus
    $("#btn_open_patient_search").on("click", function() {
        // Clear previous results
        $("#txt_patient_search").val("");
        $("#patient_results_table tbody").html('<tr><td colspan="5" class="text-center text-muted">Type something and search...</td></tr>');
        
        $("#patientSearchModal").modal("show");
        setTimeout(() => $("#txt_patient_search").focus(), 500);
    });

    // 2. Trigger Search on Enter Key
    $("#txt_patient_search").on("keypress", function(e) {
        if(e.which === 13) {
            $("#btn_do_search").click();
        }
    });

    // 3. Perform Search API Call
    $("#btn_do_search").on("click", async function() {
        let term = $("#txt_patient_search").val().trim();
        if(term.length < 2) {
            showToastMessage("error", "Please enter at least 2 characters");
            return;
        }

        try {
            myshowLoader();
            // Assumes route is exposed at /booking/search-patient
            let res = await axios.get(baseUrl + "/booking/search-patient", { params: { term: term } });
            let data = res.data; // Array of patients

            let $tbody = $("#patient_results_table tbody");
            $tbody.empty();

            if(!data || data.length === 0) {
                $tbody.append(`<tr><td colspan="5" class="text-center text-danger">No patients found.</td></tr>`);
            } else {
                data.forEach(p => {
                    let pMr = p.mr_no || "-";
                    let pName = p.patient_name || "-";
                    let pContact = p.contact_no || "-";
                    let pInfo = `${p.gender || '-'} / ${p.age || '-'}`;
                    
                    // Encode data to pass to button
                    let patientData = encodeURIComponent(JSON.stringify(p));

                    let row = `
                        <tr>
                            <td class="fw-bold">${pMr}</td>
                            <td>${pName}</td>
                            <td>${pContact}</td>
                            <td>${pInfo}</td>
                            <td>
                                <button class="btn btn-sm btn-primary select-patient-btn" data-patient="${patientData}">
                                    Select
                                </button>
                            </td>
                        </tr>
                    `;
                    $tbody.append(row);
                });
            }

        } catch(err) {
            console.error(err);
            showToastMessage("error", "Failed to search patient");
        } finally {
            myhideLoader();
        }
    });

    // 4. Handle "Select" Click
    $(document).on("click", ".select-patient-btn", function() {
        let rawData = decodeURIComponent($(this).data("patient"));
        let p = JSON.parse(rawData);

        // --- Auto Fill Fields ---
        
        // 1. MR No
        $("#mr_ref_no").val(p.mr_no);

        // 2. Name
        $("#patient_name").val(p.patient_name).removeClass("input-error");

        // 3. Contact (Trigger input event to format)
        if(p.contact_no) {
            $("#contact_no").val(p.contact_no).trigger("input").removeClass("input-error");
        }

        // 4. Gender & Title
        if(p.gender) {
            let g = p.gender.toLowerCase();
            $("#gender").val(g).trigger("change"); 
            
            if(g === 'male') $("#patient_title").val("mr");
            else if(g === 'female') $("#patient_title").val("mrs");
        }

        // 5. Age
        if(p.age) {
            $("#age").val(p.age).removeClass("input-error");
        }

        // 6. Age Unit
        if(p.age_unit) {
            $("#age_unit").val(p.age_unit);
        }

        // Close Modal & Show Success
        $("#patientSearchModal").modal("hide");
        showToastMessage("success", "Patient details auto-filled!");
    });

    // ============================================
    // Add Referred Functionality
    // ============================================

    // 1. Open Modal for Doctor
    $("#btn_add_doctor").on("click", function () {
        openReferredModal(true); // true = is_doctor
    });

    // 2. Open Modal for Non-Doctor
    $("#btn_add_non_doctor").on("click", function () {
        openReferredModal(false); // false = not doctor
    });

    // 3. Contact No Formatting for Referred Dr. & Non-Dr. (03 + max 9 digits -> 03XX XXXXXXX)
    $("#new_ref_contact").on("focus", function () {
        if ($(this).val().trim() === "") {
            $(this).val("03");
        }
    });

    $("#new_ref_contact").on("input", function () {
        let digits = $(this).val().replace(/\D/g, "");
        if (!digits.startsWith("03")) {
            if (digits.startsWith("3")) {
                digits = "0" + digits;
            } else {
                digits = "03" + digits.replace(/^0+/, "");
            }
        }
        // Strictly 03 + max 9 digits = 11 total digits
        if (digits.length > 11) {
            digits = digits.substring(0, 11);
        }
        let formatted = digits.length > 4 ? (digits.substring(0, 4) + " " + digits.substring(4)) : digits;
        $(this).val(formatted);
        if (digits.length === 11) {
            $(this).removeClass("input-error is-invalid");
            $("#new_ref_contact_err").addClass("d-none");
        }
    });

    $("#new_ref_contact").on("keydown", function (e) {
        // Prevent backspacing away the default '03' prefix
        if ((e.key === "Backspace" || e.key === "Delete") && this.selectionStart <= 2 && this.selectionEnd <= 2) {
            e.preventDefault();
        }
    });

    // Remove error class when user types name
    $("#new_ref_name").on("input", function () {
        if ($(this).val().trim() !== "") {
            $(this).removeClass("input-error is-invalid");
            $("#new_ref_name_err").addClass("d-none");
        }
    });

    // 4. Save New Referred
    $("#save_referred_btn").on("click", async function () {
        let isDoctor = $("#new_ref_is_doctor").val() === "true";
        let rawName = $("#new_ref_name").val().trim();
        let contact = $("#new_ref_contact").val().trim();
        let contactDigits = contact.replace(/\D/g, "");
        let locationVal = $("#new_ref_location").val().trim();

        // Strip accidental duplicate "Dr." prefix if typed for doctor
        let cleanName = isDoctor ? rawName.replace(/^dr\.?\s*/i, "").trim() : rawName;

        // UX: Validation
        if (!cleanName) {
            $("#new_ref_name").addClass("input-error is-invalid").focus();
            $("#new_ref_name_err").removeClass("d-none");
            return;
        }
        if (contactDigits.length !== 11 || !contactDigits.startsWith("03")) {
            $("#new_ref_contact").addClass("input-error is-invalid").focus();
            $("#new_ref_contact_err").removeClass("d-none");
            return;
        }

        let finalName = isDoctor ? `Dr. ${cleanName}` : cleanName;
        let formattedContact = contactDigits.substring(0, 4) + " " + contactDigits.substring(4);

        try {
            myshowLoader();

            let payload = {
                name: finalName,
                is_doctor: isDoctor,
                location: locationVal || "Not Specified",
                specialization: "General",
                contact_no: formattedContact
            };

            let res = await axios.post(baseUrl + "/registrations/referred", payload);

            if (res.status === 201 || res.status === 200) {
                let newId = res.data.id;
                let newLabel = `${finalName} - ${formattedContact}`;

                showToastMessage("success", "Added successfully!");
                $("#addReferredModal").modal("hide");

                let targetSelect = isDoctor ? "#referred_dr" : "#referred_non_dr";
                let newOption = new Option(newLabel, newId, true, true);
                $(targetSelect).append(newOption).trigger('change');
            }
        } catch (err) {
            console.error("Failed to add referred:", err);
            let msg = err.response?.data?.error || "Failed to add record.";
            showToastMessage("error", msg);
        } finally {
            myhideLoader();
        }
    });
});

// Helper to open modal and set state
function openReferredModal(isDoctor) {
    $("#new_ref_name, #new_ref_location").val("").removeClass("input-error is-invalid");
    $("#new_ref_contact").val("03").removeClass("input-error is-invalid");
    $("#new_ref_name_err, #new_ref_contact_err").addClass("d-none");
    $("#new_ref_is_doctor").val(isDoctor);

    if (isDoctor) {
        $("#referredModalLabel").text("Add New Doctor");
        $("#new_ref_dr_prefix").removeClass("d-none");
        $("#new_ref_dr_hint").removeClass("d-none");
        $("#new_ref_name").attr("placeholder", "Enter doctor's name only");
    } else {
        $("#referredModalLabel").text("Add New Non-Doctor Referrer");
        $("#new_ref_dr_prefix").addClass("d-none");
        $("#new_ref_dr_hint").addClass("d-none");
        $("#new_ref_name").attr("placeholder", "Enter full name");
    }

    $("#addReferredModal").modal("show");
    setTimeout(() => $("#new_ref_name").focus(), 400);
}

// -------------------------------
// Dropdown Loaders
// -------------------------------
async function loadDropdowns() {
    try {
        myshowLoader();

        const delays = [0, 600, 1200];
        let lastErr = null;
        for (let i = 0; i < delays.length; i++) {
            if (delays[i] > 0) await new Promise(r => setTimeout(r, delays[i]));
            try {
                const [referredRes, testRes] = await Promise.all([
                    axios.get(baseUrl + "/registrations/referred?branch_only=1"),
                    axios.get(baseUrl + "/registrations/test/list")
                ]);
                populateReferredDropdowns(referredRes.data || []);
                populateTestDropdown(testRes.data || []);
                return;
            } catch (err) {
                lastErr = err;
            }
        }
        throw lastErr || new Error("Failed to load dropdown data");

    } catch (err) {
        console.error("❌ Error loading dropdowns:", err);
        showToastMessage("error", "Failed to load dropdown data!");
    } finally {
        myhideLoader();
    }
}

function populateReferredDropdowns(data) {
    let doctors = data.filter(r => r.is_doctor == true && r.is_active !== false);
    let nonDoctors = data.filter(r => r.is_doctor == false && r.is_active !== false);

    let $doctorSelect = $("#referred_dr");
    let $nonDoctorSelect = $("#referred_non_dr");

    if ($doctorSelect.hasClass("select2-hidden-accessible")) {
        $doctorSelect.select2('destroy');
    }
    if ($nonDoctorSelect.hasClass("select2-hidden-accessible")) {
        $nonDoctorSelect.select2('destroy');
    }

    $doctorSelect.empty().append(`<option value="">-- Select Doctor --</option>`);
    $nonDoctorSelect.empty().append(`<option value="">-- Select Non-Doctor --</option>`);

    doctors.forEach(d => {
        let label = (d.contact_no && String(d.contact_no).trim() !== "") ? `${d.name} - ${String(d.contact_no).trim()}` : d.name;
        $doctorSelect.append(`<option value="${d.id}">${label}</option>`);
    });
    nonDoctors.forEach(nd => {
        let label = (nd.contact_no && String(nd.contact_no).trim() !== "") ? `${nd.name} - ${String(nd.contact_no).trim()}` : nd.name;
        $nonDoctorSelect.append(`<option value="${nd.id}">${label}</option>`);
    });

    const referredMatcher = function (params, data) {
        if (!params.term || !data.text) return data;
        const haystack = data.text.toLowerCase();
        const tokens = params.term.toLowerCase().split(/\s+/).filter(Boolean);
        const allMatch = tokens.every(tok => haystack.includes(tok));
        return allMatch ? data : null;
    };

    $doctorSelect.select2({
        theme: "bootstrap-5",
        placeholder: "-- Select Doctor --",
        allowClear: true,
        width: '100%',
        matcher: referredMatcher
    });

    $nonDoctorSelect.select2({
        theme: "bootstrap-5",
        placeholder: "-- Select Non-Doctor --",
        allowClear: true,
        width: '100%',
        matcher: referredMatcher
    });
}

function populateTestDropdown(data) {
    let $testSelect = $("#select_test");
    $testSelect.empty().append(`<option value="">-- Select Test --</option>`);

    data.forEach(t => {
        $testSelect.append(`<option value="${t.id}">${t.test_name}</option>`);
    });

    $testSelect.select2({
        theme: "bootstrap-5",
        placeholder: "Search or select a test",
        allowClear: true,
        width: '100%',
        matcher: function (params, data) {
            if (!params.term || !data.text) return data;
            const haystack = data.text.toLowerCase();
            const tokens = params.term.toLowerCase().split(/\s+/).filter(Boolean);
            const allMatch = tokens.every(tok => haystack.includes(tok));
            return allMatch ? data : null;
        }
    });
}

// -------------------------------
// Booking State Management
// -------------------------------
async function addTestToState(testId) {
    if (!testId) {
        return showToastMessage("warning", "Please select a test first!");
    }

    try {
        myshowLoader();

        let existing = bookingState.tests.find(t => t.id == testId);
        if (existing) {
            showToastMessage("warning", `${existing.name} already added!`);
            $("#select_test").val("").trigger("change");
            return;
        } else {
            let res = await axios.get(baseUrl + "/registrations/test-registration/" + testId);
            let test = res.data;

            bookingState.tests.push({
                id: test.id,
                name: test.test_name,
                rate: test.charges,
                qty: 1,
                days: parseInt(test.required_days) || 0,
                sample: test.sample_collection || "-",
                films: parseInt(test.no_of_films) || 0,
                discount: 0,
            });
        }

        recalcState();
        renderBooking();
        $("#select_test").val("").trigger("change");
        showToastMessage("success", "Test added successfully!");
    } catch (err) {
        console.error("❌ Error fetching test:", err);
        showToastMessage("error", "Failed to fetch test details!");
    } finally {
        myhideLoader();
    }
}

function applyPercentageToTests(rawPct) {
    const pct = Math.min(100, Math.max(0, parseFloat(rawPct) || 0));
    bookingState.tests.forEach(t => {
        const lineGross = (t.qty || 1) * (t.rate || 0);
        t.discount = Math.min(lineGross, Math.max(0, Math.round((lineGross * pct) / 100)));
    });
}

function syncDiscountInputMode() {
    const type = $("#discount_type").val();
    const isMultiAmount = (type === "Amount" && bookingState.tests.length > 1);
    $("#discount_value").prop("readonly", isMultiAmount);
    $("#discount_mode_hint").toggleClass("d-none", !isMultiAmount);
    if (type === "Amount") {
        const totDisc = bookingState.totals.totalDiscount || 0;
        if (isMultiAmount) {
            $("#discount_value").val(totDisc > 0 ? totDisc : 0);
        }
    }
}

function recalcState() {
    let totalTests = 0, totalAmount = 0, totalDiscount = 0, maxDays = 0, totalFilms = 0;

    bookingState.tests.forEach(t => {
        const lineGross = (t.qty || 1) * (t.rate || 0);
        t.discount = Math.min(lineGross, Math.max(0, parseFloat(t.discount) || 0));
        totalTests += t.qty;
        totalAmount += lineGross;
        totalDiscount += t.discount;
        maxDays = Math.max(maxDays, t.days);
        totalFilms += t.qty * t.films;
    });

    let net = Math.max(0, totalAmount - totalDiscount);

    let reportingDate = new Date();
    reportingDate.setDate(reportingDate.getDate() + maxDays);

    bookingState.totals = {
        tests: totalTests,
        amount: totalAmount,
        totalDiscount: totalDiscount,
        net: net,
        films: totalFilms,
        reportingDate: reportingDate.toISOString().split("T")[0]
    };
}

function renderBooking() {
    let $tbody = $("#test_booking_table tbody");
    $tbody.empty();

    // Test rows
    bookingState.tests.forEach(t => {
        const lineGross = t.qty * t.rate;
        const lineDisc = Math.min(lineGross, Math.max(0, parseFloat(t.discount) || 0));
        const lineNet = Math.max(0, lineGross - lineDisc);
        $tbody.append(`
            <tr>
                <td>${t.name}</td>
                <td>
                  <input type="number" class="form-control qty" data-id="${t.id}" value="${t.qty}" min="1" disabled>
                </td>
                <td>${t.rate}</td>
                <td>${lineGross}</td>
                <td>
                  <input type="number" class="form-control form-control-sm test-discount" data-id="${t.id}" value="${lineDisc}" min="0" max="${lineGross}" step="any" style="min-width:85px;max-width:110px;">
                </td>
                <td class="fw-semibold test-net" data-id="${t.id}">${lineNet}</td>
                <td>${t.days}</td>
                <td>${t.sample}</td>
                <td class="d-none">${t.films * t.qty}</td>
                <td>
                  <button type="button" class="btn btn-sm btn-danger remove-test" data-id="${t.id}">
                    <i class="bi bi-trash"></i>
                  </button>
                </td>
            </tr>
        `);
    });

    // Summary row
    $tbody.append(`
        <tr id="final_fields">
            <td>No of test: <span>${bookingState.totals.tests}</span></td>
            <td></td>
            <td></td>
            <td>Total Amount: <span id="sum_gross_amount">${bookingState.totals.amount}</span></td>
            <td>Total Disc: <span id="sum_total_discount">${bookingState.totals.totalDiscount}</span></td>
            <td>Net: <span id="sum_net_amount">${bookingState.totals.net}</span></td>
            <td>Reporting Date: <span>${bookingState.totals.reportingDate}</span></td>
            <td class="d-none">Total Films: <span>${bookingState.totals.films}</span></td>
            <td colspan="2"></td>
        </tr>
    `);

    syncDiscountInputMode();

    // Set net amount
    $("#net_amount").val(bookingState.totals.net);

    // Reset receivable + dues whenever recalculated
    $("#net_receivable").val(bookingState.totals.net);
    $("#dues").val("").prop("disabled", true);

    // Bind qty change
    $(".qty").on("input", function () {
        let id = parseInt($(this).data("id"));
        let item = bookingState.tests.find(t => t.id === id);
        item.qty = parseInt($(this).val()) || 1;
        recalcState();
        renderBooking();
    });

    // Bind per-test discount change in-place (preserves input focus)
    $(".test-discount").on("input", function () {
        let id = parseInt($(this).data("id"));
        let item = bookingState.tests.find(t => t.id === id);
        if (!item) return;
        const lineGross = (item.qty || 1) * (item.rate || 0);
        let rawVal = parseFloat($(this).val());
        if (isNaN(rawVal) || rawVal < 0) rawVal = 0;
        if (rawVal > lineGross) {
            rawVal = lineGross;
            $(this).val(rawVal);
        }
        item.discount = rawVal;
        recalcState();
        $(this).closest("tr").find(".test-net").text(Math.max(0, lineGross - item.discount));
        $("#sum_total_discount").text(bookingState.totals.totalDiscount);
        $("#sum_net_amount").text(bookingState.totals.net);
        $("#net_amount").val(bookingState.totals.net);
        $("#net_receivable").val(bookingState.totals.net);
        $("#dues").val("").prop("disabled", true);
        if ($("#discount_type").val() === "Percentage") {
            $("#discount_type").val("Amount");
            bookingState.discount.type = "Amount";
        }
        bookingState.discount.value = bookingState.totals.totalDiscount;
        $("#discount_value").val(bookingState.totals.totalDiscount);
        syncDiscountInputMode();
    });

    // Bind remove test
    $(".remove-test").on("click", function () {
        let id = parseInt($(this).data("id"));
        bookingState.tests = bookingState.tests.filter(t => t.id !== id);
        recalcState();
        renderBooking();
    });
}

// -------------------------------
// Dues Calculation
// -------------------------------
function handleReceivableChange() {
    let net = bookingState.totals.net;
    let receivable = parseFloat($("#net_receivable").val()) || 0;
    if (receivable > net) receivable = net;

    $("#net_receivable").val(receivable);

    let dues = net - receivable;
    if (dues > 0) {
        $("#dues").val(dues).prop("disabled", false);
    } else {
        $("#dues").val("").prop("disabled", true);
    }
}


// -------------------------------
// Submit Handler
// -------------------------------
$(document).on("click", "#close_receipt_btn", function () {
    $("#receipt_box").fadeOut(400);
});
// 1. Auto-remove error when user types or changes value
$(document).on("input change", ".input-error, #referred_dr, #referred_non_dr", function () {
    $(this).removeClass("input-error");
    $(this).next(".select2-container").find(".select2-selection").removeClass("border-danger");
});

// 2. Submit Handler with Error Highlighting
$(document).on("click", "#submit_booking", async function () {
    const $btn = $(this);
    if ($btn.prop("disabled")) return;

    try {
        // Clear previous errors
        $(".input-error").removeClass("input-error");
        $(".select2-selection").removeClass("border-danger");

        // --- 0. Must have at least one test selected ---
        if (!bookingState.tests || bookingState.tests.length === 0) {
            showToastMessage("error", "Please add at least one test before submitting.");
            return;
        }

        $btn.prop("disabled", true);
        myshowLoader();

        let isValid = true; 

        // --- 1. Validate Share Logic ---
        let give_share_to = null;
        let shareType = $("input[name='shareType']:checked").val();

        if (shareType === "doctor") {
            give_share_to = $("#referred_dr").val();
            if (!give_share_to) {
                $("#referred_dr").addClass("input-error").focus();
                $("#referred_dr").next(".select2-container").find(".select2-selection").addClass("border-danger");
                showToastMessage("error", "Please select a doctor to give share!");
                $btn.prop("disabled", false);
                myhideLoader();
                return;
            }
        } else if (shareType === "nonDoctor") {
            give_share_to = $("#referred_non_dr").val();
            if (!give_share_to) {
                $("#referred_non_dr").addClass("input-error").focus();
                $("#referred_non_dr").next(".select2-container").find(".select2-selection").addClass("border-danger");
                showToastMessage("error", "Please select a Non-Doctor to give share!");
                $btn.prop("disabled", false);
                myhideLoader();
                return;
            }
        }

        // --- 2. Collect Data ---
        const payload = {
            mr_no: $("#mr_ref_no").val().trim() || null, 
            patient_name: ($("#patient_title option:selected").text() + " " + $("#patient_name").val().trim()).trim(),
            gender: $("#gender").val(),
            age: $("#age").val() ? parseInt($("#age").val()) : null,
            age_unit: $("#age_unit").val() || "Years",
            contact_no: $("#contact_no").val().trim(),

            referred_dr: $("#referred_dr").val() || null,
            referred_non_dr: $("#referred_non_dr").val() || null,
            give_share_to: give_share_to,

            discount_type: $("#discount_type").val(),
            discount_value: parseFloat($("#discount_value").val()) || 0,
            total_amount: bookingState.totals.amount,
            
            net_receivable: bookingState.totals.net, 
            // --- 🔥 FIX END ---

            payment_type: $("#payment_type").val() || "Cash",
            
            // This remains mapped to the input field (What the user actually paid)
            paid_amount: parseFloat($("#net_receivable").val()) || 0,
            
            due_amount: parseFloat($("#dues").val()) || 0,
            is_appointment: $("#is_appointment").is(":checked"),
            total_no_of_films: bookingState.totals.films,
            tests: bookingState.tests.map(t => ({
                test_id: t.id,
                quantity: t.qty,
                amount: t.qty * t.rate,
                discount_amount: Number(t.discount || 0),
                required_days: t.days,
                sample_to_follow: t.sample,
                no_of_films: t.films,
                reporting_date: bookingState.totals.reportingDate
            }))
        };

        // --- 3. Validate Required Fields & Highlight ---

        if (!payload.patient_name) {
            $("#patient_name").addClass("input-error");
            isValid = false;
        }

        if (!payload.gender) {
            $("#gender").addClass("input-error");
            isValid = false;
        }
        
        if (!payload.age || isNaN(payload.age) || payload.age <= 0) {
            $("#age").addClass("input-error");
            isValid = false;
        }

        if (!payload.contact_no) {
            $("#contact_no").addClass("input-error");
            isValid = false;
        }

        // Updated Validation: Check the Input Field directly, not the payload total
        if ($("#net_receivable").val().trim() === "") {
            $("#net_receivable").addClass("input-error");
            isValid = false;
        }

        // Stop if validation failed
        if (!isValid) {
            showToastMessage("error", "Please fill all required fields!");
            $('html, body').animate({
                scrollTop: $(".input-error").first().offset().top - 100
            }, 500);

            $btn.prop("disabled", false);
            myhideLoader();
            return;
        }

        // --- 4. POST to API ---
        payload.gender = capitalizeFirstLetter(payload.gender);

        const res = await axios.post(baseUrl + "/booking/create/", payload, {
            headers: { "Content-Type": "application/json" }
        });

        let responseData = res.data;
        let responseStatus = res.status;

        // Support backward compatibility if backend ever sends [body, status] tuple
        if (Array.isArray(res.data)) {
            responseData = res.data[0];
            responseStatus = res.data[1] || res.status;
        }

        // On an error response (status >= 400 or error field present), show the exact error message
        if (responseStatus >= 400 || (responseData && responseData.error)) {
            let errorMsg = responseData?.error || responseData?.message || "Failed to create booking!";
            showToastMessage("error", errorMsg);
            $btn.prop("disabled", false);
            return;
        }

        if (responseStatus === 201 || responseStatus === 200) {
            if (responseData && (responseData.booking_id || responseData.message)) {
                showToastMessage("success", responseData.message || "Booking created!");
                $("#receipt_box").fadeIn(100);

                $("#booking_id").text(responseData.booking_id);
                $("#print_receipt_btn").attr("href", baseUrl + "/booking/receipt/" + responseData.booking_id);
                $("#print_sticker_btn").attr("href", baseUrl + "/booking/print-sticker/" + responseData.booking_id);

                $("html, body").animate({ scrollTop: 0 }, 500);
                $(".select2-selection").removeClass("border-danger");

                resetBookingForm();
                $btn.prop("disabled", false);

                if (responseData.discount_review_triggered) {
                    const info = responseData.discount_review_info || {};
                    const fmtNum = v => "Rs. " + Number(v || 0).toLocaleString("en-US", { maximumFractionDigits: 2 });
                    if (typeof Swal !== "undefined") {
                        Swal.fire({
                            icon: "warning",
                            title: "Discount Limit Exceeded",
                            html: `
                                <div class="text-center">
                                    <div style="background:#fef2f2; border:1.5px solid #f87171; border-radius:8px; padding:10px 14px; color:#991b1b; font-weight:700; font-size:0.96rem; margin-bottom:12px;">
                                        <i class="bi bi-shield-exclamation me-1"></i>
                                        Booking #${responseData.booking_id} has been sent to Admin for review
                                    </div>
                                    <p class="mb-3 text-dark" style="font-size:0.92rem;">
                                        You gave a discount above the allowed limit.
                                        <span class="d-block text-muted small mt-1">Booking is saved — you may still print the receipt.</span>
                                    </p>
                                    <div class="border rounded p-2 px-3 bg-light text-start" style="font-size:0.9rem;">
                                        <div class="d-flex justify-content-between py-1 border-bottom">
                                            <span class="text-muted">Allowed Lowest Price</span>
                                            <span class="fw-semibold text-dark">${fmtNum(info.allowed_floor_price)}</span>
                                        </div>
                                        <div class="d-flex justify-content-between py-1 border-bottom">
                                            <span class="text-muted">Price Charged</span>
                                            <span class="fw-semibold text-dark">${fmtNum(info.net_amount)}</span>
                                        </div>
                                        <div class="d-flex justify-content-between pt-2">
                                            <span class="fw-bold text-danger">Extra Discount Given</span>
                                            <span class="fw-bold text-danger">${fmtNum(info.excess_discount)}</span>
                                        </div>
                                    </div>
                                </div>
                            `,
                            confirmButtonColor: "#dc2626",
                            confirmButtonText: "OK, Understood"
                        });
                    } else {
                        alert(`Warning: Discount limit exceeded! Booking #${responseData.booking_id} has been sent to Admin for review.`);
                    }
                }
            } else {
                showToastMessage("error", "Unexpected response from server!");
                $btn.prop("disabled", false);
            }
        } else {
            let errorMsg = responseData?.error || responseData?.message || "Unexpected response from server!";
            showToastMessage("error", errorMsg);
            $btn.prop("disabled", false);
        }

    } catch (err) {
        console.error("❌ Booking submission failed:", err);
        let msg = err.response?.data?.error || err.response?.data?.message;
        if (!msg && Array.isArray(err.response?.data) && err.response.data[0]?.error) {
            msg = err.response.data[0].error;
        }
        if (!msg) {
            msg = err.message || "Failed to create booking!";
        }
        showToastMessage("error", msg);
        $btn.prop("disabled", false);
    } finally {
        myhideLoader();
    }
});

// [ ... Rest of Helpers ... ]

// -------------------------------
// Helpers
// -------------------------------
function capitalizeFirstLetter(str) {
    if (!str) return str;
    return str.charAt(0).toUpperCase() + str.slice(1).toLowerCase();
}

function validateDiscountValue() {
    const $input = $("#discount_value");
    const type = $("#discount_type").val();
    const val = parseFloat($input.val()) || 0;
    $(".discount-error").remove();
    if (val < 0) {
        $input.addClass("input-error");
        $input.after('<div class="text-danger small discount-error">Discount cannot be negative</div>');
        return false;
    }
    if (type === "Percentage" && (val < 0 || val > 100)) {
        $input.addClass("input-error");
        $input.after('<div class="text-danger small discount-error">Percentage must be between 0 and 100</div>');
        return false;
    }
    $input.removeClass("input-error");
    return true;
}

function resetBookingForm() {
    // 1. Text Fields
    $("#mr_ref_no").val(""); 
    $("#patient_name, #age, #contact_no, #discount_value, #net_receivable, #dues, #txt_patient_search").val("");
    $("#is_appointment").prop("checked", false);
    
    // 2. Standard Dropdowns (Gender, Age Type, Discount, Payment)
    $("#gender").val("male");
    $("#patient_title").val("mr"); // Reset Title
    $("#age_unit").val("Years");   // Reset Age Unit to default
    $("#discount_type").val("Amount");
    $("#payment_type").val("Cash");

    // 3. Referred Dropdowns (Doctor & Non-Doctor)
    $("#referred_dr").val("").trigger("change");
    $("#referred_non_dr").val("").trigger("change");

    // 4. Test Select Dropdown (Important for Select2)
    $("#select_test").val("").trigger("change");

    // 5. Radio Buttons (Share Type)
    $("input[name='shareType'][value='nobody']").prop("checked", true);

    // 6. Global State Reset
    $(".input-error").removeClass("input-error"); // Remove any red borders
    
    // 7. Reset Totals Display
    $("#net_amount").val("0"); 
    $("#discount_value").prop("readonly", false);
    $("#discount_mode_hint").addClass("d-none");
    
    bookingState.tests = [];
    bookingState.discount = { type: "Amount", value: 0 };
    recalcState();
    renderBooking();
}

// -------------------------------
// Smart Auto-Capitalize (Title Case) with Willful Lowercase Override
// -------------------------------
function attachSmartTitleCase(selector) {
    $(selector).each(function () {
        const el = this;
        let lastDeletedUpper = null; // { pos: number, lower: string }

        el.addEventListener("beforeinput", function (e) {
            const val = el.value;
            const start = el.selectionStart !== null ? el.selectionStart : val.length;
            const end = el.selectionEnd !== null ? el.selectionEnd : val.length;

            // Backspace over a single uppercase character
            if (e.inputType === "deleteContentBackward" && start === end && start > 0) {
                const delPos = start - 1;
                const ch = val[delPos];
                if (ch && ch >= "A" && ch <= "Z") {
                    lastDeletedUpper = { pos: delPos, lower: ch.toLowerCase() };
                } else {
                    lastDeletedUpper = null;
                }
                return;
            }
            // Forward delete over a single uppercase character
            if (e.inputType === "deleteContentForward" && start === end && start < val.length) {
                const ch = val[start];
                if (ch && ch >= "A" && ch <= "Z") {
                    lastDeletedUpper = { pos: start, lower: ch.toLowerCase() };
                } else {
                    lastDeletedUpper = null;
                }
                return;
            }
            // Selecting a single uppercase character and typing a lowercase character directly over it
            if (e.inputType === "insertText" && end === start + 1 && e.data && e.data.length === 1) {
                const selectedCh = val[start];
                if (selectedCh && selectedCh >= "A" && selectedCh <= "Z" && e.data >= "a" && e.data <= "z") {
                    lastDeletedUpper = { pos: start, lower: e.data };
                    return;
                }
            }
            if (e.inputType !== "insertText") {
                lastDeletedUpper = null;
            }
        });

        el.addEventListener("input", function (e) {
            const val = el.value;
            const cursor = el.selectionStart !== null ? el.selectionStart : val.length;
            const inputType = (e && e.inputType) || "";

            // Paste / autofill / multi-character replacement: capitalize first letter & after every space
            if (inputType === "insertFromPaste" || inputType === "insertReplacementText" || !inputType) {
                lastDeletedUpper = null;
                const formatted = val.replace(/(^|\s)([a-z])/g, function (_, sep, ch) {
                    return sep + ch.toUpperCase();
                });
                if (formatted !== val) {
                    el.value = formatted;
                    try { el.setSelectionRange(cursor, cursor); } catch (_) {}
                }
                return;
            }

            // Typing (single character or mobile composition): capitalize first character or first character after space
            if ((inputType === "insertText" || inputType === "insertCompositionText") && cursor > 0) {
                const insertedPos = cursor - 1;
                const ch = val[insertedPos];
                const isWordStart = insertedPos === 0 || /\s/.test(val[insertedPos - 1]);

                if (isWordStart && ch >= "a" && ch <= "z") {
                    // Allow willful lowercase if user just deleted or replaced an uppercase letter here
                    if (lastDeletedUpper && lastDeletedUpper.pos === insertedPos && lastDeletedUpper.lower === ch) {
                        lastDeletedUpper = null;
                        return;
                    }
                    el.value = val.slice(0, insertedPos) + ch.toUpperCase() + val.slice(insertedPos + 1);
                    try { el.setSelectionRange(cursor, cursor); } catch (_) {}
                } else if (e.data && e.data.length > 1) {
                    const formatted = val.replace(/(^|\s)([a-z])/g, function (_, sep, c) {
                        return sep + c.toUpperCase();
                    });
                    if (formatted !== val) {
                        el.value = formatted;
                        try { el.setSelectionRange(cursor, cursor); } catch (_) {}
                    }
                }
                lastDeletedUpper = null;
            }
        });
    });
}

$(document).ready(function () {
    attachSmartTitleCase("#patient_name, #new_ref_name, #new_ref_location");

    // Prevent mousewheel from accidentally incrementing/decrementing focused number fields
    $(document).on("wheel", "input[type='number']", function (e) {
        if (document.activeElement === this) {
            e.preventDefault();
        }
    });
});