// T012: header/body encode-decode, length limits and rejection rules, driven
// by the golden vectors shared with tools/tests/test_proto_vectors.py.
#include <stdio.h>
#include <string.h>
#include <unity.h>

#include <string>
#include <vector>

#include "solaris/frame.h"
#include "solaris/frame_json.h"

using namespace solaris::proto;

namespace {

struct Vector {
  std::string name;
  std::string hex;
  std::string type;   // valid vectors
  std::string error;  // invalid vectors
};

std::string field(const std::string& line, const char* key) {
  std::string needle = std::string("\"") + key + "\": \"";
  size_t at = line.find(needle);
  if (at == std::string::npos) return "";
  at += needle.size();
  return line.substr(at, line.find('"', at) - at);
}

// frames.json keeps one vector per line, so a line scan is enough here.
std::vector<Vector> loadVectors() {
  static const char* kPaths[] = {"test/vectors/frames.json", "../test/vectors/frames.json"};
  std::vector<Vector> out;
  for (size_t p = 0; p < 2 && out.empty(); p++) {
    FILE* fp = fopen(kPaths[p], "r");
    if (!fp) continue;
    char buf[8192];
    while (fgets(buf, sizeof(buf), fp)) {
      std::string line(buf);
      Vector v;
      v.hex = field(line, "hex");
      if (v.hex.empty()) continue;
      v.name = field(line, "name");
      v.error = field(line, "error");
      v.type = field(line, "type");
      out.push_back(v);
    }
    fclose(fp);
  }
  return out;
}

std::vector<uint8_t> unhex(const std::string& s) {
  std::vector<uint8_t> b;
  for (size_t i = 0; i + 1 < s.size(); i += 2) b.push_back((uint8_t)strtoul(s.substr(i, 2).c_str(), 0, 16));
  return b;
}

std::string hexOf(const uint8_t* p, size_t n) {
  std::string s;
  char two[3];
  for (size_t i = 0; i < n; i++) {
    snprintf(two, sizeof(two), "%02x", p[i]);
    s += two;
  }
  return s;
}

Frame heartbeat() {
  Frame f;
  initFrame(f, MSG_HEARTBEAT);
  f.header.device_id = 0x11223344;
  f.header.msg_id = 0x0102;
  f.header.epoch = 1;
  f.header.seq = 2;
  f.header.timestamp = 1700000000;
  f.header.status = kStatusClockUnsynced;
  f.header.battery_mv = 4100;
  f.header.fw_ver[1] = 1;
  return f;
}

}  // namespace

static void test_vectors_file_is_found() {
  std::vector<Vector> v = loadVectors();
  TEST_ASSERT_TRUE_MESSAGE(v.size() >= 20, "run from project/firmware: pio test -e native");
}

static void test_valid_vectors_decode_and_reencode_identically() {
  std::vector<Vector> vs = loadVectors();
  int checked = 0;
  for (size_t i = 0; i < vs.size(); i++) {
    if (!vs[i].error.empty()) continue;
    std::vector<uint8_t> in = unhex(vs[i].hex);
    Frame f;
    TEST_ASSERT_EQUAL_STRING_MESSAGE("ok", resultName(decode(in.data(), in.size(), f)), vs[i].name.c_str());
    TEST_ASSERT_EQUAL_STRING_MESSAGE(vs[i].type.c_str(), msgTypeName(f.header.msg_type), vs[i].name.c_str());
    uint8_t out[kMaxFrameSize];
    int len = encode(f, out, sizeof(out));
    TEST_ASSERT_EQUAL_INT_MESSAGE((int)in.size(), len, vs[i].name.c_str());
    TEST_ASSERT_EQUAL_STRING_MESSAGE(vs[i].hex.c_str(), hexOf(out, (size_t)len).c_str(), vs[i].name.c_str());
    checked++;
  }
  TEST_ASSERT_EQUAL_INT(24, checked);  // every valid vector in frames.json
}

