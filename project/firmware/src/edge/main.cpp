// Solaris Net Edge Node firmware (Oshri), LilyGO T-Beam Supreme.
//
// The duty cycle (FR-001), one per boot:
//   Wake        setup(): PMU, unused rails off, radio rail on, MeshCore up
//   Health      battery from the AXP2101, low-battery mode
//   Read        BME280 through the Sensor Manager (rail on only while reading)
//   Locate      GPS fix and a BLE scan for tags, at the same time (spec 004):
//               LOCATION once there is a fix, TAG_REPORT(s) with the tags heard
//               (location.h, tags.h)
//   Thresholds  planWake(): alert on a crossing, battery/device status when due
//   Diagnostics checkFaults(): ERROR when a sensor or hardware fault appears;
//               NETWORK_STATUS with BATTERY_STATUS (diagnostics.h)
//   TX          sendWake(): frames through the Mesh Comm API (MeshCoreComm)
//   RX window   run the mesh for rx_window_ms after the last frame left: ACKs,
//               the Gateway's clock, CONFIG_UPDATE and COMMAND (downlink.h).
//               Longer only while an alert or an ERROR waits for its ACK, or
//               IDENTIFY blinks
//   Sleep       rails off, deep sleep until the next interval (or restart, after
//               REBOOT / FACTORY_RESET)
//
// What survives what:
//   RTC memory (deep sleep): wake count, low-battery mode, epoch, seq, which
//     thresholds were out of range, the last command gw_seq, which faults were
//     reported, the link to the Gateway, the last GPS fix, and the "mono" clock
//     (milliseconds since the cold boot, sleep included).
//   NVS (power cut, reset): the node configuration, the MeshCore identity (the
//     device_id comes from its public key), the boot counter (epoch) and the
//     last command gw_seq.
//   NVS is written only on a cold boot, a config change and a command, never on
//   a routine wake-up (flash wear, energy).
//
// CONFIG_UPDATE and COMMAND need the Gateway & Security layer's auth tag. Until
// it exists the Mesh Comm API rejects them (rx_auth_fail), so on the bench the
// serial commands "cfg" and "cmd" stand in for them.
//
// Bench mode: while USB is plugged in, the node does not deep sleep (USB serial
// would disconnect and flashing would need the BOOT button). It keeps the radio
// on, runs the next wake-up after kBenchIntervalMs, and listens for serial
// commands meanwhile. Unplug USB to run on battery with real deep sleep, or
// build with -D EDGE_SLEEP_ON_USB=1.
//
// Serial: 115200, one JSON object per line. Commands (bench mode):
//   cfg               print the configuration
//   cfg <hex>         apply a CONFIG_UPDATE body: config_version (u16 LE) + TLV items
//   cfg reset         back to the default configuration
//   cmd <name> [gw_seq]  run a COMMAND as if it came by radio (no ERROR is sent):
//                     report_now, reboot, identify, factory_reset, ota_begin, or
//                     a code in hex. gw_seq defaults to the last one + 1
//   status            Mesh Comm API counters, faults, link, GPS
//   sensors           read every sensor now and print it (not sent)
//
// Field test build flags (spec 004), all optional:
//   EDGE_GPS=0                 no GPS (no LOCATION; tags go out without a position)
//   EDGE_GPS_REFRESH_S=n       0 (default): GPS always on, for nodes that move.
//                              n: on until a fix, then off until it is n s old
//   EDGE_BLE_SCAN_MS=n         BLE scan per wake-up, default 3000; 0 = no scan
//   EDGE_TAG_UUID="..."        only iBeacons with this UUID (default: any)
//   EDGE_TAG_NAMESPACE="..."   only Eddystone-UIDs with this namespace (default: any)
//   SOLARIS_MAX_TAGS_PER_FRAME 22 (12 at 917-920 MHz), from solaris_config.h
//
// Field demo (env edge_demo, edge/docs/field-demo.md):
//   EDGE_ALL_SENSORS=1         every on-board sensor: + barometric altitude,
//                              battery/USB voltage, PMU and MCU temperature,
//                              IMU (accel, gyro, tilt), magnetometer (heading)
//   EDGE_INTERVAL_S=n          wake up every n s whatever the configuration says
//                              (also the bench-mode interval)
//   EDGE_SEA_LEVEL_HPA=x       sea-level pressure of the day, for the altitude
//   EDGE_MAX_SENSORS_PER_FRAME=n  readings per SENSOR_DATA, more frames if needed
//                              (10 for 917-920 MHz, SCRUM-37)
#include <Arduino.h>
#include <Mesh.h>
#include <Preferences.h>
#include <esp_sleep.h>
#include <esp_system.h>
#include <helpers/ArduinoHelpers.h>
#include <helpers/SimpleMeshTables.h>
#include <helpers/StaticPoolPacketManager.h>
#include <target.h>

#include "ble_scanner.h"
#include "bme280_sensor.h"
#include "board_power.h"
#include "board_sensors.h"
#include "config_store.h"
#include "gps_reader.h"
#include "solaris/device_setup.h"
#include "solaris/edge/config_update.h"
#include "solaris/edge/diagnostics.h"
#include "solaris/edge/downlink.h"
#include "solaris/edge/duty_cycle.h"
#include "solaris/edge/location.h"
#include "solaris/edge/node_config.h"
#include "solaris/edge/power_policy.h"
#include "solaris/edge/sensor_manager.h"
#include "solaris/edge/tags.h"
#include "solaris/edge/version.h"
#include "solaris/frame_json.h"
#include "solaris/meshcore_comm.h"
#include "solaris/solaris_config.h"

