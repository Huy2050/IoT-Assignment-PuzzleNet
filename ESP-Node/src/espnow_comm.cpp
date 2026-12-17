#include "espnow_comm.h"

// ============================================================================
// Cấu trúc nội bộ
// ============================================================================
typedef struct {
    uint8_t srcMac[6];
    EspNowPacket pkt;
} RxQueueItem;

typedef struct {
    EspNowPacket pkt;
    bool requireAck;
} TxQueueItem;

typedef struct {
    char sessionId[ESPNOW_MAX_SESSION_ID_LEN];
    uint32_t seq;
    bool used;
} DedupEntry;

// ============================================================================
// Biến trạng thái nội bộ (tách biệt transport và business logic)
// ============================================================================
static uint8_t s_peerMac[6] = {0};
static bool s_initialized = false;

static QueueHandle_t s_rxQueue = NULL;
static QueueHandle_t s_txQueue = NULL;
static SemaphoreHandle_t s_stateMutex = NULL;

static EspNowCmdCallback s_cmdCallback = NULL;
static EspNowConnCallback s_connCallback = NULL;

static NodeAState s_nodeState = NODE_A_IDLE;
static char s_sessionId[ESPNOW_MAX_SESSION_ID_LEN] = "NONE";
static uint32_t s_txSeq = 0;

// Trạng thái gói đang chờ ACK
static bool s_waitingAck = false;
static TxQueueItem s_pendingTx;
static uint32_t s_pendingSentMs = 0;
static uint8_t s_pendingRetryCount = 0;

// Quản lý kết nối & heartbeat
static bool s_peerConnected = false;
static uint32_t s_lastPeerRxMs = 0;
static uint32_t s_lastHeartbeatMs = 0;

// Bộ nhớ đệm chống trùng bản tin nhận (deduplication ring buffer)
static DedupEntry s_dedupCache[ESPNOW_DEDUP_CACHE_SIZE];
static uint8_t s_dedupWriteIdx = 0;

// Thống kê đo đạc
static EspNowStats s_stats = {0};

