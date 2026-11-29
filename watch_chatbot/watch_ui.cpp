#include "watch_app.h"
#include "watch_fonts.h"

// Visual system: see docs/watch_ui_mockup.html. One meaning per color:
// water = listening, straw = attention/alarm, field = ok, oxide = errors only.
uint16_t uiColorInk() { return RGB565_BLACK; }                 // AMOLED black
uint16_t uiColorSoil() { return gfx->color565(42, 38, 32); }   // panels, pills
uint16_t uiColorDust() { return gfx->color565(156, 148, 131); }
uint16_t uiColorChalk() { return gfx->color565(237, 237, 230); }
uint16_t uiColorStraw() { return gfx->color565(242, 181, 68); }
uint16_t uiColorField() { return gfx->color565(140, 198, 63); }
uint16_t uiColorWater() { return gfx->color565(63, 167, 214); }
uint16_t uiColorOxide() { return gfx->color565(226, 85, 59); }

uint16_t uiColorBackground() {
  return uiColorInk();
}

uint16_t uiColorHeader() {
  return uiColorInk();
}

uint16_t uiColorPanel() {
  return uiColorSoil();
}

uint16_t uiColorUserBubble() {
  return uiColorSoil();
}

uint16_t uiColorReplyBubble() {
  return gfx->color565(31, 58, 20);
}

uint16_t uiColorBubbleShadow() {
  return uiColorInk();
}

uint16_t uiColorAccentBlue() {
  return uiColorWater();
}

uint16_t uiColorAccentPink() {
  return uiColorStraw();
}

uint16_t uiColorMutedText() {
  return uiColorDust();
}

// ---------------------------------------------------------------- font text
// Barlow GFX fonts hold Latin-1 glyphs; incoming text is UTF-8.
static uint16_t uiScreenBg = RGB565_BLACK;   // background of the screen being drawn
static const int UI_MARGIN = 44;
static const int CHAT_LABEL_HEIGHT = 26;   // "Tú" / "Asistente" row inside a bubble
void uiStatusPill(const String& fallback);
void uiNextStepPill();             // keeps text clear of the rounded corners

String uiToLatin1(const String& text) {
  String out = "";
  out.reserve(text.length());
  for (size_t i = 0; i < text.length(); i++) {
    const uint8_t c = (uint8_t)text[i];
    if (c < 0x80) {
      out += (char)c;
    } else if ((c == 0xC2 || c == 0xC3) && (i + 1) < text.length()) {
      out += (char)(((c & 0x03) << 6) | ((uint8_t)text[++i] & 0x3F));
    } else if (c == 0xE2 && (i + 2) < text.length() && (uint8_t)text[i + 1] == 0x80) {
      const uint8_t k = (uint8_t)text[i + 2];
      out += (k == 0x98 || k == 0x99) ? '\'' : (k == 0x9C || k == 0x9D) ? '"' : (k == 0xA6) ? '.' : '-';
      i += 2;
    } else if (c >= 0xC0) {
      out += '?';
      i += (c >= 0xF0) ? 3 : (c >= 0xE0) ? 2 : 1;  // skip the rest of the sequence
    }
  }
  return out;
}

int uiTextWidth(const GFXfont *font, const String& latin1) {
  int width = 0;
  for (size_t i = 0; i < latin1.length(); i++) {
    const uint8_t c = (uint8_t)latin1[i];
    if (c >= font->first && c <= font->last) {
      width += font->glyph[c - font->first].xAdvance;
    }
  }
  return width;
}

// The CO5300 panel drops writes whose window has an odd width/height (1-px pixels
// and hairlines vanish or band). So text is rasterized into RAM and pushed as one
// even-aligned block, and every shape is built from 2-px rows.
static uint16_t uiLineBuf[410 * 48];  // one strip of a text line, ~39 KB

void uiRect(int x, int y, int w, int h, uint16_t color) {
  const int x0 = max(0, x & ~1);
  const int y0 = max(0, y & ~1);
  const int x1 = min((int)gfx->width(), (x + w + 1) & ~1);
  const int y1 = min((int)gfx->height(), (y + h + 1) & ~1);
  if (x1 > x0 && y1 > y0) {
    gfx->fillRect(x0, y0, x1 - x0, y1 - y0, color);
  }
}

// Rounded rect from 2-row bands; rows outside [clipTop, clipBottom) are skipped.
void uiRoundRectClipped(int x, int y, int w, int h, int r, uint16_t color, int clipTop, int clipBottom) {
  r = min(r, min(w, h) / 2);
  for (int row = 0; row < h; row += 2) {
    const int rowY = y + row;
    if (rowY + 2 <= clipTop || rowY >= clipBottom) {
      continue;
    }
    int dy = 0;
    if (row < r) {
      dy = r - row - 1;
    } else if (row >= h - r) {
      dy = row - (h - r) + 1;
    }
    const int inset = dy > 0 ? r - (int)sqrtf((float)(r * r - dy * dy)) : 0;
    uiRect(x + inset, max(rowY, clipTop), w - inset * 2, min(2, clipBottom - max(rowY, clipTop)), color);
  }
}

void uiRoundRect(int x, int y, int w, int h, int r, uint16_t color) {
  uiRoundRectClipped(x, y, w, h, r, color, 0, gfx->height());
}

// Draws UTF-8 text with its baseline at y on a known background color.
void uiText(const GFXfont *font, const String& utf8, int x, int baselineY, uint16_t color, uint16_t bg) {
  const String s = uiToLatin1(utf8);
  int top = 0;
  int bottom = 0;
  int right = 0;
  int pen = 0;
  for (size_t i = 0; i < s.length(); i++) {
    const uint8_t c = (uint8_t)s[i];
    if (c < font->first || c > font->last) {
      continue;
    }
    const GFXglyph& g = font->glyph[c - font->first];
    top = min(top, (int)g.yOffset);
    bottom = max(bottom, (int)g.yOffset + g.height);
    right = max(right, pen + g.xOffset + g.width);
    pen += g.xAdvance;
  }
  right = max(right, pen);
  if (right <= 0 || bottom <= top) {
    return;
  }

  const int x0 = max(0, x & ~1);
  const int lineW = min((int)gfx->width() - x0, ((x + right - x0) + 1) & ~1);
  const int y0 = max(0, (baselineY + top) & ~1);
  const int y1 = min((int)gfx->height(), (baselineY + bottom + 1) & ~1);
  if (lineW <= 0 || y1 <= y0) {
    return;
  }
  const int stripRows = ((int)(sizeof(uiLineBuf) / sizeof(uiLineBuf[0])) / lineW) & ~1;

  for (int stripY = y0; stripY < y1; stripY += stripRows) {
    const int rows = min(stripRows, y1 - stripY);
    for (int i = 0; i < lineW * rows; i++) {
      uiLineBuf[i] = bg;
    }
    int penX = x;
    for (size_t i = 0; i < s.length(); i++) {
      const uint8_t c = (uint8_t)s[i];
      if (c < font->first || c > font->last) {
        continue;
      }
      const GFXglyph& g = font->glyph[c - font->first];
      const uint8_t *bits = font->bitmap + g.bitmapOffset;
      int bit = 0;
      for (int gy = 0; gy < g.height; gy++) {
        const int py = baselineY + g.yOffset + gy - stripY;
        for (int gx = 0; gx < g.width; gx++, bit++) {
          if (py < 0 || py >= rows || !(bits[bit >> 3] & (0x80 >> (bit & 7)))) {
            continue;
          }
          const int px = penX + g.xOffset + gx - x0;
          if (px >= 0 && px < lineW) {
            uiLineBuf[py * lineW + px] = color;
          }
        }
      }
      penX += g.xAdvance;
    }
    gfx->draw16bitRGBBitmap(x0, stripY, uiLineBuf, lineW, rows);
  }
}

void uiTextCentered(const GFXfont *font, const String& utf8, int baselineY, uint16_t color, uint16_t bg) {
  const int width = uiTextWidth(font, uiToLatin1(utf8));
  uiText(font, utf8, max(0, (gfx->width() - width) / 2), baselineY, color, bg);
}

// Word wrap by pixel width. Returns the number of lines written.
String uiFitText(const GFXfont *font, const String& utf8, int maxWidth);

