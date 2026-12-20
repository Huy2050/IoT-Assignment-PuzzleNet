#include "box_b_inputs.h"
#include "game_state.h"

#if PUZZLENET_LIVE
#include "lcd_display.h"

static bool servoReady = false;
static uint32_t wrongLedAt = 0;
static bool wrongLedActive = false;
static uint32_t lastInputAt = 0;

#endif

void setupOutputs() {
  pinMode(LED_PIN, OUTPUT);
}

void setLatch(bool unlocked) {
#if PUZZLENET_LIVE
  if (servoReady) {
    const int pulse = unlocked ? UNLOCK_US : LOCK_US;
    ledcWrite(SERVO_GPIO, static_cast<uint32_t>(pulse) * 4096 / 20000);
  }
#endif
  digitalWrite(LED_PIN, unlocked ? HIGH : LOW);
}

void clearWrongIndicator() {
#if PUZZLENET_LIVE
  if (WRONG_LED_GPIO >= 0) digitalWrite(WRONG_LED_GPIO, LOW);
  wrongLedActive = false;
#endif
}

void signalWrongInput() {
#if PUZZLENET_LIVE
  if (WRONG_LED_GPIO >= 0) {
    digitalWrite(WRONG_LED_GPIO, HIGH);
    wrongLedAt = millis();
    wrongLedActive = true;
  }
#endif
}

#if PUZZLENET_LIVE
void setupLiveInputs() {
  if (WRONG_LED_GPIO >= 0) pinMode(WRONG_LED_GPIO, OUTPUT);
  if (SERVO_GPIO >= 0 && SERVO_GPIO != LED_PIN) {
    servoReady = ledcAttach(SERVO_GPIO, 50, 12);
  }
  setupLcdDisplay();
}

void tickInputs() {
  if (millis() - lastInputAt < INPUT_INTERVAL_MS) return;
  lastInputAt = millis();
  if (wrongLedActive && millis() - wrongLedAt >= WRONG_LED_MS) {
    digitalWrite(WRONG_LED_GPIO, LOW);
    wrongLedActive = false;
  }
  if (POT_GPIO >= 0 && POT_MAX > POT_MIN) {
    int sum = 0;
    for (int i = 0; i < ADC_SAMPLES; ++i) sum += analogRead(POT_GPIO);
    latestAdc = sum / ADC_SAMPLES;
    if (game.state == B_ACTIVE || (game.state == PAUSED && game.previousState == B_ACTIVE)) {
      const int sample = constrain(latestAdc, POT_MIN, POT_MAX);
      const int percent = (sample - POT_MIN) * 100 / (POT_MAX - POT_MIN);
      int level = ((percent + 5) / 10) * 10;
      if (game.knob >= 0 && abs(percent - game.knob) < 7) level = game.knob;
      setKnob(level);
    }
  }
  updateLcdDisplay();
}

#endif
