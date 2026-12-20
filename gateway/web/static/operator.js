/* T10 Local Operator Panel controller — polls local PC Gateway every 500ms. */

(function () {
  const STATE_COLORS = {
    IDLE: "pill-muted",
    SHOWING: "pill-blue",
    AINPUT: "pill-cyan",
    BACTIVE: "pill-purple",
    PAUSED: "pill-amber",
    DONE: "pill-green",
    FAIL: "pill-red",
    OFFLINE: "pill-red",
  };

  let currentStatus = null;
  let mqttSimOffline = false;

  const $ = (id) => document.getElementById(id);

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

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function setFeedback(el, text, isError) {
    el.textContent = text;
    el.style.borderColor = isError ? "rgba(239, 68, 68, 0.55)" : "rgba(16, 185, 129, 0.45)";
    el.style.color = isError ? "#fca5a5" : "#a7f3d0";
  }

  async function sendCommand(method, params) {
    const fb = $("cmdFeedback");
    fb.textContent = `Đang gửi lệnh ${method}...`;
    try {
      const res = await fetch("/api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source: "LOCAL_T10",
          method,
          params: params || {},
        }),
      });
      const data = await res.json();
      if (data.ok) {
        setFeedback(
          fb,
          `[ACK] ${method} thành công | state=${data.state} | session=${data.session_id || "NONE"} | latency=${data.latency_ms}ms`,
          false
        );
      } else {
        setFeedback(
          fb,
          `[REJECTED] ${method} bị từ chối: ${data.error || "UNKNOWN"} | state=${data.state} | latency=${data.latency_ms}ms`,
          true
        );
      }
      await refreshAll();
    } catch (err) {
      setFeedback(fb, `[ERROR] Không thể gọi /api/command: ${err.message}`, true);
    }
  }

  async function triggerScenario(scenario) {
    const fb = $("scenarioFeedback");
    fb.textContent = `Đang chạy kịch bản [${scenario}]...`;
    try {
      const res = await fetch("/api/mock/scenario", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scenario, options: {} }),
      });
      const data = await res.json();
      if (res.ok && data.ok) {
        setFeedback(fb, data.message || `[MOCK] Kịch bản ${scenario} hoàn tất.`, false);
      } else {
        setFeedback(fb, `[LỖI] ${data.error || data.detail || "Không thể chạy kịch bản"}`, true);
      }
      await refreshAll();
    } catch (err) {
      setFeedback(fb, `[ERROR] Lỗi gọi kịch bản: ${err.message}`, true);
    }
  }

  async function toggleMqttOffline() {
    try {
      const res = await fetch("/api/mock/mqtt_offline", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ offline: !mqttSimOffline }),
      });
      if (res.ok) {
        const data = await res.json();
        mqttSimOffline = Boolean(data.mqtt && data.mqtt.simulated_offline);
        await refreshAll();
      }
    } catch (err) {
      console.error(err);
    }
  }

  function renderStatus(st) {
    currentStatus = st;
    const isMock = Boolean(st.mock_mode);

    // Mode Badge & Banner
    const modeBadge = $("modeBadge");
    if (isMock) {
      modeBadge.textContent = "MOCK MODE (MÔ PHỎNG)";
      modeBadge.className = "mode-badge mock";
      $("mockBanner").classList.remove("hidden");
      $("mockScenarioSection").classList.remove("hidden");
      $("btnToggleMqttOffline").classList.remove("hidden");
    } else {
      modeBadge.textContent = "LIVE MODE (TV2 GATEWAY)";
      modeBadge.className = "mode-badge live";
      $("mockBanner").classList.add("hidden");
      $("mockScenarioSection").classList.add("hidden");
      $("btnToggleMqttOffline").classList.add("hidden");
    }

    $("lastUpdated").textContent = formatGmt7(st.timestamp_utc);

    // 1. USB Serial / Gateway Core
    const serialOk = Boolean(st.serial_connected) && st.gateway_reachable !== false;
    $("ledSerial").className = "led " + (serialOk ? "on" : "off");
    $("pillSerial").className = "pill " + (serialOk ? "pill-green" : "pill-red");
    $("pillSerial").textContent = serialOk ? (isMock ? "MOCK OK" : "ONLINE") : "DISCONNECTED";
    $("metaSerial").textContent = serialOk
      ? (isMock ? "Mock Gateway API :8000" : `Gateway API ${st.gateway_api_url || ""}`)
      : (st.gateway_error || "Không kết nối được TV2 Gateway API");

    // 2. Node A ESP-NOW
    const nodeAOnline = st.node_a_online === true;
    const hbAge = typeof st.heartbeat_age_ms === "number" ? st.heartbeat_age_ms : null;
    const hbDisabledCountdown = isMock && st.heartbeat_enabled === false && nodeAOnline;

    if (hbDisabledCountdown) {
      $("ledNodeA").className = "led warn";
      $("pillNodeA").className = "pill pill-amber";
      $("pillNodeA").textContent = `MẤT HB (${hbAge}ms / 6000ms)`;
    } else if (nodeAOnline) {
      $("ledNodeA").className = "led on";
      $("pillNodeA").className = "pill pill-green";
      $("pillNodeA").textContent = "ONLINE";
    } else {
      $("ledNodeA").className = "led off";
      $("pillNodeA").className = "pill pill-red";
      $("pillNodeA").textContent = st.node_a_online === false ? "OFFLINE" : "UNKNOWN";
    }
    $("metaNodeA").textContent =
      hbAge !== null ? `Heartbeat age: ${hbAge} ms (ngưỡng 6000ms)` : "Chưa có dữ liệu heartbeat";

    // 3. MQTT CoreIOT
    const mqtt = st.mqtt || {};
    const mqttConnected = Boolean(st.mqtt_connected);
    const pending = Number(st.pending_sync_count || 0);
    mqttSimOffline = Boolean(mqtt.simulated_offline);

    $("ledMqtt").className = "led " + (mqttConnected ? "on" : "off");
    $("metaMqtt").textContent = mqttConnected
      ? `Connected ${mqtt.host}:${mqtt.port} | Synced: ${mqtt.total_synced_events || 0}`
      : (mqttSimOffline
          ? "Đang giả lập mất mạng MQTT (TC11)"
          : (mqtt.last_error || `Offline (${mqtt.host || "CoreIOT"})`));
    $("pillQueue").textContent = `Queue: ${pending}`;
    $("pillQueue").className = "pill " + (pending > 0 ? "pill-amber" : "pill-green");
    $("btnToggleMqttOffline").textContent = mqttSimOffline ? "Nối lại MQTT" : "Ngắt MQTT";

    // State & Progress
    const state = String(st.state || "IDLE").toUpperCase();
    const diff = Number(st.difficulty || 3);
    const seqLen = Number(st.seq_len ?? diff);
    const rounds = st.round == null ? diff : 3;
    const stepA = Number(st.step_a || 0);
    const stepB = Number(st.step_b || 0);
    const wrongA = Number(st.wrong_a || 0);
    const wrongB = Number(st.wrong_b || 0);
    const wrongTotal = Number(st.wrong_attempts != null ? st.wrong_attempts : wrongA + wrongB);

    const statePill = $("statePill");
    statePill.textContent = state;
    statePill.className = "pill " + (STATE_COLORS[state] || "pill-muted");

    $("sessionBadge").textContent = `Session: ${st.session_id || "NONE"}${st.round ? ` | Lượt ${st.round}/3` : ""}`;
    $("stepAText").textContent = `${stepA} / ${seqLen}`;
    $("stepBText").textContent = `${stepB} / ${rounds}`;
    $("barA").style.width = `${Math.min(100, Math.round((stepA / Math.max(1, seqLen)) * 100))}%`;
    $("barB").style.width = `${Math.min(100, Math.round((stepB / Math.max(1, rounds)) * 100))}%`;
    $("wrongA").textContent = String(wrongA);
    $("wrongB").textContent = String(wrongB);
    $("valDiff").textContent = `N = ${diff}`;
    $("valWrongTotal").textContent = `${wrongTotal} / 3`;
    $("valWrongTotal").style.color = wrongTotal >= 3 ? "#f87171" : wrongTotal >= 2 ? "#fbbf24" : "#e6edf7";
    $("valElapsed").textContent = st.elapsed_s != null ? `${Number(st.elapsed_s).toFixed(1)} s` : "0.0 s";

    // Valid-state locking on control buttons
    const canStart = ["IDLE", "DONE", "FAIL"].includes(state) && serialOk && nodeAOnline;
    const canPause = ["SHOWING", "AINPUT", "BACTIVE"].includes(state) && serialOk;
    const canResume = state === "PAUSED" && serialOk;
    const canDiff = ["IDLE", "DONE", "FAIL"].includes(state) && serialOk;

    $("btnStart").disabled = !canStart;
    $("btnPause").disabled = !canPause;
    $("btnResume").disabled = !canResume;
    $("btnReset").disabled = !serialOk;

    document.querySelectorAll(".diff-btn").forEach((btn) => {
      const val = Number(btn.dataset.diff);
      btn.classList.toggle("selected", val === diff);
      btn.disabled = !canDiff;
    });
  }

  function renderCommands(commands) {
    $("cmdCountPill").textContent = `${commands.length} lệnh`;
    const tbody = $("commandsBody");
    if (!commands.length) {
      tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--muted);">Chưa có lệnh nào được ghi nhận.</td></tr>';
      return;
    }

    tbody.innerHTML = commands
      .map((cmd) => {
        const st = String(cmd.status || "").toUpperCase();
        const stClass = st === "ACK" ? "pill-green" : st === "TIMEOUT" ? "pill-amber" : "pill-red";
        const srcClass = cmd.source === "COREIOT_RPC" ? "pill-purple" : "pill-blue";
        const errText = (cmd.response && cmd.response.error) ? cmd.response.error : "—";
        const paramsStr = cmd.params && Object.keys(cmd.params).length ? JSON.stringify(cmd.params) : "{}";
        const latStr = cmd.latency_ms != null ? `${cmd.latency_ms} ms` : "—";
        return `
          <tr>
            <td class="mono">${escapeHtml(formatGmt7(cmd.created_at_utc))}</td>
            <td class="mono">${escapeHtml(cmd.cmd_id)}</td>
            <td><span class="pill ${srcClass}">${escapeHtml(({LOCAL_T10: "Điều khiển trên PC", COREIOT_RPC: "CoreIOT", WEB_T07: "Web hộp B"})[cmd.source] || cmd.source)}</span></td>
            <td class="mono"><strong>${escapeHtml(cmd.method)}</strong></td>
            <td class="mono">${escapeHtml(paramsStr)}</td>
            <td><span class="pill ${stClass}">${escapeHtml(st)}</span></td>
            <td class="mono">${escapeHtml(latStr)}</td>
            <td class="mono" style="color:${errText === "—" ? "var(--muted)" : "#fca5a5"}">${escapeHtml(errText)}</td>
          </tr>
        `;
      })
      .join("");
  }

  async function refreshAll() {
    try {
      const [stRes, cmdRes] = await Promise.all([
        fetch("/api/status", { cache: "no-store" }),
        fetch("/api/commands?limit=20", { cache: "no-store" }),
      ]);
      if (!stRes.ok) {
        throw new Error("API trạng thái trả HTTP " + stRes.status);
      }
      const status = await stRes.json();
      try {
        renderStatus(status);
        if (cmdRes.ok) {
          const cmdJson = await cmdRes.json();
          renderCommands(cmdJson.commands || []);
        }
      } catch (err) {
        console.error("Không cập nhật được giao diện", err);
        $("cmdFeedback").textContent = "Lỗi cập nhật giao diện. Nhấn Ctrl+F5 để tải lại.";
      }
    } catch (err) {
      $("ledSerial").className = "led off";
      $("pillSerial").className = "pill pill-red";
      $("pillSerial").textContent = "Mất kết nối API";
    }
  }

  // Event bindings
  $("btnStart").addEventListener("click", () => {
    const diff = currentStatus ? currentStatus.difficulty : 3;
    sendCommand("START", { difficulty: diff });
  });
  $("btnPause").addEventListener("click", () => sendCommand("PAUSE", {}));
  $("btnResume").addEventListener("click", () => sendCommand("RESUME", {}));
  $("btnReset").addEventListener("click", () => sendCommand("RESET", {}));
  $("btnToggleMqttOffline").addEventListener("click", toggleMqttOffline);

  document.querySelectorAll(".diff-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendCommand("SET_DIFFICULTY", { difficulty: Number(btn.dataset.diff) });
    });
  });

  document.querySelectorAll("[data-scenario]").forEach((btn) => {
    btn.addEventListener("click", () => triggerScenario(btn.dataset.scenario));
  });

  // Start immediate load + 500ms polling
  refreshAll();
  setInterval(refreshAll, 500);
})();
