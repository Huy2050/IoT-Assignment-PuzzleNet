#include <Arduino.h>
#include <ArduinoJson.h>  // ArduinoJson v7
#include "esp_system.h"

#include "box_b_config.h"
#include "game_controller_api.h"
#include "box_b_webserver.h"
#include <puzzlenet_wire.h>
#if PUZZLENET_LIVE || WEBSERVER_ENABLED
#include <WiFi.h>
#endif
#if PUZZLENET_LIVE
#include <esp_now.h>
#include <esp_wifi.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <freertos/queue.h>
#endif
// Serial protocol: exactly one JSON object per line; 115200 baud.
constexpr uint8_t LED_PIN = 48;
constexpr uint8_t MAX_STEPS = 6;
constexpr uint32_t HOLD_MS = 3000;
constexpr uint32_t RETRY_MS = 1500;
constexpr size_t MAX_LINE = 511;
constexpr uint8_t MAX_PENDING = 16;
constexpr uint8_t CMD_HISTORY = 8;

enum GameState { IDLE, SHOWING, A_INPUT, B_ACTIVE, PAUSED, COMPLETED, FAILED };

struct Session {
  char id[24];
  uint8_t n;
  uint8_t colors[MAX_STEPS];
  uint8_t numbers[MAX_STEPS];
  uint8_t stepB;
  uint8_t wrongB;
  uint8_t stepA;
  uint8_t wrongA;
  int knob;
  GameState state;
  GameState previousState;
  bool holding;
  bool releaseRequired;
  int releaseValue;
  uint32_t holdSince;
  uint32_t pauseSince;
};
Session game;
uint32_t nextSession = 0, nextEvent = 0, bootId = 0;
uint8_t configuredDifficulty = 3;
bool nodeAOnline = false;
bool servoReady = false;
String wifiMac;
int latestAdc = -1;
uint32_t wrongLedAt = 0;
bool wrongLedActive = false;

static void setLatch(bool unlocked) {
#if PUZZLENET_LIVE
  if (servoReady) {
    const int pulse = unlocked ? UNLOCK_US : LOCK_US;
    ledcWrite(SERVO_GPIO, static_cast<uint32_t>(pulse) * 4096 / 20000);
  }
#endif
  digitalWrite(LED_PIN, unlocked ? HIGH : LOW);
}

static void setKnob(int level) {
  if (game.knob != level) {
    game.knob = level;
    game.holding = false;
  }
}
String inputLine;
bool overflowed = false;

struct PendingEvent {
  bool used = false;
  char id[32] = {};
  String json;
  uint32_t lastSend = 0;
};
PendingEvent pending[MAX_PENDING];

struct CachedReply {
  String id;
  String json;
};
CachedReply replyCache[CMD_HISTORY];
uint8_t replyNext = 0;

const char *stateName(GameState s) {
  switch (s) {
    case IDLE: return "IDLE";
    case SHOWING: return "SHOWING";
    case A_INPUT: return "A_INPUT";
    case B_ACTIVE: return "B_ACTIVE";
    case PAUSED: return "PAUSED";
    case COMPLETED: return "COMPLETED";
    case FAILED: return "FAILED";
  }
  return "UNKNOWN";
}

static void sendJsonLine(const String &json) {
  String frame;
  if (!frame.reserve(json.length() + 1) || !frame.concat(json) ||
      !frame.concat('\n')) return;
  Serial.write(reinterpret_cast<const uint8_t *>(frame.c_str()), frame.length());
}

void sendDocument(JsonDocument &doc) {
  String output;
  serializeJson(doc, output);
  sendJsonLine(output);
}

void sendReply(const String &commandId, bool accepted, const char *reason = "") {
  JsonDocument doc;
  doc["v"] = 1;
  doc["type"] = "COMMAND_RESULT";
  doc["src"] = "B";
  doc["command_id"] = commandId;
  JsonObject data = doc["data"].to<JsonObject>();
  data["accepted"] = accepted;
  data["boot_id"] = bootId;
  data["state"] = stateName(game.state);
  data["session_id"] = game.id;
  data["step_b"] = game.stepB;
  data["step_a"] = game.stepA;
  data["wrong_a"] = game.wrongA;
  data["wrong_b"] = game.wrongB;
  data["difficulty"] = game.n ? game.n : configuredDifficulty;
  data["configured_difficulty"] = configuredDifficulty;
  data["node_a_online"] = nodeAOnline;
  data["node_b_online"] = true;
  if (wifiMac.length()) data["wifi_mac"] = wifiMac;
  if (latestAdc >= 0) data["knob_adc"] = latestAdc;
  if (!accepted) data["reason"] = reason;
  String output;
  serializeJson(doc, output);
  sendJsonLine(output);
  replyCache[replyNext].id = commandId;
  replyCache[replyNext].json = output;
  replyNext = (replyNext + 1) % CMD_HISTORY;
}

