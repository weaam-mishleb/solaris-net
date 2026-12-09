// Edge duty cycle: what a wake-up sends, and sending it through the mock mesh.
#include <stdio.h>
#include <string.h>
#include <unity.h>

#include <vector>

#include "solaris/edge/duty_cycle.h"
#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::edge;

static const uint32_t kEdgeId = 0x0000E001;
static const uint32_t kGatewayId = 0x0000B001;
static const uint8_t kTempId = 1, kHumId = 2;

static SensorReport readings(int32_t temp, int32_t hum) {
  SensorReport r;
  memset(&r, 0, sizeof(r));
  r.data.count = 2;
  r.data.records[0].sensor_id = kTempId;
  r.data.records[0].sensor_type = proto::SENSOR_TEMPERATURE;
  r.data.records[0].value = temp;
  r.data.records[1].sensor_id = kHumId;
  r.data.records[1].sensor_type = proto::SENSOR_HUMIDITY;
  r.data.records[1].value = hum;
  return r;
}

static WakeContext wake(uint32_t count, uint8_t prev_mask = 0, bool cold = false) {
  WakeContext c;
  c.cold_boot = cold;
  c.wake_count = count;
  c.prev_outside_mask = prev_mask;
  return c;
}

static NodeConfig withTempThreshold() {
  NodeConfig c = defaultNodeConfig();
  c.threshold_count = 1;
  c.thresholds[0].sensor_id = kTempId;
  c.thresholds[0].low = -500;   // -5.00 degC
  c.thresholds[0].high = 3500;  // 35.00 degC
  return c;
}

// ---- planWake ----------------------------------------------------------------

static void test_first_wake_after_cold_boot_sends_status() {
  WakePlan p = planWake(defaultNodeConfig(), readings(2100, 4000), wake(1, 0, true));
  TEST_ASSERT_TRUE(p.sensor_data);
  TEST_ASSERT_TRUE(p.device_status);
  TEST_ASSERT_TRUE(p.battery_status);
  TEST_ASSERT_FALSE(p.heartbeat);
  TEST_ASSERT_FALSE(p.alert);
}

static void test_battery_status_every_n_wakes() {
  NodeConfig c = defaultNodeConfig();  // heartbeat_every_n = 4
  bool expected[] = {true, false, false, false, true, false, false, false, true};
  for (uint32_t w = 1; w <= 9; w++) {
    WakePlan p = planWake(c, readings(2100, 4000), wake(w));
    TEST_ASSERT_EQUAL_MESSAGE(expected[w - 1], p.battery_status, "wake");
    TEST_ASSERT_TRUE(p.sensor_data);
    TEST_ASSERT_FALSE(p.device_status);
  }
}

static void test_no_readings_sends_heartbeat() {
  SensorReport empty;
  memset(&empty, 0, sizeof(empty));
  WakePlan p = planWake(defaultNodeConfig(), empty, wake(2));
  TEST_ASSERT_FALSE(p.sensor_data);
  TEST_ASSERT_TRUE(p.heartbeat);
  TEST_ASSERT_FALSE(p.alert);
}

static void test_crossing_out_and_back_raises_one_alert_each() {
  NodeConfig c = withTempThreshold();
  WakePlan p = planWake(c, readings(3600, 4000), wake(2, 0));  // 36.00 > 35.00
  TEST_ASSERT_TRUE(p.alert);
  TEST_ASSERT_EQUAL_HEX8(0x01, p.outside_mask);

  p = planWake(c, readings(3700, 4000), wake(3, p.outside_mask));  // still out: no new alert
  TEST_ASSERT_FALSE(p.alert);
  TEST_ASSERT_EQUAL_HEX8(0x01, p.outside_mask);

  p = planWake(c, readings(3000, 4000), wake(4, p.outside_mask));  // back in range
  TEST_ASSERT_TRUE(p.alert);
  TEST_ASSERT_EQUAL_HEX8(0x00, p.outside_mask);
}

static void test_low_bound_and_exact_bounds() {
  NodeConfig c = withTempThreshold();
  TEST_ASSERT_TRUE(planWake(c, readings(-501, 4000), wake(2)).alert);
  TEST_ASSERT_FALSE(planWake(c, readings(-500, 4000), wake(2)).alert);  // bounds are inside
  TEST_ASSERT_FALSE(planWake(c, readings(3500, 4000), wake(2)).alert);
}

