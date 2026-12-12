#include "mock_node_b_serial.h"
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static NodeAState s_mockNodeState = NODE_A_IDLE;
static char s_mockSessionId[ESPNOW_MAX_SESSION_ID_LEN] = "NONE";
static uint32_t s_mockNodeASeq = 0;
static uint32_t s_mockNodeBSeq = 0;
static uint32_t s_sessionCounter = 0;

// ============================================================================
// Transport giả lập (chặn chiều A -> B để in log và mô phỏng ACK từ Hộp B)
// ============================================================================
static void logMockTxFromA(const char *typeStr, uint8_t step, uint8_t attempts) {
    s_mockNodeASeq++;
    char eventId[16];
    snprintf(eventId, sizeof(eventId), "A-%05lu", (unsigned long)s_mockNodeASeq);

    Serial.printf("[MOCK-B RX] {\"v\":%u,\"session_id\":\"%s\",\"event_id\":\"%s\","
                  "\"src\":\"A\",\"type\":\"%s\",\"seq\":%lu,\"t_ms\":%lu,"
                  "\"data\":{\"step\":%u,\"attempts\":%u}}\n",
                  (unsigned)ESPNOW_PROTOCOL_VERSION,
                  s_mockSessionId,
                  eventId,
                  typeStr,
                  (unsigned long)s_mockNodeASeq,
                  (unsigned long)millis(),
                  (unsigned)step,
                  (unsigned)attempts);

    Serial.printf("[MOCK-B TX] ACK_OK for seq=%lu (state=%s)\n",
                  (unsigned long)s_mockNodeASeq,
                  nodeAStateToStr(s_mockNodeState));
}

static bool mockSendInputOk(uint8_t step, uint8_t attempts) {
    logMockTxFromA("A_INPUT_OK", step, attempts);
    return true;
}

static bool mockSendWrong(uint8_t step, uint8_t attempts) {
    logMockTxFromA("A_WRONG", step, attempts);
    return true;
}

static bool mockSendSolved(uint8_t attempts) {
    logMockTxFromA("A_SOLVED", 0, attempts);
    Serial.println("[MOCK-B] >>> A_SOLVED received! Real Box B would now unlock B_ACTIVE <<<");
    return true;
}

static void mockSetNodeState(NodeAState state) {
    s_mockNodeState = state;
}

