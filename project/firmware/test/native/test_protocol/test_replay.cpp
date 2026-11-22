// T013: replay window, strictly-greater acceptance, epoch rollover, counting.
#include <unity.h>

#include "solaris/replay_window.h"

using solaris::proto::ReplayWindow;

static void test_first_then_increasing_is_accepted() {
  ReplayWindow w;
  TEST_ASSERT_EQUAL_INT(ReplayWindow::FIRST, w.check(0xA, 1, 10));
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(0xA, 1, 11));
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(0xA, 1, 12));
}

static void test_equal_is_duplicate_and_older_is_late() {
  ReplayWindow w;
  w.check(0xA, 1, 10);
  TEST_ASSERT_EQUAL_INT(ReplayWindow::DUPLICATE, w.check(0xA, 1, 10));
  TEST_ASSERT_EQUAL_INT(ReplayWindow::LATE, w.check(0xA, 1, 9));
  TEST_ASSERT_EQUAL_INT(ReplayWindow::LATE, w.check(0xA, 0, 500));  // older epoch = replay
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(0xA, 1, 11));   // window not damaged
}

static void test_gap_is_reported_as_missing() {
  ReplayWindow w;
  uint32_t missing = 99;
  w.check(0xA, 1, 10, &missing);
  TEST_ASSERT_EQUAL_UINT32(0, missing);
  w.check(0xA, 1, 14, &missing);
  TEST_ASSERT_EQUAL_UINT32(3, missing);  // 11, 12, 13 never arrived
  w.check(0xA, 2, 0, &missing);
  TEST_ASSERT_EQUAL_UINT32(0, missing);  // new epoch: reboot, not loss
}

static void test_new_epoch_resets_seq() {
  ReplayWindow w;
  w.check(0xA, 1, 60000);
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(0xA, 2, 0));
  TEST_ASSERT_EQUAL_INT(ReplayWindow::LATE, w.check(0xA, 1, 60001));
}

static void test_epoch_rollover() {
  ReplayWindow w;
  w.check(0xA, 0xFFFF, 5);
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(0xA, 0x0000, 0));
  TEST_ASSERT_TRUE(ReplayWindow::isNewer(0, 0, 0xFFFF, 0xFFFF));
  TEST_ASSERT_FALSE(ReplayWindow::isNewer(0xFFFF, 0xFFFF, 0, 0));
}

static void test_senders_are_independent() {
  ReplayWindow w;
  w.check(0xA, 1, 100);
  TEST_ASSERT_EQUAL_INT(ReplayWindow::FIRST, w.check(0xB, 1, 5));
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(0xA, 1, 101));
}

static void test_full_table_evicts_least_recently_heard() {
  ReplayWindow w;
  for (uint32_t s = 0; s < ReplayWindow::kCapacity; s++) w.check(1000 + s, 1, 1);
  w.check(1000, 1, 2);  // sender 1000 heard again; 1001 is now the oldest
  TEST_ASSERT_EQUAL_INT(ReplayWindow::FIRST, w.check(9999, 1, 1));
  TEST_ASSERT_EQUAL_UINT32(ReplayWindow::kCapacity, w.size());
  TEST_ASSERT_EQUAL_INT(ReplayWindow::NEXT, w.check(1000, 1, 3));   // kept
  TEST_ASSERT_EQUAL_INT(ReplayWindow::FIRST, w.check(1001, 1, 2));  // was evicted
}

void run_replay_tests() {
  RUN_TEST(test_first_then_increasing_is_accepted);
  RUN_TEST(test_equal_is_duplicate_and_older_is_late);
  RUN_TEST(test_gap_is_reported_as_missing);
  RUN_TEST(test_new_epoch_resets_seq);
  RUN_TEST(test_epoch_rollover);
  RUN_TEST(test_senders_are_independent);
  RUN_TEST(test_full_table_evicts_least_recently_heard);
}