static void test_failed_reading_keeps_previous_side() {
  NodeConfig c = withTempThreshold();
  WakePlan p = planWake(c, readings(proto::kSensorReadFailure, 4000), wake(2, 0x01));
  TEST_ASSERT_FALSE(p.alert);
  TEST_ASSERT_EQUAL_HEX8(0x01, p.outside_mask);
}

static void test_sensors_without_threshold_never_alert() {
  WakePlan p = planWake(defaultNodeConfig(), readings(9000, 100000), wake(2));
  TEST_ASSERT_FALSE(p.alert);
  TEST_ASSERT_EQUAL_HEX8(0x00, p.outside_mask);
}

// ---- sendWake on the mock mesh -------------------------------------------------

struct Received {
  std::vector<proto::Frame> frames;
};

static MeshConfig gatewayConfig() {
  MeshConfig c;
  c.role = ROLE_GATEWAY;
  return c;
}

static void test_routine_wake_reaches_the_gateway() {
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  MockMeshComm gw(bus, kGatewayId, gatewayConfig());
  Received rx;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { rx.frames.push_back(f); });

  NodeConfig c = defaultNodeConfig();
  SensorReport r = readings(2150, 4025);
  WakePlan plan = planWake(c, r, wake(1, 0, true));
  BatteryReading b = {true, false, 3950, 80};
  DeviceInfo dev = {1, 2, 150000};

  SendResult res = sendWake(edge, plan, r, b, false, dev);
  TEST_ASSERT_EQUAL_UINT8(3, res.sent);  // SENSOR_DATA, DEVICE_STATUS, BATTERY_STATUS
  TEST_ASSERT_EQUAL_UINT8(0, res.refused);
  bus.advance(5000);

  char why[96];
  snprintf(why, sizeof(why), "late=%u dup=%u missing=%u", (unsigned)gw.stats().rx_late,
           (unsigned)gw.stats().rx_duplicates, (unsigned)gw.stats().rx_missing);
  TEST_ASSERT_EQUAL_MESSAGE(3, (int)rx.frames.size(), why);
  bool saw_sensor = false, saw_battery = false, saw_device = false;
  for (size_t i = 0; i < rx.frames.size(); i++) {
    const proto::Frame& f = rx.frames[i];
    TEST_ASSERT_EQUAL_HEX32(kEdgeId, f.header.device_id);
    TEST_ASSERT_EQUAL_UINT16(3950, f.header.battery_mv);
    TEST_ASSERT_EQUAL_HEX8(0, f.header.status);
    if (f.header.msg_type == proto::MSG_SENSOR_DATA) {
      saw_sensor = true;
      TEST_ASSERT_EQUAL_UINT8(2, f.header.priority);
      TEST_ASSERT_FALSE(f.header.ack_req);
      TEST_ASSERT_EQUAL_INT32(2150, f.body.sensor.records[0].value);
    } else if (f.header.msg_type == proto::MSG_BATTERY_STATUS) {
      saw_battery = true;
      TEST_ASSERT_EQUAL_UINT8(80, f.body.battery.pct);
      TEST_ASSERT_TRUE(f.header.ack_req);  // its ACK carries gw_time
    } else if (f.header.msg_type == proto::MSG_DEVICE_STATUS) {
      saw_device = true;
      TEST_ASSERT_EQUAL_UINT32(150000, f.body.device.free_heap);
      TEST_ASSERT_TRUE(f.header.ack_req);  // carries the reset reason: must arrive (SCRUM-40)
    }
  }
  TEST_ASSERT_TRUE(saw_sensor && saw_battery && saw_device);
  TEST_ASSERT_EQUAL_UINT32(0, edge.pendingCount());  // the battery report was ACKed
}

static void test_alert_is_priority_0_and_acked() {
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  MockMeshComm gw(bus, kGatewayId, gatewayConfig());
  Received rx;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { rx.frames.push_back(f); });
  int delivered = 0;
  edge.onDelivery([&](uint32_t, uint16_t, bool ok) { delivered += ok ? 1 : 0; });

  NodeConfig c = withTempThreshold();
  SensorReport r = readings(3600, 4000);
  WakePlan plan = planWake(c, r, wake(2));
  BatteryReading b = {true, false, 3350, 20};
  DeviceInfo dev = {0, 0, 0};

  TEST_ASSERT_TRUE(plan.alert);
  sendWake(edge, plan, r, b, true, dev);
  bus.advance(5000);

  TEST_ASSERT_EQUAL(1, (int)rx.frames.size());
  const proto::Frame& f = rx.frames[0];
  TEST_ASSERT_EQUAL_UINT8(proto::MSG_SENSOR_DATA, f.header.msg_type);
  TEST_ASSERT_EQUAL_UINT8(0, f.header.priority);
  TEST_ASSERT_TRUE(f.header.ack_req);
  TEST_ASSERT_EQUAL_HEX8(proto::kStatusThresholdCrossed | proto::kStatusLowBattery, f.header.status);
  TEST_ASSERT_EQUAL(1, delivered);  // the Gateway's ACK came back
  TEST_ASSERT_EQUAL_UINT32(0, edge.pendingCount());
}