#ifndef EDGE_SLEEP_ON_USB
#define EDGE_SLEEP_ON_USB 0
#endif
#ifndef EDGE_GPS
#define EDGE_GPS 1
#endif
#ifndef EDGE_GPS_REFRESH_S
#define EDGE_GPS_REFRESH_S 0
#endif
#ifndef EDGE_BLE_SCAN_MS
#define EDGE_BLE_SCAN_MS 3000
#endif
#ifndef EDGE_TAG_UUID
#define EDGE_TAG_UUID ""
#endif
#ifndef EDGE_TAG_NAMESPACE
#define EDGE_TAG_NAMESPACE ""
#endif
#ifndef EDGE_ALL_SENSORS
#define EDGE_ALL_SENSORS 0
#endif
#ifndef EDGE_INTERVAL_S
#define EDGE_INTERVAL_S 0
#endif
#ifndef EDGE_SEA_LEVEL_HPA
#define EDGE_SEA_LEVEL_HPA 1013.25
#endif
#ifndef EDGE_MAX_SENSORS_PER_FRAME
#define EDGE_MAX_SENSORS_PER_FRAME 23  // all in one SENSOR_DATA; 10 at 917-920 MHz (SCRUM-37)
#endif

// The loop task runs the whole wake-up, MeshCore's packet handling and crypto
// included, under deep call chains. Arduino's default 8 KB is too tight: the
// field-test crashes (ERROR E_HW_FAULT detail 4, SCRUM-40) are most likely its
// overflow. 16 KB, and the "wake" line reports what was left (stack_free).
SET_LOOP_TASK_STACK_SIZE(16 * 1024);

using namespace solaris;
using namespace solaris::edge;

static const uint32_t kBenchIntervalMs = EDGE_INTERVAL_S > 0 ? EDGE_INTERVAL_S * 1000UL : 30000;
// An alert or an ERROR waits this long for its ACK: the first try and one retry.
// Routine frames never extend the wake-up. The wait before a retry follows the airtime
// (MeshCommBase::ackWaitMs): ~10 s at SF8, ~22 s at SF10 / CR 4/6 for a short frame.
// Safety net: the radio part of a wake-up never runs longer than kMaxRadioMs.
#if defined(LORA_SF) && LORA_SF >= 10
static const uint32_t kAckWaitMs = 55000;
static const uint32_t kMaxRadioMs = 75000;
#else
static const uint32_t kAckWaitMs = 25000;
static const uint32_t kMaxRadioMs = 40000;
#endif
// IDENTIFY keeps the node awake, blinking, this long.
static const uint32_t kIdentifyMs = 10000;
static const uint32_t kRtcMagic = 0x534F4C37;  // "SOL7": RTC memory holds this layout
// Without a BLE scan, how long to read the GPS for a fix (NMEA comes once a second).
static const uint32_t kGpsListenMs = 1500;
// The longest a wake-up waits for the scan to end, past its planned length.
static const uint32_t kScanGraceMs = 1500;
static const uint32_t kNeighborWindowMs = SOLARIS_NEIGHBOR_WINDOW_S * 1000UL;

// Survives deep sleep (not a power cut, a reset or a flash).
struct RtcState {
  uint32_t magic;
  uint32_t wake_count;
  bool low_battery;
  uint16_t epoch;         // boot counter from NVS, new on every cold boot (research R3)
  uint16_t seq;           // next sequence number in this epoch
  uint8_t outside_mask;   // thresholds out of range at the last wake-up
  uint16_t mask_version;  // config_version the mask belongs to
  uint32_t last_gw_seq;   // last COMMAND accepted (copy of NVS, see downlink.h)
  FaultMemory faults;     // faults already reported (diagnostics.h)
  LinkMemory link;        // link to the Gateway, for NETWORK_STATUS
  LocationMemory where;   // last GPS fix (location.h)
  uint64_t mono_base_ms;  // mono clock at this boot's millis() = 0
  bool gps_on;            // GPS rail as last set
  uint64_t gps_on_mono;   // when the GPS was switched on
  uint32_t ttff_s;        // seconds from switch-on to the first fix; 0 = none yet
};
RTC_DATA_ATTR static RtcState rtc;

// Which part of the wake-up was running, kept through a crash or watchdog reset
// (RTC_NOINIT: not cleared on reset, only on a power cut). After a crash the boot
// line says where it happened (SCRUM-40).
enum WakePhase : uint8_t {
  PHASE_NONE = 0, PHASE_SETUP, PHASE_SENSORS, PHASE_LOCATE, PHASE_TX, PHASE_RX, PHASE_SLEEP, PHASE_BENCH
};
static const uint32_t kCrumbMagic = 0x43524D42;  // "CRMB"
struct Crumb {
  uint32_t magic;
  uint8_t phase;
  uint32_t wake;
};
RTC_NOINIT_ATTR static Crumb crumb;
static const char* const kPhaseNames[] = {"none", "setup", "sensors", "locate", "tx", "rx", "sleep", "bench"};
static void phase(WakePhase p) {
  crumb.magic = kCrumbMagic;
  crumb.phase = p;
  crumb.wake = rtc.wake_count;
}

// MeshCore pieces, as in the relay and test firmware. 8 packets is plenty for
// a node that sends a few frames per wake-up and forwards nothing.
static StdRNG fast_rng;
static SimpleMeshTables tables;
static ArduinoMillis ms_clock;
// 16 packets: a wake-up can queue SENSOR_DATA, statuses, ERRORs, LOCATION and
// up to kMaxTagFrames TAG_REPORTs before the first one leaves.
static StaticPoolPacketManager packet_pool(16);
static MeshCoreComm* comm = NULL;

