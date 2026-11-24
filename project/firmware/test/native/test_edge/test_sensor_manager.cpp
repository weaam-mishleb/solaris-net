// Edge Sensor Manager on fake drivers: scaling, failures, range checks.
#include <math.h>
#include <unity.h>

#include "solaris/edge/sensor_manager.h"

using namespace solaris;
using namespace solaris::edge;

// Returns whatever the test puts in `next`, and counts begin()/read() calls.
class FakeDriver : public SensorDriver {
 public:
  explicit FakeDriver(bool present = true) : present_(present), n(0), begins(0) {}
  const char* name() const override { return "fake"; }
  bool begin() override {
    begins++;
    return present_;
  }
  size_t read(Measurement* out, size_t cap) override {
    size_t k = n < cap ? n : cap;
    for (size_t i = 0; i < k; i++) out[i] = next[i];
    return k;
  }
  void set(size_t i, uint8_t id, uint8_t type, double value, bool ok = true) {
    next[i].sensor_id = id;
    next[i].sensor_type = type;
    next[i].value = value;
    next[i].ok = ok;
    if (i + 1 > n) n = i + 1;
  }

  bool present_;
  Measurement next[30];
  size_t n;
  int begins;
};

static const uint8_t T_TEMP = proto::SENSOR_TEMPERATURE, T_HUM = proto::SENSOR_HUMIDITY,
                     T_PRESS = proto::SENSOR_PRESSURE, T_LUX = proto::SENSOR_ILLUMINANCE;

// ---- Processing --------------------------------------------------------------

static void test_scaling_uses_the_registry() {
  int32_t v;
  TEST_ASSERT_TRUE(toScaled(T_TEMP, 23.456, v));
  TEST_ASSERT_EQUAL_INT32(2346, v);  // 10^-2 degC, rounded
  TEST_ASSERT_TRUE(toScaled(T_TEMP, -12.344, v));
  TEST_ASSERT_EQUAL_INT32(-1234, v);
  TEST_ASSERT_TRUE(toScaled(T_HUM, 55.5, v));
  TEST_ASSERT_EQUAL_INT32(5550, v);
  TEST_ASSERT_TRUE(toScaled(T_PRESS, 1013.25, v));
  TEST_ASSERT_EQUAL_INT32(101325, v);
  TEST_ASSERT_TRUE(toScaled(T_LUX, 1234.4, v));
  TEST_ASSERT_EQUAL_INT32(1234, v);  // scale 1
}

static void test_scaling_rejects_what_cannot_be_sent() {
  int32_t v;
  TEST_ASSERT_FALSE(toScaled(0x7F, 1.0, v));        // not in the registry
  TEST_ASSERT_FALSE(toScaled(T_TEMP, NAN, v));
  TEST_ASSERT_FALSE(toScaled(T_TEMP, INFINITY, v));
  TEST_ASSERT_FALSE(toScaled(T_TEMP, 3.0e8, v));    // 3e10 does not fit int32
  TEST_ASSERT_FALSE(toScaled(T_LUX, -2147483648.0, v));  // INT32_MIN is reserved
}

// ---- Validation --------------------------------------------------------------

static void test_valid_range_bounds() {
  TEST_ASSERT_TRUE(inValidRange(T_TEMP, -40.0));
  TEST_ASSERT_TRUE(inValidRange(T_TEMP, 85.0));
  TEST_ASSERT_FALSE(inValidRange(T_TEMP, -40.01));
  TEST_ASSERT_FALSE(inValidRange(T_TEMP, 85.01));
  TEST_ASSERT_TRUE(inValidRange(T_HUM, 0.0));
  TEST_ASSERT_FALSE(inValidRange(T_HUM, 100.5));
  TEST_ASSERT_FALSE(inValidRange(T_PRESS, 250.0));
  TEST_ASSERT_FALSE(inValidRange(0x7F, 1.0));
}

// ---- Whole pipeline ----------------------------------------------------------

static void test_good_readings_make_a_clean_report() {
  FakeDriver bme;
  bme.set(0, 1, T_TEMP, 21.5);
  bme.set(1, 2, T_HUM, 40.25);
  bme.set(2, 3, T_PRESS, 1009.8);
  SensorManager sm;
  TEST_ASSERT_TRUE(sm.add(&bme));

  SensorReport r = sm.collect();
  TEST_ASSERT_EQUAL_UINT8(3, r.data.count);
  TEST_ASSERT_EQUAL_UINT8(1, r.data.records[0].sensor_id);
  TEST_ASSERT_EQUAL_UINT8(T_TEMP, r.data.records[0].sensor_type);
  TEST_ASSERT_EQUAL_INT32(2150, r.data.records[0].value);
  TEST_ASSERT_EQUAL_INT32(4025, r.data.records[1].value);
  TEST_ASSERT_EQUAL_INT32(100980, r.data.records[2].value);
  TEST_ASSERT_EQUAL_UINT8(0, r.status);
  TEST_ASSERT_EQUAL_UINT8(0, r.failed);
  TEST_ASSERT_EQUAL_UINT8(0, r.out_of_range);
}

