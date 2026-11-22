// T-Beam Supreme power rails the Edge firmware needs, through the AXP2101 PMU.
//
// First piece of the Power Manager: only what the sensor needs today. Battery
// voltage, switching rails off and deep sleep come in the Power Manager PR.
#pragma once

namespace edge_board {

// Starts the PMU on its own I2C bus (Wire1, GPIO 42/41) and turns on ALDO1 at
// 3.3 V, which powers the BME280 (and the OLED). Same rail and voltage as
// MeshCore's TBeamBoard::power_init(). false = PMU not found.
bool enableSensorRail();

}  // namespace edge_board
