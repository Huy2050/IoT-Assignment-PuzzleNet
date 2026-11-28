#include "lcd_display.h"

static LiquidCrystal_I2C lcd(LCD_ADDR, LCD_COLS, LCD_ROWS);

static void printPaddedRow(uint8_t row, const char *text) {
    char buf[LCD_COLS + 1];
    snprintf(buf, sizeof(buf), "%-16.16s", text ? text : "");
    lcd.setCursor(0, row);
    lcd.print(buf);
}

void initLcd(void) {
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
    lcd.begin();
    lcd.backlight();
    lcd.clear();
    lcdShowLines("ESP32-S3 Ready", "Press a button");
}

void lcdClear(void) {
    lcd.clear();
}

void lcdShowLines(const char *line0, const char *line1) {
    printPaddedRow(0, line0);
    printPaddedRow(1, line1);
}