static void test_failed_read_is_int32_min_and_a_fault() {
  FakeDriver bme;
  bme.set(0, 1, T_TEMP, 0, false);
  bme.set(1, 2, T_HUM, 50.0);
  SensorManager sm;
  sm.add(&bme);

  SensorReport r = sm.collect();
  TEST_ASSERT_EQUAL_UINT8(2, r.data.count);
  TEST_ASSERT_EQUAL_INT32(proto::kSensorReadFailure, r.data.records[0].value);
  TEST_ASSERT_EQUAL_INT32(5000, r.data.records[1].value);  // the other reading still goes out
  TEST_ASSERT_EQUAL_UINT8(proto::kStatusSensorFault, r.status);
  TEST_ASSERT_EQUAL_UINT8(1, r.failed);
  TEST_ASSERT_EQUAL_HEX8(0x01, r.fault_mask);  // only the failed record
}

static void test_nan_or_unknown_type_counts_as_failed() {
  FakeDriver d;
  d.set(0, 1, T_TEMP, NAN);
  d.set(1, 9, 0x7F, 3.0);
  SensorManager sm;
  sm.add(&d);

  SensorReport r = sm.collect();
  TEST_ASSERT_EQUAL_INT32(proto::kSensorReadFailure, r.data.records[0].value);
  TEST_ASSERT_EQUAL_INT32(proto::kSensorReadFailure, r.data.records[1].value);
  TEST_ASSERT_EQUAL_UINT8(2, r.failed);
}

// FR-002: out of range is flagged, but the value is still sent.
static void test_out_of_range_keeps_value_and_flags_fault() {
  FakeDriver d;
  d.set(0, 1, T_TEMP, 90.0);
  SensorManager sm;
  sm.add(&d);

  SensorReport r = sm.collect();
  TEST_ASSERT_EQUAL_INT32(9000, r.data.records[0].value);
  TEST_ASSERT_EQUAL_UINT8(proto::kStatusSensorFault, r.status);
  TEST_ASSERT_EQUAL_UINT8(1, r.out_of_range);
  TEST_ASSERT_EQUAL_UINT8(0, r.failed);
  TEST_ASSERT_EQUAL_HEX8(0x01, r.fault_mask);
}

static void test_drivers_are_read_in_order_and_begin_counts_found() {
  FakeDriver a(true), b(false);
  a.set(0, 1, T_TEMP, 20.0);
  b.set(0, 4, T_LUX, 0, false);  // missing sensor still reports its failed reading
  SensorManager sm;
  sm.add(&a);
  sm.add(&b);

  TEST_ASSERT_EQUAL_UINT32(1, sm.begin());
  TEST_ASSERT_EQUAL(1, a.begins);
  TEST_ASSERT_EQUAL(1, b.begins);

  SensorReport r = sm.collect();
  TEST_ASSERT_EQUAL_UINT8(2, r.data.count);
  TEST_ASSERT_EQUAL_UINT8(1, r.data.records[0].sensor_id);
  TEST_ASSERT_EQUAL_UINT8(4, r.data.records[1].sensor_id);
  TEST_ASSERT_EQUAL_INT32(proto::kSensorReadFailure, r.data.records[1].value);
}

static void test_limits() {
  SensorManager sm;
  FakeDriver d[SensorManager::kMaxDrivers + 1];
  for (size_t i = 0; i < SensorManager::kMaxDrivers; i++) TEST_ASSERT_TRUE(sm.add(&d[i]));
  TEST_ASSERT_FALSE(sm.add(&d[SensorManager::kMaxDrivers]));
  TEST_ASSERT_FALSE(sm.add(0));

  // More measurements than one frame holds: the rest are counted as dropped.
  SensorManager one;
  FakeDriver big, extra;
  for (size_t i = 0; i < proto::kMaxSensorRecords; i++) big.set(i, (uint8_t)i, T_TEMP, 20.0);
  extra.set(0, 99, T_TEMP, 20.0);
  extra.set(1, 98, T_TEMP, 20.0);
  one.add(&big);
  one.add(&extra);
  SensorReport r = one.collect();
  TEST_ASSERT_EQUAL_UINT8(proto::kMaxSensorRecords, r.data.count);
  TEST_ASSERT_EQUAL_UINT8(2, r.dropped);
}

static void test_no_drivers_gives_empty_report() {
  SensorManager sm;
  SensorReport r = sm.collect();
  TEST_ASSERT_EQUAL_UINT8(0, r.data.count);
  TEST_ASSERT_EQUAL_UINT8(0, r.status);
}

void run_sensor_manager_tests() {
  RUN_TEST(test_scaling_uses_the_registry);
  RUN_TEST(test_scaling_rejects_what_cannot_be_sent);
  RUN_TEST(test_valid_range_bounds);
  RUN_TEST(test_good_readings_make_a_clean_report);
  RUN_TEST(test_failed_read_is_int32_min_and_a_fault);
  RUN_TEST(test_nan_or_unknown_type_counts_as_failed);
  RUN_TEST(test_out_of_range_keeps_value_and_flags_fault);
  RUN_TEST(test_drivers_are_read_in_order_and_begin_counts_found);
  RUN_TEST(test_limits);
  RUN_TEST(test_no_drivers_gives_empty_report);
}
