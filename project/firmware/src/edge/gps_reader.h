// GPS on the T-Beam Supreme (L76K or u-blox, NMEA at 9600 on Serial1), read with
// MicroNMEA. The decisions (which fix to keep, LOCATION) are in
// lib/solaris_edge location.h; this file only talks to the hardware.
#pragma once

#include <stdint.h>

#include "solaris/edge/location.h"

namespace edge_gps {

// Opens Serial1 on the GPS pins. Power is board_power's setGpsPower().
void begin();

// Asks the receiver to use GPS, BeiDou and GLONASS together (L76K "$PCAS04,7";
// a u-blox ignores it). More satellites in view, faster first fix (SCRUM-42).
void configure();

// Feeds whatever NMEA has arrived to the parser. Call often while waiting.
void poll();

struct Reading {
  uint32_t sentences;            // NMEA sentences parsed since begin() (0 = no GPS answering)
  bool fix_now;                  // a sentence with a valid fix arrived since the last take()
  solaris::edge::GpsFix fix;     // the latest one
  uint32_t unix_time;            // UTC from the latest valid fix, 0 if none
};

// The latest fix since the last call, and clears "fix_now".
Reading take();

// NMEA sentences parsed since begin(), without touching "fix_now" (for status).
uint32_t sentenceCount();

}  // namespace edge_gps
