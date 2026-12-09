// On-board sensors of the T-Beam Supreme for the Edge field demo (EDGE_ALL_SENSORS):
//   BoardSensor     AXP2101 battery and USB voltage, PMU and ESP32-S3 temperature
//   Qmi8658Sensor   accelerometer and gyroscope (SPI), tilt, chip temperature
//   Qmc6310Sensor   magnetometer (I2C 0x1C), compass heading
// Each is a Sensor Manager driver, like the BME280: the values go out in
// SENSOR_DATA with the project sensor types 0x80-0x85 (binary-protocol.md).
// The math (tilt, heading, conversions) is in lib/solaris_edge onboard.h.
#pragma once

#include "solaris/edge/sensor_manager.h"

class BoardSensor : public solaris::edge::SensorDriver {
 public:
  static const uint8_t kIdBattery = 10;  // V, 0 = no battery
  static const uint8_t kIdUsb = 11;      // V, 0 = no USB
  static const uint8_t kIdPmuTemp = 12;  // degC
  static const uint8_t kIdMcuTemp = 13;  // degC

  const char* name() const override { return "board"; }
  bool begin() override;
  size_t read(solaris::edge::Measurement* out, size_t cap) override;
};

class Qmi8658Sensor : public solaris::edge::SensorDriver {
 public:
  static const uint8_t kIdAccelX = 20;  // g
  static const uint8_t kIdAccelY = 21;
  static const uint8_t kIdAccelZ = 22;
  static const uint8_t kIdGyroX = 23;   // deg/s
  static const uint8_t kIdGyroY = 24;
  static const uint8_t kIdGyroZ = 25;
  static const uint8_t kIdTilt = 26;    // deg from level
  static const uint8_t kIdTemp = 27;    // degC

  const char* name() const override { return "qmi8658"; }
  bool begin() override;
  size_t read(solaris::edge::Measurement* out, size_t cap) override;

  // Diagnostics (SCRUM-41): the bus it answered on ("spi0", "spi3", "i2c_6b",
  // "i2c_6a" or "none"), and WHO_AM_I as read by each attempt in that order
  // (0x05 = the chip, 0x00/0xFF = nothing driving the line, 0xEE = no I2C ACK).
  const char* bus() const;
  const uint8_t* probe() const { return probe_; }

 private:
  bool found_ = false;
  uint8_t probe_[4] = {0xEE, 0xEE, 0xEE, 0xEE};
};

class Qmc6310Sensor : public solaris::edge::SensorDriver {
 public:
  static const uint8_t kIdMagX = 30;     // uT
  static const uint8_t kIdMagY = 31;
  static const uint8_t kIdMagZ = 32;
  static const uint8_t kIdHeading = 33;  // deg

  const char* name() const override { return "qmc6310"; }
  bool begin() override;
  size_t read(solaris::edge::Measurement* out, size_t cap) override;

 private:
  bool found_ = false;
};
