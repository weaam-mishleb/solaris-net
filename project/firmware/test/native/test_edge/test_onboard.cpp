// Field demo: on-board sensor math, the project sensor types, and a full
// SENSOR_DATA from every on-board sensor through the codec and the JSON.
#include <math.h>
#include <string.h>
#include <unity.h>

#include "solaris/edge/onboard.h"
#include "solaris/edge/sensor_manager.h"
#include "solaris/frame.h"
#include "solaris/frame_json.h"

using namespace solaris;
using namespace solaris::edge;

static void test_barometric_altitude() {
  TEST_ASSERT_FLOAT_WITHIN(0.01, 0.0, baroAltitudeM(1013.25));
  TEST_ASSERT_FLOAT_WITHIN(5.0, 110.9, baroAltitudeM(1000.0));  // standard atmosphere
  TEST_ASSERT_FLOAT_WITHIN(5.0, 988.5, baroAltitudeM(900.0));
  TEST_ASSERT_FLOAT_WITHIN(0.5, 0.0, baroAltitudeM(1020.0, 1020.0));  // day's sea-level pressure
  TEST_ASSERT_TRUE(isnan(baroAltitudeM(0)));
}

static void test_heading() {
  TEST_ASSERT_FLOAT_WITHIN(0.01, 0.0, headingDeg(30, 0));
  TEST_ASSERT_FLOAT_WITHIN(0.01, 90.0, headingDeg(0, 30));
  TEST_ASSERT_FLOAT_WITHIN(0.01, 180.0, headingDeg(-30, 0));
  TEST_ASSERT_FLOAT_WITHIN(0.01, 270.0, headingDeg(0, -30));
  double h = headingDeg(1, -0.0001);
  TEST_ASSERT_TRUE(h >= 0 && h < 360);
}

static void test_tilt() {
  TEST_ASSERT_FLOAT_WITHIN(0.01, 0.0, tiltDeg(0, 0, 1));     // flat, face up
  TEST_ASSERT_FLOAT_WITHIN(0.01, 90.0, tiltDeg(1, 0, 0));    // on its side
  TEST_ASSERT_FLOAT_WITHIN(0.01, 180.0, tiltDeg(0, 0, -1));  // upside down
  TEST_ASSERT_FLOAT_WITHIN(0.01, 45.0, tiltDeg(0, 0.5, 0.5));
  TEST_ASSERT_TRUE(isnan(tiltDeg(0, 0, 0)));
}

static void test_imu_conversions() {
  TEST_ASSERT_FLOAT_WITHIN(0.001, 1.0, 4096 / kImuAccelLsbPerG);
  TEST_ASSERT_FLOAT_WITHIN(0.001, 25.5, imuTemperatureC(128, 25));
  TEST_ASSERT_FLOAT_WITHIN(0.001, -4.75, imuTemperatureC(64, (uint8_t)-5));
  TEST_ASSERT_FLOAT_WITHIN(0.01, 40.0, 1500 / kMagLsbPerUt);
}

static void test_project_sensor_types_are_registered() {
  const uint8_t types[] = {proto::SENSOR_ALTITUDE,       proto::SENSOR_ACCELERATION, proto::SENSOR_ANGULAR_RATE,
                           proto::SENSOR_MAGNETIC_FIELD, proto::SENSOR_HEADING,      proto::SENSOR_TILT};
  for (size_t i = 0; i < sizeof(types); i++) TEST_ASSERT_NOT_NULL(proto::sensorTypeInfo(types[i]));

  int32_t v;
  TEST_ASSERT_TRUE(toScaled(proto::SENSOR_ACCELERATION, -0.981, v));
  TEST_ASSERT_EQUAL_INT32(-981, v);
  TEST_ASSERT_TRUE(toScaled(proto::SENSOR_HEADING, 271.36, v));
  TEST_ASSERT_EQUAL_INT32(2714, v);
  TEST_ASSERT_TRUE(inValidRange(proto::SENSOR_ALTITUDE, 245.0));
  TEST_ASSERT_FALSE(inValidRange(proto::SENSOR_TILT, 181.0));
}

// Every on-board sensor as the demo build sends it (20 records), with long
// values: it must encode and print as JSON in the sink's buffer.
static void test_full_demo_frame_encodes_and_fits_the_json_buffer() {
  struct Rec {
    uint8_t id, type;
    double value;
  };
  const Rec recs[] = {
      {1, proto::SENSOR_TEMPERATURE, -12.34},      {2, proto::SENSOR_HUMIDITY, 99.99},
      {3, proto::SENSOR_PRESSURE, 1013.25},        {4, proto::SENSOR_ALTITUDE, -123.4},
      {10, proto::SENSOR_VOLTAGE, 4.123},          {11, proto::SENSOR_VOLTAGE, 5.012},
      {12, proto::SENSOR_TEMPERATURE, 38.25},      {13, proto::SENSOR_TEMPERATURE, 47.5},
      {20, proto::SENSOR_ACCELERATION, -15.999},   {21, proto::SENSOR_ACCELERATION, -0.012},
      {22, proto::SENSOR_ACCELERATION, 1.002},     {23, proto::SENSOR_ANGULAR_RATE, -2047.9},
      {24, proto::SENSOR_ANGULAR_RATE, -1.5},      {25, proto::SENSOR_ANGULAR_RATE, 512.3},
      {26, proto::SENSOR_TILT, 179.9},             {27, proto::SENSOR_TEMPERATURE, -10.25},
      {30, proto::SENSOR_MAGNETIC_FIELD, -2999.9}, {31, proto::SENSOR_MAGNETIC_FIELD, -1234.5},
      {32, proto::SENSOR_MAGNETIC_FIELD, 2999.9},  {33, proto::SENSOR_HEADING, 359.9},
  };
  proto::Frame f;
  proto::initFrame(f, proto::MSG_SENSOR_DATA);
  f.header.device_id = 0xFFFFFFFF;
  f.header.timestamp = 4000000000u;
  f.body.sensor.count = sizeof(recs) / sizeof(recs[0]);
  for (uint8_t i = 0; i < f.body.sensor.count; i++) {
    f.body.sensor.records[i].sensor_id = recs[i].id;
    f.body.sensor.records[i].sensor_type = recs[i].type;
    TEST_ASSERT_TRUE(toScaled(recs[i].type, recs[i].value, f.body.sensor.records[i].value));
  }

  uint8_t wire[proto::kMaxFrameSize];
  TEST_ASSERT_TRUE(proto::encode(f, wire, sizeof(wire)) > 0);

  char json[proto::kJsonMaxSize];
  TEST_ASSERT_TRUE(proto::frameToJson(f, json, sizeof(json)) > 0);
  TEST_ASSERT_NOT_NULL(strstr(json, "\"name\":\"heading\""));
}

void run_onboard_tests() {
  RUN_TEST(test_barometric_altitude);
  RUN_TEST(test_heading);
  RUN_TEST(test_tilt);
  RUN_TEST(test_imu_conversions);
  RUN_TEST(test_project_sensor_types_are_registered);
  RUN_TEST(test_full_demo_frame_encodes_and_fits_the_json_buffer);
}