static Preferences prefs;
static NodeConfig config;
static bool config_from_nvs = false;
static bool cold_boot = false;
static uint32_t device_id = 0;
static Bme280Sensor bme280;
static BoardSensor board_sensor;
static Qmi8658Sensor imu;
static Qmc6310Sensor magnetometer;
// Qualified: MeshCore has its own global SensorManager class and a "sensors" object.
static solaris::edge::SensorManager sensor_mgr;
static bool pmu_ok = false;
static bool radio_ok = false;
static uint32_t delivered = 0, delivery_failed = 0;
// Mesh counters already added to rtc.link. In bench mode the mesh keeps running
// between wake-ups, so each wake-up adds only what is new.
static uint32_t counted_retries = 0, counted_failures = 0;
static TagTable tags;
static TagFilter tag_filter;

// Downlinks arrive inside comm->loop(); they are handled right after it, outside
// the Mesh Comm API's receive path. The Gateway sends at most one per ACK.
static const size_t kInboxSize = 2;
static proto::Frame inbox[kInboxSize];
static size_t inbox_count = 0;
static uint32_t downlinks = 0, downlinks_dropped = 0;
static uint8_t pending_actions = 0;  // DownlinkAction bits still to carry out
static bool wait_for_ack = false;    // an alert or ERROR is out: wait for its ACK
static bool identify_on = false;
static uint32_t identify_until = 0;

static char json[proto::kJsonMaxSize * 2];  // the field demo's SENSOR_DATA is long
static char line[200];
static size_t line_len = 0;

static void storeEpoch(uint16_t epoch) { saveEpoch(prefs, epoch); }

// Milliseconds since the cold boot, deep sleep included (location.h).
static uint64_t monoMs() { return rtc.mono_base_ms + millis(); }

static void onDelivery(uint32_t, uint16_t, bool ok) { ok ? delivered++ : delivery_failed++; }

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

static void printStatus() {
  if (comm == NULL) {
    Serial.println("{\"event\":\"status\",\"radio\":false}");
    return;
  }
  const LinkStats& s = comm->stats();
  Serial.printf(
      "{\"event\":\"status\",\"device_id\":\"%08lx\",\"epoch\":%u,\"next_seq\":%u,\"tx\":%lu,"
      "\"retries\":%lu,\"tx_errors\":%lu,\"acks_received\":%lu,\"delivered\":%lu,"
      "\"delivery_failures\":%lu,\"rx\":%lu,\"rx_auth_fail\":%lu,\"rssi\":%.1f,\"snr\":%.1f,"
      "\"faults\":{\"hw\":%u,\"sensors\":%u},\"link\":{\"gateway_heard\":%s,\"hops\":%u,\"rssi\":%d,"
      "\"snr_q4\":%d,\"neighbors\":%u,\"tx_retries\":%lu,\"tx_drops\":%lu},"
      "\"gps\":{\"on\":%s,\"sentences\":%lu,\"fix\":%s,\"lat_e7\":%ld,\"lon_e7\":%ld,"
      "\"satellites\":%u,\"fix_age_s\":%u}}\n",
      (unsigned long)device_id, comm->epoch(), comm->nextSeq(), (unsigned long)s.tx_frames,
      (unsigned long)s.tx_retries, (unsigned long)s.tx_errors, (unsigned long)s.acks_received,
      (unsigned long)s.delivered, (unsigned long)s.delivery_failures, (unsigned long)s.rx_frames,
      (unsigned long)s.rx_auth_fail, s.last_rssi_dbm, s.last_snr_db, rtc.faults.hw_active,
      rtc.faults.sensor_active, rtc.link.gateway_heard ? "true" : "false", rtc.link.hops, rtc.link.rssi,
      rtc.link.snr_q4, rtc.link.neighbor_count, (unsigned long)rtc.link.tx_retries,
      (unsigned long)rtc.link.tx_drops, rtc.gps_on ? "true" : "false",
      (unsigned long)edge_gps::sentenceCount(), rtc.where.have_fix ? "true" : "false",
      (long)rtc.where.lat_e7, (long)rtc.where.lon_e7, rtc.where.satellites,
      fixAgeS(rtc.where, monoMs()));
}

// ---- sensors -----------------------------------------------------------------------

// The sensor loses its settings while its rail is off, so begin() every time.
static SensorReport readSensors(size_t* found) {
  // Demo build: every sensor rail stays on for the whole wake-up (setup()).
  if (!EDGE_ALL_SENSORS) {
    edge_board::setSensorRail(true);
    edge_board::setMotionRail(true);  // also in the plain build: see board_power.h
  }
  size_t n = sensor_mgr.begin();
  SensorReport report = sensor_mgr.collect();
  if (!EDGE_ALL_SENSORS) {
    edge_board::setSensorRail(false);
    edge_board::setMotionRail(false);
  }
  if (found != NULL) *found = n;
  return report;
}

static DeviceInfo deviceInfo() {
  DeviceInfo dev;
  dev.reset_reason = (uint8_t)esp_reset_reason();
  dev.uptime_s = millis() / 1000;
  dev.free_heap = ESP.getFreeHeap();
  return dev;
}

static ResetKind resetKind() {
  switch (esp_reset_reason()) {
    case ESP_RST_BROWNOUT: return RESET_BROWNOUT;
    case ESP_RST_PANIC:
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return RESET_CRASH;
    default: return RESET_NORMAL;
  }
}

// ---- location and tags (spec 004) ----------------------------------------------

struct LocateResult {
  bool gps_on;
  bool fix_now;        // a fresh fix during this wake-up
  uint32_t sentences;  // NMEA sentences so far (0: the GPS is not answering)
  bool scanned;
  uint32_t scan_ms;
  uint32_t adverts;    // BLE advertisements seen, beacons or not
};

