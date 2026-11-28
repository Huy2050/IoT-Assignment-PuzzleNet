#include "main.h"

// Task xử lý sự kiện nút nhấn, điều khiển LED tương ứng và cập nhật LCD
void taskHandleButtons(void *pvParameters) {
    (void)pvParameters;
    char line0[LCD_COLS + 1];
    char line1[LCD_COLS + 1];

    for (;;) {
        // Kiểm tra 4 nút màu
        for (uint8_t i = 0; i < NUM_COLOR_BUTTONS; i++) {
            if (isButtonPressed(i)) {
                bool on = toggleLed(i);
                Serial.printf("BTN %s PRESSED -> LED %s %s\n",
                              colorName[i], colorName[i], on ? "ON" : "OFF");

                snprintf(line0, sizeof(line0), "BTN: %s", colorName[i]);
                snprintf(line1, sizeof(line1), "LED: %s", on ? "ON" : "OFF");
                lcdShowLines(line0, line1);
            }

            if (isButtonHold(i)) {
                setLed(i, true);
                Serial.printf("BTN %s HOLD -> LED %s ON\n", colorName[i], colorName[i]);

                snprintf(line0, sizeof(line0), "BTN: %s HOLD", colorName[i]);
                snprintf(line1, sizeof(line1), "LED: ON");
                lcdShowLines(line0, line1);
            }
        }

        // Nút reset tắt toàn bộ LED và đưa LCD về màn hình chờ
        if (isButtonPressed(BTN_RESET)) {
            allLedsOff();
            Serial.println("BTN RESET PRESSED -> ALL LEDS OFF");
            lcdShowLines("Reset Complete", "All LEDs OFF");
        }

        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("ESP32-S3 Starting...");

    // Khởi tạo LED, LCD và nút nhấn
    initLed();
    initLcd();
    initButton();

    // Tạo các FreeRTOS task đọc và xử lý nút nhấn
    xTaskCreate(getKeyInput, "ReadButton", 2048, NULL, 2, NULL);
    xTaskCreate(taskHandleButtons, "HandleButton", 4096, NULL, 1, NULL);

    Serial.println("Setup complete.");
}

void loop() {
    vTaskDelay(pdMS_TO_TICKS(1000));
}
