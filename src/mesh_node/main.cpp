// Solaris Net mesh test firmware for LilyGO T-Beam Supreme (SX1262, 433 MHz).
//
// Two roles, chosen at build time (see platformio.ini):
//   node  (env tbeam_node) - reports heartbeat / battery / network status to
//                            the gateway address, battery reports need an ACK.
//   sink  (env tbeam_sink) - answers for the gateway address, ACKs, and prints
//                            every frame as one JSON line on USB serial. This
//                            is the radio half of a PC-side gateway.
//
// Serial commands (115200): help, id, status, send
#include <Arduino.h>
#include <Mesh.h>
#include <Utils.h>
#include <helpers/ArduinoHelpers.h>
#include <helpers/SimpleMeshTables.h>
#include <helpers/StaticPoolPacketManager.h>
#include <target.h>

#include "meshcore_comm.h"
#include "solaris/frame_json.h"
#include "solaris_config.h"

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

static bool parseKey(const char* hex, uint8_t out[16]) {
  if (strlen(hex) != 32) return false;
  for (int i = 0; i < 16; i++) {
    char pair[3] = {hex[2 * i], hex[2 * i + 1], 0};
    char* end = NULL;
    long v = strtol(pair, &end, 16);
    if (end != pair + 2) return false;
    out[i] = (uint8_t)v;
  }
  return true;
}

// Stable 32-bit node ID from the chip's factory MAC address.
static uint32_t deriveNodeId() {
  uint64_t mac = ESP.getEfuseMac();
  uint8_t mac_bytes[6];
  for (int i = 0; i < 6; i++) mac_bytes[i] = (uint8_t)(mac >> (8 * i));
  uint8_t h[4];
  mesh::Utils::sha256(h, sizeof(h), mac_bytes, sizeof(mac_bytes));
  uint32_t id = (uint32_t)h[0] | ((uint32_t)h[1] << 8) | ((uint32_t)h[2] << 16) | ((uint32_t)h[3] << 24);
  if (id == kDestGateway || id == kDestBroadcast) id ^= 0x5A5A5A5A;
  return id;
}

static uint32_t jittered(uint32_t seconds) {
  uint32_t base = seconds * 1000;
  return base + (uint32_t)random(0, (long)(base * SOLARIS_INTERVAL_JITTER_PCT / 100) + 1);
}

static uint16_t batteryMv() { return board.getBattMilliVolts(); }

// Rough Li-ion estimate, good enough for a dashboard bar. Oshri's power
// manager should replace this with the AXP2101 fuel gauge.
static uint8_t batteryPercent(uint16_t mv) {
  if (mv == 0) return kBatteryPercentUnknown;
  if (mv <= 3300) return 0;
  if (mv >= 4200) return 100;
  return (uint8_t)((mv - 3300) * 100 / 900);
}

static void printStats() {
  const LinkStats& s = comm->stats();
  Serial.printf(
      "{\"event\":\"stats\",\"node\":\"%08lx\",\"role\":\"%s\",\"uptime_s\":%lu,\"tx\":%lu,\"retries\":%lu,"
      "\"tx_errors\":%lu,\"rx\":%lu,\"dups\":%lu,\"invalid\":%lu,\"not_for_me\":%lu,\"acks_sent\":%lu,"
      "\"acks_rx\":%lu,\"delivered\":%lu,\"failed\":%lu,\"pending\":%u,\"last_rssi\":%.1f,\"last_snr\":%.2f,"
      "\"last_hops\":%u}\n",
      (unsigned long)comm->nodeId(), kRoleName, (unsigned long)(millis() / 1000), (unsigned long)s.tx_frames,
      (unsigned long)s.tx_retries, (unsigned long)s.tx_errors, (unsigned long)s.rx_frames,
      (unsigned long)s.rx_duplicates, (unsigned long)s.rx_invalid, (unsigned long)s.rx_not_for_me,
      (unsigned long)s.acks_sent, (unsigned long)s.acks_received, (unsigned long)s.delivered,
      (unsigned long)s.delivery_failures, (unsigned)comm->pendingCount(), (double)s.last_rssi_dbm,
      (double)s.last_snr_db, (unsigned)s.last_hops);
}

static void reportSend(const char* what, int32_t seq, bool reliable) {
  if (seq < 0) {
    Serial.printf("{\"event\":\"tx_error\",\"type\":\"%s\",\"error\":\"%s\"}\n", what, resultName(seq));
  } else {
    Serial.printf("{\"event\":\"tx\",\"type\":\"%s\",\"seq\":%ld,\"reliable\":%s}\n", what, (long)seq,
                  reliable ? "true" : "false");
  }
}

static void sendHeartbeat() {
  Frame f;
  initFrame(f, MSG_HEARTBEAT, kDestGateway);
  f.body.heartbeat.uptime_s = millis() / 1000;
  f.body.heartbeat.battery_mv = batteryMv();
  reportSend("heartbeat", comm->send(f), false);
}

static void sendBattery() {
  Frame f;
  initFrame(f, MSG_BATTERY_STATUS, kDestGateway);
  uint16_t mv = batteryMv();
  f.body.battery.battery_mv = mv;
  f.body.battery.percent = batteryPercent(mv);
  reportSend("battery_status", comm->send(f, SendOptions::reliable()), true);
}

