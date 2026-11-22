// Mesh Comm API behaviour on the in-memory mesh (contracts/mesh-comm-api.md).
#include <string.h>
#include <unity.h>

#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::proto;

static const uint32_t kNodeId = 0x0000A001;
static const uint32_t kOtherNodeId = 0x0000A002;
static const uint32_t kGatewayId = 0x0000B001;
static const uint32_t kUnixNow = 1764000000;

void setUp() {}
void tearDown() {}

static MeshConfig gatewayConfig() {
  MeshConfig c;
  c.role = ROLE_GATEWAY;
  return c;
}

// Stand-in for the security layer: a toy tag both sides can compute.
class AuthMeshComm : public MockMeshComm {
 public:
  AuthMeshComm(MockMeshBus& bus, uint32_t id, const MeshConfig& cfg = MeshConfig()) : MockMeshComm(bus, id, cfg) {}
  std::vector<uint8_t> queued;  // Gateway: next downlink to piggyback

 protected:
  static void toyTag(const uint8_t* d, size_t n, uint8_t* tag) {
    uint8_t sum = 0;
    for (size_t i = 0; i < n; i++) sum = (uint8_t)(sum * 31 + d[i]);
    for (size_t i = 0; i < kAuthTagSize; i++) tag[i] = (uint8_t)(sum + i);
  }
  bool computeAuthTag(const uint8_t* d, size_t n, uint8_t tag[kAuthTagSize]) override {
    toyTag(d, n, tag);
    return true;
  }
  bool verifyAuthTag(const uint8_t* d, size_t n, const uint8_t tag[kAuthTagSize]) override {
    uint8_t want[kAuthTagSize];
    toyTag(d, n, want);
    return memcmp(want, tag, kAuthTagSize) == 0;
  }
  size_t takeQueuedDownlink(uint32_t, uint8_t* out, size_t cap) override {
    if (queued.empty() || queued.size() > cap) return 0;
    memcpy(out, queued.data(), queued.size());
    size_t n = queued.size();
    queued.clear();
    return n;
  }
};

struct Recorder {
  std::vector<Frame> got;
  std::vector<RxInfo> info;
  int delivered = 0;
  int failed = 0;
  void listen(MeshComm& rx) {
    rx.onReceive([this](const Frame& f, const RxInfo& i) {
      got.push_back(f);
      info.push_back(i);
    });
  }
  void track(MeshComm& tx) { tx.onDelivery([this](uint32_t, uint16_t, bool ok) { ok ? delivered++ : failed++; }); }
};

static Frame battery(uint8_t pct) {
  Frame f;
  initFrame(f, MSG_BATTERY_STATUS);
  f.body.battery.pct = pct;
  return f;
}

static Frame heartbeat() {
  Frame f;
  initFrame(f, MSG_HEARTBEAT);
  return f;
}

// Longest a full retry schedule takes with defaults: up to 2 s first-send jitter,
// then 10 + 20 + 40 + 40 s, each with up to 2 s jitter.
static const uint32_t kRetryWindowMs = 2000 + 10000 + 20000 + 40000 + 40000 + 4 * 2000 + 1000;

