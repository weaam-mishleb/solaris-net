#include "solaris/edge/sensor_manager.h"

#include <math.h>
#include <string.h>

namespace solaris {
namespace edge {

bool toScaled(uint8_t sensor_type, double value, int32_t& out) {
  const proto::SensorTypeInfo* info = proto::sensorTypeInfo(sensor_type);
  if (info == 0 || !isfinite(value)) return false;
  // value = raw * 10^scale_exp, so raw = value / 10^scale_exp.
  double raw = round(value / pow(10.0, info->scale_exp));
  if (raw <= (double)INT32_MIN || raw > (double)INT32_MAX) return false;
  out = (int32_t)raw;
  return true;
}

bool inValidRange(uint8_t sensor_type, double value) {
  const proto::SensorTypeInfo* info = proto::sensorTypeInfo(sensor_type);
  if (info == 0) return false;
  return value >= info->valid_min && value <= info->valid_max;
}

SensorManager::SensorManager() : count_(0) {
  memset(drivers_, 0, sizeof(drivers_));
}

bool SensorManager::add(SensorDriver* driver) {
  if (driver == 0 || count_ >= kMaxDrivers) return false;
  drivers_[count_++] = driver;
  return true;
}

size_t SensorManager::begin() {
  size_t found = 0;
  for (size_t i = 0; i < count_; i++) {
    if (drivers_[i]->begin()) found++;
  }
  return found;
}

SensorReport SensorManager::collect() {
  SensorReport r;
  memset(&r, 0, sizeof(r));

  for (size_t d = 0; d < count_; d++) {
    // Acquisition
    Measurement m[proto::kMaxSensorRecords];
    size_t n = drivers_[d]->read(m, proto::kMaxSensorRecords);

    for (size_t i = 0; i < n; i++) {
      if (r.data.count >= proto::kMaxSensorRecords) {
        r.dropped++;
        continue;
      }
      uint8_t bit = r.data.count < 8 ? (uint8_t)(1u << r.data.count) : 0;
      proto::SensorRecord& rec = r.data.records[r.data.count++];
      rec.sensor_id = m[i].sensor_id;
      rec.sensor_type = m[i].sensor_type;

      // Processing
      int32_t scaled;
      if (!m[i].ok || !toScaled(m[i].sensor_type, m[i].value, scaled)) {
        rec.value = proto::kSensorReadFailure;
        r.failed++;
        r.status |= proto::kStatusSensorFault;
        r.fault_mask |= bit;
        continue;
      }
      rec.value = scaled;

      // Validation
      if (!inValidRange(m[i].sensor_type, m[i].value)) {
        r.out_of_range++;
        r.status |= proto::kStatusSensorFault;
        r.fault_mask |= bit;
      }
    }
  }
  return r;
}

}  // namespace edge
}  // namespace solaris
