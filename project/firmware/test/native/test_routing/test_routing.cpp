// RouteTable (direct routing to the Gateway, T040) and HopTable. Includes the
// T059 case: a direct send that misses its ACK drops the path, and the retry floods.
#include <string.h>
#include <unity.h>

#include "solaris/frame.h"
#include "solaris/routing.h"

using namespace solaris;
using namespace solaris::proto;

static const uint32_t kConfirm = 300000;  // 5 min
static const uint32_t kProbeGap = 60000;  // 1 min

void setUp() {}
void tearDown() {}

static RouteTable::Config cfg() {
  RouteTable::Config c;
  c.confirm_ms = kConfirm;
  c.probe_gap_ms = kProbeGap;
  return c;
}

// A Gateway flood that passed relays A, B, C (1-byte hashes) on its way to us.
static const uint8_t kFloodPath[] = {0xA1, 0xB2, 0xC3};
static const uint8_t kFloodLen = 3;  // hash size 1, 3 hashes

void test_path_is_the_reverse_of_the_gateway_flood() {
  RouteTable r(cfg());
  TEST_ASSERT_FALSE(r.valid());
  TEST_ASSERT_TRUE(r.learnFromFlood(kFloodPath, kFloodLen, 1000));
  TEST_ASSERT_TRUE(r.valid());
  TEST_ASSERT_EQUAL_UINT8(3, r.hopCount());
  TEST_ASSERT_EQUAL_UINT8(kFloodLen, r.pathLen());
  const uint8_t expected[] = {0xC3, 0xB2, 0xA1};  // nearest relay first
  TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, r.path(), 3);
  TEST_ASSERT_TRUE(r.useDirect(1000));
  TEST_ASSERT_EQUAL_UINT32(1, r.stats().learned);
}

void test_two_byte_hashes_are_reversed_as_whole_entries() {
  RouteTable r(cfg());
  const uint8_t path[] = {0x11, 0x12, 0x21, 0x22};
  const uint8_t len = (uint8_t)((1 << 6) | 2);  // hash size 2, 2 hashes
  TEST_ASSERT_TRUE(r.learnFromFlood(path, len, 0));
  const uint8_t expected[] = {0x21, 0x22, 0x11, 0x12};
  TEST_ASSERT_EQUAL_UINT8_ARRAY(expected, r.path(), 4);
  TEST_ASSERT_EQUAL_UINT8(2, r.hopCount());
}

void test_gateway_in_range_gives_a_zero_hop_route() {
  RouteTable r(cfg());
  TEST_ASSERT_TRUE(r.learnFromFlood(0, 0, 0));
  TEST_ASSERT_TRUE(r.valid());
  TEST_ASSERT_EQUAL_UINT8(0, r.hopCount());
  TEST_ASSERT_TRUE(r.useDirect(0));
}

void test_same_path_again_is_not_a_change_but_a_new_one_is() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  TEST_ASSERT_FALSE(r.learnFromFlood(kFloodPath, kFloodLen, 10));  // nothing new to save
  const uint8_t other[] = {0xD4};
  TEST_ASSERT_TRUE(r.learnFromFlood(other, 1, 20));
  TEST_ASSERT_EQUAL_UINT8(1, r.hopCount());
  TEST_ASSERT_EQUAL_UINT32(2, r.stats().learned);
}

void test_invalid_path_encoding_is_ignored() {
  RouteTable r(cfg());
  uint8_t path[64] = {0};
  TEST_ASSERT_FALSE(r.learnFromFlood(path, (uint8_t)((3 << 6) | 1), 0));  // hash size 4: reserved
  TEST_ASSERT_FALSE(r.learnFromFlood(path, (uint8_t)((2 << 6) | 30), 0));  // 90 bytes > 64
  TEST_ASSERT_FALSE(r.valid());
}

