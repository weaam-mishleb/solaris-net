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
// Serial commands (115200): id, status, send, time <unix seconds>, noise [seconds] [dark],
// say <text>, advert (node), batch [samples] (node: SENSOR_BATCH bench test)
//
// Text and paths (SCRUM-81): every "rx" line carries the frame's path (the relays'
// hashes). MeshCore channel texts on the Solaris channel, from a board ("say") or a
// phone with the MeshCore app, print as "text" lines; adverts as "advert" lines. A
// node announces itself with an advert at boot and every SOLARIS_ADVERT_INTERVAL_S.
#include <Arduino.h>
#include <Mesh.h>
#include <Preferences.h>
#include <Utils.h>
#include <esp_system.h>
#include <helpers/AdvertDataHelpers.h>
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

// ---- polling demo (SCRUM-62/63/64, MQTT contract v0.2) -------------------------
// Sink: "poll <id>" from the Gateway software sends POLL to every node.
// Node (env mesh_poll_node, SOLARIS_POLL_DEMO): answers each POLL with POLL_RESPONSE
// after its own delay, and sends nothing else. Delay and name are per board:
// "delay <ms>" and "name <text>" over USB, kept in flash.
#ifndef SOLARIS_POLL_DEMO
#define SOLARIS_POLL_DEMO 0
#endif
#ifndef SOLARIS_POLL_DELAY_MS
#define SOLARIS_POLL_DELAY_MS 2000
#endif
static const size_t kNameMax = 32;
static char node_name[kNameMax + 1];
static uint32_t poll_delay_ms = SOLARIS_POLL_DELAY_MS;
static bool poll_due = false;          // node: an answer is waiting for its delay
static uint32_t poll_answer_at = 0;
static PollResponse poll_answer;
static bool poll_heard = false;        // node: what the screen shows
static PollResponse last_poll;
static uint32_t last_poll_sent = 0;    // sink: last poll_id sent
static uint32_t polls_sent = 0;
static char line[200];  // "say " + up to 160 bytes of text
static size_t line_len = 0;

// ---- noise floor (SCRUM-71) ---------------------------------------------------
// "noise [seconds] [dark]": samples the radio's instantaneous RSSI while it listens and
// nothing is being received, then prints one "noise" line (min, p10, median, p90, max).
// Thermal noise at BW 62.5 kHz with the SX1262's ~6 dB noise figure is about -120 dBm;
// a floor near -104 (13.12) means interference, from around us or from the board.
// "dark" turns the screen off while sampling, to see if the board itself is the source.
static const size_t kNoiseMaxSamples = 1000;
static const uint32_t kNoiseMaxSeconds = 60;
static int8_t noise_samples[kNoiseMaxSamples];
static size_t noise_count = 0;
static uint32_t noise_busy = 0;  // samples skipped: a packet was on the air or we sent
static bool noise_active = false, noise_dark = false;
static uint32_t noise_seconds = 0, noise_step_ms = 10, noise_next_at = 0, noise_until = 0;
static void startNoise(uint32_t seconds, bool dark);

