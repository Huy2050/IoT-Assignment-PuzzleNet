#pragma once
#include <Arduino.h>

// Confirm these GPIO numbers in the official OhStem pin map before enabling I/O.
constexpr int POT_GPIO = 1;
constexpr int SERVO_GPIO = -1;
constexpr int LCD_SDA_GPIO = -1;
constexpr int LCD_SCL_GPIO = -1;
constexpr int WRONG_LED_GPIO = -1;

constexpr int POT_MIN = 0;
constexpr int POT_MAX = 4095;
constexpr int LOCK_US = 1500;
constexpr int UNLOCK_US = 1600;
constexpr uint8_t LCD_ADDRESS = 0x27;

// Fill in Node A's Wi-Fi Station MAC before running live.
constexpr uint8_t NODE_A_MAC[6] = {0, 0, 0, 0, 0, 0};

// ============================================================================
// Webserver T07 (SoftAP co dinh kenh 1, khong xung dot ESP-NOW voi Node A)
// ============================================================================
#ifndef WEBSERVER_ENABLED
#define WEBSERVER_ENABLED       1
#endif
constexpr uint16_t WEBSERVER_PORT        = 80;
constexpr char WEBSERVER_AP_SSID[]       = "PuzzleNet-BoxB";
constexpr char WEBSERVER_AP_PASS[]       = "puzzlenet123";
constexpr uint8_t WEBSERVER_AP_CHANNEL   = 1;     // Khop ESPNOW_DEFAULT_CHANNEL
constexpr uint8_t WEBSERVER_AP_MAX_CONN  = 4;
constexpr uint32_t WEBSERVER_CMD_WAIT_MS = 1500;  // Cho ACK ESP-NOW tu Node A (toi da 3x300ms + du phong)