// T059: path invalidation -> flood fallback.
void test_missed_ack_on_a_direct_send_drops_the_path_and_the_retry_floods() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  TEST_ASSERT_TRUE(r.useDirect(1000));
  r.noteSent(42, true, true);  // first try, direct, waits for an ACK

  TEST_ASSERT_TRUE(r.onAckTimeout(42));  // the relay on the path is gone
  TEST_ASSERT_FALSE(r.valid());
  TEST_ASSERT_FALSE(r.useDirect(11000));  // so the retry floods
  TEST_ASSERT_EQUAL_UINT32(1, r.stats().dropped);
  r.noteSent(42, false, true);

  // The Gateway answers the flood; its ACK came another way and brings a new path.
  const uint8_t detour[] = {0xE5, 0xF6};
  r.learnFromFlood(detour, 2, 12000);
  TEST_ASSERT_TRUE(r.useDirect(12000));
  TEST_ASSERT_EQUAL_UINT8(2, r.hopCount());
}

void test_missed_ack_after_a_flood_send_keeps_the_path() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  r.noteSent(7, true, true);
  r.noteSent(7, false, true);  // its last transmission flooded
  TEST_ASSERT_FALSE(r.onAckTimeout(7));
  TEST_ASSERT_TRUE(r.valid());
}

void test_sends_without_ack_are_not_tracked() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  r.noteSent(9, true, false);
  TEST_ASSERT_FALSE(r.onAckTimeout(9));
  TEST_ASSERT_TRUE(r.valid());
  TEST_ASSERT_EQUAL_UINT32(1, r.stats().direct_sends);
}

void test_unconfirmed_path_asks_for_an_ack_at_most_once_per_gap() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  TEST_ASSERT_FALSE(r.takeProbe(kConfirm));  // still fresh
  TEST_ASSERT_TRUE(r.takeProbe(kConfirm + 1));
  TEST_ASSERT_FALSE(r.takeProbe(kConfirm + kProbeGap - 1));
  TEST_ASSERT_TRUE(r.takeProbe(kConfirm + kProbeGap + 1));
  TEST_ASSERT_EQUAL_UINT32(2, r.stats().probes);

  r.confirm(kConfirm + kProbeGap + 500);  // the ACK came back along the path
  TEST_ASSERT_FALSE(r.takeProbe(kConfirm + 2 * kProbeGap + 1000));
}

void test_path_not_confirmed_for_twice_the_interval_is_not_used() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  TEST_ASSERT_TRUE(r.useDirect(2 * kConfirm));
  TEST_ASSERT_FALSE(r.useDirect(2 * kConfirm + 1));
}

void test_without_a_path_sends_flood_and_ask_for_an_ack_to_find_one() {
  RouteTable r(cfg());
  TEST_ASSERT_FALSE(r.useDirect(0));
  TEST_ASSERT_TRUE(r.takeProbe(0));
  TEST_ASSERT_FALSE(r.takeProbe(1000));
  TEST_ASSERT_TRUE(r.takeProbe(kProbeGap));
}

void test_confirm_without_a_path_does_nothing() {
  RouteTable r(cfg());
  r.confirm(1000);
  TEST_ASSERT_FALSE(r.valid());
}

void test_millis_wrap_keeps_a_fresh_path() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0xFFFFFF00u);
  TEST_ASSERT_TRUE(r.useDirect(0x100u));
  TEST_ASSERT_FALSE(r.takeProbe(0x100u));
}

void test_saved_path_is_used_after_restore_and_checked_first() {
  RouteTable before(cfg());
  before.learnFromFlood(kFloodPath, kFloodLen, 0);
  RouteTable::Snapshot snap;
  before.save(snap);

  RouteTable after(cfg());
  TEST_ASSERT_TRUE(after.restore(snap, 5000));
  TEST_ASSERT_TRUE(after.useDirect(5000));
  TEST_ASSERT_EQUAL_UINT8_ARRAY(before.path(), after.path(), 3);
  TEST_ASSERT_TRUE(after.takeProbe(5000));  // first send checks it
  after.confirm(6000);
  TEST_ASSERT_FALSE(after.takeProbe(6000 + kProbeGap));
}