static void test_invalid_vectors_fail_for_the_recorded_reason() {
  std::vector<Vector> vs = loadVectors();
  int checked = 0;
  for (size_t i = 0; i < vs.size(); i++) {
    if (vs[i].error.empty()) continue;
    std::vector<uint8_t> in = unhex(vs[i].hex);
    Frame f;
    TEST_ASSERT_EQUAL_STRING_MESSAGE(vs[i].error.c_str(), resultName(decode(in.data(), in.size(), f)),
                                     vs[i].name.c_str());
    checked++;
  }
  TEST_ASSERT_EQUAL_INT(21, checked);  // every invalid vector in frames.json
}

static void test_hand_checked_heartbeat_from_structs() {
  uint8_t out[kMaxFrameSize];
  Frame f = heartbeat();
  int len = encode(f, out, sizeof(out));
  TEST_ASSERT_EQUAL_INT(22, len);
  TEST_ASSERT_EQUAL_STRING("13044433221102010100020000f15365100410000100", hexOf(out, 22).c_str());
}

static void test_init_frame_applies_contract_defaults() {
  Frame f;
  initFrame(f, MSG_COMMAND);
  TEST_ASSERT_TRUE(f.header.ack_req);
  TEST_ASSERT_TRUE(f.header.auth);
  TEST_ASSERT_EQUAL_UINT8(1, f.header.priority);
  initFrame(f, MSG_HEARTBEAT);
  TEST_ASSERT_FALSE(f.header.ack_req);
  TEST_ASSERT_EQUAL_UINT8(3, f.header.priority);
  initFrame(f, MSG_SENSOR_DATA);
  TEST_ASSERT_FALSE(f.header.ack_req);
  TEST_ASSERT_EQUAL_UINT8(2, f.header.priority);
  TEST_ASSERT_EQUAL_HEX16((1u << MSG_CONFIG_UPDATE) | (1u << MSG_COMMAND) | (1u << MSG_ERROR), defaultAckPolicy());
}

static void test_encoder_rejects_what_the_decoder_would() {
  uint8_t out[kMaxFrameSize];
  Frame f;
  initFrame(f, MSG_COMMAND);
  f.header.auth = false;
  TEST_ASSERT_EQUAL_INT(ERR_AUTH_REQUIRED, encode(f, out, sizeof(out)));

  initFrame(f, MSG_BATTERY_STATUS);
  f.body.battery.pct = 101;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));

  initFrame(f, MSG_SENSOR_DATA);
  f.body.sensor.count = kMaxSensorRecords + 1;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));

  initFrame(f, MSG_ACK);
  f.body.ack.has_gw_time = true;
  f.body.ack.embedded_len = 5;  // shorter than a header
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));

  Frame hb = heartbeat();
  hb.header.priority = 4;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(hb, out, sizeof(out)));
}

static void test_size_limits() {
  uint8_t out[kMaxFrameSize];
  Frame f;
  initFrame(f, MSG_SENSOR_DATA);
  f.body.sensor.count = kMaxSensorRecords;
  TEST_ASSERT_EQUAL_INT(22 + 1 + 6 * 23, encode(f, out, sizeof(out)));

  // 23 records + auth tag would be 169 bytes: over the MeshCore limit.
  f.header.auth = true;
  TEST_ASSERT_EQUAL_INT(ERR_TOO_LARGE, encode(f, out, sizeof(out)));

  Frame hb = heartbeat();
  uint8_t tiny[10];
  TEST_ASSERT_EQUAL_INT(ERR_BUFFER_TOO_SMALL, encode(hb, tiny, sizeof(tiny)));
}

