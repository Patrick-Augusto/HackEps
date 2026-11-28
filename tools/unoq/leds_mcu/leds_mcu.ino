// UNO Q LED matrix (13x8, STM32 side): live state of the raton4 agent server.
// Linux (tools/unoq/leds.py) calls Bridge "led_mode" with one of the modes below;
// animations run here, so one RPC per event is enough.
//   0 idle (beating heart)   1 thinking (watch waiting for a reply)   2 reply ok (check)
//   3 order created (feed truck)   4 reminder created (bell)   5 error (X)   6 offline (!)
//   7 deploy in progress: a progress bar, set with Bridge "led_progress" (0..100); 100 shows a check
// Build + flash on the board: arduino-cli compile -u -b arduino:zephyr:unoq tools/unoq/leds_mcu
#include <Arduino_LED_Matrix.h>
#include <Arduino_RouterBridge.h>

const int W = 13, H = 8;
Arduino_LED_Matrix matrix;
uint8_t frame[W * H];

volatile int requested = 0;  // written by the RPC handlers, read by loop()
volatile int progress = 0;   // deploy bar, 0..100
int mode = 0, base = 0;      // base: what transient modes fall back to (idle or offline)
unsigned long modeStart = 0;

const char *HEART[H] = {
  ".............",
  "...##...##...",
  "..####.####..",
  "..#########..",
  "...#######...",
  "....#####....",
  ".....###.....",
  "......#......",
};
const char *CHECK[H] = {
  ".............",
  "..........##.",
  ".........##..",
  "........##...",
  "..##...##....",
  "...##.##.....",
  "....###......",
  ".....#.......",
};
const char *CROSS[H] = {
  "...#.....#...",
  "....#...#....",
  ".....#.#.....",
  "......#......",
  ".....#.#.....",
  "....#...#....",
  "...#.....#...",
  ".............",
};
const char *BANG[H] = {
  "......#......",
  ".....###.....",
  ".....###.....",
  "......#......",
  "......#......",
  ".............",
  "......#......",
  ".............",
};
const char *BELL[H] = {
  "......#......",
  ".....###.....",
  "....#####....",
  "....#####....",
  "....#####....",
  "...#######...",
  ".............",
  "......#......",
};
const char *TRUCK[6] = {  // 10 wide: feed box + cab + wheels
  "######....",
  "######.##.",
  "######.#.#",
  "##########",
  "##########",
  ".##....##.",
};

int ledMode(int m) {
  requested = m;
  return m;
}

int ledProgress(int p) {
  progress = p < 0 ? 0 : p > 100 ? 100 : p;
  requested = 7;
  return progress;
}

void clearFrame() { memset(frame, 0, sizeof(frame)); }

void px(int x, int y, uint8_t v) {
  if (x >= 0 && x < W && y >= 0 && y < H) frame[y * W + x] = v;
}

void sprite(const char **rows, int nrows, int dx, int dy, uint8_t v) {
  for (int y = 0; y < nrows; y++)
    for (int x = 0; rows[y][x]; x++)
      if (rows[y][x] == '#') px(x + dx, y + dy, v);
}

void drawIdle(unsigned long t) {
  // lub-dub every 1.6 s, dim so it stays calm on a desk
  unsigned long p = t % 1600;
  uint8_t v = (p < 120) ? 5 : (p < 240) ? 2 : (p < 360) ? 4 : 1;
  sprite(HEART, H, 0, 0, v);
}

void drawThinking(unsigned long t) {
  // three dots bouncing in a wave, like the watch's "pensando"
  for (int i = 0; i < 3; i++) {
    float s = sin((t / 1000.0) * 6.0 - i * 0.9);
    int y = 4 - (s > 0 ? (int)(s * 3 + 0.5) : 0);
    int x = 2 + i * 4;
    px(x, y, 7); px(x + 1, y, 7); px(x, y + 1, 7); px(x + 1, y + 1, 7);
  }
}

void drawTruck(unsigned long t) {
  int x = -10 + (int)(t / 90);  // drives across in ~2 s
  sprite(TRUCK, 6, x, 0, 6);
  if ((t / 120) % 2) { px(x + 1, 5, 2); px(x + 7, 5, 2); }  // wheels turning
  for (int i = 0; i < W; i++)                                // road dashes
    if ((i + t / 60) % 4 < 2) px(i, 7, 1);
}

void drawBell(unsigned long t) {
  float s = sin(t / 1000.0 * 14.0) * 1.4;
  int swing = (int)(s + (s >= 0 ? 0.5 : -0.5));  // round() is not linked on this core
  for (int y = 0; y < H; y++) {
    int off = (y == 0) ? 0 : (y == 7 ? -swing : swing);
    for (int x = 0; BELL[y][x]; x++)
      if (BELL[y][x] == '#') px(x + off, y, 7);
  }
}

void drawDeploy(unsigned long t) {
  // Frame on rows 1 and 6, bar on rows 2..5. The filled part is bright, the rest dim, and the
  // leading column pulses so the bar looks alive between steps. At 100 % it becomes a check.
  int p = progress;
  if (p >= 100) { sprite(CHECK, H, 0, 0, 7); return; }
  int filled = (p * W + 50) / 100;
  for (int x = 0; x < W; x++) { px(x, 1, 1); px(x, 6, 1); }
  for (int y = 2; y <= 5; y++)
    for (int x = 0; x < W; x++)
      px(x, y, x < filled ? 6 : 0);
  uint8_t pulse = (t / 250) % 2 ? 7 : 2;
  int edge = filled < W ? filled : W - 1;
  for (int y = 2; y <= 5; y++) px(edge, y, pulse);
}

void setup() {
  matrix.begin();
  matrix.setGrayscaleBits(3);  // pixel values 0..7
  Bridge.begin();
  Bridge.provide("led_mode", ledMode);
  Bridge.provide("led_progress", ledProgress);
}

void loop() {
  unsigned long now = millis();
  int r = requested;
  if (r != mode) {
    if (r == 0 || r == 6) base = r;
    mode = r;
    modeStart = now;
  }
  unsigned long t = now - modeStart;
  clearFrame();
  switch (mode) {
    case 1: drawThinking(t); break;
    case 2: sprite(CHECK, H, 0, 0, t < 1200 ? 7 : (uint8_t)max(0L, 7L - (long)(t - 1200) / 90)); break;
    case 3: if (t < 2100) drawTruck(t); else sprite(CHECK, H, 0, 0, 7); break;
    case 4: drawBell(t); break;
    case 5: if ((t / 250) % 2 == 0) sprite(CROSS, H, 0, 0, 7); break;
    case 6: sprite(BANG, H, 0, 0, (t / 600) % 2 ? 7 : 2); break;
    case 7: drawDeploy(t); break;
    default: drawIdle(now); break;
  }
  // transient modes return to idle/offline by themselves
  unsigned long dur = mode == 2 ? 1900 : mode == 3 ? 3200 : mode == 4 ? 2400 : mode == 5 ? 3000 : 0;
  if (dur && t > dur && requested == mode) requested = base;
  matrix.draw(frame);
  delay(30);
}
