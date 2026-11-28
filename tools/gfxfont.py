"""TTF -> Adafruit/Arduino_GFX GFXfont (1-bit) for the watch firmware.

Usage (needs Pillow; any python3 that has it):
  python3 tools/gfxfont.py FONT.ttf PX NAME FIRST LAST >> watch_chatbot/watch_fonts.h

FIRST/LAST accept hex (0x20). Glyphs 0x7F-0x9F (control range) are emitted empty,
so a 0x20-0xFF font covers Spanish Latin-1 (á é í ó ú ñ ü ¿ ¡). The firmware must
print Latin-1 bytes, not UTF-8.
"""
import sys

from PIL import Image, ImageDraw, ImageFont


def convert(path, px, first, last):
    font = ImageFont.truetype(path, px)
    ascent, descent = font.getmetrics()
    bitmap, glyphs = bytearray(), []
    for code in range(first, last + 1):
        offset = len(bitmap)
        if 0x7F <= code <= 0x9F:
            glyphs.append((offset, 0, 0, 0, 0, 0))
            continue
        ch = chr(code)
        left, top, right, bottom = font.getbbox(ch, anchor="ls")  # relative to baseline origin
        width, height = max(0, right - left), max(0, bottom - top)
        if width and height:
            img = Image.new("L", (width, height), 0)
            ImageDraw.Draw(img).text((-left, -top), ch, font=font, fill=255, anchor="ls")
            acc = n = 0
            for y in range(height):  # GFX packs a glyph's rows contiguously, MSB first
                for x in range(width):
                    acc = (acc << 1) | (img.getpixel((x, y)) >= 128)
                    n += 1
                    if n == 8:
                        bitmap.append(acc)
                        acc = n = 0
            if n:
                bitmap.append(acc << (8 - n))
        glyphs.append((offset, width, height, round(font.getlength(ch)), left, top))

    assert len(bitmap) < 65536, "bitmapOffset is uint16_t"
    for offset, w, h, adv, xo, yo in glyphs:
        assert w < 256 and h < 256 and adv < 256 and -128 <= xo < 128 and -128 <= yo < 128
    return bitmap, glyphs, ascent + descent


def emit(name, bitmap, glyphs, first, last, y_advance):
    out = ["const uint8_t %sBitmaps[] PROGMEM = {" % name]
    for i in range(0, len(bitmap), 16):
        out.append("  " + ", ".join("0x%02X" % b for b in bitmap[i:i + 16]) + ",")
    out.append("};")
    out.append("const GFXglyph %sGlyphs[] PROGMEM = {" % name)
    for code, g in zip(range(first, last + 1), glyphs):
        out.append("  {%d, %d, %d, %d, %d, %d}, // 0x%02X" % (g + (code,)))
    out.append("};")
    out.append("const GFXfont %s PROGMEM = {(uint8_t *)%sBitmaps, (GFXglyph *)%sGlyphs, 0x%02X, 0x%02X, %d};"
               % (name, name, name, first, last, y_advance))
    out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    path, px, name, first, last = sys.argv[1:6]
    first, last = int(first, 0), int(last, 0)
    bitmap, glyphs, y_advance = convert(path, int(px), first, last)
    print(emit(name, bitmap, glyphs, first, last, y_advance))
    sys.stderr.write("%s: %d glyphs, %d bitmap bytes\n" % (name, len(glyphs), len(bitmap)))
