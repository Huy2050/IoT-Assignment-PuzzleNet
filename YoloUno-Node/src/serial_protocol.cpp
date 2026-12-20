#include "serial_protocol.h"

#include <ArduinoJson.h>
#include "game_state.h"
#include "box_b_live.h"

static uint32_t nextEvent = 0;
static String inputLine;
static bool overflowed = false;

struct PendingEvent {
  bool used = false;
  char id[32] = {};
  String json;
  uint32_t lastSend = 0;
};
static PendingEvent pending[MAX_PENDING];

struct CachedReply {
  String id;
  String json;
};
static CachedReply replyCache[CMD_HISTORY];
static uint8_t replyNext = 0;

static void sendJsonLine(const String &json) {
  String frame;
  if (!frame.reserve(json.length() + 1) || !frame.concat(json) ||
      !frame.concat('\n')) return;
  Serial.write(reinterpret_cast<const uint8_t *>(frame.c_str()), frame.length());
}

static void sendDocument(JsonDocument &doc) {
  String output;
  serializeJson(doc, output);
  sendJsonLine(output);
}

void sendReply(const String &commandId, bool accepted, const char *reason) {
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
  data["round"] = game.round;
  data["seq_len"] = game.n;
  data["retries_left"] = MAX_WRONG_ATTEMPTS - game.wrongA - game.wrongB;
  data["step_a"] = game.stepA;
  data["wrong_a"] = game.wrongA;
  data["wrong_b"] = game.wrongB;
  data["difficulty"] = configuredDifficulty;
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

static bool repeatCachedReply(const String &commandId) {
  for (auto &r : replyCache) {
    if (r.id.length() && r.id == commandId) {
      sendJsonLine(r.json);
      return true;
    }
  }
  return false;
}

// Best-effort retry queue. This is RAM only, NOT durable across reboot.
void sendEvent(const char *type, int value, const char *source,
               const char *session) {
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
  data["round"] = game.round;
  data["seq_len"] = game.n;
  data["retries_left"] = MAX_WRONG_ATTEMPTS - game.wrongA - game.wrongB;
  data["step_a"] = game.stepA;
  data["wrong_a"] = game.wrongA;
  data["wrong_b"] = game.wrongB;
  data["difficulty"] = configuredDifficulty;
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

static void ackEvent(const String &eventId) {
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

static void sendDebugAnswer(const String &id) {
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
  }
  numbers.add(game.secret);
  sendDocument(doc);
}

static void handleLine(const String &line) {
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
  if (radioCommandPending() && type != "STATUS") {
    if (!pendingRadioCommandMatches(id)) sendReply(id, false, "command_in_progress");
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
    if (n < MIN_DIFFICULTY || n > MAX_DIFFICULTY) { sendReply(id, false, "difficulty_out_of_range"); return; }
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
    game.stepA = game.n;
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
    if (difficulty < MIN_DIFFICULTY || difficulty > MAX_DIFFICULTY) {
      sendReply(id, false, "invalid_difficulty");
      return;
    }
    configuredDifficulty = difficulty;
    sendEvent("GAME_STATE");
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

void setupSerial() {
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  // HW CDC defaults to 256 bytes. Command and event frames can be larger.
  Serial.setTxBufferSize(2048);
#endif
  Serial.begin(SERIAL_BAUD);
#if ARDUINO_USB_CDC_ON_BOOT && ARDUINO_USB_MODE
  Serial.setTxTimeoutMs(20);
#endif
  inputLine.reserve(MAX_LINE);
}

void pollSerial() {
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
}
