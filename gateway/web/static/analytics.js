/* N06 Event Analytics Dashboard controller — SQLite persistent filters, charts & CSV export. */

(function () {
  const DETECTOR_TYPES = new Set([
    "WRONG_STREAK_WARNING",
    "SESSION_COMPLETED",
    "SESSION_FAILED",
    "NODE_A_DISCONNECTED",
    "NODE_A_RECOVERED",
    "RPC_EXECUTION_ERROR",
  ]);

  const $ = (id) => document.getElementById(id);
  let lastSummary = null;

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatGmt7(isoStr) {
    if (!isoStr) return "--";
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return isoStr;
    return d.toLocaleString("vi-VN", {
      timeZone: "Asia/Ho_Chi_Minh",
      hour12: false,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  }

  function localInputToUtcIso(localVal) {
    if (!localVal) return "";
    // datetime-local gives YYYY-MM-DDTHH:mm in browser local timezone -> convert to UTC ISO
    const d = new Date(localVal);
    if (Number.isNaN(d.getTime())) return "";
    return d.toISOString();
  }

  function getFilterQueryParams() {
    const params = new URLSearchParams();
    const evType = $("filterType").value.trim();
    const sess = $("filterSession").value.trim();
    const fromUtc = localInputToUtcIso($("filterFrom").value);
    const toUtc = localInputToUtcIso($("filterTo").value);

    if (evType) params.set("event_type", evType);
    if (sess) params.set("session_id", sess);
    if (fromUtc) params.set("from_utc", fromUtc);
    if (toUtc) params.set("to_utc", toUtc);
    return params;
  }

  function syncFiltersFromUrl() {
    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get("event_type")) $("filterType").value = urlParams.get("event_type");
    if (urlParams.get("session_id")) $("filterSession").value = urlParams.get("session_id");
  }

  function pushFiltersToUrl() {
    const params = new URLSearchParams();
    const evType = $("filterType").value.trim();
    const sess = $("filterSession").value.trim();
    if (evType) params.set("event_type", evType);
    if (sess) params.set("session_id", sess);
    const qs = params.toString();
    const nextUrl = qs ? `${window.location.pathname}?${qs}` : window.location.pathname;
    window.history.replaceState(null, "", nextUrl);
  }

  function eventBadgeClass(evType) {
    if (evType === "SESSION_COMPLETED" || evType === "COMPLETE" || evType === "NODE_A_RECOVERED") {
      return "pill-green";
    }
    if (
      evType === "SESSION_FAILED" ||
      evType === "NODE_A_DISCONNECTED" ||
      evType === "OFFLINE" ||
      evType === "RPC_EXECUTION_ERROR" ||
      evType === "TIMEOUT"
    ) {
      return "pill-red";
    }
    if (evType === "WRONG_STREAK_WARNING" || evType === "A_WRONG" || evType === "B_WRONG") {
      return "pill-amber";
    }
    if (evType === "A_SOLVED" || evType === "B_STEP_OK") {
      return "pill-cyan";
    }
    return "pill-blue";
  }

  function summarizePayload(ev) {
    const payload = ev.payload || {};
    const data = payload.data && typeof payload.data === "object" ? payload.data : payload;
    if (data.message) {
      return data.message;
    }
    const keys = [
      "state",
      "difficulty",
      "step_a",
      "step_b",
      "wrong_attempts",
      "node_a_online",
      "reason",
      "duration_a_s",
      "duration_b_s",
      "rpc_latency_ms",
      "error",
      "action",
    ];
    const parts = [];
    keys.forEach((k) => {
      if (data[k] !== undefined && data[k] !== null) {
        parts.push(`${k}=${JSON.stringify(data[k])}`);
      }
    });
    return parts.length ? parts.join(", ") : JSON.stringify(data);
  }

  function renderSummaryAndCharts(summary) {
    lastSummary = summary;
    const isMock = Boolean(summary.mock_mode);
    const badge = $("modeBadge");
    if (isMock) {
      badge.textContent = "MOCK MODE (SQLITE BỀN)";
      badge.className = "mode-badge mock";
      $("mockBanner").classList.remove("hidden");
    } else {
      badge.textContent = "LIVE MODE (TV2 + SQLITE)";
      badge.className = "mode-badge live";
      $("mockBanner").classList.add("hidden");
    }

    $("kpiTotalEvents").textContent = String(summary.total_events || 0);
    $("kpiUnsynced").textContent = `Chờ sync CoreIOT: ${summary.unsynced_events || 0}`;
    $("kpiDetected").textContent = String(summary.detected_events || 0);
    $("kpiWinLoss").textContent = `${summary.total_wins || 0} / ${summary.total_losses || 0}`;
    $("kpiWinRate").textContent = `Tỷ lệ thắng: ${summary.win_rate_pct || 0}% (${summary.total_sessions || 0} phiên)`;
    $("kpiAvgA").textContent = `${Number(summary.avg_duration_a_s || 0).toFixed(1)} s`;
    $("kpiAvgB").textContent = `${Number(summary.avg_duration_b_s || 0).toFixed(1)} s`;
    $("kpiDupDb").textContent = String(summary.duplicate_rows_in_db || 0);
    const rpcStats = summary.rpc_latency_stats || {};
    $("kpiRpcAvg").textContent =
      rpcStats.mean_ms != null
        ? `RPC TB: ${rpcStats.mean_ms} ms (p95: ${rpcStats.p95_ms} ms)`
        : "RPC TB: -- ms";

    // Populate session datalist
    const dl = $("sessionList");
    const sessions = summary.available_sessions || [];
    dl.innerHTML = sessions.map((s) => `<option value="${escapeHtml(s)}"></option>`).join("");

    // Chart 1: Events by type
    const byTypeObj = summary.events_by_type || {};
    const typeItems = Object.entries(byTypeObj).map(([k, v]) => ({
      label: k,
      value: v,
      highlight: DETECTOR_TYPES.has(k),
      color: DETECTOR_TYPES.has(k) ? "#f59e0b" : "#3b82f6",
    }));
    window.PuzzleCharts.drawHorizontalBarChart($("chartByType"), typeItems, {
      emptyText: "Chưa có sự kiện phù hợp bộ lọc",
    });

    // Chart 2: Win / Loss by difficulty 3..6
    const wl = summary.win_loss_by_difficulty || {};
    const diffs = ["3", "4", "5", "6"];
    window.PuzzleCharts.drawGroupedBarChart(
      $("chartWinLoss"),
      diffs.map((d) => `N=${d}`),
      [
        { name: "Thắng (DONE)", color: "#10b981", values: diffs.map((d) => (wl[d] ? wl[d].win : 0)) },
        { name: "Thua (FAIL)", color: "#ef4444", values: diffs.map((d) => (wl[d] ? wl[d].loss : 0)) },
      ],
      { emptyText: "Chưa có phiên hoàn thành/thất bại" }
    );

    // Chart 3: Avg Duration A vs B + recent sessions
    const recent = summary.recent_session_durations || [];
    const durCats = ["Trung bình", ...recent.slice(-5).map((r) => r.session_id)];
    const durA = [Number(summary.avg_duration_a_s || 0), ...recent.slice(-5).map((r) => Number(r.duration_a_s || 0))];
    const durB = [Number(summary.avg_duration_b_s || 0), ...recent.slice(-5).map((r) => Number(r.duration_b_s || 0))];
    window.PuzzleCharts.drawGroupedBarChart(
      $("chartDuration"),
      durCats,
      [
        { name: "Hộp A (s)", color: "#06b6d4", values: durA },
        { name: "Hộp B (s)", color: "#10b981", values: durB },
      ],
      { unit: "s", emptyText: "Chưa có dữ liệu thời gian A/B" }
    );
  }

  function renderEventsTable(events) {
    $("eventCountPill").textContent = `${events.length} bản ghi`;
    const tbody = $("eventsBody");
    if (!events.length) {
      tbody.innerHTML =
        '<tr><td colspan="7" style="text-align:center;color:var(--muted);">Không có sự kiện nào khớp bộ lọc hiện tại.</td></tr>';
      return;
    }

    tbody.innerHTML = events
      .map((ev) => {
        const synced = Number(ev.synced_coreiot) === 1;
        const syncBadge = synced
          ? '<span class="pill pill-green">Synced (1)</span>'
          : '<span class="pill pill-amber">Pending (0)</span>';
        const isDet = DETECTOR_TYPES.has(ev.event_type);
        return `
          <tr>
            <td class="mono" title="${escapeHtml(ev.received_at_utc)}">${escapeHtml(formatGmt7(ev.received_at_utc))}</td>
            <td class="mono">${escapeHtml(ev.event_id)}</td>
            <td class="mono">${escapeHtml(ev.session_id || "—")}</td>
            <td class="mono">${escapeHtml(ev.src)}</td>
            <td>
              <span class="pill ${eventBadgeClass(ev.event_type)}">${escapeHtml(ev.event_type)}</span>
              ${isDet ? '<span class="pill pill-purple" style="margin-left:4px;">N06</span>' : ""}
            </td>
            <td>${syncBadge}</td>
            <td class="json-summary">${escapeHtml(summarizePayload(ev))}</td>
          </tr>
        `;
      })
      .join("");
  }

  async function loadAnalytics() {
    const params = getFilterQueryParams();
    const qs = params.toString();
    const evParams = new URLSearchParams(params);
    evParams.set("limit", "200");

    try {
      const [sumRes, evRes] = await Promise.all([
        fetch(`/api/analytics/summary${qs ? "?" + qs : ""}`, { cache: "no-store" }),
        fetch(`/api/analytics/events?${evParams.toString()}`, { cache: "no-store" }),
      ]);
      if (sumRes.ok) {
        renderSummaryAndCharts(await sumRes.json());
      }
      if (evRes.ok) {
        const evJson = await evRes.json();
        renderEventsTable(evJson.events || []);
      }
    } catch (err) {
      console.error("Failed to load analytics:", err);
    }
  }

  $("filterForm").addEventListener("submit", (e) => {
    e.preventDefault();
    pushFiltersToUrl();
    loadAnalytics();
  });

  $("btnResetFilter").addEventListener("click", () => {
    $("filterType").value = "";
    $("filterSession").value = "";
    $("filterFrom").value = "";
    $("filterTo").value = "";
    pushFiltersToUrl();
    loadAnalytics();
  });

  $("btnRefresh").addEventListener("click", loadAnalytics);

  $("btnExportCsv").addEventListener("click", () => {
    const params = getFilterQueryParams();
    const qs = params.toString();
    window.location.href = `/api/analytics/export${qs ? "?" + qs : ""}`;
  });

  window.addEventListener("resize", () => {
    if (lastSummary) renderSummaryAndCharts(lastSummary);
  });

  syncFiltersFromUrl();
  loadAnalytics();
})();