int uiWrap(const GFXfont *font, const String& utf8, int maxWidth, String lines[], int maxLines) {
  int count = 0;
  String current = "";
  String word = "";
  const String text = utf8 + "\n";
  size_t i = 0;
  for (; i < text.length() && count < maxLines; i++) {
    const char c = text[i];
    if (c != ' ' && c != '\n') {
      word += c;
      continue;
    }
    // A word wider than the line (links, long codes) is split at character
    // boundaries, never inside a UTF-8 sequence.
    while (word.length() && uiTextWidth(font, uiToLatin1(word)) > maxWidth && count < maxLines) {
      if (current.length()) {
        lines[count++] = current;
        current = "";
        continue;
      }
      size_t cut = 0;
      for (size_t j = 1; j <= word.length(); j++) {
        if (j < word.length() && ((uint8_t)word[j] & 0xC0) == 0x80) {
          continue;
        }
        if (uiTextWidth(font, uiToLatin1(word.substring(0, j))) > maxWidth) {
          break;
        }
        cut = j;
      }
      if (cut == 0) {  // not even one character fits: take one whole character anyway
        cut = 1;
        while (cut < word.length() && ((uint8_t)word[cut] & 0xC0) == 0x80) {
          cut++;
        }
      }
      lines[count++] = word.substring(0, cut);
      word.remove(0, cut);
    }
    if (count >= maxLines) {
      break;
    }
    const String candidate = current.length() ? current + " " + word : word;
    if (current.length() && uiTextWidth(font, uiToLatin1(candidate)) > maxWidth) {
      lines[count++] = current;
      current = word;
    } else {
      current = candidate;
    }
    word = "";
    if (c == '\n' && count < maxLines && current.length()) {
      lines[count++] = current;
      current = "";
    }
  }
  if (count > 0 && count >= maxLines && i < text.length()) {  // cut off: say so
    lines[count - 1] = uiFitText(font, lines[count - 1] + "...", maxWidth);
  }
  return count;
}

// Single line that never leaves its box: cuts at a character boundary and adds "...".
String uiFitText(const GFXfont *font, const String& utf8, int maxWidth) {
  if (uiTextWidth(font, uiToLatin1(utf8)) <= maxWidth) {
    return utf8;
  }
  String out = utf8;
  while (out.length() && uiTextWidth(font, uiToLatin1(out + "...")) > maxWidth) {
    size_t cut = out.length() - 1;
    while (cut > 0 && ((uint8_t)out[cut] & 0xC0) == 0x80) {
      cut--;
    }
    out.remove(cut);
  }
  return out + "...";
}

// Bottom pill: the one place for hints and status messages.
void uiPill(const String& text, uint16_t bg, uint16_t fg) {
  const int h = 54;
  const int y = gfx->height() - h - 38;
  const int x = 40;
  const int w = gfx->width() - 80;
  uiRoundRect(x, y, w, h, 18, bg);
  uiTextCentered(&WatchFontSmall, uiFitText(&WatchFontSmall, text, w - 36), y + 36, fg, bg);
}

// Firmware status strings say what broke; the band says what to do about it.
String uiFriendlyStatus(const String& s) {
  if (s.startsWith("Audio corto")) return "Muy corto: habla más tiempo";
  if (s.startsWith("WiFi no conectada")) return "Sin WiFi: espera y repite";
  if (s.startsWith("Error SD")) return "Fallo de tarjeta: reinicia";
  if (s.startsWith("Sin respuesta")) return "Sin respuesta: BOOT y repite";
  if (s.indexOf("BOOT reintenta") >= 0) return "No se envió: BOOT y repite";
  if (s.startsWith("Grabacion cancelada")) return "Grabación cancelada";
  if (s.startsWith("PWR cierra")) return "PWR cierra el aviso";
  return s;
}

void uiStatusPill(const String& fallback) {
  const String text = uiFriendlyStatus(statusText);
  if (text.length() == 0) {
    uiPill(fallback, uiColorSoil(), uiColorChalk());
  } else if (statusColor == RGB565_RED) {
    uiPill(text, uiColorOxide(), uiColorInk());
  } else if (statusColor == RGB565_YELLOW) {
    uiPill(text, uiColorStraw(), uiColorInk());
  } else if (statusColor == RGB565_GREEN) {
    uiPill(text, uiColorSoil(), uiColorField());
  } else if (statusColor == RGB565_CYAN) {
    uiPill(text, uiColorSoil(), uiColorWater());
  } else {
    uiPill(text, uiColorSoil(), uiColorChalk());
  }
}

// Idle band: tell the user what the assistant is waiting for.
void uiNextStepPill() {
  if (chatHistoryCount > 0 && !chatHistory[chatHistoryCount - 1].fromUser) {
    String last = chatHistory[chatHistoryCount - 1].text;
    last.trim();
    if (last.indexOf("sí o no") >= 0 || last.indexOf("¿Lo creo?") >= 0 || last.indexOf("¿Confirmo?") >= 0) {
      uiPill("Responde: sí o no", uiColorStraw(), uiColorInk());
      return;
    }
    if (last.endsWith("?")) {
      uiPill("BOOT y responde", uiColorSoil(), uiColorStraw());
      return;
    }
  }
  uiPill("BOOT para hablar", uiColorSoil(), uiColorChalk());
}

// Silo gauge: rounded roof, body outline and a fill level (0-100).
// Mini silo (battery): roof band, outline and a fill level (0-100), all 2-px aligned.
void uiSilo(int x, int y, int w, int h, int level, uint16_t fill, uint16_t outline) {
  uiRoundRect(x - 2, y - 6, w + 4, 6, 3, outline);
  uiRect(x, y, w, h, outline);
  uiRect(x + 2, y, w - 4, h - 2, uiScreenBg);
  const int inner = h - 6;
  const int filled = ((inner * constrain(level, 0, 100)) / 100) & ~1;
  if (filled > 0) {
    uiRect(x + 4, y + 2 + inner - filled, w - 8, filled, fill);
  }
}

void uiTopBar() {
  // Left: time, then the connection state. Right: battery.
  int x = UI_MARGIN;
  const time_t now = time(nullptr);
  if (now >= 1700000000) {
    struct tm t;
    localtime_r(&now, &t);
    char hhmm[6];
    snprintf(hhmm, sizeof(hhmm), "%02d:%02d", t.tm_hour, t.tm_min);
    uiText(&WatchFontText, hhmm, x, 54, uiColorChalk(), uiScreenBg);
    x += uiTextWidth(&WatchFontText, hhmm) + 16;
  }
  if (WiFi.status() == WL_CONNECTED) {
    uiRoundRect(x, 38, 12, 12, 6, uiColorField());
    uiText(&WatchFontSmall, "Conectado", x + 18, 53, uiColorDust(), uiScreenBg);
  } else {
    uiText(&WatchFontSmall, "Sin WiFi", x, 53, uiColorOxide(), uiScreenBg);
  }
  drawBatteryIndicator();
}

void drawChatBackdrop() {
  // Keep the conversation background flat.  The display renders many thin
  // horizontal primitives with visible banding, especially around bubbles.
  gfx->fillRect(
    0,
    CHAT_AREA_TOP,
    gfx->width(),
    gfx->height() - CHAT_AREA_TOP - CHAT_AREA_BOTTOM_MARGIN,
    uiColorBackground()
  );
}

int currentSpeakerVolume() {
  return speakerVolumePercent;
}

String singleLineStatus(const String& text) {
  String value = sanitizeDisplayText(text, false);
  value.replace("\r", " ");
  value.replace("\n", " / ");
  value.trim();
  return trimmedServerMessage(value, 40);
}

void configureSpainTime() {
  if (timeSyncConfigured) {
    return;
  }

  configTzTime(SPAIN_TZ, "pool.ntp.org", "time.google.com", "time.windows.com");
  timeSyncConfigured = true;
  lastRenderedClockMinute = -1;
  USBSerial.println("Hora NTP configurada (Espana)");
}

String currentSpainTimeText() {
  const time_t now = time(nullptr);
  if (now < 1700000000) {
    return "--:--";
  }

  struct tm timeInfo;
  localtime_r(&now, &timeInfo);

  char buffer[6];
  snprintf(buffer, sizeof(buffer), "%02d:%02d", timeInfo.tm_hour, timeInfo.tm_min);
  return String(buffer);
}

enum UiGlyphDecoration {
  UI_GLYPH_NONE,
  UI_GLYPH_ACUTE,
  UI_GLYPH_GRAVE,
  UI_GLYPH_CIRCUMFLEX,
  UI_GLYPH_DIAERESIS,
  UI_GLYPH_TILDE,
  UI_GLYPH_CEDILLA,
};

// The built-in Arduino_GFX font is reliable on this display, but only contains
// ASCII. Keep using it and compose the few Spanish/Catalan marks it lacks.
static int uiNativeTextSize = 1;
static uint16_t uiNativeTextColor = RGB565_WHITE;

