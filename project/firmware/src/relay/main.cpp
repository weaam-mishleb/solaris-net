// Solaris Net relay firmware for LilyGO T-Beam Supreme (SX1262, 433 MHz).
// Tasks T043 and T061, plus the relay side of T062.
//
// Forwards every MeshCore packet it hears. Solaris frames are MeshCore GRP_DATA
// floods, so this is what carries them across hops. A flood packet stops after
// SOLARIS_RELAY_MAX_HOPS relays (NodeConfiguration.ttl_hops). Replaces
// MeshCore's stock repeater on Solaris networks: the same forwarding, with the
// radio settings built in and its own health reported to the Gateway.
//
// Its own frames go out like any node's (ROLE_NODE):
//   DEVICE_STATUS  at every boot, so the Gateway sees the relay come back
//   HEARTBEAT      every SOLARIS_RELAY_HEARTBEAT_S
//   BATTERY_STATUS every SOLARIS_RELAY_BATTERY_S, with an ACK: the ACK sets the
//                  relay's clock (gw_time) and keeps its Gateway link fresh
//   NETWORK_STATUS every SOLARIS_RELAY_NETSTAT_S: link to the Gateway,
//                  neighbours, and tx_drops = packets not forwarded + own failed sends
//   MeshCore advert  at boot and every SOLARIS_ADVERT_INTERVAL_S, named
//                  "SOL-<device_id> relay": maps its path hash to it (SCRUM-81)
//
// Serial commands (115200): id, status, advert, time <unix seconds>
#include <Arduino.h>
#include <Mesh.h>
#include <Preferences.h>
#include <esp_system.h>
#include <helpers/AdvertDataHelpers.h>
#include <helpers/ArduinoHelpers.h>
#include <helpers/SimpleMeshTables.h>
#include <helpers/StaticPoolPacketManager.h>
#include <target.h>

#include "solaris/device_setup.h"
#include "solaris/meshcore_comm.h"
#include "solaris/solaris_config.h"

using namespace solaris;
using namespace solaris::proto;

#if SOLARIS_RELAY_MAX_HOPS < 1 || SOLARIS_RELAY_MAX_HOPS > 16
#error "SOLARIS_RELAY_MAX_HOPS is ttl_hops: 1..16 (data-model.md)"
#endif

static StdRNG fast_rng;
static SimpleMeshTables tables;
static ArduinoMillis ms_clock;
// Forwarded packets wait in the queue for their random delay, so a relay holds
// more packets at once than an end node.
static StaticPoolPacketManager packet_pool(32);
static Preferences prefs;
static MeshCoreComm* comm = NULL;

static const uint32_t kNeighborWindowMs = SOLARIS_NEIGHBOR_WINDOW_S * 1000UL;
static uint32_t next_heartbeat_at, next_battery_at, next_netstat_at, next_display_at, next_advert_at;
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

static uint16_t clamp16(uint32_t v) { return v > 0xFFFF ? 0xFFFF : (uint16_t)v; }

// Rough Li-ion estimate; the AXP2101 fuel gauge is the Edge power manager's job.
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

static const char* payloadTypeName(uint8_t t) {
  switch (t) {
    case PAYLOAD_TYPE_REQ: return "REQ";
    case PAYLOAD_TYPE_RESPONSE: return "RESPONSE";
    case PAYLOAD_TYPE_TXT_MSG: return "TXT_MSG";
    case PAYLOAD_TYPE_ACK: return "ACK";
    case PAYLOAD_TYPE_ADVERT: return "ADVERT";
    case PAYLOAD_TYPE_GRP_TXT: return "GRP_TXT";
    case PAYLOAD_TYPE_GRP_DATA: return "GRP_DATA";  // Solaris frames
    case PAYLOAD_TYPE_ANON_REQ: return "ANON_REQ";
    case PAYLOAD_TYPE_PATH: return "PATH";
    case PAYLOAD_TYPE_TRACE: return "TRACE";
    case PAYLOAD_TYPE_MULTIPART: return "MULTIPART";
    case PAYLOAD_TYPE_CONTROL: return "CONTROL";
    default: return "OTHER";
  }
}

// ---- Reports to the Gateway --------------------------------------------------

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
  f.body.battery.charging = 0;  // AXP2101 charge state: not read yet
  f.body.battery.solar_mv = 0;
  // ACKed on purpose: routine node traffic asks for none, so without this the
  // Gateway might never transmit near us (no gw_time, stale Gateway link).
  reportSend(f, comm->send(f, SendOptions::reliable()));
}

static void sendNetworkStatus() {
  refreshNodeState();
  const LinkStats& s = comm->stats();
  const RelayStats& r = comm->relayStats();
  const NeighborTable::GatewayLink& gw = comm->neighbors().gatewayLink();
  Frame f;
  initFrame(f, MSG_NETWORK_STATUS);
  f.body.network.hops = gw.hops;
  f.body.network.rssi = (int8_t)gw.rssi_dbm;
  f.body.network.snr_q4 = (int8_t)(gw.snr_db * 4);
  f.body.network.neighbor_count = comm->neighbors().count(millis(), kNeighborWindowMs);
  f.body.network.tx_retries = clamp16(s.tx_retries);
  f.body.network.tx_drops = clamp16(r.dropped_hop_limit + s.delivery_failures);
  reportSend(f, comm->send(f));
}

