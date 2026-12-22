(function () {
  var state = {
    date: null,
    todayDate: null,
    branchId: 'all',
    hourlyMetric: 'collected',
    activeTab: 'bookings',
    openKpiKey: null,
    kpiSearchQuery: '',
    enlargedBox: null,
    enlargeSearchQuery: '',
    activityCat: 'all',
    activitySort: 'desc',
    searchQuery: '',
    autoSyncEnabled: true,
    autoTimer: null,
    payload: null,
    chart: null
  };

  function isDark() {
    return document.documentElement.getAttribute('data-bs-theme') === 'dark';
  }

  function esc(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtMoney(n) {
    return 'Rs. ' + Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: 0 });
  }

  function addDaysIso(iso, delta) {
    var p = String(iso || '').split('-');
    if (p.length !== 3) return iso;
    var dt = new Date(Date.UTC(parseInt(p[0], 10), parseInt(p[1], 10) - 1, parseInt(p[2], 10)));
    dt.setUTCDate(dt.getUTCDate() + delta);
    return dt.toISOString().slice(0, 10);
  }

  function renderHeader(d) {
    var m = d.meta || {};
    state.todayDate = m.today_date;
    state.date = m.selected_date;

    document.getElementById('spDateHeading').textContent = (m.weekday ? m.weekday.slice(0, 3) + ', ' : '') + (m.selected_date_label || m.selected_date);
    document.getElementById('spSubLine').textContent = 'Lab Day ' + (m.lab_window || '08:00 AM – 04:00 AM+1') + ' · Synced ' + (m.synced_at || '—');

    var picker = document.getElementById('spDatePicker');
    if (picker) {
      picker.value = m.selected_date || '';
      picker.max = m.today_date || '';
    }
    var nextBtn = document.getElementById('spNextDayBtn');
    if (nextBtn) {
      nextBtn.disabled = Boolean(m.is_live);
      nextBtn.style.opacity = m.is_live ? '0.42' : '1';
    }

    var pill = document.getElementById('spLivePill');
    var dot = document.getElementById('spLiveDot');
    var txt = document.getElementById('spLiveText');
    if (m.is_live) {
      pill.classList.remove('sp-archive');
      dot.style.display = '';
      txt.textContent = 'Live';
    } else {
      pill.classList.add('sp-archive');
      dot.style.display = 'none';
      txt.textContent = 'Archive';
    }

    // Branch Pills
    var branches = m.branches || [];
    var pillsWrap = document.getElementById('spBranchPills');
    var html = '<button type="button" class="sp-branch-pill ' + (state.branchId === 'all' ? 'active' : '') + '" data-branch="all">All Branches</button>';
    branches.forEach(function (br) {
      var isAct = String(state.branchId) === String(br.id);
      html += '<button type="button" class="sp-branch-pill ' + (isAct ? 'active' : '') + '" data-branch="' + br.id + '">' + esc(br.name.replace(/\s*Branch$/i, '')) + '</button>';
    });
    pillsWrap.innerHTML = html;
  }

  function renderAlerts(alerts) {
    var grid = document.getElementById('spAlertsGrid');
    if (!alerts || !alerts.length) {
      grid.classList.add('d-none');
      grid.innerHTML = '';
      return;
    }
    grid.classList.remove('d-none');
    grid.innerHTML = alerts.map(function (a) {
      var lvl = a.level || 'info';
      var jumpTab = '';
      if (a.link === '#spotLedgerSection') {
        if (/refund|deleted/i.test(a.title)) jumpTab = ' data-jump-tab="refunds"';
        else if (/film/i.test(a.title)) jumpTab = ' data-jump-tab="films"';
        else jumpTab = ' data-jump-tab="bookings"';
      }
      var icon = lvl === 'danger' ? 'bi-exclamation-circle-fill' : 'bi-exclamation-triangle-fill';
      return '<a href="' + esc(a.link || '#') + '" class="sp-alert-pill lvl-' + esc(lvl) + '"' + jumpTab + ' title="' + esc(a.detail || '') + '">' +
        '<i class="bi ' + icon + '"></i>' +
        '<span>' + esc(a.title) + '</span>' +
        '<i class="bi bi-arrow-right-short"></i>' +
      '</a>';
    }).join('');
  }

  function renderFinancialKpis(d) {
    var f = d.financial || {};
    var o = d.operations || {};

    var colDelta = '<span class="sp-pill sp-pill-muted">vs prev</span>';
    if (f.collection_delta_pct !== null && f.collection_delta_pct !== undefined) {
      var p = Number(f.collection_delta_pct);
      colDelta = p > 0
        ? '<span class="sp-pill sp-pill-ok">+' + p.toFixed(0) + '%</span>'
        : (p < 0 ? '<span class="sp-pill sp-pill-bad">' + p.toFixed(0) + '%</span>' : '<span class="sp-pill sp-pill-muted">0%</span>');
    }

    var netCashPositive = Number(f.net_cash || 0) >= 0;
    var netOnlinePositive = Number(f.net_online || 0) >= 0;
    var netTotalPositive = Number(f.net_total || 0) >= 0;
    var heldTotal = Number(o.transfers_held_total || 0);
    var heldCash = Number(o.transfers_held_cash || 0);
    var heldOnline = Number(o.transfers_held_online || 0);
    var transferredOutUrl = '/booking/appointments-transfers?tab=TransferredOut';
    var heldColor = heldTotal > 0 ? 'var(--sp-ochre)' : 'var(--sp-ink)';

    var cards = [
      {
        key: 'collected',
        lbl: 'Total Collected',
        val: fmtMoney(f.total_collected),
        valColor: 'var(--sp-ink)',
        pill: colDelta,
        f1: 'Cash <strong>' + fmtMoney(f.cash_collected) + '</strong> · Online <strong>' + fmtMoney(f.online_collected) + '</strong>',
        f2: 'Dues Cleared: <strong>' + fmtMoney(f.due_clearances_collected) + '</strong> · <a href="' + transferredOutUrl + '" title="View Transferred Out bookings" style="color:' + heldColor + ';text-decoration:none;font-weight:700;">Cash Held: ' + fmtMoney(heldTotal) + ' &rarr;</a>'
      },
      {
        key: 'expenses',
        lbl: 'Total Expenses',
        val: fmtMoney(f.total_expenses),
        valColor: Number(f.total_expenses || 0) > 0 ? 'var(--sp-ochre)' : 'var(--sp-ink)',
        pill: '<span class="sp-pill sp-pill-muted">' + Number(f.expenses_count || 0) + ' entries</span>',
        f1: 'Cash <strong>' + fmtMoney(f.cash_expenses) + '</strong> · Online <strong>' + fmtMoney(f.online_expenses) + '</strong>',
        f2: 'Ops <strong>' + fmtMoney(f.operating_expenses) + '</strong> · Shares <strong>' + fmtMoney(f.share_expenses) + '</strong> · Ref <strong>' + fmtMoney(f.refund_expenses) + '</strong>'
      },
      {
        key: 'net_cash',
        lbl: 'Net Cash in Drawer',
        val: fmtMoney(f.net_cash),
        valColor: netCashPositive ? 'var(--sp-emerald)' : 'var(--sp-crimson)',
        pill: '<span class="sp-pill ' + (netCashPositive ? 'sp-pill-ok' : 'sp-pill-bad') + '">Prev ' + fmtMoney(f.prev_day_net_cash) + '</span>',
        f1: 'Cash In <strong>' + fmtMoney(f.cash_collected) + '</strong> &minus; Cash Exp <strong>' + fmtMoney(f.cash_expenses) + '</strong>',
        f2: '<a href="' + transferredOutUrl + '" title="View Transferred Out bookings" style="color:inherit;text-decoration:none;">Transfer Held Today: <strong style="color:' + heldColor + ';">' + fmtMoney(heldTotal) + ' &rarr;</strong></a> (C: <strong>' + fmtMoney(heldCash) + '</strong> · O: <strong>' + fmtMoney(heldOnline) + '</strong>)'
      },
      {
        key: 'net_online',
        lbl: 'Net Online / Bank',
        val: fmtMoney(f.net_online),
        valColor: netOnlinePositive ? 'var(--sp-accent)' : 'var(--sp-crimson)',
        pill: '<span class="sp-pill ' + (netTotalPositive ? 'sp-pill-ok' : 'sp-pill-bad') + '">Combined ' + fmtMoney(f.net_total) + '</span>',
        f1: 'Online In <strong>' + fmtMoney(f.online_collected) + '</strong> &minus; Online Exp <strong>' + fmtMoney(f.online_expenses) + '</strong>',
        f2: 'Total Net (Cash + Online): <strong>' + fmtMoney(f.net_total) + '</strong>'
      },
      {
        key: 'billed',
        lbl: 'Billed, Discounts & Dues',
        val: fmtMoney(f.total_billed),
        valColor: 'var(--sp-ink)',
        pill: '<span class="sp-pill sp-pill-muted">' + Number(o.total_bookings || 0) + ' patients</span>',
        f1: 'Discounts: <strong>' + fmtMoney(f.total_discounts) + '</strong> (' + Number(f.discounted_cases || 0) + ') · Avg <strong>' + fmtMoney(f.avg_ticket) + '</strong>',
        f2: 'New Dues: <strong style="color:' + (Number(f.new_dues_today || 0) > 0 ? 'var(--sp-crimson)' : 'var(--sp-emerald)') + ';">' + fmtMoney(f.new_dues_today) + '</strong>'
      },
      {
        key: 'refunds',
        lbl: 'Refunds & Deleted',
        val: fmtMoney(f.refunds_amount),
        valColor: (Number(f.refunds_count || 0) + Number(f.deleted_count || 0)) > 0 ? 'var(--sp-crimson)' : 'var(--sp-ink)',
        pill: (Number(f.refunds_count || 0) + Number(f.deleted_count || 0)) > 0
          ? '<span class="sp-pill sp-pill-bad">' + Number(f.refunds_count || 0) + ' Ref · ' + Number(f.deleted_count || 0) + ' Del</span>'
          : '<span class="sp-pill sp-pill-ok">Clean Day</span>',
        f1: 'Refunded: <strong>' + Number(f.refunds_count || 0) + ' cases</strong>',
        f2: 'Quiet Deleted: <strong>' + Number(f.deleted_count || 0) + ' (' + fmtMoney(f.deleted_amount) + ')</strong>'
      }
    ];

    document.getElementById('spFinancialGrid').innerHTML = cards.map(function (c) {
      var isOpen = state.openKpiKey === c.key;
      return '<div class="sp-card sp-kpi-card' + (isOpen ? ' is-open' : '') + '">' +
        '<div>' +
          '<div class="sp-kpi-top"><span class="sp-kpi-lbl">' + c.lbl + '</span>' + c.pill + '</div>' +
          '<div class="sp-kpi-val mt-1" style="color:' + c.valColor + ';">' + c.val + '</div>' +
        '</div>' +
        '<div class="sp-kpi-sub"><span>' + c.f1 + '</span><span>' + c.f2 + '</span>' +
          '<button type="button" class="sp-kpi-dd-btn" data-kpi-key="' + c.key + '">' +
            '<span>' + (isOpen ? 'Hide Details' : 'View Details') + '</span>' +
            '<i class="bi bi-chevron-' + (isOpen ? 'up' : 'down') + '"></i>' +
          '</button>' +
        '</div>' +
      '</div>';
    }).join('');

    renderKpiDrawer();
  }

  function renderKpiDrawer() {
    var drawer = document.getElementById('spKpiDrawer');
    var titleEl = document.getElementById('spKpiDrawerTitle');
    var cntEl = document.getElementById('spKpiDrawerCount');
    var bodyEl = document.getElementById('spKpiDrawerBody');
    if (!drawer || !state.openKpiKey || !state.payload) {
      if (drawer) drawer.classList.add('d-none');
      return;
    }

    var d = state.payload;
    var L = d.ledgers || {};
    var f = d.financial || {};
    var bookings = L.bookings || [];
    var expenses = L.expenses || [];
    var refunds = L.refunds || [];
    var q = (state.kpiSearchQuery || '').trim().toLowerCase();
    var match = function (vals) {
      if (!q) return true;
      return vals.some(function (v) { return String(v || '').toLowerCase().indexOf(q) !== -1; });
    };
    var scopeLabel = (d.meta && d.meta.branch_name) ? d.meta.branch_name : (state.branchId === 'all' ? 'All Branches' : 'Selected Branch');
    var key = state.openKpiKey;

    if (key === 'collected') {
      var rows = bookings.filter(function (b) {
        return Number(b.paid_amount || 0) > 0 && match([b.display_id, b.patient_name, b.branch_name, b.tests_summary, b.payment_type, b.booked_by]);
      });
      titleEl.textContent = 'Total Collected — Brief View Bookings (' + scopeLabel + ')';
      cntEl.textContent = rows.length + ' bookings · ' + fmtMoney(f.total_collected);
      if (!rows.length) {
        bodyEl.innerHTML = '<div class="sp-empty">No collected bookings for this filter</div>';
      } else {
        bodyEl.innerHTML = '<table class="sp-table"><thead><tr><th>ID / Time</th><th>Patient</th><th>Branch</th><th>Tests</th><th>Method</th><th class="text-end">Paid</th><th class="text-end">Due</th></tr></thead><tbody>' +
          rows.map(function (b) {
            return '<tr>' +
              '<td class="sp-num"><strong>#' + esc(b.display_id) + '</strong> <span class="text-muted" style="font-size:0.71rem;">' + esc(b.time) + '</span></td>' +
              '<td class="fw-semibold">' + esc(b.patient_name) + '</td>' +
              '<td>' + esc(b.branch_name) + '</td>' +
              '<td style="max-width:240px;"><div class="text-truncate" title="' + esc(b.tests_summary) + '">' + esc(b.tests_summary || (b.tests_count + ' test(s)')) + '</div></td>' +
              '<td><span class="sp-pill sp-pill-muted">' + esc(b.payment_type || 'Cash') + '</span></td>' +
              '<td class="text-end sp-num fw-semibold" style="color:var(--sp-emerald);">' + fmtMoney(b.paid_amount) + '</td>' +
              '<td class="text-end sp-num" style="color:' + (b.due_amount > 0 ? 'var(--sp-crimson)' : 'var(--sp-muted)') + ';">' + (b.due_amount > 0 ? fmtMoney(b.due_amount) : '—') + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table>';
      }
    } else if (key === 'expenses') {
      var erows = expenses.filter(function (e) { return match([e.head_name, e.paid_to, e.description, e.branch_name, e.created_by, e.payment_method]); });
      titleEl.textContent = 'Total Expenses Breakdown (' + scopeLabel + ')';
      cntEl.textContent = erows.length + ' entries · ' + fmtMoney(f.total_expenses);
      if (!erows.length) {
        bodyEl.innerHTML = '<div class="sp-empty">No expenses recorded for this filter</div>';
      } else {
        bodyEl.innerHTML = '<table class="sp-table"><thead><tr><th>Time</th><th>Head</th><th>Paid To / Description</th><th>Branch</th><th>Method</th><th class="text-end">Amount</th></tr></thead><tbody>' +
          erows.map(function (e) {
            return '<tr>' +
              '<td class="sp-num text-muted">' + esc(e.time) + '</td>' +
              '<td class="fw-semibold">' + esc(e.head_name) + '</td>' +
              '<td>' + esc(e.paid_to || e.description || '—') + '</td>' +
              '<td>' + esc(e.branch_name) + '</td>' +
              '<td><span class="sp-pill sp-pill-muted">' + esc(e.payment_method) + '</span></td>' +
              '<td class="text-end sp-num fw-semibold" style="color:var(--sp-ochre);">' + fmtMoney(e.amount) + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table>';
      }
    } else if (key === 'net_cash') {
      var cashInRows = bookings.filter(function (b) {
        var pm = String(b.payment_type || 'Cash').toLowerCase();
        return Number(b.paid_amount || 0) > 0 && pm.indexOf('cash') !== -1 && match([b.display_id, b.patient_name, b.branch_name, b.tests_summary]);
      });
      var cashExpRows = expenses.filter(function (e) {
        var pm = String(e.payment_method || 'Cash').toLowerCase();
        return pm.indexOf('cash') !== -1 && match([e.head_name, e.paid_to, e.description, e.branch_name]);
      });
      titleEl.textContent = 'Net Cash in Drawer — Cash In vs Cash Expenses (' + scopeLabel + ')';
      cntEl.textContent = 'In ' + fmtMoney(f.cash_collected) + ' − Exp ' + fmtMoney(f.cash_expenses) + ' = ' + fmtMoney(f.net_cash);
      var h = '';
      if (!cashInRows.length && !cashExpRows.length) {
        h = '<div class="sp-empty">No cash entries for this filter</div>';
      } else {
        h += '<table class="sp-table"><thead><tr><th>Time</th><th>Flow</th><th>Details</th><th>Branch</th><th class="text-end">Amount</th></tr></thead><tbody>';
        cashInRows.forEach(function (b) {
          h += '<tr><td class="sp-num text-muted">' + esc(b.time) + '</td><td><span class="sp-pill sp-pill-ok">Cash In</span></td>' +
            '<td><strong>#' + esc(b.display_id) + ' · ' + esc(b.patient_name) + '</strong> <span class="text-muted small">' + esc(b.tests_summary || '') + '</span></td>' +
            '<td>' + esc(b.branch_name) + '</td><td class="text-end sp-num fw-semibold" style="color:var(--sp-emerald);">+' + fmtMoney(b.paid_amount) + '</td></tr>';
        });
        cashExpRows.forEach(function (e) {
          h += '<tr><td class="sp-num text-muted">' + esc(e.time) + '</td><td><span class="sp-pill sp-pill-bad">Cash Out</span></td>' +
            '<td><strong>' + esc(e.head_name) + '</strong> <span class="text-muted small">' + esc(e.paid_to || e.description || '') + '</span></td>' +
            '<td>' + esc(e.branch_name) + '</td><td class="text-end sp-num fw-semibold" style="color:var(--sp-crimson);">−' + fmtMoney(e.amount) + '</td></tr>';
        });
        h += '</tbody></table>';
      }
      bodyEl.innerHTML = h;
    } else if (key === 'net_online') {
      var onInRows = bookings.filter(function (b) {
        var pm = String(b.payment_type || 'Cash').toLowerCase();
        return Number(b.paid_amount || 0) > 0 && pm.indexOf('cash') === -1 && match([b.display_id, b.patient_name, b.branch_name, b.tests_summary, b.payment_type]);
      });
      var onExpRows = expenses.filter(function (e) {
        var pm = String(e.payment_method || 'Cash').toLowerCase();
        return pm.indexOf('cash') === -1 && match([e.head_name, e.paid_to, e.description, e.branch_name, e.payment_method]);
      });
      titleEl.textContent = 'Net Online / Bank — Online In vs Online Expenses (' + scopeLabel + ')';
      cntEl.textContent = 'In ' + fmtMoney(f.online_collected) + ' − Exp ' + fmtMoney(f.online_expenses) + ' = ' + fmtMoney(f.net_online);
      var oh = '';
      if (!onInRows.length && !onExpRows.length) {
        oh = '<div class="sp-empty">No online / card entries for this filter</div>';
      } else {
        oh += '<table class="sp-table"><thead><tr><th>Time</th><th>Flow</th><th>Details</th><th>Branch</th><th>Method</th><th class="text-end">Amount</th></tr></thead><tbody>';
        onInRows.forEach(function (b) {
          oh += '<tr><td class="sp-num text-muted">' + esc(b.time) + '</td><td><span class="sp-pill sp-pill-ok">Online In</span></td>' +
            '<td><strong>#' + esc(b.display_id) + ' · ' + esc(b.patient_name) + '</strong></td>' +
            '<td>' + esc(b.branch_name) + '</td><td><span class="sp-pill sp-pill-muted">' + esc(b.payment_type) + '</span></td>' +
            '<td class="text-end sp-num fw-semibold" style="color:var(--sp-accent);">+' + fmtMoney(b.paid_amount) + '</td></tr>';
        });
        onExpRows.forEach(function (e) {
          oh += '<tr><td class="sp-num text-muted">' + esc(e.time) + '</td><td><span class="sp-pill sp-pill-bad">Online Out</span></td>' +
            '<td><strong>' + esc(e.head_name) + '</strong> <span class="text-muted small">' + esc(e.paid_to || e.description || '') + '</span></td>' +
            '<td>' + esc(e.branch_name) + '</td><td><span class="sp-pill sp-pill-muted">' + esc(e.payment_method) + '</span></td>' +
            '<td class="text-end sp-num fw-semibold" style="color:var(--sp-crimson);">−' + fmtMoney(e.amount) + '</td></tr>';
        });
        oh += '</tbody></table>';
      }
      bodyEl.innerHTML = oh;
    } else if (key === 'billed') {
      var brows = bookings.filter(function (b) { return match([b.display_id, b.patient_name, b.branch_name, b.tests_summary, b.booked_by]); });
      titleEl.textContent = 'Billed, Discounts & Dues (' + scopeLabel + ')';
      cntEl.textContent = brows.length + ' bookings · Net ' + fmtMoney(f.total_billed);
      if (!brows.length) {
        bodyEl.innerHTML = '<div class="sp-empty">No bookings for this filter</div>';
      } else {
        bodyEl.innerHTML = '<table class="sp-table"><thead><tr><th>ID / Time</th><th>Patient</th><th>Branch</th><th class="text-end">After Disc</th><th class="text-end">Discount</th><th class="text-end">Paid</th><th class="text-end">Due</th></tr></thead><tbody>' +
          brows.map(function (b) {
            return '<tr>' +
              '<td class="sp-num"><strong>#' + esc(b.display_id) + '</strong> <span class="text-muted" style="font-size:0.71rem;">' + esc(b.time) + '</span></td>' +
              '<td class="fw-semibold">' + esc(b.patient_name) + '</td>' +
              '<td>' + esc(b.branch_name) + '</td>' +
              '<td class="text-end sp-num fw-semibold">' + fmtMoney(b.net_receivable) + '</td>' +
              '<td class="text-end sp-num text-muted">' + (b.discount_amount > 0 ? fmtMoney(b.discount_amount) : '—') + '</td>' +
              '<td class="text-end sp-num" style="color:var(--sp-emerald);">' + fmtMoney(b.paid_amount) + '</td>' +
              '<td class="text-end sp-num fw-semibold" style="color:' + (b.due_amount > 0 ? 'var(--sp-crimson)' : 'var(--sp-muted)') + ';">' + (b.due_amount > 0 ? fmtMoney(b.due_amount) : '—') + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table>';
      }
    } else if (key === 'refunds') {
      var rrows = refunds.filter(function (r) { return match([r.booking_id, r.patient_name, r.branch_name, r.reason, r.initiated_by, r.kind]); });
      titleEl.textContent = 'Refunds & Quiet Deleted (' + scopeLabel + ')';
      cntEl.textContent = rrows.length + ' cases · ' + fmtMoney(f.refunds_amount);
      if (!rrows.length) {
        bodyEl.innerHTML = '<div class="sp-empty">No refunds or deleted cases for this filter</div>';
      } else {
        bodyEl.innerHTML = '<table class="sp-table"><thead><tr><th>Time</th><th>Type</th><th>Case &amp; Patient</th><th>Branch</th><th>Reason</th><th class="text-end">Amount</th></tr></thead><tbody>' +
          rrows.map(function (r) {
            var badge = r.kind === 'Deleted' ? '<span class="sp-pill sp-pill-warn">Deleted</span>' : '<span class="sp-pill sp-pill-bad">Refund</span>';
            return '<tr><td class="sp-num text-muted">' + esc(r.time) + '</td><td>' + badge + '</td>' +
              '<td class="fw-semibold">#' + esc(r.booking_id) + ' · ' + esc(r.patient_name) + '</td>' +
              '<td>' + esc(r.branch_name) + '</td><td>' + esc(r.reason || '—') + '</td>' +
              '<td class="text-end sp-num fw-semibold" style="color:var(--sp-crimson);">' + fmtMoney(r.amount) + '</td></tr>';
          }).join('') + '</tbody></table>';
      }
    }

    drawer.classList.remove('d-none');
  }

  function renderBranchComparison(d) {
    var wrap = document.getElementById('spBranchCompareWrap');
    var tbody = document.getElementById('spBranchCompareGrid');
    var list = d.branch_breakdown || [];
    if (state.branchId !== 'all' || list.length <= 1) {
      wrap.classList.add('d-none');
      return;
    }
    wrap.classList.remove('d-none');
    tbody.innerHTML = list.map(function (b) {
      var worked = b.staff_worked || [];
      var staffCell = '<span class="sp-pill sp-pill-muted">Off Shift</span>';
      if (worked.length) {
        staffCell = worked.map(function (sw) {
          if (sw.is_active) {
            return '<span class="sp-staff-chip" title="Signed in at ' + esc(sw.since) + '"><span class="sp-staff-dot"></span>' + esc(sw.name) + ' <span style="opacity:.75; font-weight:500;">(' + esc(sw.duration) + ')</span></span>';
          }
          return '<span class="sp-staff-chip is-out" title="' + esc(sw.since) + ' – ' + esc(sw.out || '') + '">' + esc(sw.name) + ' (' + esc(sw.duration) + ')</span>';
        }).join('');
      } else if (b.active_shifts > 0) {
        staffCell = '<span class="sp-pill sp-pill-ok">' + b.active_shifts + ' On Duty</span>';
      }

      var netColor = Number(b.net_cash || 0) >= 0 ? 'var(--sp-emerald)' : 'var(--sp-crimson)';
      var netOnlineColor = Number(b.net_online || 0) >= 0 ? 'var(--sp-accent)' : 'var(--sp-crimson)';
      var filmBal = Number(b.films_balance || 0);
      var filmCls = filmBal <= 0 ? 'sp-pill-bad' : (filmBal <= 5 ? 'sp-pill-warn' : 'sp-pill-muted');
      var techTot = Number(b.tech_attended || 0) + Number(b.tech_waiting || 0);
      var colSplit = (Number(b.collected || 0) > 0)
        ? '<div class="text-muted" style="font-size:0.69rem;">C: ' + fmtMoney(b.cash_collected) + ' · O: ' + fmtMoney(b.online_collected) + '</div>'
        : '';
      var expSplit = (Number(b.expenses || 0) > 0)
        ? '<div class="text-muted" style="font-size:0.69rem;">C: ' + fmtMoney(b.cash_expenses) + ' · O: ' + fmtMoney(b.online_expenses) + '</div>'
        : '';
      var trIn = Number(b.transfers_in || 0);
      var trOut = Number(b.transfers_out || 0);
      var trHeld = Number(b.cash_held_out || 0);
      var trCell = '<span class="sp-num">' + trIn + ' / ' + trOut + '</span>' +
        '<div><a href="/booking/appointments-transfers?tab=TransferredOut" onclick="event.stopPropagation();" title="View Transferred Out bookings" style="font-size:0.68rem;text-decoration:none;' + (trHeld > 0 ? 'color:var(--sp-ochre);font-weight:700;' : 'color:var(--sp-muted);') + '">Held: ' + fmtMoney(trHeld) + ' &rarr;</a></div>';

      return '<tr class="sp-br-row" data-branch-card="' + b.branch_id + '">' +
        '<td class="fw-semibold">' + esc(b.branch_name.replace(/\s*Branch$/i, '')) + '</td>' +
        '<td>' + staffCell + '</td>' +
        '<td class="text-center sp-num fw-semibold">' + Number(b.bookings || 0) + '</td>' +
        '<td class="text-center sp-num">' + trCell + '</td>' +
        '<td class="text-end sp-num"><div>' + fmtMoney(b.collected) + '</div>' + colSplit + '</td>' +
        '<td class="text-end sp-num text-muted"><div>' + fmtMoney(b.expenses) + '</div>' + expSplit + '</td>' +
        '<td class="text-end sp-num fw-bold" style="color:' + netColor + ';">' + fmtMoney(b.net_cash) + '</td>' +
        '<td class="text-end sp-num fw-bold" style="color:' + netOnlineColor + ';">' + fmtMoney(b.net_online) + '</td>' +
        '<td class="text-center sp-num"><span class="text-muted">' + Number(b.films_used || 0) + ' / </span><span class="sp-pill ' + filmCls + '">' + filmBal + '</span></td>' +
        '<td class="text-center sp-num text-muted">' + Number(b.tech_attended || 0) + '/' + techTot + '</td>' +
      '</tr>';
    }).join('');
  }

  function renderOperations(d) {
    var o = d.operations || {};
    document.getElementById('spCntNormal').textContent = Number(o.normal_bookings || 0);
    document.getElementById('spCntAppt').textContent = Number(o.appointments_count || 0);
    document.getElementById('spCntTrIn').textContent = Number(o.transfers_in_count || 0);
    document.getElementById('spCntTrOut').textContent = Number(o.transfers_out_count || 0);

    // Clinical summary
    var tq = o.tech_queue || { attended: 0, waiting: 0, total: 0, pct: 0 };
    document.getElementById('spTechLabel').textContent = tq.attended + ' / ' + tq.total + ' Attended (' + tq.pct + '%) · ' + tq.waiting + ' Waiting';
    document.getElementById('spTechBar').style.width = tq.pct + '%';

    var dr = o.doctor_reporting || { assigned: 0, reported: 0, pending: 0 };
    document.getElementById('spDocAssigned').textContent = dr.assigned;
    document.getElementById('spDocReported').textContent = dr.reported;

    var fl = o.films || { used_today: 0, added_today: 0, extra_edits: 0, current_balance: 0 };
    document.getElementById('spFilmsRatio').textContent = fl.used_today + ' / ' + fl.current_balance;

    // Categories
    var cats = o.categories || [];
    var catWrap = document.getElementById('spCategoriesList');
    if (!cats.length) {
      catWrap.innerHTML = '<div class="sp-empty py-3">No tests booked on this day</div>';
    } else {
      var tot = cats.reduce(function (acc, c) { return acc + Number(c.count || 0); }, 0) || 1;
      catWrap.innerHTML = cats.map(function (c) {
        var pct = Math.round((Number(c.count || 0) / tot) * 100);
        return '<div>' +
          '<div class="d-flex justify-content-between align-items-center mb-1" style="font-size:0.78rem;">' +
            '<span class="fw-semibold">' + esc(c.label) + '</span>' +
            '<span class="sp-num text-muted"><strong style="color:var(--sp-ink);">' + c.count + '</strong> (' + pct + '%) · ' + fmtMoney(c.revenue) + '</span>' +
          '</div>' +
          '<div class="sp-prog-rail"><div class="sp-prog-fill" style="width:' + Math.max(4, pct) + '%; background:var(--sp-accent);"></div></div>' +
        '</div>';
      }).join('');
    }

    renderHourlyChart(o.hourly || []);
  }

  function renderHourlyChart(hourly) {
    if (state.chart) {
      state.chart.destroy();
      state.chart = null;
    }
    var wrap = document.getElementById('spHourlyWrap');
    var hasAny = hourly.some(function (h) { return h.bookings > 0 || h.collected > 0; });
    if (!hasAny) {
      wrap.innerHTML = '<div class="sp-empty"><i class="bi bi-bar-chart-line"></i>No intraday activity recorded yet for this lab day</div>';
      return;
    }
    wrap.innerHTML = '<canvas id="spHourlyChart"></canvas>';
    var dark = isDark();
    var color = state.hourlyMetric === 'collected'
      ? (dark ? '#60a5fa' : '#1d4ed8')
      : (dark ? '#34d399' : '#047857');
    var grid = dark ? 'rgba(255,255,255,0.06)' : 'rgba(15,23,42,0.06)';
    var tick = dark ? '#94a3b8' : '#64748b';

    state.chart = new Chart(document.getElementById('spHourlyChart'), {
      type: 'bar',
      data: {
        labels: hourly.map(function (h) { return h.label; }),
        datasets: [{
          label: state.hourlyMetric === 'collected' ? 'Collection (Rs.)' : 'Bookings',
          data: hourly.map(function (h) { return state.hourlyMetric === 'collected' ? h.collected : h.bookings; }),
          backgroundColor: color,
          borderRadius: 5,
          maxBarThickness: 22
        }]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: dark ? '#0a0c10' : '#0f172a',
            cornerRadius: 8,
            padding: 9,
            titleFont: { family: 'Plus Jakarta Sans, sans-serif', size: 11, weight: '600' },
            bodyFont: { family: 'Plus Jakarta Sans, sans-serif', size: 11 },
            callbacks: {
              label: function (ctx) {
                var h = hourly[ctx.dataIndex] || {};
                return ' ' + fmtMoney(h.collected) + '  (' + h.bookings + ' bookings)';
              }
            }
          }
        },
        scales: {
          x: { grid: { display: false }, ticks: { color: tick, font: { family: 'Plus Jakarta Sans, sans-serif', size: 10 } } },
          y: {
            beginAtZero: true,
            grid: { color: grid },
            border: { display: false },
            ticks: {
              color: tick,
              font: { family: 'Plus Jakarta Sans, sans-serif', size: 10 },
              callback: function (v) {
                if (state.hourlyMetric === 'collected') {
                  return v >= 1000 ? 'Rs.' + (v / 1000).toFixed(v % 1000 === 0 ? 0 : 1) + 'k' : 'Rs.' + v;
                }
                return Number.isInteger(v) ? v : '';
              }
            }
          }
        }
      }
    });
  }

  function renderPeople(d) {
    var p = d.people || {};
    var sh = p.shifts_summary || { active_now: 0, signed_out: 0, unique_staff: 0, total_hours_label: '0m' };
    document.getElementById('spShiftSummaryPills').innerHTML =
      '<span class="sp-pill sp-pill-ok">' + sh.active_now + ' On Duty</span>' +
      '<span class="sp-pill sp-pill-muted">' + sh.signed_out + ' Signed Out</span>' +
      '<span class="sp-pill sp-pill-muted">' + esc(sh.total_hours_label) + ' Total</span>';

    var staffRows = p.staff_performance || [];
    var stBody = document.getElementById('spStaffPerfTbody');
    if (!staffRows.length) {
      stBody.innerHTML = '<tr><td colspan="6" class="sp-empty">No staff shifts or counter activity recorded on this day</td></tr>';
    } else {
      stBody.innerHTML = staffRows.map(function (r) {
        var statusTag = r.is_active
          ? '<span class="sp-staff-chip ms-1"><span class="sp-staff-dot"></span>On Duty</span>'
          : (r.has_shift ? '<span class="sp-pill sp-pill-muted ms-1">Signed Out</span>' : '');
        var shiftCol = '<span class="text-muted">—</span>';
        if (r.has_shift) {
          var endTxt = r.is_active ? '<strong style="color:var(--sp-emerald);">Now</strong>' : esc(r.signed_out_time || '—');
          shiftCol = '<div class="sp-num">' + esc(r.signed_in_time || '—') + ' &rarr; ' + endTxt + '</div>' +
            '<div class="text-muted sp-num" style="font-size:0.71rem;">Duration: <strong>' + esc(r.duration_label || '—') + '</strong></div>';
        }
        var colSub = Number(r.collected_amount || 0) > 0
          ? '<div class="text-muted sp-num" style="font-size:0.69rem;">C: ' + fmtMoney(r.cash_collected) + ' · O: ' + fmtMoney(r.online_collected) + '</div>'
          : '';
        var expSubParts = [r.expenses_count + ' entry'];
        if (Number(r.online_expenses || 0) > 0) {
          expSubParts.push('C: ' + fmtMoney(r.cash_expenses) + ' · O: ' + fmtMoney(r.online_expenses));
        }
        var expCol = Number(r.expenses_count || 0) > 0
          ? '<div class="sp-num fw-semibold" style="color:var(--sp-ochre);">' + fmtMoney(r.expenses_amount) + '</div><div class="text-muted" style="font-size:0.69rem;">' + expSubParts.join(' · ') + '</div>'
          : '<span class="text-muted">—</span>';
        return '<tr>' +
          '<td><div class="fw-semibold">' + esc(r.staff_name) + statusTag + '</div><div class="text-muted" style="font-size:0.71rem;">' + esc((r.branch_name || '—').replace(/\s*Branch$/i, '')) + '</div></td>' +
          '<td>' + shiftCol + '</td>' +
          '<td class="text-center sp-num fw-semibold">' + Number(r.bookings_count || 0) + '</td>' +
          '<td class="text-end sp-num"><div class="fw-semibold" style="color:var(--sp-emerald);">' + fmtMoney(r.collected_amount) + '</div>' + colSub + '</td>' +
          '<td class="text-end">' + expCol + '</td>' +
          '<td class="text-end sp-num text-muted">' + (Number(r.discounts_given || 0) > 0 ? fmtMoney(r.discounts_given) : '—') + '</td>' +
        '</tr>';
      }).join('');
    }

    var docs = p.top_doctors || [];
    var docWrap = document.getElementById('spTopDoctorsWrap');
    if (!docs.length) {
      docWrap.innerHTML = '<div class="sp-empty"><i class="bi bi-person-badge"></i>No referred cases on this day</div>';
    } else {
      var maxC = Math.max.apply(null, docs.map(function (x) { return Number(x.cases_count || 0); })) || 1;
      docWrap.innerHTML = '<div class="d-flex flex-column gap-3">' + docs.map(function (doc, idx) {
        var w = Math.max(8, Math.round((doc.cases_count / maxC) * 100));
        return '<div>' +
          '<div class="d-flex justify-content-between align-items-center mb-1" style="font-size:0.8rem;">' +
            '<span class="fw-semibold"><span class="text-muted me-2 sp-num">0' + (idx + 1) + '</span>' + esc(doc.name) + '</span>' +
            '<span class="sp-num"><strong>' + doc.cases_count + '</strong> case' + (doc.cases_count === 1 ? '' : 's') + (doc.total_share > 0 ? ' · <span class="text-muted">Share ' + fmtMoney(doc.total_share) + '</span>' : '') + '</span>' +
          '</div>' +
          '<div class="sp-prog-rail"><div class="sp-prog-fill" style="width:' + w + '%; background:var(--sp-accent);"></div></div>' +
        '</div>';
      }).join('') + '</div>';
    }
  }

  function buildLedgerHtml(boxKey, queryText) {
    var d = state.payload;
    if (!d) return '';
    var L = d.ledgers || {};
    var bookings = L.bookings || [];
    var expenses = L.expenses || [];
    var refunds = L.refunds || [];
    var shifts = L.shifts || [];
    var films = L.films || [];
    var transfers = L.transfers || [];
    var activity = d.activity_feed || [];

    var q = (queryText || '').trim().toLowerCase();
    var match = function (vals) {
      if (!q) return true;
      return vals.some(function (v) { return String(v || '').toLowerCase().indexOf(q) !== -1; });
    };

    if (boxKey === 'bookings') {
      var rows = bookings.filter(function (b) { return match([b.display_id, b.patient_name, b.mr_no, b.branch_name, b.tests_summary, b.booked_by]); });
      if (!rows.length) {
        return '<div class="sp-empty"><i class="bi bi-inbox"></i>No bookings match for this day</div>';
      }
      return '<table class="sp-table"><thead><tr><th>ID / Time</th><th>Patient</th><th>Branch / Staff</th><th>Tests</th><th class="text-end">Billed</th><th class="text-end">Paid</th><th class="text-end">Due</th><th>Tech</th></tr></thead><tbody>' +
        rows.map(function (b) {
          var flags = '';
          if (b.is_appointment) flags += ' <span class="sp-pill sp-pill-muted">Appt</span>';
          if (b.is_transferred_in) flags += ' <span class="sp-pill sp-pill-ok">TR-IN</span>';
          if (b.is_transferred_out) flags += ' <span class="sp-pill sp-pill-warn">TR-OUT</span>';
          var techBadge = b.tech_status === 'Attended'
            ? '<span class="sp-pill sp-pill-ok">Attended</span>'
            : '<span class="sp-pill sp-pill-muted">Waiting</span>';
          return '<tr>' +
            '<td class="sp-num"><div class="fw-semibold">#' + esc(b.display_id) + '</div><div class="text-muted" style="font-size:0.71rem;">' + esc(b.time) + '</div></td>' +
            '<td><div class="fw-semibold">' + esc(b.patient_name) + flags + '</div><div class="text-muted sp-num" style="font-size:0.71rem;">MR ' + esc(b.mr_no || '—') + '</div></td>' +
            '<td><div>' + esc(b.branch_name) + '</div><div class="text-muted" style="font-size:0.71rem;">By ' + esc(b.booked_by) + '</div></td>' +
            '<td style="max-width:220px;"><div class="text-truncate" title="' + esc(b.tests_summary) + '">' + esc(b.tests_summary || (b.tests_count + ' test(s)')) + '</div></td>' +
            '<td class="text-end sp-num"><div>' + fmtMoney(b.net_receivable) + '</div>' + (b.discount_amount > 0 ? '<div class="text-muted" style="font-size:0.7rem;">Disc ' + fmtMoney(b.discount_amount) + '</div>' : '') + '</td>' +
            '<td class="text-end sp-num"><div class="fw-semibold" style="color:var(--sp-emerald);">' + fmtMoney(b.paid_amount) + '</div>' + (Number(b.paid_amount || 0) > 0 ? '<div class="text-muted" style="font-size:0.70rem;">' + esc(b.payment_type || 'Cash') + '</div>' : '') + '</td>' +
            '<td class="text-end sp-num fw-semibold" style="color:' + (b.due_amount > 0 ? 'var(--sp-crimson)' : 'var(--sp-muted)') + ';">' + (b.due_amount > 0 ? fmtMoney(b.due_amount) : '—') + '</td>' +
            '<td>' + techBadge + '</td>' +
          '</tr>';
        }).join('') + '</tbody></table>';
    }

    if (boxKey === 'expenses') {
      var erows = expenses.filter(function (e) { return match([e.head_name, e.paid_to, e.description, e.branch_name, e.created_by, e.payment_method]); });
      if (!erows.length) {
        return '<div class="sp-empty"><i class="bi bi-wallet2"></i>No expenses recorded on this day</div>';
      }
      return '<table class="sp-table"><thead><tr><th>Time</th><th>Expense Head</th><th>Paid To / Description</th><th>Branch / By</th><th>Method</th><th class="text-end">Amount</th></tr></thead><tbody>' +
        erows.map(function (e) {
          var recBadge = e.has_receipt ? ' <span class="sp-pill sp-pill-ok"><i class="bi bi-paperclip"></i>Receipt</span>' : '';
          var paidToLine = e.paid_to ? '<div class="fw-semibold"><i class="bi bi-person me-1 text-muted"></i>' + esc(e.paid_to) + '</div>' : '';
          var descLine = e.description ? '<div class="text-muted" style="font-size:0.74rem;">' + esc(e.description) + '</div>' : (e.paid_to ? '' : '<span class="text-muted">—</span>');
          return '<tr>' +
            '<td class="sp-num text-muted">' + esc(e.time) + '</td>' +
            '<td class="fw-semibold">' + esc(e.head_name) + recBadge + '</td>' +
            '<td>' + paidToLine + descLine + '</td>' +
            '<td><div>' + esc(e.branch_name) + '</div><div class="text-muted" style="font-size:0.71rem;">By ' + esc(e.created_by) + '</div></td>' +
            '<td><span class="sp-pill sp-pill-muted">' + esc(e.payment_method) + '</span></td>' +
            '<td class="text-end sp-num fw-semibold" style="color:var(--sp-ochre);">' + fmtMoney(e.amount) + '</td>' +
          '</tr>';
        }).join('') + '</tbody></table>';
    }

    if (boxKey === 'refunds') {
      var rrows = refunds.filter(function (r) { return match([r.booking_id, r.patient_name, r.branch_name, r.reason, r.initiated_by, r.approved_by, r.kind]); });
      if (!rrows.length) {
        return '<div class="sp-empty"><i class="bi bi-check-circle"></i>No refunds or deleted bookings on this day</div>';
      }
      return '<table class="sp-table"><thead><tr><th>Time</th><th>Type</th><th>Case &amp; Patient</th><th>Branch</th><th>Reason</th><th>By / Approved</th><th class="text-end">Amount</th></tr></thead><tbody>' +
        rrows.map(function (r) {
          var badge = r.kind === 'Deleted'
            ? '<span class="sp-pill sp-pill-warn">Deleted</span>'
            : '<span class="sp-pill sp-pill-bad">Refund</span>';
          return '<tr>' +
            '<td class="sp-num text-muted">' + esc(r.time) + '</td>' +
            '<td>' + badge + '</td>' +
            '<td><div class="fw-semibold">#' + esc(r.booking_id) + ' · ' + esc(r.patient_name) + '</div></td>' +
            '<td>' + esc(r.branch_name) + '</td>' +
            '<td>' + esc(r.reason || '—') + '</td>' +
            '<td><div>By: ' + esc(r.initiated_by) + '</div><div class="text-muted" style="font-size:0.71rem;">Appr: ' + esc(r.approved_by) + '</div></td>' +
            '<td class="text-end sp-num fw-semibold" style="color:var(--sp-crimson);">' + fmtMoney(r.amount) + '</td>' +
          '</tr>';
        }).join('') + '</tbody></table>';
    }

    if (boxKey === 'shifts') {
      var srows = shifts.filter(function (s) { return match([s.staff_name, s.staff_email, s.branch_name, s.status]); });
      if (!srows.length) {
        return '<div class="sp-empty"><i class="bi bi-clock-history"></i>No staff shift records for this day</div>';
      }
      return '<table class="sp-table"><thead><tr><th>Staff Member</th><th>Branch</th><th>Status</th><th>Signed In</th><th>Signed Out</th><th class="text-end">Duration</th></tr></thead><tbody>' +
        srows.map(function (s) {
          var sb = s.is_active
            ? '<span class="sp-pill sp-pill-ok">On Duty</span>'
            : '<span class="sp-pill sp-pill-muted">Signed Out</span>';
          return '<tr>' +
            '<td><div class="fw-semibold">' + esc(s.staff_name) + '</div><div class="text-muted" style="font-size:0.71rem;">' + esc(s.staff_email) + '</div></td>' +
            '<td>' + esc(s.branch_name) + '</td>' +
            '<td>' + sb + '</td>' +
            '<td class="sp-num">' + esc(s.signed_in_time) + ' <span class="text-muted" style="font-size:0.7rem;">' + esc(s.signed_in_date) + '</span></td>' +
            '<td class="sp-num">' + (s.is_active ? '<span style="color:var(--sp-emerald); font-weight:600;">Still Active</span>' : esc(s.signed_out_time || '—')) + '</td>' +
            '<td class="text-end sp-num fw-semibold">' + esc(s.duration_label) + '</td>' +
          '</tr>';
        }).join('') + '</tbody></table>';
    }

    if (boxKey === 'films') {
      var frows = films.filter(function (f) { return match([f.booking_id, f.patient_name, f.branch_name, f.usage_type, f.reason, f.used_by]); });
      var trows = transfers.filter(function (t) { return match([t.old_booking_id, t.new_booking_id, t.patient_name, t.from_branch, t.to_branch, t.payment_type, t.booked_by, t.transferred_by, t.received_by, t.reason]); });
      if (!frows.length && !trows.length) {
        return '<div class="sp-empty"><i class="bi bi-film"></i>No film usage or branch transfers recorded on this day</div>';
      }
      var outHtml = '';
      if (trows.length) {
        outHtml += '<div class="px-3 py-2 fw-semibold small text-muted" style="background:var(--sp-surface-subtle); border-bottom:1px solid var(--sp-border);">Branch Transfers (' + trows.length + ')</div>';
        outHtml += '<table class="sp-table"><thead><tr><th>Time</th><th>Patient / ID</th><th>Route</th><th class="text-end">Held Amount</th><th>Booked By</th><th>Transferred By</th><th>2nd Branch</th><th>Reason</th></tr></thead><tbody>' +
          trows.map(function (t) {
            var isCash = String(t.payment_type || 'Cash').toLowerCase().indexOf('cash') !== -1;
            var payPill = '<span class="sp-pill ' + (isCash ? 'sp-pill-ok' : 'sp-pill-muted') + '" style="font-size:0.65rem;">' + esc(t.payment_type || 'Cash') + '</span>';
            return '<tr>' +
              '<td class="sp-num text-muted">' + esc(t.time) + '</td>' +
              '<td class="fw-semibold">#' + esc(t.old_booking_id) + ' · ' + esc(t.patient_name) + '</td>' +
              '<td>' + esc(t.from_branch) + ' &rarr; <strong>' + esc(t.to_branch) + '</strong></td>' +
              '<td class="text-end sp-num fw-semibold"><div>' + fmtMoney(t.cash_held) + '</div>' + (Number(t.cash_held || 0) > 0 ? payPill : '') + '</td>' +
              '<td>' + esc(t.booked_by || '—') + '</td>' +
              '<td>' + esc(t.transferred_by || 'Staff') + '</td>' +
              '<td>' + esc(t.received_by || '—') + '</td>' +
              '<td>' + esc(t.reason || '—') + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table>';
      }
      if (frows.length) {
        outHtml += '<div class="px-3 py-2 fw-semibold small text-muted" style="background:var(--sp-surface-subtle); border-bottom:1px solid var(--sp-border); border-top:1px solid var(--sp-border);">Film Usage Log (' + frows.length + ')</div>';
        outHtml += '<table class="sp-table"><thead><tr><th>Time</th><th>Case &amp; Patient</th><th>Branch</th><th class="text-center">Req / Used</th><th>Type</th><th>Reason</th><th>By</th></tr></thead><tbody>' +
          frows.map(function (f) {
            var tp = f.usage_type === 'Normal'
              ? '<span class="sp-pill sp-pill-muted">Normal</span>'
              : '<span class="sp-pill sp-pill-warn">' + esc(f.usage_type) + '</span>';
            return '<tr>' +
              '<td class="sp-num text-muted">' + esc(f.time) + '</td>' +
              '<td class="fw-semibold">#' + esc(f.booking_id) + ' · ' + esc(f.patient_name) + '</td>' +
              '<td>' + esc(f.branch_name) + '</td>' +
              '<td class="text-center sp-num fw-semibold">' + f.films_required + ' / ' + f.films_used + '</td>' +
              '<td>' + tp + '</td>' +
              '<td>' + esc(f.reason || '—') + '</td>' +
              '<td>' + esc(f.used_by) + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table>';
      }
      return outHtml;
    }

    if (boxKey === 'activity') {
      var catDefs = [
        { key: 'all', label: 'All Events' },
        { key: 'booking', label: 'Bookings' },
        { key: 'tech', label: 'Tech & Scans' },
        { key: 'inventory', label: 'Films & Inv' },
        { key: 'money', label: 'Money & Shares' },
        { key: 'refund', label: 'Refunds' },
        { key: 'transfer', label: 'Transfers' },
        { key: 'shift', label: 'Shifts' },
        { key: 'report', label: 'Reports' }
      ];
      var catCounts = { all: activity.length };
      activity.forEach(function (ev) {
        catCounts[ev.category] = (catCounts[ev.category] || 0) + 1;
      });

      var toolbarHtml = '<div class="sp-act-toolbar"><div class="sp-act-chips">' +
        catDefs.map(function (c) {
          var cnt = catCounts[c.key] || 0;
          if (c.key !== 'all' && cnt === 0) return '';
          return '<button type="button" class="sp-act-chip ' + (state.activityCat === c.key ? 'active' : '') + '" data-act-cat="' + c.key + '">' +
            esc(c.label) + ' <span class="sp-act-cnt">(' + cnt + ')</span></button>';
        }).join('') +
        '</div>' +
        '<button type="button" class="btn btn-sm btn-outline-secondary sp-act-sort-btn" style="font-size:0.74rem;">' +
        '<i class="bi bi-arrow-down-up me-1"></i>' + (state.activitySort === 'desc' ? 'Newest First' : 'Oldest First') +
        '</button></div>';

      var filtered = activity.filter(function (ev) {
        if (state.activityCat !== 'all' && ev.category !== state.activityCat) return false;
        return match([ev.time, ev.event_type, ev.actor, ev.actor_role, ev.branch_name, ev.headline, ev.detail, ev.ref_id, ev.subject]);
      });

      if (state.activitySort === 'asc') {
        filtered = filtered.slice().reverse();
      }

      if (!filtered.length) {
        return toolbarHtml + '<div class="sp-empty"><i class="bi bi-activity"></i>No portal events match this filter for the selected day</div>';
      }

      var catIcons = {
        booking: 'bi-calendar2-plus',
        tech: 'bi-camera-reels',
        inventory: 'bi-upc-scan',
        money: 'bi-cash-coin',
        refund: 'bi-arrow-counterclockwise',
        transfer: 'bi-arrow-left-right',
        shift: 'bi-person-badge',
        report: 'bi-file-earmark-medical'
      };

      var listHtml = '<div class="sp-act-list">' + filtered.map(function (ev) {
        var ic = catIcons[ev.category] || 'bi-dot';
        var cls = 'sp-cat-' + (ev.category || 'booking');
        return '<div class="sp-act-row">' +
          '<div class="sp-act-time">' + esc(ev.time) + '</div>' +
          '<div><span class="sp-cat-badge ' + cls + '"><i class="bi ' + ic + '"></i>' + esc(ev.event_type) + '</span></div>' +
          '<div>' +
            '<div class="sp-act-head">' + esc(ev.headline) + '</div>' +
            (ev.detail ? '<div class="sp-act-detail">' + esc(ev.detail) + '</div>' : '') +
          '</div>' +
          '<div class="sp-act-meta">' +
            '<span class="sp-pill sp-pill-muted">' + esc(ev.actor_role) + '</span>' +
            '<span class="text-muted" style="font-size:0.70rem;">' + esc(ev.branch_name) + '</span>' +
          '</div>' +
        '</div>';
      }).join('') + '</div>';

      return toolbarHtml + listHtml;
    }
    return '';
  }

  function renderEnlargedBox() {
    var overlay = document.getElementById('spEnlargeOverlay');
    if (!overlay || !state.enlargedBox || !state.payload) {
      if (overlay) overlay.classList.add('d-none');
      return;
    }
    var labels = {
      bookings: 'Bookings',
      expenses: 'Expenses',
      refunds: 'Refunds & Deleted',
      shifts: 'Shifts',
      films: 'Films & Transfers',
      activity: 'Activity Log'
    };
    var L = state.payload.ledgers || {};
    var cntMap = {
      bookings: (L.bookings || []).length,
      expenses: (L.expenses || []).length,
      refunds: (L.refunds || []).length,
      shifts: (L.shifts || []).length,
      films: (L.films || []).length + (L.transfers || []).length,
      activity: (state.payload.activity_feed || []).length
    };
    document.getElementById('spEnlargeTitle').textContent = labels[state.enlargedBox] || 'Records';
    document.getElementById('spEnlargeCount').textContent = cntMap[state.enlargedBox] || 0;
    document.getElementById('spEnlargeBody').innerHTML = buildLedgerHtml(state.enlargedBox, state.enlargeSearchQuery);
    overlay.classList.remove('d-none');
  }

  function renderLedgers() {
    var d = state.payload;
    if (!d) return;
    var L = d.ledgers || {};
    var bookings = L.bookings || [];
    var expenses = L.expenses || [];
    var refunds = L.refunds || [];
    var shifts = L.shifts || [];
    var films = L.films || [];
    var transfers = L.transfers || [];
    var activity = d.activity_feed || [];

    document.getElementById('spTabCntBookings').textContent = bookings.length;
    document.getElementById('spTabCntExpenses').textContent = expenses.length;
    document.getElementById('spTabCntRefunds').textContent = refunds.length;
    document.getElementById('spTabCntShifts').textContent = shifts.length;
    document.getElementById('spTabCntFilms').textContent = films.length + transfers.length;
    document.getElementById('spTabCntActivity').textContent = activity.length;

    var map = [
      ['bookings', 'spBoxBodyBookings'],
      ['expenses', 'spBoxBodyExpenses'],
      ['refunds', 'spBoxBodyRefunds'],
      ['shifts', 'spBoxBodyShifts'],
      ['films', 'spBoxBodyFilms'],
      ['activity', 'spBoxBodyActivity']
    ];
    map.forEach(function (pair) {
      var el = document.getElementById(pair[1]);
      if (el) el.innerHTML = buildLedgerHtml(pair[0], state.searchQuery);
    });

    if (state.enlargedBox) {
      renderEnlargedBox();
    }
  }

  function renderTransfersPanel(d) {
    var o = d.operations || {};
    var L = d.ledgers || {};
    var transfers = L.transfers || [];
    var pillsEl = document.getElementById('spTrSummaryPills');
    var tbody = document.getElementById('spTransfersTbody');
    if (!pillsEl || !tbody) return;

    var inCnt = Number(o.transfers_in_count || 0);
    var outCnt = Number(o.transfers_out_count || 0);
    var heldTot = Number(o.transfers_held_total || 0);
    var heldCash = Number(o.transfers_held_cash || 0);
    var heldOnline = Number(o.transfers_held_online || 0);

    pillsEl.innerHTML =
      '<span class="sp-pill sp-pill-muted">In: <strong>' + inCnt + '</strong></span>' +
      '<span class="sp-pill sp-pill-warn">Out: <strong>' + outCnt + '</strong></span>' +
      '<span class="sp-pill sp-pill-ok">Held: <strong>' + fmtMoney(heldTot) + '</strong> (C: ' + fmtMoney(heldCash) + ' · O: ' + fmtMoney(heldOnline) + ')</span>';

    if (!transfers.length) {
      tbody.innerHTML = '<tr><td colspan="8" class="sp-empty">No inter-branch transfers recorded on this day</td></tr>';
      return;
    }

    tbody.innerHTML = transfers.map(function (t) {
      var isCash = String(t.payment_type || 'Cash').toLowerCase().indexOf('cash') !== -1;
      var payPill = Number(t.cash_held || 0) > 0
        ? '<div><span class="sp-pill ' + (isCash ? 'sp-pill-ok' : 'sp-pill-muted') + '" style="font-size:0.65rem;">' + esc(t.payment_type || 'Cash') + '</span></div>'
        : '';
      return '<tr>' +
        '<td class="sp-num text-muted">' + esc(t.time) + '</td>' +
        '<td class="fw-semibold">#' + esc(t.old_booking_id) + (t.new_booking_id ? ' &rarr; #' + esc(t.new_booking_id) : '') + ' · ' + esc(t.patient_name) + '</td>' +
        '<td>' + esc(t.from_branch) + ' &rarr; <strong>' + esc(t.to_branch) + '</strong></td>' +
        '<td class="text-end sp-num fw-semibold"><div>' + fmtMoney(t.cash_held) + '</div>' + payPill + '</td>' +
        '<td>' + esc(t.booked_by || '—') + '</td>' +
        '<td>' + esc(t.transferred_by || 'Staff') + '</td>' +
        '<td><span class="sp-pill sp-pill-muted">' + esc(t.received_by || '—') + '</span></td>' +
        '<td class="text-muted">' + esc(t.reason || '—') + '</td>' +
      '</tr>';
    }).join('');
  }

  function renderAll(d) {
    state.payload = d;
    renderHeader(d);
    renderAlerts(d.alerts);
    renderFinancialKpis(d);
    renderBranchComparison(d);
    renderOperations(d);
    renderPeople(d);
    renderTransfersPanel(d);
    renderLedgers();
    scheduleAutoSync();
  }

  function scheduleAutoSync() {
    if (state.autoTimer) {
      clearInterval(state.autoTimer);
      state.autoTimer = null;
    }
    if (state.payload && state.payload.meta && state.payload.meta.is_live && state.autoSyncEnabled) {
      state.autoTimer = setInterval(function () {
        if (!document.hidden) fetchSpotlight(false, true);
      }, 30000);
    }
  }

  function fetchSpotlight(spin, silent) {
    var icon = document.getElementById('spRefreshIcon');
    if (spin && icon) icon.classList.add('sp-spin');
    var params = new URLSearchParams();
    if (state.date) params.set('date', state.date);
    params.set('branch_id', state.branchId || 'all');

    return fetch('/admin/api/spotlight/day?' + params.toString())
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (d) { renderAll(d); })
      .catch(function (err) {
        console.error('Spotlight fetch failed:', err);
        if (!silent) {
          document.getElementById('spStoryText').textContent = 'Failed to load Spotlight telemetry. Please click Refresh.';
        }
      })
      .finally(function () {
        if (icon) icon.classList.remove('sp-spin');
      });
  }

  // 1-Click Executive Day Brief PDF
  function downloadDayBriefPdf() {
    var d = state.payload;
    if (!d) return;
    if (!window.jspdf || !window.jspdf.jsPDF) {
      if (typeof showToastMessage === 'function') showToastMessage('error', 'PDF library failed to load.');
      return;
    }
    var jsPDF = window.jspdf.jsPDF;
    var doc = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
    var pw = doc.internal.pageSize.getWidth();
    var m = d.meta || {};
    var f = d.financial || {};
    var o = d.operations || {};

    // Header
    doc.setFillColor(15, 23, 42);
    doc.rect(0, 0, pw, 24, 'F');
    doc.setTextColor(255, 255, 255);
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(13.5);
    doc.text('TMC Diagnostic Center — Executive Day Spotlight', 12, 10.5);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(8.5);
    doc.text(
      (m.weekday || '') + ', ' + (m.selected_date_label || '') + '  |  Scope: ' + (m.selected_branch_name || 'All Branches') + '  |  Synced: ' + (m.synced_at || ''),
      12, 18
    );

    // Executive Story
    doc.setTextColor(30, 41, 59);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(9);
    var storyLines = doc.splitTextToSize(m.story_line || '', pw - 24);
    doc.text(storyLines, 12, 31);
    var curY = 31 + (storyLines.length * 4.5) + 4;

    // Financial Summary Table
    doc.autoTable({
      startY: curY,
      margin: { left: 12, right: 12 },
      head: [['Financial Metric', 'Amount / Value', 'Breakdown / Context']],
      body: [
        ['Total Collected (IN)', fmtMoney(f.total_collected), 'Cash: ' + fmtMoney(f.cash_collected) + ' | Online: ' + fmtMoney(f.online_collected) + ' | Due Cleared: ' + fmtMoney(f.due_clearances_collected)],
        ['Total Expenses (OUT)', fmtMoney(f.total_expenses), 'Cash: ' + fmtMoney(f.cash_expenses) + ' | Online: ' + fmtMoney(f.online_expenses) + ' | Ops: ' + fmtMoney(f.operating_expenses) + ' | Shares: ' + fmtMoney(f.share_expenses) + ' | Ref: ' + fmtMoney(f.refund_expenses)],
        ['Net Cash in Drawer', fmtMoney(f.net_cash), 'Cash In (' + fmtMoney(f.cash_collected) + ') - Cash Exp (' + fmtMoney(f.cash_expenses) + ') | Prev: ' + fmtMoney(f.prev_day_net_cash)],
        ['Net Online / Bank', fmtMoney(f.net_online), 'Online In (' + fmtMoney(f.online_collected) + ') - Online Exp (' + fmtMoney(f.online_expenses) + ') | Combined Net: ' + fmtMoney(f.net_total)],
        ['Total Billed & Discounts', fmtMoney(f.total_billed), 'Bookings: ' + o.total_bookings + ' | Discounts: ' + fmtMoney(f.total_discounts) + ' | Avg Ticket: ' + fmtMoney(f.avg_ticket)],
        ['New Unpaid Dues', fmtMoney(f.new_dues_today), f.new_due_cases + ' unpaid case(s) created on this day'],
        ['Refunds & Deleted', fmtMoney(f.refunds_amount), f.refunds_count + ' Refund(s) | ' + f.deleted_count + ' Quiet Deleted (' + fmtMoney(f.deleted_amount) + ')']
      ],
      theme: 'grid',
      headStyles: { fillColor: [15, 23, 42], textColor: [255, 255, 255], fontSize: 8 },
      styles: { fontSize: 8, cellPadding: 2.2 }
    });
    curY = doc.lastAutoTable.finalY + 6;

    // Branch Breakdown (if multiple)
    var bList = d.branch_breakdown || [];
    if (bList.length > 0) {
      doc.setFont('helvetica', 'bold');
      doc.setFontSize(9.5);
      doc.text('Branch-by-Branch Performance', 12, curY);
      doc.autoTable({
        startY: curY + 2.5,
        margin: { left: 12, right: 12 },
        head: [['Branch', 'Cases', 'Collected (C / O)', 'Expenses (C / O)', 'Net Cash', 'Net Online', 'Films', 'Tech']],
        body: bList.map(function (b) {
          return [
            b.branch_name.replace(/\s*Branch$/i, ''),
            String(b.bookings),
            fmtMoney(b.collected) + '\n(' + fmtMoney(b.cash_collected) + ' / ' + fmtMoney(b.online_collected) + ')',
            fmtMoney(b.expenses) + '\n(' + fmtMoney(b.cash_expenses) + ' / ' + fmtMoney(b.online_expenses) + ')',
            fmtMoney(b.net_cash),
            fmtMoney(b.net_online),
            b.films_used + ' / ' + b.films_balance,
            b.tech_attended + '/' + (b.tech_attended + b.tech_waiting)
          ];
        }),
        theme: 'grid',
        headStyles: { fillColor: [29, 78, 216], textColor: [255, 255, 255], fontSize: 7.5 },
        styles: { fontSize: 7.5, cellPadding: 2 }
      });
      curY = doc.lastAutoTable.finalY + 6;
    }

    // Staff Performance
    var stList = (d.people && d.people.staff_performance) || [];
    if (stList.length > 0) {
      doc.setFont('helvetica', 'bold');
      doc.setFontSize(9.5);
      doc.text('Staff Performance & Collections', 12, curY);
      doc.autoTable({
        startY: curY + 2.5,
        margin: { left: 12, right: 12 },
        head: [['Staff Member', 'Branch', 'Bookings', 'Collected', 'Discounts']],
        body: stList.map(function (s) {
          return [s.staff_name, s.branch_name || '-', String(s.bookings_count), fmtMoney(s.collected_amount), fmtMoney(s.discounts_given)];
        }),
        theme: 'grid',
        headStyles: { fillColor: [4, 120, 87], textColor: [255, 255, 255], fontSize: 7.5 },
        styles: { fontSize: 7.5, cellPadding: 2 }
      });
    }

    var safeBranch = String(m.selected_branch_name || 'All_Branches').replace(/[^a-zA-Z0-9]+/g, '_');
    doc.save('TMC_Spotlight_' + (m.selected_date || 'Day') + '_' + safeBranch + '.pdf');
  }

  // Event Listeners
  document.getElementById('spDatePicker').addEventListener('change', function () {
    if (this.value) {
      state.date = this.value;
      fetchSpotlight(true, false);
    }
  });
  document.getElementById('spPrevDayBtn').addEventListener('click', function () {
    var base = state.date || state.todayDate;
    if (base) { state.date = addDaysIso(base, -1); fetchSpotlight(true, false); }
  });
  document.getElementById('spNextDayBtn').addEventListener('click', function () {
    var base = state.date || state.todayDate;
    if (!base) return;
    var nxt = addDaysIso(base, 1);
    if (state.todayDate && nxt > state.todayDate) return;
    state.date = nxt;
    fetchSpotlight(true, false);
  });
  document.getElementById('spTodayBtn').addEventListener('click', function () {
    state.date = state.todayDate || null;
    fetchSpotlight(true, false);
  });
  document.getElementById('spYestBtn').addEventListener('click', function () {
    if (state.todayDate) { state.date = addDaysIso(state.todayDate, -1); fetchSpotlight(true, false); }
  });
  document.getElementById('spRefreshBtn').addEventListener('click', function () {
    fetchSpotlight(true, false);
  });
  var autoSyncBtn = document.getElementById('spAutoSyncBtn');
  if (autoSyncBtn) {
    autoSyncBtn.addEventListener('click', function () {
      state.autoSyncEnabled = !state.autoSyncEnabled;
      if (state.payload) renderHeader(state.payload);
      scheduleAutoSync();
    });
  }
  document.getElementById('spDownloadPdfBtn').addEventListener('click', downloadDayBriefPdf);

  // Branch pills & comparison cards delegation
  document.getElementById('spBranchPills').addEventListener('click', function (e) {
    var btn = e.target.closest('.sp-branch-pill');
    if (!btn) return;
    var br = btn.getAttribute('data-branch') || 'all';
    if (String(br) === String(state.branchId)) return;
    state.branchId = br;
    fetchSpotlight(true, false);
  });
  document.getElementById('spBranchCompareGrid').addEventListener('click', function (e) {
    var card = e.target.closest('[data-branch-card]');
    if (!card) return;
    state.branchId = card.getAttribute('data-branch-card');
    fetchSpotlight(true, false);
  });

  // Alert jump-to-tab links
  // KPI Card Dropdown toggle & drawer controls
  document.getElementById('spFinancialGrid').addEventListener('click', function (e) {
    var btn = e.target.closest('.sp-kpi-dd-btn');
    if (!btn) return;
    var k = btn.getAttribute('data-kpi-key');
    state.openKpiKey = (state.openKpiKey === k) ? null : k;
    state.kpiSearchQuery = '';
    var searchEl = document.getElementById('spKpiDrawerSearch');
    if (searchEl) searchEl.value = '';
    if (state.payload) renderFinancialKpis(state.payload);
  });
  document.getElementById('spKpiDrawerCloseBtn').addEventListener('click', function () {
    state.openKpiKey = null;
    if (state.payload) renderFinancialKpis(state.payload);
  });
  document.getElementById('spKpiDrawerSearch').addEventListener('input', function () {
    state.kpiSearchQuery = this.value || '';
    renderKpiDrawer();
  });

  document.getElementById('spAlertsGrid').addEventListener('click', function (e) {
    var a = e.target.closest('[data-jump-tab]');
    if (!a) return;
    var t = a.getAttribute('data-jump-tab');
    state.enlargedBox = t;
    state.enlargeSearchQuery = '';
    var es = document.getElementById('spEnlargeSearch');
    if (es) es.value = '';
    renderEnlargedBox();
  });

  // Hourly metric toggle
  document.querySelectorAll('[data-sp-metric]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var m = this.getAttribute('data-sp-metric');
      if (m === state.hourlyMetric) return;
      state.hourlyMetric = m;
      document.querySelectorAll('[data-sp-metric]').forEach(function (b) { b.classList.remove('active'); });
      this.classList.add('active');
      if (state.payload) renderHourlyChart((state.payload.operations && state.payload.operations.hourly) || []);
    });
  });

  // 6 Enlargeable Boxes: Search, Enlarge, Collapse & Activity chips
  document.getElementById('spLedgerSearch').addEventListener('input', function () {
    state.searchQuery = this.value || '';
    renderLedgers();
  });

  document.getElementById('spLedgerBoxesGrid').addEventListener('click', function (e) {
    var enl = e.target.closest('.sp-enlarge-btn');
    if (enl) {
      state.enlargedBox = enl.getAttribute('data-sp-enlarge');
      state.enlargeSearchQuery = state.searchQuery || '';
      var es = document.getElementById('spEnlargeSearch');
      if (es) es.value = state.enlargeSearchQuery;
      renderEnlargedBox();
      return;
    }
    var chip = e.target.closest('.sp-act-chip');
    if (chip) {
      state.activityCat = chip.getAttribute('data-act-cat') || 'all';
      renderLedgers();
      return;
    }
    if (e.target.closest('.sp-act-sort-btn')) {
      state.activitySort = state.activitySort === 'desc' ? 'asc' : 'desc';
      renderLedgers();
    }
  });

  document.getElementById('spEnlargeCloseBtn').addEventListener('click', function () {
    state.enlargedBox = null;
    document.getElementById('spEnlargeOverlay').classList.add('d-none');
  });
  document.getElementById('spEnlargeOverlay').addEventListener('click', function (e) {
    if (e.target === this) {
      state.enlargedBox = null;
      this.classList.add('d-none');
    }
    var chip = e.target.closest('.sp-act-chip');
    if (chip) {
      state.activityCat = chip.getAttribute('data-act-cat') || 'all';
      renderLedgers();
      return;
    }
    if (e.target.closest('.sp-act-sort-btn')) {
      state.activitySort = state.activitySort === 'desc' ? 'asc' : 'desc';
      renderLedgers();
    }
  });
  document.getElementById('spEnlargeSearch').addEventListener('input', function () {
    state.enlargeSearchQuery = this.value || '';
    renderEnlargedBox();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && state.enlargedBox) {
      state.enlargedBox = null;
      document.getElementById('spEnlargeOverlay').classList.add('d-none');
    }
  });

  // Dark mode chart re-theme
  new MutationObserver(function (muts) {
    for (var i = 0; i < muts.length; i++) {
      if (muts[i].attributeName === 'data-bs-theme' && state.payload) {
        renderHourlyChart((state.payload.operations && state.payload.operations.hourly) || []);
        break;
      }
    }
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-bs-theme'] });

  // Initial load
  fetchSpotlight(false, false);
})();