static void test_reliable_uplink_is_acked_with_gateway_time() {
  MockMeshBus bus;
  bus.setUnixTime(kUnixNow);
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.listen(gw);
  r.track(node);
  node.setNodeState(kStatusLowBattery, 3550);
  node.setFirmwareVersion(0, 2, 0);

  Frame f = battery(40);
  int32_t msg_id = node.send(f, SendOptions::reliable());
  TEST_ASSERT_TRUE(msg_id >= 0);
  bus.advance(5000);

  TEST_ASSERT_EQUAL_UINT32(1, r.got.size());
  const Header& h = r.got[0].header;
  TEST_ASSERT_EQUAL_HEX32(kNodeId, h.device_id);
  TEST_ASSERT_EQUAL_UINT16((uint16_t)msg_id, h.msg_id);
  TEST_ASSERT_EQUAL_UINT8(kStatusLowBattery, h.status);
  TEST_ASSERT_EQUAL_UINT16(3550, h.battery_mv);
  TEST_ASSERT_EQUAL_UINT8(2, h.fw_ver[1]);
  TEST_ASSERT_TRUE(h.timestamp >= kUnixNow);
  TEST_ASSERT_TRUE(r.info[0].rx_unix >= h.timestamp);  // receiver adds its own timestamp

  TEST_ASSERT_EQUAL_INT(1, r.delivered);
  TEST_ASSERT_EQUAL_UINT32(0, node.pendingCount());

  // The Gateway's ACK carries gw_time for clock sync (research R6).
  Frame ack;
  TEST_ASSERT_EQUAL_INT(OK, decode(gw.sent.back().data(), gw.sent.back().size(), ack));
  TEST_ASSERT_EQUAL_UINT8(MSG_ACK, ack.header.msg_type);
  TEST_ASSERT_EQUAL_HEX32(kNodeId, ack.header.device_id);
  TEST_ASSERT_TRUE(ack.body.ack.has_gw_time);
  TEST_ASSERT_TRUE(ack.body.ack.gw_time >= kUnixNow);
  TEST_ASSERT_EQUAL_UINT32(ack.body.ack.gw_time, node.gateway_time);  // node can set its clock
}

static void test_ack_policy_and_priority_follow_the_contract() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());

  Frame s;
  initFrame(s, MSG_SENSOR_DATA);
  node.send(s);  // telemetry: no ACK by default
  TEST_ASSERT_EQUAL_UINT32(0, node.pendingCount());

  Frame alert;
  initFrame(alert, MSG_SENSOR_DATA);
  node.send(alert, SendOptions::alert());
  Frame wire;
  decode(node.sent.back().data(), node.sent.back().size(), wire);
  TEST_ASSERT_TRUE(wire.header.ack_req);
  TEST_ASSERT_EQUAL_UINT8(0, wire.header.priority);
  TEST_ASSERT_EQUAL_UINT32(1, node.pendingCount());

  // Policy is configurable per message class (constitution: per-class reliability).
  node.config().ack_policy |= (1u << MSG_HEARTBEAT);
  Frame hb = heartbeat();
  node.send(hb);
  TEST_ASSERT_EQUAL_UINT32(2, node.pendingCount());
}

static void test_retry_keeps_msg_id_but_uses_a_new_seq() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.listen(gw);
  r.track(node);
  bool dropped = false;
  bus.setDropFilter([&](uint32_t from, uint32_t, const uint8_t*, size_t) {
    if (from == kNodeId && !dropped) { dropped = true; return true; }
    return false;
  });

  Frame f = battery(50);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_UINT32(2, node.sent.size());
  Frame first, retry;
  decode(node.sent[0].data(), node.sent[0].size(), first);
  decode(node.sent[1].data(), node.sent[1].size(), retry);
  TEST_ASSERT_EQUAL_UINT16(first.header.msg_id, retry.header.msg_id);
  TEST_ASSERT_EQUAL_UINT16((uint16_t)(first.header.seq + 1), retry.header.seq);
  TEST_ASSERT_EQUAL_UINT32(1, r.got.size());
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
}

static void test_lost_ack_retry_is_delivered_once_and_acked_again() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.listen(gw);
  r.track(node);
  bool dropped = false;
  bus.setDropFilter([&](uint32_t from, uint32_t, const uint8_t*, size_t) {
    if (from == kGatewayId && !dropped) { dropped = true; return true; }
    return false;
  });

  Frame f = battery(60);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_UINT32_MESSAGE(1, r.got.size(), "application sees the message once");
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().rx_duplicates);
  TEST_ASSERT_EQUAL_UINT32(2, gw.stats().acks_sent);
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
}

