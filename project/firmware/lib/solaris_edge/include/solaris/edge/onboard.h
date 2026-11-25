// Values derived from the T-Beam Supreme's on-board sensors (Edge field demo):
// barometric altitude from the BME280, heading from the QMC6310 magnetometer,
// tilt from the QMI8658 accelerometer, and the raw-count conversions of those
// two chips. The drivers (src/edge/) only read registers; the math is here so
// it is tested on the PC.
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include <stdint.h>

namespace solaris {
namespace edge {

// Standard-atmosphere altitude in metres for a pressure, given the pressure at
// sea level (1013.25 hPa unless set for the day). NaN for a non-positive input.
double baroAltitudeM(double pressure_hpa, double sea_level_hpa = 1013.25);

// Compass heading in degrees, 0..360, from the horizontal magnetic field
// (board lying flat, X forward). Not tilt-compensated or calibrated: good to
// show it turn, not to navigate.
double headingDeg(double mx, double my);

// Angle between the board's Z axis and vertical, 0..180 degrees (0 = lying
// flat, face up). NaN if the vector is zero (free fall or no reading).
double tiltDeg(double ax, double ay, double az);

// QMI8658: raw counts -> g and deg/s for the ranges the driver sets.
const double kImuAccelLsbPerG = 4096.0;   // +-8 g
const double kImuGyroLsbPerDps = 64.0;    // +-512 deg/s
// QMI8658 temperature: high byte is degC, low byte 1/256 degC.
double imuTemperatureC(uint8_t low, uint8_t high);

// QMC6310: raw counts -> microtesla for the 8 gauss range (3750 LSB/G, 1 G = 100 uT).
const double kMagLsbPerUt = 37.5;

}  // namespace edge
}  // namespace solaris
