#include "game_controller_api.h"
#include "game_state.h"
#include "box_b_live.h"
#include "box_b_webserver.h"
#include "serial_protocol.h"

GameStatusSnapshot gcGetStatus() {
  GameStatusSnapshot st{};
  snprintf(st.sessionId, sizeof(st.sessionId), "%s", game.id);
  st.state = stateName(game.state);
  st.difficulty = configuredDifficulty;
  st.configuredDifficulty = configuredDifficulty;
  st.round = game.round;
  st.seqLen = game.n;
  st.retriesLeft = MAX_WRONG_ATTEMPTS - game.wrongA - game.wrongB;
  st.stepA = game.stepA;
  st.stepB = game.stepB;
  st.wrongA = game.wrongA;
  st.wrongB = game.wrongB;
  st.knob = game.knob;
  st.nodeAOnline = nodeAOnline;
  st.nodeBOnline = true;
#if PUZZLENET_LIVE
  st.liveMode = true;
  st.commandPending = radioCommandPending();
#else
  st.liveMode = false;
  st.commandPending = false;
#endif
  st.bootId = bootId;
  snprintf(st.wifiMac, sizeof(st.wifiMac), "%s", wifiMac.c_str());
  String ip = getWebServerIp();
  snprintf(st.apIp, sizeof(st.apIp), "%s", ip.c_str());
  st.wifiChannel = WEBSERVER_AP_CHANNEL;
  return st;
}
GameCommandResult gcStart(int difficulty) {
  if (difficulty < MIN_DIFFICULTY || difficulty > MAX_DIFFICULTY) {
    return GameCommandResult{false, "difficulty_out_of_range", gcGetStatus()};
  }
  if (game.state != IDLE && game.state != COMPLETED && game.state != FAILED) {
    return GameCommandResult{false, "not_idle", gcGetStatus()};
  }
#if PUZZLENET_LIVE
  if (radioCommandPending()) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
  if (!nodeAOnline) {
    return GameCommandResult{false, "node_a_offline", gcGetStatus()};
  }
  startGame(static_cast<uint8_t>(difficulty), false);
  sendRadioCommand("WEB-START", MSG_CONFIG_SESSION, game.id, false);
  return waitWebRadioCommand();
#else
  startGame(static_cast<uint8_t>(difficulty), true);
  return GameCommandResult{true, "", gcGetStatus()};
#endif
}

GameCommandResult gcPause() {
  if (game.state != SHOWING && game.state != A_INPUT && game.state != B_ACTIVE) {
    return GameCommandResult{false, "cannot_pause", gcGetStatus()};
  }
#if PUZZLENET_LIVE
  if (radioCommandPending()) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
  game.previousState = game.state;
  game.pauseSince = millis();
  game.state = PAUSED;
  sendRadioCommand("WEB-PAUSE", MSG_PAUSE, game.id, false);
  return waitWebRadioCommand();
#else
  game.previousState = game.state;
  game.pauseSince = millis();
  game.state = PAUSED;
  sendEvent("GAME_STATE");
  return GameCommandResult{true, "", gcGetStatus()};
#endif
}

GameCommandResult gcResume() {
  if (game.state != PAUSED) {
    return GameCommandResult{false, "not_paused", gcGetStatus()};
  }
#if PUZZLENET_LIVE
  if (radioCommandPending()) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
  sendRadioCommand("WEB-RESUME", MSG_RESUME, game.id, false);
  return waitWebRadioCommand();
#else
  resumeGame();
  sendEvent("GAME_STATE");
  return GameCommandResult{true, "", gcGetStatus()};
#endif
}

GameCommandResult gcReset() {
#if PUZZLENET_LIVE
  if (radioCommandPending()) {
    return GameCommandResult{false, "command_in_progress", gcGetStatus()};
  }
#endif
  char ended[sizeof(game.id)];
  memcpy(ended, game.id, sizeof(ended));
  resetGame();
  sendEvent("GAME_STATE", -1, "B", ended);
#if PUZZLENET_LIVE
  if (radioIsReady() && nodeAOnline) {
    sendRadioCommand("WEB-RESET", MSG_RESET, ended, false);
    return waitWebRadioCommand();
  }
#endif
  return GameCommandResult{true, "", gcGetStatus()};
}

GameCommandResult gcSetDifficulty(int difficulty) {
  if (game.state != IDLE && game.state != COMPLETED && game.state != FAILED) {
    return GameCommandResult{false, "session_active", gcGetStatus()};
  }
  if (difficulty < MIN_DIFFICULTY || difficulty > MAX_DIFFICULTY) {
    return GameCommandResult{false, "invalid_difficulty", gcGetStatus()};
  }
  configuredDifficulty = static_cast<uint8_t>(difficulty);
  sendEvent("GAME_STATE");
  return GameCommandResult{true, "", gcGetStatus()};
}
