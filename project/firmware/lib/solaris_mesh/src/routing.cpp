#include "solaris/routing.h"

#include <string.h>

#include "solaris/frame.h"

namespace solaris {

namespace {
inline uint32_t age(uint32_t now, uint32_t then) { return (uint32_t)(now - then); }
}  // namespace

bool isValidPathLen(uint8_t path_len) {
  uint8_t size = pathHashSize(path_len);
  if (size == 4) return false;
  return (size_t)pathHashCount(path_len) * size <= RouteTable::kMaxPathBytes;
}

bool peekHeader(const uint8_t* frame, size_t len, uint8_t& msg_type, uint32_t& device_id) {
  // ver_flags, msg_type, device_id (u32 LE), ...
  if (frame == 0 || len < proto::kHeaderSize) return false;
  if ((frame[0] >> proto::kVersionShift) != proto::kVersion) return false;
  msg_type = frame[1];
  device_id = (uint32_t)frame[2] | ((uint32_t)frame[3] << 8) | ((uint32_t)frame[4] << 16) |
              ((uint32_t)frame[5] << 24);
  return true;
}

// ---- RouteTable -------------------------------------------------------------

RouteTable::RouteTable(const Config& cfg)
    : cfg_(cfg),
      valid_(false),
      stored_(false),
      unconfirmed_(false),
      path_len_(0),
      confirmed_ms_(0),
      probed_(false),
      last_probe_ms_(0),
      sent_next_(0) {
  memset(path_, 0, sizeof(path_));
  memset(sent_, 0, sizeof(sent_));
  memset(&stats_, 0, sizeof(stats_));
}

bool RouteTable::learnFromFlood(const uint8_t* path, uint8_t path_len, uint32_t now_ms) {
  if (!isValidPathLen(path_len)) return false;
  // The flood went Gateway -> relay 1 -> ... -> relay n -> us. Reversed, it is
  // the route from us: relay n first.
  uint8_t size = pathHashSize(path_len);
  uint8_t count = pathHashCount(path_len);
  uint8_t reversed[kMaxPathBytes];
  for (uint8_t i = 0; i < count; i++) {
    memcpy(&reversed[i * size], &path[(count - 1 - i) * size], size);
  }
  size_t bytes = (size_t)count * size;

  bool changed = !stored_ || path_len != path_len_ || memcmp(reversed, path_, bytes) != 0;
  if (changed || !valid_) stats_.learned++;
  memcpy(path_, reversed, bytes);
  path_len_ = path_len;
  stored_ = true;
  valid_ = true;
  unconfirmed_ = false;
  confirmed_ms_ = now_ms;
  return changed;
}

void RouteTable::confirm(uint32_t now_ms) {
  if (!valid_) return;
  unconfirmed_ = false;
  confirmed_ms_ = now_ms;
}

bool RouteTable::useDirect(uint32_t now_ms) const {
  return valid_ && age(now_ms, confirmed_ms_) <= 2 * cfg_.confirm_ms;
}

bool RouteTable::needsCheck(uint32_t now_ms) const {
  return !valid_ || unconfirmed_ || age(now_ms, confirmed_ms_) > cfg_.confirm_ms;
}

bool RouteTable::takeProbe(uint32_t now_ms) {
  if (!needsCheck(now_ms)) return false;
  if (probed_ && age(now_ms, last_probe_ms_) < cfg_.probe_gap_ms) return false;
  probed_ = true;
  last_probe_ms_ = now_ms;
  stats_.probes++;
  return true;
}

void RouteTable::noteSent(uint16_t msg_id, bool direct, bool awaits_ack) {
  if (direct) {
    stats_.direct_sends++;
  } else {
    stats_.flood_sends++;
  }
  if (!awaits_ack) return;
  for (size_t i = 0; i < kTrackedSends; i++) {
    if (sent_[i].used && sent_[i].msg_id == msg_id) {
      sent_[i].direct = direct;  // a retry: only its last transmission counts
      return;
    }
  }
  Sent& s = sent_[sent_next_];
  s.used = true;
  s.msg_id = msg_id;
  s.direct = direct;
  sent_next_ = (sent_next_ + 1) % kTrackedSends;
}

bool RouteTable::onAckTimeout(uint16_t msg_id) {
  for (size_t i = 0; i < kTrackedSends; i++) {
    if (!sent_[i].used || sent_[i].msg_id != msg_id) continue;
    if (!sent_[i].direct || !valid_) return false;
    valid_ = false;
    stats_.dropped++;
    return true;
  }
  return false;
}

void RouteTable::save(Snapshot& out) const {
  memset(&out, 0, sizeof(out));
  if (!valid_) {
    out.path_len = kNoRoute;
    return;
  }
  out.path_len = path_len_;
  memcpy(out.path, path_, (size_t)pathHashCount(path_len_) * pathHashSize(path_len_));
}

bool RouteTable::restore(const Snapshot& in, uint32_t now_ms) {
  if (in.path_len == kNoRoute || !isValidPathLen(in.path_len)) return false;
  path_len_ = in.path_len;
  memcpy(path_, in.path, (size_t)pathHashCount(in.path_len) * pathHashSize(in.path_len));
  stored_ = true;
  valid_ = true;
  unconfirmed_ = true;
  confirmed_ms_ = now_ms;
  return true;
}

// ---- HopTable ---------------------------------------------------------------

HopTable::HopTable() : stamp_(0) { memset(entries_, 0, sizeof(entries_)); }

void HopTable::remember(uint32_t device_id, uint8_t hops) {
  stamp_++;
  Entry* slot = &entries_[0];
  for (size_t i = 0; i < kCapacity; i++) {
    Entry& e = entries_[i];
    if (e.used && e.device_id == device_id) {
      slot = &e;
      break;
    }
    // Otherwise a free entry, else the one updated longest ago.
    if (!slot->used) continue;
    if (!e.used || e.stamp < slot->stamp) slot = &e;
  }
  slot->used = true;
  slot->device_id = device_id;
  slot->hops = hops;
  slot->stamp = stamp_;
}

bool HopTable::lookup(uint32_t device_id, uint8_t& hops) const {
  for (size_t i = 0; i < kCapacity; i++) {
    if (entries_[i].used && entries_[i].device_id == device_id) {
      hops = entries_[i].hops;
      return true;
    }
  }
  return false;
}

}  // namespace solaris
