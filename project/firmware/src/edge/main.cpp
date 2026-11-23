// Solaris Net Edge Node firmware (Oshri), LilyGO T-Beam Supreme.
//
// One wake-up: power up the PMU, read the battery, update low-battery mode,
// read the BME280, print the SENSOR_DATA frame it would send (JSON), switch the
// rails off and deep sleep until the next interval. Every wake-up starts again
// at setup().
//
// What survives what:
//   RTC memory (deep sleep): wake count, low-battery mode, epoch and seq.
//   NVS (power cut, reset): the node configuration, and the boot counter that
//   becomes the epoch. NVS is written only on a cold boot and on a config
//   change, never on a routine wake-up (flash wear, energy).
//
// Not yet: the radio. The duty cycle PR adds Thresholds -> TX -> RX window
// through the Mesh Comm API, between "read" and "sleep"; CONFIG_UPDATEs then
// arrive in the RX window. Until then, the serial command "cfg" applies one.
//
// Bench mode: while USB is plugged in, the node does not deep sleep (USB serial
// would disconnect and flashing would need the BOOT button). It runs the next
// wake-up after kBenchIntervalMs and listens for serial commands meanwhile.
// Unplug USB to run on battery with real deep sleep, or build with
// -D EDGE_SLEEP_ON_USB=1.
//
// Serial: 115200, one JSON object per line. Commands (bench mode):
//   cfg               print the configuration
//   cfg <hex>         apply a CONFIG_UPDATE body: config_version (u16 LE) + TLV items
//   cfg reset         back to the default configuration
#include <Arduino.h>
#include <Preferences.h>
#include <esp_sleep.h>
#include <esp_system.h>

#include "bme280_sensor.h"
#include "board_power.h"
#include "config_store.h"
#include "solaris/device_setup.h"
#include "solaris/edge/config_update.h"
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
static const uint32_t kRtcMagic = 0x534F4C32;  // "SOL2": RTC memory holds this layout

// Survives deep sleep (not a power cut, a reset or a flash).
struct RtcState {
  uint32_t magic;
  uint32_t wake_count;
  bool low_battery;
  uint16_t epoch;  // boot counter from NVS, new on every cold boot (research R3)
  uint16_t seq;    // next sequence number in this epoch; the Mesh Comm API advances it
};
RTC_DATA_ATTR static RtcState rtc;

static Preferences prefs;
static NodeConfig config;
static bool config_from_nvs = false;
static uint32_t device_id = 0;
static Bme280Sensor bme280;
static SensorManager sensors;
static bool pmu_ok = false;
static char json[proto::kJsonMaxSize];
static char line[200];
static size_t line_len = 0;

static void printConfig(const char* event) {
  Serial.printf(
      "{\"event\":\"%s\",\"source\":\"%s\",\"version\":%u,\"report_interval_s\":%lu,"
      "\"heartbeat_every_n\":%u,\"low_batt_mv\":%u,\"low_batt_interval_mult\":%u,"
      "\"rx_window_ms\":%u,\"retry_limit\":%u,\"ttl_hops\":%u,\"ack_policy\":%u,\"thresholds\":[",
      event, config_from_nvs ? "nvs" : "default", config.config_version,
      (unsigned long)config.report_interval_s, config.heartbeat_every_n, config.low_batt_mv,
      config.low_batt_interval_mult, config.rx_window_ms, config.retry_limit, config.ttl_hops,
      config.ack_policy);
  for (uint8_t i = 0; i < config.threshold_count; i++) {
    Serial.printf("%s{\"sensor_id\":%u,\"low\":%ld,\"high\":%ld}", i ? "," : "",
                  config.thresholds[i].sensor_id, (long)config.thresholds[i].low,
                  (long)config.thresholds[i].high);
  }
  Serial.println("]}");
}

static void printReading(const SensorReport& r, const BatteryReading& b, size_t sensors_found,
                         uint32_t awake_ms) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_SENSOR_DATA);
  f.header.device_id = device_id;
  f.header.epoch = rtc.epoch;
  f.header.seq = rtc.seq;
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

// ---- serial commands (bench mode) --------------------------------------------

static int hexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// "0200 0504a00f0000" style hex (spaces allowed) -> bytes. -1 if not hex.
static int parseHex(const char* s, uint8_t* out, size_t cap) {
  size_t n = 0;
  int hi = -1;
  for (; *s; s++) {
    if (*s == ' ') continue;
    int v = hexNibble(*s);
    if (v < 0) return -1;
    if (hi < 0) {
      hi = v;
    } else {
      if (n >= cap) return -1;
      out[n++] = (uint8_t)(hi << 4 | v);
      hi = -1;
    }
  }
  return hi < 0 ? (int)n : -1;
}

