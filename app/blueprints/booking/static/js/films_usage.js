$(document).ready(function () {
    if (typeof window.myshowLoader !== "function") window.myshowLoader = function () { };
    if (typeof window.myhideLoader !== "function") window.myhideLoader = function () { };
    if (typeof window.showToastMessage !== "function") window.showToastMessage = function (type, msg) { console[type === "error" ? "error" : "log"](msg); };

    let auditTable = null;

    (function initDates() {
        const fromEl = $("#from_date");
        const toEl = $("#to_date");
        if (!fromEl.val() || !toEl.val()) {
            let today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
            let prior = new Date(today); prior.setDate(today.getDate() - 30);
            fromEl.val(formatDate(prior));
            toEl.val(formatDate(today));
        }
    })();

    loadAuditData();

    $(".range-btn").on("click", function () {
        const range = $(this).data("range");
        const today = typeof getGlobalLabDateObj === "function" ? getGlobalLabDateObj(0) : (() => { const d = new Date(); if (d.getHours() < 8) d.setDate(d.getDate() - 1); return d; })();
        let fromDate, toDate;
        if (range === "today") fromDate = toDate = formatDate(today);
        else {
            toDate = formatDate(today);
            let d = new Date(today);
            d.setDate(today.getDate() - parseInt(range));
            fromDate = formatDate(d);
        }
        $("#from_date").val(fromDate);
        $("#to_date").val(toDate);
        loadAuditData();
    });

    $("#searchBtn").on("click", function () {
        loadAuditData();
    });

    function loadAuditData() {
        myshowLoader();
        const from_date = $("#from_date").val();
        const to_date = $("#to_date").val();

        axios.get(baseUrl + "/booking/films-audit/data", { params: { from_date, to_date } })
            .then((res) => {
                const rows = (res.data && Array.isArray(res.data.data)) ? res.data.data : [];
                renderAuditTable(rows);
            })
            .catch((err) => {
                console.error("Failed to load audit data:", err);
                showToastMessage("error", "Failed to load audit data");
                renderAuditTable([]);
            })
            .finally(() => myhideLoader());
    }

    function renderAuditTable(data) {
        if (auditTable) {
            auditTable.clear().rows.add(data).draw();
            auditTable.columns.adjust();
            return;
        }

        auditTable = $("#testReg_table").DataTable({
            data: data,
            responsive: false,
            paging: false,
            scrollY: "62vh",
            scrollX: true,
            scrollCollapse: true,
            deferRender: true,
            autoWidth: false,
            order: [[0, "desc"]],
            columns: [
                {
                    data: "booking_id",
                    orderable: true,
                    type: "num",
                    defaultContent: "",
                    render: function (val, type, row) {
                        const disp = row.display_booking_id || val || "";
                        if (type === "sort" || type === "type") return parseInt(disp, 10) || 0;
                        if (type === "filter") return `#${disp} ${row.patient_name || ""}`.trim();
                        if (type !== "display") return disp;
                        const trTag = row.is_transferred_in ? ` <span class="badge bg-info-subtle text-info-emphasis border border-info-subtle" style="font-size:0.62rem;">Transferred</span>` : "";
                        const pt = row.patient_name ? `<div class="text-muted" style="font-size:0.74rem;">${row.patient_name}</div>` : "";
                        return `<span class="fw-bold">#${disp || "—"}</span>${trTag}${pt}`;
                    }
                },
                {
                    data: "booked_by",
                    orderable: false,
                    defaultContent: "—",
                    render: function (val, type) {
                        if (type !== "display") return val || "—";
                        return `<span class="fw-semibold text-dark"><i class="bi bi-person me-1 text-muted"></i>${val || "—"}</span>`;
                    }
                },
                { data: "films_required", orderable: false, defaultContent: "" },
                { data: "films_used", orderable: false, defaultContent: "" },
                {
                    data: "usage_type",
                    orderable: false,
                    defaultContent: "",
                    render: function (val, type, row) {
                        if (type !== "display") {
                            return (val || "") + (row.edited_by_technician ? " (Edited by Technician)" : "");
                        }
                        let badgeHtml = `<span class="fw-semibold">${val || "—"}</span>`;
                        if (row.edited_by_technician) {
                            const tip = row.edited_by_name ? `Edited by Technician: ${row.edited_by_name}` : "Edited by Technician";
                            badgeHtml += `<div><span class="badge-tech-edit" title="${tip}"><i class="bi bi-wrench-adjustable me-1"></i>Edited by Technician</span></div>`;
                        } else if (row.is_edited && row.edited_by_name) {
                            badgeHtml += `<div><span class="badge bg-light text-secondary border mt-1" style="font-size:0.68rem;">Edited by ${row.edited_by_name}</span></div>`;
                        }
                        return badgeHtml;
                    }
                },
                { data: "reason", orderable: false, defaultContent: "" },
                { data: "used_by", orderable: false, defaultContent: "" },
                {
                    data: "used_at",
                    orderable: false,
                    defaultContent: "",
                    render: function (val, type, row) {
                        if (type === "sort" || type === "type") return row.used_at_sort || val || "";
                        return `<span class="font-monospace small">${val || "—"}</span>`;
                    }
                },
                {
                    data: "tech_attended",
                    orderable: false,
                    defaultContent: "",
                    render: function (val, type, row) {
                        const isAttended = Boolean(row.tech_attended);
                        const techName = row.attended_by_name || "Technician";
                        const attendedAt = row.attended_at || "";
                        if (type !== "display") {
                            if (!isAttended) return "Pending";
                            return `Attended - ${techName}${attendedAt ? " (" + attendedAt + ")" : ""}`;
                        }
                        if (!isAttended) {
                            return `<span class="badge-tech-pending">Pending</span>`;
                        }
                        const safeName = String(techName).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
                        const safeTime = String(attendedAt).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
                        return `
                            <div class="d-flex flex-column align-items-start gap-1">
                                <span class="badge-tech-attended"><i class="bi bi-check-circle-fill"></i>Attended</span>
                                <div class="fw-semibold text-dark" style="font-size:0.78rem;"><i class="bi bi-person-check me-1 text-success"></i>${safeName}</div>
                                ${safeTime ? `<div class="text-muted font-monospace" style="font-size:0.72rem;"><i class="bi bi-clock me-1"></i>${safeTime}</div>` : ""}
                            </div>
                        `;
                    }
                }
            ],
            dom: 'Bfrtip',
            buttons: [
                {
                    extend: 'excelHtml5',
                    text: '<i class="bi bi-file-earmark-excel"></i> Download Excel',
                    className: 'btn btn-success',
                    title: 'Films Usage Logs',
                    filename: function () {
                        const d = new Date();
                        return 'Films_Usage_Logs_' + d.toISOString().slice(0, 10);
                    },
                    exportOptions: { columns: ':visible' }
                },
                {
                    extend: 'pdfHtml5',
                    text: '<i class="bi bi-file-earmark-pdf"></i> Download PDF',
                    className: 'btn btn-danger',
                    title: 'Films Usage Logs',
                    filename: function () {
                        const d = new Date();
                        return 'Films_Usage_Logs_' + d.toISOString().slice(0, 10);
                    },
                    orientation: 'landscape',
                    pageSize: 'A4',
                    exportOptions: { columns: ':visible' },
                    customize: function (doc) {
                        if (doc.content && doc.content[1] && doc.content[1].table) {
                            doc.content[1].table.widths = Array(doc.content[1].table.body[0].length).fill('*');
                            doc.styles.tableBodyEven.fontSize = 9;
                            doc.styles.tableBodyOdd.fontSize = 9;
                            doc.styles.tableHeader.fontSize = 10;
                        }
                    }
                }
            ]
            ,
            language: { emptyTable: "No records to display" },
            columnDefs: [{ targets: "_all", defaultContent: "" }]
        });

        try {
            const btnContainer = auditTable.buttons().container();
            if (btnContainer && $("#exportButtons").children().length === 0) {
                $(btnContainer).addClass('ms-2').appendTo('#exportButtons');
            }
        } catch (err) {
            console.warn("Could not move DataTable buttons to custom container", err);
        }
        auditTable.columns.adjust();
    }

    function formatDate(dateObj) {
        const d = new Date(dateObj);
        const month = ("0" + (d.getMonth() + 1)).slice(-2);
        const day = ("0" + d.getDate()).slice(-2);
        return d.getFullYear() + "-" + month + "-" + day;
    }
});
