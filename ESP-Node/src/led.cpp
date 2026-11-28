#include "led.h"

static bool ledState[NUM_LEDS] = {false, false, false, false};

void initLed(void) {
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
        pinMode(ledPin[i], OUTPUT);
        digitalWrite(ledPin[i], LOW);
        ledState[i] = false;
    }
}

void setLed(uint8_t idx, bool on) {
    if (idx >= NUM_LEDS) {
        return;
    }
    ledState[idx] = on;
    digitalWrite(ledPin[idx], on ? HIGH : LOW);
}

bool toggleLed(uint8_t idx) {
    if (idx >= NUM_LEDS) {
        return false;
    }
    bool nextState = !ledState[idx];
    setLed(idx, nextState);
    return nextState;
}

void setAllLeds(bool on) {
    for (uint8_t i = 0; i < NUM_LEDS; i++) {
        setLed(i, on);
    }
}

void allLedsOff(void) {
    setAllLeds(false);
}
