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

// Round trip from the end of a transmission to its ACK (Edge question E-1).
struct RoundTrips {
  uint32_t count, last_ms, max_ms, sum_ms;
};
static RoundTrips rtt = {0, 0, 0, 0};

// Saved only when a different path is learned, so flash writes stay rare.
static void storeRoute(const RouteTable::Snapshot& snap) { prefs.putBytes("route", &snap, sizeof(snap)); }

// Hop count as text: kHopsUnknown (direct-routed, route length not known) is "?".
static const char* hopsText(uint8_t hops, char* buf, size_t cap, const char* unknown) {
  if (hops == kHopsUnknown) return unknown;
  snprintf(buf, cap, "%u", (unsigned)hops);
  return buf;
}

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
  if (comm->directRouting()) {
    const RouteTable& r = comm->route();
    const RouteTable::Stats& rs = r.stats();
    Serial.printf(
        "{\"event\":\"route\",\"mode\":\"%s\",\"hops\":%u,\"learned\":%lu,\"dropped\":%lu,"
        "\"direct_sends\":%lu,\"flood_sends\":%lu,\"probes\":%lu}\n",
        r.useDirect(millis()) ? "direct" : "flood", (unsigned)r.hopCount(), (unsigned long)rs.learned,
        (unsigned long)rs.dropped, (unsigned long)rs.direct_sends, (unsigned long)rs.flood_sends,
        (unsigned long)rs.probes);
  }
  if (rtt.count > 0) {
    Serial.printf("{\"event\":\"rtt\",\"count\":%lu,\"last_ms\":%lu,\"avg_ms\":%lu,\"max_ms\":%lu}\n",
                  (unsigned long)rtt.count, (unsigned long)rtt.last_ms, (unsigned long)(rtt.sum_ms / rtt.count),
                  (unsigned long)rtt.max_ms);
  }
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

static void onFrame(const Frame& f, const RxInfo& info) {
  if (frameToJson(f, json, sizeof(json)) < 0) {
    Serial.println("{\"event\":\"rx_error\",\"error\":\"json_overflow\"}");
    return;
  }
  char hops[8];
  Serial.printf("{\"event\":\"rx\",\"rssi\":%.1f,\"snr\":%.2f,\"hops\":%s,\"rx_ms\":%lu,\"rx_unix\":%lu,\"frame\":%s}\n",
                (double)info.rssi_dbm, (double)info.snr_db, hopsText(info.hops, hops, sizeof(hops), "null"),
                (unsigned long)info.rx_millis,
                (unsigned long)info.rx_unix, json);
}

static void onDelivery(uint32_t device_id, uint16_t msg_id, bool ok) {
  // Called while the ACK is processed, right after it came off the radio.
  uint32_t sent_at = 0;
  uint8_t attempt = 0;
  if (!ok || !comm->lastSentAt(msg_id, sent_at, attempt)) {
    Serial.printf("{\"event\":\"delivery\",\"device_id\":\"%08lx\",\"msg_id\":%u,\"ok\":%s}\n",
                  (unsigned long)device_id, (unsigned)msg_id, ok ? "true" : "false");
    return;
  }
  uint32_t ms = millis() - sent_at;
  rtt.count++;
  rtt.last_ms = ms;
  rtt.sum_ms += ms;
  if (ms > rtt.max_ms) rtt.max_ms = ms;
  // route/hops: how this node sends now (direct with n relays, or flood).
  Serial.printf(
      "{\"event\":\"delivery\",\"device_id\":\"%08lx\",\"msg_id\":%u,\"ok\":true,\"rtt_ms\":%lu,"
      "\"attempt\":%u,\"route\":\"%s\",\"hops\":%u}\n",
      (unsigned long)device_id, (unsigned)msg_id, (unsigned long)ms, (unsigned)attempt,
      comm->route().useDirect(millis()) ? "direct" : "flood", (unsigned)comm->route().hopCount());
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
  } else if (strncmp(cmd, "time ", 5) == 0) {
    // Set the clock (e.g. from the PC on the sink); its ACKs then carry gw_time.
    uint32_t t = (uint32_t)strtoul(cmd + 5, NULL, 10);
    rtc_clock.setCurrentTime(t);
    Serial.printf("{\"event\":\"time\",\"unix\":%lu}\n", (unsigned long)rtc_clock.getCurrentTime());
  } else if (cmd[0] != 0) {
    Serial.println("{\"event\":\"help\",\"commands\":[\"id\",\"status\",\"send\",\"time <unix>\"]}");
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
  // Route: "d<hops>" while sending direct, "fl" while flooding.
  char route[8] = "";
  if (comm->directRouting()) {
    if (comm->route().useDirect(millis())) {
      snprintf(route, sizeof(route), " d%u", (unsigned)comm->route().hopCount());
    } else {
      snprintf(route, sizeof(route), " fl");
    }
  }
  snprintf(buf, sizeof(buf), "%.3fMHz %ddBm%s", (double)LORA_FREQ, SOLARIS_TX_POWER_DBM, route);
  display.setCursor(0, 12);
  display.print(buf);
  snprintf(buf, sizeof(buf), "tx %lu ok %lu fail %lu", (unsigned long)s.tx_frames, (unsigned long)s.delivered,
           (unsigned long)s.delivery_failures);
  display.setCursor(0, 24);
  display.print(buf);
  if (kIsSink) {
    snprintf(buf, sizeof(buf), "rx %lu miss %lu dup %lu", (unsigned long)s.rx_frames, (unsigned long)s.rx_missing,
             (unsigned long)s.rx_duplicates);
  } else if (rtt.count > 0) {
    // A node's own rx count is downlinks only; the ACK round trip says more.
    snprintf(buf, sizeof(buf), "rtt %lu max %lums", (unsigned long)rtt.last_ms, (unsigned long)rtt.max_ms);
  } else {
    snprintf(buf, sizeof(buf), "rtt - (no ACK yet)");
  }
  display.setCursor(0, 36);
  display.print(buf);
  char hops[8];
  snprintf(buf, sizeof(buf), "rssi %.0f snr %.1f h%s", (double)s.last_rssi_dbm, (double)s.last_snr_db,
           hopsText(s.last_hops, hops, sizeof(hops), "?"));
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
  if (!kIsSink && SOLARIS_DIRECT_ROUTING) {
    RouteTable::Config rc;
    rc.confirm_ms = SOLARIS_ROUTE_CONFIRM_S * 1000UL;
    rc.probe_gap_ms = SOLARIS_ROUTE_PROBE_GAP_S * 1000UL;
    comm->setDirectRouting(true, rc);
    comm->route_saver = storeRoute;
    RouteTable::Snapshot snap;
    if (prefs.getBytes("route", &snap, sizeof(snap)) == sizeof(snap)) comm->restoreRoute(snap);
  }
  comm->begin();
  comm->onReceive(onFrame);
  comm->onDelivery(onDelivery);

  printId();

  uint32_t now = millis();
  next_display_at = now;
  next_heartbeat_at = now + jittered(5);  // first reports soon after boot
  next_battery_at = now + jittered(10);
  next_netstat_at = now + jittered(SOLARIS_NETSTAT_S);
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
  }
#ifdef DISPLAY_CLASS
  if ((int32_t)(now - next_display_at) >= 0) {
    updateDisplay();
    next_display_at = now + 1000;
  }
#endif
}