static void test_gives_up_after_retry_limit() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.track(node);
  bus.setDropFilter([](uint32_t, uint32_t, const uint8_t*, size_t) { return true; });

  Frame f = battery(70);
  node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_INT(1, r.failed);
  TEST_ASSERT_EQUAL_UINT32(4, node.sent.size());  // first try + retry_limit 3
  TEST_ASSERT_EQUAL_UINT32(1, node.stats().delivery_failures);
  TEST_ASSERT_EQUAL_UINT32(0, node.pendingCount());
}

static void test_replayed_and_repeated_frames_are_rejected_and_counted() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.listen(gw);

  Frame a = heartbeat(), b = heartbeat();
  node.send(a);
  node.send(b);
  bus.advance(3000);
  TEST_ASSERT_EQUAL_UINT32(2, r.got.size());

  bus.inject(kNodeId, node.sent[1]);  // same bytes again
  bus.inject(kNodeId, node.sent[0]);  // older frame replayed
  TEST_ASSERT_EQUAL_UINT32(2, r.got.size());
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().rx_duplicates);
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().rx_late);
}

static void test_gateway_counts_missing_frames() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  int n = 0;
  bus.setDropFilter([&](uint32_t from, uint32_t, const uint8_t*, size_t) {
    if (from != kNodeId) return false;
    n++;
    return n == 2 || n == 3;  // lose the 2nd and 3rd heartbeat
  });
  for (int i = 0; i < 5; i++) {
    Frame hb = heartbeat();
    node.send(hb);
    bus.advance(3000);
  }
  TEST_ASSERT_EQUAL_UINT32(3, gw.stats().rx_frames);
  TEST_ASSERT_EQUAL_UINT32(2, gw.stats().rx_missing);
}

static void test_nodes_ignore_each_other_and_gateway_ignores_downlinks() {
  MockMeshBus bus;
  MockMeshComm a(bus, kNodeId), b(bus, kOtherNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder rb;
  rb.listen(b);
  Frame hb = heartbeat();
  a.send(hb);
  bus.advance(3000);
  TEST_ASSERT_EQUAL_UINT32(0, rb.got.size());
  TEST_ASSERT_EQUAL_UINT32(1, b.stats().rx_not_for_me);
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().rx_frames);
}

static void test_command_without_security_layer_is_refused() {
  MockMeshBus bus;
  MockMeshComm gw(bus, kGatewayId, gatewayConfig());
  Frame c;
  initFrame(c, MSG_COMMAND);
  c.header.device_id = kNodeId;
  c.body.command.cmd = CMD_REPORT_NOW;
  TEST_ASSERT_EQUAL_INT(ERR_AUTH_REQUIRED, gw.send(c));
  TEST_ASSERT_EQUAL_UINT32(1, gw.stats().tx_errors);
  TEST_ASSERT_EQUAL_UINT32(0, gw.sent.size());
}