bool resolveLatin1Letter(uint8_t value, char& base, UiGlyphDecoration& decoration) {
  decoration = UI_GLYPH_NONE;

  switch (value) {
    case 0x80: base = 'A'; decoration = UI_GLYPH_GRAVE; return true;      // A grave
    case 0x81: base = 'A'; decoration = UI_GLYPH_ACUTE; return true;     // A acute
    case 0x82: base = 'A'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x83: base = 'A'; decoration = UI_GLYPH_TILDE; return true;
    case 0x84: base = 'A'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x87: base = 'C'; decoration = UI_GLYPH_CEDILLA; return true;
    case 0x88: base = 'E'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x89: base = 'E'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x8A: base = 'E'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x8B: base = 'E'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x8C: base = 'I'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x8D: base = 'I'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x8E: base = 'I'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x8F: base = 'I'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x91: base = 'N'; decoration = UI_GLYPH_TILDE; return true;
    case 0x92: base = 'O'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x93: base = 'O'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x94: base = 'O'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x95: base = 'O'; decoration = UI_GLYPH_TILDE; return true;
    case 0x96: base = 'O'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x99: base = 'U'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x9A: base = 'U'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x9B: base = 'U'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x9C: base = 'U'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xA0: base = 'a'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xA1: base = 'a'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xA2: base = 'a'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xA3: base = 'a'; decoration = UI_GLYPH_TILDE; return true;
    case 0xA4: base = 'a'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xA7: base = 'c'; decoration = UI_GLYPH_CEDILLA; return true;
    case 0xA8: base = 'e'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xA9: base = 'e'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xAA: base = 'e'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xAB: base = 'e'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xAC: base = 'i'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xAD: base = 'i'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xAE: base = 'i'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xAF: base = 'i'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xB1: base = 'n'; decoration = UI_GLYPH_TILDE; return true;
    case 0xB2: base = 'o'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xB3: base = 'o'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xB4: base = 'o'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xB5: base = 'o'; decoration = UI_GLYPH_TILDE; return true;
    case 0xB6: base = 'o'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xB9: base = 'u'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xBA: base = 'u'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xBB: base = 'u'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xBC: base = 'u'; decoration = UI_GLYPH_DIAERESIS; return true;
    default: return false;
  }
}

String sanitizeDisplayText(const String& input, bool keepLineBreaks) {
  String output = "";
  output.reserve(input.length());

  for (size_t i = 0; i < input.length(); i++) {
    const uint8_t c = (uint8_t)input[i];

    if (c == '\r') {
      continue;
    }

    if (c == '\n') {
      output += keepLineBreaks ? '\n' : ' ';
      continue;
    }

    if (c == '\t') {
      output += ' ';
      continue;
    }

    if (c < 0x80) {
      if (isprint(c) || c == ' ') {
        output += (char)c;
      }
      continue;
    }

    if (c == 0xC3 && (i + 1) < input.length()) {
      char base = '\0';
      UiGlyphDecoration decoration = UI_GLYPH_NONE;
      if (resolveLatin1Letter((uint8_t)input[i + 1], base, decoration)) {
        output += (char)c;
        output += input[i + 1];
        i++;
        continue;
      }
    }

    if (c == 0xC2 && (i + 1) < input.length()) {
      const uint8_t next = (uint8_t)input[i + 1];
      if (next == 0xBF || next == 0xA1 || next == 0xB7) {
        output += (char)c;
        output += input[i + 1];
        i++;
        continue;
      }
      if (next == 0xAC || next == 0xA0) {
        output += ' ';
        i++;
        continue;
      }
    }

    if (c == 0xE2 && (i + 2) < input.length()) {
      const uint8_t next1 = (uint8_t)input[i + 1];
      const uint8_t next2 = (uint8_t)input[i + 2];
      if (next1 == 0x82 && next2 == 0xAC) {
        output += "EUR";
        i += 2;
        continue;
      }
      if (next1 == 0x80) {
        switch (next2) {
          case 0x93:
          case 0x94:
          case 0xA2:
            output += '-';
            i += 2;
            continue;
          case 0x98:
          case 0x99:
            output += '\'';
            i += 2;
            continue;
          case 0x9C:
          case 0x9D:
            output += '"';
            i += 2;
            continue;
          case 0xA6:
            output += "...";
            i += 2;
            continue;
          default:
            break;
        }
      }
    }

    output += '?';
    while ((i + 1) < input.length() && ((uint8_t)input[i + 1] & 0xC0) == 0x80) {
      i++;  // one '?' per unsupported character, not per byte
    }
  }

  output.replace("  ", " ");
  return output;
}

String asciiTextForNativeFont(const String& input) {
  String output = "";
  output.reserve(input.length());

  for (size_t i = 0; i < input.length(); i++) {
    const uint8_t c = (uint8_t)input[i];
    if (c < 0x80) {
      output += (char)c;
      continue;
    }

    if (c == 0xC3 && (i + 1) < input.length()) {
      char base = '\0';
      UiGlyphDecoration decoration = UI_GLYPH_NONE;
      if (resolveLatin1Letter((uint8_t)input[i + 1], base, decoration)) {
        output += base;
      } else {
        output += '?';
      }
      i++;
      continue;
    }

    if (c == 0xC2 && (i + 1) < input.length()) {
      const uint8_t next = (uint8_t)input[++i];
      output += (next == 0xB7) ? '.' : ((next == 0xBF) ? '?' : ((next == 0xA1) ? '!' : '?'));
      continue;
    }

    if (c == 0xE2 && (i + 2) < input.length()) {
      const uint8_t next1 = (uint8_t)input[++i];
      const uint8_t next2 = (uint8_t)input[++i];
      if (next1 == 0x80 && next2 == 0xA6) {
        output += "...";
      } else if (next1 == 0x80 && (next2 == 0x93 || next2 == 0x94 || next2 == 0xA2)) {
        output += '-';
      } else if (next1 == 0x80 && (next2 == 0x98 || next2 == 0x99)) {
        output += '\'';
      } else {
        output += '?';
      }
      continue;
    }

    output += '?';
  }

  return output;
}

void drawUiTextPixel(int x, int y) {
  gfx->fillRect(x, y, uiNativeTextSize, uiNativeTextSize, uiNativeTextColor);
}

void drawUiGlyphDecoration(int x, int y, UiGlyphDecoration decoration) {
  const int scale = uiNativeTextSize;

  switch (decoration) {
    case UI_GLYPH_ACUTE:
      drawUiTextPixel(x + (4 * scale), y);
      drawUiTextPixel(x + (3 * scale), y + scale);
      break;
    case UI_GLYPH_GRAVE:
      drawUiTextPixel(x + (2 * scale), y);
      drawUiTextPixel(x + (3 * scale), y + scale);
      break;
    case UI_GLYPH_CIRCUMFLEX:
      drawUiTextPixel(x + (2 * scale), y);
      drawUiTextPixel(x + scale, y + scale);
      drawUiTextPixel(x + (3 * scale), y + scale);
      break;
    case UI_GLYPH_DIAERESIS:
      drawUiTextPixel(x + scale, y);
      drawUiTextPixel(x + (4 * scale), y);
      break;
    case UI_GLYPH_TILDE:
      drawUiTextPixel(x + scale, y + scale);
      drawUiTextPixel(x + (2 * scale), y);
      drawUiTextPixel(x + (3 * scale), y);
      drawUiTextPixel(x + (4 * scale), y + scale);
      break;
    case UI_GLYPH_CEDILLA:
      drawUiTextPixel(x + (2 * scale), y + (7 * scale));
      drawUiTextPixel(x + (3 * scale), y + (8 * scale));
      break;
    case UI_GLYPH_NONE:
      break;
  }
}

void writeUiBitmapGlyph(const uint8_t rows[7]) {
  const int x = gfx->getCursorX();
  const int y = gfx->getCursorY();
  const int scale = uiNativeTextSize;

  // A space advances by the exact width of the native fixed-width font.
  gfx->write((uint8_t)' ');
  for (int row = 0; row < 7; row++) {
    for (int column = 0; column < 5; column++) {
      if ((rows[row] & (1 << (4 - column))) != 0) {
        drawUiTextPixel(x + (column * scale), y + (row * scale));
      }
    }
  }
}

void printUiText(const String& text) {
  const String safeText = sanitizeDisplayText(text, true);

  for (size_t i = 0; i < safeText.length(); i++) {
    const uint8_t value = (uint8_t)safeText[i];
    if (value < 0x80) {
      gfx->write(value);
      continue;
    }

    if (value == 0xC3 && (i + 1) < safeText.length()) {
      char base = '\0';
      UiGlyphDecoration decoration = UI_GLYPH_NONE;
      if (resolveLatin1Letter((uint8_t)safeText[i + 1], base, decoration)) {
        const int x = gfx->getCursorX();
        const int y = gfx->getCursorY();
        gfx->write((uint8_t)base);
        drawUiGlyphDecoration(x, y, decoration);
        i++;
        continue;
      }
    }

    if (value == 0xC2 && (i + 1) < safeText.length()) {
      const uint8_t next = (uint8_t)safeText[i + 1];
      if (next == 0xBF) {
        // 180-degree rotation of the native 5x7 '?' glyph, used for Spanish '\xC2\xBF'.
        const uint8_t invertedQuestion[7] = {0x04, 0x00, 0x04, 0x0C, 0x10, 0x11, 0x0E};
        writeUiBitmapGlyph(invertedQuestion);
        i++;
        continue;
      }
      if (next == 0xA1) {
        const uint8_t invertedExclamation[7] = {0x04, 0x00, 0x04, 0x04, 0x04, 0x04, 0x04};
        writeUiBitmapGlyph(invertedExclamation);
        i++;
        continue;
      }
      if (next == 0xB7) {
        const uint8_t middleDot[7] = {0x00, 0x00, 0x00, 0x04, 0x00, 0x00, 0x00};
        writeUiBitmapGlyph(middleDot);
        i++;
        continue;
      }
    }

    gfx->write((uint8_t)'?');
  }
}

