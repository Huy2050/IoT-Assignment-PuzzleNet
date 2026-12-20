#include "led.h"


void initLed(void) {
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
        pinMode(ledPin[i], OUTPUT);
        digitalWrite(ledPin[i], LOW);
    }
}

void setLed(uint8_t idx, bool on) {
    if (idx >= NUM_LEDS) {
        return;
    }
    digitalWrite(ledPin[idx], on ? HIGH : LOW);
}

void setAllLeds(bool on) {
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
        setLed(i, on);
    }
}

void allLedsOff(void) {
    setAllLeds(false);
}
