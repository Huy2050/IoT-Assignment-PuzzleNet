#pragma once
#include <Arduino.h>
#include "puzzlenet_wire.h"

#ifndef PUZZLENET_LIVE
#define PUZZLENET_LIVE 0
#endif

constexpr uint8_t LED_PIN = 48;
constexpr uint8_t MIN_DIFFICULTY = 3;
constexpr uint8_t MAX_DIFFICULTY = ESPNOW_MAX_SEQ_LEN - GAME_ROUNDS + 1;
constexpr uint8_t MAX_WRONG_ATTEMPTS = 3;
constexpr uint32_t HOLD_MS = 3000;
constexpr uint32_t RETRY_MS = 1500;
constexpr size_t MAX_LINE = 511;
constexpr uint8_t MAX_PENDING = 16;
constexpr uint8_t CMD_HISTORY = 8;
constexpr uint32_t SERIAL_BAUD = 115200;
constexpr uint32_t INPUT_INTERVAL_MS = 40;
constexpr uint32_t WRONG_LED_MS = 200;
constexpr int ADC_SAMPLES = 8;

// OhStem Yolo UNO (ESP32-S3) confirmed pin map:
constexpr int POT_GPIO = 1;        // A0 - Biến trở 10kΩ (cấp 3.3V/GND)
constexpr int SERVO_GPIO = 5;      // D2 - Servo chốt mô hình (nguồn 5V ngoài, chung GND)
constexpr int LCD_SDA_GPIO = 11;   // I2C1 SDA (cổng Grove đỏ)
constexpr int LCD_SCL_GPIO = 12;   // I2C1 SCL (cổng Grove đỏ)
constexpr int WRONG_LED_GPIO = 7;  // D4 - LED đỏ báo xoay sai

constexpr int POT_MIN = 0;
constexpr int POT_MAX = 4095;
constexpr int LOCK_US = 1500;
constexpr int UNLOCK_US = 1600;
constexpr uint8_t LCD_ADDRESS = 0x21;

// Fill in Node A's Wi-Fi Station MAC before running live.
constexpr uint8_t NODE_A_MAC[6] = {0x7C, 0xE8, 0xB1, 0xAA, 0X7D, 0xC8};

// ============================================================================
// Webserver T07 (SoftAP co dinh kenh 1, khong xung dot ESP-NOW voi Node A)
// ============================================================================
#ifndef WEBSERVER_ENABLED
#define WEBSERVER_ENABLED       1
#endif
constexpr uint16_t WEBSERVER_PORT        = 80;
constexpr char WEBSERVER_AP_SSID[]       = "PuzzleNet-BoxB";
constexpr char WEBSERVER_AP_PASS[]       = "puzzlenet123";
constexpr uint8_t WEBSERVER_AP_CHANNEL   = ESPNOW_DEFAULT_CHANNEL;     // Khop ESPNOW_DEFAULT_CHANNEL
constexpr uint8_t WEBSERVER_AP_MAX_CONN  = 4;
constexpr uint32_t WEBSERVER_CMD_WAIT_MS = 1500;  // Cho ACK ESP-NOW tu Node A (toi da 3x300ms + du phong)
