#include <math.h>
#include <string.h>
#include <unity.h>

#include "solaris/frame_json.h"
#include "solaris/protocol.h"

using namespace solaris::proto;

// Test vectors. The same bytes are checked by tools/solaris_protocol.py and
// listed in docs/mesh/protocol-v1.md, so all implementations agree.
static const uint8_t kBatteryVector[] = {
    0x01, 0x03, 0x01, 0x44, 0x33, 0x22, 0x11, 0x00, 0x00, 0x00, 0x00,
    0x02, 0x01, 0x00, 0xF1, 0x53, 0x65, 0x93, 0x0F, 0x55, 0x00};

static const uint8_t kSensorVector[] = {
    0x01, 0x01, 0x00, 0xD4, 0xC3, 0xB2, 0xA1, 0x00, 0x00, 0x00, 0x00, 0x07, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x02, 0x01, 0x01, 0x00, 0x00, 0xBC, 0x41, 0x02, 0x02, 0x00, 0x00, 0x75, 0x42};

void setUp() {}
void tearDown() {}

static Frame batteryFrame() {
  Frame f;
  initFrame(f, MSG_BATTERY_STATUS, kDestGateway);
  f.header.flags = kFlagAckRequested;
  f.header.src_id = 0x11223344;
  f.header.seq = 0x0102;
  f.header.timestamp = 1700000000;
  f.body.battery.battery_mv = 3987;
  f.body.battery.percent = 85;
  f.body.battery.flags = 0;
  return f;
}

static Frame sensorFrame() {
  Frame f;
  initFrame(f, MSG_SENSOR_DATA, kDestGateway);
  f.header.src_id = 0xA1B2C3D4;
  f.header.seq = 7;
  f.body.sensor.count = 2;
  f.body.sensor.readings[0].sensor_id = 1;
  f.body.sensor.readings[0].kind = SENSOR_TEMPERATURE_C;
  f.body.sensor.readings[0].value = 23.5f;
  f.body.sensor.readings[1].sensor_id = 2;
  f.body.sensor.readings[1].kind = SENSOR_HUMIDITY_PCT;
  f.body.sensor.readings[1].value = 61.25f;
  return f;
}

static void test_battery_vector_encodes_exactly() {
  uint8_t buf[kMaxFrameSize];
  int len = encode(batteryFrame(), buf, sizeof(buf));
  TEST_ASSERT_EQUAL_INT(sizeof(kBatteryVector), len);
  TEST_ASSERT_EQUAL_HEX8_ARRAY(kBatteryVector, buf, sizeof(kBatteryVector));
}

static void test_battery_vector_decodes() {
  Frame f;
  TEST_ASSERT_EQUAL_INT(OK, decode(kBatteryVector, sizeof(kBatteryVector), f));
  TEST_ASSERT_EQUAL_UINT8(MSG_BATTERY_STATUS, f.header.msg_type);
  TEST_ASSERT_EQUAL_HEX32(0x11223344, f.header.src_id);
  TEST_ASSERT_EQUAL_HEX32(kDestGateway, f.header.dst_id);
  TEST_ASSERT_EQUAL_UINT16(0x0102, f.header.seq);
  TEST_ASSERT_EQUAL_UINT32(1700000000u, f.header.timestamp);
  TEST_ASSERT_TRUE(f.header.flags & kFlagAckRequested);
  TEST_ASSERT_EQUAL_UINT16(3987, f.body.battery.battery_mv);
  TEST_ASSERT_EQUAL_UINT8(85, f.body.battery.percent);
}

