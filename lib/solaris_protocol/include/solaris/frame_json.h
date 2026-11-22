// One-line JSON rendering of a decoded frame, used by the sink firmware to
// hand frames to a PC-side gateway over USB serial. Field names match
// tools/solaris_protocol.py decode().
#pragma once

#include <stddef.h>

#include "solaris/protocol.h"

namespace solaris {
namespace proto {

// Always enough for the largest frame (24 sensor readings), with a margin.
const size_t kJsonMaxSize = 2048;

// Writes {"type":...,"src":...,...,"body":{...}} without a trailing newline.
// Returns the length written, or -1 if buf is too small. Non-finite sensor
// values are written as null so the line stays valid JSON.
int frameToJson(const Frame& frame, char* buf, size_t cap);

}  // namespace proto
}  // namespace solaris
