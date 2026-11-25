// BME280 driver for the Sensor Manager: temperature, humidity and pressure from
// the T-Beam Supreme's on-board sensor (I2C 0x77 on Wire, GPIO 17/18).
// Forced mode: one measurement per read(), then the sensor sleeps (~0.1 uA).
#pragma once

#include <Adafruit_BME280.h>

#include "solaris/edge/sensor_manager.h"

class Bme280Sensor : public solaris::edge::SensorDriver {
 public:
  // Sensor IDs on this node (unique per node, data-model.md "Sensor").
  static const uint8_t kIdTemperature = 1;
  static const uint8_t kIdHumidity = 2;
  static const uint8_t kIdPressure = 3;
  static const uint8_t kIdAltitude = 4;  // field demo only

  // Field demo: also send the barometric altitude, from this sea-level pressure.
  void setAltitude(bool on, float sea_level_hpa) {
    altitude_ = on;
    sea_level_hpa_ = sea_level_hpa;
  }

  const char* name() const override { return "bme280"; }
  bool begin() override;
  size_t read(solaris::edge::Measurement* out, size_t cap) override;

 private:
  Adafruit_BME280 bme_;
  bool found_ = false;
  bool altitude_ = false;
  float sea_level_hpa_ = 1013.25f;
};
