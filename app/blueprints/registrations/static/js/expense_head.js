let _sysHeadRoleBadgesById = {};

function _refreshRoleBadgeMap(mappingData) {
    _sysHeadRoleBadgesById = {};
    if (!mappingData || !mappingData.resolved) return;
    const roleMeta = {};
    (mappingData.roles || []).forEach(r => { roleMeta[r.key] = r; });
    Object.keys(mappingData.resolved).forEach(rk => {
        const hid = mappingData.resolved[rk];
        if (!hid) return;
        const m = roleMeta[rk] || { label: rk, badge_class: "bg-secondary-subtle text-dark" };
        if (!_sysHeadRoleBadgesById[hid]) _sysHeadRoleBadgesById[hid] = [];
        _sysHeadRoleBadgesById[hid].push(
            `<span class="badge ${m.badge_class} ms-1" style="font-size:0.68rem;">${m.label}</span>`
        );
    });
}

function loadSystemHeadMappings(branchId, openModal = false) {
    if (!$("#systemHeadMappingModal").length) return Promise.resolve();
    const bid = branchId !== undefined && branchId !== null
        ? branchId
        : ($("#sysMapBranchSelect").val() || $("#sysMapBranchSelect").attr("data-default-branch") || 0);
    return axios.get(`${baseUrl}/registrations/api/expense-head-mappings?branch_id=${encodeURIComponent(bid)}`)
        .then(res => {
            const d = res.data || {};
            _refreshRoleBadgeMap(d);
            const heads = d.heads || [];
            const explicit = d.explicit || {};
            const resolved = d.resolved || {};
            const selBid = parseInt(bid, 10) || 0;

            $(".sys-head-map-select").each(function () {
                const roleKey = $(this).data("role");
                const currentExplicit = explicit[roleKey] || "";
                const currentResolved = resolved[roleKey] || "";
                let opts = `<option value="">-- Auto (Match by Name${currentResolved ? ` &rarr; EH#${currentResolved}` : ""}) --</option>`;
                // Put selected branch's heads first, then other branches
                const sortedHeads = [...heads].sort((a, b) => {
                    const aMatch = selBid && Number(a.branch_id) === selBid ? 0 : 1;
                    const bMatch = selBid && Number(b.branch_id) === selBid ? 0 : 1;
                    if (aMatch !== bMatch) return aMatch - bMatch;
                    return a.id - b.id;
                });
                sortedHeads.forEach(h => {
                    const lbl = `EH#${h.id} — ${h.name} (${h.branch_name})`;
                    const selected = String(currentExplicit) === String(h.id) ? "selected" : "";
                    opts += `<option value="${h.id}" ${selected}>${lbl}</option>`;
                });
                $(this).html(opts);
            });

            if (openModal) {
                $("#systemHeadMappingModal").modal("show");
            }
        })
        .catch(err => {
            console.warn("Could not load system head mappings:", err);
            if (openModal) {
                showToastMessage("error", err.response?.data?.error || "Failed to load system head mappings");
            }
        });
}

// Open modal for adding new Expense Head
$(document).on("click", "#trigger_add_expensehead", function () {
    $("#expensehead_form")[0].reset();
    $("#expensehead_id").val(""); // clear hidden ID
    const $branchSel = $("#expensehead_branch_id");
    if ($branchSel.length) {
        const defBranch = $branchSel.attr("data-default-branch");
        if (defBranch) $branchSel.val(defBranch);
    }
    $("#expenseheadModalLabel").text("Add Expense Head");
    $("#expenseheadModal").modal("show");
});

// Load Expense Heads into DataTable (active branch by default, or all branches when Admin toggles)
function getAllExpenseHeads() {
    myshowLoader();
    const showAll = $("#toggleAllBranchHeads").is(":checked");
    const url = baseUrl + "/registrations/expense-head" + (showAll ? "?all_branches=1" : "");
    return axios.get(url)
        .then(res => {
            let data = res.data;
            let dtable = $("#expense_table").DataTable({
                pageLength: 14,
                lengthChange: false,
                destroy: true,
                responsive: true
            });
            dtable.clear().draw();
            console.log(data)

            $.each(data, function (i, head) {
                let statusToggle = `
                    <label class="switch-toggle-table">
                        <input type="checkbox" ${head.is_active ? "checked" : ""} 
                               data-id="${head.id}" 
                               class="status-toggle">
                        <span class="slider-toggle round-toggle"></span>
                    </label>
                `;

                let editBtn = `
                    <button class="border btn edit-expense-head" data-id="${head.id}">
                        <i class="bi-pencil-fill text-success"></i>
                    </button>
                `;

                const roleBadges = (_sysHeadRoleBadgesById[head.id] || []).join("");
                dtable.row.add([
                    `EH#${head.id}`,
                    `${head.name}${roleBadges}`,
                    head.branch || "-",
                    head.created_by || "-",
                    formatDateOnly(head.created_at) || "-",
                    statusToggle,
                    editBtn
                ]).draw(false);
            });

            myhideLoader();
        })
        .catch(err => {
            console.error("Error fetching expense heads:", err);
            myhideLoader();
        });
}