static void setGps(bool on) {
  if (on == rtc.gps_on) return;
  edge_board::setGpsPower(on);
  rtc.gps_on = on;
  if (on) {
    rtc.gps_on_mono = monoMs();
    edge_gps::begin();
  }
}

// The GPS gives the node's clock its time when nothing else has (the Gateway's
// ACKs set it too), so frames carry a real timestamp.
static void takeGpsTime(uint32_t unix_time) {
  if (unix_time == 0) return;
  uint32_t now = rtc_clock.getCurrentTime();
  if (now < 1700000000UL || (now > unix_time ? now - unix_time : unix_time - now) > 2) {
    rtc_clock.setCurrentTime(unix_time);
  }
}

// GPS and BLE scan at the same time: the scan runs in the Bluetooth task while
// this one reads NMEA. Then the GPS is switched off if it is not wanted.
static LocateResult locate() {
  LocateResult r;
  memset(&r, 0, sizeof(r));
  uint32_t start = millis();

  bool gps = EDGE_GPS && gpsWanted(rtc.where, monoMs(), EDGE_GPS_REFRESH_S);
  if (EDGE_GPS) setGps(gps);
  if (gps) edge_gps::begin();
  r.gps_on = gps;

  if (EDGE_BLE_SCAN_MS > 0) r.scanned = edge_ble::startScan(EDGE_BLE_SCAN_MS, tag_filter, tags);
  uint32_t wait_ms = r.scanned ? EDGE_BLE_SCAN_MS + kScanGraceMs : (gps ? kGpsListenMs : 0);
  while (millis() - start < wait_ms) {
    if (gps) edge_gps::poll();
    if (r.scanned && edge_ble::scanDone() && !(gps && millis() - start < kGpsListenMs)) break;
    delay(5);
  }
  r.scan_ms = r.scanned ? millis() - start : 0;
  if (r.scanned) {
    edge_ble::scanDone();  // frees the stack's list of devices
    r.adverts = edge_ble::advertisementsSeen();
  } else {
    tags.clear();
  }

  if (gps) {
    edge_gps::Reading g = edge_gps::take();
    r.sentences = g.sentences;
    if (g.fix_now && recordFix(rtc.where, g.fix, monoMs())) {
      r.fix_now = true;
      takeGpsTime(g.unix_time);
      if (rtc.ttff_s == 0) rtc.ttff_s = (uint32_t)((monoMs() - rtc.gps_on_mono) / 1000) + 1;
    }
    if (EDGE_GPS_REFRESH_S > 0 && !gpsWanted(rtc.where, monoMs(), EDGE_GPS_REFRESH_S)) setGps(false);
  }
  return r;
}

// ---- radio -----------------------------------------------------------------------

static void onDownlink(const proto::Frame& f, const RxInfo&) {
  if (inbox_count < kInboxSize) {
    inbox[inbox_count++] = f;
  } else {
    downlinks_dropped++;
  }
}

static bool startRadio() {
  edge_board::setRadioRail(true);
  if (!radio_init()) return false;
  fast_rng.begin(radio_driver.getRngSeed());
  randomSeed(radio_driver.getRngSeed());
  radio_driver.setParams(LORA_FREQ, LORA_BW, LORA_SF, LORA_CR);
  radio_driver.setTxPower(SOLARIS_TX_POWER_DBM);

  uint8_t key[16];
  if (!parseHexKey(SOLARIS_CHANNEL_KEY_HEX, key)) return false;

  // The identity is created once, from radio noise, and kept in NVS; the
  // device_id is derived from its public key (data-model.md, T026).
  mesh::LocalIdentity identity = loadOrCreateIdentity(prefs, radio_new_identity);
  device_id = deviceIdFromPublicKey(identity.pub_key);

  comm = new MeshCoreComm(radio_driver, ms_clock, fast_rng, rtc_clock, packet_pool, tables, device_id,
                          edgeMeshConfig(config));
  comm->self_id = identity;
  comm->setChannelKey(key);  // forwarding stays off: an Edge never forwards (FR-008)
  comm->setFirmwareVersion(kFwMajor, kFwMinor, kFwPatch);
  comm->setSequence(rtc.epoch, rtc.seq);
  comm->epoch_saver = storeEpoch;
  comm->begin();
  comm->onDelivery(onDelivery);
  comm->onReceive(onDownlink);
  return true;
}

static bool radioIdle() { return packet_pool.getOutboundTotal() == 0 && radio_driver.isInRecvMode(); }

// ---- CONFIG_UPDATE and COMMAND (lib/solaris_edge downlink.h) ------------------------

