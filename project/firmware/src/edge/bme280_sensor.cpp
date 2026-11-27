#include "bme280_sensor.h"

#include <Wire.h>
#include <math.h>

#include "solaris/edge/onboard.h"

using solaris::edge::Measurement;

using namespace solaris::proto;

// Board flag from platformio.ini (MeshCore's T-Beam Supreme variant): 0x77. MeshCore's
// TBeamBoard.h says 0x76 for the same board, so the other address is tried too.
static const uint8_t kAddress = TELEM_BME280_ADDRESS;
static const uint8_t kOtherAddress = kAddress == 0x77 ? 0x76 : 0x77;

bool Bme280Sensor::begin() {
  Wire.begin(PIN_BOARD_SDA, PIN_BOARD_SCL);
  found_ = bme_.begin(kAddress, &Wire) || bme_.begin(kOtherAddress, &Wire);
  if (found_) {
    bme_.setSampling(Adafruit_BME280::MODE_FORCED, Adafruit_BME280::SAMPLING_X1,
                     Adafruit_BME280::SAMPLING_X1, Adafruit_BME280::SAMPLING_X1,
                     Adafruit_BME280::FILTER_OFF);
  }
  return found_;
}

static void put(Measurement& m, uint8_t id, uint8_t type, float value, bool ok) {
  m.sensor_id = id;
  m.sensor_type = type;
  m.ok = ok && !isnan(value);
  m.value = value;
}

size_t Bme280Sensor::read(Measurement* out, size_t cap) {
  if (cap < (altitude_ ? 4u : 3u)) return 0;
  bool ok = found_ && bme_.takeForcedMeasurement();
  float t = ok ? bme_.readTemperature() : NAN;        // degC
  float h = ok ? bme_.readHumidity() : NAN;           // %RH
  float p = ok ? bme_.readPressure() / 100.0f : NAN;  // Pa -> hPa
  put(out[0], kIdTemperature, SENSOR_TEMPERATURE, t, ok);
  put(out[1], kIdHumidity, SENSOR_HUMIDITY, h, ok);
  put(out[2], kIdPressure, SENSOR_PRESSURE, p, ok);
  if (!altitude_) return 3;
  put(out[3], kIdAltitude, SENSOR_ALTITUDE, ok ? solaris::edge::baroAltitudeM(p, sea_level_hpa_) : NAN, ok);
  return 4;
}
