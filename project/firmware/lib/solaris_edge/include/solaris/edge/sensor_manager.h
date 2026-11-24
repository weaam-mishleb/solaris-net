// Edge Sensor Manager: Driver -> Acquisition -> Processing -> Validation.
//
//   Driver       one hardware sensor (BME280, later SHT4x...). Arduino code, in
//                src/edge/. Gives Measurements in physical units (degC, %RH, hPa).
//   Acquisition  SensorManager::collect() asks every driver for its measurements.
//   Processing   toScaled(): physical value -> the scaled int32 the protocol sends,
//                using the sensor type registry in solaris/frame.h (one source).
//   Validation   inValidRange(): outside the type's valid range -> sensor_fault
//                status bit, value kept (data-model.md "Sensor", FR-002). A failed
//                read is sent as INT32_MIN (binary-protocol.md SensorRecord).
//
// Adding a sensor type means writing one driver. Nothing else changes.
// No Arduino here: tested on the PC (pio test -e native).
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "solaris/frame.h"

namespace solaris {
namespace edge {

// One measurement from a driver, in the physical unit of its sensor type.
struct Measurement {
  uint8_t sensor_id;    // unique per node (data-model.md)
  uint8_t sensor_type;  // proto sensor type registry code
  bool ok;              // false = the read failed; value is ignored
  double value;
};

class SensorDriver {
 public:
  virtual ~SensorDriver() {}
  virtual const char* name() const = 0;
  // Once per boot. false = sensor not found; read() then reports failed
  // measurements, so the gateway still sees which sensor is broken.
  virtual bool begin() = 0;
  // Takes one measurement of every quantity this sensor has. Writes at most
  // `cap` entries and returns how many it wrote.
  virtual size_t read(Measurement* out, size_t cap) = 0;
};

// Result of one collect(): ready to send as a SENSOR_DATA body.
struct SensorReport {
  proto::SensorData data;
  uint8_t status;        // proto::kStatusSensorFault if any reading failed or is out of range
  uint8_t failed;        // reads that failed, or could not be processed
  uint8_t out_of_range;  // valid reads outside the type's range
  uint8_t dropped;       // measurements that did not fit in one frame
  uint8_t fault_mask;    // bit i: data.records[i] failed or is out of range (first 8 records)
};

// Processing: physical value -> scaled integer for its type, rounded to the
// nearest step. false for an unknown type, NaN/infinity, or a value that does
// not fit in int32 (INT32_MIN itself is reserved for "read failure").
bool toScaled(uint8_t sensor_type, double value, int32_t& out);

// Validation: inside the type's default valid range (binary-protocol.md).
// false for an unknown type.
bool inValidRange(uint8_t sensor_type, double value);

class SensorManager {
 public:
  static const size_t kMaxDrivers = 4;

  SensorManager();
  // false if there is no room for another driver.
  bool add(SensorDriver* driver);
  // Calls begin() on every driver. Returns how many were found.
  size_t begin();
  SensorReport collect();
  size_t driverCount() const { return count_; }

 private:
  SensorDriver* drivers_[kMaxDrivers];
  size_t count_;
};

}  // namespace edge
}  // namespace solaris
