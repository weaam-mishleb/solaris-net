// Solaris Net Mesh-layer test firmware for LilyGO T-Beam Supreme (SX1262, 433 MHz).
//
// Two roles, chosen at build time (platformio.ini):
//   node (env mesh_test_node) - Edge stand-in: HEARTBEAT, BATTERY_STATUS (ACKed),
//                               NETWORK_STATUS and a DEVICE_STATUS at boot.
//   sink (env mesh_test_sink) - Gateway stand-in (ROLE_GATEWAY): ACKs uplinks and
//                               prints every frame as one JSON line on USB serial,
//                               which is the radio half of a PC-side gateway.
// Neither is the real Edge or Gateway firmware; those are Oshri's and Yair's.
//
// Serial commands (115200): id, status, send, time <unix seconds>
#include <Arduino.h>
#include <Mesh.h>
#include <Preferences.h>
#include <Utils.h>
#include <esp_system.h>
#include <helpers/ArduinoHelpers.h>
#include <helpers/SimpleMeshTables.h>
#include <helpers/StaticPoolPacketManager.h>
#include <target.h>

#include "solaris/device_setup.h"
#include "solaris/frame_json.h"
#include "solaris/meshcore_comm.h"
#include "solaris/solaris_config.h"

using namespace solaris;
using namespace solaris::proto;

#if defined(SOLARIS_ROLE_SINK)
static const bool kIsSink = true;
static const char* kRoleName = "sink";
#else
static const bool kIsSink = false;
static const char* kRoleName = "node";
#endif

static StdRNG fast_rng;
static SimpleMeshTables tables;
static ArduinoMillis ms_clock;
static StaticPoolPacketManager packet_pool(16);
static Preferences prefs;
static MeshCoreComm* comm = NULL;

static uint32_t next_heartbeat_at, next_battery_at, next_netstat_at, next_display_at;
static uint32_t next_location_at, next_tags_at;
static char json[kJsonMaxSize];
static char line[96];
static size_t line_len = 0;

static void halt(const char* why) {
  while (true) {
    Serial.printf("{\"event\":\"fatal\",\"reason\":\"%s\"}\n", why);
    delay(2000);
  }
}

static void storeEpoch(uint16_t epoch) { saveEpoch(prefs, epoch); }

static uint32_t jittered(uint32_t seconds) {
  uint32_t base = seconds * 1000;
  return base + (uint32_t)random(0, (long)(base * SOLARIS_INTERVAL_JITTER_PCT / 100) + 1);
}

// Rough Li-ion estimate for the test only; the Edge power manager should use
// the AXP2101 fuel gauge.
static uint8_t batteryPercent(uint16_t mv) {
  if (mv <= 3300) return 0;
  if (mv >= 4200) return 100;
  return (uint8_t)((mv - 3300) * 100 / 900);
}

static void refreshNodeState() {
  uint16_t mv = board.getBattMilliVolts();
  uint8_t status = 0;
  if (mv != 0 && mv < SOLARIS_LOW_BATT_MV) status |= kStatusLowBattery;
  if (rtc_clock.getCurrentTime() < 1700000000) status |= kStatusClockUnsynced;
  comm->setNodeState(status, mv);
}

static void printStats() {
  const LinkStats& s = comm->stats();
  Serial.printf(
      "{\"event\":\"stats\",\"device_id\":\"%08lx\",\"role\":\"%s\",\"epoch\":%u,\"uptime_s\":%lu,\"tx\":%lu,"
      "\"retries\":%lu,\"tx_errors\":%lu,\"rx\":%lu,\"duplicates\":%lu,\"missing\":%lu,\"late\":%lu,"
      "\"malformed\":%lu,\"auth_fail\":%lu,\"not_for_me\":%lu,\"acks_sent\":%lu,\"acks_rx\":%lu,"
      "\"delivered\":%lu,\"failed\":%lu,\"pending\":%u,\"last_rssi\":%.1f,\"last_snr\":%.2f,\"last_hops\":%u}\n",
      (unsigned long)comm->deviceId(), kRoleName, (unsigned)comm->epoch(), (unsigned long)(millis() / 1000),
      (unsigned long)s.tx_frames, (unsigned long)s.tx_retries, (unsigned long)s.tx_errors,
      (unsigned long)s.rx_frames, (unsigned long)s.rx_duplicates, (unsigned long)s.rx_missing,
      (unsigned long)s.rx_late, (unsigned long)s.rx_malformed, (unsigned long)s.rx_auth_fail,
      (unsigned long)s.rx_not_for_me, (unsigned long)s.acks_sent, (unsigned long)s.acks_received,
      (unsigned long)s.delivered, (unsigned long)s.delivery_failures, (unsigned)comm->pendingCount(),
      (double)s.last_rssi_dbm, (double)s.last_snr_db, (unsigned)s.last_hops);
}