// ---- Serial ------------------------------------------------------------------

static void onForward(const mesh::Packet& pkt, bool flood) {
#if SOLARIS_RELAY_LOG_FORWARDS
  // path: relays so far, us included (flood), or hops still to go (direct).
  Serial.printf("{\"event\":\"fwd\",\"route\":\"%s\",\"type\":\"%s\",\"path\":%u,\"rssi\":%.1f,\"snr\":%.2f}\n",
                flood ? "flood" : "direct", payloadTypeName(pkt.getPayloadType()), (unsigned)pkt.getPathHashCount(),
                (double)radio_driver.getLastRSSI(), (double)pkt.getSNR());
#endif
}

// A MeshCore repeater advert, signed with the relay's identity (SCRUM-81): the
// Gateway board reports it, so HQ can put a name to this relay's hash in paths.
// MeshCore apps show the relay as a repeater too.
static void sendOwnAdvert() {
  char name[kAdvertNameMax + 1];
  advertName(comm->deviceId(), "relay", name);
  bool ok = comm->sendAdvert(ADV_TYPE_REPEATER, name);
  Serial.printf("{\"event\":\"%s\",\"hash\":\"%02x\",\"name\":\"%s\"}\n", ok ? "advert_sent" : "advert_error",
                comm->self_id.pub_key[0], name);
}

static void onDelivery(uint32_t device_id, uint16_t msg_id, bool ok) {
  Serial.printf("{\"event\":\"delivery\",\"device_id\":\"%08lx\",\"msg_id\":%u,\"ok\":%s}\n",
                (unsigned long)device_id, (unsigned)msg_id, ok ? "true" : "false");
}

static void printId() {
  uint8_t hash = comm->self_id.pub_key[0];  // MeshCore path hash (1 byte)
  Serial.printf(
      "{\"event\":\"boot\",\"device_id\":\"%08lx\",\"role\":\"relay\",\"path_hash\":\"%02x\",\"epoch\":%u,"
      "\"fw\":\"%d.%d.%d\",\"freq_mhz\":%.3f,\"bw_khz\":%.1f,\"sf\":%d,\"cr\":%d,\"tx_dbm\":%d,\"ttl_hops\":%d,"
      "\"battery_mv\":%u}\n",
      (unsigned long)comm->deviceId(), (unsigned)hash, (unsigned)comm->epoch(), SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR,
      SOLARIS_FW_PATCH, (double)LORA_FREQ, (double)LORA_BW, LORA_SF, LORA_CR, SOLARIS_TX_POWER_DBM,
      SOLARIS_RELAY_MAX_HOPS, (unsigned)board.getBattMilliVolts());
}

static void printStats() {
  const LinkStats& s = comm->stats();
  const RelayStats& r = comm->relayStats();
  const NeighborTable::GatewayLink& gw = comm->neighbors().gatewayLink();
  uint32_t now = millis();
  Serial.printf(
      "{\"event\":\"stats\",\"device_id\":\"%08lx\",\"role\":\"relay\",\"epoch\":%u,\"uptime_s\":%lu,"
      "\"fwd_flood\":%lu,\"fwd_direct\":%lu,\"drop_hop_limit\":%lu,\"heard_again_flood\":%lu,"
      "\"heard_again_direct\":%lu,\"radio_rx\":%lu,\"radio_tx\":%lu,\"airtime_ms\":%lu,\"neighbors\":%u,"
      "\"gw_heard\":%s,\"gw_hops\":%u,\"gw_rssi\":%.1f,\"gw_snr\":%.2f,\"gw_age_s\":%ld,"
      "\"tx\":%lu,\"retries\":%lu,\"acks_rx\":%lu,\"delivered\":%lu,\"failed\":%lu,\"pending\":%u}\n",
      (unsigned long)comm->deviceId(), (unsigned)comm->epoch(), (unsigned long)(now / 1000),
      (unsigned long)r.forwarded_flood, (unsigned long)r.forwarded_direct, (unsigned long)r.dropped_hop_limit,
      (unsigned long)tables.getNumFloodDups(), (unsigned long)tables.getNumDirectDups(),
      (unsigned long)(comm->getNumRecvFlood() + comm->getNumRecvDirect()),
      (unsigned long)(comm->getNumSentFlood() + comm->getNumSentDirect()), (unsigned long)comm->getTotalAirTime(),
      (unsigned)comm->neighbors().count(now, kNeighborWindowMs), gw.heard ? "true" : "false", (unsigned)gw.hops,
      (double)gw.rssi_dbm, (double)gw.snr_db, gw.heard ? (long)((now - gw.last_ms) / 1000) : -1L,
      (unsigned long)s.tx_frames, (unsigned long)s.tx_retries, (unsigned long)s.acks_received,
      (unsigned long)s.delivered, (unsigned long)s.delivery_failures, (unsigned)comm->pendingCount());
}

