#include "main.h"

#ifndef NODE_A_MOCK_MODE
// Địa chỉ Wi-Fi Station MAC của Hộp B (YoloUNO ESP32-S3).
// Lấy nhanh qua Webserver T07 tại http://192.168.4.1/status (trường "wifi_mac")
// hoặc qua lệnh STATUS trên USB Serial của YoloUNO, rồi điền thay cho placeholder dưới đây.
static const uint8_t NODE_B_PEER_MAC[6] = {0x10, 0x20, 0xBA, 0x06, 0x18, 0x38};

static const NodeATransportOps s_espNowTransportOps = {
    .sendInputOk  = espNowSendInputOk,
    .sendWrong    = espNowSendWrong,
    .sendSolved   = espNowSendSolved,
    .setNodeState = espNowSetNodeState,
    .setSessionId = espNowSetSessionId,
    .setRound = espNowSetRound
};
#endif

void setup() {
    Serial.begin(115200);
    // Đợi USB CDC (COM7) kết nối lại tối đa 2.5s để không mất log khởi động
    uint32_t serialWaitStart = millis();
    while (!Serial && (millis() - serialWaitStart) < 2500) {
        delay(50);
    }
    delay(200);

    Serial.println("=========================================");
    Serial.println("PuzzleNet - Node A (ESP32-S3) Starting...");
    Serial.println("=========================================");

    // 1. Khởi tạo phần cứng: LED, LCD 16x2 I2C, 5 nút nhấn chống dội
    initLed();

    // Nháy tuần tự 4 LED khi khởi động để xác nhận bo đã boot vào setup()
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
        setLed(i, true);
        delay(150);
        setLed(i, false);
    }

    initLcd();
    initButton();

    // 2. Khởi tạo tầng giao tiếp (Mock hoặc ESP-NOW thật) và gắn vào FSM
#ifdef NODE_A_MOCK_MODE
    Serial.println("[MODE] Running in NODE_A_MOCK_MODE (Serial Box B Simulator)");
    initMockNodeB();
    initNodeAFsm(mockNodeBGetTransportOps());
#else
    Serial.println("[MODE] Running in PRODUCTION mode (ESP-NOW)");
    initNodeAFsm(&s_espNowTransportOps);

    espNowSetCommandCallback(nodeAOnCommand);
    espNowSetConnCallback(nodeAOnConnChanged);

    if (initEspNow(NODE_B_PEER_MAC, ESPNOW_DEFAULT_CHANNEL)) {
        espNowSendHello();
    } else {
        Serial.println("[ERROR] ESP-NOW init failed!");
        lcdShowLines("ESP-NOW ERROR", "Check Serial");
    }
#endif

    // 3. Tạo các FreeRTOS task chạy song song
    xTaskCreate(getKeyInput, "ReadButton", 2048, NULL, 3, NULL);
    xTaskCreate(nodeAFsmTask, "NodeAFsm", 4096, NULL, 2, NULL);

#ifdef NODE_A_MOCK_MODE
    xTaskCreate(mockNodeBTask, "MockBoxB", 4096, NULL, 1, NULL);
#else
    xTaskCreate(espNowTask, "EspNowComm", 4096, NULL, 2, NULL);
#endif

    Serial.println("Setup complete.");
}

void loop() {
    vTaskDelay(pdMS_TO_TICKS(1000));
}
