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

    // Quét nhanh I2C để kiểm tra module LCD có phản hồi ở 0x27 hay địa chỉ khác không
    Wire.beginTransmission(LCD_ADDR);
    uint8_t err = Wire.endTransmission();
    if (err == 0) {
        Serial.printf("[LCD] Found I2C LCD at 0x%02X (SDA=%d, SCL=%d)\n",
                      LCD_ADDR, I2C_SDA_PIN, I2C_SCL_PIN);
    } else {
        Serial.printf("[LCD] WARNING: No I2C device at 0x%02X (err=%u). Scanning...\n",
                      LCD_ADDR, (unsigned)err);
        bool foundAny = false;
        for (uint8_t addr = 1; addr < 127; addr++) {
            Wire.beginTransmission(addr);
            if (Wire.endTransmission() == 0) {
                Serial.printf("[LCD] I2C device found at 0x%02X\n", addr);
                foundAny = true;
            }
        }
        if (!foundAny) {
            Serial.println("[LCD] No I2C devices found on bus.");
        }
    }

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