static void reportSend(Frame& f, int32_t result) {
  if (result < 0) {
    Serial.printf("{\"event\":\"tx_error\",\"type\":\"%s\",\"error\":\"%s\"}\n", msgTypeName(f.header.msg_type),
                  resultName(result));
  } else {
    Serial.printf("{\"event\":\"tx\",\"type\":\"%s\",\"msg_id\":%ld,\"epoch\":%u,\"seq\":%u,\"ack_req\":%s}\n",
                  msgTypeName(f.header.msg_type), (long)result, (unsigned)f.header.epoch, (unsigned)f.header.seq,
                  f.header.ack_req ? "true" : "false");
  }
}

static void sendHeartbeat() {
  refreshNodeState();
  Frame f;
  initFrame(f, MSG_HEARTBEAT);
  reportSend(f, comm->send(f));
}

static void sendBattery() {
  refreshNodeState();
  Frame f;
  initFrame(f, MSG_BATTERY_STATUS);
  f.body.battery.pct = batteryPercent(board.getBattMilliVolts());
  f.body.battery.charging = 0;  // AXP2101 charge state: Edge power manager
  f.body.battery.solar_mv = 0;
  // Reliable on purpose: the two-board test checks the ACK path.
  reportSend(f, comm->send(f, SendOptions::reliable()));
}

static void sendNetworkStatus() {
  refreshNodeState();
  const LinkStats& s = comm->stats();
  // Link to the Gateway, from its last frame (usually our last ACK).
  const NeighborTable::GatewayLink& gw = comm->neighbors().gatewayLink();
  Frame f;
  initFrame(f, MSG_NETWORK_STATUS);
  f.body.network.hops = gw.hops;
  f.body.network.rssi = (int8_t)gw.rssi_dbm;
  f.body.network.snr_q4 = (int8_t)(gw.snr_db * 4);
  f.body.network.neighbor_count = comm->neighbors().count(millis(), SOLARIS_NEIGHBOR_WINDOW_S * 1000UL);
  f.body.network.tx_retries = (uint16_t)s.tx_retries;
  f.body.network.tx_drops = (uint16_t)s.delivery_failures;
  reportSend(f, comm->send(f));
}

static void sendDeviceStatus() {
  refreshNodeState();
  Frame f;
  initFrame(f, MSG_DEVICE_STATUS);
  f.body.device.reset_reason = (uint8_t)esp_reset_reason();
  f.body.device.uptime_s = millis() / 1000;
  f.body.device.free_heap = ESP.getFreeHeap();
  f.body.device.state = 0;
  reportSend(f, comm->send(f));
}

// Bench test (spec 004): a fixed position, not a GPS fix. "test":true in the
// log line keeps it from being mistaken for a real one.
static const uint8_t kTestSatellites = 4;

static void sendLocation() {
  refreshNodeState();
  Frame f;
  initFrame(f, MSG_LOCATION);
  f.body.location.lat_e7 = SOLARIS_TEST_LAT_E7;
  f.body.location.lon_e7 = SOLARIS_TEST_LON_E7;
  f.body.location.alt_m = 0;
  f.body.location.satellites = kTestSatellites;
  f.body.location.fix_age_s = 0;
  Serial.println("{\"event\":\"test_location\",\"test\":true}");
  reportSend(f, comm->send(f));
}

// Made-up tags 7e570000, 7e570001, ...: the first heard strongest, just now.
static void sendTags(uint8_t count) {
  if (count > kMaxTagRecords) count = kMaxTagRecords;
  if (count > SOLARIS_MAX_TAGS_PER_FRAME) count = SOLARIS_MAX_TAGS_PER_FRAME;
  refreshNodeState();
  Frame f;
  initFrame(f, MSG_TAG_REPORT);
  f.body.tags.lat_e7 = SOLARIS_TEST_LAT_E7;
  f.body.tags.lon_e7 = SOLARIS_TEST_LON_E7;
  f.body.tags.fix_age_s = 0;
  f.body.tags.count = count;
  for (uint8_t i = 0; i < count; i++) {
    f.body.tags.tags[i].tag_id = 0x7E570000u + i;
    f.body.tags.tags[i].rssi = (int8_t)(-50 - 3 * i);
    f.body.tags.tags[i].age_s = i;
  }
  Serial.printf("{\"event\":\"test_tags\",\"test\":true,\"count\":%u}\n", (unsigned)count);
  reportSend(f, comm->send(f));
}

