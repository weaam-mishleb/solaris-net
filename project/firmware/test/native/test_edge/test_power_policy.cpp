// Edge power decisions: low-battery hysteresis and sleep time.
#include <unity.h>

#include "solaris/edge/power_policy.h"

using namespace solaris::edge;

static BatteryReading cell(uint16_t mv) {
  BatteryReading b;
  b.present = true;
  b.charging = false;
  b.mv = mv;
  b.percent = 50;
  return b;
}

static void test_enters_low_below_threshold() {
  NodeConfig c = defaultNodeConfig();  // low_batt_mv = 3400
  TEST_ASSERT_FALSE(updateLowBattery(false, cell(3400), c));
  TEST_ASSERT_TRUE(updateLowBattery(false, cell(3399), c));
}

static void test_leaves_low_only_above_hysteresis() {
  NodeConfig c = defaultNodeConfig();
  TEST_ASSERT_TRUE(updateLowBattery(true, cell(3400), c));   // back at the threshold: still low
  TEST_ASSERT_TRUE(updateLowBattery(true, cell(3499), c));
  TEST_ASSERT_FALSE(updateLowBattery(true, cell(3500), c));  // 3400 + 100
}

static void test_inside_band_keeps_state() {
  NodeConfig c = defaultNodeConfig();
  TEST_ASSERT_FALSE(updateLowBattery(false, cell(3450), c));
  TEST_ASSERT_TRUE(updateLowBattery(true, cell(3450), c));
}

static void test_unknown_battery_keeps_state() {
  NodeConfig c = defaultNodeConfig();
  BatteryReading none = cell(0);
  TEST_ASSERT_TRUE(updateLowBattery(true, none, c));
  TEST_ASSERT_FALSE(updateLowBattery(false, none, c));
  BatteryReading missing = cell(3000);  // a voltage, but no cell detected (USB only)
  missing.present = false;
  TEST_ASSERT_FALSE(updateLowBattery(false, missing, c));
}

static void test_threshold_follows_config() {
  NodeConfig c = defaultNodeConfig();
  c.low_batt_mv = 3600;
  TEST_ASSERT_TRUE(updateLowBattery(false, cell(3550), c));
  TEST_ASSERT_FALSE(updateLowBattery(true, cell(3700), c));
}

static void test_sleep_subtracts_awake_time() {
  NodeConfig c = defaultNodeConfig();  // 900 s
  TEST_ASSERT_EQUAL_UINT64(900000000ULL, sleepTimeUs(c, false, 0));
  TEST_ASSERT_EQUAL_UINT64(897750000ULL, sleepTimeUs(c, false, 2250));  // 2.25 s awake
}

static void test_low_battery_sleeps_longer() {
  NodeConfig c = defaultNodeConfig();  // x4 when low
  TEST_ASSERT_EQUAL_UINT64(3600000000ULL - 2000000ULL, sleepTimeUs(c, true, 2000));
}

static void test_sleep_never_below_minimum() {
  NodeConfig c = defaultNodeConfig();
  c.report_interval_s = 60;
  TEST_ASSERT_EQUAL_UINT64((uint64_t)kMinSleepMs * 1000, sleepTimeUs(c, false, 59500));
  TEST_ASSERT_EQUAL_UINT64((uint64_t)kMinSleepMs * 1000, sleepTimeUs(c, false, 120000));
}

static void test_longest_sleep_fits() {
  NodeConfig c = defaultNodeConfig();
  c.report_interval_s = 86400;
  c.low_batt_interval_mult = 16;  // 16 days, more than fits in 32-bit microseconds
  TEST_ASSERT_EQUAL_UINT64(86400ULL * 16 * 1000000ULL, sleepTimeUs(c, true, 0));
}

void run_power_policy_tests() {
  RUN_TEST(test_enters_low_below_threshold);
  RUN_TEST(test_leaves_low_only_above_hysteresis);
  RUN_TEST(test_inside_band_keeps_state);
  RUN_TEST(test_unknown_battery_keeps_state);
  RUN_TEST(test_threshold_follows_config);
  RUN_TEST(test_sleep_subtracts_awake_time);
  RUN_TEST(test_low_battery_sleeps_longer);
  RUN_TEST(test_sleep_never_below_minimum);
  RUN_TEST(test_longest_sleep_fits);
}