// from_radio: false for the serial stand-ins, which get no ERROR frame.
static void processDownlink(const proto::Frame& f, bool from_radio) {
  uint32_t gw_seq_before = rtc.last_gw_seq;
  DownlinkOutcome o = handleDownlink(f, config, rtc.last_gw_seq);
  if (rtc.last_gw_seq != gw_seq_before) edge_store::saveGwSeq(prefs, rtc.last_gw_seq);

  bool saved = false;
  if (o.actions & ACT_SAVE_CONFIG) {
    saved = edge_store::saveConfig(prefs, config);
    config_from_nvs = saved;
    if (comm != NULL) comm->config() = edgeMeshConfig(config);  // retry_limit, ack_policy
  }
  bool error_sent = false;
  if (o.reply_error && from_radio && comm != NULL) {
    error_sent = sendError(*comm, o.error) >= 0;
    wait_for_ack = wait_for_ack || error_sent;
  }
  pending_actions |= (uint8_t)(o.actions & ~ACT_SAVE_CONFIG);

  bool is_cmd = f.header.msg_type == proto::MSG_COMMAND;
  Serial.printf(
      "{\"event\":\"downlink\",\"source\":\"%s\",\"type\":\"%s\",\"msg_id\":%u,\"cmd\":\"%s\","
      "\"gw_seq\":%lu,\"result\":\"%s\",\"error\":%u,\"detail\":%u,\"error_sent\":%s,"
      "\"config_version\":%u,\"saved\":%s}\n",
      from_radio ? "radio" : "serial",
      is_cmd ? "command" : (f.header.msg_type == proto::MSG_CONFIG_UPDATE ? "config_update" : "other"),
      f.header.msg_id,
      is_cmd ? commandName(f.body.command.cmd) : "", (unsigned long)(is_cmd ? f.body.command.gw_seq : 0),
      downlinkResultName(o.result), o.reply_error ? o.error.code : 0, o.reply_error ? o.error.detail : 0,
      error_sent ? "true" : "false", config.config_version, saved ? "true" : "false");
}

// REPORT_NOW: fresh readings, plus battery and device status.
static void reportNow() {
  if (comm == NULL) return;
  BatteryReading battery = edge_board::readBattery();
  rtc.low_battery = updateLowBattery(rtc.low_battery, battery, config);
  SensorReport report = readSensors(NULL);
  WakePlan plan = planReportNow(config, report, rtc.outside_mask);
  rtc.outside_mask = plan.outside_mask;
  SendResult sent =
      sendWake(*comm, plan, report, battery, rtc.low_battery, deviceInfo(), EDGE_MAX_SENSORS_PER_FRAME);
  wait_for_ack = wait_for_ack || plan.alert;
  Serial.printf("{\"event\":\"report_now\",\"sent\":%u,\"refused\":%u,\"alert\":%s}\n", sent.sent,
                sent.refused, plan.alert ? "true" : "false");
}

// Handles what arrived and carries out what can run now. REBOOT and
// FACTORY_RESET wait for restartIfAsked(), once the radio is idle.
static void serviceDownlinks() {
  for (size_t i = 0; i < inbox_count; i++) {
    downlinks++;
    processDownlink(inbox[i], true);
  }
  inbox_count = 0;

  if (pending_actions & ACT_REPORT_NOW) {
    pending_actions &= (uint8_t)~ACT_REPORT_NOW;
    reportNow();
  }
  if (pending_actions & ACT_IDENTIFY) {
    pending_actions &= (uint8_t)~ACT_IDENTIFY;
    edge_board::setIdentifyLed(true);
    identify_on = true;
    identify_until = millis() + kIdentifyMs;
  }
  if (identify_on && (int32_t)(millis() - identify_until) >= 0) {
    edge_board::setIdentifyLed(false);
    identify_on = false;
  }
}

// After REBOOT or FACTORY_RESET: restart now. The next boot is a cold boot (new
// epoch, DEVICE_STATUS with the reset reason).
static void restartIfAsked() {
  if (!(pending_actions & (ACT_REBOOT | ACT_FACTORY_RESET))) return;
  bool factory = (pending_actions & ACT_FACTORY_RESET) != 0;
  if (factory) edge_store::eraseConfig(prefs);  // identity and gw_seq stay, see downlink.h
  Serial.printf("{\"event\":\"restart\",\"reason\":\"%s\"}\n", factory ? "factory_reset" : "reboot");
  Serial.flush();
  edge_board::setIdentifyLed(false);
  prefs.end();
  esp_restart();
}

// Runs the mesh until this wake-up's frames have left, then for the RX window.
// Every frame sent meanwhile (an ACK to a downlink, an ERROR, a REPORT_NOW)
// starts the window again, within kMaxRadioMs. Returns the time spent, in ms.
static uint32_t runRxWindow() {
  uint32_t start = millis();
  bool tx_done = false;
  uint32_t tx_done_at = 0;
  while (millis() - start < kMaxRadioMs) {
    comm->loop();
    serviceDownlinks();
    uint32_t now = millis();
    if (!radioIdle()) {
      tx_done = false;
    } else if (!tx_done) {
      tx_done = true;
      tx_done_at = now;
    }
    if (tx_done && now - tx_done_at >= config.rx_window_ms) {
      bool ack_waiting = wait_for_ack && comm->pendingCount() > 0 && now - start < kAckWaitMs;
      if (!ack_waiting && !identify_on) break;
    }
    delay(1);
  }
  rtc.seq = comm->nextSeq();
  rtc.epoch = comm->epoch();

  // What this window saw of the link, for the next NETWORK_STATUS.
  const LinkStats& s = comm->stats();
  const NeighborTable::GatewayLink& gw = comm->neighbors().gatewayLink();
  WakeLink w;
  w.tx_retries = s.tx_retries - counted_retries;
  w.delivery_failures = s.delivery_failures - counted_failures;
  w.gateway_heard = gw.heard && (int32_t)(gw.last_ms - start) >= 0;
  w.hops = gw.hops;
  w.rssi_dbm = gw.rssi_dbm;
  w.snr_db = gw.snr_db;
  w.neighbor_count = comm->neighbors().count(millis(), kNeighborWindowMs);
  recordWakeLink(rtc.link, w);
  counted_retries = s.tx_retries;
  counted_failures = s.delivery_failures;
  return millis() - start;
}

// ---- one wake-up -----------------------------------------------------------------

