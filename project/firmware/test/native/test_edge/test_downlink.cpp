// CONFIG_UPDATE and COMMAND received by an Edge node, on their own and through
// the mock mesh.
#include <string.h>
#include <unity.h>

#include <vector>

#include "solaris/edge/downlink.h"
#include "solaris/mock_mesh.h"

using namespace solaris;
using namespace solaris::edge;

static const uint32_t kEdgeId = 0x0000E001;
static const uint32_t kGatewayId = 0x0000B001;

static proto::Frame configFrame(uint16_t version, const std::vector<uint8_t>& tlv, uint16_t msg_id = 7) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_CONFIG_UPDATE);
  f.header.device_id = kEdgeId;
  f.header.msg_id = msg_id;
  f.body.config.config_version = version;
  f.body.config.tlv_len = (uint8_t)tlv.size();
  memcpy(f.body.config.tlv, tlv.data(), tlv.size());
  return f;
}

static proto::Frame commandFrame(uint8_t cmd, uint32_t gw_seq, uint16_t msg_id = 9) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_COMMAND);
  f.header.device_id = kEdgeId;
  f.header.msg_id = msg_id;
  f.body.command.cmd_id = 100;
  f.body.command.gw_seq = gw_seq;
  f.body.command.cmd = cmd;
  return f;
}

// report_interval_s = value (TLV 0x01, u32 LE)
static std::vector<uint8_t> interval(uint32_t s) {
  return {proto::CFG_REPORT_INTERVAL_S, 4, (uint8_t)s, (uint8_t)(s >> 8), (uint8_t)(s >> 16), (uint8_t)(s >> 24)};
}

// ---- CONFIG_UPDATE -------------------------------------------------------------

static void test_config_update_applied() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;
  DownlinkOutcome o = handleDownlink(configFrame(2, interval(300)), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_CONFIG_APPLIED, o.result);
  TEST_ASSERT_EQUAL_HEX8(ACT_SAVE_CONFIG, o.actions);
  TEST_ASSERT_FALSE(o.reply_error);
  TEST_ASSERT_EQUAL_UINT32(300, c.report_interval_s);
  TEST_ASSERT_EQUAL_UINT16(2, c.config_version);
}

static void test_config_update_repeat_changes_nothing() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;
  handleDownlink(configFrame(2, interval(300)), c, gw_seq);
  DownlinkOutcome o = handleDownlink(configFrame(2, interval(600)), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_CONFIG_UNCHANGED, o.result);
  TEST_ASSERT_EQUAL_HEX8(0, o.actions);
  TEST_ASSERT_FALSE(o.reply_error);
  TEST_ASSERT_EQUAL_UINT32(300, c.report_interval_s);
}

static void test_config_update_invalid_replies_error_and_keeps_config() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;
  DownlinkOutcome o = handleDownlink(configFrame(2, interval(0), 0x1234), c, gw_seq);  // interval 0 (spec edge case)
  TEST_ASSERT_EQUAL(DL_CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL_HEX8(0, o.actions);
  TEST_ASSERT_TRUE(o.reply_error);
  TEST_ASSERT_EQUAL_HEX16(0x1234, o.error.ref_msg_id);
  TEST_ASSERT_EQUAL_HEX16(proto::E_CFG_INVALID, o.error.code);
  TEST_ASSERT_EQUAL_HEX16(proto::CFG_REPORT_INTERVAL_S, o.error.detail);
  TEST_ASSERT_EQUAL_UINT32(defaultNodeConfig().report_interval_s, c.report_interval_s);
  TEST_ASSERT_EQUAL_UINT16(defaultNodeConfig().config_version, c.config_version);
}

static void test_config_update_bad_length_detail_is_format() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;
  std::vector<uint8_t> tlv = {proto::CFG_HEARTBEAT_EVERY_N, 2, 4, 0};  // u8 sent as 2 bytes
  DownlinkOutcome o = handleDownlink(configFrame(2, tlv), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_CONFIG_INVALID, o.result);
  TEST_ASSERT_EQUAL_HEX16(0x00FF, o.error.detail);
}

// ---- COMMAND -------------------------------------------------------------------

static void test_commands_map_to_actions() {
  struct { uint8_t cmd; uint8_t action; } cases[] = {
      {proto::CMD_REPORT_NOW, ACT_REPORT_NOW},
      {proto::CMD_REBOOT, ACT_REBOOT},
      {proto::CMD_IDENTIFY, ACT_IDENTIFY},
      {proto::CMD_FACTORY_RESET, ACT_FACTORY_RESET},
  };
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;
  for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
    DownlinkOutcome o = handleDownlink(commandFrame(cases[i].cmd, (uint32_t)(i + 1)), c, gw_seq);
    TEST_ASSERT_EQUAL_MESSAGE(DL_COMMAND_ACCEPTED, o.result, commandName(cases[i].cmd));
    TEST_ASSERT_EQUAL_HEX8_MESSAGE(cases[i].action, o.actions, commandName(cases[i].cmd));
    TEST_ASSERT_FALSE(o.reply_error);
    TEST_ASSERT_EQUAL_UINT32(i + 1, gw_seq);
  }
}