static void onFrame(const Frame& f, const RxInfo& info) {
  if (frameToJson(f, json, sizeof(json)) < 0) {
    Serial.println("{\"event\":\"rx_error\",\"error\":\"json_overflow\"}");
    return;
  }
  Serial.printf("{\"event\":\"rx\",\"rssi\":%.1f,\"snr\":%.2f,\"hops\":%u,\"rx_ms\":%lu,\"rx_unix\":%lu,\"frame\":%s}\n",
                (double)info.rssi_dbm, (double)info.snr_db, (unsigned)info.hops, (unsigned long)info.rx_millis,
                (unsigned long)info.rx_unix, json);
  // Push the whole line out now. The ESP32-S3 USB serial otherwise keeps the last partial
  // 64-byte packet until the next print (tens of seconds later), and the Gateway's reader
  // sees half a line: a TAG_REPORT line was cut this way on the 25.11 bench test.
  Serial.flush();
}

static void onDelivery(uint32_t device_id, uint16_t msg_id, bool ok) {
  Serial.printf("{\"event\":\"delivery\",\"device_id\":\"%08lx\",\"msg_id\":%u,\"ok\":%s}\n",
                (unsigned long)device_id, (unsigned)msg_id, ok ? "true" : "false");
  Serial.flush();
}

static void printId() {
  Serial.printf(
      "{\"event\":\"boot\",\"device_id\":\"%08lx\",\"role\":\"%s\",\"epoch\":%u,\"fw\":\"%d.%d.%d\","
      "\"freq_mhz\":%.3f,\"bw_khz\":%.1f,\"sf\":%d,\"cr\":%d,\"tx_dbm\":%d,\"battery_mv\":%u}\n",
      (unsigned long)comm->deviceId(), kRoleName, (unsigned)comm->epoch(), SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR,
      SOLARIS_FW_PATCH, (double)LORA_FREQ, (double)LORA_BW, LORA_SF, LORA_CR, SOLARIS_TX_POWER_DBM,
      (unsigned)board.getBattMilliVolts());
}

static void handleCommand(const char* cmd) {
  if (strcmp(cmd, "status") == 0) {
    printStats();
  } else if (strcmp(cmd, "id") == 0) {
    printId();
  } else if (strcmp(cmd, "send") == 0 && !kIsSink) {
    sendBattery();
  } else if (strcmp(cmd, "loc") == 0 && !kIsSink) {
    sendLocation();
  } else if (strncmp(cmd, "tags", 4) == 0 && !kIsSink) {
    // "tags" sends SOLARIS_TEST_TAG_COUNT tags, "tags 22" a full frame.
    int n = cmd[4] == ' ' ? atoi(cmd + 5) : SOLARIS_TEST_TAG_COUNT;
    sendTags((uint8_t)(n < 0 ? 0 : (n > 255 ? 255 : n)));
  } else if (strncmp(cmd, "time ", 5) == 0) {
    // Set the clock (e.g. from the PC on the sink); its ACKs then carry gw_time.
    uint32_t t = (uint32_t)strtoul(cmd + 5, NULL, 10);
    rtc_clock.setCurrentTime(t);
    Serial.printf("{\"event\":\"time\",\"unix\":%lu}\n", (unsigned long)rtc_clock.getCurrentTime());
  } else if (cmd[0] != 0) {
    Serial.println(
        "{\"event\":\"help\",\"commands\":[\"id\",\"status\",\"send\",\"loc\",\"tags [n]\",\"time <unix>\"]}");
  }
}

static void readSerial() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      line[line_len] = 0;
      handleCommand(line);
      line_len = 0;
    } else if (line_len + 1 < sizeof(line)) {
      line[line_len++] = c;
    }
  }
}

#ifdef DISPLAY_CLASS
static bool display_ok = false;