bool repeatCachedReply(const String &commandId) {
  for (auto &r : replyCache) {
    if (r.id.length() && r.id == commandId) {
      sendJsonLine(r.json);
      return true;
    }
  }
  return false;
}

// Best-effort retry queue. This is RAM only, NOT durable across reboot.
void sendEvent(const char *type, int value = -1, const char *source = "B",
               const char *session = nullptr) {
  int slot = -1;
  for (uint8_t i = 0; i < MAX_PENDING; ++i) {
    if (!pending[i].used) { slot = i; break; }
  }
  if (slot < 0) return; // Queue full: inspect during test; improve for production.

  JsonDocument doc;
  doc["v"] = 1;
  doc["src"] = source;
  doc["session_id"] = session ? session : game.id;
  char eventId[32];
  snprintf(eventId, sizeof(eventId), "B-%08lX-%08lX", (unsigned long)bootId, (unsigned long)++nextEvent);
  doc["event_id"] = eventId;
  doc["seq"] = nextEvent;
  doc["t_ms"] = millis();
  doc["type"] = type;
  JsonObject data = doc["data"].to<JsonObject>();
  data["state"] = stateName(game.state);
  data["step_b"] = game.stepB;
  data["step_a"] = game.stepA;
  data["wrong_a"] = game.wrongA;
  data["wrong_b"] = game.wrongB;
  data["difficulty"] = game.n ? game.n : configuredDifficulty;
  data["configured_difficulty"] = configuredDifficulty;
  data["node_a_online"] = nodeAOnline;
  data["node_b_online"] = true;
#if PUZZLENET_LIVE
  if (value >= 0 && strcmp(type, "B_STEP_OK") != 0) data["value"] = value;
#else
  if (value >= 0) data["value"] = value;
#endif

  pending[slot].used = true;
  strncpy(pending[slot].id, eventId, sizeof(pending[slot].id) - 1);
  pending[slot].json = "";
  serializeJson(doc, pending[slot].json);
  pending[slot].lastSend = millis();
  sendJsonLine(pending[slot].json);
}

void ackEvent(const String &eventId) {
  for (auto &event : pending) {
    if (event.used && eventId == event.id) {
      event.used = false;
      event.json = "";
      return;
    }
  }
}

void retryEvents() {
  uint32_t now = millis();
  for (auto &event : pending) {
    if (event.used && (uint32_t)(now - event.lastSend) >= RETRY_MS) {
      sendJsonLine(event.json);  // Same event_id on every retry.
      event.lastSend = now;
    }
  }
}

void resetGame() {
  memset(&game, 0, sizeof(game));
  game.state = IDLE;
  game.previousState = IDLE;
  game.knob = -1;
  setLatch(false);
#if PUZZLENET_LIVE
  if (WRONG_LED_GPIO >= 0) digitalWrite(WRONG_LED_GPIO, LOW);
  wrongLedActive = false;
#endif
}

void startGame(uint8_t difficulty, bool emit = true) {
  resetGame();
  configuredDifficulty = difficulty;
  ++nextSession;
  snprintf(game.id, sizeof(game.id), "S-%08lX-%08lX", (unsigned long)bootId, (unsigned long)nextSession);
  game.n = difficulty;
  for (uint8_t i = 0; i < game.n; ++i) {
    game.colors[i] = random(0, 4);
    do { game.numbers[i] = random(1, 10) * 10; }
    while (i > 0 && game.numbers[i] == game.numbers[i - 1]);
  }
  game.state = SHOWING;
  if (emit) sendEvent("GAME_STATE");
}

