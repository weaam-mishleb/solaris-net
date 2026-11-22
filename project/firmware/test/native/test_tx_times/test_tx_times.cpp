// TxTimeTable: when each ACKed send finished transmitting (round-trip times, E-1).
#include <unity.h>

#include "solaris/tx_times.h"

using namespace solaris;

void setUp() {}
void tearDown() {}

// Stand-ins for MeshCore packet addresses.
static int pkt_a, pkt_b, pkt_c;

void test_time_is_known_once_the_radio_finished() {
  TxTimeTable t;
  uint32_t at = 0;
  uint8_t attempt = 9;
  t.queued(&pkt_a, 100, 0);
  TEST_ASSERT_FALSE(t.lastSent(100, at, attempt));  // still on its way out
  t.sent(&pkt_a, 5000);
  TEST_ASSERT_TRUE(t.lastSent(100, at, attempt));
  TEST_ASSERT_EQUAL_UINT32(5000, at);
  TEST_ASSERT_EQUAL_UINT8(0, attempt);
}

void test_a_retry_replaces_the_first_try() {
  TxTimeTable t;
  uint32_t at = 0;
  uint8_t attempt = 0;
  t.queued(&pkt_a, 100, 0);
  t.sent(&pkt_a, 5000);
  t.queued(&pkt_b, 100, 1);
  TEST_ASSERT_FALSE(t.lastSent(100, at, attempt));  // the retry is not out yet
  t.sent(&pkt_b, 16000);
  TEST_ASSERT_TRUE(t.lastSent(100, at, attempt));
  TEST_ASSERT_EQUAL_UINT32(16000, at);
  TEST_ASSERT_EQUAL_UINT8(1, attempt);
}

void test_other_packets_are_ignored() {
  TxTimeTable t;
  uint32_t at = 0;
  uint8_t attempt = 0;
  t.queued(&pkt_a, 100, 0);
  t.sent(&pkt_c, 4000);  // a forwarded packet, say
  TEST_ASSERT_FALSE(t.lastSent(100, at, attempt));
  TEST_ASSERT_FALSE(t.lastSent(200, at, attempt));
}

void test_failed_send_has_no_time() {
  TxTimeTable t;
  uint32_t at = 0;
  uint8_t attempt = 0;
  t.queued(&pkt_a, 100, 0);
  t.failed(&pkt_a);
  t.sent(&pkt_a, 4000);  // the address is reused later: not ours any more
  TEST_ASSERT_FALSE(t.lastSent(100, at, attempt));
}

void test_reused_address_belongs_to_the_newest_send() {
  TxTimeTable t;
  uint32_t at = 0;
  uint8_t attempt = 0;
  t.queued(&pkt_a, 100, 0);  // dropped by the radio without a report
  t.queued(&pkt_a, 200, 0);  // same pool slot, new frame
  t.sent(&pkt_a, 7000);
  TEST_ASSERT_TRUE(t.lastSent(200, at, attempt));
  TEST_ASSERT_EQUAL_UINT32(7000, at);
  TEST_ASSERT_FALSE(t.lastSent(100, at, attempt));
}

void test_oldest_send_is_forgotten_when_full() {
  TxTimeTable t;
  static int pkts[TxTimeTable::kCapacity + 1];
  for (uint16_t i = 0; i <= TxTimeTable::kCapacity; i++) {
    t.queued(&pkts[i], (uint16_t)(1000 + i), 0);
    t.sent(&pkts[i], 100u * i);
  }
  uint32_t at = 0;
  uint8_t attempt = 0;
  TEST_ASSERT_FALSE(t.lastSent(1000, at, attempt));
  TEST_ASSERT_TRUE(t.lastSent((uint16_t)(1000 + TxTimeTable::kCapacity), at, attempt));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_time_is_known_once_the_radio_finished);
  RUN_TEST(test_a_retry_replaces_the_first_try);
  RUN_TEST(test_other_packets_are_ignored);
  RUN_TEST(test_failed_send_has_no_time);
  RUN_TEST(test_reused_address_belongs_to_the_newest_send);
  RUN_TEST(test_oldest_send_is_forgotten_when_full);
  return UNITY_END();
}