// Handle Status Toggle
$(document).on("change", ".status-toggle", function () {
    let headId = $(this).data("id");
    let newStatus = $(this).is(":checked");
    let $checkbox = $(this);

    Swal.fire({
        title: "Are you sure?",
        text: `Expense Head will be ${newStatus ? "activated" : "deactivated"}!`,
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#28a745",
        cancelButtonColor: "#212529",
        confirmButtonText: `Yes, ${newStatus ? "activate" : "deactivate"} it!`
    }).then(result => {
        if (result.isConfirmed) {
            axios.patch(`${baseUrl}/registrations/expense-head/${headId}/status`, {
                is_active: newStatus
            })
            .then(res => {
                showToastMessage("success", res.data.message || "Status updated!");
            })
            .catch(err => {
                console.error(err);
                showToastMessage("error", "Failed to update status!");
                $checkbox.prop("checked", !newStatus); // revert if failed
            });
        } else {
            $checkbox.prop("checked", !newStatus); // revert if canceled
        }
    });
});

// Save (Create or Update) Expense Head
$(document).on("submit", "#expensehead_form", function (e) {
    e.preventDefault();
    myshowLoader();

    let headId = $("#expensehead_id").val();
    let name = $("#expensehead_name").val().trim();
    let branchIdVal = $("#expensehead_branch_id").length ? $("#expensehead_branch_id").val() : null;

    if (!name) {
        myhideLoader();
        showToastMessage("error", "Name is required!");
        return;
    }

    let payload = { name };
    if (branchIdVal) {
        payload.branch_id = parseInt(branchIdVal, 10);
    }

    let request;
    if (headId) {
        // Update
        request = axios.put(`${baseUrl}/registrations/expense-head/${headId}`, payload);
    } else {
        // Create
        request = axios.post(baseUrl + "/registrations/expense-head", payload);
    }

    request.then(res => {
        if (res.data.error) {
            showToastMessage("error", res.data.error);
            return;
        }
        showToastMessage("success", res.data.message || "Saved successfully!");
        $("#expenseheadModal").modal("hide");
        getAllExpenseHeads();
    })
    .catch(err => {
        console.error(err);
        showToastMessage("error", err.response?.data?.error || "Something went wrong!");
    })
    .finally(() => {
        myhideLoader();
    });
});

// Load Expense Head into form for editing
$(document).on("click", ".edit-expense-head", function () {
    let headId = $(this).data("id");
    myshowLoader();

    axios.get(`${baseUrl}/registrations/expense-head/${headId}`)
        .then(res => {
            const head = res.data;

            $("#expenseheadModalLabel").text("Edit Expense Head");
            $("#expensehead_id").val(head.id);
            $("#expensehead_name").val(head.name);
            if ($("#expensehead_branch_id").length && head.branch_id) {
                $("#expensehead_branch_id").val(String(head.branch_id));
            }

            $("#expenseheadModal").modal("show");
        })
        .catch(err => {
            console.error(err);
            showToastMessage("error", "Failed to load expense head data!");
        })
        .finally(() => {
            myhideLoader();
        });
});

$(document).on("change", "#toggleAllBranchHeads", function () {
    getAllExpenseHeads();
});

$(document).on("click", "#btnOpenSystemHeadMapping", function () {
    const defBid = $("#sysMapBranchSelect").attr("data-default-branch") || 0;
    $("#sysMapBranchSelect").val(String(defBid));
    loadSystemHeadMappings(defBid, true);
});

$(document).on("change", "#sysMapBranchSelect", function () {
    loadSystemHeadMappings($(this).val(), false);
});

$(document).on("click", "#btnSaveSystemHeadMappings", function () {
    const $btn = $(this);
    const branchId = parseInt($("#sysMapBranchSelect").val() || "0", 10);
    const mappings = {};
    $(".sys-head-map-select").each(function () {
        mappings[$(this).data("role")] = $(this).val() || null;
    });
    $btn.prop("disabled", true);
    axios.post(`${baseUrl}/registrations/api/expense-head-mappings`, {
        branch_id: branchId,
        mappings: mappings
    })
    .then(res => {
        showToastMessage("success", res.data?.message || "Mappings saved!");
        $("#systemHeadMappingModal").modal("hide");
        return loadSystemHeadMappings(branchId, false).then(() => getAllExpenseHeads());
    })
    .catch(err => {
        showToastMessage("error", err.response?.data?.error || "Failed to save mappings");
    })
    .finally(() => {
        $btn.prop("disabled", false);
    });
});

// Load expense heads on page ready
$(document).ready(function () {
    loadSystemHeadMappings().finally(() => {
        getAllExpenseHeads();
    });
});
