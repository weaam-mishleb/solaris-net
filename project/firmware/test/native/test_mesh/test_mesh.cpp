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

// SF10 / CR 4/6 (20.12): every frame is ~4x longer on air, so the 10 s ACK wait tuned at
// SF8 would retry frames whose ACK is still on its way through a relay. With a transport
// that reports its airtime the wait is at least 6 x (frame + ACK airtime).
static void test_ack_wait_grows_with_airtime() {
  for (int reports = 0; reports <= 1; reports++) {
    MockMeshBus bus;
    bus.setAirtime(1500, 20000);  // ~SF10 / BW 62.5: a 37-byte ACK ~2.2 s on air
    MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig());
    node.reports_airtime = reports == 1;
    bus.setDropFilter([](uint32_t from, uint32_t, const uint8_t*, size_t) { return from == kGatewayId; });
    Frame f = battery(70);
    node.send(f, SendOptions::reliable());
    bus.advance(20000);
    // Without airtime: the 10 s floor (+ up to 2 s jitter), as before. With it: still waiting.
    TEST_ASSERT_EQUAL_UINT32(reports ? 1 : 2, node.sent.size());
    bus.advance(30000);
    TEST_ASSERT_TRUE(node.sent.size() >= 2);
  }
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

// LoRa is half-duplex: while the Gateway transmits an ACK it hears nothing. After a
// frame that asked for an ACK the Gateway is deaf for `turnaround_ms` (its own
// processing) plus the ACK's airtime; a frame on the air at any moment of that is
// lost. With the mock's default 50 ms frames and no turnaround that is 50 ms.
struct HalfDuplexGateway {
  uint32_t turnaround_ms = 0;
  uint32_t busy_until = 0;
  bool busy = false;
  std::vector<uint32_t> heard_at;
  std::vector<uint8_t> heard_type;
  void attach(MockMeshBus& bus, MockMeshComm& gw) {
    gw.onReceive([this, &bus](const Frame& f, const RxInfo&) {
      heard_at.push_back(bus.now());
      heard_type.push_back(f.header.msg_type);
      if (f.header.ack_req) {
        busy = true;
        busy_until = bus.now() + turnaround_ms + bus.airtimeFor(kHeaderSize + 5);
      }
    });
    bus.setDropFilter([this, &bus](uint32_t from, uint32_t to, const uint8_t*, size_t len) {
      uint32_t started = bus.now() - bus.airtimeFor(len);
      return to == kGatewayId && from != kGatewayId && busy && (int32_t)(started - busy_until) < 0;
    });
  }
};

static void sendBatteryThenHeartbeat(MeshConfig node_cfg, HalfDuplexGateway& hd, Recorder& r) {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId, node_cfg), gw(bus, kGatewayId, gatewayConfig());
  hd.attach(bus, gw);
  r.track(node);
  Frame b = battery(70);
  node.send(b, SendOptions::reliable());
  Frame hb = heartbeat();
  node.send(hb);
  bus.advance(node_cfg.ack_hold_ms + 5000);
}

static void test_frame_right_after_an_ack_request_is_lost_without_the_hold() {
  MeshConfig c;
  c.max_jitter_ms = 0;
  c.ack_hold_ms = 0;  // the old behaviour
  HalfDuplexGateway hd;
  Recorder r;
  sendBatteryThenHeartbeat(c, hd, r);
  TEST_ASSERT_EQUAL_UINT32(1, hd.heard_type.size());  // only the battery frame
  TEST_ASSERT_EQUAL_UINT8(MSG_BATTERY_STATUS, hd.heard_type[0]);
}

static void test_frame_after_an_ack_request_waits_for_the_ack() {
  MeshConfig c;
  c.max_jitter_ms = 0;
  HalfDuplexGateway hd;
  Recorder r;
  sendBatteryThenHeartbeat(c, hd, r);
  TEST_ASSERT_EQUAL_UINT32(2, hd.heard_type.size());
  TEST_ASSERT_EQUAL_UINT8(MSG_BATTERY_STATUS, hd.heard_type[0]);
  TEST_ASSERT_EQUAL_UINT8(MSG_HEARTBEAT, hd.heard_type[1]);
  TEST_ASSERT_TRUE(hd.heard_at[1] - hd.heard_at[0] >= c.ack_hold_ms);
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
}

