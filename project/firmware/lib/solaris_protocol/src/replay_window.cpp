#include "solaris/replay_window.h"

#include <string.h>

namespace solaris {
namespace proto {

ReplayWindow::ReplayWindow() : clock_(0) { memset(entries_, 0, sizeof(entries_)); }

bool ReplayWindow::isNewer(uint16_t epoch, uint16_t seq, uint16_t last_epoch, uint16_t last_seq) {
  uint32_t a = ((uint32_t)epoch << 16) | seq;
  uint32_t b = ((uint32_t)last_epoch << 16) | last_seq;
  return (int32_t)(a - b) > 0;
}

ReplayWindow::Verdict ReplayWindow::check(uint32_t sender, uint16_t epoch, uint16_t seq, uint32_t* missing) {
  if (missing) *missing = 0;
  clock_++;

  Entry* found = 0;
  Entry* victim = &entries_[0];
  for (size_t i = 0; i < kCapacity; i++) {
    Entry& e = entries_[i];
    if (e.used && e.sender == sender) {
      found = &e;
      break;
    }
    if (!e.used) {
      if (victim->used) victim = &e;
    } else if (victim->used && e.touched < victim->touched) {
      victim = &e;
    }
  }

  if (found == 0) {
    victim->used = true;
    victim->sender = sender;
    victim->epoch = epoch;
    victim->seq = seq;
    victim->touched = clock_;
    return FIRST;
  }

  if (found->epoch == epoch && found->seq == seq) return DUPLICATE;
  if (!isNewer(epoch, seq, found->epoch, found->seq)) return LATE;

  if (missing && epoch == found->epoch) *missing = (uint16_t)(seq - found->seq) - 1u;
  found->epoch = epoch;
  found->seq = seq;
  found->touched = clock_;
  return NEXT;
}

void ReplayWindow::forget(uint32_t sender) {
  for (size_t i = 0; i < kCapacity; i++) {
    if (entries_[i].used && entries_[i].sender == sender) entries_[i].used = false;
  }
}

size_t ReplayWindow::size() const {
  size_t n = 0;
  for (size_t i = 0; i < kCapacity; i++) n += entries_[i].used ? 1 : 0;
  return n;
}

}  // namespace proto
}  // namespace solaris
