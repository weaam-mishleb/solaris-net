// Solaris Net Edge Node firmware (Oshri), LilyGO T-Beam Supreme.
//
// One wake-up: power up the PMU, read the battery, update low-battery mode,
// read the BME280, print the SENSOR_DATA frame it would send (JSON), switch the
// rails off and deep sleep until the next interval. Every wake-up starts again
// at setup(); state that must survive sleep lives in RTC memory.
//
// Not yet: the radio. The duty cycle PR adds Thresholds -> TX -> RX window
// through the Mesh Comm API, between "read" and "sleep".
//
// Bench mode: while USB is plugged in, the node does not deep sleep (USB serial
// would disconnect and flashing would need the BOOT button). It waits
// kBenchIntervalMs and runs the next wake-up in place. Unplug USB to run on
// battery with real deep sleep, or build with -D EDGE_SLEEP_ON_USB=1.
//
// Serial: 115200, one JSON object per line.
#include <Arduino.h>
#include <esp_sleep.h>
#include <esp_system.h>

#include "bme280_sensor.h"
#include "board_power.h"
#include "solaris/edge/node_config.h"
#include "solaris/edge/power_policy.h"
#include "solaris/edge/sensor_manager.h"
#include "solaris/edge/version.h"
#include "solaris/frame_json.h"

#ifndef EDGE_SLEEP_ON_USB
#define EDGE_SLEEP_ON_USB 0
#endif

using namespace solaris;
using namespace solaris::edge;

static const uint32_t kBenchIntervalMs = 30000;
static const uint32_t kRtcMagic = 0x534F4C31;  // "SOL1": RTC memory holds our state

// Survives deep sleep (not a power cut or a flash).
struct RtcState {
  uint32_t magic;
  uint32_t wake_count;
  bool low_battery;
};
RTC_DATA_ATTR static RtcState rtc;

static NodeConfig config;
static Bme280Sensor bme280;
static SensorManager sensors;
static bool pmu_ok = false;
static char json[proto::kJsonMaxSize];

static void printReading(const SensorReport& r, const BatteryReading& b, size_t sensors_found,
                         uint32_t awake_ms) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_SENSOR_DATA);
  f.header.status = r.status | (rtc.low_battery ? proto::kStatusLowBattery : 0);
  f.header.battery_mv = b.mv;
  f.header.fw_ver[0] = kFwMajor;
  f.header.fw_ver[1] = kFwMinor;
  f.header.fw_ver[2] = kFwPatch;
  f.body.sensor = r.data;

  if (proto::frameToJson(f, json, sizeof(json)) < 0) {
    Serial.println("{\"event\":\"error\",\"reason\":\"json\"}");
    return;
  }
  Serial.printf(
      "{\"event\":\"reading\",\"wake\":%lu,\"awake_ms\":%lu,\"battery\":{\"present\":%s,"
      "\"mv\":%u,\"percent\":%u,\"charging\":%s,\"low\":%s},\"sensors_found\":%u,"
      "\"failed\":%u,\"out_of_range\":%u,\"frame\":%s}\n",
      (unsigned long)rtc.wake_count, (unsigned long)awake_ms, b.present ? "true" : "false", b.mv,
      b.percent, b.charging ? "true" : "false", rtc.low_battery ? "true" : "false",
      (unsigned)sensors_found, r.failed, r.out_of_range, json);
}

// One wake-up. Returns how long to sleep.
static uint64_t wakeCycle() {
  uint32_t started = millis();
  rtc.wake_count++;

  BatteryReading battery = edge_board::readBattery();
  rtc.low_battery = updateLowBattery(rtc.low_battery, battery, config);

  // The sensor loses its settings while its rail is off, so begin() every time.
  edge_board::setSensorRail(true);
  size_t found = sensors.begin();
  SensorReport report = sensors.collect();
  edge_board::setSensorRail(false);

  uint32_t awake_ms = millis() - started;
  printReading(report, battery, found, awake_ms);
  return sleepTimeUs(config, rtc.low_battery, awake_ms);
}

// Deep sleep, unless USB is plugged in (bench mode): then return and let loop()
// run the next wake-up after kBenchIntervalMs.
static void sleepOrStayOnBench(uint64_t sleep_us) {
  unsigned long sleep_s = (unsigned long)(sleep_us / 1000000ULL);
  if (EDGE_SLEEP_ON_USB || !edge_board::usbPowered()) {
    Serial.printf("{\"event\":\"sleep\",\"sleep_s\":%lu}\n", sleep_s);
    edge_board::deepSleep(sleep_us);  // does not return
  }
  Serial.printf("{\"event\":\"bench\",\"would_sleep_s\":%lu,\"next_in_s\":%lu}\n", sleep_s,
                (unsigned long)(kBenchIntervalMs / 1000));
}

void setup() {
  Serial.begin(115200);

  bool cold_boot = esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_UNDEFINED;
  if (cold_boot || rtc.magic != kRtcMagic) {
    rtc.magic = kRtcMagic;
    rtc.wake_count = 0;
    rtc.low_battery = false;
  }

  config = defaultNodeConfig();  // the Config Manager PR loads it from NVS
  ConfigField bad = validate(config);

  pmu_ok = edge_board::beginPower();
  edge_board::setRadioRail(false);
  sensors.add(&bme280);

  if (cold_boot) {
    delay(1500);  // give USB serial time to connect, so the boot line is not lost
    Serial.printf(
        "{\"event\":\"boot\",\"role\":\"edge\",\"fw\":\"%u.%u.%u\",\"reset_reason\":%d,"
        "\"config\":{\"version\":%u,\"report_interval_s\":%lu,\"rx_window_ms\":%u,"
        "\"low_batt_mv\":%u},\"config_error\":\"%s\",\"pmu\":%s,\"usb\":%s}\n",
        kFwMajor, kFwMinor, kFwPatch, (int)esp_reset_reason(), config.config_version,
        (unsigned long)config.report_interval_s, config.rx_window_ms, config.low_batt_mv,
        configFieldName(bad), pmu_ok ? "true" : "false",
        edge_board::usbPowered() ? "true" : "false");
  }

  sleepOrStayOnBench(wakeCycle());
}

// Only reached in bench mode (USB plugged in).
void loop() {
  delay(kBenchIntervalMs);
  sleepOrStayOnBench(wakeCycle());
}
