#pragma once

#include "box_b_config.h"
#if PUZZLENET_LIVE
#include "game_controller_api.h"

void setupLive();
void tickLive();
bool radioCommandPending();
bool pendingRadioCommandMatches(const String &id);
bool radioIsReady();
void sendRadioCommand(const String &id, uint8_t type, const char *session,
                      bool emitSerialReply = true);
GameCommandResult waitWebRadioCommand();
#endif
