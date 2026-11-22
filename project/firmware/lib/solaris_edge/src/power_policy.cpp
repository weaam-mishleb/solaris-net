#include "solaris/edge/power_policy.h"

namespace solaris {
namespace edge {

bool updateLowBattery(bool was_low, const BatteryReading& battery, const NodeConfig& cfg) {
  if (!battery.present || battery.mv == 0) return was_low;
  if (battery.mv < cfg.low_batt_mv) return true;
  if (battery.mv >= (uint32_t)cfg.low_batt_mv + kLowBattHysteresisMv) return false;
  return was_low;  // inside the hysteresis band: no change
}

uint64_t sleepTimeUs(const NodeConfig& cfg, bool low_battery, uint32_t awake_ms) {
  uint64_t interval_ms = (uint64_t)effectiveIntervalS(cfg, low_battery) * 1000;
  uint64_t sleep_ms = interval_ms > (uint64_t)awake_ms + kMinSleepMs ? interval_ms - awake_ms : kMinSleepMs;
  return sleep_ms * 1000;
}

}  // namespace edge
}  // namespace solaris
