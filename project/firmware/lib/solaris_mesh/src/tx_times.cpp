#include "solaris/tx_times.h"

#include <string.h>

namespace solaris {

TxTimeTable::TxTimeTable() : next_(0) { memset(entries_, 0, sizeof(entries_)); }

TxTimeTable::Entry* TxTimeTable::find(const void* handle) {
  if (handle == 0) return 0;
  for (size_t i = 0; i < kCapacity; i++) {
    if (entries_[i].used && entries_[i].handle == handle) return &entries_[i];
  }
  return 0;
}

void TxTimeTable::queued(const void* handle, uint16_t msg_id, uint8_t attempt) {
  // A packet the radio dropped without reporting it can come back from the
  // pool under the same address: that old entry must not take this send's time.
  Entry* stale = find(handle);
  if (stale != 0 && stale->msg_id != msg_id) stale->handle = 0;

  Entry* e = 0;
  for (size_t i = 0; i < kCapacity && e == 0; i++) {
    if (entries_[i].used && entries_[i].msg_id == msg_id) e = &entries_[i];  // a retry
  }
  if (e == 0) {
    e = &entries_[next_];
    next_ = (next_ + 1) % kCapacity;
  }
  e->used = true;
  e->done = false;
  e->handle = handle;
  e->msg_id = msg_id;
  e->attempt = attempt;
  e->at_ms = 0;
}

void TxTimeTable::sent(const void* handle, uint32_t now_ms) {
  Entry* e = find(handle);
  if (e == 0) return;
  e->done = true;
  e->at_ms = now_ms;
  e->handle = 0;
}

void TxTimeTable::failed(const void* handle) {
  Entry* e = find(handle);
  if (e == 0) return;
  e->handle = 0;
  e->done = false;
}

bool TxTimeTable::lastSent(uint16_t msg_id, uint32_t& at_ms, uint8_t& attempt) const {
  for (size_t i = 0; i < kCapacity; i++) {
    const Entry& e = entries_[i];
    if (!e.used || e.msg_id != msg_id) continue;
    if (!e.done) return false;
    at_ms = e.at_ms;
    attempt = e.attempt;
    return true;
  }
  return false;
}

}  // namespace solaris