static void test_ack_request_goes_after_frames_queued_before_it() {
  // Default jitter: the heartbeat queued first may draw a later start than the
  // battery frame queued after it. The battery frame must still go last.
  for (int round = 0; round < 20; round++) {
    MockMeshBus bus;
    MeshConfig c;
    MockMeshComm node(bus, kNodeId, c), other(bus, kOtherNodeId, c), gw(bus, kGatewayId, gatewayConfig());
    HalfDuplexGateway hd;
    hd.attach(bus, gw);
    for (int k = 0; k < round; k++) {  // other draws from the bus's random stream each round
      Frame x = heartbeat();
      other.send(x);
    }
    bus.advance(c.max_jitter_ms + 200 + (uint32_t)round * 50);  // other's frames go out one by one
    hd.heard_type.clear();
    hd.heard_at.clear();
    Frame hb = heartbeat();
    node.send(hb);
    Frame b = battery(60);
    node.send(b, SendOptions::reliable());
    Frame hb2 = heartbeat();
    node.send(hb2);
    bus.advance(c.max_jitter_ms + c.ack_hold_ms + 5000);
    TEST_ASSERT_EQUAL_UINT32(3, hd.heard_type.size());
    TEST_ASSERT_EQUAL_UINT8(MSG_BATTERY_STATUS, hd.heard_type[1]);
  }
}

static void test_frames_leave_in_seq_order_and_none_is_late() {
  // A wake-up's frames with the default jitter (0-2 s each): none may overtake an
  // earlier one, or the Gateway's replay window drops the earlier one as LATE.
  for (int round = 0; round < 20; round++) {
    MockMeshBus bus;
    MeshConfig c;
    MockMeshComm node(bus, kNodeId, c), other(bus, kOtherNodeId, c), gw(bus, kGatewayId, gatewayConfig());
    for (int k = 0; k < round; k++) {
      Frame x = heartbeat();
      other.send(x);
    }
    bus.advance(c.max_jitter_ms + 200 + (uint32_t)round * 50);  // other's frames go out one by one
    HalfDuplexGateway hd;
    hd.attach(bus, gw);
    Frame frames[6] = {heartbeat(), battery(40), heartbeat(), heartbeat(), battery(41), heartbeat()};
    for (int i = 0; i < 6; i++) node.send(frames[i], i == 1 ? SendOptions::reliable() : SendOptions());
    bus.advance(6 * c.max_jitter_ms + c.ack_hold_ms + 5000);
    TEST_ASSERT_EQUAL_UINT32(0, gw.stats().rx_late);
    TEST_ASSERT_EQUAL_UINT32(6, hd.heard_type.size());
  }
}

// SCRUM-27 (Yair, 27.11, boards from main with #50): the frame after BATTERY_STATUS
// was still lost on every battery cycle, 89.3 % delivery. A 20-channel SENSOR_DATA is
// about 1 s on air at SF8/BW62.5, and the BATTERY_STATUS queued behind it leaves only
// when it is done. A hold counted from the battery frame's scheduled start therefore
// ended about 1.5 s after it was off the air, and NETWORK_STATUS went out while a
// Gateway that takes a while to answer was still busy with the ACK.
static Frame fullSensorData() {
  Frame f;
  initFrame(f, MSG_SENSOR_DATA);
  f.body.sensor.count = 20;
  for (uint8_t i = 0; i < 20; i++) {
    f.body.sensor.records[i].sensor_id = (uint8_t)(i + 1);
    f.body.sensor.records[i].sensor_type = 1;
    f.body.sensor.records[i].value = 2000 + i;
  }
  return f;
}

static Frame networkStatus() {
  Frame f;
  initFrame(f, MSG_NETWORK_STATUS);
  f.body.network.rssi = -35;
  f.body.network.neighbor_count = 1;
  return f;
}