static void printReading(const SensorReport& r, const BatteryReading& b, const WakePlan& plan,
                         const SendResult& sent, size_t sensors_found, uint32_t radio_ms,
                         uint32_t awake_ms, const FaultReport& faults, bool network_sent,
                         const LocateResult& loc, bool location_sent, const TagSendResult& tag_sent) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_SENSOR_DATA);
  f.header.device_id = device_id;
  f.header.status = r.status;
  f.header.battery_mv = b.mv;
  f.body.sensor = r.data;
  if (proto::frameToJson(f, json, sizeof(json)) < 0) json[0] = 0;

  // The tags this scan heard, "id:rssi", first 8 (SCRUM-43: which phone was heard).
  char heard[8 * 16 + 1];
  size_t hl = 0;
  heard[0] = 0;
  for (uint8_t i = 0; i < tags.count() && i < 8; i++) {
    hl += snprintf(heard + hl, sizeof(heard) - hl, "%s\"%08lx:%d\"", i ? "," : "",
                   (unsigned long)tags.at(i).tag_id, (int)tags.at(i).rssi);
  }

  Serial.printf(
      "{\"event\":\"wake\",\"wake\":%lu,\"awake_ms\":%lu,\"radio_ms\":%lu,\"battery\":{\"present\":%s,"
      "\"mv\":%u,\"percent\":%u,\"charging\":%s,\"low\":%s},\"sensors_found\":%u,\"failed\":%u,"
      "\"out_of_range\":%u,\"sent\":{\"sensor_data\":%s,\"alert\":%s,\"battery\":%s,"
      "\"device\":%s,\"heartbeat\":%s,\"network\":%s,\"errors\":%u,\"ok\":%u,\"refused\":%u},"
      "\"delivered\":%lu,\"delivery_failed\":%lu,\"downlinks\":%lu,"
      "\"gps\":{\"on\":%s,\"sentences\":%lu,\"fix_now\":%s,\"fix_age_s\":%u,\"satellites\":%u,"
      "\"ttff_s\":%lu},\"ble\":{\"scan_ms\":%lu,\"adverts\":%lu,\"tags\":%u,\"dropped\":%lu,\"heard\":[%s]},"
      "\"location\":%s,\"tag_frames\":%u,\"tags_sent\":%u,\"imu\":\"%s\",\"stack_free\":%lu,"
      "\"heap_min\":%lu,\"reading\":%s}\n",
      (unsigned long)rtc.wake_count, (unsigned long)awake_ms, (unsigned long)radio_ms,
      b.present ? "true" : "false", b.mv, b.percent, b.charging ? "true" : "false",
      rtc.low_battery ? "true" : "false", (unsigned)sensors_found, r.failed, r.out_of_range,
      plan.sensor_data ? "true" : "false", plan.alert ? "true" : "false",
      plan.battery_status ? "true" : "false", plan.device_status ? "true" : "false",
      plan.heartbeat ? "true" : "false", network_sent ? "true" : "false", faults.count, sent.sent,
      sent.refused, (unsigned long)delivered,
      (unsigned long)delivery_failed, (unsigned long)downlinks, loc.gps_on ? "true" : "false",
      (unsigned long)loc.sentences, loc.fix_now ? "true" : "false", fixAgeS(rtc.where, monoMs()),
      rtc.where.satellites, (unsigned long)rtc.ttff_s, (unsigned long)loc.scan_ms, (unsigned long)loc.adverts,
      tags.count(), (unsigned long)tags.dropped(), heard, location_sent ? "true" : "false", tag_sent.frames,
      tag_sent.tags, EDGE_ALL_SENSORS ? imu.bus() : "off", (unsigned long)uxTaskGetStackHighWaterMark(NULL),
      (unsigned long)ESP.getMinFreeHeap(),
      json[0] ? json : "null");
}

// One wake-up. Returns how long to sleep.
static uint64_t wakeCycle() {
  uint32_t started = millis();
  rtc.wake_count++;

  // Health
  BatteryReading battery = edge_board::readBattery();
  rtc.low_battery = updateLowBattery(rtc.low_battery, battery, config);

  // Read
  phase(PHASE_SENSORS);
  size_t found = 0;
  SensorReport report = readSensors(&found);

  // Thresholds. A config change can reorder thresholds, so its mask starts fresh.
  if (rtc.mask_version != config.config_version) {
    rtc.outside_mask = 0;
    rtc.mask_version = config.config_version;
  }
  WakeContext ctx;
  ctx.cold_boot = cold_boot && rtc.wake_count == 1;
  ctx.wake_count = rtc.wake_count;
  ctx.prev_outside_mask = rtc.outside_mask;
  WakePlan plan = planWake(config, report, ctx);
  rtc.outside_mask = plan.outside_mask;

  // Locate: GPS fix and BLE tags (spec 004)
  phase(PHASE_LOCATE);
  LocateResult loc = locate();

  // TX (with diagnostics) and RX window. Faults are checked only when they can
  // be sent, so none is marked "reported" without going out.
  SendResult sent = {0, 0};
  FaultReport faults;
  memset(&faults, 0, sizeof(faults));
  bool network_sent = false;
  bool location_sent = false;
  TagSendResult tag_sent = {0, 0, 0};
  uint32_t radio_ms = 0;
  if (radio_ok) {
    phase(PHASE_TX);
    HealthInput health;
    health.cold_boot = ctx.cold_boot;
    health.reset = resetKind();
    health.pmu_ok = pmu_ok;
    health.sensors_expected = (uint8_t)sensor_mgr.driverCount();
    health.sensors_found = (uint8_t)found;
    faults = checkFaults(health, report, rtc.faults);

    sent = sendWake(*comm, plan, report, battery, rtc.low_battery, deviceInfo(), EDGE_MAX_SENSORS_PER_FRAME);
    if (networkStatusDue(plan, rtc.link)) {
      network_sent = sendNetworkStatus(*comm, rtc.link) >= 0;
      network_sent ? sent.sent++ : sent.refused++;
    }
    uint8_t errors_sent = sendFaultErrors(*comm, faults);
    sent.sent += errors_sent;
    sent.refused += (uint8_t)(faults.count - errors_sent);
    LocationSend l = sendLocation(*comm, rtc.where, monoMs());
    location_sent = l == LOCATION_SENT;
    if (l != LOCATION_NO_FIX) location_sent ? sent.sent++ : sent.refused++;
    tag_sent = sendTagReports(*comm, tags, rtc.where, monoMs(), millis(), SOLARIS_MAX_TAGS_PER_FRAME);
    sent.sent += tag_sent.frames;
    sent.refused += tag_sent.refused;
    wait_for_ack = plan.alert || errors_sent > 0;
    phase(PHASE_RX);
    radio_ms = runRxWindow();
  }

  uint32_t awake_ms = millis() - started;
  printReading(report, battery, plan, sent, found, radio_ms, awake_ms, faults, network_sent, loc,
               location_sent, tag_sent);
  if (EDGE_INTERVAL_S > 0) {
    NodeConfig fixed = config;  // field demo: the build's interval, not the stored one
    fixed.report_interval_s = EDGE_INTERVAL_S;
    return sleepTimeUs(fixed, rtc.low_battery, awake_ms);
  }
  return sleepTimeUs(config, rtc.low_battery, awake_ms);
}

