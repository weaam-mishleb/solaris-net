// Edge BLE tags (spec 004 FR-003, FR-006, Q2): which beacons this node heard,
// sent as TAG_REPORT.
//
// tag_id (Q2). Tags are beacons with a fixed id (spec 004 D5). The MAC address
// is not used: phones and many beacons change it every few minutes.
//   iBeacon        tag_id = major << 16 | minor   (both set when the beacon is set up)
//   Eddystone-UID  tag_id = last 4 bytes of the 6-byte instance id
// Anything else is ignored. A filter on the iBeacon UUID and the Eddystone
// namespace keeps other people's beacons out; empty accepts every one.
//
// Per wake-up the node scans for a few seconds. TagTable keeps, per tag, the
// strongest RSSI and when it was last heard. Up to kMaxTrackedTags; when full, a
// stronger tag replaces the weakest one (the weaker one is the farther away).
// The tags go out strongest first, max_per_frame per TAG_REPORT (22 fill one;
// 12 at 917-920 MHz), in as many frames as needed in the same cycle (FR-006).
// Every frame carries the node's position, so each stands on its own (FR-004).
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "solaris/edge/location.h"
#include "solaris/frame.h"
#include "solaris/mesh_comm.h"

namespace solaris {
namespace edge {

struct TagFilter {
  bool match_uuid;
  uint8_t ibeacon_uuid[16];
  bool match_namespace;
  uint8_t eddystone_namespace[10];
};

// Accepts every iBeacon and Eddystone-UID.
TagFilter anyTag();

// Sets the iBeacon UUID filter from 32 hex digits ("-" allowed, as UUIDs are
// written), or clears it for "". False if the text is not a UUID.
bool setUuidFilter(TagFilter& filter, const char* uuid);
// Sets the Eddystone namespace filter from 20 hex digits, or clears it for "".
bool setNamespaceFilter(TagFilter& filter, const char* ns);

enum TagKind { TAG_NONE = 0, TAG_IBEACON, TAG_EDDYSTONE_UID };

// Reads the tag_id from one BLE advertisement (the raw AD structures, as
// received). TAG_NONE if it is not an accepted tag.
TagKind tagFromAdvertisement(const uint8_t* adv, size_t len, const TagFilter& filter, uint32_t& tag_id);

const uint8_t kMaxTrackedTags = 64;
const uint8_t kMaxTagFrames = 6;  // 64 tags at 12 per frame

struct TagSighting {
  uint32_t tag_id;
  int16_t rssi;      // dBm, strongest in this scan
  uint32_t last_ms;  // millis() when last heard
};

class TagTable {
 public:
  TagTable() { clear(); }
  void clear();
  void heard(uint32_t tag_id, int rssi, uint32_t now_ms);
  uint8_t count() const { return count_; }
  uint32_t dropped() const { return dropped_; }  // tags left out because the table was full
  const TagSighting& at(uint8_t i) const { return tags_[i]; }

 private:
  TagSighting tags_[kMaxTrackedTags];
  uint8_t count_;
  uint32_t dropped_;
};

// TAG_REPORT bodies for the table, strongest first, max_per_frame tags each
// (1..kMaxTagRecords). Returns how many it wrote, at most max_frames; none for an
// empty table. Without a fix the position is 0,0 with fix_age_s kFixAgeStale.
uint8_t buildTagReports(const TagTable& table, const LocationMemory& where, uint64_t now_mono_ms,
                        uint32_t now_ms, uint8_t max_per_frame, proto::TagReport* out, uint8_t max_frames);

struct TagSendResult {
  uint8_t frames;   // accepted by the Mesh Comm API
  uint8_t refused;  // refused (queue full, ...)
  uint8_t tags;     // tags in the accepted frames
};

TagSendResult sendTagReports(MeshCommBase& comm, const TagTable& table, const LocationMemory& where,
                             uint64_t now_mono_ms, uint32_t now_ms, uint8_t max_per_frame);

}  // namespace edge
}  // namespace solaris
