// Over-the-air firmware updates (ArduinoOTA over Wi-Fi).
//
// Flow: the laptop joins the same hotspot and pushes a new build with
// `arduino-cli upload -p <watch-ip> ...`. The new image is written to the
// inactive OTA slot while this one keeps running, and boots on the next restart.
//
// The OTA password lives in ota_secret.h (gitignored, the repo is public):
//   #define OTA_PASSWORD "..."
// Without that file OTA stays disabled and the watch works exactly as before.

#include "watch_app.h"

#if __has_include("ota_secret.h")
#include "ota_secret.h"
#endif

#include <ArduinoOTA.h>
#include <esp_ota_ops.h>

static bool otaStarted = false;
#ifdef OTA_PASSWORD
static int otaLastShownPercent = -1;
#endif

// ponytail: no custom rollback. A "pending until Wi-Fi" image bricked the watch
// (2026-11-28): it rebooted before confirming, the bootloader aborted slot 0 and
// slot 1 was empty (USB flashes never fill it). The Arduino core now confirms the
// running image at boot (default verifyRollbackLater() = false), and ArduinoOTA
// checks the image MD5 before switching slots. Upgrade path: re-add rollback only
// once both OTA slots are known to hold a valid image.
void otaSetup() {
  const esp_partition_t *running = esp_ota_get_running_partition();
  USBSerial.print("OTA: particion ");
  USBSerial.println(running ? running->label : "?");
}

static void otaBegin() {
#ifdef OTA_PASSWORD
  ArduinoOTA.setHostname(DEVICE_ID);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.onStart([]() {
    otaLastShownPercent = -1;
    USBSerial.println("OTA: inicio");
    setStatusMessage("Actualizando...", RGB565_YELLOW);
  });
  ArduinoOTA.onProgress([](unsigned int done, unsigned int total) {
    const int percent = total ? (done * 100) / total : 0;
    if (percent / 10 != otaLastShownPercent / 10) {  // redraw every 10%
      otaLastShownPercent = percent;
      setStatusMessage("Actualizando " + String(percent) + "%", RGB565_YELLOW);
    }
  });
  ArduinoOTA.onEnd([]() {
    USBSerial.println("OTA: fin, reiniciando");
    setStatusMessage("Reiniciando...", RGB565_GREEN);
  });
  ArduinoOTA.onError([](ota_error_t error) {
    USBSerial.print("OTA: error ");
    USBSerial.println(error);
    setStatusMessage("Error OTA", RGB565_RED);
  });
  ArduinoOTA.begin();
  USBSerial.print("OTA listo en ");
  USBSerial.println(WiFi.localIP());
#endif
}

void otaLoop() {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (!otaStarted) {
    otaStarted = true;
    otaBegin();
  }
#ifdef OTA_PASSWORD
  if (WiFi.getSleep()) {
    WiFi.setSleep(false);  // modem sleep delays mDNS / the upload invitation; network code re-enables it
  }
  ArduinoOTA.handle();
#endif
}
