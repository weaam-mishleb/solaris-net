#include "board_power.h"

#include <Arduino.h>
#include <Wire.h>
#include <XPowersLib.h>

namespace edge_board {

// T-Beam Supreme PMU bus (MeshCore TBeamBoard.h: PIN_BOARD_SDA1 / PIN_BOARD_SCL1).
static const int kPmuSda = 42;
static const int kPmuScl = 41;
static const uint16_t kSensorRailMv = 3300;

static XPowersAXP2101 pmu;

bool enableSensorRail() {
  if (!pmu.begin(Wire1, AXP2101_SLAVE_ADDRESS, kPmuSda, kPmuScl)) return false;
  pmu.setALDO1Voltage(kSensorRailMv);
  pmu.enableALDO1();
  delay(5);  // let the rail settle before the sensor is probed
  return true;
}

}  // namespace edge_board