static void mockSetSessionId(const char *sessionId) {
    if (sessionId == NULL) {
        return;
    }
    strncpy(s_mockSessionId, sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    s_mockSessionId[ESPNOW_MAX_SESSION_ID_LEN - 1] = '\0';
}

static const NodeATransportOps s_mockTransportOps = {
    .sendInputOk  = mockSendInputOk,
    .sendWrong    = mockSendWrong,
    .sendSolved   = mockSendSolved,
    .setNodeState = mockSetNodeState,
    .setSessionId = mockSetSessionId
};

// ============================================================================
// Hàm tạo và đẩy gói tin giả lập B -> A vào FSM của Node A
// ============================================================================
static EspNowPacket makeBasePacketFromB(EspNowMsgType type) {
    EspNowPacket pkt;
    memset(&pkt, 0, sizeof(pkt));
    pkt.version = ESPNOW_PROTOCOL_VERSION;
    pkt.src     = ESPNOW_NODE_ID_B;
    pkt.type    = (uint8_t)type;
    pkt.seq     = ++s_mockNodeBSeq;
    pkt.tMs     = millis();
    strncpy(pkt.sessionId, s_mockSessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    return pkt;
}

static void sendConfigSession(uint8_t seqLen, bool fixedPattern) {
    if (seqLen < NODE_A_MIN_SEQ_LEN || seqLen > NODE_A_MAX_SEQ_LEN) {
        Serial.printf("[MOCK-B] Invalid N=%u (allowed %u..%u)\n",
                      (unsigned)seqLen,
                      (unsigned)NODE_A_MIN_SEQ_LEN,
                      (unsigned)NODE_A_MAX_SEQ_LEN);
        return;
    }

    s_sessionCounter++;
    char newSid[ESPNOW_MAX_SESSION_ID_LEN];
    snprintf(newSid, sizeof(newSid), "S%03lu", (unsigned long)s_sessionCounter);
    mockSetSessionId(newSid);

    EspNowPacket pkt = makeBasePacketFromB(MSG_CONFIG_SESSION);
    pkt.seqLen = seqLen;

    if (fixedPattern) {
        const uint8_t fixedColors[3]  = {BTN_RED, BTN_BLUE, BTN_GREEN};
        const uint8_t fixedNumbers[3] = {20, 50, 80};
        pkt.seqLen = 3;
        memcpy(pkt.colors, fixedColors, 3);
        memcpy(pkt.numbers, fixedNumbers, 3);
    } else {
        uint8_t prevNum = 0;
        for (uint8_t i = 0; i < seqLen; i++) {
            // Màu thuộc tập 4 màu (cho phép trùng màu theo mục 6.2)
            pkt.colors[i] = (uint8_t)(esp_random() % NUM_LEDS);

            // Số bí mật thuộc {10, 20, ..., 90}, không trùng 2 số liên tiếp (mục 2.2 & 6.2)
            uint8_t num;
            do {
                num = (uint8_t)(((esp_random() % 9) + 1) * 10);
            } while (num == prevNum);
            pkt.numbers[i] = num;
            prevNum = num;
        }
    }

    Serial.printf("\n[MOCK-B TX] CONFIG_SESSION session=%s seq=%lu N=%u\n",
                  pkt.sessionId, (unsigned long)pkt.seq, (unsigned)pkt.seqLen);
    Serial.print("[MOCK-B] Answer Colors : ");
    for (uint8_t i = 0; i < pkt.seqLen; i++) {
        Serial.printf("%s%s", colorName[pkt.colors[i]],
                      (i + 1 < pkt.seqLen) ? " -> " : "\n");
    }
    Serial.print("[MOCK-B] Answer Numbers: ");
    for (uint8_t i = 0; i < pkt.seqLen; i++) {
        Serial.printf("%u%s", (unsigned)pkt.numbers[i],
                      (i + 1 < pkt.seqLen) ? ", " : "\n");
    }

    nodeAOnCommand(&pkt);
}

static void printHelp(void) {
    Serial.println("\n================ MOCK BOX B CLI ================");
    Serial.println("  start [N]    : Gui CONFIG_SESSION ngau nhien (N=3..6, mac dinh 3)");
    Serial.println("  start_fixed  : Gui mau co dinh N=3 (RED->BLUE->GREEN | 20,50,80)");
    Serial.println("  show         : Gui lenh SHOW_COLORS (phat lai chuoi LED)");
    Serial.println("  start_a      : Gui lenh START_A (vao thang trang thai INPUT)");
    Serial.println("  pause        : Gui lenh PAUSE");
    Serial.println("  resume       : Gui lenh RESUME");
    Serial.println("  reset        : Gui lenh RESET");
    Serial.println("  offline      : Gia lap mat ket noi Box B (test TC12)");
    Serial.println("  online       : Gia lap Box B ket noi lai");
    Serial.println("  status       : Xem trang thai hien tai cua Node A");
    Serial.println("  help         : Hien thi danh sach lenh");
    Serial.println("================================================\n");
}

static void handleCliLine(char *line) {
    // Cắt khoảng trắng đầu/cuối
    while (*line && isspace((unsigned char)*line)) {
        line++;
    }
    size_t len = strlen(line);
    while (len > 0 && isspace((unsigned char)line[len - 1])) {
        line[--len] = '\0';
    }
    if (len == 0) {
        return;
    }

    // Chuẩn hóa chữ thường
    for (size_t i = 0; i < len; i++) {
        line[i] = (char)tolower((unsigned char)line[i]);
    }

    if (strcmp(line, "help") == 0) {
        printHelp();
    } else if (strcmp(line, "start_fixed") == 0) {
        sendConfigSession(3, true);
    } else if (strncmp(line, "start", 5) == 0 && (line[5] == '\0' || isspace((unsigned char)line[5]))) {
        uint8_t n = 3;
        if (line[5] != '\0') {
            int parsed = atoi(line + 5);
            if (parsed > 0) {
                n = (uint8_t)parsed;
            }
        }
        sendConfigSession(n, false);
    } else if (strcmp(line, "show") == 0) {
        EspNowPacket pkt = makeBasePacketFromB(MSG_SHOW_COLORS);
        Serial.printf("[MOCK-B TX] SHOW_COLORS seq=%lu\n", (unsigned long)pkt.seq);
        nodeAOnCommand(&pkt);
    } else if (strcmp(line, "start_a") == 0) {
        EspNowPacket pkt = makeBasePacketFromB(MSG_START_A);
        Serial.printf("[MOCK-B TX] START_A seq=%lu\n", (unsigned long)pkt.seq);
        nodeAOnCommand(&pkt);
    } else if (strcmp(line, "pause") == 0) {
        EspNowPacket pkt = makeBasePacketFromB(MSG_PAUSE);
        Serial.printf("[MOCK-B TX] PAUSE seq=%lu\n", (unsigned long)pkt.seq);
        nodeAOnCommand(&pkt);
    } else if (strcmp(line, "resume") == 0) {
        EspNowPacket pkt = makeBasePacketFromB(MSG_RESUME);
        Serial.printf("[MOCK-B TX] RESUME seq=%lu\n", (unsigned long)pkt.seq);
        nodeAOnCommand(&pkt);
    } else if (strcmp(line, "reset") == 0) {
        EspNowPacket pkt = makeBasePacketFromB(MSG_RESET);
        Serial.printf("[MOCK-B TX] RESET seq=%lu\n", (unsigned long)pkt.seq);
        nodeAOnCommand(&pkt);
    } else if (strcmp(line, "offline") == 0) {
        Serial.println("[MOCK-B] Simulating Box B OFFLINE...");
        nodeAOnConnChanged(false);
    } else if (strcmp(line, "online") == 0) {
        Serial.println("[MOCK-B] Simulating Box B ONLINE...");
        nodeAOnConnChanged(true);
    } else if (strcmp(line, "status") == 0) {
        nodeAPrintStatus();
    } else {
        Serial.printf("[MOCK-B] Unknown command: '%s'. Type 'help'.\n", line);
    }
}

// ============================================================================
// Public API
// ============================================================================
void mockNodeBStartRandom(uint8_t seqLen) {
    sendConfigSession(seqLen, false);
}

void mockNodeBSendPause(void) {
    EspNowPacket pkt = makeBasePacketFromB(MSG_PAUSE);
    Serial.printf("[MOCK-B TX] PAUSE seq=%lu\n", (unsigned long)pkt.seq);
    nodeAOnCommand(&pkt);
}

void mockNodeBSendResume(void) {
    EspNowPacket pkt = makeBasePacketFromB(MSG_RESUME);
    Serial.printf("[MOCK-B TX] RESUME seq=%lu\n", (unsigned long)pkt.seq);
    nodeAOnCommand(&pkt);
}

void mockNodeBSendReset(void) {
    EspNowPacket pkt = makeBasePacketFromB(MSG_RESET);
    Serial.printf("[MOCK-B TX] RESET seq=%lu\n", (unsigned long)pkt.seq);
    nodeAOnCommand(&pkt);
}

void initMockNodeB(void) {
    s_mockNodeState = NODE_A_IDLE;
    strncpy(s_mockSessionId, "NONE", sizeof(s_mockSessionId) - 1);
    s_mockNodeASeq = 0;
    s_mockNodeBSeq = 0;
    s_sessionCounter = 0;

    Serial.println("\n[MOCK-B] Mock Box B (Serial Simulator) initialized!");
    printHelp();
}

const NodeATransportOps *mockNodeBGetTransportOps(void) {
    return &s_mockTransportOps;
}

void mockNodeBTask(void *pvParameters) {
    (void)pvParameters;
    char buf[64];
    size_t idx = 0;

    Serial.print("\nmock-b> ");

    for (;;) {
        while (Serial.available() > 0) {
            char c = (char)Serial.read();
            if (c == '\r' || c == '\n') {
                Serial.println();
                if (idx > 0) {
                    buf[idx] = '\0';
                    handleCliLine(buf);
                    idx = 0;
                }
                Serial.print("mock-b> ");
            } else if (c == '\b' || c == 0x7F) {
                if (idx > 0) {
                    idx--;
                    Serial.print("\b \b");
                }
            } else if (c >= 32 && c <= 126 && (idx + 1 < sizeof(buf))) {
                buf[idx++] = c;
                Serial.write((uint8_t)c); // Echo trực tiếp từ ESP32 để xác nhận đã nhận phím
            }
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