static void test_sensor_vector_round_trip() {
  uint8_t buf[kMaxFrameSize];
  int len = encode(sensorFrame(), buf, sizeof(buf));
  TEST_ASSERT_EQUAL_INT(sizeof(kSensorVector), len);
  TEST_ASSERT_EQUAL_HEX8_ARRAY(kSensorVector, buf, sizeof(kSensorVector));

  Frame f;
  TEST_ASSERT_EQUAL_INT(OK, decode(buf, (size_t)len, f));
  TEST_ASSERT_EQUAL_UINT8(2, f.body.sensor.count);
  TEST_ASSERT_EQUAL_FLOAT(23.5f, f.body.sensor.readings[0].value);
  TEST_ASSERT_EQUAL_UINT8(SENSOR_HUMIDITY_PCT, f.body.sensor.readings[1].kind);
  TEST_ASSERT_EQUAL_FLOAT(61.25f, f.body.sensor.readings[1].value);
}

// Builds one valid frame of each type with non-zero fields.
static Frame sampleOf(MsgType t) {
  Frame f;
  initFrame(f, t, 0x0BADF00D);
  f.header.src_id = 0xCAFE0001;
  f.header.seq = 65535;
  f.header.timestamp = 0xFFFFFFFE;
  f.header.flags = kFlagHighPriority | (2 << kAttemptShift);
  switch (t) {
    case MSG_SENSOR_DATA:
      f.body.sensor.count = 1;
      f.body.sensor.readings[0].sensor_id = 9;
      f.body.sensor.readings[0].kind = SENSOR_PRESSURE_HPA;
      f.body.sensor.readings[0].value = 1013.25f;
      break;
    case MSG_DEVICE_STATUS:
      f.body.device.fw_major = 1;
      f.body.device.fw_minor = 2;
      f.body.device.fw_patch = 3;
      f.body.device.status_code = 0x0042;
      f.body.device.uptime_s = 86400;
      f.body.device.battery_mv = 4100;
      break;
    case MSG_BATTERY_STATUS:
      f.body.battery.battery_mv = 3300;
      f.body.battery.percent = kBatteryPercentUnknown;
      f.body.battery.flags = kBatteryCharging | kBatteryExternalPower;
      break;
    case MSG_HEARTBEAT:
      f.body.heartbeat.uptime_s = 123456;
      f.body.heartbeat.battery_mv = 3700;
      break;
    case MSG_CONFIG_UPDATE:
      f.body.config.count = 2;
      f.body.config.items[0].key = 1;
      f.body.config.items[0].value = 900;
      f.body.config.items[1].key = 2;
      f.body.config.items[1].value = -5;
      break;
    case MSG_COMMAND:
      f.body.command.command_id = 4;
      f.body.command.arg_len = 3;
      f.body.command.args[0] = 0xAA;
      f.body.command.args[1] = 0xBB;
      f.body.command.args[2] = 0xCC;
      break;
    case MSG_ACK:
      f.body.ack.acked_seq = 4242;
      f.body.ack.result = 0;
      break;
    case MSG_ERROR:
      f.body.error.error_code = 0x1001;
      f.body.error.detail_len = 5;
      memcpy(f.body.error.detail, "bme28", 5);
      break;
    case MSG_NETWORK_STATUS:
      f.body.network.last_rssi_dbm = -117;
      f.body.network.last_snr_q4 = -30;
      f.body.network.rx_count = 1000;
      f.body.network.tx_count = 900;
      f.body.network.fail_count = 7;
      f.body.network.neighbor_count = 3;
      break;
    case MSG_LOCATION:
      f.body.location.lat_e7 = 320853000;   // 32.0853 N
      f.body.location.lon_e7 = 347818000;   // 34.7818 E
      f.body.location.alt_m = -12;
      f.body.location.satellites = 8;
      break;
  }
  return f;
}

static const MsgType kAllTypes[] = {MSG_SENSOR_DATA, MSG_DEVICE_STATUS, MSG_BATTERY_STATUS,
                                    MSG_HEARTBEAT, MSG_CONFIG_UPDATE, MSG_COMMAND, MSG_ACK,
                                    MSG_ERROR, MSG_NETWORK_STATUS, MSG_LOCATION};

