// Per-sender (epoch, seq) tracking, contract validation rule 3: a frame is
// accepted only if its (epoch, seq) is strictly greater than the last accepted
// one from that sender. The same check yields the missing / duplicate / late
// counts that constitution VI asks every receiver to expose.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {
namespace proto {

class ReplayWindow {
 public:
  enum Verdict {
    FIRST,      // sender not seen before: accepted
    NEXT,       // accepted; missing() tells how many were skipped in this epoch
    DUPLICATE,  // same (epoch, seq) as the last accepted: rejected
    LATE,       // older than the last accepted: rejected (replay or reordering)
  };

  static const size_t kCapacity = 64;

  ReplayWindow();

  // Checks and, if accepted, records. `missing` gets the gap size (same epoch
  // only; a new epoch means the sender rebooted, so no gap is counted).
  Verdict check(uint32_t sender, uint16_t epoch, uint16_t seq, uint32_t* missing = 0);

  // Serial-number comparison on (epoch << 16 | seq), so epoch rollover works.
  static bool isNewer(uint16_t epoch, uint16_t seq, uint16_t last_epoch, uint16_t last_seq);

  void forget(uint32_t sender);
  size_t size() const;

 private:
  struct Entry {
    bool used;
    uint32_t sender;
    uint16_t epoch;
    uint16_t seq;
    uint32_t touched;  // for evicting the least recently heard sender
  };
  Entry entries_[kCapacity];
  uint32_t clock_;
};

}  // namespace proto
}  // namespace solaris
