#include "node_a_fsm.h"
#ifdef NODE_A_MOCK_MODE
#include "mock_node_b_serial.h"
#endif
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <stdio.h>
#include <string.h>

// ============================================================================
// Hàng đợi sự kiện nội bộ (đảm bảo mọi thao tác LED/LCD/FSM chạy trong 1 task)
// ============================================================================
#define NODE_A_EVENT_QUEUE_LEN  12

typedef enum {
    FSM_EVT_COMMAND = 0,
    FSM_EVT_CONN    = 1
} FsmEventKind;

typedef struct {
    FsmEventKind kind;
    EspNowPacket pkt;
    bool connected;
} FsmEventItem;

typedef struct {
    NodeAState state;
    NodeAState prevState;
    bool hasConfig;
    bool peerOnline;

    char sessionId[ESPNOW_MAX_SESSION_ID_LEN];
    uint8_t seqLen;
    uint8_t colors[ESPNOW_MAX_SEQ_LEN];
    uint8_t numbers[ESPNOW_MAX_SEQ_LEN];

    // Trạng thái trình diễn chuỗi LED (SHOWING)
    uint8_t showIdx;
    bool showLedOn;
    bool showInitialWait;
    uint32_t showTimerMs;

    // Trạng thái nhập nút màu (INPUT)
    uint8_t inputStep;
    uint8_t wrongCount;
    uint8_t attempts;
    bool solvedSent;

    // Timer hiển thị số bí mật trên LCD (1.5s non-blocking)
    bool secretVisible;
    uint32_t secretTimerMs;

    // Timer nháy LED phản hồi khi nhấn nút
    bool feedbackActive;
    uint8_t feedbackLedIdx;
    uint32_t feedbackTimerMs;

    // Timer hiển thị thông báo sai trước khi phát lại chuỗi cũ
    bool wrongBannerActive;
    uint32_t wrongBannerTimerMs;
} NodeAContext;

static NodeATransportOps s_transport = {0};
static QueueHandle_t s_eventQueue = NULL;
static NodeAContext s_ctx;

// Hàm nội bộ tiện ích
static void drainButtonFlags(void) {
    for (int i = 0; i < MAX_BUTTON; i++) {
        (void)isButtonPressed(i);
        (void)isButtonHold(i);
    }
}

static void syncStateToTransport(NodeAState newState) {
    s_ctx.state = newState;
    if (s_transport.setNodeState) {
        s_transport.setNodeState(newState);
    }
}