void updateGame() {
  if (game.state != B_ACTIVE || game.knob < 0) return;
  int value = game.knob;
  uint32_t now = millis();

  if (game.releaseRequired) {
    if (value == game.releaseValue) return;
    game.releaseRequired = false;
    game.holding = false;
  }
  if (!game.holding) {
    game.holding = true;
    game.holdSince = now;
    return;
  }
  if ((uint32_t)(now - game.holdSince) < HOLD_MS) return;
  game.holding = false;

  if (value == game.numbers[game.stepB]) {
    ++game.stepB;
    sendEvent("B_STEP_OK", value);
    if (game.stepB == game.n) {
      game.state = COMPLETED;
      setLatch(true);
      sendEvent("COMPLETE");
      return;
    }
  } else {
    ++game.wrongB;
#if PUZZLENET_LIVE
    if (WRONG_LED_GPIO >= 0) {
      digitalWrite(WRONG_LED_GPIO, HIGH);
      wrongLedAt = now;
      wrongLedActive = true;
    }
#endif
    sendEvent("B_WRONG", value);
    if (game.wrongB >= 3) {
      game.state = FAILED;
      sendEvent("FAIL");
      sendEvent("GAME_STATE");
      return;
    }
  }
  game.releaseRequired = true;
  game.releaseValue = value;
}

void sendDebugAnswer(const String &id) {
  // Test-only command: REMOVE from the final game firmware.
  JsonDocument doc;
  doc["v"] = 1;
  doc["type"] = "DEBUG_ANSWER";
  doc["command_id"] = id;
  doc["session_id"] = game.id;
  JsonArray colors = doc["colors"].to<JsonArray>();
  JsonArray numbers = doc["numbers"].to<JsonArray>();
  const char *names[] = {"RED", "BLUE", "YELLOW", "GREEN"};
  for (int i = 0; i < game.n; i++) {
    colors.add(names[game.colors[i]]);
    numbers.add(game.numbers[i]);
  }
  sendDocument(doc);
}

static void resumeGame() {
  if (game.holding) game.holdSince += millis() - game.pauseSince;
  game.state = game.previousState;
}

#if PUZZLENET_LIVE
#include "box_b_live.h"
#endif

// ============================================================================
// Hien thuc Game Controller API (game_controller_api.h) cho Webserver T07
// ============================================================================
GameStatusSnapshot gcGetStatus() {
  GameStatusSnapshot st{};
  snprintf(st.sessionId, sizeof(st.sessionId), "%s", game.id);
  st.state = stateName(game.state);
  st.difficulty = game.n ? game.n : configuredDifficulty;
  st.configuredDifficulty = configuredDifficulty;
  st.stepA = game.stepA;
  st.stepB = game.stepB;
  st.wrongA = game.wrongA;
  st.wrongB = game.wrongB;
  st.knob = game.knob;
  st.nodeAOnline = nodeAOnline;
  st.nodeBOnline = true;
#if PUZZLENET_LIVE
  st.liveMode = true;
  st.commandPending = pendingCommand.active;
#else
  st.liveMode = false;
  st.commandPending = false;
#endif
  st.bootId = bootId;
  snprintf(st.wifiMac, sizeof(st.wifiMac), "%s", wifiMac.c_str());
  String ip = getWebServerIp();
  snprintf(st.apIp, sizeof(st.apIp), "%s", ip.c_str());
  st.wifiChannel = WEBSERVER_AP_CHANNEL;
  return st;
}

#if PUZZLENET_LIVE
static GameCommandResult waitWebRadioCommand() {
  const uint32_t startedAt = millis();
  while (pendingCommand.active &&
         (uint32_t)(millis() - startedAt) < WEBSERVER_CMD_WAIT_MS) {
    tickLive();
    updateGame();
    retryEvents();
    delay(5);
  }
  if (pendingCommand.active) {
    finishRadioCommand(false, "node_a_ack_timeout");
  }
  return GameCommandResult{lastRadioCmdOk, lastRadioCmdReason, gcGetStatus()};
}
#endif

