#ifndef INCLUDE_LCD_DISPLAY_H
#define INCLUDE_LCD_DISPLAY_H

#include <stdio.h>
#include <Wire.h>
#include "global.h"
#include "LiquidCrystal_I2C.h"

void initLcd(void);
void lcdClear(void);
void lcdShowLines(const char *line0, const char *line1);

#endif // INCLUDE_LCD_DISPLAY_H
