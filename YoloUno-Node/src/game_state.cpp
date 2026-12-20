#include "game_state.h"
#include "box_b_inputs.h"
#include "box_b_live.h"
#include "serial_protocol.h"

Session game;
static uint32_t nextSession = 0;
uint32_t bootId = 0;
uint8_t configuredDifficulty = MIN_DIFFICULTY;
bool nodeAOnline = false;
String wifiMac;
int latestAdc = -1;

void setKnob(int level) {
  if (game.knob != level) {
    game.knob = level;
    game.holding = false;
  }
}

const char *stateName(GameState s) {
  switch (s) {
    case IDLE: return "IDLE";
    case SHOWING: return "SHOWING";
    case A_INPUT: return "A_INPUT";
    case B_ACTIVE: return "B_ACTIVE";
    case PAUSED: return "PAUSED";
    case COMPLETED: return "COMPLETED";
    case FAILED: return "FAILED";
  }
  return "UNKNOWN";
}

void resetGame() {
  memset(&game, 0, sizeof(game));
  game.state = IDLE;
  game.previousState = IDLE;
  game.knob = -1;
  setLatch(false);
  clearWrongIndicator();
}

static void prepareRound() {
  ++game.round;
  game.n = configuredDifficulty + game.round - 1;
  for (uint8_t i = 0; i < game.n; ++i) game.colors[i] = random(0, 4);
  const uint8_t previous = game.secret;
  do { game.secret = random(1, 10) * 10; } while (game.secret == previous);
  game.stepA = 0;
  game.knob = -1;
  game.holding = false;
  game.releaseRequired = game.round > 1;
  game.releaseValue = previous;
  game.state = SHOWING;
}

void startGame(uint8_t difficulty, bool emit) {
  resetGame();
  configuredDifficulty = difficulty;
  ++nextSession;
  snprintf(game.id, sizeof(game.id), "S-%08lX-%08lX", (unsigned long)bootId, (unsigned long)nextSession);
  prepareRound();
  if (emit) sendEvent("GAME_STATE");
}

void updateGame() {
  if (game.state != B_ACTIVE || game.knob < 0) return;
  int value = game.knob;
  uint32_t now = millis();

  if (game.releaseRequired) {
    if (value == game.releaseValue) return;
    game.releaseRequired = false;
    game.holding = false;
  }
  if (!game.holding) {
    game.holding = true;
    game.holdSince = now;
    return;
  }
  if ((uint32_t)(now - game.holdSince) < HOLD_MS) return;
  game.holding = false;

  if (value == game.secret) {
    ++game.stepB;
    sendEvent("B_STEP_OK", value);
    if (game.round == GAME_ROUNDS) {
      game.state = COMPLETED;
      setLatch(true);
      sendEvent("COMPLETE");
#if PUZZLENET_LIVE
      sendRadioCommand("", MSG_SESSION_END, game.id, false);
#endif
      return;
    }
    prepareRound();
#if PUZZLENET_LIVE
    sendRadioCommand("", MSG_CONFIG_SESSION, game.id, false);
#else
    sendEvent("GAME_STATE");
#endif
    return;
  } else {
    ++game.wrongB;
    signalWrongInput();
    sendEvent("B_WRONG", value);
    if (game.wrongA + game.wrongB >= MAX_WRONG_ATTEMPTS) {
      game.state = FAILED;
      sendEvent("FAIL");
#if PUZZLENET_LIVE
      sendRadioCommand("", MSG_SESSION_END, game.id, false);
#endif
      sendEvent("GAME_STATE");
      return;
    }
  }
  game.releaseRequired = true;
  game.releaseValue = value;
}

void resumeGame() {
  if (game.holding) game.holdSince += millis() - game.pauseSince;
  game.state = game.previousState;
}
