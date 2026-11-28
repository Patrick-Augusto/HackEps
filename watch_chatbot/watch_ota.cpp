// Over-the-air firmware updates (ArduinoOTA over Wi-Fi) with automatic rollback.
//
// Flow: the laptop joins the same hotspot and pushes a new build with
// `arduino-cli upload -p <watch-ip> ...`. The new image is written to the
// inactive OTA slot while this one keeps running, and boots on the next restart.
// The bootloader keeps the new image in PENDING_VERIFY until otaLoop() marks it
// valid; a crash or a reboot before that rolls back to the previous image.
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

static const uint32_t OTA_VALIDATE_AFTER_MS = 20000;   // stable uptime with Wi-Fi
static const uint32_t OTA_WIFI_DEADLINE_MS = 180000;   // no Wi-Fi by then = broken build

static bool otaStarted = false;
static bool otaPendingVerify = false;
static int otaLastShownPercent = -1;

// Tells the Arduino core not to auto-confirm a freshly flashed image;
// otaLoop() confirms it only once the watch has proven it can reach Wi-Fi.
extern "C" bool verifyRollbackLater() {
  return true;
}

static void otaValidateRunningImage() {
  if (!otaPendingVerify) {
    return;
  }
  const uint32_t uptime = millis();
  if (WiFi.status() == WL_CONNECTED && uptime > OTA_VALIDATE_AFTER_MS) {
    esp_ota_mark_app_valid_cancel_rollback();
    otaPendingVerify = false;
    USBSerial.println("OTA: firmware validado");
  } else if (uptime > OTA_WIFI_DEADLINE_MS) {
    // A build that cannot reach Wi-Fi could never receive a fix over the air.
    USBSerial.println("OTA: sin WiFi tras actualizar, rollback");
    esp_ota_mark_app_invalid_rollback_and_reboot();
  }
}

void otaSetup() {
  esp_ota_img_states_t state;
  const esp_partition_t *running = esp_ota_get_running_partition();
  otaPendingVerify = running != nullptr &&
                     esp_ota_get_state_partition(running, &state) == ESP_OK &&
                     state == ESP_OTA_IMG_PENDING_VERIFY;
  if (!otaPendingVerify) {
    // Normal boot (USB flash or already validated): nothing left to verify.
    esp_ota_mark_app_valid_cancel_rollback();
  }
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
  otaValidateRunningImage();
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (!otaStarted) {
    otaStarted = true;
    otaBegin();
  }
#ifdef OTA_PASSWORD
  ArduinoOTA.handle();
#endif
}
