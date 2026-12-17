#pragma once
#include <stdint.h>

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

// Gói tin ESP-NOW PuzzleNet v2 có kích thước cố định 56 byte.
typedef struct __attribute__((packed)) {
    uint8_t  version;                           // Phiên bản giao thức (v = 2)
    uint8_t  src;                               // Nguồn gửi: 'A' hoặc 'B'
    uint8_t  type;                              // EspNowMsgType
    uint8_t  nodeState;                         // NodeAState hiện tại
    uint8_t  statusCode;                        // EspNowAckStatus (dùng trong MSG_ACK)
    char     sessionId[ESPNOW_MAX_SESSION_ID_LEN]; // Mã phiên, vd: "S001"
    uint32_t seq;                               // Số thứ tự tăng dần theo từng node
    uint32_t ackSeq;                            // seq của gói tin đang được xác nhận (ACK)
    uint32_t tMs;                               // Thời gian monotonic millis() tại thiết bị gửi
    uint8_t  seqLen;                            // Độ khó N (3..6) cho CONFIG_SESSION
    uint8_t  colors[ESPNOW_MAX_SEQ_LEN];        // Chuỗi màu (0..3)
    uint8_t  numbers[ESPNOW_MAX_SEQ_LEN];       // Chuỗi số bí mật (10..90)
    uint8_t  step;                              // Bước hiện tại (cho A_INPUT_OK / A_WRONG)
    uint8_t  attempts;                          // Số lần thử / số lần sai
} EspNowPacket;

static_assert(sizeof(EspNowPacket) == 56, "EspNowPacket must have the v2 wire size");