static void test_heartbeat_when_nothing_to_report() {
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  MockMeshComm gw(bus, kGatewayId, gatewayConfig());
  Received rx;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { rx.frames.push_back(f); });

  SensorReport empty;
  memset(&empty, 0, sizeof(empty));
  WakePlan plan = planWake(defaultNodeConfig(), empty, wake(2));
  BatteryReading b = {false, false, 0, 0};
  DeviceInfo dev = {0, 0, 0};
  sendWake(edge, plan, empty, b, false, dev);
  bus.advance(5000);

  TEST_ASSERT_EQUAL(1, (int)rx.frames.size());
  TEST_ASSERT_EQUAL_UINT8(proto::MSG_HEARTBEAT, rx.frames[0].header.msg_type);
}

// SCRUM-37: the demo's 20 readings in frames of 10 (917-920 MHz dwell limit),
// in order, each once.
static void test_sensor_data_split_into_frames() {
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  MockMeshComm gw(bus, kGatewayId, gatewayConfig());
  Received rx;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { rx.frames.push_back(f); });

  SensorReport r;
  memset(&r, 0, sizeof(r));
  r.data.count = 20;
  for (uint8_t i = 0; i < 20; i++) {
    r.data.records[i].sensor_id = (uint8_t)(i + 1);
    r.data.records[i].sensor_type = proto::SENSOR_TEMPERATURE;
    r.data.records[i].value = 100 * i;
  }
  WakePlan plan = planWake(defaultNodeConfig(), r, wake(2));
  BatteryReading b = {true, false, 4000, 90};
  DeviceInfo dev = {0, 0, 0};
  SendResult res = sendWake(edge, plan, r, b, false, dev, 10);
  bus.advance(10000);

  TEST_ASSERT_EQUAL_UINT8(2, res.sent);
  TEST_ASSERT_EQUAL(2, (int)rx.frames.size());
  TEST_ASSERT_EQUAL_UINT8(10, rx.frames[0].body.sensor.count);
  TEST_ASSERT_EQUAL_UINT8(10, rx.frames[1].body.sensor.count);
  TEST_ASSERT_EQUAL_UINT8(1, rx.frames[0].body.sensor.records[0].sensor_id);
  TEST_ASSERT_EQUAL_UINT8(11, rx.frames[1].body.sensor.records[0].sensor_id);
  TEST_ASSERT_EQUAL_INT32(1900, rx.frames[1].body.sensor.records[9].value);

  // Default: one frame, as before.
  rx.frames.clear();
  TEST_ASSERT_EQUAL_UINT8(1, sendWake(edge, plan, r, b, false, dev).sent);
}

static void test_edge_mesh_config_follows_node_config() {
  NodeConfig c = defaultNodeConfig();
  c.retry_limit = 5;
  c.ack_policy = 0x0003;
  MeshConfig m = edgeMeshConfig(c);
  TEST_ASSERT_EQUAL(ROLE_NODE, m.role);
  TEST_ASSERT_EQUAL_UINT8(5, m.retry_limit);
  TEST_ASSERT_EQUAL_HEX16(0x0003, m.ack_policy);
  TEST_ASSERT_EQUAL_UINT32(0, m.max_jitter_ms);
}

void run_duty_cycle_tests() {
  RUN_TEST(test_sensor_data_split_into_frames);
  RUN_TEST(test_edge_mesh_config_follows_node_config);
  RUN_TEST(test_first_wake_after_cold_boot_sends_status);
  RUN_TEST(test_battery_status_every_n_wakes);
  RUN_TEST(test_no_readings_sends_heartbeat);
  RUN_TEST(test_crossing_out_and_back_raises_one_alert_each);
  RUN_TEST(test_low_bound_and_exact_bounds);
  RUN_TEST(test_failed_reading_keeps_previous_side);
  RUN_TEST(test_sensors_without_threshold_never_alert);
  RUN_TEST(test_routine_wake_reaches_the_gateway);
  RUN_TEST(test_alert_is_priority_0_and_acked);
  RUN_TEST(test_heartbeat_when_nothing_to_report);
}
