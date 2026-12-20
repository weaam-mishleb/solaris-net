// One-line JSON rendering of a decoded frame, used by the mesh test firmware
// to hand frames to a PC over USB serial. Keys match tools/solaris_proto
// frame.py decode(), so both sides of a gateway see the same document.
//
// This is a debug/bridge format, not the MQTT contract: the Gateway maps it to
// contracts/mqtt-v0.1.md.
#pragma once

#include <stddef.h>

#include "solaris/frame.h"

namespace solaris {
namespace proto {

// Enough for the largest frame (a SENSOR_BATCH of 46 records, ~90 characters
// each), with a margin.
const size_t kJsonMaxSize = 5120;

// Returns the length written, or -1 if buf is too small.
int frameToJson(const Frame& frame, char* buf, size_t cap);

}  // namespace proto
}  // namespace solaris
