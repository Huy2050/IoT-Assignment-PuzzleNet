#pragma once

#include "box_b_config.h"

enum GameState { IDLE, SHOWING, A_INPUT, B_ACTIVE, PAUSED, COMPLETED, FAILED };

struct Session {
  char id[ESPNOW_MAX_SESSION_ID_LEN];
  uint8_t n;
  uint8_t colors[ESPNOW_MAX_SEQ_LEN];
  uint8_t round;
  uint8_t secret;
  uint8_t stepB;
  uint8_t wrongB;
  uint8_t stepA;
  uint8_t wrongA;
  int knob;
  GameState state;
  GameState previousState;
  bool holding;
  bool releaseRequired;
  int releaseValue;
  uint32_t holdSince;
  uint32_t pauseSince;
};

extern Session game;
extern uint32_t bootId;
extern uint8_t configuredDifficulty;
extern bool nodeAOnline;
extern String wifiMac;
extern int latestAdc;

const char *stateName(GameState state);
void setKnob(int level);
void resetGame();
void startGame(uint8_t difficulty, bool emit = true);
void updateGame();
void resumeGame();
