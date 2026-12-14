let baseUrl = new URL(window.location.href);
baseUrl = `${baseUrl.protocol}//${baseUrl.hostname}:${baseUrl.port}`;

/**
 * Global UI Helper Functions
 */
function myshowLoader() {
    $("#loader").show();
}
    
function myhideLoader() {
    $("#loader").hide();
}

/**
 * Global UI Helper Functions
 */

// --- NEW GLOBAL LAB DATE HELPER ---
function getGlobalLabDateObj(offsetDays = 0) {
    let targetDate = new Date();
    // Apply Lab Day Rule (08:00 AM -> 04:00 AM+1): Before 8:00 AM belongs to previous Lab Day
    if (targetDate.getHours() < 8) {
        targetDate.setDate(targetDate.getDate() - 1);
    }
    if (offsetDays !== 0) {
        targetDate.setDate(targetDate.getDate() + offsetDays);
    }
    return targetDate;
}

function formatLocalYMD(d) {
    const year = d.getFullYear();
    const month = String(d.getMonth() + 1).padStart(2, '0');
    const day = String(d.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
}

function getGlobalLabDate(offsetDays = 0) {
    return formatLocalYMD(getGlobalLabDateObj(offsetDays));
}

function getGlobalLabMonthStart() {
    const d = getGlobalLabDateObj(0);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`;
}
function showToastMessage(type, text) {
    switch (type) {
        case 'success':
            toastr.success(text);
            break;
        case 'info':
            toastr.info(text);
            break;
        case 'error':
            toastr.error(text);
            break;
        case 'warning':
            toastr.warning(text);
            break;
        default:
            console.error('Invalid toast type');
            break;
    }
}

function formatDateOnly(dateString) {
    const date = new Date(dateString);
    return date.toLocaleDateString('en-GB', {
        day: '2-digit',
        month: 'short',
        year: 'numeric'
    });
}

/** * Admin Branch Switching Logic
 * Resolves 404 error and adds UI validation
 */
$(document).ready(function () {
    const branchSwitcher = document.getElementById('globalBranchSwitcher');

    // Only proceed if the switcher element exists and user is admin
    if (branchSwitcher && typeof userRole !== 'undefined' && userRole === 'admin') {
        
        const glassMenu = document.getElementById('glassBranchMenu');
        const glassLabel = document.getElementById('glassBranchLabel');

        // 1. Fetch the list of branches to populate the dropdown (with retry + sessionStorage fallback)
        const renderBranchOptions = (branches) => {
            if (!Array.isArray(branches) || branches.length === 0) return false;
            branchSwitcher.innerHTML = '';
            if (glassMenu) glassMenu.innerHTML = '';
            branches.forEach(branch => {
                const isSelected = (branch.id == currentSessionBranchId);
                const option = document.createElement('option');
                option.value = branch.id;
                option.textContent = branch.name;
                if (isSelected) {
                    option.selected = true;
                    if (glassLabel) glassLabel.textContent = branch.name;
                }
                branchSwitcher.appendChild(option);

                if (glassMenu) {
                    const itemBtn = document.createElement('button');
                    itemBtn.type = 'button';
                    itemBtn.className = 'admin-glass-branch-item' + (isSelected ? ' is-active' : '');
                    itemBtn.innerHTML = `
                        <span class="d-inline-flex align-items-center gap-2 text-truncate">
                            <i class="bi bi-building${isSelected ? '-fill' : ''}"></i>
                            <span class="text-truncate">${branch.name}</span>
                        </span>
                        ${isSelected ? '<i class="bi bi-check2-circle"></i>' : ''}
                    `;
                    itemBtn.addEventListener('click', () => {
                        if (String(branch.id) === String(currentSessionBranchId)) return;
                        branchSwitcher.value = branch.id;
                        branchSwitcher.dispatchEvent(new Event('change'));
                    });
                    glassMenu.appendChild(itemBtn);
                }
            });
            return true;
        };

        const fetchBranchesWithRetry = async () => {
            const delays = [0, 600, 1200];
            let lastErr = null;
            for (let i = 0; i < delays.length; i++) {
                if (delays[i] > 0) await new Promise(r => setTimeout(r, delays[i]));
                try {
                    const res = await fetch(`${baseUrl}/admin/branch/list`);
                    if (!res.ok) throw new Error('Failed to load branches (' + res.status + ')');
                    const branches = await res.json();
                    if (renderBranchOptions(branches)) {
                        try { sessionStorage.setItem('tmc_branches_cache', JSON.stringify(branches)); } catch (e) {}
                        return;
                    }
                } catch (err) {
                    lastErr = err;
                }
            }
            try {
                const cached = JSON.parse(sessionStorage.getItem('tmc_branches_cache') || 'null');
                if (renderBranchOptions(cached)) return;
            } catch (e) {}
            console.error("Error fetching branch list:", lastErr);
            showToastMessage('error', 'Could not load branches.');
        };
        fetchBranchesWithRetry();

        // 2. Event listener for changing the branch context
        branchSwitcher.addEventListener('change', function () {
            const selectedBranchId = this.value;

            // Validation: Don't trigger if the ID is empty or same as current
            if (!selectedBranchId || selectedBranchId == currentSessionBranchId) return;

            // UI Enhancement: Confirmation Dialog
            Swal.fire({
                title: 'Switch Branch?',
                text: "The page will reload to show data for the selected branch.",
                icon: 'question',
                showCancelButton: true,
                confirmButtonColor: '#3085d6',
                cancelButtonColor: '#d33',
                confirmButtonText: 'Yes, Switch'
            }).then((result) => {
                if (result.isConfirmed) {
                    myshowLoader();

                    // POST to the admin blueprint route
                    fetch(`${baseUrl}/admin/switch-branch`, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/json',
                        },
                        body: JSON.stringify({ branch_id: selectedBranchId })
                    })
                    .then(res => {
                        if (res.ok) {
                            // Reload to apply the new session context
                            window.location.reload();
                        } else {
                            throw new Error('Switch failed');
                        }
                    })
                    .catch(err => {
                        console.error("Error during branch switch:", err);
                        showToastMessage('error', 'An error occurred while switching branches.');
                        myhideLoader();
                        // Reset dropdown to previous value on failure
                        branchSwitcher.value = currentSessionBranchId;
                    });
                } else {
                    // Reset dropdown if user cancels the switch
                    branchSwitcher.value = currentSessionBranchId;
                }
            });
        });
    }

    // Global Approvals badge in Admin top masthead (irrespective of branch)
    const globalApprBadge = document.getElementById('globalApprovalsBadge');
    window.refreshGlobalApprovalsBadge = function (preloadedCount) {
        if (!globalApprBadge) return;
        const applyBadge = function (total, breakdown) {
            const n = Number(total || 0);
            if (n > 0) {
                globalApprBadge.textContent = n;
                globalApprBadge.classList.remove('d-none');
                const btn = document.getElementById('globalAdminApprovalsBtn');
                if (btn && breakdown) {
                    btn.title = `Global Approvals (All Branches): ${breakdown.refund_requests || 0} Refunds, ${breakdown.inventory_out || 0} Inventory, ${breakdown.settlements || 0} Settlements`;
                }
            } else {
                globalApprBadge.classList.add('d-none');
            }
        };
        if (typeof preloadedCount === 'number') {
            applyBadge(preloadedCount);
            return;
        }
        fetch(`${baseUrl}/admin/api/approvals/pending-count`)
            .then(r => r.ok ? r.json() : null)
            .then(d => { if (d) applyBadge(d.total, d); })
            .catch(() => {});
    };

    if (globalApprBadge && typeof userRole !== 'undefined' && userRole === 'admin') {
        // On Admin Dashboard, dashboard summary already includes global pending_approvals so we skip duplicate RTT
        if (!document.getElementById('cmdApprovalsBadge')) {
            window.refreshGlobalApprovalsBadge();
        }
    }
});


/**
 * =============================================================
 * STAFF SHIFT MANAGEMENT LOGIC
 * =============================================================
 */
$(document).ready(function () {
    
    // Live Clock - Run whenever #liveClock is present (Staff & Technician)
    if ($('#liveClock').length) {
        initLiveClock();
    }

    // Shift Logic - Execute for staff and technician roles
    if (typeof userRole !== 'undefined' && (userRole === 'staff' || userRole === 'techician')) {
        fetchShiftStatus();
    }

    let shiftTimerInterval = null;

    // 1. Live Current Time Clock
    function initLiveClock() {
        const tick = () => {
            const now = new Date();
            $('#liveClock').text(now.toLocaleTimeString('en-US', { hour12: true, hour: '2-digit', minute: '2-digit', second: '2-digit' }));
            $('#liveDate').text(now.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' }));
        };
        tick();
        setInterval(tick, 1000);
    }

    // 2. Fetch True Shift Status from Server
    function fetchShiftStatus() {
        axios.get(`${baseUrl}/users/shift/status`)
            .then(res => {
                $('#shiftLoader').addClass('d-none');
                if (res.data.is_active) {
                    renderActiveShift(res.data.start_time);
                } else {
                    renderInactiveShift();
                }
            })
            .catch(err => {
                console.error("Error loading shift status", err);
                $('#shiftLoader').html('<span class="text-danger small fw-bold">Sync Error</span>');
            });
    }

    // 3. UI State: Shift Active
    function renderActiveShift(startTimeUtcStr) {
        $('#btnStartShift').addClass('d-none');
        $('#btnEndShift').removeClass('d-none');
        $('#shiftTimerBadge').removeClass('d-none').addClass('d-flex');

        // Automatically converts UTC DB string to User's Local Browser Time
        const startTime = new Date(startTimeUtcStr);

        clearInterval(shiftTimerInterval);
        shiftTimerInterval = setInterval(() => {
            const now = new Date();
            const diffMs = now - startTime;
            
            if (diffMs < 0) return; // Guard clause for clock sync differences

            const h = String(Math.floor(diffMs / 3600000)).padStart(2, '0');
            const m = String(Math.floor((diffMs % 3600000) / 60000)).padStart(2, '0');
            const s = String(Math.floor((diffMs % 60000) / 1000)).padStart(2, '0');

            $('#shiftTimer').text(`${h}:${m}:${s}`);
        }, 1000);
    }

    // 4. UI State: Shift Inactive
    function renderInactiveShift() {
        clearInterval(shiftTimerInterval);
        $('#shiftTimerBadge').removeClass('d-flex').addClass('d-none');
        $('#btnEndShift').addClass('d-none');
        $('#btnStartShift').removeClass('d-none');
    }

    // 5. Start Shift Action (always requires account password)
    $('#btnStartShift').on('click', function () {
        Swal.fire({
            title: 'Confirm Password to Start Shift',
            text: "Enter your account password to start a new shift session.",
            icon: 'info',
            input: 'password',
            inputPlaceholder: 'Enter your account password',
            inputAttributes: {
                autocomplete: 'current-password',
                autocapitalize: 'off',
                autocorrect: 'off'
            },
            inputValidator: (value) => {
                if (!value) return 'Password is required to start your shift.';
            },
            showCancelButton: true,
            confirmButtonColor: '#0d6efd',
            cancelButtonColor: '#6c757d',
            confirmButtonText: '<i class="bi bi-play-circle"></i> Verify & Start Shift'
        }).then((result) => {
            if (result.isConfirmed) {
                myshowLoader();
                axios.post(`${baseUrl}/users/shift/start`, { password: result.value })
                    .then(res => {
                        myhideLoader();
                        showToastMessage('success', 'Shift started successfully.');
                        renderActiveShift(res.data.start_time);
                    })
                    .catch(err => {
                        myhideLoader();
                        showToastMessage('error', err.response?.data?.error || 'Failed to start shift.');
                    });
            }
        });
    });

    // 6. End Shift Action (closes shift and signs out counter PC)
    $('#btnEndShift').on('click', function () {
        Swal.fire({
            title: 'End your shift?',
            text: "This will close your current session, stop the timer, and sign you out.",
            icon: 'warning',
            showCancelButton: true,
            confirmButtonColor: '#dc3545',
            cancelButtonColor: '#6c757d',
            confirmButtonText: '<i class="bi bi-stop-circle"></i> Yes, End Shift'
        }).then((result) => {
            if (result.isConfirmed) {
                myshowLoader();
                axios.post(`${baseUrl}/users/shift/end`)
                    .then(() => {
                        myhideLoader();
                        showToastMessage('success', 'Shift ended. Signing out...');
                        setTimeout(() => {
                            window.location.href = `${baseUrl}/logout`;
                        }, 350);
                    })
                    .catch(err => {
                        myhideLoader();
                        showToastMessage('error', err.response?.data?.error || 'Failed to end shift.');
                    });
            }
        });
    });

    // Global Axios interceptor for shift gate
    if (typeof axios !== 'undefined') {
        axios.interceptors.response.use(res => res, err => {
            if (err.response && err.response.status === 403 && err.response.data?.error === "shift_required") {
                alert("Please start your shift");
            }
            return Promise.reject(err);
        });
    }
});

/**
 * =============================================================
 * DARK MODE CONTROLLER
 * =============================================================
 */
function applyTheme(theme) {
    if (typeof userRole !== 'undefined' && userRole === 'techician') {
        document.documentElement.setAttribute('data-bs-theme', 'light');
        return;
    }
    document.documentElement.setAttribute('data-bs-theme', theme);
    localStorage.setItem('tmc_theme', theme);

    const icon = document.getElementById('themeToggleIcon');
    const text = document.getElementById('themeToggleText');
    const sub = document.getElementById('themeToggleSub');
    const pill = document.getElementById('themeSwitchPill');

    if (theme === 'dark') {
        if (icon) icon.className = 'bi bi-sun theme-subtle-icon';
        if (text) text.textContent = 'Dark Mode';
        if (sub) sub.textContent = 'Tap for light';
        if (pill) pill.classList.add('active');
    } else {
        if (icon) icon.className = 'bi bi-moon theme-subtle-icon';
        if (text) text.textContent = 'Dark Mode';
        if (sub) sub.textContent = 'Tap for dark';
        if (pill) pill.classList.remove('active');
    }
}

$(document).ready(function () {
    // 1. Sync button UI on initial page load based on active theme
    const activeTheme = localStorage.getItem('tmc_theme') || 'light';
    applyTheme(activeTheme);

    // 2. Click handler for sidebar toggle button
    $(document).on('click', '#btnThemeToggle', function (e) {
        e.preventDefault();
        const current = document.documentElement.getAttribute('data-bs-theme') || 'light';
        const nextTheme = current === 'dark' ? 'light' : 'dark';
        applyTheme(nextTheme);
    });
});

/**
 * =============================================================
 * GLOBAL INCOMING TRANSFER NOTIFICATIONS
 * - View Bookings page: persistent top banner until "Got it"
 * - Any other page: 10-second top-right notification card
 * =============================================================
 */
(function () {
    function getScopeSuffix() {
        const uid = (typeof currentSessionUserId !== 'undefined' && currentSessionUserId) ? currentSessionUserId : '0';
        const bid = (typeof currentSessionBranchId !== 'undefined' && currentSessionBranchId) ? currentSessionBranchId : '0';
        return `u${uid}_b${bid}`;
    }

    function readIdSet(key) {
        try {
            const arr = JSON.parse(localStorage.getItem(key) || '[]');
            return new Set((Array.isArray(arr) ? arr : []).map(String));
        } catch (e) {
            return new Set();
        }
    }

    function writeIdSet(key, setObj) {
        try {
            const arr = Array.from(setObj).slice(-150);
            localStorage.setItem(key, JSON.stringify(arr));
        } catch (e) {}
    }

    window.getIncomingTransferAckSet = function () {
        return readIdSet(`tmc_ack_transfer_in_${getScopeSuffix()}`);
    };

    window.ackIncomingTransfer = function (transferId) {
        const ackKey = `tmc_ack_transfer_in_${getScopeSuffix()}`;
        const s = readIdSet(ackKey);
        s.add(String(transferId));
        writeIdSet(ackKey, s);
        window.markIncomingTransferToastSeen(transferId);
    };

    window.getIncomingTransferToastSeenSet = function () {
        return readIdSet(`tmc_toast_seen_transfer_in_${getScopeSuffix()}`);
    };

    window.markIncomingTransferToastSeen = function (transferId) {
        const toastKey = `tmc_toast_seen_transfer_in_${getScopeSuffix()}`;
        const s = readIdSet(toastKey);
        s.add(String(transferId));
        writeIdSet(toastKey, s);
    };

    function escGlobal(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function showGlobalTransferToast(item) {
        const $stack = $('#globalTransferToastStack');
        if (!$stack.length) return;
        if ($stack.find(`[data-gtt-id="${item.id}"]`).length) return;

        const duePill = item.has_due
            ? `<span class="badge bg-danger text-white px-2 py-1 fw-bold" style="font-size:0.76rem;"><i class="bi bi-exclamation-circle-fill me-1"></i>Due Pending: Rs. ${Number(item.due_amount || 0).toLocaleString()}</span>`
            : `<span class="badge bg-success text-white px-2 py-1 fw-bold" style="font-size:0.76rem;"><i class="bi bi-check-circle-fill me-1"></i>Dues Cleared</span>`;

        const dispId = item.display_booking_id || item.old_booking_id || item.new_booking_id;
        const targetUrl = `${baseUrl}/booking/appointments-transfers?tab=Transferred&highlight=${item.new_booking_id}`;

        const $card = $(`
            <div class="global-transfer-toast" data-gtt-id="${item.id}">
                <div class="gtt-header">
                    <div class="gtt-title">
                        <i class="bi bi-box-arrow-in-right fs-6"></i>
                        <span>Incoming Transfer &bull; #${dispId}</span>
                    </div>
                    <button type="button" class="gtt-close-btn" aria-label="Close">&times;</button>
                </div>
                <div class="gtt-patient">${escGlobal(item.patient_name)} <span class="text-muted fw-normal" style="font-size:0.76rem;">(${escGlobal(item.mr_no)})</span></div>
                <div class="gtt-meta">
                    <i class="bi bi-building me-1"></i>From <strong>${escGlobal(item.from_branch_name)}</strong>
                    &bull; <i class="bi bi-person me-1"></i>By <strong>${escGlobal(item.transferred_by)}</strong>
                </div>
                <div class="gtt-footer">
                    ${duePill}
                    <a href="${targetUrl}" class="small fw-semibold text-warning text-decoration-none gtt-open-transfers-link">
                        View in Appointments &amp; Transfers <i class="bi bi-arrow-right"></i>
                    </a>
                </div>
                <div class="gtt-progress"></div>
            </div>
        `);

        $stack.prepend($card);

        const dismiss = () => {
            $card.addClass('gtt-closing');
            setTimeout(() => $card.remove(), 240);
        };

        const timer = setTimeout(dismiss, 10000);
        $card.find('.gtt-close-btn').on('click', function () {
            clearTimeout(timer);
            dismiss();
        });
    }

    let knownTransferIds = new Set();
    let transferPollInitialized = false;

    function pollIncomingTransfers() {
        if (document.visibilityState === 'hidden') return;
        if (typeof currentSessionUserId === 'undefined' || !currentSessionUserId) return;
        if (typeof currentSessionBranchId === 'undefined' || !currentSessionBranchId) return;

        fetch(`${baseUrl}/booking/api/incoming-transfers/notifications`, {
            credentials: 'same-origin',
            headers: { 'Accept': 'application/json' }
        })
            .then(res => (res.ok ? res.json() : null))
            .then(data => {
                if (!data || !Array.isArray(data.items)) return;
                const items = data.items;
                window._lastIncomingTransferItems = items;

                let hasBrandNew = false;
                items.forEach(it => {
                    const sid = String(it.id);
                    if (!knownTransferIds.has(sid)) {
                        if (transferPollInitialized) hasBrandNew = true;
                        knownTransferIds.add(sid);
                    }
                });
                transferPollInitialized = true;

                const isViewBookingsPage = $('#incomingTransferBannerContainer').length > 0;
                if (isViewBookingsPage) {
                    if (typeof window.renderIncomingTransferBanners === 'function') {
                        window.renderIncomingTransferBanners(items);
                    }
                    if (hasBrandNew && typeof getAllTestBookings === 'function') {
                        getAllTestBookings();
                    }
                } else {
                    const ackSet = window.getIncomingTransferAckSet();
                    const seenSet = window.getIncomingTransferToastSeenSet();
                    // Show up to 3 unacknowledged & unseen incoming transfer notifications as 10s toasts
                    const toToast = items.filter(it => !ackSet.has(String(it.id)) && !seenSet.has(String(it.id))).slice(0, 3);
                    toToast.forEach(it => {
                        window.markIncomingTransferToastSeen(it.id);
                        showGlobalTransferToast(it);
                    });
                }
            })
            .catch(() => {
                // Silent fail on transient network / shift-gate blocks
            });
    }

    $(document).ready(function () {
        if (typeof currentSessionUserId !== 'undefined' && currentSessionUserId &&
            typeof currentSessionBranchId !== 'undefined' && currentSessionBranchId) {
            pollIncomingTransfers();
            setInterval(pollIncomingTransfers, 7000);
            document.addEventListener('visibilitychange', () => {
                if (document.visibilityState === 'visible') pollIncomingTransfers();
            });
        }
    });
})();

// =========================================================================
// GLOBAL LOW PRINTER FILMS NOTIFICATION (<= 5 FILMS) — ADMIN, STAFF, TECH
// =========================================================================
(function () {
    const ELIGIBLE_ROLES = new Set(['admin', 'staff', 'techician']);

    function escFilmH(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
    }

    function getFilmRole() {
        return (typeof userRole !== 'undefined' ? String(userRole || '') : '').toLowerCase().trim();
    }

    function getFilmActionConfig(role) {
        if (role === 'techician') {
            return {
                label: 'Scan QR to Refill',
                href: `${baseUrl}/booking/view/technician-drive`,
                isTechQr: true
            };
        }
        return {
            label: 'Films Inventory',
            href: `${baseUrl}/booking/view/films-inventory-audit`,
            isTechQr: false
        };
    }

    function handleFilmActionClick(e, cfg) {
        if (cfg.isTechQr) {
            const qrBtn = document.querySelector('[title="Scan Inventory QR Sticker with Camera"]');
            if (qrBtn) {
                e.preventDefault();
                qrBtn.click();
            }
        }
    }

    function showLowFilmToast(alertItem, role) {
        const $stack = $('#globalTransferToastStack');
        if (!$stack.length) return;
        const toastId = `film_${alertItem.branch_id}_${alertItem.balance}`;
        if ($stack.find(`[data-gft-id="${toastId}"]`).length) return;

        const isEmpty = Number(alertItem.balance) <= 0;
        const cfg = getFilmActionConfig(role);
        const balTxt = isEmpty
            ? (alertItem.balance < 0 ? `${alertItem.balance} films (Out of stock!)` : '0 films remaining — Refill urgently!')
            : `Only ${alertItem.balance} film${alertItem.balance === 1 ? '' : 's'} remaining in printer`;

        const $card = $(`
            <div class="global-transfer-toast is-film-alert ${isEmpty ? '' : 'is-low'}" data-gft-id="${toastId}">
                <div class="gtt-header">
                    <div class="gtt-title ${isEmpty ? 'text-danger' : 'text-warning-emphasis'}">
                        <i class="bi bi-exclamation-triangle-fill fs-6"></i>
                        <span>${isEmpty ? 'Printer Out of Films' : 'Low Printer Films Alert'}</span>
                    </div>
                    <button type="button" class="gtt-close-btn" aria-label="Close">&times;</button>
                </div>
                <div class="gtt-patient">${escFilmH(alertItem.branch_name)}</div>
                <div class="gtt-meta fw-semibold ${isEmpty ? 'text-danger' : 'text-warning-emphasis'}">
                    <i class="bi bi-printer-fill me-1"></i>${escFilmH(balTxt)}
                </div>
                <div class="gtt-footer">
                    <span class="badge ${isEmpty ? 'bg-danger' : 'bg-warning text-dark'} px-2 py-1" style="font-size:0.72rem;">
                        ${alertItem.balance} film${Math.abs(alertItem.balance) === 1 ? '' : 's'} left
                    </span>
                    <a href="${cfg.href}" class="small fw-semibold ${isEmpty ? 'text-danger' : 'text-warning-emphasis'} text-decoration-none gft-action-link">
                        ${escFilmH(cfg.label)} <i class="bi bi-arrow-right"></i>
                    </a>
                </div>
                <div class="gtt-progress"></div>
            </div>
        `);

        $stack.prepend($card);

        const dismiss = () => {
            $card.addClass('gtt-closing');
            setTimeout(() => $card.remove(), 240);
        };

        const timer = setTimeout(dismiss, 12000);
        $card.find('.gtt-close-btn').on('click', function () {
            clearTimeout(timer);
            dismiss();
        });
        $card.find('.gft-action-link').on('click', function (e) {
            handleFilmActionClick(e, cfg);
        });
    }

    function renderLowFilmBanner(alerts, role) {
        const $wrap = $('#globalLowFilmNavWrap');
        const $pill = $('#globalLowFilmPill');
        const $txt = $('#globalLowFilmPillText');
        if (!$wrap.length || !$pill.length) return;

        if (!alerts || !alerts.length) {
            $wrap.addClass('d-none');
            return;
        }

        const anyEmpty = alerts.some(a => Number(a.balance) <= 0);
        const cfg = getFilmActionConfig(role);

        const tooltipText = alerts.map(a => {
            const bShort = a.branch_name.replace(/\s*Branch$/i, '');
            return `${bShort}: ${a.balance <= 0 ? `${a.balance} (Out of stock)` : `${a.balance} left`}`;
        }).join(' | ');

        let labelText = '';
        if (alerts.length > 1) {
            labelText = anyEmpty ? `Films Out (${alerts.length})` : `Low Films (${alerts.length})`;
        } else {
            const b = Number(alerts[0].balance);
            labelText = b <= 0 ? 'Out of Films' : `${b} Film${b === 1 ? '' : 's'} Left`;
        }

        $txt.text(labelText);
        $pill
            .toggleClass('is-low', !anyEmpty)
            .attr('href', cfg.href)
            .attr('title', `${tooltipText} — Click to ${cfg.label}`)
            .off('click.lowFilm')
            .on('click.lowFilm', function (e) {
                handleFilmActionClick(e, cfg);
            });
        $wrap.removeClass('d-none');
    }

    function pollLowFilmAlerts() {
        if (document.visibilityState === 'hidden') return;
        const role = getFilmRole();
        if (!ELIGIBLE_ROLES.has(role)) return;
        if (typeof currentSessionUserId === 'undefined' || !currentSessionUserId) return;

        fetch(`${baseUrl}/booking/api/films/low-balance-alert`, {
            credentials: 'same-origin',
            headers: { 'Accept': 'application/json' }
        })
            .then(res => (res.ok ? res.json() : null))
            .then(data => {
                if (!data || !Array.isArray(data.alerts)) return;
                const alerts = data.alerts;
                renderLowFilmBanner(alerts, role);

                // Pop floating toast once per branch_id:balance state_token in this session
                const seenKey = `tmc_low_film_toast_seen_${currentSessionUserId}`;
                let seenTokens = [];
                try {
                    seenTokens = JSON.parse(sessionStorage.getItem(seenKey) || '[]');
                    if (!Array.isArray(seenTokens)) seenTokens = [];
                } catch (e) {
                    seenTokens = [];
                }
                const seenSet = new Set(seenTokens);
                let changed = false;

                alerts.forEach(a => {
                    if (!seenSet.has(a.state_token)) {
                        seenSet.add(a.state_token);
                        changed = true;
                        showLowFilmToast(a, role);
                    }
                });

                if (changed) {
                    try {
                        sessionStorage.setItem(seenKey, JSON.stringify(Array.from(seenSet).slice(-50)));
                    } catch (e) {}
                }
            })
            .catch(() => {
                // Silent fail on transient network / shift-gate blocks
            });
    }

    window.refreshLowFilmAlerts = pollLowFilmAlerts;

    $(document).ready(function () {
        const role = getFilmRole();
        if (ELIGIBLE_ROLES.has(role) && typeof currentSessionUserId !== 'undefined' && currentSessionUserId) {
            pollLowFilmAlerts();
            setInterval(pollLowFilmAlerts, 30000);
            document.addEventListener('visibilitychange', () => {
                if (document.visibilityState === 'visible') pollLowFilmAlerts();
            });
        }
    });
})();

/**
 * =============================================================
 * ADMIN GLOBAL OMNI-SEARCH (MASTHEAD, ALL BRANCHES) + ?q= DEEP-LINK
 * =============================================================
 */
(function () {
    const BADGE_CLASSES = {
        primary: 'bg-primary text-white',
        danger: 'bg-danger text-white',
        warning: 'bg-warning text-dark',
        success: 'bg-success text-white',
        info: 'bg-info text-dark',
        dark: 'bg-dark text-white',
        secondary: 'bg-secondary text-white'
    };

    function escSearch(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function applyUniversalQueryDeepLink() {
        const params = new URLSearchParams(window.location.search);
        const q = (params.get('q') || '').trim();
        if (!q) return;

        // 1. Payroll Employee Directory (#empSearchInput)
        const $empInput = $('#empSearchInput');
        if ($empInput.length) {
            const $dirTab = $('.pr-tab-pill[data-tab="directory"]');
            if ($dirTab.length) $dirTab.trigger('click');
            setTimeout(() => {
                $empInput.val(q).trigger('input');
            }, 250);
            return;
        }

        // 2. Inventory Units (#filterUnitSearch + #btnApplyUnitFilters)
        const $invInput = $('#filterUnitSearch');
        if ($invInput.length) {
            $invInput.val(q);
            setTimeout(() => {
                $('#btnApplyUnitFilters').trigger('click');
            }, 350);
            return;
        }

        // 3. DataTables pages (Users, Referred Doctors/Agents, Tests Catalog)
        let attempts = 0;
        const dtTimer = setInterval(() => {
            attempts++;
            const $dtFilter = $('.dataTables_filter input').first();
            if ($dtFilter.length) {
                clearInterval(dtTimer);
                $dtFilter.val(q).trigger('input').trigger('keyup');
            } else if (attempts >= 12) {
                clearInterval(dtTimer);
            }
        }, 200);
    }

    $(document).ready(function () {
        applyUniversalQueryDeepLink();

        const $wrap = $('#adminGlobalSearchWrap');
        const $input = $('#adminGlobalSearchInput');
        const $clear = $('#adminGlobalSearchClear');
        const $dd = $('#adminGlobalSearchDropdown');
        if (!$input.length || !$dd.length) return;

        let debounceTimer = null;
        let activeAbort = null;
        let flatItems = [];
        let activeIdx = -1;
        let lastQuery = '';

        function setDropdownVisible(show) {
            $dd.toggleClass('d-none', !show);
        }

        function setActiveIndex(idx) {
            const $items = $dd.find('.ags-item');
            $items.removeClass('is-active');
            if (!$items.length) {
                activeIdx = -1;
                return;
            }
            if (idx < 0) idx = $items.length - 1;
            if (idx >= $items.length) idx = 0;
            activeIdx = idx;
            const $el = $items.eq(activeIdx).addClass('is-active');
            if ($el.length && $el[0].scrollIntoView) {
                $el[0].scrollIntoView({ block: 'nearest' });
            }
        }

        function navigateToUrl(url) {
            if (!url) return;
            window.location.href = (typeof baseUrl !== 'undefined' ? baseUrl : '') + url;
        }

        function renderResults(data) {
            const groups = (data && Array.isArray(data.groups)) ? data.groups : [];
            flatItems = [];
            activeIdx = -1;

            if (!groups.length) {
                $dd.html(`<div class="ags-empty"><i class="bi bi-search me-1"></i>No matching records for "<strong>${escSearch(data.query || lastQuery)}</strong>"</div>`);
                setDropdownVisible(true);
                return;
            }

            let html = '';
            groups.forEach(g => {
                const items = Array.isArray(g.items) ? g.items : [];
                if (!items.length) return;
                html += `<div class="ags-group-hdr"><span><i class="bi ${escSearch(g.icon || 'bi-dot')} me-1"></i>${escSearch(g.label)}</span><span>${items.length}</span></div>`;
                items.forEach(it => {
                    const idx = flatItems.length;
                    flatItems.push(it);
                    const bCls = BADGE_CLASSES[it.badge_cls] || 'bg-secondary text-white';
                    html += `
                        <a href="${escSearch((typeof baseUrl !== 'undefined' ? baseUrl : '') + (it.url || '#'))}"
                           class="ags-item" data-ags-idx="${idx}" role="option">
                            <div class="ags-item-left">
                                <span class="ags-badge ${bCls}">${escSearch(it.badge || '')}</span>
                                <div class="min-w-0 flex-grow-1">
                                    <div class="ags-title">${escSearch(it.title || '')}</div>
                                    <div class="ags-sub">${escSearch(it.subtitle || '')}</div>
                                </div>
                            </div>
                            <div class="ags-item-right">
                                <span class="ags-branch-pill">${escSearch(it.branch || 'All')}</span>
                                <span class="ags-meta">${escSearch(it.meta || '')}</span>
                            </div>
                        </a>
                    `;
                });
            });

            html += `<div class="ags-footer"><span>${Number(data.total || flatItems.length)} match${flatItems.length === 1 ? '' : 'es'} across all branches</span><span>&uarr;&darr; Navigate &bull; Enter Open &bull; Esc Close</span></div>`;
            $dd.html(html);
            setDropdownVisible(true);
            if (flatItems.length > 0) setActiveIndex(0);
        }

        function runSearch(q) {
            const cleanQ = q.trim();
            lastQuery = cleanQ;
            if (!cleanQ) {
                if (activeAbort) activeAbort.abort();
                flatItems = [];
                setDropdownVisible(false);
                return;
            }

            if (activeAbort) activeAbort.abort();
            activeAbort = new AbortController();

            $dd.html('<div class="ags-loading"><span class="spinner-border spinner-border-sm me-2"></span>Searching across all branches...</div>');
            setDropdownVisible(true);

            const prefix = (typeof baseUrl !== 'undefined' ? baseUrl : '');
            fetch(`${prefix}/admin/api/global-search?q=${encodeURIComponent(cleanQ)}`, {
                credentials: 'same-origin',
                headers: { 'Accept': 'application/json' },
                signal: activeAbort.signal
            })
                .then(res => (res.ok ? res.json() : Promise.reject(new Error('Search failed'))))
                .then(data => renderResults(data))
                .catch(err => {
                    if (err && err.name === 'AbortError') return;
                    $dd.html('<div class="ags-empty text-danger">Unable to search right now.</div>');
                    setDropdownVisible(true);
                });
        }

        $input.on('input', function () {
            const val = $(this).val() || '';
            const hasVal = val.trim().length > 0;
            $wrap.toggleClass('has-text', hasVal);
            $clear.toggleClass('d-none', !hasVal);
            clearTimeout(debounceTimer);
            if (!hasVal) {
                if (activeAbort) activeAbort.abort();
                flatItems = [];
                setDropdownVisible(false);
                return;
            }
            debounceTimer = setTimeout(() => runSearch(val), 220);
        });

        $input.on('focus', function () {
            if (($(this).val() || '').trim().length > 0 && flatItems.length > 0) {
                setDropdownVisible(true);
            }
        });

        $clear.on('click', function () {
            $input.val('').trigger('input').focus();
        });

        $input.on('keydown', function (e) {
            if (e.key === 'ArrowDown') {
                if (!flatItems.length) return;
                e.preventDefault();
                setActiveIndex(activeIdx + 1);
            } else if (e.key === 'ArrowUp') {
                if (!flatItems.length) return;
                e.preventDefault();
                setActiveIndex(activeIdx - 1);
            } else if (e.key === 'Escape') {
                setDropdownVisible(false);
                $input.blur();
            } else if (e.key === 'Enter') {
                e.preventDefault();
                const cleanQ = ($input.val() || '').trim();
                if (!cleanQ) return;
                if (activeIdx >= 0 && flatItems[activeIdx]) {
                    navigateToUrl(flatItems[activeIdx].url);
                } else if (flatItems.length > 0) {
                    navigateToUrl(flatItems[0].url);
                } else {
                    navigateToUrl(`/booking/case-statuses?q=${encodeURIComponent(cleanQ)}`);
                }
            }
        });

        $dd.on('mouseenter', '.ags-item', function () {
            const idx = Number($(this).data('ags-idx'));
            if (!Number.isNaN(idx)) setActiveIndex(idx);
        });

        $(document).on('click', function (e) {
            if (!$wrap[0].contains(e.target)) {
                setDropdownVisible(false);
            }
        });

        $(document).on('keydown', function (e) {
            if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'k') {
                e.preventDefault();
                $input.focus().select();
            }
        });
    });
})();
