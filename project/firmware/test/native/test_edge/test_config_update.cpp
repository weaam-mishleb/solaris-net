// Config Manager: applying CONFIG_UPDATE TLV items to the node configuration.
#include <string.h>
#include <unity.h>

#include "solaris/edge/config_update.h"

using namespace solaris;
using namespace solaris::edge;

static proto::ConfigUpdate update(uint16_t version) {
  proto::ConfigUpdate u;
  memset(&u, 0, sizeof(u));
  u.config_version = version;
  return u;
}

static void addThreshold(proto::ConfigUpdate& u, uint8_t sensor_id, int32_t low, int32_t high) {
  uint8_t v[9];
  v[0] = sensor_id;
  memcpy(&v[1], &low, 4);   // the PC is little-endian, like the wire
  memcpy(&v[5], &high, 4);
  TEST_ASSERT_TRUE(proto::addConfigItem(u, proto::CFG_THRESHOLD, v, sizeof(v)));
}

static void test_applies_every_field() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  uint32_t interval = 300;
  uint8_t hb = 8, mult = 2, retries = 5, ttl = 4;
  uint16_t low = 3500, rx = 4000, ack = 0x0102;
  proto::addConfigItem(u, proto::CFG_REPORT_INTERVAL_S, &interval, 4);
  proto::addConfigItem(u, proto::CFG_HEARTBEAT_EVERY_N, &hb, 1);
  proto::addConfigItem(u, proto::CFG_LOW_BATT_MV, &low, 2);
  proto::addConfigItem(u, proto::CFG_LOW_BATT_INTERVAL_MULT, &mult, 1);
  proto::addConfigItem(u, proto::CFG_RX_WINDOW_MS, &rx, 2);
  proto::addConfigItem(u, proto::CFG_RETRY_LIMIT, &retries, 1);
  proto::addConfigItem(u, proto::CFG_TTL_HOPS, &ttl, 1);
  proto::addConfigItem(u, proto::CFG_ACK_POLICY, &ack, 2);

  ConfigUpdateOutcome o = applyConfigUpdate(cur, u, out);
  TEST_ASSERT_EQUAL(CONFIG_APPLIED, o.result);
  TEST_ASSERT_EQUAL_UINT16(2, out.config_version);
  TEST_ASSERT_EQUAL_UINT32(300, out.report_interval_s);
  TEST_ASSERT_EQUAL_UINT8(8, out.heartbeat_every_n);
  TEST_ASSERT_EQUAL_UINT16(3500, out.low_batt_mv);
  TEST_ASSERT_EQUAL_UINT8(2, out.low_batt_interval_mult);
  TEST_ASSERT_EQUAL_UINT16(4000, out.rx_window_ms);
  TEST_ASSERT_EQUAL_UINT8(5, out.retry_limit);
  TEST_ASSERT_EQUAL_UINT8(4, out.ttl_hops);
  TEST_ASSERT_EQUAL_HEX16(0x0102, out.ack_policy);
}

static void test_fields_not_in_the_update_are_kept() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  uint16_t rx = 3000;
  proto::addConfigItem(u, proto::CFG_RX_WINDOW_MS, &rx, 2);
  TEST_ASSERT_EQUAL(CONFIG_APPLIED, applyConfigUpdate(cur, u, out).result);
  TEST_ASSERT_EQUAL_UINT16(3000, out.rx_window_ms);
  TEST_ASSERT_EQUAL_UINT32(900, out.report_interval_s);
}

// The spec's own example: an interval of 0 is rejected, the old config stays.
static void test_out_of_range_rejects_the_whole_update() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  uint16_t rx = 3000;
  uint32_t zero = 0;
  proto::addConfigItem(u, proto::CFG_RX_WINDOW_MS, &rx, 2);
  proto::addConfigItem(u, proto::CFG_REPORT_INTERVAL_S, &zero, 4);

  ConfigUpdateOutcome o = applyConfigUpdate(cur, u, out);
  TEST_ASSERT_EQUAL(CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL(FIELD_REPORT_INTERVAL_S, o.field);
  TEST_ASSERT_EQUAL_UINT16(1500, out.rx_window_ms);  // not half-applied
  TEST_ASSERT_EQUAL_UINT16(1, out.config_version);
}

static void test_unknown_tag_is_ignored() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  uint8_t future[3] = {1, 2, 3};
  uint8_t ttl = 7;
  proto::addConfigItem(u, 0x7E, future, 3);
  proto::addConfigItem(u, proto::CFG_TTL_HOPS, &ttl, 1);
  TEST_ASSERT_EQUAL(CONFIG_APPLIED, applyConfigUpdate(cur, u, out).result);
  TEST_ASSERT_EQUAL_UINT8(7, out.ttl_hops);
}