static void applyConfigCommand(const char* hex) {
  uint8_t body[2 + sizeof(((proto::ConfigUpdate*)0)->tlv)];
  int n = parseHex(hex, body, sizeof(body));
  if (n < 2) {
    Serial.println("{\"event\":\"config\",\"result\":\"bad_hex\"}");
    return;
  }
  proto::ConfigUpdate u;
  memset(&u, 0, sizeof(u));
  u.config_version = (uint16_t)(body[0] | (body[1] << 8));
  u.tlv_len = (uint8_t)(n - 2);
  memcpy(u.tlv, body + 2, u.tlv_len);

  NodeConfig next;
  ConfigUpdateOutcome o = applyConfigUpdate(config, u, next);
  bool saved = false;
  if (o.result == CONFIG_APPLIED) {
    config = next;
    saved = edge_store::saveConfig(prefs, config);
    config_from_nvs = saved;
  }
  Serial.printf("{\"event\":\"config\",\"result\":\"%s\",\"field\":\"%s\",\"version\":%u,\"saved\":%s}\n",
                configUpdateResultName(o.result), configFieldName(o.field), config.config_version,
                saved ? "true" : "false");
}

static void handleCommand(const char* cmd) {
  if (strcmp(cmd, "cfg") == 0) {
    printConfig("config");
  } else if (strcmp(cmd, "cfg reset") == 0) {
    edge_store::eraseConfig(prefs);
    config = defaultNodeConfig();
    config_from_nvs = false;
    printConfig("config");
  } else if (strncmp(cmd, "cfg ", 4) == 0) {
    applyConfigCommand(cmd + 4);
  } else {
    Serial.printf("{\"event\":\"error\",\"reason\":\"unknown command\",\"command\":\"%s\"}\n", cmd);
  }
}

static void pollSerial() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line[line_len] = 0;
      if (line_len > 0) handleCommand(line);
      line_len = 0;
    } else if (line_len < sizeof(line) - 1) {
      line[line_len++] = c;
    }
  }
}

// -------------------------------------------------------------------------------

// Deep sleep, unless USB is plugged in (bench mode): then return and let loop()
// run the next wake-up after kBenchIntervalMs.
static void sleepOrStayOnBench(uint64_t sleep_us) {
  unsigned long sleep_s = (unsigned long)(sleep_us / 1000000ULL);
  if (EDGE_SLEEP_ON_USB || !edge_board::usbPowered()) {
    Serial.printf("{\"event\":\"sleep\",\"sleep_s\":%lu}\n", sleep_s);
    prefs.end();
    edge_board::deepSleep(sleep_us);  // does not return
  }
  Serial.printf("{\"event\":\"bench\",\"would_sleep_s\":%lu,\"next_in_s\":%lu}\n", sleep_s,
                (unsigned long)(kBenchIntervalMs / 1000));
}

void setup() {
  Serial.begin(115200);
  prefs.begin("solaris", false);

  bool cold_boot = esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_UNDEFINED;
  if (cold_boot || rtc.magic != kRtcMagic) {
    rtc.magic = kRtcMagic;
    rtc.wake_count = 0;
    rtc.low_battery = false;
    rtc.epoch = nextBootEpoch(prefs);  // Mesh helper: NVS boot counter, +1 per cold boot
    rtc.seq = 0;
  }

  config = edge_store::loadConfig(prefs, config_from_nvs);
  // Interim device ID from the MAC, the same as the other T-Beam roles. The
  // duty cycle PR derives it from the node's Ed25519 key (data-model.md, T026),
  // which needs the radio on to generate the key.
  device_id = deriveDeviceId();

  pmu_ok = edge_board::beginPower();
  edge_board::setRadioRail(false);
  sensors.add(&bme280);

  if (cold_boot) {
    delay(1500);  // give USB serial time to connect, so the boot line is not lost
    Serial.printf(
        "{\"event\":\"boot\",\"role\":\"edge\",\"fw\":\"%u.%u.%u\",\"device_id\":\"%08lx\","
        "\"epoch\":%u,\"reset_reason\":%d,\"pmu\":%s,\"usb\":%s}\n",
        kFwMajor, kFwMinor, kFwPatch, (unsigned long)device_id, rtc.epoch, (int)esp_reset_reason(),
        pmu_ok ? "true" : "false", edge_board::usbPowered() ? "true" : "false");
    printConfig("config");
  }

  sleepOrStayOnBench(wakeCycle());
}

// Only reached in bench mode (USB plugged in).
void loop() {
  uint32_t until = millis() + kBenchIntervalMs;
  while ((int32_t)(millis() - until) < 0) {
    pollSerial();
    delay(10);
  }
  sleepOrStayOnBench(wakeCycle());
}