String formatReminderScheduleText(const String& rawValue) {
  String value = rawValue;
  value.trim();
  if (value.length() == 0) {
    return "";
  }

  if (value.length() >= 16 && value.charAt(4) == '-' && value.charAt(7) == '-') {
    const String year = value.substring(0, 4);
    const String month = value.substring(5, 7);
    const String day = value.substring(8, 10);

    int timeStart = value.indexOf('T');
    if (timeStart < 0) {
      timeStart = value.indexOf(' ');
    }

    if (timeStart >= 0 && (timeStart + 6) <= value.length()) {
      const String hour = value.substring(timeStart + 1, timeStart + 3);
      const String minute = value.substring(timeStart + 4, timeStart + 6);
      return day + "-" + month + "-" + year + " " + hour + ":" + minute;
    }

    return day + "-" + month + "-" + year;
  }

  return sanitizeDisplayText(value, false);
}

int utf8VisibleLength(const String& value) {
  int length = 0;
  for (size_t i = 0; i < value.length(); i++) {
    const uint8_t c = (uint8_t)value[i];
    if ((c & 0xC0) != 0x80) {
      length++;
    }
  }
  return length;
}

int utf8SafePrefixLength(const String& value, int maxChars) {
  if (maxChars <= 0) {
    return 0;
  }

  int visibleChars = 0;
  int index = 0;
  while (index < (int)value.length() && visibleChars < maxChars) {
    const uint8_t c = (uint8_t)value[index];
    int step = 1;
    if ((c & 0xE0) == 0xC0) {
      step = 2;
    } else if ((c & 0xF0) == 0xE0) {
      step = 3;
    } else if ((c & 0xF8) == 0xF0) {
      step = 4;
    }

    if ((index + step) > (int)value.length()) {
      break;
    }

    index += step;
    visibleChars++;
  }

  return index;
}

void drawBatteryIndicator() {
  if (gfx == nullptr) {
    return;
  }

  // Top-right: percentage + a mini silo filled to the charge level.
  const uint16_t bg = (uiMode == UI_MODE_CHAT) ? uiScreenBg : uiColorInk();
  const uint16_t fg = (bg == uiColorInk()) ? uiColorChalk() : uiColorInk();
  const int siloW = 18;
  const int siloH = 24;
  const int siloX = gfx->width() - UI_MARGIN - siloW;
  const int siloY = 30;
  uiRect(siloX - 84, 18, 84 + siloW + 6, 42, bg);

  String label = batteryPercent >= 0 ? String(batteryPercent) + "%" : String("--%");
  if (batteryCharging) {
    label += "+";
  }
  const uint16_t level = (batteryPercent >= 0 && batteryPercent <= 20) ? uiColorOxide() : uiColorField();
  const uint16_t savedBg = uiScreenBg;
  uiScreenBg = bg;
  uiText(&WatchFontSmall, label, siloX - 10 - uiTextWidth(&WatchFontSmall, label), 50, fg, bg);
  uiSilo(siloX, siloY, siloW, siloH, max(batteryPercent, 0), level, fg);
  uiScreenBg = savedBg;
}

void drawCenteredLine(const String& text, int centerY, uint16_t color, int textSize) {
  gfx->setFont((const GFXfont *)nullptr);
  gfx->setTextSize(textSize);
  gfx->setTextColor(color);
  gfx->setTextWrap(false);
  uiNativeTextSize = textSize;
  uiNativeTextColor = color;

  int16_t x1, y1;
  uint16_t w, h;
  const String measurementText = asciiTextForNativeFont(text);
  gfx->getTextBounds(measurementText, 0, 0, &x1, &y1, &w, &h);

  int x = (gfx->width() - w) / 2;
  if (x < 28) {
    x = 28;
  }

  gfx->setCursor(x, centerY);
  printUiText(text);
}



void useDefaultTextStyle() {
  gfx->setFont((const GFXfont *)nullptr);
  gfx->setTextSize(1);
  gfx->setTextWrap(false);
  gfx->setTextColor(RGB565_WHITE);
  uiNativeTextSize = 1;
  uiNativeTextColor = RGB565_WHITE;
}

void useUiTextStyle(uint16_t color, int32_t bgColor) {
  gfx->setFont((const GFXfont *)nullptr);
  gfx->setTextSize(2);
  gfx->setTextWrap(false);
  if (bgColor >= 0) {
    gfx->setTextColor(color, (uint16_t)bgColor);
  } else {
    gfx->setTextColor(color);
  }
  uiNativeTextSize = 2;
  uiNativeTextColor = color;
}

void useChatTextStyle(uint16_t color, int32_t bgColor) {
  useUiTextStyle(color, bgColor);
  gfx->setTextSize(CHAT_TEXT_SIZE);
  uiNativeTextSize = CHAT_TEXT_SIZE;
}

int splitTextIntoLines(const String& msg, String lines[], int maxLines, int maxCharsPerLine) {
  int lineCount = 0;
  String current = "";
  String word = "";

  for (size_t i = 0; i < msg.length();) {
    const uint8_t c = (uint8_t)msg[i];

    if (c == ' ' || c == '\n') {
      while (utf8VisibleLength(word) > maxCharsPerLine && lineCount < maxLines) {
        if (current.length() > 0) {
          lines[lineCount++] = current;
          current = "";
          if (lineCount >= maxLines) {
            return lineCount;
          }
        }
        const int prefixLength = utf8SafePrefixLength(word, maxCharsPerLine);
        lines[lineCount++] = word.substring(0, prefixLength);
        word.remove(0, prefixLength);
      }

      if (current.length() == 0) {
        current = word;
      } else if ((utf8VisibleLength(current) + 1 + utf8VisibleLength(word)) <= maxCharsPerLine) {
        current += " " + word;
      } else {
        if (lineCount < maxLines) {
          lines[lineCount++] = current;
        }
        current = word;
      }
      word = "";

      if (c == '\n') {
        if (current.length() > 0 && lineCount < maxLines) {
          lines[lineCount++] = current;
          current = "";
        }
      }
      i++;
    } else {
      int characterLength = 1;
      if ((c & 0xE0) == 0xC0) {
        characterLength = 2;
      } else if ((c & 0xF0) == 0xE0) {
        characterLength = 3;
      } else if ((c & 0xF8) == 0xF0) {
        characterLength = 4;
      }

      if ((i + characterLength) > msg.length()) {
        characterLength = 1;
      }
      word += msg.substring(i, i + characterLength);
      i += characterLength;
    }
  }

  if (word.length() > 0) {
    while (word.length() > maxCharsPerLine && lineCount < maxLines) {
      if (current.length() > 0) {
        lines[lineCount++] = current;
        current = "";
        if (lineCount >= maxLines) {
          return lineCount;
        }
      }
      lines[lineCount++] = word.substring(0, maxCharsPerLine);
      word.remove(0, maxCharsPerLine);
    }

    if (current.length() == 0) {
      current = word;
    } else if ((int)(current.length() + 1 + word.length()) <= maxCharsPerLine) {
      current += " " + word;
    } else {
      if (lineCount < maxLines) {
        lines[lineCount++] = current;
      }
      current = word;
    }
  }

  if (current.length() > 0 && lineCount < maxLines) {
    lines[lineCount++] = current;
  }

  return lineCount;
}

void showMessage(const String& msg, uint16_t color, int textSize) {
  (void)textSize;  // single type scale now (Barlow title)
  uiScreenBg = uiColorInk();
  gfx->fillScreen(uiScreenBg);
  const uint16_t fg = (color == RGB565_RED) ? uiColorOxide()
                    : (color == RGB565_GREEN) ? uiColorField()
                    : (color == RGB565_YELLOW) ? uiColorStraw()
                    : uiColorChalk();

  String lines[4];
  const int count = uiWrap(&WatchFontTitle, sanitizeDisplayText(msg, true), gfx->width() - UI_MARGIN * 2, lines, 4);
  const int lineHeight = 52;
  const int firstBaseline = (gfx->height() - count * lineHeight) / 2 + 38;
  for (int i = 0; i < count; i++) {
    uiTextCentered(&WatchFontTitle, lines[i], firstBaseline + i * lineHeight, fg, uiScreenBg);
  }
  drawBatteryIndicator();
}

void addChatMessage(const String& text, bool fromUser) {
  String message = sanitizeDisplayText(text, true);
  message.trim();
  if (message.length() == 0) {
    return;
  }

  if (chatHistoryCount >= CHAT_HISTORY_MAX) {
    for (int i = 1; i < CHAT_HISTORY_MAX; i++) {
      chatHistory[i - 1] = chatHistory[i];
    }
    chatHistoryCount = CHAT_HISTORY_MAX - 1;
  }

  chatHistory[chatHistoryCount].text = message;
  chatHistory[chatHistoryCount].fromUser = fromUser;
  chatHistory[chatHistoryCount].wrappedLines = -1;
  chatHistoryCount++;
  chatScrollOffset = 0;
  saveChatHistory();
}