GameCommandResult gcStart(int difficulty) {
  if (difficulty < 3 || difficulty > 6) {
    return GameCommandResult{false, "difficulty_out_of_range", gcGetStatus()};
  }
  if (game.state != IDLE && game.state != COMPLETED && game.state != FAILED) {
    return GameCommandResult{false, "not_idle", gcGetStatus()};
  }
#if PUZZLENET_LIVE
  if (pendingCommand.active) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
  if (!nodeAOnline) {
    return GameCommandResult{false, "node_a_offline", gcGetStatus()};
  }
  startGame(static_cast<uint8_t>(difficulty), false);
  sendRadioCommand("WEB-START", MSG_CONFIG_SESSION, game.id, false);
  return waitWebRadioCommand();
#else
  startGame(static_cast<uint8_t>(difficulty), true);
  return GameCommandResult{true, "", gcGetStatus()};
#endif
}

GameCommandResult gcPause() {
  if (game.state != SHOWING && game.state != A_INPUT && game.state != B_ACTIVE) {
    return GameCommandResult{false, "cannot_pause", gcGetStatus()};
  }
#if PUZZLENET_LIVE
  if (pendingCommand.active) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
  game.previousState = game.state;
  game.pauseSince = millis();
  game.state = PAUSED;
  sendRadioCommand("WEB-PAUSE", MSG_PAUSE, game.id, false);
  return waitWebRadioCommand();
#else
  game.previousState = game.state;
  game.pauseSince = millis();
  game.state = PAUSED;
  sendEvent("GAME_STATE");
  return GameCommandResult{true, "", gcGetStatus()};
#endif
}

GameCommandResult gcResume() {
  if (game.state != PAUSED) {
    return GameCommandResult{false, "not_paused", gcGetStatus()};
  }
#if PUZZLENET_LIVE
  if (pendingCommand.active) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
  sendRadioCommand("WEB-RESUME", MSG_RESUME, game.id, false);
  return waitWebRadioCommand();
#else
  resumeGame();
  sendEvent("GAME_STATE");
  return GameCommandResult{true, "", gcGetStatus()};
#endif
}

GameCommandResult gcReset() {
#if PUZZLENET_LIVE
  if (pendingCommand.active) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
#endif
  char ended[sizeof(game.id)];
  memcpy(ended, game.id, sizeof(ended));
  resetGame();
  sendEvent("GAME_STATE", -1, "B", ended);
#if PUZZLENET_LIVE
  if (radioReady && nodeAOnline) {
    sendRadioCommand("WEB-RESET", MSG_RESET, ended, false);
    return waitWebRadioCommand();
  }
#endif
  return GameCommandResult{true, "", gcGetStatus()};
}

GameCommandResult gcSetDifficulty(int difficulty) {
  if (game.state != IDLE && game.state != COMPLETED && game.state != FAILED) {
    return GameCommandResult{false, "session_active", gcGetStatus()};
  }
  if (difficulty < 3 || difficulty > 6) {
    return GameCommandResult{false, "invalid_difficulty", gcGetStatus()};
  }
  configuredDifficulty = static_cast<uint8_t>(difficulty);
  return GameCommandResult{true, "", gcGetStatus()};
}