static void test_wrong_length_or_cut_short_is_invalid() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  uint16_t two_bytes = 600;
  proto::addConfigItem(u, proto::CFG_REPORT_INTERVAL_S, &two_bytes, 2);  // needs 4
  ConfigUpdateOutcome o = applyConfigUpdate(cur, u, out);
  TEST_ASSERT_EQUAL(CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL(FIELD_FORMAT, o.field);

  proto::ConfigUpdate cut = update(2);
  uint8_t ttl = 7;
  proto::addConfigItem(cut, proto::CFG_TTL_HOPS, &ttl, 1);
  cut.tlv[cut.tlv_len++] = proto::CFG_RETRY_LIMIT;  // tag and length, value missing
  cut.tlv[cut.tlv_len++] = 1;
  o = applyConfigUpdate(cur, cut, out);
  TEST_ASSERT_EQUAL(CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL(FIELD_FORMAT, o.field);
}

static void test_old_or_repeated_version_changes_nothing() {
  NodeConfig cur = defaultNodeConfig(), out;
  cur.config_version = 5;
  proto::ConfigUpdate u = update(5);
  uint8_t ttl = 7;
  proto::addConfigItem(u, proto::CFG_TTL_HOPS, &ttl, 1);
  TEST_ASSERT_EQUAL(CONFIG_UNCHANGED, applyConfigUpdate(cur, u, out).result);
  TEST_ASSERT_EQUAL_UINT8(6, out.ttl_hops);
  u.config_version = 4;
  TEST_ASSERT_EQUAL(CONFIG_UNCHANGED, applyConfigUpdate(cur, u, out).result);
}

static void test_thresholds_add_and_replace() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  addThreshold(u, 1, -500, 3500);  // temperature -5.00 .. 35.00 degC
  addThreshold(u, 2, 2000, 9000);
  TEST_ASSERT_EQUAL(CONFIG_APPLIED, applyConfigUpdate(cur, u, out).result);
  TEST_ASSERT_EQUAL_UINT8(2, out.threshold_count);
  const Threshold* t = findThreshold(out, 1);
  TEST_ASSERT_NOT_NULL(t);
  TEST_ASSERT_EQUAL_INT32(-500, t->low);
  TEST_ASSERT_EQUAL_INT32(3500, t->high);
  TEST_ASSERT_NULL(findThreshold(out, 3));

  NodeConfig cur2 = out;
  proto::ConfigUpdate u2 = update(3);
  addThreshold(u2, 1, 0, 3000);  // same sensor: replaced, not added
  TEST_ASSERT_EQUAL(CONFIG_APPLIED, applyConfigUpdate(cur2, u2, out).result);
  TEST_ASSERT_EQUAL_UINT8(2, out.threshold_count);
  TEST_ASSERT_EQUAL_INT32(3000, findThreshold(out, 1)->high);
}

static void test_bad_thresholds_are_invalid() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(2);
  addThreshold(u, 1, 3000, 3000);  // low must be below high
  ConfigUpdateOutcome o = applyConfigUpdate(cur, u, out);
  TEST_ASSERT_EQUAL(CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL(FIELD_THRESHOLD, o.field);

  proto::ConfigUpdate full = update(2);
  for (uint8_t id = 1; id <= kMaxThresholds + 1; id++) addThreshold(full, id, 0, 100);
  o = applyConfigUpdate(cur, full, out);
  TEST_ASSERT_EQUAL(CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL(FIELD_THRESHOLD, o.field);
  TEST_ASSERT_EQUAL_UINT8(0, out.threshold_count);
}

static void test_empty_update_only_moves_the_version() {
  NodeConfig cur = defaultNodeConfig(), out;
  proto::ConfigUpdate u = update(9);
  TEST_ASSERT_EQUAL(CONFIG_APPLIED, applyConfigUpdate(cur, u, out).result);
  TEST_ASSERT_EQUAL_UINT16(9, out.config_version);
  TEST_ASSERT_EQUAL_UINT32(900, out.report_interval_s);
}

static void test_result_names() {
  TEST_ASSERT_EQUAL_STRING("applied", configUpdateResultName(CONFIG_APPLIED));
  TEST_ASSERT_EQUAL_STRING("invalid", configUpdateResultName(CONFIG_INVALID));
  TEST_ASSERT_EQUAL_STRING("format", configFieldName(FIELD_FORMAT));
}

void run_config_update_tests() {
  RUN_TEST(test_applies_every_field);
  RUN_TEST(test_fields_not_in_the_update_are_kept);
  RUN_TEST(test_out_of_range_rejects_the_whole_update);
  RUN_TEST(test_unknown_tag_is_ignored);
  RUN_TEST(test_wrong_length_or_cut_short_is_invalid);
  RUN_TEST(test_old_or_repeated_version_changes_nothing);
  RUN_TEST(test_thresholds_add_and_replace);
  RUN_TEST(test_bad_thresholds_are_invalid);
  RUN_TEST(test_empty_update_only_moves_the_version);
  RUN_TEST(test_result_names);
}
