// Power Manager, hardware half: the T-Beam Supreme's AXP2101 PMU and the
// ESP32-S3 deep sleep. The decisions (low battery, sleep time) are in
// lib/solaris_edge power_policy.h, so they are tested on the PC.
//
// AXP2101 rails on the T-Beam Supreme (MeshCore TBeamBoard::power_init()):
//   ALDO1 BME280 + OLED   ALDO2 magnetometer   ALDO3 LoRa radio   ALDO4 GPS
//   BLDO1 SD card         BLDO2, DCDC4, DCDC5 header pins
//   DCDC1 ESP32-S3, DCDC3 M.2: never switched here.
#pragma once

#include <stdint.h>

#include "solaris/edge/power_policy.h"

namespace edge_board {

// Starts the PMU on its own I2C bus (Wire1, GPIO 42/41) and its battery
// measurements, and turns off every rail an Edge node does not use
// (magnetometer, SD card, header pins). The GPS rail is left as it is:
// setGpsPower() decides, and it stays so through deep sleep. false = PMU not found.
bool beginPower();

// ALDO1, 3.3 V: the BME280 (and the OLED, which the Edge firmware leaves off).
void setSensorRail(bool on);

// ALDO3, 3.3 V: the SX1262. Off until the duty cycle sends through the mesh.
void setRadioRail(bool on);

// ALDO4, 3.3 V, and the GPS enable pin (GPIO 7), both kept through deep sleep:
// while on, the receiver keeps tracking while the ESP32 sleeps, so a wake-up
// finds a fresh fix instead of a cold start (lib/solaris_edge location.h).
void setGpsPower(bool on);

solaris::edge::BatteryReading readBattery();

// ALDO2 (magnetometer, IMU) and BLDO1 (SD slot), 3.3 V, on while sensors are
// read. ALDO2 also on in the plain build: an unpowered magnetometer can hold the
// I2C bus it shares with the BME280. BLDO1 because the SD slot shares the IMU's
// SPI bus: a card left unpowered there is back-fed through its pins.
void setMotionRail(bool on);

// The PMU's own measurements, for the field demo's board sensor.
struct BoardSensors {
  bool pmu_ok;
  uint16_t battery_mv;  // 0 = no battery
  uint16_t vbus_mv;     // 0 = no USB
  float pmu_temp_c;
};
BoardSensors readBoardSensors();

// Field demo: every sensor rail MeshCore and LilyGO keep on (ALDO1, ALDO2, BLDO1,
// BLDO2), on for the whole wake-up instead of only around a read. The QMI8658's
// supply is one of them (SCRUM-41).
void setSensorRails(bool on);

// USB is plugged in (VBUS present).
bool usbPowered();

// IDENTIFY: the PMU's charge LED (the board's only LED) blinks at 4 Hz. Off
// gives the LED back to the charger.
void setIdentifyLed(bool on);

// Sensor and radio rails and the identify LED off, then deep sleep with a timer
// wake-up. Never returns: the next wake-up starts again at setup().
void deepSleep(uint64_t sleep_us);

}  // namespace edge_board
