// Solaris Net Edge Node firmware (Oshri), LilyGO T-Beam Supreme.
//
// Today: boots, checks its configuration, turns on the sensor rail, and every
// 30 s reads the BME280 through the Sensor Manager and prints the SENSOR_DATA
// frame it would send, as JSON. It does not use the radio or deep sleep yet.
// Coming in later steps, each in its own pull request:
//   - Power Manager: battery voltage from the AXP2101, rails off, deep sleep + timer
//   - Duty cycle: Wake -> Health -> Read -> Thresholds -> TX -> RX window -> Sleep,
//     sending through the Mesh Comm API once its MeshCore transport is a library.
//
// Serial: 115200, one JSON object per line.
#include <Arduino.h>
#include <esp_system.h>

#include "bme280_sensor.h"
#include "board_power.h"
#include "solaris/edge/node_config.h"
#include "solaris/edge/sensor_manager.h"
#include "solaris/edge/version.h"
#include "solaris/frame_json.h"

using namespace solaris;
using namespace solaris::edge;

// Bench interval, so readings show up quickly. The duty cycle will use
// config.report_interval_s instead.
static const uint32_t kReadEveryMs = 30000;

static NodeConfig config;
static Bme280Sensor bme280;
static SensorManager sensors;
static uint32_t next_read_at = 0;
static char json[proto::kJsonMaxSize];

void setup() {
  Serial.begin(115200);
  delay(1500);  // give USB serial time to connect, so the boot line is not lost

  config = defaultNodeConfig();
  ConfigField bad = validate(config);

  bool pmu = edge_board::enableSensorRail();
  sensors.add(&bme280);
  size_t found = sensors.begin();

  Serial.printf(
      "{\"event\":\"boot\",\"role\":\"edge\",\"fw\":\"%u.%u.%u\",\"reset_reason\":%d,"
      "\"config\":{\"version\":%u,\"report_interval_s\":%lu,\"rx_window_ms\":%u,"
      "\"low_batt_mv\":%u},\"config_error\":\"%s\",\"pmu\":%s,\"sensors_found\":%u,"
      "\"sensors\":%u}\n",
      kFwMajor, kFwMinor, kFwPatch, (int)esp_reset_reason(), config.config_version,
      (unsigned long)config.report_interval_s, config.rx_window_ms, config.low_batt_mv,
      configFieldName(bad), pmu ? "true" : "false", (unsigned)found,
      (unsigned)sensors.driverCount());
}

static void readAndPrint() {
  SensorReport r = sensors.collect();

  proto::Frame f;
  proto::initFrame(f, proto::MSG_SENSOR_DATA);
  f.header.status = r.status;
  f.header.fw_ver[0] = kFwMajor;
  f.header.fw_ver[1] = kFwMinor;
  f.header.fw_ver[2] = kFwPatch;
  f.body.sensor = r.data;

  if (proto::frameToJson(f, json, sizeof(json)) < 0) {
    Serial.println("{\"event\":\"error\",\"reason\":\"json\"}");
    return;
  }
  Serial.printf(
      "{\"event\":\"reading\",\"uptime_s\":%lu,\"failed\":%u,\"out_of_range\":%u,"
      "\"frame\":%s}\n",
      (unsigned long)(millis() / 1000), r.failed, r.out_of_range, json);
}

void loop() {
  uint32_t now = millis();
  if ((int32_t)(now - next_read_at) >= 0) {
    next_read_at = now + kReadEveryMs;
    readAndPrint();
  }
  delay(10);
}