static void test_every_type_round_trips_byte_for_byte() {
  for (size_t i = 0; i < sizeof(kAllTypes) / sizeof(kAllTypes[0]); i++) {
    Frame in = sampleOf(kAllTypes[i]);
    uint8_t a[kMaxFrameSize], b[kMaxFrameSize];
    int len_a = encode(in, a, sizeof(a));
    TEST_ASSERT_GREATER_THAN_MESSAGE(0, len_a, msgTypeName(kAllTypes[i]));

    Frame out;
    TEST_ASSERT_EQUAL_INT_MESSAGE(OK, decode(a, (size_t)len_a, out), msgTypeName(kAllTypes[i]));
    TEST_ASSERT_EQUAL_UINT8(kAllTypes[i], out.header.msg_type);
    TEST_ASSERT_EQUAL_HEX32(0x0BADF00D, out.header.dst_id);
    TEST_ASSERT_EQUAL_UINT8(2, attemptOf(out.header));

    int len_b = encode(out, b, sizeof(b));
    TEST_ASSERT_EQUAL_INT(len_a, len_b);
    TEST_ASSERT_EQUAL_HEX8_ARRAY_MESSAGE(a, b, (size_t)len_a, msgTypeName(kAllTypes[i]));
  }
}

static void test_every_truncation_is_rejected() {
  for (size_t i = 0; i < sizeof(kAllTypes) / sizeof(kAllTypes[0]); i++) {
    uint8_t buf[kMaxFrameSize];
    int len = encode(sampleOf(kAllTypes[i]), buf, sizeof(buf));
    for (int cut = 0; cut < len; cut++) {
      Frame f;
      TEST_ASSERT_EQUAL_INT_MESSAGE(ERR_TRUNCATED, decode(buf, (size_t)cut, f), msgTypeName(kAllTypes[i]));
    }
  }
}

static void test_trailing_bytes_are_ignored_for_forward_compat() {
  uint8_t buf[sizeof(kBatteryVector) + 4];
  memcpy(buf, kBatteryVector, sizeof(kBatteryVector));
  memset(buf + sizeof(kBatteryVector), 0xEE, 4);
  Frame f;
  TEST_ASSERT_EQUAL_INT(OK, decode(buf, sizeof(buf), f));
  TEST_ASSERT_EQUAL_UINT16(3987, f.body.battery.battery_mv);
}

static void test_bad_version_and_unknown_type() {
  uint8_t buf[sizeof(kBatteryVector)];
  memcpy(buf, kBatteryVector, sizeof(buf));
  Frame f;
  buf[0] = 2;
  TEST_ASSERT_EQUAL_INT(ERR_BAD_VERSION, decode(buf, sizeof(buf), f));
  buf[0] = 1;
  buf[1] = 0x7F;
  TEST_ASSERT_EQUAL_INT(ERR_UNKNOWN_TYPE, decode(buf, sizeof(buf), f));

  Frame g = batteryFrame();
  g.header.msg_type = 0x7F;
  uint8_t out[kMaxFrameSize];
  TEST_ASSERT_EQUAL_INT(ERR_UNKNOWN_TYPE, encode(g, out, sizeof(out)));
}

static void test_out_of_range_fields_are_rejected() {
  uint8_t out[kMaxFrameSize];
  Frame f = batteryFrame();
  f.body.battery.percent = 150;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(f, out, sizeof(out)));

  uint8_t buf[sizeof(kBatteryVector)];
  memcpy(buf, kBatteryVector, sizeof(buf));
  buf[19] = 150;  // percent byte
  Frame d;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, decode(buf, sizeof(buf), d));

  Frame s = sensorFrame();
  s.body.sensor.count = kMaxReadings + 1;
  TEST_ASSERT_EQUAL_INT(ERR_FIELD_RANGE, encode(s, out, sizeof(out)));
}

static void test_small_buffer_is_reported() {
  uint8_t out[10];
  TEST_ASSERT_EQUAL_INT(ERR_BUFFER_TOO_SMALL, encode(batteryFrame(), out, sizeof(out)));
}

