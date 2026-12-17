#pragma once

struct RadioCommand {
  bool active = false;
  bool emitSerialReply = true;
  String id;
  EspNowPacket packet{};
  uint32_t sentAt = 0;
  uint8_t retries = 0;
};

static RadioCommand pendingCommand;
static bool lastRadioCmdOk = false;
static const char *lastRadioCmdReason = "";
static QueueHandle_t radioRx = nullptr;
static uint32_t radioSeq = 0;
static uint32_t lastPeerAt = 0;
static uint32_t lastHelloAt = 0;
static uint32_t lastInputAt = 0;
static bool radioReady = false;
static bool lcdReady = false;
static LiquidCrystal_I2C lcd(LCD_ADDRESS, 16, 2);

struct SeenPacket {
  char session[ESPNOW_MAX_SESSION_ID_LEN]{};
  uint32_t seq = 0;
};
static SeenPacket seen[ESPNOW_DEDUP_CACHE_SIZE];
static size_t seenIndex = 0;

static EspNowPacket newPacket(uint8_t type, const char *session) {
  EspNowPacket pkt{};
  pkt.version = ESPNOW_PROTOCOL_VERSION;
  pkt.src = ESPNOW_NODE_ID_B;
  pkt.type = type;
  pkt.seq = ++radioSeq;
  pkt.tMs = millis();
  snprintf(pkt.sessionId, sizeof(pkt.sessionId), "%s", session);
  return pkt;
}

static void transmit(const EspNowPacket &pkt) {
  if (radioReady) esp_now_send(NODE_A_MAC, reinterpret_cast<const uint8_t *>(&pkt), sizeof(pkt));
}

static void sendRadioAck(const EspNowPacket &received, uint8_t status) {
  auto pkt = newPacket(MSG_ACK, received.sessionId);
  pkt.ackSeq = received.seq;
  pkt.statusCode = status;
  transmit(pkt);
}

static void sendRadioCommand(const String &id, uint8_t type, const char *session,
                             bool emitSerialReply = true) {
  pendingCommand = RadioCommand{};
  pendingCommand.id = id;
  pendingCommand.emitSerialReply = emitSerialReply;
  pendingCommand.packet = newPacket(type, session);
  if (type == MSG_CONFIG_SESSION) {
    pendingCommand.packet.seqLen = game.n;
    memcpy(pendingCommand.packet.colors, game.colors, game.n);
    memcpy(pendingCommand.packet.numbers, game.numbers, game.n);
  }
  pendingCommand.active = true;
  pendingCommand.sentAt = millis();
  transmit(pendingCommand.packet);
}

static void finishRadioCommand(bool ok, const char *reason) {
  const uint8_t type = pendingCommand.packet.type;
  const String id = pendingCommand.id;
  const bool emitSerialReply = pendingCommand.emitSerialReply;
  pendingCommand.active = false;
  lastRadioCmdOk = ok;
  lastRadioCmdReason = ok ? "" : (reason ? reason : "unknown_error");
  if (!ok && type == MSG_CONFIG_SESSION) resetGame();
  if (ok && type == MSG_RESUME && game.state == PAUSED) resumeGame();
  if ((ok && type != MSG_RESET) || (!ok && type == MSG_PAUSE)) sendEvent("GAME_STATE");
  if (emitSerialReply) sendReply(id, ok, reason);
}

static void receiveRadio(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
  if (!info || !data || len != sizeof(EspNowPacket) || memcmp(info->src_addr, NODE_A_MAC, 6)) return;
  EspNowPacket pkt{};
  memcpy(&pkt, data, sizeof(pkt));
  xQueueSend(radioRx, &pkt, 0);
}