String encodeChatText(const String& value) {
  String encoded = "";
  encoded.reserve(value.length() + 8);

  for (size_t i = 0; i < value.length(); i++) {
    const char c = value[i];
    if (c == '\\') {
      encoded += "\\\\";
    } else if (c == '\n') {
      encoded += "\\n";
    } else if (c == '\r') {
      encoded += "\\r";
    } else if (c == '\t') {
      encoded += "\\t";
    } else {
      encoded += c;
    }
  }

  return encoded;
}

String decodeChatText(const String& value) {
  String decoded = "";
  decoded.reserve(value.length());

  for (size_t i = 0; i < value.length(); i++) {
    const char c = value[i];
    if (c == '\\' && (i + 1) < value.length()) {
      const char next = value[i + 1];
      if (next == 'n') {
        decoded += '\n';
        i++;
        continue;
      }
      if (next == 'r') {
        decoded += '\r';
        i++;
        continue;
      }
      if (next == 't') {
        decoded += '\t';
        i++;
        continue;
      }
      if (next == '\\') {
        decoded += '\\';
        i++;
        continue;
      }
    }
    decoded += c;
  }

  return decoded;
}

void saveChatHistory() {
  String serialized = "";

  for (int i = 0; i < chatHistoryCount; i++) {
    serialized += (chatHistory[i].fromUser ? 'U' : 'A');
    serialized += '\t';
    serialized += encodeChatText(chatHistory[i].text);
    serialized += '\n';
  }

  // NVS strings max out near 4000 bytes: drop oldest lines so the write succeeds.
  while (serialized.length() >= 3900) {
    const int firstEnd = serialized.indexOf('\n');
    if (firstEnd < 0) {
      serialized = "";
      break;
    }
    serialized.remove(0, firstEnd + 1);
  }

  preferences.begin(CHAT_PREF_NAMESPACE, false);
  preferences.putString(CHAT_PREF_KEY, serialized);
  preferences.end();
}

void loadChatHistory() {
  chatHistoryCount = 0;
  chatScrollOffset = 0;

  preferences.begin(CHAT_PREF_NAMESPACE, true);
  String serialized = preferences.getString(CHAT_PREF_KEY, "");
  preferences.end();

  if (serialized.length() == 0) {
    return;
  }

  int start = 0;
  while (start < serialized.length() && chatHistoryCount < CHAT_HISTORY_MAX) {
    int end = serialized.indexOf('\n', start);
    if (end < 0) {
      end = serialized.length();
    }

    String line = serialized.substring(start, end);
    if (line.length() >= 3 && line[1] == '\t') {
      chatHistory[chatHistoryCount].fromUser = (line[0] == 'U');
      chatHistory[chatHistoryCount].text = decodeChatText(line.substring(2));
      chatHistory[chatHistoryCount].wrappedLines = -1;
      chatHistoryCount++;
    }

    start = end + 1;
  }
}

void clearChatHistory() {
  chatHistoryCount = 0;
  chatScrollOffset = 0;

  preferences.begin(CHAT_PREF_NAMESPACE, false);
  preferences.remove(CHAT_PREF_KEY);
  preferences.end();

  USBSerial.println("Historial de chat eliminado");
  setStatusMessage("Historial eliminado", RGB565_GREEN);
}

// Assistant replies are full-width cards (the main content, symmetric on the
// watch face); the user's own words are a narrower bubble on the right.
int chatBubbleOuterWidth(bool fromUser) {
  const int fullWidth = gfx->width() - (CHAT_BUBBLE_SIDE_MARGIN * 2);
  return fromUser ? (fullWidth * 80) / 100 : fullWidth;
}

int chatContentMaxWidth(bool fromUser) {
  return chatBubbleOuterWidth(fromUser) - (CHAT_BUBBLE_TEXT_PADDING_X * 2);
}

// A small "Tú" / "Asistente" label opens each run of messages from the same side.
bool chatBubbleHasLabel(int messageIndex) {
  return messageIndex == 0 || chatHistory[messageIndex - 1].fromUser != chatHistory[messageIndex].fromUser;
}

int chatBubbleHeightForMessage(int messageIndex) {
  if (messageIndex < 0 || messageIndex >= chatHistoryCount) {
    return 0;
  }

  int lineCount = chatHistory[messageIndex].wrappedLines;
  if (lineCount < 0) {
    String lines[CHAT_SPLIT_MAX_LINES];
    lineCount = uiWrap(&WatchFontText, chatHistory[messageIndex].text, chatContentMaxWidth(chatHistory[messageIndex].fromUser), lines, CHAT_SPLIT_MAX_LINES);
    chatHistory[messageIndex].wrappedLines = lineCount;
  }
  if (lineCount <= 0) {
    return 0;
  }

  return (lineCount * CHAT_LINE_HEIGHT) + CHAT_BUBBLE_PADDING_Y + (chatBubbleHasLabel(messageIndex) ? CHAT_LABEL_HEIGHT : 0);
}

int chatBubbleWidthForLines(const String lines[], int lineCount) {
  int longest = 0;
  for (int index = 0; index < lineCount; index++) {
    longest = max(longest, uiTextWidth(&WatchFontText, uiToLatin1(lines[index])));
  }
  return max(110, longest + (CHAT_BUBBLE_TEXT_PADDING_X * 2));
}

void fillChatBubbleClipped(
  int bubbleX,
  int bubbleY,
  int bubbleWidth,
  int bubbleBottom,
  int visibleTop,
  int visibleBottom,
  int cornerRadius,
  uint16_t color
) {
  uiRoundRectClipped(bubbleX, bubbleY, bubbleWidth, bubbleBottom - bubbleY, cornerRadius, color, visibleTop, visibleBottom);
}

int totalChatContentHeight() {
  int totalHeight = 0;
  for (int index = 0; index < chatHistoryCount; index++) {
    const int bubbleHeight = chatBubbleHeightForMessage(index);
    if (bubbleHeight <= 0) {
      continue;
    }

    if (totalHeight > 0) {
      totalHeight += 12;
    }
    totalHeight += bubbleHeight;
  }
  return totalHeight;
}

void clampChatScrollOffset() {
  const int visibleHeight = (gfx->height() - CHAT_AREA_BOTTOM_MARGIN) - CHAT_AREA_TOP;
  const int maxOffset = max(0, totalChatContentHeight() - visibleHeight);
  if (chatScrollOffset < 0) {
    chatScrollOffset = 0;
  } else if (chatScrollOffset > maxOffset) {
    chatScrollOffset = maxOffset;
  }
}

void scrollChatHistoryPage() {
  scrollChatBy(CHAT_SCROLL_STEP_PX);
}

void scrollChatBy(int delta) {
  if (chatHistoryCount <= 0) {
    return;
  }

  // No status text here: it used to stick in the bottom band. The scrollbar
  // and the "lo último" hint show where you are.
  const int previousOffset = chatScrollOffset;
  chatScrollOffset += delta;
  clampChatScrollOffset();
  if (chatScrollOffset != previousOffset) {
    renderChatScreen();
  }
}

void drawStatusBar() {
  uiStatusPill("BOOT para hablar");
}

void drawReminderOverlay() {
  if (!reminderOverlay.visible || gfx == nullptr) {
    return;
  }

  // Full-screen alarm in straw: big time, the text, and how to close it.
  uiScreenBg = uiColorStraw();
  gfx->fillScreen(uiScreenBg);

  // Pre-order alarm: the order summary is what BOOT confirms, so it gets the room the clock had.
  if (isPreorderReminder()) {
    uiText(&WatchFontSmall, preorderArmedMs ? "¿Crear el pedido?" : "Pedido de pienso", UI_MARGIN + 6, 96,
           uiColorInk(), uiScreenBg);
    String lines[6];
    const int count = uiWrap(&WatchFontText, reminderOverlay.text, gfx->width() - UI_MARGIN * 2, lines, 6);
    for (int i = 0; i < count; i++) {
      uiText(&WatchFontText, lines[i], UI_MARGIN + 4, 156 + i * 40, uiColorInk(), uiScreenBg);
    }
    if (preorderSending) {
      uiPill("Creando pedido...", uiColorInk(), uiColorStraw());
    } else if (preorderArmedMs) {
      uiPill("Pulsa BOOT otra vez", uiColorOxide(), uiColorChalk());
    } else {
      uiPill("BOOT sí · PWR no", uiColorInk(), uiColorStraw());
    }
    drawBatteryIndicator();
    return;
  }

  uiText(&WatchFontSmall, "Aviso", UI_MARGIN + 6, 96, uiColorInk(), uiScreenBg);

  // scheduledAt arrives as ISO ("2026-11-28T17:00:00") or "2026-11-28 17:00".
  const String& at = reminderOverlay.scheduledAt;
  const int sep = max(at.indexOf('T'), at.indexOf(' '));
  const String hhmm = (sep > 0) ? at.substring(sep + 1, sep + 6) : String("");
  int textBaseline = 160;
  if (hhmm.length() == 5 && hhmm[2] == ':') {
    uiText(&WatchFontClock, hhmm, UI_MARGIN - 4, 236, uiColorInk(), uiScreenBg);
    textBaseline = 300;
  }

  String lines[3];
  const int count = uiWrap(&WatchFontTitle, reminderOverlay.text, gfx->width() - UI_MARGIN * 2, lines, 3);
  for (int i = 0; i < count; i++) {
    uiText(&WatchFontTitle, lines[i], UI_MARGIN + 4, textBaseline + i * 48, uiColorInk(), uiScreenBg);
  }
  uiPill("PWR para cerrar", uiColorInk(), uiColorStraw());
  drawBatteryIndicator();
}

