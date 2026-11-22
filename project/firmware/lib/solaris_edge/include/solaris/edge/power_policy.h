// Edge Power Manager decisions that need no hardware: low-battery state and how
// long to sleep. The hardware half (AXP2101 rails, battery reading, deep sleep)
// is in src/edge/board_power.*.
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include <stdint.h>

#include "solaris/edge/node_config.h"

namespace solaris {
namespace edge {

struct BatteryReading {
  bool present;      // a cell is connected
  bool charging;
  uint16_t mv;       // 0 = not measured (frame header battery_mv)
  uint8_t percent;   // PMU fuel gauge estimate, 0..100
};

// A node leaves low-battery mode only once the cell is this far above
// low_batt_mv, so a voltage hovering at the threshold does not flip the
// interval on every wake-up. Same 100 mV as the low-battery alert (tasks T056).
const uint16_t kLowBattHysteresisMv = 100;

// Shortest sleep, for a wake-up that took longer than its interval.
const uint32_t kMinSleepMs = 1000;

// Low-battery state for this wake-up (FR-004). Enters below low_batt_mv,
// leaves at low_batt_mv + kLowBattHysteresisMv or above. An unmeasured or
// missing battery keeps the previous state.
bool updateLowBattery(bool was_low, const BatteryReading& battery, const NodeConfig& cfg);

// Sleep time so that wake-ups stay one effective interval apart: the interval
// minus the time this wake-up was awake, never less than kMinSleepMs.
uint64_t sleepTimeUs(const NodeConfig& cfg, bool low_battery, uint32_t awake_ms);

}  // namespace edge
}  // namespace solaris
