/*
 * mock_node_b_espnow.ino
 * ----------------------------------------------------------------------------
 * Firmware giả lập Hộp B (YoloUNO) dành cho BOARD ESP32 THỨ 2 (tùy chọn)
 * để kiểm thử truyền nhận ESP-NOW không dây 2 chiều thật với Node A
 * trước khi ghép với firmware Hộp B của TV2.
 *
 * Cách dùng:
 * 1. Nạp Node A bằng env mặc định (esp32-s3-devkitc-1) để lấy MAC của Node A.
 * 2. Điền MAC của Node A vào mảng NODE_A_MAC bên dưới và nạp sketch này lên board thứ 2.
 * 3. Lấy MAC in ra từ board thứ 2 điền ngược vào NODE_B_PEER_MAC trong src/main.cpp của Node A.
 * 4. Mở Serial Monitor (115200 baud) ở board này và gõ: start 3, pause, resume, reset.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>

#define ESPNOW_PROTOCOL_VERSION     2
#define ESPNOW_NODE_ID_A            'A'
#define ESPNOW_NODE_ID_B            'B'
#define ESPNOW_MAX_SESSION_ID_LEN   24
#define ESPNOW_MAX_SEQ_LEN          6
#define ESPNOW_CHANNEL              1

// Thay bằng địa chỉ MAC thật của Node A (xem trên Serial Monitor khi Node A boot)
static uint8_t NODE_A_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

typedef enum : uint8_t {
    MSG_NONE            = 0,
    MSG_HELLO           = 1,
    MSG_ACK             = 2,
    MSG_CONFIG_SESSION  = 10,
    MSG_SHOW_COLORS     = 11,
    MSG_START_A         = 12,
    MSG_PAUSE           = 13,
    MSG_RESUME          = 14,
    MSG_RESET           = 15,
    MSG_A_INPUT_OK      = 20,
    MSG_A_WRONG         = 21,
    MSG_A_SOLVED        = 22,
    MSG_HEARTBEAT       = 23
} EspNowMsgType;

typedef struct __attribute__((packed)) {
    uint8_t  version;
    uint8_t  src;
    uint8_t  type;
    uint8_t  nodeState;
    uint8_t  statusCode;
    char     sessionId[ESPNOW_MAX_SESSION_ID_LEN];
    uint32_t seq;
    uint32_t ackSeq;
    uint32_t tMs;
    uint8_t  seqLen;
    uint8_t  colors[ESPNOW_MAX_SEQ_LEN];
    uint8_t  numbers[ESPNOW_MAX_SEQ_LEN];
    uint8_t  step;
    uint8_t  attempts;
} EspNowPacket;

static_assert(sizeof(EspNowPacket) == 56, "EspNowPacket phai co kich thuoc 56 byte theo Protocol v2!");

static uint32_t s_seqB = 0;
static uint32_t s_sessionCounter = 0;
static char s_curSession[ESPNOW_MAX_SESSION_ID_LEN] = "S001";

static void sendAckToA(const EspNowPacket *rx) {
    EspNowPacket ack;
    memset(&ack, 0, sizeof(ack));
    ack.version    = ESPNOW_PROTOCOL_VERSION;
    ack.src        = ESPNOW_NODE_ID_B;
    ack.type       = MSG_ACK;
    ack.statusCode = 0; // ACK_OK
    strncpy(ack.sessionId, rx->sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    ack.seq        = ++s_seqB;
    ack.ackSeq     = rx->seq;
    ack.tMs        = millis();
    esp_now_send(NODE_A_MAC, (const uint8_t *)&ack, sizeof(ack));
}

#if defined(ESP_IDF_VERSION_MAJOR) && (ESP_IDF_VERSION_MAJOR >= 5)
static void onRecv(const esp_now_recv_info_t *info, const uint8_t *data, int len) {
    (void)info;
#else
static void onRecv(const uint8_t *mac, const uint8_t *data, int len) {
    (void)mac;
#endif
    if (len != (int)sizeof(EspNowPacket)) return;
    EspNowPacket rx;
    memcpy(&rx, data, sizeof(rx));

    Serial.printf("[MOCK-B ESPNOW RX] type=%u session=%s seq=%lu step=%u attempts=%u state=%u\n",
                  (unsigned)rx.type, rx.sessionId, (unsigned long)rx.seq,
                  (unsigned)rx.step, (unsigned)rx.attempts, (unsigned)rx.nodeState);

    if (rx.type != MSG_ACK) {
        sendAckToA(&rx);
    }
}

static void sendSimpleCmd(EspNowMsgType type) {
    EspNowPacket pkt;
    memset(&pkt, 0, sizeof(pkt));
    pkt.version = ESPNOW_PROTOCOL_VERSION;
    pkt.src     = ESPNOW_NODE_ID_B;
    pkt.type    = (uint8_t)type;
    pkt.seq     = ++s_seqB;
    pkt.tMs     = millis();
    strncpy(pkt.sessionId, s_curSession, ESPNOW_MAX_SESSION_ID_LEN - 1);
    esp_now_send(NODE_A_MAC, (const uint8_t *)&pkt, sizeof(pkt));
    Serial.printf("[MOCK-B ESPNOW TX] type=%u session=%s seq=%lu\n",
                  (unsigned)type, pkt.sessionId, (unsigned long)pkt.seq);
}

static void sendConfig(uint8_t n) {
    if (n < 3 || n > 6) n = 3;
    s_sessionCounter++;
    snprintf(s_curSession, sizeof(s_curSession), "S%03lu", (unsigned long)s_sessionCounter);

    EspNowPacket pkt;
    memset(&pkt, 0, sizeof(pkt));
    pkt.version = ESPNOW_PROTOCOL_VERSION;
    pkt.src     = ESPNOW_NODE_ID_B;
    pkt.type    = MSG_CONFIG_SESSION;
    pkt.seq     = ++s_seqB;
    pkt.tMs     = millis();
    pkt.seqLen  = n;
    strncpy(pkt.sessionId, s_curSession, ESPNOW_MAX_SESSION_ID_LEN - 1);

    uint8_t prev = 0;
    for (uint8_t i = 0; i < n; i++) {
        pkt.colors[i] = esp_random() % 4;
        uint8_t num;
        do { num = ((esp_random() % 9) + 1) * 10; } while (num == prev);
        pkt.numbers[i] = num;
        prev = num;
    }

    esp_now_send(NODE_A_MAC, (const uint8_t *)&pkt, sizeof(pkt));
    Serial.printf("[MOCK-B ESPNOW TX] CONFIG_SESSION %s N=%u seq=%lu\n",
                  pkt.sessionId, (unsigned)n, (unsigned long)pkt.seq);
}

void setup() {
    Serial.begin(115200);
    delay(500);

    WiFi.mode(WIFI_STA);
    WiFi.disconnect(false, true);
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    Serial.printf("[MOCK-B ESPNOW] My MAC: %s (Channel %u)\n",
                  WiFi.macAddress().c_str(), (unsigned)ESPNOW_CHANNEL);

    if (esp_now_init() != ESP_OK) {
        Serial.println("esp_now_init failed!");
        return;
    }
    esp_now_register_recv_cb(onRecv);

    esp_now_peer_info_t peer = {};
    memcpy(peer.peer_addr, NODE_A_MAC, 6);
    peer.channel = ESPNOW_CHANNEL;
    peer.encrypt = false;
    esp_now_add_peer(&peer);

    Serial.println("Commands: start 3..6 | pause | resume | reset");
}

void loop() {
    if (Serial.available()) {
        String cmd = Serial.readStringUntil('\n');
        cmd.trim();
        cmd.toLowerCase();
        if (cmd.startsWith("start")) {
            int n = cmd.length() > 5 ? cmd.substring(5).toInt() : 3;
            sendConfig((uint8_t)(n > 0 ? n : 3));
        } else if (cmd == "pause") {
            sendSimpleCmd(MSG_PAUSE);
        } else if (cmd == "resume") {
            sendSimpleCmd(MSG_RESUME);
        } else if (cmd == "reset") {
            sendSimpleCmd(MSG_RESET);
        }
    }
    delay(20);
}
