// Edge node configuration: defaults and ranges from data-model.md.
#include <unity.h>

#include "solaris/edge/node_config.h"
#include "solaris/frame.h"

using namespace solaris;
using namespace solaris::edge;

void setUp() {}
void tearDown() {}

static void test_defaults_match_data_model() {
  NodeConfig c = defaultNodeConfig();
  TEST_ASSERT_EQUAL_UINT16(1, c.config_version);
  TEST_ASSERT_EQUAL_UINT32(900, c.report_interval_s);
  TEST_ASSERT_EQUAL_UINT8(4, c.heartbeat_every_n);
  TEST_ASSERT_EQUAL_UINT16(3400, c.low_batt_mv);
  TEST_ASSERT_EQUAL_UINT8(4, c.low_batt_interval_mult);
  TEST_ASSERT_EQUAL_UINT16(1500, c.rx_window_ms);
  TEST_ASSERT_EQUAL_UINT8(3, c.retry_limit);
  TEST_ASSERT_EQUAL_UINT8(6, c.ttl_hops);
  TEST_ASSERT_EQUAL_UINT16(proto::defaultAckPolicy(), c.ack_policy);
}

static void test_defaults_are_valid() {
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(defaultNodeConfig()));
}

// Each field: its min and max pass, one step outside fails with that field's name.
static void test_report_interval_bounds() {
  NodeConfig c = defaultNodeConfig();
  c.report_interval_s = 60;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.report_interval_s = 86400;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.report_interval_s = 59;
  TEST_ASSERT_EQUAL(FIELD_REPORT_INTERVAL_S, validate(c));
  c.report_interval_s = 0;  // the spec's own example of an invalid config
  TEST_ASSERT_EQUAL(FIELD_REPORT_INTERVAL_S, validate(c));
  c.report_interval_s = 86401;
  TEST_ASSERT_EQUAL(FIELD_REPORT_INTERVAL_S, validate(c));
}

static void test_heartbeat_bounds() {
  NodeConfig c = defaultNodeConfig();
  c.heartbeat_every_n = 1;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.heartbeat_every_n = 96;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.heartbeat_every_n = 0;
  TEST_ASSERT_EQUAL(FIELD_HEARTBEAT_EVERY_N, validate(c));
  c.heartbeat_every_n = 97;
  TEST_ASSERT_EQUAL(FIELD_HEARTBEAT_EVERY_N, validate(c));
}

static void test_low_batt_bounds() {
  NodeConfig c = defaultNodeConfig();
  c.low_batt_mv = 2800;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.low_batt_mv = 4200;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.low_batt_mv = 2799;
  TEST_ASSERT_EQUAL(FIELD_LOW_BATT_MV, validate(c));
  c.low_batt_mv = 4201;
  TEST_ASSERT_EQUAL(FIELD_LOW_BATT_MV, validate(c));

  c = defaultNodeConfig();
  c.low_batt_interval_mult = 1;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.low_batt_interval_mult = 16;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.low_batt_interval_mult = 0;
  TEST_ASSERT_EQUAL(FIELD_LOW_BATT_INTERVAL_MULT, validate(c));
  c.low_batt_interval_mult = 17;
  TEST_ASSERT_EQUAL(FIELD_LOW_BATT_INTERVAL_MULT, validate(c));
}

static void test_radio_bounds() {
  NodeConfig c = defaultNodeConfig();
  c.rx_window_ms = 200;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.rx_window_ms = 10000;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.rx_window_ms = 199;
  TEST_ASSERT_EQUAL(FIELD_RX_WINDOW_MS, validate(c));
  c.rx_window_ms = 10001;
  TEST_ASSERT_EQUAL(FIELD_RX_WINDOW_MS, validate(c));

  c = defaultNodeConfig();
  c.retry_limit = 0;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.retry_limit = 8;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.retry_limit = 9;
  TEST_ASSERT_EQUAL(FIELD_RETRY_LIMIT, validate(c));

  c = defaultNodeConfig();
  c.ttl_hops = 1;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.ttl_hops = 16;
  TEST_ASSERT_EQUAL(FIELD_NONE, validate(c));
  c.ttl_hops = 0;
  TEST_ASSERT_EQUAL(FIELD_TTL_HOPS, validate(c));
  c.ttl_hops = 17;
  TEST_ASSERT_EQUAL(FIELD_TTL_HOPS, validate(c));
}

static void test_field_names() {
  TEST_ASSERT_EQUAL_STRING("report_interval_s", configFieldName(FIELD_REPORT_INTERVAL_S));
  TEST_ASSERT_EQUAL_STRING("ttl_hops", configFieldName(FIELD_TTL_HOPS));
  TEST_ASSERT_EQUAL_STRING("none", configFieldName(FIELD_NONE));
}

// FR-004: a low battery stretches the interval by low_batt_interval_mult.
static void test_effective_interval() {
  NodeConfig c = defaultNodeConfig();
  TEST_ASSERT_EQUAL_UINT32(900, effectiveIntervalS(c, false));
  TEST_ASSERT_EQUAL_UINT32(3600, effectiveIntervalS(c, true));
  c.report_interval_s = 86400;
  c.low_batt_interval_mult = 16;
  TEST_ASSERT_EQUAL_UINT32(1382400, effectiveIntervalS(c, true));  // largest case, no overflow
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_defaults_match_data_model);
  RUN_TEST(test_defaults_are_valid);
  RUN_TEST(test_report_interval_bounds);
  RUN_TEST(test_heartbeat_bounds);
  RUN_TEST(test_low_batt_bounds);
  RUN_TEST(test_radio_bounds);
  RUN_TEST(test_field_names);
  RUN_TEST(test_effective_interval);
  return UNITY_END();
}