static void test_same_gw_seq_is_not_run_twice() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 4;
  TEST_ASSERT_EQUAL(DL_COMMAND_ACCEPTED, handleDownlink(commandFrame(proto::CMD_REBOOT, 5), c, gw_seq).result);
  DownlinkOutcome o = handleDownlink(commandFrame(proto::CMD_REBOOT, 5), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_COMMAND_DUPLICATE, o.result);
  TEST_ASSERT_EQUAL_HEX8(0, o.actions);
  TEST_ASSERT_FALSE(o.reply_error);
}

static void test_older_gw_seq_is_a_replay() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 10;
  DownlinkOutcome o = handleDownlink(commandFrame(proto::CMD_FACTORY_RESET, 3, 0x0042), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_COMMAND_REPLAY, o.result);
  TEST_ASSERT_EQUAL_HEX8(0, o.actions);
  TEST_ASSERT_TRUE(o.reply_error);
  TEST_ASSERT_EQUAL_HEX16(proto::E_REPLAY, o.error.code);
  TEST_ASSERT_EQUAL_HEX16(0x0042, o.error.ref_msg_id);
  TEST_ASSERT_EQUAL_UINT32(10, gw_seq);
}

static void test_first_command_needs_gw_seq_above_zero() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;  // nothing accepted yet
  TEST_ASSERT_EQUAL(DL_COMMAND_DUPLICATE, handleDownlink(commandFrame(proto::CMD_REBOOT, 0), c, gw_seq).result);
}

static void test_unknown_and_unsupported_commands() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 0;
  DownlinkOutcome o = handleDownlink(commandFrame(0x7F, 1), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_COMMAND_UNKNOWN, o.result);
  TEST_ASSERT_EQUAL_HEX16(proto::E_CMD_UNKNOWN, o.error.code);
  TEST_ASSERT_EQUAL_HEX16(0x7F, o.error.detail);
  TEST_ASSERT_EQUAL_UINT32(1, gw_seq);  // authenticated and fresh: it still counts

  o = handleDownlink(commandFrame(proto::CMD_OTA_BEGIN, 2), c, gw_seq);
  TEST_ASSERT_EQUAL(DL_COMMAND_UNSUPPORTED, o.result);
  TEST_ASSERT_EQUAL_HEX16(proto::E_UNSUPPORTED, o.error.code);
  TEST_ASSERT_EQUAL_HEX8(0, o.actions);
}

static void test_other_frames_are_ignored() {
  NodeConfig c = defaultNodeConfig();
  uint32_t gw_seq = 3;
  proto::Frame f;
  proto::initFrame(f, proto::MSG_ERROR);
  DownlinkOutcome o = handleDownlink(f, c, gw_seq);
  TEST_ASSERT_EQUAL(DL_IGNORED, o.result);
  TEST_ASSERT_FALSE(o.reply_error);
  TEST_ASSERT_EQUAL_UINT32(3, gw_seq);
}

static void test_report_now_sends_everything() {
  SensorReport r;
  memset(&r, 0, sizeof(r));
  r.data.count = 1;
  r.data.records[0].sensor_id = 1;
  r.data.records[0].sensor_type = proto::SENSOR_TEMPERATURE;
  r.data.records[0].value = 2000;
  WakePlan p = planReportNow(defaultNodeConfig(), r, 0);
  TEST_ASSERT_TRUE(p.sensor_data);
  TEST_ASSERT_TRUE(p.battery_status);
  TEST_ASSERT_TRUE(p.device_status);
  TEST_ASSERT_FALSE(p.heartbeat);
  TEST_ASSERT_FALSE(p.alert);
}

// ---- through the mock mesh ---------------------------------------------------------

// Stands in for the Gateway & Security layer's keys: a fixed tag. Only for tests.
class TestAuthMesh : public MockMeshComm {
 public:
  TestAuthMesh(MockMeshBus& bus, uint32_t id, const MeshConfig& cfg) : MockMeshComm(bus, id, cfg) {}

 protected:
  bool computeAuthTag(const uint8_t*, size_t, uint8_t tag[proto::kAuthTagSize]) override {
    memset(tag, 0xA5, proto::kAuthTagSize);
    return true;
  }
  bool verifyAuthTag(const uint8_t*, size_t, const uint8_t tag[proto::kAuthTagSize]) override {
    for (size_t i = 0; i < proto::kAuthTagSize; i++)
      if (tag[i] != 0xA5) return false;
    return true;
  }
};

static MeshConfig gatewayConfig() {
  MeshConfig c;
  c.role = ROLE_GATEWAY;
  return c;
}

