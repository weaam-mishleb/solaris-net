#include <unity.h>

#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::proto;

static const uint32_t kNodeId = 0x0000A001;
static const uint32_t kGatewayId = 0x0000B001;
static const uint32_t kOtherId = 0x0000C001;

void setUp() {}
void tearDown() {}

static ReliabilityConfig gatewayConfig() {
  ReliabilityConfig c;
  c.accept_gateway_dest = true;
  return c;
}

static Frame battery(uint16_t mv) {
  Frame f;
  initFrame(f, MSG_BATTERY_STATUS, kDestGateway);
  f.body.battery.battery_mv = mv;
  f.body.battery.percent = 50;
  return f;
}

struct Recorder {
  int received = 0;
  int delivered = 0;
  int failed = 0;
  uint16_t last_mv = 0;
  uint32_t last_src = 0;
  void attach(MockMeshComm& rx, MockMeshComm& tx) {
    rx.onReceive([this](const Frame& f, const RxInfo&) {
      received++;
      last_src = f.header.src_id;
      if (f.header.msg_type == MSG_BATTERY_STATUS) last_mv = f.body.battery.battery_mv;
    });
    tx.onDelivery([this](uint16_t, bool ok) { ok ? delivered++ : failed++; });
  }
};

// Longest the full retry schedule can take with default settings: first-send
// jitter, then waits of 10 s, 20 s, 40 s and 40 s, each with up to 2 s jitter.
static const uint32_t kRetryWindowMs = 2000 + 10000 + 20000 + 40000 + 40000 + 4 * 2000 + 1000;

static void test_reliable_send_is_acked() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.attach(gw, node);

  Frame f = battery(3900);
  TEST_ASSERT_TRUE(node.send(f, SendOptions::reliable()) >= 0);
  TEST_ASSERT_EQUAL_UINT32(1, node.pendingCount());
  bus.advance(5000);

  TEST_ASSERT_EQUAL_INT(1, r.received);
  TEST_ASSERT_EQUAL_UINT16(3900, r.last_mv);
  TEST_ASSERT_EQUAL_HEX32(kNodeId, r.last_src);
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
  TEST_ASSERT_EQUAL_UINT32(0, node.pendingCount());
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().acks_sent);
  TEST_ASSERT_EQUAL_UINT32(1, node.stats().acks_received);
  TEST_ASSERT_EQUAL_UINT32(0, node.stats().tx_retries);
}

static void test_lost_frame_is_retried_and_delivered_once() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.attach(gw, node);

  int dropped = 0;
  bus.setDropFilter([&](uint32_t from, uint32_t, const uint8_t*, size_t) {
    if (from == kNodeId && dropped == 0) { dropped++; return true; }
    return false;
  });

  Frame f = battery(3800);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_INT(1, r.received);
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
  TEST_ASSERT_EQUAL_INT(0, r.failed);
  TEST_ASSERT_EQUAL_UINT32(1, node.stats().tx_retries);
}

static void test_lost_ack_causes_retry_that_is_deduplicated() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.attach(gw, node);

  int acks_dropped = 0;
  bus.setDropFilter([&](uint32_t from, uint32_t, const uint8_t*, size_t) {
    if (from == kGatewayId && acks_dropped == 0) { acks_dropped++; return true; }
    return false;
  });

  Frame f = battery(3700);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_INT_MESSAGE(1, r.received, "application must see the frame once");
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().rx_duplicates);
  TEST_ASSERT_EQUAL_UINT32(2, gw.stats().acks_sent);
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
}

static void test_gives_up_after_max_retries() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.attach(gw, node);
  bus.setDropFilter([](uint32_t, uint32_t, const uint8_t*, size_t) { return true; });

  Frame f = battery(3600);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_INT(0, r.received);
  TEST_ASSERT_EQUAL_INT(0, r.delivered);
  TEST_ASSERT_EQUAL_INT(1, r.failed);
  TEST_ASSERT_EQUAL_UINT32(3, node.stats().tx_retries);
  TEST_ASSERT_EQUAL_UINT32(1, node.stats().delivery_failures);
  TEST_ASSERT_EQUAL_UINT32(0, node.pendingCount());
  TEST_ASSERT_EQUAL_UINT32(4, bus.packetsOnAir());
}