static void test_authenticated_command_reaches_only_its_node_and_is_acked() {
  MockMeshBus bus;
  AuthMeshComm node(bus, kNodeId), other(bus, kOtherNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder rn, ro, rg;
  rn.listen(node);
  ro.listen(other);
  rg.track(gw);

  Frame c;
  initFrame(c, MSG_COMMAND);
  c.header.device_id = kNodeId;
  c.body.command.cmd_id = 5;
  c.body.command.cmd = CMD_IDENTIFY;
  TEST_ASSERT_TRUE(gw.send(c) >= 0);
  bus.advance(5000);

  TEST_ASSERT_EQUAL_UINT32(1, rn.got.size());
  TEST_ASSERT_EQUAL_UINT8(CMD_IDENTIFY, rn.got[0].body.command.cmd);
  TEST_ASSERT_EQUAL_UINT32(0, ro.got.size());
  TEST_ASSERT_EQUAL_INT(1, rg.delivered);  // the node's ACK came back
}

static void test_tampered_auth_frame_is_dropped() {
  MockMeshBus bus;
  AuthMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder rn;
  rn.listen(node);
  bus.setDropFilter([](uint32_t from, uint32_t, const uint8_t*, size_t) { return from == kGatewayId; });

  Frame c;
  initFrame(c, MSG_COMMAND);
  c.header.device_id = kNodeId;
  gw.send(c);
  std::vector<uint8_t> forged = gw.sent[0];
  forged[24] ^= 0x01;  // flip a bit in gw_seq
  bus.setDropFilter(MockMeshBus::DropFilter());
  bus.inject(kGatewayId, forged);
  TEST_ASSERT_EQUAL_UINT32(0, rn.got.size());
  TEST_ASSERT_EQUAL_UINT32(1, node.stats().rx_auth_fail);
}

static void test_queued_command_rides_on_the_ack() {
  MockMeshBus bus;
  AuthMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
  Recorder rn;
  rn.listen(node);

  {
    // The Gateway's command queue (Yair) hands over an encoded, tagged frame.
    // Encode it with a throwaway Gateway that is off the bus afterwards.
    AuthMeshComm encoder(bus, 0x0000E001, gatewayConfig());
    Frame c;
    initFrame(c, MSG_COMMAND);
    c.header.device_id = kNodeId;
    c.body.command.cmd = CMD_REPORT_NOW;
    bus.setDropFilter([](uint32_t from, uint32_t, const uint8_t*, size_t) { return from == 0x0000E001; });
    encoder.send(c);
    gw.queued = encoder.sent[0];
  }
  bus.setDropFilter(MockMeshBus::DropFilter());

  Frame hb = heartbeat();
  node.send(hb, SendOptions::reliable());
  bus.advance(5000);

  TEST_ASSERT_EQUAL_UINT32(1, rn.got.size());
  TEST_ASSERT_EQUAL_UINT8(MSG_COMMAND, rn.got[0].header.msg_type);
  TEST_ASSERT_EQUAL_UINT8(CMD_REPORT_NOW, rn.got[0].body.command.cmd);
}

static void test_seq_wrap_starts_a_new_epoch() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId);
  node.setSequence(5, 0xFFFF);
  Frame a = heartbeat(), b = heartbeat();
  node.send(a);
  node.send(b);
  Frame wa, wb;
  decode(node.sent[0].data(), node.sent[0].size(), wa);
  decode(node.sent[1].data(), node.sent[1].size(), wb);
  TEST_ASSERT_EQUAL_UINT16(5, wa.header.epoch);
  TEST_ASSERT_EQUAL_UINT16(0xFFFF, wa.header.seq);
  TEST_ASSERT_EQUAL_UINT16(6, wb.header.epoch);
  TEST_ASSERT_EQUAL_UINT16(0, wb.header.seq);
  TEST_ASSERT_TRUE(ReplayWindow::isNewer(wb.header.epoch, wb.header.seq, wa.header.epoch, wa.header.seq));
}

static void test_pending_table_limit() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId);
  for (size_t i = 0; i < MeshCommBase::kMaxPending; i++) {
    Frame f = battery(10);
    TEST_ASSERT_TRUE(node.send(f, SendOptions::reliable()) >= 0);
  }
  Frame extra = battery(10);
  TEST_ASSERT_TRUE(node.send(extra, SendOptions::reliable()) < 0);
  TEST_ASSERT_TRUE(node.send(extra) >= 0);  // unacknowledged sends still go out
}

// A transport with routing hooks, like MeshCoreComm with direct routing on.
class RoutingNode : public MockMeshComm {
 public:
  RoutingNode(MockMeshBus& bus, uint32_t id) : MockMeshComm(bus, id) {}
  int want_ack = 0;  // how many more sends should ask for an ACK
  int asked = 0;     // times transportWantsAck() was called
  std::vector<uint16_t> timeouts;

 protected:
  bool transportWantsAck(uint8_t) override {
    asked++;
    if (want_ack <= 0) return false;
    want_ack--;
    return true;
  }
  void onAckTimeout(uint16_t msg_id) override { timeouts.push_back(msg_id); }
};