// ============================================================================
// Hàm nội bộ tiện ích
// ============================================================================
static uint32_t nextTxSeq(void) {
    uint32_t seq = 0;
    if (s_stateMutex && xSemaphoreTake(s_stateMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        s_txSeq++;
        seq = s_txSeq;
        xSemaphoreGive(s_stateMutex);
    } else {
        seq = ++s_txSeq;
    }
    return seq;
}

static bool isDuplicatePacket(const char *sessionId, uint32_t seq) {
    for (uint8_t i = 0; i < ESPNOW_DEDUP_CACHE_SIZE; i++) {
        if (s_dedupCache[i].used &&
            s_dedupCache[i].seq == seq &&
            strncmp(s_dedupCache[i].sessionId, sessionId, ESPNOW_MAX_SESSION_ID_LEN) == 0) {
            return true;
        }
    }
    return false;
}

static void recordPacketInDedup(const char *sessionId, uint32_t seq) {
    strncpy(s_dedupCache[s_dedupWriteIdx].sessionId, sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    s_dedupCache[s_dedupWriteIdx].sessionId[ESPNOW_MAX_SESSION_ID_LEN - 1] = '\0';
    s_dedupCache[s_dedupWriteIdx].seq = seq;
    s_dedupCache[s_dedupWriteIdx].used = true;
    s_dedupWriteIdx = (s_dedupWriteIdx + 1) % ESPNOW_DEDUP_CACHE_SIZE;
}

static void updatePeerConnection(bool connected) {
    if (s_peerConnected != connected) {
        s_peerConnected = connected;
        Serial.printf("[ESP-NOW] Peer B connection -> %s\n", connected ? "ONLINE" : "OFFLINE");
        if (s_connCallback) {
            s_connCallback(connected);
        }
    }
}

static bool sendRawPacket(const EspNowPacket *pkt) {
    if (!s_initialized || pkt == NULL) {
        return false;
    }
    esp_err_t err = esp_now_send(s_peerMac, (const uint8_t *)pkt, sizeof(EspNowPacket));
    return (err == ESP_OK);
}

static void sendAckForPacket(const EspNowPacket *rxPkt, EspNowAckStatus status) {
    EspNowPacket ack;
    memset(&ack, 0, sizeof(ack));

    ack.version    = ESPNOW_PROTOCOL_VERSION;
    ack.src        = ESPNOW_NODE_ID_A;
    ack.type       = MSG_ACK;
    ack.nodeState  = (uint8_t)espNowGetNodeState();
    ack.statusCode = (uint8_t)status;
    strncpy(ack.sessionId, rxPkt->sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    ack.seq        = nextTxSeq();
    ack.ackSeq     = rxPkt->seq;
    ack.tMs        = millis();

    sendRawPacket(&ack);

    char eventId[20];
    espNowFormatEventId(ack.src, ack.seq, eventId, sizeof(eventId));
    Serial.printf("[ESP-NOW] TX ACK event=%s session=%s ack_seq=%lu status=%u state=%u\n",
                  eventId, ack.sessionId, (unsigned long)ack.ackSeq,
                  (unsigned)ack.statusCode, (unsigned)ack.nodeState);
}

static bool enqueueTxPacket(EspNowMsgType type, bool requireAck, uint8_t step, uint8_t attempts) {
    if (!s_initialized || s_txQueue == NULL) {
        return false;
    }

    TxQueueItem item;
    memset(&item, 0, sizeof(item));

    item.requireAck    = requireAck;
    item.pkt.version   = ESPNOW_PROTOCOL_VERSION;
    item.pkt.src       = ESPNOW_NODE_ID_A;
    item.pkt.type      = (uint8_t)type;
    item.pkt.nodeState = (uint8_t)espNowGetNodeState();
    item.pkt.seq       = nextTxSeq();
    item.pkt.tMs       = millis();
    item.pkt.step      = step;
    item.pkt.attempts  = attempts;

    if (s_stateMutex && xSemaphoreTake(s_stateMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        strncpy(item.pkt.sessionId, s_sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
        xSemaphoreGive(s_stateMutex);
    } else {
        strncpy(item.pkt.sessionId, s_sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
    }

    return (xQueueSend(s_txQueue, &item, pdMS_TO_TICKS(20)) == pdTRUE);
}

// Wi-Fi / ESP-NOW Callbacks (CHỈ enqueue dữ liệu, KHÔNG chạy logic nặng)
static void enqueueReceivedPacket(const uint8_t *macAddr, const uint8_t *incomingData, int len) {
    if (!s_rxQueue || !macAddr || !incomingData || len != (int)sizeof(EspNowPacket)) {
        return;
    }
    RxQueueItem item;
    memcpy(item.srcMac, macAddr, 6);
    memcpy(&item.pkt, incomingData, sizeof(EspNowPacket));
    // Không chặn trong Wi-Fi callback
    (void)xQueueSend(s_rxQueue, &item, 0);
}

#if defined(ESP_IDF_VERSION_MAJOR) && (ESP_IDF_VERSION_MAJOR >= 5)
static void onEspNowRecv(const esp_now_recv_info_t *recvInfo, const uint8_t *incomingData, int len) {
    if (!recvInfo) {
        return;
    }
    enqueueReceivedPacket(recvInfo->src_addr, incomingData, len);
}
#else
static void onEspNowRecv(const uint8_t *macAddr, const uint8_t *incomingData, int len) {
    enqueueReceivedPacket(macAddr, incomingData, len);
}
#endif

#if defined(ESP_IDF_VERSION) && (ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0))
static void onEspNowSend(const wifi_tx_info_t *txInfo, esp_now_send_status_t status) {
    (void)txInfo;
    (void)status;
}
#else
static void onEspNowSend(const uint8_t *macAddr, esp_now_send_status_t status) {
    (void)macAddr;
    (void)status;
}
#endif

// Xử lý gói tin nhận được trong ngữ cảnh FreeRTOS task
static void handleIncomingPacket(const RxQueueItem *item) {
    const EspNowPacket *pkt = &item->pkt;

    // Lọc đúng MAC của Node B (tránh nhiễu từ thiết bị ESP-NOW khác)
    if (memcmp(item->srcMac, s_peerMac, 6) != 0) {
        return;
    }

    s_stats.rxTotal++;
    s_lastPeerRxMs = millis();
    updatePeerConnection(true);

    // 1. Kiểm tra phiên bản giao thức và chuỗi sessionId kết thúc hợp lệ
    if (memchr(pkt->sessionId, '\0', sizeof(pkt->sessionId)) == NULL) {
        Serial.println("[ESP-NOW] RX malformed packet: sessionId not NUL-terminated");
        return;
    }

    if (pkt->version != ESPNOW_PROTOCOL_VERSION) {
        Serial.printf("[ESP-NOW] RX bad version=%u (expected %u)\n",
                      (unsigned)pkt->version, (unsigned)ESPNOW_PROTOCOL_VERSION);
        if (pkt->type != MSG_ACK) {
            sendAckForPacket(pkt, ACK_ERR_BAD_VERSION);
        }
        return;
    }

    char eventId[20];
    espNowFormatEventId(pkt->src, pkt->seq, eventId, sizeof(eventId));

    // 2. Xử lý bản tin ACK từ Node B
    if (pkt->type == MSG_ACK) {
        if (s_waitingAck && pkt->ackSeq == s_pendingTx.pkt.seq) {
            uint32_t rtt = millis() - s_pendingSentMs;
            s_stats.txAcked++;
            s_stats.lastRttMs = rtt;
            s_waitingAck = false;

            Serial.printf("[ESP-NOW] RX ACK for seq=%lu status=%u rtt=%lu ms\n",
                          (unsigned long)pkt->ackSeq,
                          (unsigned)pkt->statusCode,
                          (unsigned long)rtt);
        }
        return;
    }

    // 3. Kiểm tra chống trùng (idempotent: nếu trùng vẫn trả ACK nhưng không thực thi lại)
    if (isDuplicatePacket(pkt->sessionId, pkt->seq)) {
        s_stats.rxDuplicates++;
        Serial.printf("[ESP-NOW] RX DUPLICATE event=%s type=%s session=%s\n",
                      eventId, espNowMsgTypeToStr(pkt->type), pkt->sessionId);
        sendAckForPacket(pkt, ACK_ERR_DUPLICATE);
        return;
    }

    // 4. Kiểm tra session_id với các lệnh không phải khởi tạo phiên mới / RESET / HELLO
    bool isSessionIndependent = (pkt->type == MSG_HELLO ||
                                 pkt->type == MSG_CONFIG_SESSION ||
                                 pkt->type == MSG_RESET);
    if (!isSessionIndependent &&
        strncmp(pkt->sessionId, espNowGetSessionId(), ESPNOW_MAX_SESSION_ID_LEN) != 0) {
        Serial.printf("[ESP-NOW] RX BAD SESSION event=%s type=%s got=%s cur=%s\n",
                      eventId, espNowMsgTypeToStr(pkt->type),
                      pkt->sessionId, espNowGetSessionId());
        sendAckForPacket(pkt, ACK_ERR_BAD_SESSION);
        return;
    }

    // Nếu là CONFIG_SESSION, cập nhật session_id mới của phiên
    if (pkt->type == MSG_CONFIG_SESSION && pkt->sessionId[0] != '\0') {
        espNowSetSessionId(pkt->sessionId);
    }

    // Lưu vào bộ đệm chống trùng và phản hồi ACK cho Node B
    recordPacketInDedup(pkt->sessionId, pkt->seq);
    Serial.printf("[ESP-NOW] RX event=%s type=%s session=%s seq=%lu\n",
                  eventId, espNowMsgTypeToStr(pkt->type),
                  pkt->sessionId, (unsigned long)pkt->seq);
    sendAckForPacket(pkt, ACK_OK);

    // Chuyển bản tin lên tầng business logic (FSM của Node A)
    if (s_cmdCallback) {
        s_cmdCallback(pkt);
    }
}

// Public API
bool initEspNow(const uint8_t peerMac[6], uint8_t wifiChannel) {
    if (peerMac == NULL) {
        return false;
    }

    memcpy(s_peerMac, peerMac, 6);
    memset(s_dedupCache, 0, sizeof(s_dedupCache));
    s_dedupWriteIdx = 0;
    s_waitingAck = false;
    s_peerConnected = false;
    s_lastPeerRxMs = 0;
    s_lastHeartbeatMs = millis();

    if (s_stateMutex == NULL) {
        s_stateMutex = xSemaphoreCreateMutex();
    }
    if (s_rxQueue == NULL) {
        s_rxQueue = xQueueCreate(ESPNOW_RX_QUEUE_LEN, sizeof(RxQueueItem));
    }
    if (s_txQueue == NULL) {
        s_txQueue = xQueueCreate(ESPNOW_TX_QUEUE_LEN, sizeof(TxQueueItem));
    }
    if (!s_stateMutex || !s_rxQueue || !s_txQueue) {
        Serial.println("[ESP-NOW] Failed to create FreeRTOS primitives");
        return false;
    }

    // Cấu hình Wi-Fi ở chế độ STA và chốt kênh chung với YoloUNO (tránh lệch channel)
    WiFi.mode(WIFI_STA);
    WiFi.disconnect(false, true);
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(wifiChannel, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);

    if (esp_now_init() != ESP_OK) {
        Serial.println("[ESP-NOW] esp_now_init() failed");
        return false;
    }

    esp_now_register_recv_cb(onEspNowRecv);
    esp_now_register_send_cb(onEspNowSend);

    // Đăng ký unicast peer (Node B - YoloUNO)
    esp_now_peer_info_t peerInfo;
    memset(&peerInfo, 0, sizeof(peerInfo));
    memcpy(peerInfo.peer_addr, s_peerMac, 6);
    peerInfo.channel = wifiChannel;
    peerInfo.ifidx = WIFI_IF_STA;
    peerInfo.encrypt = false;

    if (esp_now_is_peer_exist(s_peerMac)) {
        esp_now_del_peer(s_peerMac);
    }
    if (esp_now_add_peer(&peerInfo) != ESP_OK) {
        Serial.println("[ESP-NOW] Failed to add peer Node B");
        return false;
    }

    s_initialized = true;
    Serial.printf("[ESP-NOW] Init OK on channel %u | Peer B: %02X:%02X:%02X:%02X:%02X:%02X\n",
                  (unsigned)wifiChannel,
                  s_peerMac[0], s_peerMac[1], s_peerMac[2],
                  s_peerMac[3], s_peerMac[4], s_peerMac[5]);
    espNowPrintMac();
    return true;
}

void espNowTask(void *pvParameters) {
    (void)pvParameters;
    RxQueueItem rxItem;
    TxQueueItem txItem;

    for (;;) {
        if (!s_initialized) {
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }

        // 1. Xử lý toàn bộ gói tin đã được enqueue từ Wi-Fi callback
        while (xQueueReceive(s_rxQueue, &rxItem, 0) == pdTRUE) {
            handleIncomingPacket(&rxItem);
        }

        uint32_t now = millis();

        // 2. Xử lý retry nếu gói đang chờ ACK bị quá thời gian (timeout)
        if (s_waitingAck) {
            if ((now - s_pendingSentMs) >= ESPNOW_ACK_TIMEOUT_MS) {
                if (s_pendingRetryCount < ESPNOW_MAX_RETRY) {
                    s_pendingRetryCount++;
                    s_stats.txRetries++;
                    s_pendingSentMs = now;
                    sendRawPacket(&s_pendingTx.pkt);

                    Serial.printf("[ESP-NOW] RETRY %u/%u type=%s seq=%lu\n",
                                  (unsigned)s_pendingRetryCount,
                                  (unsigned)ESPNOW_MAX_RETRY,
                                  espNowMsgTypeToStr(s_pendingTx.pkt.type),
                                  (unsigned long)s_pendingTx.pkt.seq);
                } else {
                    s_stats.txFailed++;
                    s_waitingAck = false;
                    Serial.printf("[ESP-NOW] TX FAILED after %u retries type=%s seq=%lu\n",
                                  (unsigned)ESPNOW_MAX_RETRY,
                                  espNowMsgTypeToStr(s_pendingTx.pkt.type),
                                  (unsigned long)s_pendingTx.pkt.seq);
                }
            }
        }

        // 3. Nếu không đang chờ ACK, lấy gói tiếp theo từ txQueue để gửi
        if (!s_waitingAck && xQueueReceive(s_txQueue, &txItem, 0) == pdTRUE) {
            char eventId[20];
            espNowFormatEventId(txItem.pkt.src, txItem.pkt.seq, eventId, sizeof(eventId));

            bool ok = sendRawPacket(&txItem.pkt);
            if (txItem.requireAck) {
                s_stats.txTotal++;
                if (ok) {
                    s_pendingTx = txItem;
                    s_pendingSentMs = now;
                    s_pendingRetryCount = 0;
                    s_waitingAck = true;
                } else {
                    s_stats.txFailed++;
                }
            }

            Serial.printf("[ESP-NOW] TX event=%s type=%s session=%s seq=%lu (%s)\n",
                          eventId,
                          espNowMsgTypeToStr(txItem.pkt.type),
                          txItem.pkt.sessionId,
                          (unsigned long)txItem.pkt.seq,
                          ok ? "QUEUED" : "SEND_ERR");
        }

        // 4. Gửi HEARTBEAT định kỳ sang Node B
        if ((now - s_lastHeartbeatMs) >= ESPNOW_HEARTBEAT_INTERVAL_MS) {
            s_lastHeartbeatMs = now;
            espNowSendHeartbeat();
        }

        // 5. Kiểm tra mất kết nối với Node B theo timeout
        if (s_peerConnected && (now - s_lastPeerRxMs) >= ESPNOW_PEER_TIMEOUT_MS) {
            updatePeerConnection(false);
        }

        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

void espNowSetCommandCallback(EspNowCmdCallback cb) {
    s_cmdCallback = cb;
}

void espNowSetConnCallback(EspNowConnCallback cb) {
    s_connCallback = cb;
}

void espNowSetNodeState(NodeAState state) {
    if (s_stateMutex && xSemaphoreTake(s_stateMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        s_nodeState = state;
        xSemaphoreGive(s_stateMutex);
    } else {
        s_nodeState = state;
    }
}

NodeAState espNowGetNodeState(void) {
    NodeAState state = s_nodeState;
    if (s_stateMutex && xSemaphoreTake(s_stateMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        state = s_nodeState;
        xSemaphoreGive(s_stateMutex);
    }
    return state;
}

void espNowSetSessionId(const char *sessionId) {
    if (sessionId == NULL) {
        return;
    }
    if (s_stateMutex && xSemaphoreTake(s_stateMutex, pdMS_TO_TICKS(50)) == pdTRUE) {
        strncpy(s_sessionId, sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
        s_sessionId[ESPNOW_MAX_SESSION_ID_LEN - 1] = '\0';
        xSemaphoreGive(s_stateMutex);
    } else {
        strncpy(s_sessionId, sessionId, ESPNOW_MAX_SESSION_ID_LEN - 1);
        s_sessionId[ESPNOW_MAX_SESSION_ID_LEN - 1] = '\0';
    }
}

const char *espNowGetSessionId(void) {
    return s_sessionId;
}

bool espNowSendHello(void) {
    return enqueueTxPacket(MSG_HELLO, true, 0, 0);
}

bool espNowSendInputOk(uint8_t step, uint8_t attempts) {
    return enqueueTxPacket(MSG_A_INPUT_OK, true, step, attempts);
}

bool espNowSendWrong(uint8_t step, uint8_t attempts) {
    return enqueueTxPacket(MSG_A_WRONG, true, step, attempts);
}

bool espNowSendSolved(uint8_t attempts) {
    return enqueueTxPacket(MSG_A_SOLVED, true, 0, attempts);
}

bool espNowSendHeartbeat(void) {
    // Bật requireAck = true để Node B luôn trả ACK giữ trạng thái ONLINE đều đặn
    return enqueueTxPacket(MSG_HEARTBEAT, true, 0, 0);
}

bool espNowIsPeerConnected(void) {
    return s_peerConnected;
}

void espNowGetStats(EspNowStats *outStats) {
    if (outStats != NULL) {
        *outStats = s_stats;
    }
}

void espNowResetStats(void) {
    memset(&s_stats, 0, sizeof(s_stats));
}

void espNowPrintMac(void) {
    Serial.printf("[ESP-NOW] Node A MAC: %s\n", WiFi.macAddress().c_str());
}

void espNowFormatEventId(uint8_t src, uint32_t seq, char *outBuf, size_t bufSize) {
    if (outBuf == NULL || bufSize == 0) {
        return;
    }
    snprintf(outBuf, bufSize, "%c-%05lu", (char)src, (unsigned long)seq);
}

const char *espNowMsgTypeToStr(uint8_t type) {
    switch (type) {
        case MSG_HELLO:          return "HELLO";
        case MSG_ACK:            return "ACK";
        case MSG_CONFIG_SESSION: return "CONFIG_SESSION";
        case MSG_SHOW_COLORS:    return "SHOW_COLORS";
        case MSG_START_A:        return "START_A";
        case MSG_PAUSE:          return "PAUSE";
        case MSG_RESUME:         return "RESUME";
        case MSG_RESET:          return "RESET";
        case MSG_A_INPUT_OK:     return "A_INPUT_OK";
        case MSG_A_WRONG:        return "A_WRONG";
        case MSG_A_SOLVED:       return "A_SOLVED";
        case MSG_HEARTBEAT:      return "HEARTBEAT";
        default:                 return "UNKNOWN";
    }
}
