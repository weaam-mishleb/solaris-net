#include "solaris/neighbor_table.h"

#include <string.h>

#include "solaris/frame.h"

namespace solaris {

namespace {
inline bool within(uint32_t now, uint32_t then, uint32_t window) { return (uint32_t)(now - then) <= window; }
}  // namespace

NeighborTable::NeighborTable(uint32_t self_device_id)
    : self_(self_device_id), gateway_direct_(false), gateway_direct_ms_(0) {
  memset(entries_, 0, sizeof(entries_));
  memset(&gateway_, 0, sizeof(gateway_));
}

void NeighborTable::note(const uint8_t* frame, size_t len, uint8_t hops, float rssi_dbm, float snr_db,
                         uint32_t now_ms) {
  // Header layout (binary-protocol.md): ver_flags, msg_type, device_id (u32 LE), ...
  if (frame == 0 || len < proto::kHeaderSize) return;
  if ((frame[0] >> proto::kVersionShift) != proto::kVersion) return;
  uint8_t msg_type = frame[1];
  uint32_t device_id = (uint32_t)frame[2] | ((uint32_t)frame[3] << 8) | ((uint32_t)frame[4] << 16) |
                       ((uint32_t)frame[5] << 24);

  if (!proto::isUplinkType(msg_type)) {
    gateway_.heard = true;
    gateway_.hops = hops;
    gateway_.rssi_dbm = rssi_dbm;
    gateway_.snr_db = snr_db;
    gateway_.last_ms = now_ms;
    if (hops == 0) {
      gateway_direct_ = true;
      gateway_direct_ms_ = now_ms;
    }
    return;
  }
  if (hops == 0 && device_id != self_) touch(device_id, now_ms);
}

void NeighborTable::touch(uint32_t device_id, uint32_t now_ms) {
  Entry* oldest = &entries_[0];
  for (size_t i = 0; i < kCapacity; i++) {
    Entry& e = entries_[i];
    if (e.used && e.device_id == device_id) {
      e.last_ms = now_ms;
      return;
    }
    // Free slots first, then the one heard longest ago.
    if (!oldest->used) continue;
    if (!e.used || (uint32_t)(now_ms - e.last_ms) > (uint32_t)(now_ms - oldest->last_ms)) oldest = &e;
  }
  oldest->used = true;
  oldest->device_id = device_id;
  oldest->last_ms = now_ms;
}

uint8_t NeighborTable::count(uint32_t now_ms, uint32_t window_ms) const {
  uint8_t n = 0;
  for (size_t i = 0; i < kCapacity; i++) {
    if (entries_[i].used && within(now_ms, entries_[i].last_ms, window_ms)) n++;
  }
  if (gateway_direct_ && within(now_ms, gateway_direct_ms_, window_ms)) n++;
  return n;
}

}  // namespace solaris