void updateIdleClockDisplay() {
  if (screenLocked || uiMode != UI_MODE_CHAT || reminderOverlay.visible) {
    return;
  }

  // Only the top bar changes with time or Wi-Fi: repaint it, not the whole chat.
  static int lastRenderedWifiOk = -1;
  const int wifiOk = WiFi.status() == WL_CONNECTED ? 1 : 0;
  int minute = -1;
  const time_t now = time(nullptr);
  if (now >= 1700000000) {
    struct tm timeInfo;
    localtime_r(&now, &timeInfo);
    minute = timeInfo.tm_min;
  }
  if (wifiOk == lastRenderedWifiOk && minute == lastRenderedClockMinute) {
    return;
  }
  lastRenderedWifiOk = wifiOk;
  lastRenderedClockMinute = minute;
  uiScreenBg = uiColorInk();
  gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, uiScreenBg);
  uiTopBar();
}

void drawChatMessages() {
  const int viewportTop = CHAT_AREA_TOP;
  const int viewportBottom = gfx->height() - CHAT_AREA_BOTTOM_MARGIN;
  const int textAscent = 33;   // WatchFontText (36px, accented caps) baseline inside a row
  const int textDescent = 8;
  const int padTop = CHAT_BUBBLE_PADDING_Y / 2;
  int cursorBottom = viewportBottom + chatScrollOffset;

  for (int index = chatHistoryCount - 1; index >= 0; index--) {
    const bool fromUser = chatHistory[index].fromUser;
    String lines[CHAT_SPLIT_MAX_LINES];
    const int lineCount = uiWrap(&WatchFontText, chatHistory[index].text, chatContentMaxWidth(fromUser), lines, CHAT_SPLIT_MAX_LINES);
    if (lineCount <= 0) {
      continue;
    }

    const bool labeled = chatBubbleHasLabel(index);
    const int labelHeight = labeled ? CHAT_LABEL_HEIGHT : 0;
    const int bubbleWidth = fromUser ? chatBubbleWidthForLines(lines, lineCount) : chatBubbleOuterWidth(false);
    const int bubbleX = fromUser
      ? gfx->width() - CHAT_BUBBLE_SIDE_MARGIN - bubbleWidth
      : CHAT_BUBBLE_SIDE_MARGIN;
    const int bubbleHeight = (lineCount * CHAT_LINE_HEIGHT) + CHAT_BUBBLE_PADDING_Y + labelHeight;
    const int bubbleY = cursorBottom - bubbleHeight;
    const int bubbleBottom = cursorBottom;

    if (bubbleBottom < viewportTop) {
      break;
    }
    if (bubbleY > viewportBottom) {
      cursorBottom = bubbleY - 14;
      continue;
    }

    const int visibleTop = max(bubbleY, viewportTop);
    const int visibleBottom = min(bubbleBottom, viewportBottom);
    const uint16_t bubbleColor = fromUser ? uiColorUserBubble() : uiColorReplyBubble();
    fillChatBubbleClipped(bubbleX, bubbleY, bubbleWidth, bubbleBottom, visibleTop, visibleBottom, 12, bubbleColor);

    const int textX = bubbleX + CHAT_BUBBLE_TEXT_PADDING_X;
    if (labeled) {
      const int labelBaseline = bubbleY + padTop + 20;
      if (labelBaseline - 20 >= viewportTop && labelBaseline + 6 <= viewportBottom) {
        uiText(&WatchFontSmall, fromUser ? "Tú" : "Asistente", textX, labelBaseline,
               fromUser ? uiColorDust() : uiColorField(), bubbleColor);
      }
    }
    for (int lineIndex = 0; lineIndex < lineCount; lineIndex++) {
      const int baseline = bubbleY + padTop + labelHeight + textAscent + (lineIndex * CHAT_LINE_HEIGHT);
      if (baseline - textAscent >= viewportTop && baseline + textDescent <= viewportBottom) {
        uiText(&WatchFontText, lines[lineIndex], textX, baseline, uiColorChalk(), bubbleColor);
      }
    }

    cursorBottom = bubbleY - 14;
  }
}









void drawChatScrollbar() {
  const int top = CHAT_AREA_TOP + 6;
  const int track = gfx->height() - CHAT_AREA_BOTTOM_MARGIN - 6 - top;
  const int total = totalChatContentHeight();
  if (total <= track) {
    return;
  }
  const int thumb = max(28, (track * track) / total);
  const int maxOffset = total - track;
  const int y = top + ((track - thumb) * (maxOffset - chatScrollOffset)) / maxOffset;
  uiRoundRect(gfx->width() - 26, y, 6, thumb, 3, uiColorDust());
}

void renderChatScreen() {
  if (screenLocked || uiMode != UI_MODE_CHAT) {
    return;
  }
  if (reminderOverlay.visible) {
    drawReminderOverlay();
    return;
  }

  // One home screen: the conversation. State lives in the bottom band only.
  uiScreenBg = uiColorInk();
  gfx->fillScreen(uiScreenBg);
  if (chatHistoryCount == 0) {
    uiTextCentered(&WatchFontTitle, "Pulsa BOOT", 150, uiColorChalk(), uiScreenBg);
    uiTextCentered(&WatchFontText, "y habla", 194, uiColorChalk(), uiScreenBg);
    uiTextCentered(&WatchFontSmall, "Prueba a decir:", 252, uiColorDust(), uiScreenBg);
    uiTextCentered(&WatchFontSmall, "\"Pide pienso para la granja 1\"", 290, uiColorStraw(), uiScreenBg);
    uiTextCentered(&WatchFontSmall, "\"Avísame en 10 minutos\"", 324, uiColorStraw(), uiScreenBg);
    uiTextCentered(&WatchFontSmall, "BOOT + PWR borra el chat", 384, uiColorDust(), uiScreenBg);
  } else {
    drawChatMessages();
    gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, uiScreenBg);
    gfx->fillRect(0, gfx->height() - CHAT_AREA_BOTTOM_MARGIN, gfx->width(), CHAT_AREA_BOTTOM_MARGIN, uiScreenBg);
    drawChatScrollbar();
  }
  uiTopBar();

  const bool playingReply = statusText.startsWith("Reproduciendo");
  if (appState == STATE_RECORDING) {
    uiPill("Te escucho. BOOT envía", uiColorWater(), uiColorInk());
  } else if (appState == STATE_UPLOADING && playingReply) {
    uiPill("Respondiendo. PWR calla", uiColorSoil(), uiColorField());
  } else if (appState == STATE_UPLOADING) {
    uiPill(statusText.startsWith("Enviando") ? "Enviando..." : "Pensando...", uiColorSoil(), uiColorStraw());
  } else if (statusText.length() == 0 && chatScrollOffset > 0) {
    uiPill("Desliza arriba: lo último", uiColorSoil(), uiColorDust());
  } else if (statusText.length() == 0) {
    uiNextStepPill();
  } else {
    uiStatusPill("BOOT para hablar");
  }
}

static uint32_t statusSetMs = 0;

void setStatusMessage(const String& text, uint16_t color) {
  statusText = sanitizeDisplayText(text, false);
  statusColor = color;
  statusSetMs = millis();
  if (uiMode == UI_MODE_CHAT) {
    renderChatScreen();
  }
}

// Called from loop(): one-shot statuses give way to the idle hint after 4 s.
void expireStatusMessage() {
  if (statusText.length() == 0 || appState != STATE_IDLE || uiMode != UI_MODE_CHAT ||
      (millis() - statusSetMs) < 4000 || statusText.startsWith("Actualizando") ||
      statusText.startsWith("Reiniciando")) {
    return;
  }
  showIdlePrompt();
}

void showIdlePrompt() {
  statusText = "";
  statusColor = RGB565_CYAN;
  lastRenderedClockMinute = -1;
  renderChatScreen();
  return;
}

String maskedPassword(const String& value) {
  String masked = "";
  masked.reserve(value.length());
  for (size_t i = 0; i < value.length(); i++) {
    masked += '*';
  }
  return masked;
}