static void sendSensorBatteryNetwork(bool reports_airtime, HalfDuplexGateway& hd) {
  MockMeshBus bus;
  bus.setAirtime(150, 5600);  // SF8/BW62.5: a full SENSOR_DATA is about 1 s on air
  MeshConfig c;
  c.max_jitter_ms = 0;
  MockMeshComm node(bus, kNodeId, c), gw(bus, kGatewayId, gatewayConfig());
  node.reports_airtime = reports_airtime;
  hd.turnaround_ms = 1500;
  hd.attach(bus, gw);
  Frame s = fullSensorData();
  node.send(s);
  Frame b = battery(70);
  node.send(b, SendOptions::reliable());
  Frame n = networkStatus();
  node.send(n);
  bus.advance(c.ack_hold_ms + 10000);
}

static void test_hold_from_the_scheduled_start_loses_the_frame_after_the_battery_frame() {
  HalfDuplexGateway hd;
  sendSensorBatteryNetwork(false, hd);  // the behaviour of #50
  TEST_ASSERT_EQUAL_UINT32(2, hd.heard_type.size());
  TEST_ASSERT_EQUAL_UINT8(MSG_SENSOR_DATA, hd.heard_type[0]);
  TEST_ASSERT_EQUAL_UINT8(MSG_BATTERY_STATUS, hd.heard_type[1]);
}

static void test_hold_counts_from_when_the_battery_frame_is_off_the_air() {
  HalfDuplexGateway hd;
  sendSensorBatteryNetwork(true, hd);
  TEST_ASSERT_EQUAL_UINT32(3, hd.heard_type.size());
  TEST_ASSERT_EQUAL_UINT8(MSG_BATTERY_STATUS, hd.heard_type[1]);
  TEST_ASSERT_EQUAL_UINT8(MSG_NETWORK_STATUS, hd.heard_type[2]);
  // heard_at is the end of each frame: the gap holds the hold plus NETWORK_STATUS's own airtime
  TEST_ASSERT_TRUE(hd.heard_at[2] - hd.heard_at[1] >= MeshConfig().ack_hold_ms);
}

static void test_a_nodes_frames_never_overlap_on_the_air() {
  // One radio: each frame starts after the previous one ends, whatever the jitter.
  MockMeshBus bus;
  bus.setAirtime(150, 5600);
  MeshConfig c;
  MockMeshComm node(bus, kNodeId, c), gw(bus, kGatewayId, gatewayConfig());
  std::vector<uint32_t> at;
  gw.onReceive([&](const Frame&, const RxInfo&) { at.push_back(bus.now()); });
  Frame frames[4] = {fullSensorData(), heartbeat(), networkStatus(), heartbeat()};
  for (int i = 0; i < 4; i++) node.send(frames[i]);
  bus.advance(4 * c.max_jitter_ms + 10000);
  TEST_ASSERT_EQUAL_UINT32(4, at.size());
  for (size_t i = 1; i < at.size(); i++) TEST_ASSERT_TRUE(at[i] - at[i - 1] >= bus.airtimeFor(kHeaderSize));
}

static void test_gateway_acks_are_not_held() {
  MockMeshBus bus;
  MeshConfig c;
  c.max_jitter_ms = 0;
  MockMeshComm node(bus, kNodeId, c), gw(bus, kGatewayId, gatewayConfig());
  Recorder r;
  r.track(node);
  Frame b = battery(55);
  node.send(b, SendOptions::reliable());
  bus.advance(200);  // frame 50 ms + ACK 50 ms: no hold on the Gateway side
  TEST_ASSERT_EQUAL_INT(1, r.delivered);
}

