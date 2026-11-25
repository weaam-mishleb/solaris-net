// Edge diagnostics: fault ERRORs and NETWORK_STATUS.
#include <string.h>
#include <unity.h>

#include <vector>

#include "solaris/edge/diagnostics.h"
#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::edge;

static const uint32_t kEdgeId = 0x0000E001;
static const uint32_t kGatewayId = 0x0000B001;

// Three BME280 readings (ids 1, 2, 3); `bad` marks records as faulty.
static SensorReport bme(uint8_t bad = 0) {
  SensorReport r;
  memset(&r, 0, sizeof(r));
  r.data.count = 3;
  for (uint8_t i = 0; i < 3; i++) {
    r.data.records[i].sensor_id = (uint8_t)(i + 1);
    r.data.records[i].sensor_type = (uint8_t)(i + 1);
    r.data.records[i].value = (bad & (1u << i)) ? proto::kSensorReadFailure : 1000;
  }
  r.fault_mask = bad;
  if (bad) r.status = proto::kStatusSensorFault;
  return r;
}

static HealthInput healthy(bool cold = false, ResetKind reset = RESET_NORMAL) {
  HealthInput h;
  h.cold_boot = cold;
  h.reset = reset;
  h.pmu_ok = true;
  h.sensors_expected = 1;
  h.sensors_found = 1;
  return h;
}

static FaultMemory fresh() {
  FaultMemory m;
  memset(&m, 0, sizeof(m));
  return m;
}

// ---- faults --------------------------------------------------------------------

static void test_healthy_node_sends_no_error() {
  FaultMemory m = fresh();
  FaultReport r = checkFaults(healthy(true), bme(), m);
  TEST_ASSERT_EQUAL_UINT8(0, r.count);
}

static void test_sensor_fault_reported_once_until_it_clears() {
  FaultMemory m = fresh();
  FaultReport r = checkFaults(healthy(), bme(0x02), m);  // humidity (id 2) fails
  TEST_ASSERT_EQUAL_UINT8(1, r.count);
  TEST_ASSERT_EQUAL_HEX16(proto::E_SENSOR_FAULT, r.errors[0].code);
  TEST_ASSERT_EQUAL_HEX16(2, r.errors[0].detail);
  TEST_ASSERT_EQUAL_HEX16(0, r.errors[0].ref_msg_id);

  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(healthy(), bme(0x02), m).count);  // still broken: quiet
  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(healthy(), bme(), m).count);      // fixed
  TEST_ASSERT_EQUAL_UINT8(1, checkFaults(healthy(), bme(0x02), m).count);  // broken again: new ERROR
}

static void test_missing_chip_is_one_hw_fault_not_three_sensor_faults() {
  FaultMemory m = fresh();
  HealthInput h = healthy();
  h.sensors_found = 0;
  FaultReport r = checkFaults(h, bme(0x07), m);
  TEST_ASSERT_EQUAL_UINT8(1, r.count);
  TEST_ASSERT_EQUAL_HEX16(proto::E_HW_FAULT, r.errors[0].code);
  TEST_ASSERT_EQUAL_HEX16(HW_SENSOR_MISSING, r.errors[0].detail);

  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(h, bme(0x07), m).count);
  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(healthy(), bme(), m).count);  // chip back, readings good
}

static void test_pmu_missing() {
  FaultMemory m = fresh();
  HealthInput h = healthy();
  h.pmu_ok = false;
  FaultReport r = checkFaults(h, bme(), m);
  TEST_ASSERT_EQUAL_UINT8(1, r.count);
  TEST_ASSERT_EQUAL_HEX16(HW_PMU_MISSING, r.errors[0].detail);
  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(h, bme(), m).count);
}

static void test_brownout_and_crash_resets_reported_on_cold_boot_only() {
  FaultMemory m = fresh();
  FaultReport r = checkFaults(healthy(true, RESET_BROWNOUT), bme(), m);
  TEST_ASSERT_EQUAL_UINT8(1, r.count);
  TEST_ASSERT_EQUAL_HEX16(HW_BROWNOUT_RESET, r.errors[0].detail);
  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(healthy(false, RESET_BROWNOUT), bme(), m).count);

  m = fresh();
  r = checkFaults(healthy(true, RESET_CRASH), bme(), m);
  TEST_ASSERT_EQUAL_UINT8(1, r.count);
  TEST_ASSERT_EQUAL_HEX16(HW_CRASH_RESET, r.errors[0].detail);
}

static void test_too_many_new_faults_wait_for_the_next_wake() {
  FaultMemory m = fresh();
  HealthInput h = healthy(true, RESET_CRASH);
  h.pmu_ok = false;
  FaultReport r = checkFaults(h, bme(0x07), m);  // crash + PMU + 3 sensors = 5
  TEST_ASSERT_EQUAL_UINT8(kMaxFaultErrors, r.count);
  TEST_ASSERT_EQUAL_UINT8(1, r.dropped);

  h.cold_boot = false;
  r = checkFaults(h, bme(0x07), m);  // the one left over
  TEST_ASSERT_EQUAL_UINT8(1, r.count);
  TEST_ASSERT_EQUAL_HEX16(proto::E_SENSOR_FAULT, r.errors[0].code);
  TEST_ASSERT_EQUAL_HEX16(3, r.errors[0].detail);
  TEST_ASSERT_EQUAL_UINT8(0, checkFaults(h, bme(0x07), m).count);
}