void test_no_path_and_bad_snapshots_restore_nothing() {
  RouteTable none(cfg());
  RouteTable::Snapshot snap;
  none.save(snap);
  TEST_ASSERT_EQUAL_UINT8(RouteTable::kNoRoute, snap.path_len);

  RouteTable r(cfg());
  TEST_ASSERT_FALSE(r.restore(snap, 0));
  snap.path_len = (uint8_t)((3 << 6) | 1);  // hash size 4
  TEST_ASSERT_FALSE(r.restore(snap, 0));
  TEST_ASSERT_FALSE(r.valid());
}

void test_dropped_path_saves_as_no_route() {
  RouteTable r(cfg());
  r.learnFromFlood(kFloodPath, kFloodLen, 0);
  r.noteSent(1, true, true);
  r.onAckTimeout(1);
  RouteTable::Snapshot snap;
  r.save(snap);
  TEST_ASSERT_EQUAL_UINT8(RouteTable::kNoRoute, snap.path_len);
}

void test_hop_table_remembers_updates_and_evicts_the_oldest() {
  HopTable t;
  uint8_t hops = 99;
  TEST_ASSERT_FALSE(t.lookup(0xA1, hops));
  t.remember(0xA1, 2);
  TEST_ASSERT_TRUE(t.lookup(0xA1, hops));
  TEST_ASSERT_EQUAL_UINT8(2, hops);
  t.remember(0xA1, 1);
  t.lookup(0xA1, hops);
  TEST_ASSERT_EQUAL_UINT8(1, hops);

  for (uint32_t i = 0; i < HopTable::kCapacity; i++) t.remember(0x1000 + i, 3);  // pushes 0xA1 out
  TEST_ASSERT_FALSE(t.lookup(0xA1, hops));
  TEST_ASSERT_TRUE(t.lookup(0x1000, hops));
}

void test_peek_header_reads_type_and_device_id() {
  Frame f;
  initFrame(f, MSG_HEARTBEAT);
  f.header.device_id = 0x12345678;
  uint8_t buf[kMaxFrameSize];
  int len = encode(f, buf, sizeof(buf));
  uint8_t type = 0;
  uint32_t id = 0;
  TEST_ASSERT_TRUE(peekHeader(buf, (size_t)len, type, id));
  TEST_ASSERT_EQUAL_UINT8(MSG_HEARTBEAT, type);
  TEST_ASSERT_EQUAL_HEX32(0x12345678, id);
  TEST_ASSERT_FALSE(peekHeader(buf, kHeaderSize - 1, type, id));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_path_is_the_reverse_of_the_gateway_flood);
  RUN_TEST(test_two_byte_hashes_are_reversed_as_whole_entries);
  RUN_TEST(test_gateway_in_range_gives_a_zero_hop_route);
  RUN_TEST(test_same_path_again_is_not_a_change_but_a_new_one_is);
  RUN_TEST(test_invalid_path_encoding_is_ignored);
  RUN_TEST(test_missed_ack_on_a_direct_send_drops_the_path_and_the_retry_floods);
  RUN_TEST(test_missed_ack_after_a_flood_send_keeps_the_path);
  RUN_TEST(test_sends_without_ack_are_not_tracked);
  RUN_TEST(test_unconfirmed_path_asks_for_an_ack_at_most_once_per_gap);
  RUN_TEST(test_path_not_confirmed_for_twice_the_interval_is_not_used);
  RUN_TEST(test_without_a_path_sends_flood_and_ask_for_an_ack_to_find_one);
  RUN_TEST(test_confirm_without_a_path_does_nothing);
  RUN_TEST(test_millis_wrap_keeps_a_fresh_path);
  RUN_TEST(test_saved_path_is_used_after_restore_and_checked_first);
  RUN_TEST(test_no_path_and_bad_snapshots_restore_nothing);
  RUN_TEST(test_dropped_path_saves_as_no_route);
  RUN_TEST(test_hop_table_remembers_updates_and_evicts_the_oldest);
  RUN_TEST(test_peek_header_reads_type_and_device_id);
  return UNITY_END();
}
