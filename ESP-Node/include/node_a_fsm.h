#ifndef INCLUDE_NODE_A_FSM_H
#define INCLUDE_NODE_A_FSM_H

#include "global.h"
#include "espnow_comm.h"
#include "button.h"
#include "led.h"
#include "lcd_display.h"

// Interface tầng transport (tách biệt hoàn toàn Business Logic khỏi ESP-NOW / Mock)
typedef struct {
    bool (*sendInputOk)(uint8_t step, uint8_t attempts);
    bool (*sendWrong)(uint8_t step, uint8_t attempts);
    bool (*sendSolved)(uint8_t attempts);
    void (*setNodeState)(NodeAState state);
    void (*setSessionId)(const char *sessionId);
    void (*setRound)(uint8_t round);
} NodeATransportOps;

// Khởi tạo FSM của Node A với tầng transport tương ứng (ESP-NOW thật hoặc Mock)
bool initNodeAFsm(const NodeATransportOps *ops);

// FreeRTOS task chạy máy trạng thái non-blocking cho Hộp A
void nodeAFsmTask(void *pvParameters);

// Callback nhận lệnh từ tầng transport (an toàn khi gọi từ task khác)
void nodeAOnCommand(const EspNowPacket *pkt);

// Callback báo trạng thái kết nối với Hộp B (ONLINE / OFFLINE)
void nodeAOnConnChanged(bool connected);

// Tiện ích tra cứu trạng thái và in debug ra Serial
const char *nodeAStateToStr(NodeAState state);
void nodeAPrintStatus(void);

#endif // INCLUDE_NODE_A_FSM_H
