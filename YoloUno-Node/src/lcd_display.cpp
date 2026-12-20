#include "lcd_display.h"
#include "box_b_config.h"

#if PUZZLENET_LIVE
#include <LiquidCrystal_I2C.h>
#include <Wire.h>
#include "game_state.h"

namespace {
constexpr int columns = 16;
constexpr int rows = 2;
LiquidCrystal_I2C lcd(LCD_ADDRESS, columns, rows);
bool ready = false;
char previous[rows][columns + 1]{};

void writeRow(uint8_t row, const char *text) {
  char padded[columns + 1];
  snprintf(padded, sizeof(padded), "%-*.*s", columns, columns, text);
  if (strcmp(previous[row], padded) == 0) return;
  lcd.setCursor(0, row);
  lcd.print(padded);
  memcpy(previous[row], padded, sizeof(padded));
}
}  // namespace

void setupLcdDisplay() {
  if (LCD_SDA_GPIO < 0 || LCD_SCL_GPIO < 0) return;
  if (!Wire.begin(LCD_SDA_GPIO, LCD_SCL_GPIO)) return;
  Wire.beginTransmission(LCD_ADDRESS);
  if (Wire.endTransmission() != 0) return;
  lcd.begin();
  lcd.backlight();
  ready = true;
}

void updateLcdDisplay() {
  if (!ready) return;
  char line[columns + 1];
  snprintf(line, sizeof(line), "%s %u/%u", stateName(game.state),
           unsigned(game.round), unsigned(GAME_ROUNDS));
  writeRow(0, line);
  if (game.knob >= 0) {
    snprintf(line, sizeof(line), "NUT: %d", game.knob);
    writeRow(1, line);
  } else {
    writeRow(1, nodeAOnline ? "HOP A SAN SANG" : "CHO HOP A");
  }
}
#endif
