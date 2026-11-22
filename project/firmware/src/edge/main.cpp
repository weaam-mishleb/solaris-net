// Solaris Net Edge Node firmware (Oshri), LilyGO T-Beam Supreme.
//
// Skeleton: it boots, checks its configuration and prints one JSON line, then
// prints a short status line every 30 s. It does not use the radio or deep sleep
// yet. Coming in later steps, each in its own pull request:
//   - Sensor Manager: BME280 read (Driver -> Acquisition -> Processing -> Validation)
//   - Power Manager: battery voltage from the AXP2101, rails off, deep sleep + timer
//   - Duty cycle: Wake -> Health -> Read -> Thresholds -> TX -> RX window -> Sleep,
//     sending through the Mesh Comm API once its MeshCore transport is a library.
//
// Serial: 115200, one JSON object per line.
#include <Arduino.h>
#include <esp_system.h>

#include "solaris/edge/node_config.h"
#include "solaris/edge/version.h"

using namespace solaris::edge;

static const uint32_t kStatusEveryMs = 30000;

static NodeConfig config;
static uint32_t next_status_at = 0;

void setup() {
  Serial.begin(115200);
  delay(1500);  // give USB serial time to connect, so the boot line is not lost

  config = defaultNodeConfig();
  ConfigField bad = validate(config);

  Serial.printf(
      "{\"event\":\"boot\",\"role\":\"edge\",\"fw\":\"%u.%u.%u\",\"reset_reason\":%d,"
      "\"config\":{\"version\":%u,\"report_interval_s\":%lu,\"rx_window_ms\":%u,"
      "\"low_batt_mv\":%u},\"config_error\":\"%s\"}\n",
      kFwMajor, kFwMinor, kFwPatch, (int)esp_reset_reason(), config.config_version,
      (unsigned long)config.report_interval_s, config.rx_window_ms, config.low_batt_mv,
      configFieldName(bad));
}

void loop() {
  uint32_t now = millis();
  if ((int32_t)(now - next_status_at) >= 0) {
    next_status_at = now + kStatusEveryMs;
    Serial.printf("{\"event\":\"status\",\"uptime_s\":%lu,\"free_heap\":%lu}\n",
                  (unsigned long)(now / 1000), (unsigned long)ESP.getFreeHeap());
  }
  delay(10);
}