static void updateDisplay() {
  if (!display_ok) return;
  const LinkStats& s = comm->stats();
  char buf[32];
  display.startFrame();
  display.setTextSize(1);
  snprintf(buf, sizeof(buf), "Solaris %s %08lx", kRoleName, (unsigned long)comm->deviceId());
  display.setCursor(0, 0);
  display.print(buf);
  snprintf(buf, sizeof(buf), "%.3fMHz %ddBm", (double)LORA_FREQ, SOLARIS_TX_POWER_DBM);
  display.setCursor(0, 12);
  display.print(buf);
  snprintf(buf, sizeof(buf), "tx %lu ok %lu fail %lu", (unsigned long)s.tx_frames, (unsigned long)s.delivered,
           (unsigned long)s.delivery_failures);
  display.setCursor(0, 24);
  display.print(buf);
  snprintf(buf, sizeof(buf), "rx %lu miss %lu dup %lu", (unsigned long)s.rx_frames, (unsigned long)s.rx_missing,
           (unsigned long)s.rx_duplicates);
  display.setCursor(0, 36);
  display.print(buf);
  snprintf(buf, sizeof(buf), "rssi %.0f snr %.1f h%u", (double)s.last_rssi_dbm, (double)s.last_snr_db,
           (unsigned)s.last_hops);
  display.setCursor(0, 48);
  display.print(buf);
  display.endFrame();
}
#endif

void setup() {
  Serial.begin(115200);
  delay(1500);  // let USB CDC enumerate so the boot line is not lost

  board.begin();
#ifdef DISPLAY_CLASS
  display_ok = display.begin();
#endif
  prefs.begin("solaris", false);

  if (!radio_init()) halt("radio_init_failed");
  fast_rng.begin(radio_driver.getRngSeed());
  randomSeed(radio_driver.getRngSeed());
  radio_driver.setParams(LORA_FREQ, LORA_BW, LORA_SF, LORA_CR);
  radio_driver.setTxPower(SOLARIS_TX_POWER_DBM);

  uint8_t key[16];
  if (!parseHexKey(SOLARIS_CHANNEL_KEY_HEX, key)) halt("bad_channel_key");

  MeshConfig cfg;
  cfg.role = kIsSink ? ROLE_GATEWAY : ROLE_NODE;
  comm = new MeshCoreComm(radio_driver, ms_clock, fast_rng, rtc_clock, packet_pool, tables, deriveDeviceId(), cfg);
  comm->self_id = radio_new_identity();
  comm->setChannelKey(key);
  comm->setFirmwareVersion(SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR, SOLARIS_FW_PATCH);
  comm->setSequence(nextBootEpoch(prefs), 0);
  comm->epoch_saver = storeEpoch;
  comm->begin();
  comm->onReceive(onFrame);
  comm->onDelivery(onDelivery);

  printId();

  uint32_t now = millis();
  next_display_at = now;
  next_heartbeat_at = now + jittered(5);  // first reports soon after boot
  next_battery_at = now + jittered(10);
  next_netstat_at = now + jittered(SOLARIS_NETSTAT_S);
  next_location_at = now + jittered(15);
  next_tags_at = now + jittered(20);
  if (!kIsSink) sendDeviceStatus();
}

void loop() {
  comm->loop();
  readSerial();

  uint32_t now = millis();
  if (!kIsSink) {
    if ((int32_t)(now - next_heartbeat_at) >= 0) {
      sendHeartbeat();
      next_heartbeat_at = now + jittered(SOLARIS_HEARTBEAT_S);
    }
    if ((int32_t)(now - next_battery_at) >= 0) {
      sendBattery();
      next_battery_at = now + jittered(SOLARIS_BATTERY_S);
    }
    if ((int32_t)(now - next_netstat_at) >= 0) {
      sendNetworkStatus();
      next_netstat_at = now + jittered(SOLARIS_NETSTAT_S);
    }
    if (SOLARIS_LOCATION_S > 0 && (int32_t)(now - next_location_at) >= 0) {
      sendLocation();
      next_location_at = now + jittered(SOLARIS_LOCATION_S);
    }
    if (SOLARIS_TAGS_S > 0 && (int32_t)(now - next_tags_at) >= 0) {
      sendTags(SOLARIS_TEST_TAG_COUNT);
      next_tags_at = now + jittered(SOLARIS_TAGS_S);
    }
  }
#ifdef DISPLAY_CLASS
  if ((int32_t)(now - next_display_at) >= 0) {
    updateDisplay();
    next_display_at = now + 1000;
  }
#endif
}