static void test_transport_can_ask_for_an_ack_on_a_routine_frame() {
  MockMeshBus bus;
  RoutingNode node(bus, kNodeId);
  MockMeshComm gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.track(node);
  node.want_ack = 1;

  Frame f = heartbeat();  // no ACK by contract default
  node.send(f);
  TEST_ASSERT_TRUE(node.sent_info.back().ack_req);
  TEST_ASSERT_EQUAL_UINT32(1, node.pendingCount());
  bus.advance(5000);
  TEST_ASSERT_EQUAL_INT(1, r.delivered);

  Frame g = heartbeat();  // the transport is satisfied now
  node.send(g);
  TEST_ASSERT_FALSE(node.sent_info.back().ack_req);
}

static void test_explicit_no_ack_is_never_overridden() {
  MockMeshBus bus;
  RoutingNode node(bus, kNodeId);
  node.want_ack = 1;
  SendOptions no_ack;
  no_ack.ack = 0;
  Frame f = battery(40);
  node.send(f, no_ack);
  TEST_ASSERT_FALSE(node.sent_info.back().ack_req);
  TEST_ASSERT_EQUAL_INT(0, node.asked);
}

static void test_full_pending_table_skips_the_route_check_instead_of_refusing() {
  MockMeshBus bus;
  RoutingNode node(bus, kNodeId);
  for (size_t i = 0; i < MeshCommBase::kMaxPending; i++) {
    Frame f = battery(10);
    node.send(f, SendOptions::reliable());
  }
  node.want_ack = 1;
  Frame f = heartbeat();
  TEST_ASSERT_TRUE(node.send(f) >= 0);
  TEST_ASSERT_FALSE(node.sent_info.back().ack_req);
  TEST_ASSERT_EQUAL_INT(0, node.asked);
}

static void test_ack_timeout_is_reported_before_each_retry_and_before_giving_up() {
  MockMeshBus bus;
  RoutingNode node(bus, kNodeId);  // no Gateway: every try times out
  Frame f = battery(30);
  int32_t msg_id = node.send(f, SendOptions::reliable());
  bus.advance(kRetryWindowMs);

  TEST_ASSERT_EQUAL_UINT32(4, node.sent_info.size());
  for (uint8_t i = 0; i < 4; i++) {
    TEST_ASSERT_EQUAL_UINT16((uint16_t)msg_id, node.sent_info[i].msg_id);
    TEST_ASSERT_EQUAL_UINT8(i, node.sent_info[i].attempt);
    TEST_ASSERT_TRUE(node.sent_info[i].ack_req);
  }
  TEST_ASSERT_EQUAL_UINT32(4, node.timeouts.size());  // 3 retries + giving up
  TEST_ASSERT_EQUAL_UINT16((uint16_t)msg_id, node.timeouts[0]);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_reliable_uplink_is_acked_with_gateway_time);
  RUN_TEST(test_ack_policy_and_priority_follow_the_contract);
  RUN_TEST(test_retry_keeps_msg_id_but_uses_a_new_seq);
  RUN_TEST(test_lost_ack_retry_is_delivered_once_and_acked_again);
  RUN_TEST(test_gives_up_after_retry_limit);
  RUN_TEST(test_replayed_and_repeated_frames_are_rejected_and_counted);
  RUN_TEST(test_gateway_counts_missing_frames);
  RUN_TEST(test_nodes_ignore_each_other_and_gateway_ignores_downlinks);
  RUN_TEST(test_command_without_security_layer_is_refused);
  RUN_TEST(test_authenticated_command_reaches_only_its_node_and_is_acked);
  RUN_TEST(test_tampered_auth_frame_is_dropped);
  RUN_TEST(test_queued_command_rides_on_the_ack);
  RUN_TEST(test_seq_wrap_starts_a_new_epoch);
  RUN_TEST(test_pending_table_limit);
  RUN_TEST(test_transport_can_ask_for_an_ack_on_a_routine_frame);
  RUN_TEST(test_explicit_no_ack_is_never_overridden);
  RUN_TEST(test_full_pending_table_skips_the_route_check_instead_of_refusing);
  RUN_TEST(test_ack_timeout_is_reported_before_each_retry_and_before_giving_up);
  return UNITY_END();
}
