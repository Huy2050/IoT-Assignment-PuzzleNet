#include "box_b_webserver.h"

#include <ArduinoJson.h>
#include <WebServer.h>
#include <WiFi.h>

#include "box_b_config.h"
#include "game_controller_api.h"

#if WEBSERVER_ENABLED

namespace {

WebServer g_server(WEBSERVER_PORT);
bool g_serverStarted = false;

const char kIndexHtml[] PROGMEM = R"rawliteral(<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PuzzleNet - Điều khiển hộp B</title>
<style>
  :root{--bg:#0f172a;--card:#1e293b;--border:#334155;--text:#f1f5f9;--muted:#94a3b8;
        --ok:#22c55e;--warn:#f59e0b;--err:#ef4444;--accent:#38bdf8;}
  *{box-sizing:border-box;margin:0;padding:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;}
  body{background:var(--bg);color:var(--text);padding:16px;max-width:760px;margin:0 auto;line-height:1.45;}
  header{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:14px;}
  h1{font-size:1.25rem;font-weight:700;}
  .badges{display:flex;flex-wrap:wrap;gap:6px;}
  .badge{padding:3px 10px;border-radius:999px;font-size:.78rem;font-weight:600;border:1px solid var(--border);background:#0b1220;}
  .badge.ok{border-color:var(--ok);color:var(--ok);}
  .badge.err{border-color:var(--err);color:var(--err);}
  .badge.info{border-color:var(--accent);color:var(--accent);}
  .card{background:var(--card);border:1px solid var(--border);border-radius:12px;padding:14px;margin-bottom:14px;}
  .card h2{font-size:.92rem;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;margin-bottom:10px;}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:10px;}
  .metric{background:#0f172a;border:1px solid var(--border);border-radius:8px;padding:10px;}
  .metric .k{font-size:.74rem;color:var(--muted);}
  .metric .v{font-size:1.12rem;font-weight:700;margin-top:2px;word-break:break-all;}
  .controls{display:flex;flex-wrap:wrap;gap:8px;align-items:center;}
  select,button{padding:9px 14px;border-radius:8px;border:1px solid var(--border);font-size:.9rem;font-weight:600;}
  select{background:#0f172a;color:var(--text);}
  button{cursor:pointer;background:#334155;color:var(--text);transition:opacity .15s;}
  button:hover{opacity:.88;}
  button:disabled{opacity:.45;cursor:not-allowed;}
  .btn-start{background:#16a34a;border-color:#16a34a;}
  .btn-pause{background:#d97706;border-color:#d97706;}
  .btn-resume{background:#0284c7;border-color:#0284c7;}
  .btn-reset{background:#dc2626;border-color:#dc2626;}
  .btn-diff{background:#475569;border-color:#64748b;}
  .note{font-size:.78rem;color:var(--muted);margin-top:8px;}
  #log{background:#020617;border:1px solid var(--border);border-radius:8px;padding:10px;
       font-family:ui-monospace,Consolas,monospace;font-size:.78rem;max-height:170px;overflow-y:auto;white-space:pre-wrap;}
  .meta{font-size:.78rem;color:var(--muted);display:flex;flex-wrap:wrap;gap:12px;margin-top:8px;}
</style>
</head>
<body>
<header>
  <h1>PuzzleNet &middot; Điều khiển hộp B</h1>
  <div class="badges">
    <span id="bMode" class="badge info">MODE: --</span>
    <span id="bNodeA" class="badge err">Node A: --</span>
    <span id="bNodeB" class="badge ok">Node B: ONLINE</span>
  </div>
</header>

<section class="card">
  <h2>Trạng thái phiên chơi</h2>
  <div class="grid">
    <div class="metric"><div class="k">State</div><div id="mState" class="v">--</div></div>
    <div class="metric"><div class="k">Session ID</div><div id="mSession" class="v">--</div></div>
    <div class="metric"><div class="k">Difficulty (N)</div><div id="mDiff" class="v">--</div></div>
    <div class="metric"><div class="k">Step A / B</div><div id="mStep" class="v">0 / 0</div></div>
    <div class="metric"><div class="k">Wrong A / B</div><div id="mWrong" class="v">0 / 0</div></div>
    <div class="metric"><div class="k">Knob Value</div><div id="mKnob" class="v">--</div></div>
  </div>
  <div class="meta">
    <span>Box B MAC: <strong id="mMac">--</strong></span>
    <span>AP IP: <strong id="mIp">--</strong></span>
    <span>Channel: <strong id="mCh">--</strong></span>
  </div>
  <p class="note">Bao mat: dap an chuoi mau va so bi mat khong bao gio duoc gui hoac hien thi tren Webserver.</p>
</section>

<section class="card">
  <h2>Điều khiển trò chơi</h2>
  <div class="controls">
    <label for="selDiff">Độ khó N:</label>
    <select id="selDiff">
      <option value="3">3 (De)</option>
      <option value="4">4 (Trung binh)</option>
      <option value="5">5 (Kho)</option>
      <option value="6">6 (Rat kho)</option>
    </select>
    <button class="btn-diff" onclick="setDifficulty()">Đặt độ khó</button>
    <button class="btn-start" onclick="sendCmd('/start',{difficulty:getDiff()})">Bắt đầu</button>
    <button class="btn-pause" onclick="sendCmd('/pause',{})">Tạm dừng</button>
    <button class="btn-resume" onclick="sendCmd('/resume',{})">Tiếp tục</button>
    <button class="btn-reset" onclick="sendCmd('/reset',{})">Đặt lại</button>
  </div>
</section>

<section class="card">
  <h2>Kết quả điều khiển</h2>
  <div id="log">San sang. Dang tai trang thai tu GET /status ...</div>
</section>

<script>
const $ = id => document.getElementById(id);
let polling = false;
let diffInitialized = false;

function getDiff(){ return parseInt($('selDiff').value, 10) || 3; }

function appendLog(msg){
  const el = $('log');
  const t = new Date().toLocaleTimeString();
  el.textContent = '[' + t + '] ' + msg + '\n' + el.textContent;
}

function renderStatus(s){
  if(!s) return;
  $('mState').textContent = s.state || '--';
  $('mSession').textContent = s.session_id || '(none)';
  $('mDiff').textContent = (s.difficulty || s.configured_difficulty || '--') + ' (cfg: ' + (s.configured_difficulty || '--') + ')';
  $('mStep').textContent = 'Luot ' + (s.round ?? 0) + '/3 | A: ' + s.step_a + '/' + s.seq_len + ' | B: ' + s.step_b + '/3';
  $('mWrong').textContent = 'A: ' + s.wrong_a + ' | B: ' + s.wrong_b + ' | Con: ' + s.retries_left;
  $('mKnob').textContent = (s.knob !== undefined && s.knob >= 0) ? s.knob : '--';
  $('mMac').textContent = s.wifi_mac || '--';
  $('mIp').textContent = s.ap_ip || '--';
  $('mCh').textContent = s.wifi_channel ?? '--';

  $('bMode').textContent = 'MODE: ' + (s.mode || '--');
  const aOn = !!s.node_a_online;
  $('bNodeA').textContent = 'Node A: ' + (aOn ? 'ONLINE' : 'OFFLINE');
  $('bNodeA').className = 'badge ' + (aOn ? 'ok' : 'err');

  if(!diffInitialized && s.configured_difficulty >= 3 && s.configured_difficulty <= 6){
    $('selDiff').value = String(s.configured_difficulty);
    diffInitialized = true;
  }
}

async function pollStatus(){
  if(polling) return;
  polling = true;
  try{
    const res = await fetch('/status', {cache:'no-store'});
    if(res.ok){
      const data = await res.json();
      renderStatus(data);
    }
  }catch(e){
    $('bNodeB').textContent = 'Node B: LOST';
    $('bNodeB').className = 'badge err';
  }finally{
    polling = false;
  }
}

async function sendCmd(path, body){
  try{
    const res = await fetch(path, {
      method: 'POST',
      headers: {'Content-Type':'application/json'},
      body: JSON.stringify(body)
    });
    const data = await res.json();
    appendLog('POST ' + path + ' -> HTTP ' + res.status + ' | ok=' + data.ok + (data.reason ? ' reason=' + data.reason : ''));
    if(data.status) renderStatus(data.status);
  }catch(e){
    appendLog('POST ' + path + ' -> ERROR: ' + e.message);
  }
}

function setDifficulty(){
  sendCmd('/difficulty', {difficulty: getDiff()});
}

pollStatus();
setInterval(pollStatus, 1000);
</script>
</body>
</html>)rawliteral";

void addCorsHeaders() {
  g_server.sendHeader("Access-Control-Allow-Origin", "*");
  g_server.sendHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
  g_server.sendHeader("Access-Control-Allow-Headers", "Content-Type");
}

void writeStatusObject(JsonObject obj, const GameStatusSnapshot &st) {
  obj["v"] = 1;
  obj["session_id"] = st.sessionId;
  obj["state"] = st.state;
  obj["difficulty"] = st.difficulty;
  obj["configured_difficulty"] = st.configuredDifficulty;
  obj["round"] = st.round;
  obj["seq_len"] = st.seqLen;
  obj["retries_left"] = st.retriesLeft;
  obj["step_a"] = st.stepA;
  obj["step_b"] = st.stepB;
  obj["wrong_a"] = st.wrongA;
  obj["wrong_b"] = st.wrongB;
  obj["knob"] = st.knob;
  obj["node_a_online"] = st.nodeAOnline;
  obj["node_b_online"] = st.nodeBOnline;
  obj["mode"] = st.liveMode ? "LIVE" : "MOCK";
  obj["command_pending"] = st.commandPending;
  obj["boot_id"] = st.bootId;
  obj["wifi_mac"] = st.wifiMac;
  obj["ap_ip"] = st.apIp;
  obj["wifi_channel"] = st.wifiChannel;
}

void sendJsonResponse(int httpCode, const JsonDocument &doc) {
  addCorsHeaders();
  String payload;
  serializeJson(doc, payload);
  g_server.send(httpCode, "application/json", payload);
}

int mapRejectHttpCode(const char *reason) {
  if (!reason) return 409;
  if (!strcmp(reason, "invalid_difficulty") ||
      !strcmp(reason, "difficulty_out_of_range") ||
      !strcmp(reason, "missing_difficulty")) {
    return 400;
  }
  return 409;
}

void sendCommandJson(const char *commandName, const GameCommandResult &res) {
  JsonDocument doc;
  doc["v"] = 1;
  doc["ok"] = res.accepted;
  doc["command"] = commandName;
  if (!res.accepted && res.reason && res.reason[0]) {
    doc["reason"] = res.reason;
  }
  JsonObject statusObj = doc["status"].to<JsonObject>();
  writeStatusObject(statusObj, res.status);
  sendJsonResponse(res.accepted ? 200 : mapRejectHttpCode(res.reason), doc);
}

// Doc tham so "difficulty" tu JSON body hoac query/form parameter.
bool extractDifficultyParam(int defaultValue, bool required, int &outDifficulty) {
  if (g_server.hasArg("plain")) {
    String body = g_server.arg("plain");
    body.trim();
    if (body.length() > 0) {
      JsonDocument reqDoc;
      if (deserializeJson(reqDoc, body) == DeserializationError::Ok && reqDoc.is<JsonObject>()) {
        if (reqDoc["difficulty"].is<int>()) {
          outDifficulty = reqDoc["difficulty"].as<int>();
          return true;
        }
        if (reqDoc["difficulty"].is<const char *>()) {
          outDifficulty = atoi(reqDoc["difficulty"].as<const char *>());
          return true;
        }
      }
    }
  }
  if (g_server.hasArg("difficulty")) {
    outDifficulty = g_server.arg("difficulty").toInt();
    return true;
  }
  if (required) {
    return false;
  }
  outDifficulty = defaultValue;
  return true;
}

void handleRoot() {
  addCorsHeaders();
  g_server.send_P(200, "text/html; charset=utf-8", kIndexHtml);
}

void handleStatus() {
  JsonDocument doc;
  writeStatusObject(doc.to<JsonObject>(), gcGetStatus());
  sendJsonResponse(200, doc);
}

void handleStart() {
  const GameStatusSnapshot current = gcGetStatus();
  int difficulty = current.configuredDifficulty;
  if (!extractDifficultyParam(current.configuredDifficulty, false, difficulty)) {
    GameCommandResult err{false, "invalid_difficulty", current};
    sendCommandJson("START", err);
    return;
  }
  sendCommandJson("START", gcStart(difficulty));
}

void handlePause() {
  sendCommandJson("PAUSE", gcPause());
}

void handleResume() {
  sendCommandJson("RESUME", gcResume());
}

void handleReset() {
  sendCommandJson("RESET", gcReset());
}

void handleDifficulty() {
  int difficulty = 0;
  if (!extractDifficultyParam(0, true, difficulty)) {
    GameCommandResult err{false, "missing_difficulty", gcGetStatus()};
    sendCommandJson("SET_DIFFICULTY", err);
    return;
  }
  sendCommandJson("SET_DIFFICULTY", gcSetDifficulty(difficulty));
}

void handleNotFound() {
  addCorsHeaders();
  if (g_server.method() == HTTP_OPTIONS) {
    g_server.send(204);
    return;
  }
  JsonDocument doc;
  doc["v"] = 1;
  doc["ok"] = false;
  doc["reason"] = "not_found";
  sendJsonResponse(404, doc);
}

}  // namespace

void setupWebServer() {
  if (g_serverStarted) return;

  // Dam bao SoftAP dang chay tren dung kenh co dinh (khop ESP-NOW kenh 1).
  // Trong LIVE mode, setupLive() da bat WIFI_AP_STA + softAP truoc esp_now_init().
  // Trong MOCK mode, khoi tao WIFI_AP_STA + softAP tai day de test doc lap 1 board.
  const wifi_mode_t mode = WiFi.getMode();
  if (mode != WIFI_MODE_APSTA && mode != WIFI_MODE_AP) {
    WiFi.mode(WIFI_AP_STA);
    WiFi.softAP(WEBSERVER_AP_SSID, WEBSERVER_AP_PASS, WEBSERVER_AP_CHANNEL, 0,
                WEBSERVER_AP_MAX_CONN);
  }

  g_server.on("/", HTTP_GET, handleRoot);
  g_server.on("/status", HTTP_GET, handleStatus);
  g_server.on("/start", HTTP_POST, handleStart);
  g_server.on("/pause", HTTP_POST, handlePause);
  g_server.on("/resume", HTTP_POST, handleResume);
  g_server.on("/reset", HTTP_POST, handleReset);
  g_server.on("/difficulty", HTTP_POST, handleDifficulty);
  g_server.onNotFound(handleNotFound);

  g_server.begin();
  g_serverStarted = true;
}

void tickWebServer() {
  if (g_serverStarted) {
    g_server.handleClient();
  }
}

String getWebServerIp() {
  return WiFi.softAPIP().toString();
}

#else

void setupWebServer() {}
void tickWebServer() {}
String getWebServerIp() { return String(""); }

#endif  // WEBSERVER_ENABLED
