// Board settings (Arduino IDE > Tools), required since the Barlow fonts and OTA:
//   Board: ESP32S3 Dev Module
//   Flash Size: 16MB (128Mb)
//   Partition Scheme: 16M Flash (3MB APP/9.9MB FATFS)
// With the 4MB default the sketch (~1.4 MB) does not fit ("Sketch too big").
// arduino-cli: --fqbn esp32:esp32:esp32s3:PartitionScheme=app3M_fat9M_16MB,FlashSize=16M
#include "watch_app.h"

void setup() {
  initializeWatchApplication();
  otaSetup();
}

void loop() {
  runWatchApplicationLoop();
  otaLoop();
  expireStatusMessage();
}
