#ifndef INCLUDE_LED_H
#define INCLUDE_LED_H

#include "global.h"

void initLed(void);
void setLed(uint8_t idx, bool on);
bool toggleLed(uint8_t idx);
void setAllLeds(bool on);
void allLedsOff(void);

#endif // INCLUDE_LED_H