static void syncSessionToTransport(const char *sessionId) {
    strncpy(s_ctx.sessionId, sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    s_ctx.sessionId[ESPNOW_MAX_SESSION_ID_LEN - 1] = '\0';
    if (s_transport.setSessionId) {
        s_transport.setSessionId(s_ctx.sessionId);
    }
}

static void showInputPromptLcd(void) {
    char line0[LCD_COLS + 1];
    snprintf(line0, sizeof(line0), "Step %u/%u",
             (unsigned)(s_ctx.inputStep + 1), (unsigned)s_ctx.seqLen);
    lcdShowLines(line0, "Press color...");
}

static void enterIdle(const char *line0, const char *line1, bool clearConfig) {
    allLedsOff();
    drainButtonFlags();

    s_ctx.secretVisible = false;
    s_ctx.feedbackActive = false;
    s_ctx.wrongBannerActive = false;
    s_ctx.showLedOn = false;

    if (clearConfig) {
        s_ctx.hasConfig = false;
        s_ctx.seqLen = 0;
        s_ctx.inputStep = 0;
        s_ctx.wrongCount = 0;
        s_ctx.attempts = 0;
        s_ctx.solvedSent = false;
        syncSessionToTransport("NONE");
    }

    syncStateToTransport(NODE_A_IDLE);
    lcdShowLines(line0, line1);
    Serial.printf("[FSM] -> IDLE (%s | %s)\n", line0, line1);
}

static void enterShowing(void) {
    if (!s_ctx.hasConfig || s_ctx.seqLen < NODE_A_MIN_SEQ_LEN) {
        return;
    }

    allLedsOff();
    drainButtonFlags();

    s_ctx.secretVisible = false;
    s_ctx.feedbackActive = false;
    s_ctx.wrongBannerActive = false;
    s_ctx.showIdx = 0;
    s_ctx.showLedOn = false;
    s_ctx.showInitialWait = true;
    s_ctx.showTimerMs = millis();

    syncStateToTransport(NODE_A_SHOWING);

    char line0[LCD_COLS + 1];
    snprintf(line0, sizeof(line0), "Session: %.7s", s_ctx.sessionId);
    lcdShowLines(line0, "Watch LEDs...");

    Serial.printf("[FSM] -> SHOWING session=%s N=%u\n",
                  s_ctx.sessionId, (unsigned)s_ctx.seqLen);
}

static void enterInput(void) {
    allLedsOff();
    drainButtonFlags();

    s_ctx.feedbackActive = false;
    s_ctx.wrongBannerActive = false;

    syncStateToTransport(NODE_A_INPUT);
    if (!s_ctx.secretVisible) {
        showInputPromptLcd();
    }

    Serial.printf("[FSM] -> INPUT step=%u/%u wrong=%u/%u\n",
                  (unsigned)(s_ctx.inputStep + 1),
                  (unsigned)s_ctx.seqLen,
                  (unsigned)s_ctx.wrongCount,
                  (unsigned)NODE_A_MAX_WRONG);
}

static void enterPaused(void) {
    if (s_ctx.state != NODE_A_SHOWING && s_ctx.state != NODE_A_INPUT) {
        return;
    }
    s_ctx.prevState = s_ctx.state;
    allLedsOff();
    s_ctx.feedbackActive = false;
    s_ctx.secretVisible = false;
    s_ctx.wrongBannerActive = false;

    syncStateToTransport(NODE_A_PAUSED);
    lcdShowLines("PAUSED", "Wait RESUME...");
    Serial.printf("[FSM] -> PAUSED (prev=%s)\n", nodeAStateToStr(s_ctx.prevState));
}

static void enterFailed(void) {
    allLedsOff();
    drainButtonFlags();
    s_ctx.secretVisible = false;
    s_ctx.feedbackActive = false;
    s_ctx.wrongBannerActive = false;

    syncStateToTransport(NODE_A_FAILED);

    char line0[LCD_COLS + 1];
    snprintf(line0, sizeof(line0), "FAILED (%u/%u)",
             (unsigned)s_ctx.wrongCount, (unsigned)NODE_A_MAX_WRONG);
    lcdShowLines(line0, "Wait RESET");
    Serial.printf("[FSM] -> FAILED wrong=%u attempts=%u\n",
                  (unsigned)s_ctx.wrongCount, (unsigned)s_ctx.attempts);
}

static void enterSolved(void) {
    syncStateToTransport(NODE_A_SOLVED);
    if (!s_ctx.solvedSent) {
        s_ctx.solvedSent = true;
        if (s_transport.sendSolved) {
            s_transport.sendSolved(s_ctx.attempts);
        }
    }
    Serial.printf("[FSM] -> SOLVED session=%s attempts=%u\n",
                  s_ctx.sessionId, (unsigned)s_ctx.attempts);
}

// ============================================================================
// Xử lý bản tin lệnh từ Node B (hoặc từ Mock)
// ============================================================================
static void processCommandPacket(const EspNowPacket *pkt) {
    if (pkt == NULL) {
        return;
    }

    switch (pkt->type) {
        case MSG_CONFIG_SESSION: {
            if (pkt->seqLen < NODE_A_MIN_SEQ_LEN || pkt->seqLen > NODE_A_MAX_SEQ_LEN) {
                Serial.printf("[FSM] Reject CONFIG_SESSION: invalid seqLen=%u\n",
                              (unsigned)pkt->seqLen);
                return;
            }
            for (uint8_t i = 0; i < pkt->seqLen; i++) {
                if (pkt->colors[i] >= NUM_LEDS) {
                    Serial.printf("[FSM] Reject CONFIG_SESSION: invalid color[%u]=%u\n",
                                  (unsigned)i, (unsigned)pkt->colors[i]);
                    return;
                }
            }

            s_ctx.hasConfig = true;
            s_ctx.seqLen = pkt->seqLen;
            memcpy(s_ctx.colors, pkt->colors, pkt->seqLen);
            memcpy(s_ctx.numbers, pkt->numbers, pkt->seqLen);
            s_ctx.inputStep = 0;
            s_ctx.wrongCount = 0;
            s_ctx.attempts = 0;
            s_ctx.solvedSent = false;

            if (pkt->sessionId[0] != '\0') {
                syncSessionToTransport(pkt->sessionId);
            } else {
                syncSessionToTransport("S001");
            }

            Serial.printf("[FSM] Loaded CONFIG_SESSION id=%s N=%u\n",
                          s_ctx.sessionId, (unsigned)s_ctx.seqLen);

            // Tự động bắt đầu trình diễn chuỗi màu ngay khi nhận phiên mới
            enterShowing();
            break;
        }

        case MSG_SHOW_COLORS: {
            if (s_ctx.hasConfig &&
                (s_ctx.state == NODE_A_IDLE ||
                 s_ctx.state == NODE_A_SHOWING ||
                 s_ctx.state == NODE_A_INPUT)) {
                enterShowing();
            }
            break;
        }

        case MSG_START_A: {
            if (s_ctx.hasConfig &&
                (s_ctx.state == NODE_A_IDLE || s_ctx.state == NODE_A_SHOWING)) {
                enterInput();
            }
            break;
        }

        case MSG_PAUSE: {
            enterPaused();
            break;
        }

        case MSG_RESUME: {
            if (s_ctx.state == NODE_A_PAUSED) {
                if (s_ctx.prevState == NODE_A_SHOWING) {
                    enterShowing();
                } else {
                    enterInput();
                }
            }
            break;
        }

        case MSG_RESET: {
#ifdef NODE_A_MOCK_MODE
            enterIdle("MOCK: Pick N", "R=3 B=4 Y=5 G=6", true);
#else
            enterIdle("Reset Complete", "Waiting Box B...", true);
#endif
            break;
        }

        default:
            break;
    }
}

static void processConnEvent(bool connected) {
    s_ctx.peerOnline = connected;

    if (!connected) {
        // Chính sách an toàn mục 2.2: mất kết nối Hộp B -> hủy phiên đang chạy về IDLE
        if (s_ctx.state == NODE_A_SHOWING ||
            s_ctx.state == NODE_A_INPUT ||
            s_ctx.state == NODE_A_PAUSED) {
            enterIdle("Box B OFFLINE", "Session aborted", true);
        } else if (s_ctx.state == NODE_A_IDLE) {
            lcdShowLines("Box B OFFLINE", "Reconnecting...");
        }
    } else {
        if (s_ctx.state == NODE_A_IDLE && !s_ctx.hasConfig) {
            lcdShowLines("PuzzleNet Node A", "Box B ONLINE");
        }
    }
}

// ============================================================================
// Cập nhật từng trạng thái theo chu kỳ non-blocking
// ============================================================================
static void tickShowing(uint32_t now) {
    // Bỏ qua mọi nút bấm trong lúc đang trình diễn LED
    drainButtonFlags();

    if (s_ctx.showInitialWait) {
        if ((now - s_ctx.showTimerMs) >= LED_SHOW_GAP_MS) {
            s_ctx.showInitialWait = false;
            s_ctx.showLedOn = true;
            s_ctx.showTimerMs = now;
            setLed(s_ctx.colors[s_ctx.showIdx], true);
            Serial.printf("[FSM] SHOW LED[%u/%u] = %s\n",
                          (unsigned)(s_ctx.showIdx + 1),
                          (unsigned)s_ctx.seqLen,
                          colorName[s_ctx.colors[s_ctx.showIdx]]);
        }
        return;
    }

    if (s_ctx.showLedOn) {
        if ((now - s_ctx.showTimerMs) >= LED_SHOW_ON_MS) {
            allLedsOff();
            s_ctx.showLedOn = false;
            s_ctx.showTimerMs = now;
            s_ctx.showIdx++;
        }
    } else {
        if ((now - s_ctx.showTimerMs) >= LED_SHOW_GAP_MS) {
            if (s_ctx.showIdx >= s_ctx.seqLen) {
                enterInput();
            } else {
                s_ctx.showLedOn = true;
                s_ctx.showTimerMs = now;
                setLed(s_ctx.colors[s_ctx.showIdx], true);
                Serial.printf("[FSM] SHOW LED[%u/%u] = %s\n",
                              (unsigned)(s_ctx.showIdx + 1),
                              (unsigned)s_ctx.seqLen,
                              colorName[s_ctx.colors[s_ctx.showIdx]]);
            }
        }
    }
}

static void tickFeedbackLed(uint32_t now) {
    if (s_ctx.feedbackActive && (now - s_ctx.feedbackTimerMs) >= LED_FEEDBACK_MS) {
        setLed(s_ctx.feedbackLedIdx, false);
        s_ctx.feedbackActive = false;
    }
}

static void tickInput(uint32_t now) {
    tickFeedbackLed(now);

    // Đang hiện thông báo bấm sai -> chờ đủ WRONG_BANNER_MS rồi phát lại chuỗi CŨ
    if (s_ctx.wrongBannerActive) {
        drainButtonFlags();
        if ((now - s_ctx.wrongBannerTimerMs) >= WRONG_BANNER_MS) {
            s_ctx.wrongBannerActive = false;
            enterShowing();
        }
        return;
    }

    // Tự động ẩn số bí mật sau 1.5 giây
    if (s_ctx.secretVisible && (now - s_ctx.secretTimerMs) >= LCD_SECRET_SHOW_MS) {
        s_ctx.secretVisible = false;
        showInputPromptLcd();
    }

    // Đọc 4 nút màu
    for (uint8_t i = 0; i < NUM_COLOR_BUTTONS; i++) {
        if (isButtonPressed(i)) {
            // Nháy phản hồi LED tương ứng nút vừa nhấn
            allLedsOff();
            setLed(i, true);
            s_ctx.feedbackActive = true;
            s_ctx.feedbackLedIdx = i;
            s_ctx.feedbackTimerMs = now;

            uint8_t expectedColor = s_ctx.colors[s_ctx.inputStep];
            if (i == expectedColor) {
                uint8_t secretNum = s_ctx.numbers[s_ctx.inputStep];
                s_ctx.inputStep++;

                Serial.printf("[FSM] INPUT OK step=%u/%u color=%s secret=%u\n",
                              (unsigned)s_ctx.inputStep,
                              (unsigned)s_ctx.seqLen,
                              colorName[i],
                              (unsigned)secretNum);

                // Hiển thị số bí mật trong 1.5 giây
                char line0[LCD_COLS + 1];
                char line1[LCD_COLS + 1];
                snprintf(line0, sizeof(line0), "Step %u/%u: OK",
                         (unsigned)s_ctx.inputStep, (unsigned)s_ctx.seqLen);
                snprintf(line1, sizeof(line1), "Secret: %u", (unsigned)secretNum);
                lcdShowLines(line0, line1);
                s_ctx.secretVisible = true;
                s_ctx.secretTimerMs = now;

                if (s_transport.sendInputOk) {
                    s_transport.sendInputOk(s_ctx.inputStep, s_ctx.attempts);
                }

                // Nếu đã nhập đúng đủ N màu -> gửi A_SOLVED 1 lần, giữ số cuối đủ 1.5s
                if (s_ctx.inputStep >= s_ctx.seqLen) {
                    enterSolved();
                }
            } else {
                s_ctx.wrongCount++;
                s_ctx.attempts++;
                s_ctx.secretVisible = false;

                Serial.printf("[FSM] INPUT WRONG step=%u/%u got=%s expected=%s wrong=%u/%u\n",
                              (unsigned)(s_ctx.inputStep + 1),
                              (unsigned)s_ctx.seqLen,
                              colorName[i],
                              colorName[expectedColor],
                              (unsigned)s_ctx.wrongCount,
                              (unsigned)NODE_A_MAX_WRONG);

                if (s_transport.sendWrong) {
                    s_transport.sendWrong(s_ctx.inputStep + 1, s_ctx.attempts);
                }

                if (s_ctx.wrongCount >= NODE_A_MAX_WRONG) {
                    enterFailed();
                } else {
                    // Quay về đầu chuỗi, giữ nguyên mảng colors[] và numbers[]
                    s_ctx.inputStep = 0;
                    s_ctx.wrongBannerActive = true;
                    s_ctx.wrongBannerTimerMs = now;

                    char line1[LCD_COLS + 1];
                    snprintf(line1, sizeof(line1), "Err: %u/%u",
                             (unsigned)s_ctx.wrongCount, (unsigned)NODE_A_MAX_WRONG);
                    lcdShowLines("WRONG! Retry...", line1);
                }
            }
            break; // Chỉ xử lý 1 nút mỗi chu kỳ quét
        }
    }

    // Xóa cờ hold không dùng trong game
    for (int i = 0; i < MAX_BUTTON; i++) {
        (void)isButtonHold(i);
    }
}

static void tickSolved(uint32_t now) {
    tickFeedbackLed(now);

    // Đợi số bí mật cuối cùng hiện đủ 1.5 giây rồi mới ẩn và báo chuyển sang Hộp B
    if (s_ctx.secretVisible) {
        drainButtonFlags();
        if ((now - s_ctx.secretTimerMs) >= LCD_SECRET_SHOW_MS) {
            s_ctx.secretVisible = false;
#ifdef NODE_A_MOCK_MODE
            lcdShowLines("A SOLVED! Pick N", "R=3 B=4 Y=5 G=6");
#else
            lcdShowLines("A SOLVED!", "Go to Box B");
#endif
        }
        return;
    }

#ifdef NODE_A_MOCK_MODE
    // Ở chế độ Mock, sau khi hiện xong số cuối có thể bấm nút màu để chơi phiên mới
    for (uint8_t i = 0; i < NUM_COLOR_BUTTONS; i++) {
        if (isButtonPressed(i)) {
            mockNodeBStartRandom(NODE_A_MIN_SEQ_LEN + i);
            return;
        }
    }
#else
    drainButtonFlags();
#endif
}

// ============================================================================
// Public API
// ============================================================================
bool initNodeAFsm(const NodeATransportOps *ops) {
    memset(&s_ctx, 0, sizeof(s_ctx));
    memset(&s_transport, 0, sizeof(s_transport));
    if (ops != NULL) {
        s_transport = *ops;
    }

    if (s_eventQueue == NULL) {
        s_eventQueue = xQueueCreate(NODE_A_EVENT_QUEUE_LEN, sizeof(FsmEventItem));
    }
    if (s_eventQueue == NULL) {
        Serial.println("[FSM] Failed to create event queue");
        return false;
    }

#ifdef NODE_A_MOCK_MODE
    enterIdle("MOCK: Pick N", "R=3 B=4 Y=5 G=6", true);
#else
    enterIdle("PuzzleNet Node A", "Waiting Box B...", true);
#endif
    return true;
}

void nodeAOnCommand(const EspNowPacket *pkt) {
    if (s_eventQueue == NULL || pkt == NULL) {
        return;
    }
    FsmEventItem item;
    memset(&item, 0, sizeof(item));
    item.kind = FSM_EVT_COMMAND;
    item.pkt = *pkt;
    (void)xQueueSend(s_eventQueue, &item, pdMS_TO_TICKS(20));
}

void nodeAOnConnChanged(bool connected) {
    if (s_eventQueue == NULL) {
        return;
    }
    FsmEventItem item;
    memset(&item, 0, sizeof(item));
    item.kind = FSM_EVT_CONN;
    item.connected = connected;
    (void)xQueueSend(s_eventQueue, &item, pdMS_TO_TICKS(20));
}

void nodeAFsmTask(void *pvParameters) {
    (void)pvParameters;
    FsmEventItem evt;

    for (;;) {
        // 1. Xử lý toàn bộ sự kiện lệnh/kết nối từ hàng đợi
        while (s_eventQueue && xQueueReceive(s_eventQueue, &evt, 0) == pdTRUE) {
            if (evt.kind == FSM_EVT_COMMAND) {
                processCommandPacket(&evt.pkt);
            } else if (evt.kind == FSM_EVT_CONN) {
                processConnEvent(evt.connected);
            }
        }

        // 2. Xử lý nút Reset vật lý
        if (isButtonHold(BTN_RESET)) {
#ifdef NODE_A_MOCK_MODE
            if (s_ctx.state == NODE_A_SHOWING || s_ctx.state == NODE_A_INPUT) {
                mockNodeBSendPause();
            } else if (s_ctx.state == NODE_A_PAUSED) {
                mockNodeBSendReset();
            }
#endif
        } else if (isButtonPressed(BTN_RESET)) {
#ifdef NODE_A_MOCK_MODE
            if (s_ctx.state == NODE_A_IDLE ||
                s_ctx.state == NODE_A_FAILED ||
                (s_ctx.state == NODE_A_SOLVED && !s_ctx.secretVisible)) {
                mockNodeBStartRandom(NODE_A_MIN_SEQ_LEN);
            } else if (s_ctx.state == NODE_A_PAUSED) {
                mockNodeBSendResume();
            } else if (s_ctx.state == NODE_A_SHOWING || s_ctx.state == NODE_A_INPUT) {
                mockNodeBSendReset();
            }
#else
            Serial.println("[FSM] Physical BTN_RESET ignored (Box B owns session)");
#endif
        }

        // 3. Chạy logic theo trạng thái hiện tại
        uint32_t now = millis();
        switch (s_ctx.state) {
            case NODE_A_SHOWING:
                tickShowing(now);
                break;

            case NODE_A_INPUT:
                tickInput(now);
                break;

            case NODE_A_SOLVED:
                tickSolved(now);
                break;

            case NODE_A_IDLE:
            case NODE_A_FAILED:
                tickFeedbackLed(now);
#ifdef NODE_A_MOCK_MODE
                // Không cần Serial Monitor: bấm 4 nút màu để chọn độ khó N = 3..6 và chơi ngay
                for (uint8_t i = 0; i < NUM_COLOR_BUTTONS; i++) {
                    if (isButtonPressed(i)) {
                        mockNodeBStartRandom(NODE_A_MIN_SEQ_LEN + i);
                        break;
                    }
                    (void)isButtonHold(i);
                }
#else
                drainButtonFlags();
#endif
                break;

            case NODE_A_PAUSED:
            default:
                tickFeedbackLed(now);
                drainButtonFlags();
                break;
        }

        vTaskDelay(pdMS_TO_TICKS(NODE_A_FSM_TICK_MS));
    }
}

NodeAState nodeAGetState(void) {
    return s_ctx.state;
}

const char *nodeAStateToStr(NodeAState state) {
    switch (state) {
        case NODE_A_IDLE:    return "IDLE";
        case NODE_A_SHOWING: return "SHOWING";
        case NODE_A_INPUT:   return "INPUT";
        case NODE_A_PAUSED:  return "PAUSED";
        case NODE_A_SOLVED:  return "SOLVED";
        case NODE_A_FAILED:  return "FAILED";
        default:             return "UNKNOWN";
    }
}

void nodeAPrintStatus(void) {
    Serial.println("========== NODE A STATUS ==========");
    Serial.printf("State      : %s (prev: %s)\n",
                  nodeAStateToStr(s_ctx.state),
                  nodeAStateToStr(s_ctx.prevState));
    Serial.printf("Session ID : %s | Peer B: %s\n",
                  s_ctx.sessionId,
                  s_ctx.peerOnline ? "ONLINE" : "OFFLINE");
    Serial.printf("Progress   : step=%u/%u | wrong=%u/%u | attempts=%u\n",
                  (unsigned)s_ctx.inputStep,
                  (unsigned)s_ctx.seqLen,
                  (unsigned)s_ctx.wrongCount,
                  (unsigned)NODE_A_MAX_WRONG,
                  (unsigned)s_ctx.attempts);
    Serial.printf("Raw Buttons: R(4)=%d B(5)=%d Y(6)=%d G(7)=%d RST(15)=%d (1=tha, 0=nhan)\n",
                  digitalRead(BTN_RED_PIN),
                  digitalRead(BTN_BLUE_PIN),
                  digitalRead(BTN_YELLOW_PIN),
                  digitalRead(BTN_GREEN_PIN),
                  digitalRead(BTN_RESET_PIN));
    if (s_ctx.hasConfig) {
        Serial.print("Colors     : ");
        for (uint8_t i = 0; i < s_ctx.seqLen; i++) {
            Serial.printf("%s%s", colorName[s_ctx.colors[i]],
                          (i + 1 < s_ctx.seqLen) ? " -> " : "\n");
        }
        Serial.print("Numbers    : ");
        for (uint8_t i = 0; i < s_ctx.seqLen; i++) {
            Serial.printf("%u%s", (unsigned)s_ctx.numbers[i],
                          (i + 1 < s_ctx.seqLen) ? ", " : "\n");
        }
    }
    Serial.println("===================================");
}
