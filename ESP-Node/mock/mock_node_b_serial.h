#ifndef MOCK_NODE_B_SERIAL_H
#define MOCK_NODE_B_SERIAL_H

#include "node_a_fsm.h"

// Khởi tạo bộ giả lập Hộp B chạy qua Serial Monitor (dùng cho env: esp32-s3-mock)
void initMockNodeB(void);

// Lấy bảng hàm transport giả lập để gắn vào initNodeAFsm()
const NodeATransportOps *mockNodeBGetTransportOps(void);

// FreeRTOS task đọc lệnh từ Serial Monitor và đẩy gói tin giả lập vào FSM của Node A
void mockNodeBTask(void *pvParameters);

// API điều khiển Mock trực tiếp bằng nút nhấn vật lý (không cần Serial Monitor)
void mockNodeBStartRandom(uint8_t seqLen);
void mockNodeBSendPause(void);
void mockNodeBSendResume(void);
void mockNodeBSendReset(void);

#endif // MOCK_NODE_B_SERIAL_H
