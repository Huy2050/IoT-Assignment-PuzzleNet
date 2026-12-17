#pragma once

#include <Arduino.h>

// Khoi tao SoftAP (kenh co dinh khop ESP-NOW) va HTTP Webserver T07 tren YoloUNO.
// LUU Y: Module nay TUYET DOI khong in log text ra Serial (giu sach JSON Lines cho Gateway).
void setupWebServer();

// Xu ly HTTP request khong chan trong loop().
void tickWebServer();

// Tra ve dia chi IP cua SoftAP Webserver (mac dinh "192.168.4.1").
String getWebServerIp();
