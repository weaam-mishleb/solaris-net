#include "gps_reader.h"

#include <Arduino.h>
#include <MicroNMEA.h>

namespace edge_gps {

// The Supreme's GPS UART, as MeshCore's variant wires it (Serial1.setPins(PIN_GPS_TX,
// PIN_GPS_RX) there): the ESP32 receives on GPIO 9 and sends on GPIO 8.
static const int kGpsRxPin = 9;
static const int kGpsTxPin = 8;
static const uint32_t kGpsBaud = 9600;

static char nmea_buffer[100];
static MicroNMEA nmea(nmea_buffer, sizeof(nmea_buffer));
static bool started = false;
static Reading latest;

void begin() {
  if (started) return;
  Serial1.setRxBufferSize(1024);  // a second of NMEA fits while the node is busy
  Serial1.begin(kGpsBaud, SERIAL_8N1, kGpsRxPin, kGpsTxPin);
  memset(&latest, 0, sizeof(latest));
  started = true;
}

void configure() {
  if (!started) return;
  Serial1.print("$PCAS04,7*1E\r\n");
}

void poll() {
  if (!started) return;
  while (Serial1.available()) {
    if (!nmea.process((char)Serial1.read())) continue;
    latest.sentences++;
    if (!nmea.isValid()) continue;
    long alt_mm = 0;
    if (!nmea.getAltitude(alt_mm)) alt_mm = 0;
    latest.fix.valid = true;
    latest.fix.lat_e7 = (int32_t)(nmea.getLatitude() * 10);  // millionths -> 10^-7 degrees
    latest.fix.lon_e7 = (int32_t)(nmea.getLongitude() * 10);
    latest.fix.alt_mm = (int32_t)alt_mm;
    latest.fix.satellites = nmea.getNumSatellites();
    latest.unix_time = solaris::edge::unixFromUtc(nmea.getYear(), nmea.getMonth(), nmea.getDay(),
                                                  nmea.getHour(), nmea.getMinute(), nmea.getSecond());
    latest.fix_now = true;
  }
}

Reading take() {
  poll();
  Reading r = latest;
  latest.fix_now = false;
  return r;
}

uint32_t sentenceCount() { return latest.sentences; }

}  // namespace edge_gps