// The Edge side of the RX window: hand each received frame to handleDownlink()
// and reply with ERROR when it says so, as src/edge/main.cpp does.
struct EdgeApp {
  NodeConfig config;
  uint32_t last_gw_seq;
  std::vector<DownlinkOutcome> outcomes;
  EdgeApp() : config(defaultNodeConfig()), last_gw_seq(0) {}
  void attach(MeshCommBase& comm) {
    comm.onReceive([this, &comm](const proto::Frame& f, const RxInfo&) {
      DownlinkOutcome o = handleDownlink(f, config, last_gw_seq);
      if (o.reply_error) sendError(comm, o.error);
      outcomes.push_back(o);
    });
  }
};

static void test_invalid_config_over_the_mesh_gets_ack_then_error() {
  MockMeshBus bus;
  TestAuthMesh edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  TestAuthMesh gw(bus, kGatewayId, gatewayConfig());
  EdgeApp app;
  app.attach(edge);
  std::vector<proto::Frame> at_gw;
  gw.onReceive([&](const proto::Frame& f, const RxInfo&) { at_gw.push_back(f); });
  int acked = 0;
  gw.onDelivery([&](uint32_t, uint16_t, bool ok) { acked += ok ? 1 : 0; });

  proto::Frame f = configFrame(2, interval(0));
  int32_t msg_id = gw.send(f);
  TEST_ASSERT_TRUE(msg_id >= 0);
  bus.advance(5000);

  TEST_ASSERT_EQUAL(1, (int)app.outcomes.size());
  TEST_ASSERT_EQUAL(DL_CONFIG_INVALID, app.outcomes[0].result);
  TEST_ASSERT_EQUAL(1, acked);  // the Mesh Comm API ACKed the frame on arrival
  TEST_ASSERT_EQUAL(1, (int)at_gw.size());
  TEST_ASSERT_EQUAL_UINT8(proto::MSG_ERROR, at_gw[0].header.msg_type);
  TEST_ASSERT_EQUAL_HEX16((uint16_t)msg_id, at_gw[0].body.error.ref_msg_id);
  TEST_ASSERT_EQUAL_HEX16(proto::E_CFG_INVALID, at_gw[0].body.error.code);
  TEST_ASSERT_EQUAL_UINT8(0, at_gw[0].header.priority);
  TEST_ASSERT_EQUAL_UINT32(0, edge.pendingCount());  // the Gateway ACKed the ERROR
}

static void test_command_over_the_mesh() {
  MockMeshBus bus;
  TestAuthMesh edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  TestAuthMesh gw(bus, kGatewayId, gatewayConfig());
  EdgeApp app;
  app.attach(edge);

  proto::Frame f = commandFrame(proto::CMD_IDENTIFY, 1);
  TEST_ASSERT_TRUE(gw.send(f) >= 0);
  bus.advance(5000);

  TEST_ASSERT_EQUAL(1, (int)app.outcomes.size());
  TEST_ASSERT_EQUAL(DL_COMMAND_ACCEPTED, app.outcomes[0].result);
  TEST_ASSERT_EQUAL_HEX8(ACT_IDENTIFY, app.outcomes[0].actions);
  TEST_ASSERT_EQUAL_UINT32(1, app.last_gw_seq);
  TEST_ASSERT_EQUAL_UINT32(0, gw.pendingCount());  // the Edge ACKed it
}

static void test_without_keys_commands_never_reach_the_app() {
  // Today's firmware: no security layer yet, so the default hooks reject auth frames.
  MockMeshBus bus;
  MockMeshComm edge(bus, kEdgeId, edgeMeshConfig(defaultNodeConfig()));
  TestAuthMesh gw(bus, kGatewayId, gatewayConfig());
  EdgeApp app;
  app.attach(edge);

  proto::Frame f = commandFrame(proto::CMD_FACTORY_RESET, 1);
  gw.send(f);
  bus.advance(2000);

  TEST_ASSERT_EQUAL(0, (int)app.outcomes.size());
  TEST_ASSERT_TRUE(edge.stats().rx_auth_fail >= 1);
  TEST_ASSERT_EQUAL_UINT32(0, app.last_gw_seq);
}

void run_downlink_tests() {
  RUN_TEST(test_config_update_applied);
  RUN_TEST(test_config_update_repeat_changes_nothing);
  RUN_TEST(test_config_update_invalid_replies_error_and_keeps_config);
  RUN_TEST(test_config_update_bad_length_detail_is_format);
  RUN_TEST(test_commands_map_to_actions);
  RUN_TEST(test_same_gw_seq_is_not_run_twice);
  RUN_TEST(test_older_gw_seq_is_a_replay);
  RUN_TEST(test_first_command_needs_gw_seq_above_zero);
  RUN_TEST(test_unknown_and_unsupported_commands);
  RUN_TEST(test_other_frames_are_ignored);
  RUN_TEST(test_report_now_sends_everything);
  RUN_TEST(test_invalid_config_over_the_mesh_gets_ack_then_error);
  RUN_TEST(test_command_over_the_mesh);
  RUN_TEST(test_without_keys_commands_never_reach_the_app);
}