void loadWiFiCredentials() {
  // Keyed on the compiled-in defaults (not the sketch MD5) so an OTA with the
  // same defaults keeps the network chosen on the watch.
  const String firmwareSignature = String(DEFAULT_WIFI_SSID) + "\n" + DEFAULT_WIFI_PASS;

  preferences.begin(WIFI_PREF_NAMESPACE, false);
  const String savedFirmwareSignature = preferences.getString(WIFI_PREF_FIRMWARE_KEY, "");
  if (firmwareSignature != savedFirmwareSignature) {
    // A sketch with new compiled-in Wi-Fi values must use them.
    preferences.putString(WIFI_PREF_SSID_KEY, DEFAULT_WIFI_SSID);
    preferences.putString(WIFI_PREF_PASS_KEY, DEFAULT_WIFI_PASS);
    preferences.putString(WIFI_PREF_FIRMWARE_KEY, firmwareSignature);
    USBSerial.println("Firmware nuevo: WiFi actualizada desde el sketch");
  }

  configuredWifiSsid = preferences.getString(WIFI_PREF_SSID_KEY, "");
  configuredWifiPass = preferences.getString(WIFI_PREF_PASS_KEY, "");
  preferences.end();

  configuredWifiSsid.trim();

  if (configuredWifiSsid.length() == 0) {
    configuredWifiSsid = DEFAULT_WIFI_SSID;
    configuredWifiPass = DEFAULT_WIFI_PASS;
  }
}

void saveWiFiCredentials(const String& ssid, const String& password) {
  configuredWifiSsid = ssid;
  configuredWifiPass = password;
  preferences.begin(WIFI_PREF_NAMESPACE, false);
  preferences.putString(WIFI_PREF_SSID_KEY, configuredWifiSsid);
  preferences.putString(WIFI_PREF_PASS_KEY, configuredWifiPass);
  preferences.end();
}

void scanWiFiNetworks() {
  wifiNetworkCount = 0;
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  delay(60);

  wifiStatusMessage = "Escaneando WiFi...";
  const int found = WiFi.scanNetworks(false, true);
  USBSerial.print("WiFi scan found: ");
  USBSerial.println(found);

  for (int i = 0; i < found && wifiNetworkCount < WIFI_SCAN_MAX_RESULTS; i++) {
    const String ssid = WiFi.SSID(i);
    if (ssid.length() == 0) {
      continue;
    }

    bool duplicate = false;
    for (int j = 0; j < wifiNetworkCount; j++) {
      if (wifiNetworkSsids[j] == ssid) {
        duplicate = true;
        break;
      }
    }
    if (duplicate) {
      continue;
    }

    wifiNetworkSsids[wifiNetworkCount] = ssid;
    wifiNetworkRssi[wifiNetworkCount] = WiFi.RSSI(i);
    wifiNetworkCount++;
  }
  WiFi.scanDelete();

  wifiSelectedNetworkIndex = -1;
  for (int i = 0; i < wifiNetworkCount; i++) {
    if (wifiNetworkSsids[i] == configuredWifiSsid) {
      wifiSelectedNetworkIndex = i;
      break;
    }
  }
  wifiStatusMessage = (wifiNetworkCount > 0) ? "Toca una red" : "Sin redes";
}

void renderWiFiSelectionScreen() {
  gfx->fillScreen(uiColorBackground());
  gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, uiColorHeader());
  drawBatteryIndicator();
  useDefaultTextStyle();
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565_CYAN);
  gfx->setCursor(12, 34);
  gfx->print("WiFi / ");
  gfx->print(DEVICE_ID);

  gfx->setTextSize(3);
  gfx->setTextColor(RGB565_WHITE);
  gfx->setCursor(14, 64);
  gfx->print("Selecciona WiFi");

  for (int i = 0; i < wifiNetworkCount; i++) {
    const int y = WIFI_LIST_TOP + (i * WIFI_LIST_ROW_HEIGHT);
    const bool selected = (i == wifiSelectedNetworkIndex);
    const uint16_t fill = selected ? uiColorReplyBubble() : uiColorPanel();
    gfx->fillRoundRect(12, y, gfx->width() - 24, WIFI_LIST_ROW_HEIGHT - 4, 8, fill);
    gfx->drawRoundRect(12, y, gfx->width() - 24, WIFI_LIST_ROW_HEIGHT - 4, 8, RGB565_WHITE);
    useDefaultTextStyle();
    gfx->setTextSize(2);
    gfx->setTextColor(RGB565_WHITE, fill);
    gfx->setCursor(22, y + 22);
    gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiNetworkSsids[i], 20)));
    gfx->setCursor(gfx->width() - 82, y + 22);
    gfx->print(String(wifiNetworkRssi[i]));
    gfx->print(" dBm");
  }

  const int barY = gfx->height() - WIFI_ACTION_BAR_HEIGHT;
  gfx->fillRect(0, barY, gfx->width(), WIFI_ACTION_BAR_HEIGHT, uiColorHeader());
  gfx->drawFastHLine(0, barY, gfx->width(), uiColorPanel());

  const int buttonWidth = (gfx->width() - 30) / 2;
  gfx->fillRoundRect(10, barY + 8, buttonWidth, 36, 8, uiColorPanel());
  gfx->drawRoundRect(10, barY + 8, buttonWidth, 36, 8, RGB565_CYAN);
  gfx->fillRoundRect(20 + buttonWidth, barY + 8, buttonWidth, 36, 8, uiColorPanel());
  gfx->drawRoundRect(20 + buttonWidth, barY + 8, buttonWidth, 36, 8, RGB565_GREEN);

  useDefaultTextStyle();
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565_CYAN);
  gfx->setCursor(26, barY + 31);
  gfx->print("Reescanear");
  gfx->setTextColor(RGB565_GREEN);
  gfx->setCursor(30 + buttonWidth, barY + 31);
  if (configuredWifiSsid.length() > 0) {
    gfx->print("Usar guardada");
  } else {
    gfx->print("Sin guardada");
  }

  gfx->setTextColor(RGB565_YELLOW);
  gfx->setCursor(14, barY - 10);
  gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiStatusMessage, 28)));
}

String wifiKeyboardRowText(int rowIndex) {
  if (wifiKeyboardSymbols) {
    switch (rowIndex) {
      case 0: return "1234567890";
      case 1: return "!@#$%^&*()";
      case 2: return "-_=+[]{}\\";
      default: return "/?.,:;<>|";
    }
  }

  switch (rowIndex) {
    case 0: return "1234567890";
    case 1: return wifiKeyboardUppercase ? "QWERTYUIOP" : "qwertyuiop";
    case 2: return wifiKeyboardUppercase ? "ASDFGHJKL" : "asdfghjkl";
    default: return wifiKeyboardUppercase ? "ZXCVBNM.-_" : "zxcvbnm.-_";
  }
}

void renderWiFiPasswordScreen() {
  gfx->fillScreen(uiColorBackground());
  gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, uiColorHeader());
  drawBatteryIndicator();
  useDefaultTextStyle();
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565_CYAN);
  gfx->setCursor(12, 34);
  gfx->print("WiFi / ");
  gfx->print(DEVICE_ID);

  gfx->setTextSize(3);
  gfx->setTextColor(RGB565_WHITE);
  gfx->setCursor(14, 64);
  gfx->print("Clave WiFi");

  gfx->setTextSize(2);
  gfx->setCursor(14, 96);
  gfx->print("SSID: ");
  if (wifiSelectedNetworkIndex >= 0 && wifiSelectedNetworkIndex < wifiNetworkCount) {
    gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiNetworkSsids[wifiSelectedNetworkIndex], 24)));
  } else {
    gfx->print(asciiTextForNativeFont(trimmedServerMessage(configuredWifiSsid, 24)));
  }

  gfx->fillRoundRect(12, 112, gfx->width() - 24, 44, 8, uiColorPanel());
  gfx->drawRoundRect(12, 112, gfx->width() - 24, 44, 8, RGB565_WHITE);
  gfx->setCursor(20, 140);
  gfx->print(maskedPassword(wifiPasswordInput));

  gfx->setTextColor(RGB565_YELLOW);
  gfx->setCursor(14, 170);
  gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiStatusMessage, 28)));

  const int keyboardWidth = gfx->width() - 24;
  for (int row = 0; row < 4; row++) {
    const String rowText = wifiKeyboardRowText(row);
    const int count = rowText.length();
    const int keyWidth = (keyboardWidth - ((count - 1) * WIFI_KEY_GAP)) / count;
    const int y = WIFI_KEYBOARD_TOP + (row * (WIFI_KEY_HEIGHT + WIFI_KEY_GAP));
    for (int col = 0; col < count; col++) {
      const int x = 12 + (col * (keyWidth + WIFI_KEY_GAP));
      gfx->fillRoundRect(x, y, keyWidth, WIFI_KEY_HEIGHT, 6, uiColorPanel());
      gfx->drawRoundRect(x, y, keyWidth, WIFI_KEY_HEIGHT, 6, RGB565_WHITE);
      useDefaultTextStyle();
      gfx->setTextSize(2);
      gfx->setTextColor(RGB565_WHITE, uiColorPanel());
      gfx->setCursor(x + (keyWidth / 2) - 6, y + 28);
      gfx->print(rowText[col]);
    }
  }

  const int actionY = WIFI_KEYBOARD_TOP + (4 * (WIFI_KEY_HEIGHT + WIFI_KEY_GAP)) + 4;
  const int actionCount = 6;
  const char *labels[actionCount] = {"Redes", "Shift", wifiKeyboardSymbols ? "ABC" : "Sym", "Esp", "<-", "OK"};
  const uint16_t colors[actionCount] = {RGB565_CYAN, RGB565_YELLOW, RGB565_WHITE, RGB565_WHITE, RGB565_RED, RGB565_GREEN};
  const int actionWidth = (gfx->width() - 24 - ((actionCount - 1) * WIFI_KEY_GAP)) / actionCount;
  for (int i = 0; i < actionCount; i++) {
    const int x = 12 + (i * (actionWidth + WIFI_KEY_GAP));
    gfx->fillRoundRect(x, actionY, actionWidth, 42, 6, uiColorPanel());
    gfx->drawRoundRect(x, actionY, actionWidth, 42, 6, colors[i]);
    useDefaultTextStyle();
    gfx->setTextSize(2);
    gfx->setTextColor(colors[i], uiColorPanel());
    gfx->setCursor(x + 8, actionY + 26);
    gfx->print(labels[i]);
  }
}