static void test_largest_sensor_frame_fits_meshcore_limit() {
  Frame f = sensorFrame();
  f.body.sensor.count = kMaxReadings;
  uint8_t out[kMaxFrameSize];
  int len = encode(f, out, sizeof(out));
  TEST_ASSERT_GREATER_THAN(0, len);
  TEST_ASSERT_LESS_OR_EQUAL(165, len);
}

static void test_json_matches_python_field_names() {
  Frame f;
  TEST_ASSERT_EQUAL_INT(OK, decode(kBatteryVector, sizeof(kBatteryVector), f));
  char buf[512];
  int n = frameToJson(f, buf, sizeof(buf));
  TEST_ASSERT_GREATER_THAN(0, n);
  TEST_ASSERT_EQUAL_STRING(
      "{\"type\":\"battery_status\",\"src\":\"11223344\",\"dst\":\"00000000\",\"seq\":258,"
      "\"timestamp\":1700000000,\"ack_requested\":true,\"high_priority\":false,\"attempt\":0,"
      "\"body\":{\"battery_mv\":3987,\"percent\":85,\"flags\":0}}",
      buf);

  char tiny[20];
  TEST_ASSERT_EQUAL_INT(-1, frameToJson(f, tiny, sizeof(tiny)));
}

static void test_json_handles_non_finite_values() {
  Frame f = sensorFrame();
  f.body.sensor.readings[0].value = NAN;
  f.body.sensor.readings[1].value = INFINITY;
  char buf[kJsonMaxSize];
  TEST_ASSERT_GREATER_THAN(0, frameToJson(f, buf, sizeof(buf)));
  TEST_ASSERT_NOT_NULL(strstr(buf, "\"value\":null},{"));
  TEST_ASSERT_NULL(strstr(buf, "nan"));
  TEST_ASSERT_NULL(strstr(buf, "inf"));
}

static void test_json_fits_max_size_for_largest_frames() {
  char buf[kJsonMaxSize];
  for (size_t i = 0; i < sizeof(kAllTypes) / sizeof(kAllTypes[0]); i++) {
    Frame f = sampleOf(kAllTypes[i]);
    if (kAllTypes[i] == MSG_SENSOR_DATA) {
      f.body.sensor.count = kMaxReadings;
      for (uint8_t r = 0; r < kMaxReadings; r++) {
        f.body.sensor.readings[r].sensor_id = 255;
        f.body.sensor.readings[r].kind = SENSOR_TEMPERATURE_C;
        f.body.sensor.readings[r].value = -3.4e38f;  // longest %g output
      }
    }
    if (kAllTypes[i] == MSG_ERROR) {
      f.body.error.detail_len = kMaxErrorDetail;
      memset(f.body.error.detail, '"', kMaxErrorDetail);  // worst case: every char escaped
    }
    TEST_ASSERT_GREATER_THAN_MESSAGE(0, frameToJson(f, buf, sizeof(buf)), msgTypeName(kAllTypes[i]));
  }
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_json_matches_python_field_names);
  RUN_TEST(test_json_handles_non_finite_values);
  RUN_TEST(test_json_fits_max_size_for_largest_frames);
  RUN_TEST(test_battery_vector_encodes_exactly);
  RUN_TEST(test_battery_vector_decodes);
  RUN_TEST(test_sensor_vector_round_trip);
  RUN_TEST(test_every_type_round_trips_byte_for_byte);
  RUN_TEST(test_every_truncation_is_rejected);
  RUN_TEST(test_trailing_bytes_are_ignored_for_forward_compat);
  RUN_TEST(test_bad_version_and_unknown_type);
  RUN_TEST(test_out_of_range_fields_are_rejected);
  RUN_TEST(test_small_buffer_is_reported);
  RUN_TEST(test_largest_sensor_frame_fits_meshcore_limit);
  return UNITY_END();
}
