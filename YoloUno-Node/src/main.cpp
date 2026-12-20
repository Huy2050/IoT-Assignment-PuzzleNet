#include <esp_system.h>
#include "box_b_inputs.h"
#include "box_b_live.h"
#include "box_b_webserver.h"
#include "game_state.h"
#include "serial_protocol.h"
#if WEBSERVER_ENABLED
#include <WiFi.h>
#endif

void setup() {
  setupOutputs();
  setupSerial();
  bootId = esp_random();
  randomSeed(esp_random());
#if PUZZLENET_LIVE
  setupLive();
#endif
  setupWebServer();
#if WEBSERVER_ENABLED
  if (!wifiMac.length()) wifiMac = WiFi.macAddress();
#endif
  resetGame();
}

void loop() {
  pollSerial();
#if PUZZLENET_LIVE
  tickLive();
#endif
  tickWebServer();
  updateGame();
  retryEvents();
  delay(5);
}