void handleLine(const String &line) {
  JsonDocument doc;
  DeserializationError error = deserializeJson(doc, line);
  if (error || !doc.is<JsonObject>()) return;
  if (!doc["v"].is<int>() || doc["v"].as<int>() != 1) return;
  if (!doc["type"].is<const char*>()) return;
  String type = doc["type"].as<String>();

  if (type == "EVENT_ACK") {
    if (doc["event_id"].is<const char*>()) ackEvent(doc["event_id"].as<String>());
    return;
  }

  if (!doc["command_id"].is<const char*>()) return;
  String id = doc["command_id"].as<String>();
  if (id.length() == 0 || id.length() > 64) return;
  if (repeatCachedReply(id)) return;
  JsonObject data = doc["data"].as<JsonObject>();
#if PUZZLENET_LIVE
  if (pendingCommand.active && type != "STATUS") {
    if (pendingCommand.id != id) sendReply(id, false, "command_in_progress");
    return;
  }
  if (type == "SHOW_DONE" || type == "A_SOLVED" || type == "KNOB" || type == "DEBUG_ANSWER") {
    sendReply(id, false, "mock_only");
    return;
  }
#endif

  if (type == "START") {
    if (!data["difficulty"].is<int>()) { sendReply(id, false, "invalid_difficulty"); return; }
    int n = data["difficulty"].as<int>();
    if (n < 3 || n > 6) { sendReply(id, false, "difficulty_out_of_range"); return; }
    if (game.state != IDLE && game.state != COMPLETED && game.state != FAILED) {
      sendReply(id, false, "not_idle"); return;
    }
#if PUZZLENET_LIVE
    if (!nodeAOnline) { sendReply(id, false, "node_a_offline"); return; }
    startGame(n, false);
    sendRadioCommand(id, MSG_CONFIG_SESSION, game.id);
#else
    startGame(n);
    sendReply(id, true);
#endif
  } else if (type == "SHOW_DONE") {
    if (game.state != SHOWING) { sendReply(id, false, "not_showing"); return; }
    game.state = A_INPUT;
    sendEvent("GAME_STATE");
    sendReply(id, true);
  } else if (type == "A_SOLVED") {
    if (game.state != A_INPUT) { sendReply(id, false, "not_a_input"); return; }
    game.state = B_ACTIVE;
    game.knob = -1;
    sendEvent("A_SOLVED");
    sendReply(id, true);
  } else if (type == "KNOB") {
    if (game.state != B_ACTIVE) { sendReply(id, false, "not_b_active"); return; }
    if (!data["value"].is<int>()) { sendReply(id, false, "invalid_value"); return; }
    int value = data["value"].as<int>();
    if (value < 0 || value > 100 || value % 10) { sendReply(id, false, "invalid_knob_level"); return; }
    setKnob(value);
    sendReply(id, true);
  } else if (type == "PAUSE") {
    if (game.state != SHOWING && game.state != A_INPUT && game.state != B_ACTIVE) {
      sendReply(id, false, "cannot_pause"); return;
    }
    game.previousState = game.state;
    game.pauseSince = millis();
    game.state = PAUSED;
#if PUZZLENET_LIVE
    sendRadioCommand(id, MSG_PAUSE, game.id);
#else
    sendReply(id, true);
#endif
  } else if (type == "RESUME") {
    if (game.state != PAUSED) { sendReply(id, false, "not_paused"); return; }
#if PUZZLENET_LIVE
    sendRadioCommand(id, MSG_RESUME, game.id);
#else
    resumeGame();
    sendReply(id, true);
#endif
  } else if (type == "RESET") {
    char ended[sizeof(game.id)];
    memcpy(ended, game.id, sizeof(ended));
    resetGame();
    sendEvent("GAME_STATE", -1, "B", ended);
#if PUZZLENET_LIVE
    sendRadioCommand(id, MSG_RESET, ended);
#else
    sendReply(id, true);
#endif
  } else if (type == "SET_DIFFICULTY") {
    if (game.state != IDLE && game.state != COMPLETED && game.state != FAILED) {
      sendReply(id, false, "session_active");
      return;
    }
    const int difficulty = data["difficulty"] | 0;
    if (difficulty < 3 || difficulty > 6) {
      sendReply(id, false, "invalid_difficulty");
      return;
    }
    configuredDifficulty = difficulty;
    sendReply(id, true);
  } else if (type == "STATUS") {
    sendReply(id, true);
  } else if (type == "DEBUG_ANSWER") {
    if (game.state == IDLE) { sendReply(id, false, "no_session"); return; }
    sendDebugAnswer(id);
    sendReply(id, true);
  } else {
    sendReply(id, false, "unknown_command");
  }
}

void setup() {
  pinMode(LED_PIN, OUTPUT);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  // HW CDC defaults to 256 bytes. Command and event frames can be larger.
  Serial.setTxBufferSize(2048);
#endif
  Serial.begin(115200);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  Serial.setTxTimeoutMs(20);
#endif
  bootId = esp_random();
  randomSeed(esp_random());
#if PUZZLENET_LIVE
  setupLive();
#endif
  setupWebServer();
#if WEBSERVER_ENABLED
  if (!wifiMac.length()) wifiMac = WiFi.macAddress();
#endif
  inputLine.reserve(MAX_LINE);
  resetGame();
  // No Serial.println(text) here: all output MUST be JSON Lines.
}

void loop() {
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n') {
      if (!overflowed && inputLine.length()) handleLine(inputLine);
      inputLine = "";
      overflowed = false;
    } else if (ch != '\r') {
      if (!overflowed && inputLine.length() < MAX_LINE) inputLine += ch;
      else overflowed = true;
    }
  }
#if PUZZLENET_LIVE
  tickLive();
#endif
  tickWebServer();
  updateGame();
  retryEvents();
  delay(5);
}
