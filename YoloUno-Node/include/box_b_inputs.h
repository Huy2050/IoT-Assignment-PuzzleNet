#pragma once

#include "box_b_config.h"

void setupOutputs();
void setLatch(bool unlocked);
void clearWrongIndicator();
void signalWrongInput();
#if PUZZLENET_LIVE
void setupLiveInputs();
void tickInputs();
#endif
