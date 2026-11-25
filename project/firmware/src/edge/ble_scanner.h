// BLE scan for tags (spec 004 FR-003) with the ESP32-S3's own radio. Each
// advertisement goes through lib/solaris_edge tags.h, which picks the beacons
// and their tag_id; this file only drives the Bluetooth stack.
#pragma once

#include <stdint.h>

#include "solaris/edge/tags.h"

namespace edge_ble {

// Starts a passive scan of `ms` (rounded up to whole seconds, as the stack
// counts) into `table`, which is cleared first. Returns false if Bluetooth did
// not start. The scan runs in the background: poll scanDone().
bool startScan(uint32_t ms, const solaris::edge::TagFilter& filter, solaris::edge::TagTable& table);

bool scanDone();

// Advertisements seen in the last scan, beacons or not (to tell "no tags around"
// from "nothing heard at all").
uint32_t advertisementsSeen();

}  // namespace edge_ble