void renderCurrentUi() {
  if (uiMode == UI_MODE_WIFI_LIST) {
    renderWiFiSelectionScreen();
  } else if (uiMode == UI_MODE_WIFI_PASSWORD) {
    renderWiFiPasswordScreen();
  } else {
    renderChatScreen();
  }
}

void startWiFiSelection() {
  // Called from the upload task on connect failure: never touch the UI there.
  if (uiMode == UI_MODE_CHAT && configuredWifiSsid.length() > 0 && appState != STATE_IDLE) {
    wifiStatusMessage = "Sin WiFi";
    return;
  }
  uiMode = UI_MODE_WIFI_LIST;
  wifiSelectedNetworkIndex = -1;
  wifiPasswordInput = configuredWifiPass;
  wifiKeyboardUppercase = false;
  wifiKeyboardSymbols = false;
  wifiStatusMessage = "Configuracion WiFi";
  wifiUiTouchDown = false;
  scanWiFiNetworks();
  renderCurrentUi();
}

bool connectSelectedWifi() {
  String ssid = configuredWifiSsid;
  if (wifiSelectedNetworkIndex >= 0 && wifiSelectedNetworkIndex < wifiNetworkCount) {
    ssid = wifiNetworkSsids[wifiSelectedNetworkIndex];
  }

  ssid.trim();
  if (ssid.length() == 0) {
    wifiStatusMessage = "Selecciona una red";
    renderCurrentUi();
    return false;
  }

  saveWiFiCredentials(ssid, wifiPasswordInput);
  wifiBackgroundStarted = false;
  wifiStatusMessage = "Conectando...";
  renderCurrentUi();

  const bool connected = connectWiFi(false);
  if (connected) {
    wifiStatusMessage = "WiFi OK";
    uiMode = UI_MODE_CHAT;
    showIdlePrompt();
    return true;
  }

  wifiStatusMessage = "Clave o WiFi incorrecta";
  uiMode = UI_MODE_WIFI_PASSWORD;
  renderCurrentUi();
  return false;
}

void maybeAutoConnectConfiguredWifi() {
  if (uiMode != UI_MODE_CHAT || appState != STATE_IDLE) {
    return;
  }
  if (WiFi.status() == WL_CONNECTED || wifiConnectAttemptInProgress) {
    return;
  }
  if (configuredWifiSsid.length() == 0) {
    startWiFiSelection();
    return;
  }
  if ((millis() - lastWifiConnectAttemptMs) < WIFI_CONNECT_RETRY_MS) {
    return;
  }

  lastWifiConnectAttemptMs = millis();
  wifiConnectAttemptInProgress = true;
  startWiFiBackground();
  wifiConnectAttemptInProgress = false;
}

bool handleWifiUiTouch() {
  const uint32_t now = millis();
  if ((now - lastTouchPollMs) < TOUCH_POLL_MS) {
    return true;
  }
  lastTouchPollMs = now;

  TouchPoint touchPoint;
  if (!readTouchPoint(touchPoint)) {
    return true;
  }

  if (!touchPoint.touched) {
    if (wifiUiTouchDown) {
      const int dx = (int)wifiUiLastX - (int)wifiUiTouchStartX;
      const int dy = (int)wifiUiLastY - (int)wifiUiTouchStartY;
      const bool isTap = abs(dx) <= TOUCH_HOLD_MOVE_TOLERANCE_PX && abs(dy) <= TOUCH_HOLD_MOVE_TOLERANCE_PX;
      wifiUiTouchDown = false;
      if (!isTap) {
        return true;
      }

      const int x = wifiUiLastX;
      const int y = wifiUiLastY;
      markUserInteraction();

      if (uiMode == UI_MODE_WIFI_LIST) {
        const int barY = gfx->height() - WIFI_ACTION_BAR_HEIGHT;
        const int buttonWidth = (gfx->width() - 30) / 2;

        if (y >= WIFI_LIST_TOP && y < barY - 4) {
          const int index = (y - WIFI_LIST_TOP) / WIFI_LIST_ROW_HEIGHT;
          if (index >= 0 && index < wifiNetworkCount) {
            wifiSelectedNetworkIndex = index;
            wifiPasswordInput = (wifiNetworkSsids[index] == configuredWifiSsid) ? configuredWifiPass : "";
            wifiStatusMessage = "Introduce la clave";
            uiMode = UI_MODE_WIFI_PASSWORD;
            renderCurrentUi();
            return true;
          }
        }

        if (y >= barY + 8 && y <= barY + 44) {
          if (x >= 10 && x <= (10 + buttonWidth)) {
            scanWiFiNetworks();
            renderCurrentUi();
            return true;
          }
          if (x >= (20 + buttonWidth) && x <= (20 + (buttonWidth * 2))) {
            if (configuredWifiSsid.length() > 0) {
              wifiSelectedNetworkIndex = -1;
              wifiPasswordInput = configuredWifiPass;
              uiMode = UI_MODE_WIFI_PASSWORD;
              wifiStatusMessage = "Usando red guardada";
              renderCurrentUi();
            }
            return true;
          }
        }
      } else if (uiMode == UI_MODE_WIFI_PASSWORD) {
        const int actionY = WIFI_KEYBOARD_TOP + (4 * (WIFI_KEY_HEIGHT + WIFI_KEY_GAP)) + 4;
        if (y >= actionY && y <= actionY + 42) {
          const int actionCount = 6;
          const int actionWidth = (gfx->width() - 24 - ((actionCount - 1) * WIFI_KEY_GAP)) / actionCount;
          const int index = (x - 12) / (actionWidth + WIFI_KEY_GAP);
          if (index >= 0 && index < actionCount) {
            switch (index) {
              case 0:
                uiMode = UI_MODE_WIFI_LIST;
                wifiStatusMessage = "Selecciona una red";
                renderCurrentUi();
                return true;
              case 1:
                wifiKeyboardUppercase = !wifiKeyboardUppercase;
                renderCurrentUi();
                return true;
              case 2:
                wifiKeyboardSymbols = !wifiKeyboardSymbols;
                renderCurrentUi();
                return true;
              case 3:
                if (wifiPasswordInput.length() < 63) {  // WPA2 max
                  wifiPasswordInput += " ";
                }
                renderCurrentUi();
                return true;
              case 4:
                if (wifiPasswordInput.length() > 0) {
                  wifiPasswordInput.remove(wifiPasswordInput.length() - 1);
                }
                renderCurrentUi();
                return true;
              case 5:
                connectSelectedWifi();
                return true;
            }
          }
        }

        if (y >= WIFI_KEYBOARD_TOP && y < actionY - 4) {
          const int row = (y - WIFI_KEYBOARD_TOP) / (WIFI_KEY_HEIGHT + WIFI_KEY_GAP);
          if (row >= 0 && row < 4) {
            const String rowText = wifiKeyboardRowText(row);
            const int count = rowText.length();
            const int keyWidth = ((gfx->width() - 24) - ((count - 1) * WIFI_KEY_GAP)) / count;
            for (int col = 0; col < count; col++) {
              const int keyX = 12 + (col * (keyWidth + WIFI_KEY_GAP));
              if (x >= keyX && x <= (keyX + keyWidth)) {
                if (wifiPasswordInput.length() < 63) {  // WPA2 max
                  wifiPasswordInput += rowText[col];
                }
                renderCurrentUi();
                return true;
              }
            }
          }
        }
      }
    }
    return true;
  }

  if (!wifiUiTouchDown) {
    wifiUiTouchDown = true;
    wifiUiTouchStartX = touchPoint.x;
    wifiUiTouchStartY = touchPoint.y;
  }
  wifiUiLastX = touchPoint.x;
  wifiUiLastY = touchPoint.y;
  return true;
}