static void handleRadio(const EspNowPacket &pkt) {
  if (pkt.src != ESPNOW_NODE_ID_A || pkt.version != ESPNOW_PROTOCOL_VERSION ||
      !memchr(pkt.sessionId, '\0', sizeof(pkt.sessionId))) return;
  lastPeerAt = millis();
  if (!nodeAOnline) {
    nodeAOnline = true;
    sendEvent("ONLINE", -1, "A");
  }
  if (pkt.type == MSG_ACK) {
    if (pendingCommand.active && pkt.ackSeq == pendingCommand.packet.seq &&
        !strcmp(pkt.sessionId, pendingCommand.packet.sessionId)) {
      finishRadioCommand(pkt.statusCode == ACK_OK || pkt.statusCode == ACK_ERR_DUPLICATE,
                         "node_a_rejected");
    }
    return;
  }
  if (pkt.type == MSG_HELLO) {
    sendRadioAck(pkt, ACK_OK);
    return;
  }
  if (pkt.type == MSG_HEARTBEAT) {
    sendRadioAck(pkt, ACK_OK);
    if (!game.id[0] || strcmp(pkt.sessionId, game.id)) return;
    if (!pendingCommand.active && game.state == SHOWING && pkt.nodeState == NODE_A_INPUT) {
      game.state = A_INPUT;
      sendEvent("GAME_STATE");
    }
    return;
  }
  if (!game.id[0] || strcmp(pkt.sessionId, game.id)) {
    sendRadioAck(pkt, ACK_ERR_BAD_SESSION);
    return;
  }
  for (const auto &entry : seen) {
    if (entry.seq == pkt.seq && !strcmp(entry.session, pkt.sessionId)) {
      sendRadioAck(pkt, ACK_ERR_DUPLICATE);
      return;
    }
  }
  if (pkt.type != MSG_A_INPUT_OK && pkt.type != MSG_A_WRONG && pkt.type != MSG_A_SOLVED) {
    sendRadioAck(pkt, ACK_ERR_INVALID_STATE);
    return;
  }
  GameState &aPhase = game.state == PAUSED ? game.previousState : game.state;
  if (aPhase != SHOWING && aPhase != A_INPUT) {
    sendRadioAck(pkt, ACK_ERR_INVALID_STATE);
    return;
  }
  if ((pkt.type == MSG_A_INPUT_OK && (pkt.step == 0 || pkt.step > game.n)) ||
      (pkt.type == MSG_A_WRONG && (pkt.attempts == 0 || pkt.attempts > 3))) {
    sendRadioAck(pkt, ACK_ERR_INVALID_STATE);
    return;
  }
  if (pendingCommand.active && pendingCommand.packet.type == MSG_CONFIG_SESSION) {
    finishRadioCommand(true, "");
  }
  if (aPhase == SHOWING) aPhase = A_INPUT;
  if (pkt.type == MSG_A_INPUT_OK) {
    game.stepA = pkt.step;
    sendEvent("A_INPUT_OK", -1, "A");
  } else if (pkt.type == MSG_A_WRONG) {
    game.stepA = 0;
    game.wrongA = pkt.attempts;
    sendEvent("A_WRONG", -1, "A");
    if (game.wrongA == 3) {
      game.state = FAILED;
      sendEvent("FAIL", -1, "A");
    }
  } else {
    game.stepA = game.n;
    aPhase = B_ACTIVE;
    game.knob = -1;
    sendEvent("A_SOLVED", -1, "A");
  }
  seen[seenIndex].seq = pkt.seq;
  memcpy(seen[seenIndex].session, pkt.sessionId, sizeof(pkt.sessionId));
  seenIndex = (seenIndex + 1) % ESPNOW_DEDUP_CACHE_SIZE;
  sendRadioAck(pkt, ACK_OK);
}

static void setupLive() {
  if (WRONG_LED_GPIO >= 0) pinMode(WRONG_LED_GPIO, OUTPUT);
  if (SERVO_GPIO >= 0 && SERVO_GPIO != LED_PIN) {
    servoReady = ledcAttach(SERVO_GPIO, 50, 12);
  }
  if (LCD_SDA_GPIO >= 0 && LCD_SCL_GPIO >= 0) {
    lcdReady = Wire.begin(LCD_SDA_GPIO, LCD_SCL_GPIO);
    if (lcdReady) {
      Wire.beginTransmission(LCD_ADDRESS);
      lcdReady = Wire.endTransmission() == 0;
    }
    if (lcdReady) { lcd.begin(); lcd.backlight(); }
  }
#if WEBSERVER_ENABLED
  // Bat SoftAP co dinh kenh ESPNOW_DEFAULT_CHANNEL (kenh 1) truoc khi khoi tao ESP-NOW
  // de Webserver T07 va ESP-NOW chay dong thoi khong bi lech kenh.
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(WEBSERVER_AP_SSID, WEBSERVER_AP_PASS, WEBSERVER_AP_CHANNEL, 0,
              WEBSERVER_AP_MAX_CONN);
#else
  WiFi.mode(WIFI_STA);
#endif
  wifiMac = WiFi.macAddress();
  radioSeq = esp_random();
  if (!(NODE_A_MAC[0] | NODE_A_MAC[1] | NODE_A_MAC[2] |
        NODE_A_MAC[3] | NODE_A_MAC[4] | NODE_A_MAC[5])) return;
  if (esp_wifi_set_channel(ESPNOW_DEFAULT_CHANNEL, WIFI_SECOND_CHAN_NONE) != ESP_OK) return;
  radioRx = xQueueCreate(ESPNOW_RX_QUEUE_LEN, sizeof(EspNowPacket));
  if (!radioRx || esp_now_init() != ESP_OK) return;
  esp_now_peer_info_t peer{};
  memcpy(peer.peer_addr, NODE_A_MAC, sizeof(NODE_A_MAC));
  peer.channel = ESPNOW_DEFAULT_CHANNEL;
  peer.ifidx = WIFI_IF_STA;
  radioReady = esp_now_add_peer(&peer) == ESP_OK &&
               esp_now_register_recv_cb(receiveRadio) == ESP_OK;
}

