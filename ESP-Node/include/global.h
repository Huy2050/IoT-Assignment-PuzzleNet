#ifndef INCLUDE_GLOBAL_H
#define INCLUDE_GLOBAL_H

#include <Arduino.h>
#include <stdbool.h>
#include <stdint.h>

// Trạng thái nút nhấn (INPUT_PULLUP: thả = HIGH, nhấn = LOW)
#define NORMAL_STATE        HIGH
#define PRESSED_STATE       LOW

// Cấu hình số lượng nút, chu kỳ quét và thời gian nhấn giữ
#define MAX_BUTTON          5
#define NUM_COLOR_BUTTONS   4
#define BUTTON_SCAN_MS      10
#define TIME_FOR_HOLD       100     // 100 * 10ms = 1000ms

// Chân GPIO cho 4 nút màu và 1 nút reset (ESP32-S3 N16R8)
// Tránh các chân strapping (0, 3, 45, 46), USB (19, 20), Flash/PSRAM (26-37)
#define BTN_RED_PIN         4
#define BTN_BLUE_PIN        5
#define BTN_YELLOW_PIN      6
#define BTN_GREEN_PIN       7
#define BTN_RESET_PIN       15

// Chỉ số các nút trong mảng button[]
#define BTN_RED             0
#define BTN_BLUE            1
#define BTN_YELLOW          2
#define BTN_GREEN           3
#define BTN_RESET           4

// Chân GPIO cho 4 LED màu tương ứng 4 nút màu
#define NUM_LEDS            4
#define LED_RED_PIN         10
#define LED_BLUE_PIN        11
#define LED_YELLOW_PIN      12
#define LED_GREEN_PIN       13

// Cấu hình giao tiếp I2C và kích thước LCD
#define I2C_SDA_PIN         8
#define I2C_SCL_PIN         9
#define LCD_ADDR            0x27
#define LCD_COLS            16
#define LCD_ROWS            2

// Cấu trúc quản lý trạng thái và chống dội nút nhấn
typedef struct {
    volatile bool pressFlag;
    uint32_t timeForPress;
    volatile bool holdFlag;
    uint8_t reg0;
    uint8_t reg1;
    uint8_t reg2;
    uint8_t reg3;
} buttonFeat;

// Biến toàn cục dùng chung
extern buttonFeat button[MAX_BUTTON];
extern const uint8_t buttonPin[MAX_BUTTON];
extern const uint8_t ledPin[NUM_LEDS];
extern const char *const colorName[NUM_LEDS];

#endif // INCLUDE_GLOBAL_H