static void test_fault_errors_reach_the_gateway() {
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  MeshConfig gc;
  gc.role = ROLE_GATEWAY;
  MockMeshComm gw(bus, kGatewayId, gc);
  std::vector<proto::Frame> rx;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { rx.push_back(f); });

  FaultMemory m = fresh();
  FaultReport r = checkFaults(healthy(), bme(0x01), m);
  TEST_ASSERT_EQUAL_UINT8(1, sendFaultErrors(edge, r));
  bus.advance(5000);

  TEST_ASSERT_EQUAL(1, (int)rx.size());
  TEST_ASSERT_EQUAL_UINT8(proto::MSG_ERROR, rx[0].header.msg_type);
  TEST_ASSERT_EQUAL_UINT8(0, rx[0].header.priority);
  TEST_ASSERT_TRUE(rx[0].header.ack_req);
  TEST_ASSERT_EQUAL_HEX16(proto::E_SENSOR_FAULT, rx[0].body.error.code);
  TEST_ASSERT_EQUAL_HEX16(1, rx[0].body.error.detail);
  TEST_ASSERT_EQUAL_UINT32(0, edge.pendingCount());  // ACKed
}

// ---- NETWORK_STATUS --------------------------------------------------------------

static WakeLink link(bool heard, uint8_t hops, float rssi, float snr, uint32_t retries = 0, uint32_t fails = 0) {
  WakeLink w;
  w.tx_retries = retries;
  w.delivery_failures = fails;
  w.gateway_heard = heard;
  w.hops = hops;
  w.rssi_dbm = rssi;
  w.snr_db = snr;
  w.neighbor_count = heard ? 1 : 0;
  return w;
}

static void test_link_keeps_last_gateway_and_adds_counters() {
  LinkMemory m;
  memset(&m, 0, sizeof(m));
  recordWakeLink(m, link(true, 2, -97.4f, 6.25f, 1, 0));
  recordWakeLink(m, link(false, 0, 0, 0, 2, 1));  // Gateway not heard this time
  proto::NetworkStatus n = networkStatusFrom(m);
  TEST_ASSERT_EQUAL_UINT8(2, n.hops);
  TEST_ASSERT_EQUAL_INT8(-97, n.rssi);
  TEST_ASSERT_EQUAL_INT8(25, n.snr_q4);
  TEST_ASSERT_EQUAL_UINT8(0, n.neighbor_count);  // the last window heard nobody
  TEST_ASSERT_EQUAL_UINT16(3, n.tx_retries);
  TEST_ASSERT_EQUAL_UINT16(1, n.tx_drops);
}

static void test_gateway_never_heard_is_hops_unknown() {
  LinkMemory m;
  memset(&m, 0, sizeof(m));
  recordWakeLink(m, link(false, 0, 0, 0));
  TEST_ASSERT_EQUAL_UINT8(kHopsUnknown, networkStatusFrom(m).hops);
}

static void test_counters_and_signal_are_clamped() {
  LinkMemory m;
  memset(&m, 0, sizeof(m));
  recordWakeLink(m, link(true, 0, -150.0f, 40.0f, 70000, 0));
  proto::NetworkStatus n = networkStatusFrom(m);
  TEST_ASSERT_EQUAL_INT8(-128, n.rssi);
  TEST_ASSERT_EQUAL_INT8(127, n.snr_q4);
  TEST_ASSERT_EQUAL_UINT16(0xFFFF, n.tx_retries);
}

static void test_network_status_goes_with_battery_status() {
  LinkMemory m;
  memset(&m, 0, sizeof(m));
  WakePlan p;
  memset(&p, 0, sizeof(p));
  p.battery_status = true;
  TEST_ASSERT_FALSE(networkStatusDue(p, m));  // first wake after a cold boot: nothing recorded yet
  recordWakeLink(m, link(true, 1, -90, 5));
  TEST_ASSERT_TRUE(networkStatusDue(p, m));
  p.battery_status = false;
  TEST_ASSERT_FALSE(networkStatusDue(p, m));
}

void run_diagnostics_tests() {
  RUN_TEST(test_healthy_node_sends_no_error);
  RUN_TEST(test_sensor_fault_reported_once_until_it_clears);
  RUN_TEST(test_missing_chip_is_one_hw_fault_not_three_sensor_faults);
  RUN_TEST(test_pmu_missing);
  RUN_TEST(test_brownout_and_crash_resets_reported_on_cold_boot_only);
  RUN_TEST(test_too_many_new_faults_wait_for_the_next_wake);
  RUN_TEST(test_fault_errors_reach_the_gateway);
  RUN_TEST(test_link_keeps_last_gateway_and_adds_counters);
  RUN_TEST(test_gateway_never_heard_is_hops_unknown);
  RUN_TEST(test_counters_and_signal_are_clamped);
  RUN_TEST(test_network_status_goes_with_battery_status);
}
