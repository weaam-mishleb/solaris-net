#include "solaris/edge/tags.h"

#include <string.h>

namespace solaris {
namespace edge {

// AD types (Bluetooth Core Supplement, part A)
static const uint8_t kAdManufacturerData = 0xFF;
static const uint8_t kAdServiceData16 = 0x16;
// iBeacon: Apple's company id (little-endian), type 0x02, length 0x15.
static const uint8_t kIBeaconPrefix[] = {0x4C, 0x00, 0x02, 0x15};
static const size_t kIBeaconSize = 4 + 16 + 2 + 2 + 1;  // prefix, UUID, major, minor, tx power
// Eddystone: service UUID 0xFEAA (little-endian), frame type 0x00 = UID.
static const size_t kEddystoneUidMin = 2 + 1 + 1 + 10 + 6;  // UUID, type, tx power, namespace, instance

TagFilter anyTag() {
  TagFilter f;
  memset(&f, 0, sizeof(f));
  return f;
}

static int hexValue(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// Exactly `n` bytes of hex, "-" ignored. False otherwise.
static bool hexBytes(const char* s, uint8_t* out, size_t n) {
  size_t got = 0;
  int hi = -1;
  for (; *s; s++) {
    if (*s == '-') continue;
    int v = hexValue(*s);
    if (v < 0 || got >= n) return false;
    if (hi < 0) {
      hi = v;
    } else {
      out[got++] = (uint8_t)(hi << 4 | v);
      hi = -1;
    }
  }
  return hi < 0 && got == n;
}

bool setUuidFilter(TagFilter& filter, const char* uuid) {
  if (uuid == NULL || uuid[0] == 0) {
    filter.match_uuid = false;
    return true;
  }
  uint8_t b[16];
  if (!hexBytes(uuid, b, sizeof(b))) return false;
  memcpy(filter.ibeacon_uuid, b, sizeof(b));
  filter.match_uuid = true;
  return true;
}

bool setNamespaceFilter(TagFilter& filter, const char* ns) {
  if (ns == NULL || ns[0] == 0) {
    filter.match_namespace = false;
    return true;
  }
  uint8_t b[10];
  if (!hexBytes(ns, b, sizeof(b))) return false;
  memcpy(filter.eddystone_namespace, b, sizeof(b));
  filter.match_namespace = true;
  return true;
}

static uint32_t be32(const uint8_t* p) {
  return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

TagKind tagFromAdvertisement(const uint8_t* adv, size_t len, const TagFilter& filter, uint32_t& tag_id) {
  size_t i = 0;
  while (i < len) {
    uint8_t ad_len = adv[i];
    if (ad_len == 0) break;               // padding: the rest is empty
    if (i + 1 + ad_len > len) break;      // cut short: ignore the rest
    uint8_t type = adv[i + 1];
    const uint8_t* data = adv + i + 2;
    size_t data_len = ad_len - 1;

    if (type == kAdManufacturerData && data_len >= kIBeaconSize &&
        memcmp(data, kIBeaconPrefix, sizeof(kIBeaconPrefix)) == 0) {
      const uint8_t* uuid = data + 4;
      if (!filter.match_uuid || memcmp(uuid, filter.ibeacon_uuid, 16) == 0) {
        uint16_t major = (uint16_t)(data[20] << 8 | data[21]);
        uint16_t minor = (uint16_t)(data[22] << 8 | data[23]);
        tag_id = (uint32_t)major << 16 | minor;
        return TAG_IBEACON;
      }
    } else if (type == kAdServiceData16 && data_len >= kEddystoneUidMin && data[0] == 0xAA &&
               data[1] == 0xFE && data[2] == 0x00) {
      const uint8_t* ns = data + 4;
      if (!filter.match_namespace || memcmp(ns, filter.eddystone_namespace, 10) == 0) {
        tag_id = be32(data + 4 + 10 + 2);  // instance bytes 2..5
        return TAG_EDDYSTONE_UID;
      }
    }
    i += 1 + ad_len;
  }
  return TAG_NONE;
}

void TagTable::clear() {
  memset(tags_, 0, sizeof(tags_));
  count_ = 0;
  dropped_ = 0;
}

void TagTable::heard(uint32_t tag_id, int rssi, uint32_t now_ms) {
  for (uint8_t i = 0; i < count_; i++) {
    if (tags_[i].tag_id == tag_id) {
      if (rssi > tags_[i].rssi) tags_[i].rssi = (int16_t)rssi;
      tags_[i].last_ms = now_ms;
      return;
    }
  }
  TagSighting s = {tag_id, (int16_t)rssi, now_ms};
  if (count_ < kMaxTrackedTags) {
    tags_[count_++] = s;
    return;
  }
  uint8_t weakest = 0;
  for (uint8_t i = 1; i < count_; i++) {
    if (tags_[i].rssi < tags_[weakest].rssi) weakest = i;
  }
  dropped_++;
  if (rssi > tags_[weakest].rssi) tags_[weakest] = s;
}

static int8_t clampRssi(int16_t rssi) {
  if (rssi > 0) return 0;
  if (rssi < -127) return -127;
  return (int8_t)rssi;
}

uint8_t buildTagReports(const TagTable& table, const LocationMemory& where, uint64_t now_mono_ms,
                        uint32_t now_ms, uint8_t max_per_frame, proto::TagReport* out, uint8_t max_frames) {
  if (max_per_frame < 1) max_per_frame = 1;
  if (max_per_frame > proto::kMaxTagRecords) max_per_frame = proto::kMaxTagRecords;

  // Strongest first (insertion sort of indexes; at most kMaxTrackedTags).
  uint8_t order[kMaxTrackedTags];
  uint8_t n = table.count();
  for (uint8_t i = 0; i < n; i++) {
    uint8_t j = i;
    while (j > 0 && table.at(order[j - 1]).rssi < table.at(i).rssi) {
      order[j] = order[j - 1];
      j--;
    }
    order[j] = i;
  }

  uint16_t fix_age = fixAgeS(where, now_mono_ms);
  uint8_t frames = 0;
  for (uint8_t start = 0; start < n && frames < max_frames; start += max_per_frame) {
    proto::TagReport& r = out[frames++];
    memset(&r, 0, sizeof(r));
    if (where.have_fix) {
      r.lat_e7 = where.lat_e7;
      r.lon_e7 = where.lon_e7;
    }
    r.fix_age_s = fix_age;
    for (uint8_t k = start; k < n && r.count < max_per_frame; k++) {
      const TagSighting& s = table.at(order[k]);
      proto::TagRecord& t = r.tags[r.count++];
      t.tag_id = s.tag_id;
      t.rssi = clampRssi(s.rssi);
      uint32_t age = (now_ms - s.last_ms) / 1000;
      t.age_s = age > 255 ? 255 : (uint8_t)age;
    }
  }
  return frames;
}

TagSendResult sendTagReports(MeshCommBase& comm, const TagTable& table, const LocationMemory& where,
                             uint64_t now_mono_ms, uint32_t now_ms, uint8_t max_per_frame) {
  TagSendResult res = {0, 0, 0};
  proto::TagReport reports[kMaxTagFrames];
  uint8_t n = buildTagReports(table, where, now_mono_ms, now_ms, max_per_frame, reports, kMaxTagFrames);
  for (uint8_t i = 0; i < n; i++) {
    proto::Frame f;
    proto::initFrame(f, proto::MSG_TAG_REPORT);
    f.body.tags = reports[i];
    if (comm.send(f) >= 0) {
      res.frames++;
      res.tags += reports[i].count;
    } else {
      res.refused++;
    }
  }
  return res;
}

}  // namespace edge
}  // namespace solaris
