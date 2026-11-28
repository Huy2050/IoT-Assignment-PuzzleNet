#include "global.h"

buttonFeat button[MAX_BUTTON];

const uint8_t buttonPin[MAX_BUTTON] = {
    BTN_RED_PIN,
    BTN_BLUE_PIN,
    BTN_YELLOW_PIN,
    BTN_GREEN_PIN,
    BTN_RESET_PIN
};

const uint8_t ledPin[NUM_LEDS] = {
    LED_RED_PIN,
    LED_BLUE_PIN,
    LED_YELLOW_PIN,
    LED_GREEN_PIN
};

const char *const colorName[NUM_LEDS] = {
    "RED",
    "BLUE",
    "YELLOW",
    "GREEN"
};