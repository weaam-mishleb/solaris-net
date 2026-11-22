#include <unity.h>

void setUp() {}
void tearDown() {}

void run_frame_tests();
void run_replay_tests();

int main(int, char**) {
  UNITY_BEGIN();
  run_frame_tests();
  run_replay_tests();
  return UNITY_END();
}
