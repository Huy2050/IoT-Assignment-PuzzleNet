#pragma once

#include <Arduino.h>

void setupSerial();
void pollSerial();
void retryEvents();
void sendReply(const String &commandId, bool accepted, const char *reason = "");
void sendEvent(const char *type, int value = -1, const char *source = "B",
               const char *session = nullptr);