static void sendNetworkStatus() {
  const LinkStats& s = comm->stats();
  Frame f;
  initFrame(f, MSG_NETWORK_STATUS, kDestGateway);
  f.body.network.last_rssi_dbm = (int16_t)s.last_rssi_dbm;
  f.body.network.last_snr_q4 = (int8_t)(s.last_snr_db * 4);
  f.body.network.rx_count = (uint16_t)s.rx_frames;
  f.body.network.tx_count = (uint16_t)(s.tx_frames + s.tx_retries);
  f.body.network.fail_count = (uint16_t)s.delivery_failures;
  f.body.network.neighbor_count = 0;  // not tracked yet
  reportSend("network_status", comm->send(f), false);
}

static void sendDeviceStatus() {
  Frame f;
  initFrame(f, MSG_DEVICE_STATUS, kDestGateway);
  f.body.device.fw_major = SOLARIS_FW_MAJOR;
  f.body.device.fw_minor = SOLARIS_FW_MINOR;
  f.body.device.fw_patch = SOLARIS_FW_PATCH;
  f.body.device.status_code = 0;
  f.body.device.uptime_s = millis() / 1000;
  f.body.device.battery_mv = batteryMv();
  reportSend("device_status", comm->send(f, SendOptions::reliable()), true);
}

static void onFrame(const Frame& f, const RxInfo& info) {
  int n = frameToJson(f, json, sizeof(json));
  if (n < 0) {
    Serial.println("{\"event\":\"rx_error\",\"error\":\"json_overflow\"}");
    return;
  }
  Serial.printf("{\"event\":\"rx\",\"rssi\":%.1f,\"snr\":%.2f,\"hops\":%u,\"frame\":%s}\n", (double)info.rssi_dbm,
                (double)info.snr_db, (unsigned)info.hops, json);
}

static void onDelivery(uint16_t seq, bool ok) {
  Serial.printf("{\"event\":\"delivery\",\"seq\":%u,\"ok\":%s}\n", (unsigned)seq, ok ? "true" : "false");
}

static void printId() {
  Serial.printf(
      "{\"event\":\"boot\",\"node\":\"%08lx\",\"role\":\"%s\",\"fw\":\"%d.%d.%d\",\"freq_mhz\":%.3f,\"bw_khz\":%.1f,"
      "\"sf\":%d,\"cr\":%d,\"tx_dbm\":%d,\"battery_mv\":%u}\n",
      (unsigned long)comm->nodeId(), kRoleName, SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR, SOLARIS_FW_PATCH,
      (double)LORA_FREQ, (double)LORA_BW, LORA_SF, LORA_CR, SOLARIS_TX_POWER_DBM, (unsigned)batteryMv());
}

static void handleCommand(const char* cmd) {
  if (strcmp(cmd, "status") == 0) {
    printStats();
  } else if (strcmp(cmd, "id") == 0) {
    printId();
  } else if (strcmp(cmd, "send") == 0) {
    sendBattery();
  } else if (cmd[0] != 0) {
    Serial.println("{\"event\":\"help\",\"commands\":[\"id\",\"status\",\"send\"]}");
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
  snprintf(buf, sizeof(buf), "Solaris %s %08lx", kRoleName, (unsigned long)comm->nodeId());
  display.setCursor(0, 0);
  display.print(buf);
  snprintf(buf, sizeof(buf), "%.3fMHz %ddBm", (double)LORA_FREQ, SOLARIS_TX_POWER_DBM);
  display.setCursor(0, 12);
  display.print(buf);
  snprintf(buf, sizeof(buf), "tx %lu ok %lu fail %lu", (unsigned long)s.tx_frames, (unsigned long)s.delivered,
           (unsigned long)s.delivery_failures);
  display.setCursor(0, 24);
  display.print(buf);
  snprintf(buf, sizeof(buf), "rx %lu dup %lu", (unsigned long)s.rx_frames, (unsigned long)s.rx_duplicates);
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

  if (!radio_init()) halt("radio_init_failed");
  fast_rng.begin(radio_driver.getRngSeed());
  randomSeed(radio_driver.getRngSeed());
  radio_driver.setParams(LORA_FREQ, LORA_BW, LORA_SF, LORA_CR);
  radio_driver.setTxPower(SOLARIS_TX_POWER_DBM);

  uint8_t key[16];
  if (!parseKey(SOLARIS_CHANNEL_KEY_HEX, key)) halt("bad_channel_key");

  ReliabilityConfig cfg;
  cfg.accept_gateway_dest = kIsSink;
  comm = new MeshCoreComm(radio_driver, ms_clock, fast_rng, rtc_clock, packet_pool, tables, deriveNodeId(), cfg);
  comm->self_id = radio_new_identity();
  comm->setChannelKey(key);
  comm->begin();
  comm->onReceive(onFrame);
  comm->onDelivery(onDelivery);

  printId();

  uint32_t now = millis();
  next_display_at = now;
  next_heartbeat_at = now + jittered(5);  // first report soon after boot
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
