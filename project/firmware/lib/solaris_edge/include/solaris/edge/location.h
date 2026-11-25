// Edge location (spec 004 FR-002): the node's GPS position, sent as LOCATION.
//
// The GPS gives a fix now and then; the node keeps the last good one in RTC
// memory (LocationMemory) and sends LOCATION on every wake-up once it has one,
// with fix_age_s = how old that fix is. So a node whose GPS lost the sky keeps
// reporting where it was, and the age shows it (65535 = that old or older).
// Before the first fix there is no LOCATION: satellites = 0 is not a fix and
// the codec rejects it.
//
// Time base: "mono" milliseconds, a clock the node keeps across deep sleep (it
// adds each sleep to it). millis() restarts on every wake-up, and the unix clock
// can jump when the Gateway or the GPS sets it.
//
// GPS power (energy-budget.md): with refresh_s = 0 the GPS stays on all the
// time, so a node that is moved shows its new place at the next report (spec
// 004 US1). Otherwise it is on until it has a fix, then off until the fix is
// refresh_s old: right for a node that stays where it was installed.
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include <stdint.h>

#include "solaris/frame.h"
#include "solaris/mesh_comm.h"

namespace solaris {
namespace edge {

// One reading from the GPS. valid = it has a position fix now.
struct GpsFix {
  bool valid;
  int32_t lat_e7;      // degrees x 10^7
  int32_t lon_e7;
  int32_t alt_mm;      // above sea level
  uint8_t satellites;  // used in the fix
};

// The last good fix, kept in RTC memory across deep sleep.
struct LocationMemory {
  bool have_fix;
  int32_t lat_e7;
  int32_t lon_e7;
  int16_t alt_m;
  uint8_t satellites;
  uint64_t fix_mono_ms;  // when it was taken
};

// Keeps `fix` if it is a real fix: valid, at least one satellite, inside the
// world. Returns true if it was kept.
bool recordFix(LocationMemory& mem, const GpsFix& fix, uint64_t now_mono_ms);

// Seconds since the last fix, kFixAgeStale if none or that old.
uint16_t fixAgeS(const LocationMemory& mem, uint64_t now_mono_ms);

// LOCATION body from the last fix. False before the first fix.
bool locationFrom(const LocationMemory& mem, uint64_t now_mono_ms, proto::Location& out);

enum LocationSend { LOCATION_NO_FIX = 0, LOCATION_SENT, LOCATION_REFUSED };

// Sends LOCATION if there is a fix.
LocationSend sendLocation(MeshCommBase& comm, const LocationMemory& mem, uint64_t now_mono_ms);

// Whether the GPS should be powered now (see the header comment).
bool gpsWanted(const LocationMemory& mem, uint64_t now_mono_ms, uint32_t refresh_s);

// GPS date and time (UTC) to unix seconds; 0 if it is not a real date.
uint32_t unixFromUtc(uint16_t year, uint8_t month, uint8_t day, uint8_t hour, uint8_t minute,
                     uint8_t second);

}  // namespace edge
}  // namespace solaris