// ---- serial commands (bench mode) --------------------------------------------

// "sensors": a fresh reading of every driver now, without sending it. To check
// each chip on the bench before a demo: a null value is a sensor that failed.
static void printSensors() {
  size_t found = 0;
  SensorReport r = readSensors(&found);
  proto::Frame f;
  proto::initFrame(f, proto::MSG_SENSOR_DATA);
  f.header.device_id = device_id;
  f.header.status = r.status;
  f.body.sensor = r.data;
  if (proto::frameToJson(f, json, sizeof(json)) < 0) json[0] = 0;
  Serial.printf(
      "{\"event\":\"sensors\",\"drivers\":%u,\"found\":%u,\"records\":%u,\"failed\":%u,"
      "\"out_of_range\":%u,\"dropped\":%u,\"imu\":{\"bus\":\"%s\",\"who_am_i\":{\"spi0\":\"0x%02x\","
      "\"spi3\":\"0x%02x\",\"i2c_6b\":\"0x%02x\",\"i2c_6a\":\"0x%02x\"}},\"reading\":%s}\n",
      (unsigned)sensor_mgr.driverCount(), (unsigned)found, r.data.count, r.failed, r.out_of_range, r.dropped,
      EDGE_ALL_SENSORS ? imu.bus() : "off", imu.probe()[0], imu.probe()[1], imu.probe()[2], imu.probe()[3],
      json[0] ? json : "null");
}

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
    if (comm != NULL) comm->config() = edgeMeshConfig(config);  // retry_limit, ack_policy
  }
  Serial.printf("{\"event\":\"config\",\"result\":\"%s\",\"field\":\"%s\",\"version\":%u,\"saved\":%s}\n",
                configUpdateResultName(o.result), configFieldName(o.field), config.config_version,
                saved ? "true" : "false");
}

// "cmd <name> [gw_seq]": a COMMAND built here, run through the same code as one
// received by radio.
static void runSerialCommand(const char* args) {
  char name[24];
  unsigned long gw_seq = (unsigned long)rtc.last_gw_seq + 1;
  int n = sscanf(args, "%23s %lu", name, &gw_seq);
  if (n < 1) {
    Serial.println("{\"event\":\"downlink\",\"result\":\"bad_command\"}");
    return;
  }
  static const uint8_t kCodes[] = {proto::CMD_REPORT_NOW, proto::CMD_REBOOT, proto::CMD_IDENTIFY,
                                   proto::CMD_OTA_BEGIN, proto::CMD_FACTORY_RESET};
  int code = -1;
  for (size_t i = 0; i < sizeof(kCodes); i++) {
    if (strcmp(name, commandName(kCodes[i])) == 0) code = kCodes[i];
  }
  if (code < 0) {
    uint8_t b;
    if (parseHex(name, &b, 1) != 1) {
      Serial.printf("{\"event\":\"downlink\",\"result\":\"bad_command\",\"cmd\":\"%s\"}\n", name);
      return;
    }
    code = b;
  }
  proto::Frame f;
  proto::initFrame(f, proto::MSG_COMMAND);
  f.header.device_id = device_id;
  f.body.command.gw_seq = (uint32_t)gw_seq;
  f.body.command.cmd = (uint8_t)code;
  processDownlink(f, false);
}

static void handleCommand(const char* cmd) {
  if (strcmp(cmd, "cfg") == 0) {
    printConfig("config");
  } else if (strcmp(cmd, "cfg reset") == 0) {
    edge_store::eraseConfig(prefs);
    config = defaultNodeConfig();
    config_from_nvs = false;
    if (comm != NULL) comm->config() = edgeMeshConfig(config);
    printConfig("config");
  } else if (strncmp(cmd, "cfg ", 4) == 0) {
    applyConfigCommand(cmd + 4);
  } else if (strncmp(cmd, "cmd ", 4) == 0) {
    runSerialCommand(cmd + 4);
  } else if (strcmp(cmd, "status") == 0) {
    printStatus();
  } else if (strcmp(cmd, "sensors") == 0) {
    printSensors();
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
    rtc.mono_base_ms += millis() + sleep_us / 1000;  // the next boot's millis() starts at 0
    phase(PHASE_SLEEP);
    edge_board::deepSleep(sleep_us);  // radio and sensor rails off; does not return
  }
  Serial.printf("{\"event\":\"bench\",\"would_sleep_s\":%lu,\"next_in_s\":%lu}\n", sleep_s,
                (unsigned long)(kBenchIntervalMs / 1000));
}

