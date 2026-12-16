#pragma once
#include <Arduino.h>

// Confirm these GPIO numbers in the official OhStem pin map before enabling I/O.
constexpr int POT_GPIO = -1;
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