// ---- text and adverts (SCRUM-81) ------------------------------------------------
static const uint32_t kTextShowMs = 15000;  // how long the screen shows a new text
static ChannelText last_text;
static uint32_t last_text_at = 0;
static bool text_heard = false;
static uint32_t next_advert_at = 0;
static char path_json[3 + RxPath::kMaxBytes * 5];
static char text_json[6 * ChannelText::kMaxText + 3];
static char sender_json[6 * ChannelText::kMaxSender + 3];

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
      "\"delivered\":%lu,\"failed\":%lu,\"pending\":%u,\"last_rssi\":%.1f,\"last_snr\":%.2f,\"last_hops\":%u,"
      "\"noise_floor\":%d}\n",
      (unsigned long)comm->deviceId(), kRoleName, (unsigned)comm->epoch(), (unsigned long)(millis() / 1000),
      (unsigned long)s.tx_frames, (unsigned long)s.tx_retries, (unsigned long)s.tx_errors,
      (unsigned long)s.rx_frames, (unsigned long)s.rx_duplicates, (unsigned long)s.rx_missing,
      (unsigned long)s.rx_late, (unsigned long)s.rx_malformed, (unsigned long)s.rx_auth_fail,
      (unsigned long)s.rx_not_for_me, (unsigned long)s.acks_sent, (unsigned long)s.acks_received,
      (unsigned long)s.delivered, (unsigned long)s.delivery_failures, (unsigned)comm->pendingCount(),
      (double)s.last_rssi_dbm, (double)s.last_snr_db, (unsigned)s.last_hops, radio_driver.getNoiseFloor());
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
// SENSOR_BATCH bench test (SCRUM-37/81): `samples` made-up wake-ups 30 s apart, the
// first with 6 readings, the later ones only with what changed (temperature and the
// IMU axis). "test":true in the log line, as with the test tags.
static void sendBatch(uint8_t samples) {
  if (samples < 1) samples = 1;
  if (samples > kMaxBatchSamples) samples = kMaxBatchSamples;
  refreshNodeState();
  Frame f;
  initFrame(f, MSG_SENSOR_BATCH);
  SensorRecord prev[6], cur[6], changed[6];
  for (uint8_t k = 0; k < samples; k++) {
    const SensorRecord now[6] = {{1, SENSOR_TEMPERATURE, (int32_t)(2500 + 7 * k)},
                                 {2, SENSOR_HUMIDITY, 4520},
                                 {3, SENSOR_PRESSURE, 101325},
                                 {10, SENSOR_VOLTAGE, (int32_t)board.getBattMilliVolts()},
                                 {20, SENSOR_ACCELERATION, (int32_t)(k % 2 ? -12 : 15)},
                                 {33, SENSOR_HEADING, 2705}};
    memcpy(cur, now, sizeof(cur));
    uint8_t n = k == 0 ? 6 : changedRecords(prev, 6, cur, 6, changed);
    uint16_t age = (uint16_t)(30 * (samples - 1 - k));
    if (n > 0 && !addBatchSample(f.body.batch, age, k == 0 ? cur : changed, n)) break;  // frame full
    memcpy(prev, cur, sizeof(prev));
  }
  Serial.printf("{\"event\":\"test_batch\",\"test\":true,\"samples\":%u,\"records\":%u,\"body_bytes\":%u}\n",
                (unsigned)f.body.batch.sample_count, (unsigned)f.body.batch.record_count,
                (unsigned)sensorBatchBodySize(f.body.batch));
  reportSend(f, comm->send(f));
}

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

static uint8_t batteryPctOrUnknown() {
  uint16_t mv = board.getBattMilliVolts();
  return mv == 0 ? kBatteryPctUnknown : batteryPercent(mv);
}

static int8_t clampI8(float v) { return (int8_t)(v < -128 ? -128 : (v > 127 ? 127 : v)); }

// Node: a POLL arrived. Measure it now, answer after this board's delay.
static void schedulePollAnswer(const Frame& f, const RxInfo& info) {
  memset(&poll_answer, 0, sizeof(poll_answer));
  poll_answer.poll_id = f.body.poll.poll_id;
  poll_answer.node_rssi = clampI8(info.rssi_dbm);
  poll_answer.node_snr_q4 = clampI8(info.snr_db * 4.0f);
  poll_answer.battery_pct = batteryPctOrUnknown();
  poll_answer_at = info.rx_millis + poll_delay_ms;
  poll_due = true;
  last_poll = poll_answer;
  poll_heard = true;
}

static void sendPollAnswer() {
  poll_due = false;
  Frame f;
  initFrame(f, MSG_POLL_RESPONSE);
  f.body.poll_response = poll_answer;
  refreshNodeState();
  int32_t r = comm->send(f);
  Serial.printf("{\"event\":\"poll_answered\",\"poll_id\":%lu,\"delay_ms\":%lu,\"result\":%ld}\n",
                (unsigned long)poll_answer.poll_id, (unsigned long)poll_delay_ms, (long)r);
  Serial.flush();
}