static void tickInputs() {
  if (millis() - lastInputAt < 40) return;
  lastInputAt = millis();
  if (wrongLedActive && millis() - wrongLedAt >= 200) {
    digitalWrite(WRONG_LED_GPIO, LOW);
    wrongLedActive = false;
  }
  if (POT_GPIO >= 0 && POT_MAX > POT_MIN) {
    int sum = 0;
    for (int i = 0; i < 8; ++i) sum += analogRead(POT_GPIO);
    latestAdc = sum / 8;
    if (game.state == B_ACTIVE || (game.state == PAUSED && game.previousState == B_ACTIVE)) {
      const int sample = constrain(latestAdc, POT_MIN, POT_MAX);
      const int percent = (sample - POT_MIN) * 100 / (POT_MAX - POT_MIN);
      int level = ((percent + 5) / 10) * 10;
      if (game.knob >= 0 && abs(percent - game.knob) < 7) level = game.knob;
      setKnob(level);
    }
  }
  if (!lcdReady) return;
  char top[17]{}, bottom[17]{};
  snprintf(top, sizeof(top), "%s %u/%u", stateName(game.state), unsigned(game.stepB), unsigned(game.n));
  if (game.knob >= 0) snprintf(bottom, sizeof(bottom), "NUT: %d", game.knob);
  else snprintf(bottom, sizeof(bottom), "%s", nodeAOnline ? "HOP A SAN SANG" : "CHO HOP A");
  static char lastTop[17]{}, lastBottom[17]{};
  if (strcmp(top, lastTop) || strcmp(bottom, lastBottom)) {
    char padded[17];
    snprintf(padded, sizeof(padded), "%-16s", top);
    lcd.setCursor(0, 0);
    lcd.print(padded);
    snprintf(padded, sizeof(padded), "%-16s", bottom);
    lcd.setCursor(0, 1);
    lcd.print(padded);
    memcpy(lastTop, top, sizeof(top));
    memcpy(lastBottom, bottom, sizeof(bottom));
  }
}

static void tickLive() {
  EspNowPacket received{};
  for (unsigned i = 0; radioReady && i < ESPNOW_RX_QUEUE_LEN &&
                      xQueueReceive(radioRx, &received, 0) == pdTRUE; ++i) {
    handleRadio(received);
  }
  const uint32_t now = millis();
  if (radioReady && now - lastHelloAt >= ESPNOW_HEARTBEAT_INTERVAL_MS) {
    lastHelloAt = now;
    transmit(newPacket(MSG_HELLO, game.id));
  }
  if (pendingCommand.active && now - pendingCommand.sentAt >= ESPNOW_ACK_TIMEOUT_MS) {
    if (pendingCommand.retries >= ESPNOW_MAX_RETRY) {
      finishRadioCommand(false, "node_a_ack_timeout");
    } else {
      ++pendingCommand.retries;
      pendingCommand.sentAt = now;
      transmit(pendingCommand.packet);
    }
  }
  if (nodeAOnline && now - lastPeerAt >= ESPNOW_PEER_TIMEOUT_MS) {
    nodeAOnline = false;
    if (pendingCommand.active) finishRadioCommand(false, "node_a_offline");
    if (game.state == SHOWING || game.state == A_INPUT || game.state == B_ACTIVE || game.state == PAUSED) {
      game.state = FAILED;
      setLatch(false);
      sendEvent("FAIL", -1, "A");
    }
    sendEvent("OFFLINE", -1, "A");
  }
  tickInputs();
}
