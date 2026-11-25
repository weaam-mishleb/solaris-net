#include "solaris/edge/onboard.h"

#include <math.h>

namespace solaris {
namespace edge {

static const double kPi = 3.14159265358979323846;

double baroAltitudeM(double pressure_hpa, double sea_level_hpa) {
  if (!(pressure_hpa > 0) || !(sea_level_hpa > 0)) return NAN;
  return 44330.0 * (1.0 - pow(pressure_hpa / sea_level_hpa, 1.0 / 5.255));
}

double headingDeg(double mx, double my) {
  double h = atan2(my, mx) * 180.0 / kPi;
  if (h < 0) h += 360.0;
  if (h >= 360.0) h -= 360.0;
  return h;
}

double tiltDeg(double ax, double ay, double az) {
  double g = sqrt(ax * ax + ay * ay + az * az);
  if (!(g > 0)) return NAN;
  double c = az / g;
  if (c > 1) c = 1;
  if (c < -1) c = -1;
  return acos(c) * 180.0 / kPi;
}

double imuTemperatureC(uint8_t low, uint8_t high) { return (int8_t)high + low / 256.0; }

}  // namespace edge
}  // namespace solaris