static void handleCommand(const char* cmd) {
  if (strcmp(cmd, "status") == 0) {
    printStats();
  } else if (strcmp(cmd, "id") == 0) {
    printId();
  } else if (strcmp(cmd, "advert") == 0) {
    sendOwnAdvert();
  } else if (strncmp(cmd, "time ", 5) == 0) {
    uint32_t t = (uint32_t)strtoul(cmd + 5, NULL, 10);
    rtc_clock.setCurrentTime(t);
    Serial.printf("{\"event\":\"time\",\"unix\":%lu}\n", (unsigned long)rtc_clock.getCurrentTime());
  } else if (cmd[0] != 0) {
    Serial.println("{\"event\":\"help\",\"commands\":[\"id\",\"status\",\"advert\",\"time <unix>\"]}");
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

// ---- OLED --------------------------------------------------------------------

#ifdef DISPLAY_CLASS
static bool display_ok = false;

static void updateDisplay() {
  if (!display_ok) return;
  const RelayStats& r = comm->relayStats();
  const NeighborTable::GatewayLink& gw = comm->neighbors().gatewayLink();
  char buf[32];
  display.startFrame();
  display.setTextSize(1);
  // 21 characters per line. #xx is the path hash other devices see in paths.
  snprintf(buf, sizeof(buf), "Relay %08lx #%02x", (unsigned long)comm->deviceId(), (unsigned)comm->self_id.pub_key[0]);
  display.setCursor(0, 0);
  display.print(buf);
  snprintf(buf, sizeof(buf), "%.3fMHz %ddBm ttl%d", (double)LORA_FREQ, SOLARIS_TX_POWER_DBM, SOLARIS_RELAY_MAX_HOPS);
  display.setCursor(0, 12);
  display.print(buf);
  snprintf(buf, sizeof(buf), "fwd %lu drop %lu",
           (unsigned long)(r.forwarded_flood + r.forwarded_direct), (unsigned long)r.dropped_hop_limit);
  display.setCursor(0, 24);
  display.print(buf);
  snprintf(buf, sizeof(buf), "nbr %u again %lu", (unsigned)comm->neighbors().count(millis(), kNeighborWindowMs),
           (unsigned long)tables.getNumFloodDups());
  display.setCursor(0, 36);
  display.print(buf);
  if (gw.heard) {
    snprintf(buf, sizeof(buf), "gw h%u %.0fdBm snr%.1f", (unsigned)gw.hops, (double)gw.rssi_dbm, (double)gw.snr_db);
  } else {
    snprintf(buf, sizeof(buf), "gw not heard yet");
  }
  display.setCursor(0, 48);
  display.print(buf);
  display.endFrame();
}
#endif

// ---- Main --------------------------------------------------------------------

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
  cfg.role = ROLE_NODE;  // its own reports go to the Gateway like any node's
  comm = new MeshCoreComm(radio_driver, ms_clock, fast_rng, rtc_clock, packet_pool, tables, deriveDeviceId(), cfg);
  comm->self_id = loadOrCreateIdentity(prefs, radio_new_identity);
  comm->setChannelKey(key);
  comm->setForwarding(true, SOLARIS_RELAY_MAX_HOPS);
  comm->onForward(onForward);
  comm->setFirmwareVersion(SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR, SOLARIS_FW_PATCH);
  comm->setSequence(nextBootEpoch(prefs), 0);
  comm->epoch_saver = storeEpoch;
  comm->begin();
  comm->onDelivery(onDelivery);

  printId();

  uint32_t now = millis();
  next_display_at = now;
  next_heartbeat_at = now + jittered(SOLARIS_RELAY_HEARTBEAT_S);
  next_battery_at = now + jittered(15);  // first one soon after boot
  next_netstat_at = now + jittered(SOLARIS_RELAY_NETSTAT_S);
  next_advert_at = now + 5000 + (uint32_t)random(0, 25001);  // not on top of DEVICE_STATUS
  sendDeviceStatus();  // tells the Gateway the relay is (back) up
}

void loop() {
  comm->loop();
  readSerial();

  uint32_t now = millis();
  if ((int32_t)(now - next_heartbeat_at) >= 0) {
    sendHeartbeat();
    next_heartbeat_at = now + jittered(SOLARIS_RELAY_HEARTBEAT_S);
  }
  if ((int32_t)(now - next_battery_at) >= 0) {
    sendBattery();
    next_battery_at = now + jittered(SOLARIS_RELAY_BATTERY_S);
  }
  if ((int32_t)(now - next_netstat_at) >= 0) {
    sendNetworkStatus();
    next_netstat_at = now + jittered(SOLARIS_RELAY_NETSTAT_S);
  }
  if (next_advert_at != 0 && (int32_t)(now - next_advert_at) >= 0) {
    sendOwnAdvert();
    next_advert_at = SOLARIS_ADVERT_INTERVAL_S > 0 ? now + jittered(SOLARIS_ADVERT_INTERVAL_S) : 0;
  }
#ifdef DISPLAY_CLASS
  if ((int32_t)(now - next_display_at) >= 0) {
    updateDisplay();
    next_display_at = now + 1000;
  }
#endif
}