// Sink: the Gateway software chose the id (from its synced clock), as with "time".
static void sendPoll(uint32_t poll_id) {
  Frame f;
  initFrame(f, MSG_POLL);
  f.header.device_id = kBroadcastDeviceId;
  f.body.poll.poll_id = poll_id;
  int32_t r = comm->send(f);
  if (r >= 0) {
    last_poll_sent = poll_id;
    polls_sent++;
    Serial.printf("{\"event\":\"poll_sent\",\"poll_id\":%lu,\"ms\":%lu}\n", (unsigned long)poll_id,
                  (unsigned long)millis());
  } else {
    Serial.printf("{\"event\":\"poll_error\",\"poll_id\":%lu,\"error\":\"%s\"}\n", (unsigned long)poll_id,
                  resultName(r));
  }
  Serial.flush();
}

static void loadPollSettings() {
  poll_delay_ms = prefs.getULong("poll_delay", SOLARIS_POLL_DELAY_MS);
  size_t n = prefs.getString("name", node_name, sizeof(node_name));
  if (n == 0) node_name[0] = 0;
}

static void printPollSettings() {
  Serial.printf("{\"event\":\"poll_settings\",\"name\":\"%s\",\"delay_ms\":%lu}\n", node_name,
                (unsigned long)poll_delay_ms);
}

static void onFrame(const Frame& f, const RxInfo& info) {
  if (!kIsSink && f.header.msg_type == MSG_POLL) schedulePollAnswer(f, info);
  if (frameToJson(f, json, sizeof(json)) < 0) {
    Serial.println("{\"event\":\"rx_error\",\"error\":\"json_overflow\"}");
    return;
  }
  if (pathToJson(info.path, path_json, sizeof(path_json)) < 0) strcpy(path_json, "[]");
  Serial.printf(
      "{\"event\":\"rx\",\"rssi\":%.1f,\"snr\":%.2f,\"hops\":%u,\"path\":%s,\"rx_ms\":%lu,\"rx_unix\":%lu,"
      "\"frame\":%s}\n",
      (double)info.rssi_dbm, (double)info.snr_db, (unsigned)info.hops, path_json, (unsigned long)info.rx_millis,
      (unsigned long)info.rx_unix, json);
  // Push the whole line out now. The ESP32-S3 USB serial otherwise keeps the last partial
  // 64-byte packet until the next print (tens of seconds later), and the Gateway's reader
  // sees half a line: a TAG_REPORT line was cut this way on the 25.11 bench test.
  Serial.flush();
}

// A MeshCore channel text: from another board's "say" or from a phone.
static void onText(const ChannelText& msg, const RxInfo& info) {
  last_text = msg;
  last_text_at = millis();
  text_heard = true;
  if (pathToJson(info.path, path_json, sizeof(path_json)) < 0) strcpy(path_json, "[]");
  if (jsonString(msg.sender, sender_json, sizeof(sender_json)) < 0) strcpy(sender_json, "\"\"");
  if (jsonString(msg.text, text_json, sizeof(text_json)) < 0) strcpy(text_json, "\"\"");
  Serial.printf(
      "{\"event\":\"text\",\"from\":%s,\"text\":%s,\"sent_unix\":%lu,\"rssi\":%.1f,\"snr\":%.2f,\"hops\":%u,"
      "\"path\":%s,\"rx_ms\":%lu,\"rx_unix\":%lu}\n",
      sender_json, text_json, (unsigned long)msg.timestamp, (double)info.rssi_dbm, (double)info.snr_db,
      (unsigned)info.hops, path_json, (unsigned long)info.rx_millis, (unsigned long)info.rx_unix);
  Serial.flush();
}

static const char* advertTypeName(uint8_t type) {
  switch (type) {
    case ADV_TYPE_CHAT: return "chat";
    case ADV_TYPE_REPEATER: return "repeater";
    case ADV_TYPE_ROOM: return "room";
    case ADV_TYPE_SENSOR: return "sensor";
    default: return "none";
  }
}

