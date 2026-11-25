// Edge layer unit tests (lib/solaris_edge), one program for the whole layer.
#include <unity.h>

void setUp() {}
void tearDown() {}

void run_node_config_tests();
void run_sensor_manager_tests();
void run_power_policy_tests();
void run_config_update_tests();
void run_duty_cycle_tests();
void run_downlink_tests();
void run_diagnostics_tests();
void run_location_tags_tests();
void run_onboard_tests();

int main(int, char**) {
  UNITY_BEGIN();
  run_node_config_tests();
  run_sensor_manager_tests();
  run_power_policy_tests();
  run_config_update_tests();
  run_duty_cycle_tests();
  run_downlink_tests();
  run_diagnostics_tests();
  run_location_tags_tests();
  run_onboard_tests();
  return UNITY_END();
}
