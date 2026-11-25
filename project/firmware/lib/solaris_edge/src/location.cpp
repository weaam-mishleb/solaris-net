#include "solaris/edge/location.h"

namespace solaris {
namespace edge {

bool recordFix(LocationMemory& mem, const GpsFix& fix, uint64_t now_mono_ms) {
  if (!fix.valid || fix.satellites == 0) return false;
  if (fix.lat_e7 < -proto::kMaxLatE7 || fix.lat_e7 > proto::kMaxLatE7) return false;
  if (fix.lon_e7 < -proto::kMaxLonE7 || fix.lon_e7 > proto::kMaxLonE7) return false;
  // 0,0 is in the sea off Africa: a receiver that says so has no real fix.
  if (fix.lat_e7 == 0 && fix.lon_e7 == 0) return false;

  int32_t alt_m = fix.alt_mm / 1000;
  if (alt_m > 32767) alt_m = 32767;
  if (alt_m < -32768) alt_m = -32768;

  mem.have_fix = true;
  mem.lat_e7 = fix.lat_e7;
  mem.lon_e7 = fix.lon_e7;
  mem.alt_m = (int16_t)alt_m;
  mem.satellites = fix.satellites;
  mem.fix_mono_ms = now_mono_ms;
  return true;
}

uint16_t fixAgeS(const LocationMemory& mem, uint64_t now_mono_ms) {
  if (!mem.have_fix) return proto::kFixAgeStale;
  if (now_mono_ms <= mem.fix_mono_ms) return 0;
  uint64_t age = (now_mono_ms - mem.fix_mono_ms) / 1000;
  return age >= proto::kFixAgeStale ? proto::kFixAgeStale : (uint16_t)age;
}

bool locationFrom(const LocationMemory& mem, uint64_t now_mono_ms, proto::Location& out) {
  if (!mem.have_fix) return false;
  out.lat_e7 = mem.lat_e7;
  out.lon_e7 = mem.lon_e7;
  out.alt_m = mem.alt_m;
  out.satellites = mem.satellites;
  out.fix_age_s = fixAgeS(mem, now_mono_ms);
  return true;
}

LocationSend sendLocation(MeshCommBase& comm, const LocationMemory& mem, uint64_t now_mono_ms) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_LOCATION);
  if (!locationFrom(mem, now_mono_ms, f.body.location)) return LOCATION_NO_FIX;
  return comm.send(f) >= 0 ? LOCATION_SENT : LOCATION_REFUSED;
}

bool gpsWanted(const LocationMemory& mem, uint64_t now_mono_ms, uint32_t refresh_s) {
  if (refresh_s == 0 || !mem.have_fix) return true;
  return now_mono_ms - mem.fix_mono_ms >= (uint64_t)refresh_s * 1000;
}

// Days from 1970-01-01 to a civil date (Howard Hinnant's days_from_civil).
static int32_t daysFromCivil(int32_t y, uint32_t m, uint32_t d) {
  y -= m <= 2;
  int32_t era = (y >= 0 ? y : y - 399) / 400;
  uint32_t yoe = (uint32_t)(y - era * 400);
  uint32_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  uint32_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + (int32_t)doe - 719468;
}

uint32_t unixFromUtc(uint16_t year, uint8_t month, uint8_t day, uint8_t hour, uint8_t minute,
                     uint8_t second) {
  // A GPS without a fix reports its firmware's default date (often 1980 or
  // 2080); anything outside these years is not a real time.
  if (year < 2024 || year > 2099) return 0;
  if (month < 1 || month > 12 || day < 1 || day > 31) return 0;
  if (hour > 23 || minute > 59 || second > 60) return 0;
  int32_t days = daysFromCivil(year, month, day);
  return (uint32_t)days * 86400u + hour * 3600u + minute * 60u + second;
}

}  // namespace edge
}  // namespace solaris