// "hash" is what this device leaves in paths (MeshCore's 1-byte default).
static void onAdvert(const AdvertInfo& a, const RxInfo& info) {
  char key[2 * PUB_KEY_SIZE + 1];
  for (int i = 0; i < PUB_KEY_SIZE; i++) snprintf(key + 2 * i, 3, "%02x", a.pub_key[i]);
  if (pathToJson(info.path, path_json, sizeof(path_json)) < 0) strcpy(path_json, "[]");
  if (jsonString(a.name, sender_json, sizeof(sender_json)) < 0) strcpy(sender_json, "\"\"");
  char loc[48] = "";
  if (a.has_location) snprintf(loc, sizeof(loc), ",\"lat\":%.6f,\"lon\":%.6f", a.lat, a.lon);
  Serial.printf(
      "{\"event\":\"advert\",\"hash\":\"%02x\",\"pub_key\":\"%s\",\"type\":\"%s\",\"name\":%s%s,\"sent_unix\":%lu,"
      "\"rssi\":%.1f,\"snr\":%.2f,\"hops\":%u,\"path\":%s,\"rx_ms\":%lu}\n",
      a.pub_key[0], key, advertTypeName(a.type), sender_json, loc, (unsigned long)a.timestamp,
      (double)info.rssi_dbm, (double)info.snr_db, (unsigned)info.hops, path_json, (unsigned long)info.rx_millis);
  Serial.flush();
}

// Sink: "HQ". Node: its advert name, so HQ knows the board.
static void sayText(const char* text) {
  char sender[kAdvertNameMax + 1];
  if (kIsSink) strcpy(sender, "HQ");
  else advertName(comm->deviceId(), node_name, sender);
  bool ok = text[0] != 0 && comm->sendChannelText(sender, text);
  if (jsonString(text, text_json, sizeof(text_json)) < 0) strcpy(text_json, "\"\"");
  if (jsonString(sender, sender_json, sizeof(sender_json)) < 0) strcpy(sender_json, "\"\"");
  Serial.printf("{\"event\":\"%s\",\"from\":%s,\"text\":%s}\n", ok ? "text_sent" : "text_error", sender_json,
                text_json);
  Serial.flush();
}

static void sendOwnAdvert() {
  char name[kAdvertNameMax + 1];
  advertName(comm->deviceId(), node_name, name);
  bool ok = comm->sendAdvert(ADV_TYPE_SENSOR, name);
  if (jsonString(name, sender_json, sizeof(sender_json)) < 0) strcpy(sender_json, "\"\"");
  Serial.printf("{\"event\":\"%s\",\"hash\":\"%02x\",\"name\":%s}\n", ok ? "advert_sent" : "advert_error",
                comm->self_id.pub_key[0], sender_json);
  Serial.flush();
}

static void onDelivery(uint32_t device_id, uint16_t msg_id, bool ok) {
  Serial.printf("{\"event\":\"delivery\",\"device_id\":\"%08lx\",\"msg_id\":%u,\"ok\":%s}\n",
                (unsigned long)device_id, (unsigned)msg_id, ok ? "true" : "false");
  Serial.flush();
}

static void printId() {
  Serial.printf(
      "{\"event\":\"boot\",\"device_id\":\"%08lx\",\"role\":\"%s\",\"path_hash\":\"%02x\",\"epoch\":%u,\"fw\":\"%d.%d.%d\","
      "\"freq_mhz\":%.3f,\"bw_khz\":%.1f,\"sf\":%d,\"cr\":%d,\"tx_dbm\":%d,\"battery_mv\":%u}\n",
      (unsigned long)comm->deviceId(), kRoleName, comm->self_id.pub_key[0], (unsigned)comm->epoch(), SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR,
      SOLARIS_FW_PATCH, (double)LORA_FREQ, (double)LORA_BW, LORA_SF, LORA_CR, SOLARIS_TX_POWER_DBM,
      (unsigned)board.getBattMilliVolts());
}