void setup() {
  Serial.begin(115200);
  prefs.begin("solaris", false);

  // Where the last run was when it crashed, before this boot overwrites it.
  const char* crash_in = NULL;
  if (resetKind() == RESET_CRASH) {
    crash_in = crumb.magic == kCrumbMagic && crumb.phase < sizeof(kPhaseNames) / sizeof(kPhaseNames[0])
                   ? kPhaseNames[crumb.phase]
                   : "unknown";
  }
  uint32_t crash_wake = crumb.magic == kCrumbMagic ? crumb.wake : 0;

  cold_boot = esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_UNDEFINED;
  if (cold_boot || rtc.magic != kRtcMagic) {
    cold_boot = true;
    memset(&rtc, 0, sizeof(rtc));
    rtc.magic = kRtcMagic;
    rtc.epoch = nextBootEpoch(prefs);  // Mesh helper: NVS boot counter, +1 per cold boot
    rtc.last_gw_seq = edge_store::loadGwSeq(prefs);
  }

  config = edge_store::loadConfig(prefs, config_from_nvs);

  phase(PHASE_SETUP);
  pmu_ok = edge_board::beginPower();
  // GPS first, and never switched off by a reboot: a crash or a reset must not
  // throw away its orbit data, and it needs every second it can get for a fix
  // (SCRUM-42). EDGE_GPS_REFRESH_S may switch it off later, in locate().
  if (EDGE_GPS) {
    bool was_on = rtc.gps_on;
    edge_board::setGpsPower(true);  // (re)asserts the rail and enable pin; harmless if on
    rtc.gps_on = true;
    if (!was_on) rtc.gps_on_mono = monoMs();  // first-fix time counts from here
    edge_gps::begin();
    if (!was_on) edge_gps::configure();
  }
  if (EDGE_ALL_SENSORS) edge_board::setSensorRails(true);  // demo: the IMU's supply (SCRUM-41)
  tag_filter = anyTag();
  bool filter_ok = setUuidFilter(tag_filter, EDGE_TAG_UUID) && setNamespaceFilter(tag_filter, EDGE_TAG_NAMESPACE);
  radio_ok = startRadio();
  if (!radio_ok) device_id = deriveDeviceId();  // interim ID, so the log still names the board
  sensor_mgr.add(&bme280);
  if (EDGE_ALL_SENSORS) {
    bme280.setAltitude(true, (float)EDGE_SEA_LEVEL_HPA);
    sensor_mgr.add(&board_sensor);
    sensor_mgr.add(&imu);
    sensor_mgr.add(&magnetometer);
  }

  if (cold_boot) {
    delay(1500);  // give USB serial time to connect, so the boot line is not lost
    Serial.printf(
        "{\"event\":\"boot\",\"role\":\"edge\",\"fw\":\"%u.%u.%u\",\"device_id\":\"%08lx\","
        "\"epoch\":%u,\"reset_reason\":%d,\"pmu\":%s,\"radio\":%s,\"freq_mhz\":%.3f,\"usb\":%s,"
        "\"gps\":%s,\"gps_refresh_s\":%u,\"ble_scan_ms\":%u,\"tag_filter\":%s,\"max_tags_per_frame\":%u,"
        "\"all_sensors\":%s,\"interval_s\":%lu,\"max_sensors_per_frame\":%u,\"crash_in\":%s%s%s,"
        "\"crash_wake\":%lu}\n",
        kFwMajor, kFwMinor, kFwPatch, (unsigned long)device_id, rtc.epoch, (int)esp_reset_reason(),
        pmu_ok ? "true" : "false", radio_ok ? "true" : "false", (double)LORA_FREQ,
        edge_board::usbPowered() ? "true" : "false", EDGE_GPS ? "true" : "false",
        (unsigned)EDGE_GPS_REFRESH_S, (unsigned)EDGE_BLE_SCAN_MS,
        filter_ok ? ((tag_filter.match_uuid || tag_filter.match_namespace) ? "\"on\"" : "\"any\"")
                  : "\"invalid, any\"",
        (unsigned)SOLARIS_MAX_TAGS_PER_FRAME, EDGE_ALL_SENSORS ? "true" : "false",
        (unsigned long)(EDGE_INTERVAL_S > 0 ? EDGE_INTERVAL_S : config.report_interval_s),
        (unsigned)EDGE_MAX_SENSORS_PER_FRAME, crash_in ? "\"" : "", crash_in ? crash_in : "null",
        crash_in ? "\"" : "", (unsigned long)(crash_in ? crash_wake : 0));
    printConfig("config");
  }

  uint64_t sleep_us = wakeCycle();
  restartIfAsked();
  sleepOrStayOnBench(sleep_us);
}

// Only reached in bench mode (USB plugged in): the radio stays on, so the mesh
// keeps running between wake-ups and downlinks are handled as they come.
void loop() {
  phase(PHASE_BENCH);
  uint32_t until = millis() + kBenchIntervalMs;
  while ((int32_t)(millis() - until) < 0) {
    if (comm != NULL) comm->loop();
    if (rtc.gps_on) edge_gps::poll();
    pollSerial();
    serviceDownlinks();
    if (comm == NULL || radioIdle()) restartIfAsked();
    delay(1);
  }
  uint64_t sleep_us = wakeCycle();
  restartIfAsked();
  sleepOrStayOnBench(sleep_us);
}