static void test_config_tlv_helpers() {
  Frame f;
  initFrame(f, MSG_CONFIG_UPDATE);
  uint32_t interval = 900;
  uint8_t retries = 2;
  TEST_ASSERT_TRUE(addConfigItem(f.body.config, CFG_REPORT_INTERVAL_S, &interval, 4));
  TEST_ASSERT_TRUE(addConfigItem(f.body.config, CFG_RETRY_LIMIT, &retries, 1));

  uint8_t out[kMaxFrameSize];
  int len = encode(f, out, sizeof(out));
  Frame d;
  TEST_ASSERT_EQUAL_INT(OK, decode(out, (size_t)len, d));
  size_t off = 0;
  ConfigItem item;
  TEST_ASSERT_TRUE(nextConfigItem(d.body.config, off, item));
  TEST_ASSERT_EQUAL_UINT8(CFG_REPORT_INTERVAL_S, item.tag);
  TEST_ASSERT_EQUAL_UINT8(4, item.len);
  TEST_ASSERT_EQUAL_UINT8(0x84, item.value[0]);  // 900 little-endian
  TEST_ASSERT_TRUE(nextConfigItem(d.body.config, off, item));
  TEST_ASSERT_EQUAL_UINT8(CFG_RETRY_LIMIT, item.tag);
  TEST_ASSERT_FALSE(nextConfigItem(d.body.config, off, item));
}

// Fixed-size bodies and SENSOR_DATA (count gives the length) reject every
// truncation structurally. CONFIG_UPDATE, COMMAND and ACK have no length field,
// so a cut can still parse; there the auth tag (rule 4) catches it. Recorded as
// an open question in the contract.
static void test_every_truncation_of_self_delimiting_frames_is_rejected() {
  std::vector<Vector> vs = loadVectors();
  for (size_t i = 0; i < vs.size(); i++) {
    if (!vs[i].error.empty()) continue;
    if (vs[i].type == "CONFIG_UPDATE" || vs[i].type == "COMMAND" || vs[i].type == "ACK") continue;
    std::vector<uint8_t> in = unhex(vs[i].hex);
    for (size_t cut = 0; cut < in.size(); cut++) {
      Frame f;
      TEST_ASSERT_TRUE_MESSAGE(decode(in.data(), cut, f) != OK, vs[i].name.c_str());
    }
  }
}

static void test_json_has_scaled_values_and_null_for_failures() {
  std::vector<Vector> vs = loadVectors();
  char buf[kJsonMaxSize];
  for (size_t i = 0; i < vs.size(); i++) {
    if (!vs[i].error.empty()) continue;
    std::vector<uint8_t> in = unhex(vs[i].hex);
    Frame f;
    decode(in.data(), in.size(), f);
    TEST_ASSERT_GREATER_THAN_MESSAGE(0, frameToJson(f, buf, sizeof(buf)), vs[i].name.c_str());
    if (vs[i].name == "sensor_data_two_records") {
      TEST_ASSERT_NOT_NULL(strstr(buf, "\"name\":\"temperature\",\"raw\":2350,\"value\":23.5}"));
      TEST_ASSERT_NOT_NULL(strstr(buf, "\"value\":61.25}"));
    }
    if (vs[i].name == "sensor_data_read_failure") {
      TEST_ASSERT_NOT_NULL(strstr(buf, "\"value\":null}"));
    }
  }
}

// OQ-3 and OQ-12: LOCATION and TAG_REPORT are node->Gateway telemetry without ACK,
// and the codec refuses what can never be a real report.
static void test_location_and_tag_report_rules() {
  TEST_ASSERT_EQUAL_UINT8(22, kMaxTagRecords);
  TEST_ASSERT_TRUE(isUplinkType(MSG_LOCATION));
  TEST_ASSERT_TRUE(isUplinkType(MSG_TAG_REPORT));
  TEST_ASSERT_FALSE(defaultAck(MSG_LOCATION));
  TEST_ASSERT_FALSE(defaultAck(MSG_TAG_REPORT));
  TEST_ASSERT_EQUAL_UINT8(3, defaultPriority(MSG_LOCATION));
  TEST_ASSERT_EQUAL_UINT8(2, defaultPriority(MSG_TAG_REPORT));

  uint8_t out[kMaxFrameSize];
  Frame f;
  initFrame(f, MSG_LOCATION);
  f.body.location.lat_e7 = 315590000;
  f.body.location.lon_e7 = 354732000;
  f.body.location.satellites = 0;  // no fix: never sent
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));
  f.body.location.satellites = 5;
  TEST_ASSERT_EQUAL_INT((int)(kHeaderSize + 13), encode(f, out, sizeof(out)));
  f.body.location.lon_e7 = kMaxLonE7 + 1;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));

  initFrame(f, MSG_TAG_REPORT);
  f.body.tags.fix_age_s = kFixAgeStale;  // no position: still a valid report
  f.body.tags.count = kMaxTagRecords;
  for (uint8_t i = 0; i < kMaxTagRecords; i++) {
    f.body.tags.tags[i].tag_id = 0x10000001u + i;
    f.body.tags.tags[i].rssi = -127;
  }
  TEST_ASSERT_EQUAL_INT((int)kMaxFrameSize, encode(f, out, sizeof(out)));
  f.body.tags.tags[3].rssi = 1;  // BLE RSSI is never positive
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));
  f.body.tags.tags[3].rssi = -128;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));
  f.body.tags.tags[3].rssi = -60;
  f.body.tags.count = kMaxTagRecords + 1;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));
}

