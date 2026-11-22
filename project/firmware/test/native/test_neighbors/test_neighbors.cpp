// NeighborTable: who a device hears directly, and its link to the Gateway.
#include <unity.h>

#include "solaris/frame.h"
#include "solaris/neighbor_table.h"

using namespace solaris;
using namespace solaris::proto;

static const uint32_t kSelf = 0x5E1F0001;
static const uint32_t kWindow = 600000;  // 10 min

void setUp() {}
void tearDown() {}

// Encodes a minimal valid frame of `type` with this device_id.
static int frameBytes(MsgType type, uint32_t device_id, uint8_t* out) {
  Frame f;
  initFrame(f, type);
  f.header.device_id = device_id;
  f.header.auth = false;  // the table reads the header only
  int len = encode(f, out, kMaxFrameSize);
  TEST_ASSERT_GREATER_THAN(0, len);
  return len;
}

static void hear(NeighborTable& t, MsgType type, uint32_t device_id, uint8_t hops, uint32_t now_ms,
                 float rssi = -80.0f) {
  uint8_t buf[kMaxFrameSize];
  int len = frameBytes(type, device_id, buf);
  t.note(buf, (size_t)len, hops, rssi, 5.0f, now_ms);
}

void test_direct_uplinks_count_once_per_device() {
  NeighborTable t(kSelf);
  hear(t, MSG_HEARTBEAT, 0xA1, 0, 1000);
  hear(t, MSG_BATTERY_STATUS, 0xA1, 0, 2000);
  TEST_ASSERT_EQUAL_UINT8(1, t.count(2000, kWindow));
  hear(t, MSG_HEARTBEAT, 0xA2, 0, 3000);
  TEST_ASSERT_EQUAL_UINT8(2, t.count(3000, kWindow));
}

void test_relayed_frames_and_own_frames_are_not_neighbours() {
  NeighborTable t(kSelf);
  hear(t, MSG_HEARTBEAT, 0xA1, 1, 1000);  // came through a relay
  hear(t, MSG_HEARTBEAT, kSelf, 0, 1000);  // our own, echoed back
  TEST_ASSERT_EQUAL_UINT8(0, t.count(1000, kWindow));
}

void test_gateway_counts_as_one_neighbour_and_sets_the_link() {
  NeighborTable t(kSelf);
  TEST_ASSERT_FALSE(t.gatewayLink().heard);
  // ACKs to two different nodes: device_id is the target, the sender is the Gateway.
  hear(t, MSG_ACK, 0xA1, 0, 1000, -70.0f);
  hear(t, MSG_ACK, kSelf, 0, 2000, -72.0f);
  TEST_ASSERT_EQUAL_UINT8(1, t.count(2000, kWindow));
  TEST_ASSERT_TRUE(t.gatewayLink().heard);
  TEST_ASSERT_EQUAL_UINT8(0, t.gatewayLink().hops);
  TEST_ASSERT_EQUAL_FLOAT(-72.0f, t.gatewayLink().rssi_dbm);
  TEST_ASSERT_EQUAL_UINT32(2000, t.gatewayLink().last_ms);
}

void test_gateway_through_a_relay_sets_the_link_but_is_not_a_neighbour() {
  NeighborTable t(kSelf);
  hear(t, MSG_ACK, kSelf, 2, 1000);
  TEST_ASSERT_TRUE(t.gatewayLink().heard);
  TEST_ASSERT_EQUAL_UINT8(2, t.gatewayLink().hops);
  TEST_ASSERT_EQUAL_UINT8(0, t.count(1000, kWindow));
}

void test_neighbours_expire_after_the_window() {
  NeighborTable t(kSelf);
  hear(t, MSG_HEARTBEAT, 0xA1, 0, 1000);
  hear(t, MSG_ACK, 0xA1, 0, 1000);
  TEST_ASSERT_EQUAL_UINT8(2, t.count(1000 + kWindow, kWindow));
  TEST_ASSERT_EQUAL_UINT8(0, t.count(1001 + kWindow, kWindow));
}

void test_millis_wrap_does_not_expire_a_fresh_neighbour() {
  NeighborTable t(kSelf);
  hear(t, MSG_HEARTBEAT, 0xA1, 0, 0xFFFFFF00u);
  TEST_ASSERT_EQUAL_UINT8(1, t.count(0x100u, kWindow));
}

void test_full_table_replaces_the_oldest() {
  NeighborTable t(kSelf);
  for (uint32_t i = 0; i < NeighborTable::kCapacity; i++) hear(t, MSG_HEARTBEAT, 0x100 + i, 0, 1000 + i);
  hear(t, MSG_HEARTBEAT, 0x100, 0, 5000);  // refresh the first one
  hear(t, MSG_HEARTBEAT, 0x999, 0, 6000);  // evicts 0x101, now the oldest
  TEST_ASSERT_EQUAL_UINT8(NeighborTable::kCapacity, t.count(6000, kWindow));
  // Every entry left was heard at 1002 ms or later, so 0x101 (1001 ms) is the
  // one that went, and the refreshed 0x100 stayed.
  TEST_ASSERT_EQUAL_UINT8(NeighborTable::kCapacity, t.count(6000, 6000 - 1002));
}

void test_short_or_foreign_frames_are_ignored() {
  NeighborTable t(kSelf);
  uint8_t buf[kMaxFrameSize];
  int len = frameBytes(MSG_HEARTBEAT, 0xA1, buf);
  t.note(buf, kHeaderSize - 1, 0, -80.0f, 5.0f, 1000);  // truncated
  buf[0] = (uint8_t)((buf[0] & 0x0F) | (2 << kVersionShift));
  t.note(buf, (size_t)len, 0, -80.0f, 5.0f, 1000);  // protocol version 2
  t.note(0, 0, 0, -80.0f, 5.0f, 1000);
  TEST_ASSERT_EQUAL_UINT8(0, t.count(1000, kWindow));
  TEST_ASSERT_FALSE(t.gatewayLink().heard);
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_direct_uplinks_count_once_per_device);
  RUN_TEST(test_relayed_frames_and_own_frames_are_not_neighbours);
  RUN_TEST(test_gateway_counts_as_one_neighbour_and_sets_the_link);
  RUN_TEST(test_gateway_through_a_relay_sets_the_link_but_is_not_a_neighbour);
  RUN_TEST(test_neighbours_expire_after_the_window);
  RUN_TEST(test_millis_wrap_does_not_expire_a_fresh_neighbour);
  RUN_TEST(test_full_table_replaces_the_oldest);
  RUN_TEST(test_short_or_foreign_frames_are_ignored);
  return UNITY_END();
}