// Polling demo (SCRUM-62): one POLL for every node, each node echoes poll_id.
static void test_poll_reaches_every_node_and_answers_come_back() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), other(bus, kOtherNodeId), gw(bus, kGatewayId, gatewayConfig());
  std::vector<uint32_t> polled;  // device ids that heard the poll
  node.onReceive([&](const Frame& f, const RxInfo&) {
    if (f.header.msg_type != MSG_POLL) return;
    polled.push_back(node.deviceId());
    Frame r;
    initFrame(r, MSG_POLL_RESPONSE);
    r.body.poll_response.poll_id = f.body.poll.poll_id;
    r.body.poll_response.battery_pct = 80;
    node.send(r);
  });
  other.onReceive([&](const Frame& f, const RxInfo&) {
    if (f.header.msg_type == MSG_POLL) polled.push_back(other.deviceId());
  });
  std::vector<Frame> answers;
  gw.onReceive([&](const Frame& f, const RxInfo&) {
    if (f.header.msg_type == MSG_POLL_RESPONSE) answers.push_back(f);
  });
  Frame p;
  initFrame(p, MSG_POLL);
  p.header.device_id = kBroadcastDeviceId;
  p.body.poll.poll_id = 42;
  TEST_ASSERT_TRUE(gw.send(p) >= 0);
  bus.advance(1000);
  TEST_ASSERT_EQUAL_UINT32(2, polled.size());
  TEST_ASSERT_EQUAL_UINT32(1, answers.size());
  TEST_ASSERT_EQUAL_HEX32(kNodeId, answers[0].header.device_id);
  TEST_ASSERT_EQUAL_UINT32(42, answers[0].body.poll_response.poll_id);
  TEST_ASSERT_EQUAL_UINT8(80, answers[0].body.poll_response.battery_pct);
  TEST_ASSERT_FALSE(answers[0].header.ack_req);
}

static void test_poll_for_one_device_id_is_not_taken_as_a_broadcast() {
  MockMeshBus bus;
  MockMeshComm node(bus, kNodeId), gw(bus, kGatewayId, gatewayConfig()), gw2(bus, kOtherNodeId, gatewayConfig());
  int polls = 0, gw2_polls = 0;
  node.onReceive([&](const Frame& f, const RxInfo&) { polls += f.header.msg_type == MSG_POLL; });
  gw2.onReceive([&](const Frame& f, const RxInfo&) { gw2_polls += f.header.msg_type == MSG_POLL; });
  Frame p;
  initFrame(p, MSG_POLL);
  p.header.device_id = kNodeId;  // a POLL is only ever broadcast
  gw.send(p);
  Frame b;
  initFrame(b, MSG_POLL);
  b.header.device_id = kBroadcastDeviceId;
  gw.send(b);
  bus.advance(1000);
  TEST_ASSERT_EQUAL_INT(1, polls);
  TEST_ASSERT_EQUAL_INT(0, gw2_polls);  // a Gateway ignores POLLs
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

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_reliable_uplink_is_acked_with_gateway_time);
  RUN_TEST(test_ack_policy_and_priority_follow_the_contract);
  RUN_TEST(test_retry_keeps_msg_id_but_uses_a_new_seq);
  RUN_TEST(test_lost_ack_retry_is_delivered_once_and_acked_again);
  RUN_TEST(test_gives_up_after_retry_limit);
  RUN_TEST(test_ack_wait_grows_with_airtime);
  RUN_TEST(test_replayed_and_repeated_frames_are_rejected_and_counted);
  RUN_TEST(test_gateway_counts_missing_frames);
  RUN_TEST(test_nodes_ignore_each_other_and_gateway_ignores_downlinks);
  RUN_TEST(test_command_without_security_layer_is_refused);
  RUN_TEST(test_authenticated_command_reaches_only_its_node_and_is_acked);
  RUN_TEST(test_tampered_auth_frame_is_dropped);
  RUN_TEST(test_queued_command_rides_on_the_ack);
  RUN_TEST(test_seq_wrap_starts_a_new_epoch);
  RUN_TEST(test_pending_table_limit);
  RUN_TEST(test_frame_right_after_an_ack_request_is_lost_without_the_hold);
  RUN_TEST(test_frame_after_an_ack_request_waits_for_the_ack);
  RUN_TEST(test_ack_request_goes_after_frames_queued_before_it);
  RUN_TEST(test_frames_leave_in_seq_order_and_none_is_late);
  RUN_TEST(test_hold_from_the_scheduled_start_loses_the_frame_after_the_battery_frame);
  RUN_TEST(test_hold_counts_from_when_the_battery_frame_is_off_the_air);
  RUN_TEST(test_a_nodes_frames_never_overlap_on_the_air);
  RUN_TEST(test_poll_reaches_every_node_and_answers_come_back);
  RUN_TEST(test_poll_for_one_device_id_is_not_taken_as_a_broadcast);
  RUN_TEST(test_gateway_acks_are_not_held);
  return UNITY_END();
}