static void test_location_and_tag_report_json() {
  std::vector<Vector> vs = loadVectors();
  char buf[kJsonMaxSize];
  int checked = 0;
  for (size_t i = 0; i < vs.size(); i++) {
    if (!vs[i].error.empty()) continue;
    std::vector<uint8_t> in = unhex(vs[i].hex);
    Frame f;
    TEST_ASSERT_EQUAL_INT(OK, decode(in.data(), in.size(), f));
    TEST_ASSERT_GREATER_THAN(0, frameToJson(f, buf, sizeof(buf)));
    if (vs[i].name == "location_dead_sea_below_sea_level") {
      TEST_ASSERT_NOT_NULL(strstr(buf, "\"type\":\"LOCATION\""));
      TEST_ASSERT_NOT_NULL(
          strstr(buf, "\"lat_e7\":315590000,\"lon_e7\":354732000,\"alt_m\":-430,\"satellites\":9,\"fix_age_s\":2"));
      checked++;
    }
    if (vs[i].name == "tag_report_three_tags") {
      TEST_ASSERT_NOT_NULL(strstr(buf, "{\"tag_id\":\"0000a1b2\",\"rssi\":-48,\"age_s\":0}"));
      TEST_ASSERT_NOT_NULL(strstr(buf, "{\"tag_id\":\"deadbeef\",\"rssi\":-90,\"age_s\":12}]"));
      checked++;
    }
    if (vs[i].name == "tag_report_none_heard") {
      TEST_ASSERT_NOT_NULL(strstr(buf, "\"tags\":[]"));
      checked++;
    }
  }
  TEST_ASSERT_EQUAL_INT(3, checked);
}

// MeshCore's fallback clock starts at 15.05.2024: an unset clock must count as unsynced.
static void test_meshcore_fallback_clock_is_below_the_synced_cutoff() {
  TEST_ASSERT_TRUE(1715770351UL < kMinSyncedUnixTime);
  TEST_ASSERT_TRUE(1764000000UL >= kMinSyncedUnixTime);  // the golden vectors' time, 24.11.2025
}

void run_frame_tests() {
  RUN_TEST(test_meshcore_fallback_clock_is_below_the_synced_cutoff);
  RUN_TEST(test_vectors_file_is_found);
  RUN_TEST(test_valid_vectors_decode_and_reencode_identically);
  RUN_TEST(test_invalid_vectors_fail_for_the_recorded_reason);
  RUN_TEST(test_hand_checked_heartbeat_from_structs);
  RUN_TEST(test_init_frame_applies_contract_defaults);
  RUN_TEST(test_encoder_rejects_what_the_decoder_would);
  RUN_TEST(test_size_limits);
  RUN_TEST(test_config_tlv_helpers);
  RUN_TEST(test_every_truncation_of_self_delimiting_frames_is_rejected);
  RUN_TEST(test_json_has_scaled_values_and_null_for_failures);
  RUN_TEST(test_location_and_tag_report_rules);
  RUN_TEST(test_location_and_tag_report_json);
}
