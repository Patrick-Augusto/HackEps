#include "watch_app.h"

void setup() {
  initializeWatchApplication();
  otaSetup();
}

void loop() {
  runWatchApplicationLoop();
  otaLoop();
}