static void test_retries_change_attempt_bits() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  uint8_t attempts_seen = 0;  // bitmask of attempt numbers that went on air
  bus.setDropFilter([&](uint32_t from, uint32_t, const uint8_t* d, size_t) {
    if (from == kNodeId) attempts_seen |= (uint8_t)(1 << ((d[2] & kAttemptMask) >> kAttemptShift));
    return true;
  });
  Frame f = battery(3500);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);
  TEST_ASSERT_EQUAL_HEX8(0x0F, attempts_seen);  // attempts 0,1,2,3
}

static void test_frames_for_other_nodes_are_ignored() {
  MockMeshBus bus;
  MockMeshComm a(bus, kNodeId), b(bus, kOtherId), gw(bus, kGatewayId, gatewayConfig());
  int b_got = 0, gw_got = 0;
  b.onReceive([&](const Frame&, const RxInfo&) { b_got++; });
  gw.onReceive([&](const Frame&, const RxInfo&) { gw_got++; });

  Frame f = battery(3400);  // addressed to the gateway
  a.send(f);
  bus.advance(3000);
  TEST_ASSERT_EQUAL_INT(0, b_got);
  TEST_ASSERT_EQUAL_INT(1, gw_got);
  TEST_ASSERT_EQUAL_UINT32(1, b.stats().rx_not_for_me);
}

static void test_broadcast_reaches_everyone_without_acks() {
  MockMeshBus bus;
  MockMeshComm a(bus, kNodeId), b(bus, kOtherId), gw(bus, kGatewayId, gatewayConfig());
  int got = 0;
  b.onReceive([&](const Frame&, const RxInfo&) { got++; });
  gw.onReceive([&](const Frame&, const RxInfo&) { got++; });

  Frame f;
  initFrame(f, MSG_HEARTBEAT, kDestBroadcast);
  a.send(f, SendOptions::reliable());  // ack is ignored for broadcast
  bus.advance(3000);
  TEST_ASSERT_EQUAL_INT(2, got);
  TEST_ASSERT_EQUAL_UINT32(0, a.pendingCount());
  TEST_ASSERT_EQUAL_UINT32(0, b.stats().acks_sent + gw.stats().acks_sent);
}

static void test_promiscuous_listener_sees_everything_and_stays_quiet() {
  MockMeshBus bus;
  MockMeshComm a(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  ReliabilityConfig sniff;
  sniff.promiscuous = true;
  MockMeshComm sniffer(bus, kOtherId, sniff);
  int seen = 0;
  sniffer.onReceive([&](const Frame&, const RxInfo&) { seen++; });

  Frame f = battery(3300);
  a.send(f, SendOptions::reliable());
  bus.advance(5000);
  TEST_ASSERT_EQUAL_INT(2, seen);  // the battery frame and the gateway's ACK
  TEST_ASSERT_EQUAL_UINT32(0, sniffer.stats().acks_sent);
  TEST_ASSERT_EQUAL_UINT32(1, a.stats().delivered);
}

static void test_sequence_numbers_increase_per_send() {
  MockMeshBus bus;
  MockMeshComm a(bus, kNodeId);
  Frame f1 = battery(1), f2 = battery(2);
  int32_t s1 = a.send(f1);
  int32_t s2 = a.send(f2);
  TEST_ASSERT_TRUE(s1 >= 0);
  TEST_ASSERT_EQUAL_UINT16((uint16_t)(s1 + 1), (uint16_t)s2);
}

static void test_pending_table_limit() {
  MockMeshBus bus;
  MockMeshComm a(bus, kNodeId);
  for (size_t i = 0; i < MeshCommBase::kMaxPending; i++) {
    Frame f = battery((uint16_t)i);
    TEST_ASSERT_TRUE(a.send(f, SendOptions::reliable()) >= 0);
  }
  Frame extra = battery(99);
  TEST_ASSERT_TRUE(a.send(extra, SendOptions::reliable()) < 0);
  TEST_ASSERT_TRUE(a.send(extra) >= 0);  // unreliable sends still go out
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_reliable_send_is_acked);
  RUN_TEST(test_lost_frame_is_retried_and_delivered_once);
  RUN_TEST(test_lost_ack_causes_retry_that_is_deduplicated);
  RUN_TEST(test_gives_up_after_max_retries);
  RUN_TEST(test_retries_change_attempt_bits);
  RUN_TEST(test_frames_for_other_nodes_are_ignored);
  RUN_TEST(test_broadcast_reaches_everyone_without_acks);
  RUN_TEST(test_promiscuous_listener_sees_everything_and_stays_quiet);
  RUN_TEST(test_sequence_numbers_increase_per_send);
  RUN_TEST(test_pending_table_limit);
  return UNITY_END();
}
