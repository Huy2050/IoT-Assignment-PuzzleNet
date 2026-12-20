#pragma once

#include <Arduino.h>
#include <stdint.h>

// ============================================================================
// Game Controller API (Giao dien cong khai cho Webserver T07)
// Webserver chi goi qua API nay, KHONG doc bien noi bo va KHONG lo dap an.
// ============================================================================
struct GameStatusSnapshot {
  char sessionId[24];
  const char *state;
  uint8_t difficulty;
  uint8_t configuredDifficulty;
  uint8_t round;
  uint8_t seqLen;
  uint8_t retriesLeft;
  uint8_t stepA;
  uint8_t stepB;
  uint8_t wrongA;
  uint8_t wrongB;
  int knob;
  bool nodeAOnline;
  bool nodeBOnline;
  bool liveMode;
  bool commandPending;
  uint32_t bootId;
  char wifiMac[20];
  char apIp[20];
  uint8_t wifiChannel;
};

struct GameCommandResult {
  bool accepted;
  const char *reason;
  GameStatusSnapshot status;
};

GameStatusSnapshot gcGetStatus();
GameCommandResult gcStart(int difficulty);
GameCommandResult gcPause();
GameCommandResult gcResume();
GameCommandResult gcReset();
GameCommandResult gcSetDifficulty(int difficulty);