static void handleCommand(const char* cmd) {
  if (strcmp(cmd, "status") == 0) {
    printStats();
  } else if (strcmp(cmd, "id") == 0) {
    printId();
    if (!kIsSink) printPollSettings();
  } else if (strcmp(cmd, "send") == 0 && !kIsSink) {
    sendBattery();
  } else if (strcmp(cmd, "loc") == 0 && !kIsSink) {
    sendLocation();
  } else if (strncmp(cmd, "batch", 5) == 0 && (cmd[5] == 0 || cmd[5] == ' ') && !kIsSink) {
    // "batch" sends 3 samples in one SENSOR_BATCH, "batch 8" eight.
    int n = cmd[5] == ' ' ? atoi(cmd + 6) : 3;
    sendBatch((uint8_t)(n < 1 ? 1 : (n > 255 ? 255 : n)));
  } else if (strncmp(cmd, "tags", 4) == 0 && !kIsSink) {
    // "tags" sends SOLARIS_TEST_TAG_COUNT tags, "tags 22" a full frame.
    int n = cmd[4] == ' ' ? atoi(cmd + 5) : SOLARIS_TEST_TAG_COUNT;
    sendTags((uint8_t)(n < 0 ? 0 : (n > 255 ? 255 : n)));
  } else if (strncmp(cmd, "poll ", 5) == 0 && kIsSink) {
    sendPoll((uint32_t)strtoul(cmd + 5, NULL, 10));
  } else if (strncmp(cmd, "delay ", 6) == 0 && !kIsSink) {
    // This node's answer delay, e.g. "delay 2000" / 10000 / 15000. Kept in flash.
    poll_delay_ms = (uint32_t)strtoul(cmd + 6, NULL, 10);
    prefs.putULong("poll_delay", poll_delay_ms);
    printPollSettings();
  } else if (strncmp(cmd, "name ", 5) == 0 && !kIsSink) {
    // Display name, as in HQ's names file (MQTT v0.2 OQ4). "name -" clears it.
    const char* n = cmd + 5;
    if (strcmp(n, "-") == 0) n = "";
    strncpy(node_name, n, kNameMax);
    node_name[kNameMax] = 0;
    prefs.putString("name", node_name);
    printPollSettings();
  } else if (strncmp(cmd, "noise", 5) == 0 && (cmd[5] == 0 || cmd[5] == ' ')) {
    // "noise", "noise 30", "noise 30 dark", "noise dark"
    const char* args = cmd + 5;
    while (*args == ' ') args++;
    uint32_t seconds = (*args >= '0' && *args <= '9') ? (uint32_t)strtoul(args, NULL, 10) : 10;
    startNoise(seconds, strstr(args, "dark") != NULL);
  } else if (strncmp(cmd, "say ", 4) == 0) {
    sayText(cmd + 4);
  } else if (strcmp(cmd, "advert") == 0 && !kIsSink) {
    sendOwnAdvert();
  } else if (strncmp(cmd, "time ", 5) == 0) {
    // Set the clock (e.g. from the PC on the sink); its ACKs then carry gw_time.
    uint32_t t = (uint32_t)strtoul(cmd + 5, NULL, 10);
    rtc_clock.setCurrentTime(t);
    Serial.printf("{\"event\":\"time\",\"unix\":%lu}\n", (unsigned long)rtc_clock.getCurrentTime());
  } else if (cmd[0] != 0) {
    Serial.println(
        "{\"event\":\"help\",\"commands\":[\"id\",\"status\",\"send\",\"loc\",\"tags [n]\",\"batch [n]\",\"time <unix>\","
        "\"poll <id> (sink)\",\"delay <ms> (node)\",\"name <text> (node)\",\"noise [s] [dark]\",\"say <text>\","
        "\"advert (node)\"]}");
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

static void displayLine(int row, const char* text) {
  display.setCursor(0, row * 12);
  display.print(text);
}

// Poll demo node: name or id, then what it measured on the last POLL and its battery.
static void updatePollDisplay() {
  char buf[40];
  display.startFrame();
  display.setTextSize(1);
  if (node_name[0]) snprintf(buf, sizeof(buf), "%s", node_name);
  else snprintf(buf, sizeof(buf), "Node %08lx", (unsigned long)comm->deviceId());
  displayLine(0, buf);
  if (poll_heard) {
    snprintf(buf, sizeof(buf), "poll #%lu", (unsigned long)last_poll.poll_id);
    displayLine(1, buf);
    snprintf(buf, sizeof(buf), "RSSI %d dBm", last_poll.node_rssi);
    displayLine(2, buf);
    snprintf(buf, sizeof(buf), "SNR %.2f dB", last_poll.node_snr_q4 / 4.0);
    displayLine(3, buf);
  } else {
    displayLine(1, "waiting for poll");
  }
  uint8_t pct = batteryPctOrUnknown();
  if (pct == kBatteryPctUnknown) snprintf(buf, sizeof(buf), "batt --  delay %lus", (unsigned long)(poll_delay_ms / 1000));
  else snprintf(buf, sizeof(buf), "batt %u%%  delay %lus", pct, (unsigned long)(poll_delay_ms / 1000));
  displayLine(4, buf);
  display.endFrame();
}

// A new text: who sent it, then the text over the 4 lines below (21 characters each;
// the OLED font has no Hebrew, so Hebrew texts show as symbols).
static bool showText() {
  if (!text_heard || millis() - last_text_at > kTextShowMs) return false;
  display.startFrame();
  display.setTextSize(1);
  char buf[22];
  snprintf(buf, sizeof(buf), "%s:", last_text.sender[0] ? last_text.sender : "text");
  displayLine(0, buf);
  const char* t = last_text.text;
  for (int row = 1; row <= 4 && *t; row++) {
    size_t n = strlen(t);
    if (n > 21) n = 21;
    memcpy(buf, t, n);
    buf[n] = 0;
    displayLine(row, buf);
    t += n;
  }
  display.endFrame();
  return true;
}

static void updateDisplay() {
  if (!display_ok) return;
  if (showText()) return;
  if (SOLARIS_POLL_DEMO && !kIsSink) {
    updatePollDisplay();
    return;
  }
  const LinkStats& s = comm->stats();
  char buf[32];
  display.startFrame();
  display.setTextSize(1);
  snprintf(buf, sizeof(buf), "Solaris %s %08lx", kRoleName, (unsigned long)comm->deviceId());
  display.setCursor(0, 0);
  display.print(buf);
  if (kIsSink && polls_sent > 0) snprintf(buf, sizeof(buf), "poll #%lu sent %lu", (unsigned long)last_poll_sent,
                                          (unsigned long)polls_sent);
  else snprintf(buf, sizeof(buf), "%.3fMHz %ddBm", (double)LORA_FREQ, SOLARIS_TX_POWER_DBM);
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

static void startNoise(uint32_t seconds, bool dark) {
  if (seconds < 1) seconds = 1;
  if (seconds > kNoiseMaxSeconds) seconds = kNoiseMaxSeconds;
  noise_seconds = seconds;
  noise_step_ms = seconds * 1000 / kNoiseMaxSamples;
  if (noise_step_ms < 10) noise_step_ms = 10;
  noise_count = 0;
  noise_busy = 0;
  noise_dark = dark;
  noise_active = true;
  noise_next_at = millis();
  noise_until = noise_next_at + seconds * 1000;
#ifdef DISPLAY_CLASS
  if (dark && display_ok) display.turnOff();
#endif
  Serial.printf("{\"event\":\"noise_start\",\"seconds\":%lu,\"dark\":%s}\n", (unsigned long)seconds,
                dark ? "true" : "false");
}

// Percentile from a histogram of whole dBm, index 0 = -128 dBm.
static int noisePercentile(const uint16_t* hist, size_t total, uint8_t pct) {
  size_t rank = (total * pct + 99) / 100, seen = 0;
  if (rank < 1) rank = 1;
  for (int i = 0; i <= 128; i++) {
    seen += hist[i];
    if (seen >= rank) return i - 128;
  }
  return 0;
}

static void finishNoise() {
  noise_active = false;
#ifdef DISPLAY_CLASS
  if (noise_dark && display_ok) display.turnOn();
#endif
  uint16_t hist[129];
  memset(hist, 0, sizeof(hist));
  long sum = 0;
  for (size_t i = 0; i < noise_count; i++) {
    hist[noise_samples[i] + 128]++;
    sum += noise_samples[i];
  }
  if (noise_count == 0) {
    Serial.printf("{\"event\":\"noise\",\"seconds\":%lu,\"samples\":0,\"busy\":%lu}\n",
                  (unsigned long)noise_seconds, (unsigned long)noise_busy);
    return;
  }
  Serial.printf(
      "{\"event\":\"noise\",\"seconds\":%lu,\"samples\":%u,\"busy\":%lu,\"dark\":%s,\"min\":%d,\"p10\":%d,"
      "\"median\":%d,\"p90\":%d,\"max\":%d,\"mean\":%.1f,\"meshcore_floor\":%d,\"freq_mhz\":%.3f,\"bw_khz\":%.1f,"
      "\"sf\":%d}\n",
      (unsigned long)noise_seconds, (unsigned)noise_count, (unsigned long)noise_busy, noise_dark ? "true" : "false",
      noisePercentile(hist, noise_count, 0), noisePercentile(hist, noise_count, 10),
      noisePercentile(hist, noise_count, 50), noisePercentile(hist, noise_count, 90),
      noisePercentile(hist, noise_count, 100), (double)sum / (double)noise_count, radio_driver.getNoiseFloor(),
      (double)LORA_FREQ, (double)LORA_BW, LORA_SF);
}

// One sample per step while listening. A packet being received (or our own transmit)
// would read as noise, so those moments are skipped and counted as "busy".
static void sampleNoise(uint32_t now) {
  if (!noise_active || (int32_t)(now - noise_next_at) < 0) return;
  noise_next_at = now + noise_step_ms;
  if ((int32_t)(now - noise_until) >= 0 || noise_count >= kNoiseMaxSamples) {
    finishNoise();
    return;
  }
  if (!radio_driver.isInRecvMode() || radio_driver.isReceiving()) {
    noise_busy++;
    return;
  }
  float rssi = radio_driver.getCurrentRSSI();
  int v = (int)(rssi < 0 ? rssi - 0.5f : rssi + 0.5f);
  if (v < -128) v = -128;
  if (v > 0) v = 0;
  noise_samples[noise_count++] = (int8_t)v;
}

void setup() {
  Serial.begin(115200);
  delay(1500);  // let USB CDC enumerate so the boot line is not lost

  board.begin();
#ifdef DISPLAY_CLASS
  display_ok = display.begin();
#endif
  prefs.begin("solaris", false);
  loadPollSettings();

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
  // Kept in flash, so the board's path hash stays the same across reboots.
  comm->self_id = loadOrCreateIdentity(prefs, radio_new_identity);
  comm->setChannelKey(key);
  comm->setFirmwareVersion(SOLARIS_FW_MAJOR, SOLARIS_FW_MINOR, SOLARIS_FW_PATCH);
  comm->setSequence(nextBootEpoch(prefs), 0);
  comm->epoch_saver = storeEpoch;
  comm->begin();
  comm->onReceive(onFrame);
  comm->onDelivery(onDelivery);
  comm->onChannelText(onText);
  comm->onAdvert(onAdvert);

  printId();

  uint32_t now = millis();
  next_display_at = now;
  next_heartbeat_at = now + jittered(5);  // first reports soon after boot
  next_battery_at = now + jittered(10);
  next_netstat_at = now + jittered(SOLARIS_NETSTAT_S);
  next_location_at = now + jittered(15);
  next_tags_at = now + jittered(20);
  if (!kIsSink) next_advert_at = now + 5000 + (uint32_t)random(0, 25001);  // not on top of the first reports
  if (!kIsSink) {
    if (SOLARIS_POLL_DEMO) printPollSettings();
    else sendDeviceStatus();
  }
}

void loop() {
  comm->loop();
  readSerial();

  uint32_t now = millis();
  sampleNoise(now);
  if (!kIsSink && poll_due && (int32_t)(now - poll_answer_at) >= 0) sendPollAnswer();
  if (next_advert_at != 0 && (int32_t)(now - next_advert_at) >= 0) {
    sendOwnAdvert();
    next_advert_at = SOLARIS_ADVERT_INTERVAL_S > 0 ? now + jittered(SOLARIS_ADVERT_INTERVAL_S) : 0;
  }
  if (!kIsSink && !SOLARIS_POLL_DEMO) {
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
    if (!(noise_active && noise_dark)) updateDisplay();  // no I2C traffic while measuring dark
    next_display_at = now + 1000;
  }
#endif
}
