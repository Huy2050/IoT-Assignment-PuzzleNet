#ifndef INCLUDE_ESPNOW_COMM_H
#define INCLUDE_ESPNOW_COMM_H

#include "global.h"
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_idf_version.h>
#include <freertos/FreeRTOS.h>
#include <freertos/queue.h>
#include <freertos/semphr.h>
#include <stddef.h>
#include <string.h>
#include <stdio.h>

// ============================================================================
// Cấu hình giao thức ESP-NOW (PuzzleNet Protocol v2 - Node A / TV1)
// Khớp từng byte với YoloUno-Node/include/puzzlenet_wire.h (56 bytes, kênh 1)
// ============================================================================
#define ESPNOW_PROTOCOL_VERSION         2
#define ESPNOW_NODE_ID_A                'A'
#define ESPNOW_NODE_ID_B                'B'

#define ESPNOW_MAX_SESSION_ID_LEN       24
#define ESPNOW_MAX_SEQ_LEN              6       // Độ khó N = 3..6

#define ESPNOW_DEFAULT_CHANNEL          1       // Chốt kênh Wi-Fi chung giữa Node A & YoloUNO (B)
#define ESPNOW_ACK_TIMEOUT_MS           300     // Thời gian chờ ACK trước khi retry (ms)
#define ESPNOW_MAX_RETRY                3       // Số lần gửi lại tối đa khi mất ACK
#define ESPNOW_HEARTBEAT_INTERVAL_MS    2000    // Chu kỳ gửi HEARTBEAT (ms)
#define ESPNOW_PEER_TIMEOUT_MS          6000    // Quá thời gian này không có phản hồi từ B -> OFFLINE

#define ESPNOW_RX_QUEUE_LEN             16
#define ESPNOW_TX_QUEUE_LEN             8
#define ESPNOW_DEDUP_CACHE_SIZE         16

// Enum dùng chung
typedef enum : uint8_t {
    MSG_NONE            = 0,

    // Bản tin điều khiển chung
    MSG_HELLO           = 1,
    MSG_ACK             = 2,

    // B -> A (YoloUNO -> ESP Node A)
    MSG_CONFIG_SESSION  = 10,
    MSG_SHOW_COLORS     = 11,
    MSG_START_A         = 12,
    MSG_PAUSE           = 13,
    MSG_RESUME          = 14,
    MSG_RESET           = 15,

    // A -> B (ESP Node A -> YoloUNO)
    MSG_A_INPUT_OK      = 20,
    MSG_A_WRONG         = 21,
    MSG_A_SOLVED        = 22,
    MSG_HEARTBEAT       = 23
} EspNowMsgType;

typedef enum : uint8_t {
    NODE_A_IDLE         = 0,
    NODE_A_SHOWING      = 1,
    NODE_A_INPUT        = 2,
    NODE_A_PAUSED       = 3,
    NODE_A_SOLVED       = 4,
    NODE_A_FAILED       = 5
} NodeAState;

typedef enum : uint8_t {
    ACK_OK                  = 0,
    ACK_ERR_BAD_VERSION     = 1,
    ACK_ERR_BAD_SESSION     = 2,
    ACK_ERR_DUPLICATE       = 3,
    ACK_ERR_INVALID_STATE   = 4
} EspNowAckStatus;

// Gói tin ESP-NOW (Packed, cố định 56 bytes theo PuzzleNet Protocol v2)
typedef struct __attribute__((packed)) {
    uint8_t  version;                           // Phiên bản giao thức (v = 2)
    uint8_t  src;                               // Nguồn gửi: 'A' hoặc 'B'
    uint8_t  type;                              // EspNowMsgType
    uint8_t  nodeState;                         // NodeAState hiện tại
    uint8_t  statusCode;                        // EspNowAckStatus (dùng trong MSG_ACK)
    char     sessionId[ESPNOW_MAX_SESSION_ID_LEN]; // Mã phiên, vd: "S-1A2B3C4D-00000001"
    uint32_t seq;                               // Số thứ tự tăng dần theo từng node
    uint32_t ackSeq;                            // seq của gói tin đang được xác nhận (ACK)
    uint32_t tMs;                               // Thời gian monotonic millis() tại thiết bị gửi
    uint8_t  seqLen;                            // Độ khó N (3..6) cho CONFIG_SESSION
    uint8_t  colors[ESPNOW_MAX_SEQ_LEN];        // Chuỗi màu (0..3)
    uint8_t  numbers[ESPNOW_MAX_SEQ_LEN];       // Chuỗi số bí mật (10..90)
    uint8_t  step;                              // Bước hiện tại (cho A_INPUT_OK / A_WRONG)
    uint8_t  attempts;                          // Số lần thử / số lần sai
} EspNowPacket;

static_assert(sizeof(EspNowPacket) == 56, "EspNowPacket phai co kich thuoc 56 byte theo Protocol v2!");

// Thống kê phục vụ đo đạc & báo cáo
typedef struct {
    uint32_t txTotal;           // Tổng số bản tin có yêu cầu ACK đã phát (lần đầu)
    uint32_t txAcked;           // Số bản tin nhận được ACK hợp lệ
    uint32_t txFailed;          // Số bản tin thất bại sau khi hết retry
    uint32_t txRetries;         // Tổng số lần gửi lại (retry)
    uint32_t rxTotal;           // Tổng số gói nhận từ B
    uint32_t rxDuplicates;      // Số gói bị trùng seq/session đã chặn
    uint32_t lastRttMs;         // Thời gian vòng lặp gửi -> nhận ACK gần nhất (ms)
} EspNowStats;

// Callback tầng ứng dụng (chạy trong ngữ cảnh espNowTask, KHÔNG chạy trong Wi-Fi callback)
typedef void (*EspNowCmdCallback)(const EspNowPacket *pkt);
typedef void (*EspNowConnCallback)(bool connected);

// API khởi tạo và điều khiển

// Khởi tạo Wi-Fi STA, chốt kênh Wi-Fi, đăng ký peer (Node B) và tạo queue
bool initEspNow(const uint8_t peerMac[6], uint8_t wifiChannel = ESPNOW_DEFAULT_CHANNEL);

// FreeRTOS task xử lý hàng đợi RX/TX, retry ACK và heartbeat
void espNowTask(void *pvParameters);

// Đăng ký callback cho tầng business logic (FSM của Node A)
void espNowSetCommandCallback(EspNowCmdCallback cb);
void espNowSetConnCallback(EspNowConnCallback cb);

// Cập nhật trạng thái và session_id hiện tại của Node A
void espNowSetNodeState(NodeAState state);
NodeAState espNowGetNodeState(void);
void espNowSetSessionId(const char *sessionId);
const char *espNowGetSessionId(void);

// Các hàm gửi bản tin từ Node A -> Node B (không chặn, đẩy vào txQueue)
bool espNowSendHello(void);
bool espNowSendInputOk(uint8_t step, uint8_t attempts);
bool espNowSendWrong(uint8_t step, uint8_t attempts);
bool espNowSendSolved(uint8_t attempts);
bool espNowSendHeartbeat(void);

// Kiểm tra kết nối, thống kê và tiện ích log
bool espNowIsPeerConnected(void);
void espNowGetStats(EspNowStats *outStats);
void espNowResetStats(void);
void espNowPrintMac(void);
void espNowFormatEventId(uint8_t src, uint32_t seq, char *outBuf, size_t bufSize);
const char *espNowMsgTypeToStr(uint8_t type);

#endif // INCLUDE_ESPNOW_COMM_H
