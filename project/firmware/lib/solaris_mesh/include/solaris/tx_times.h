// When each ACKed send last finished transmitting, so a node can measure the
// round trip to its ACK: Edge open question E-1, how long a sleeping node must
// listen for it. Pure C++, tested on the PC; MeshCoreComm feeds it from the
// radio's "send finished" event.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {

class TxTimeTable {
 public:
  static const size_t kCapacity = 8;  // MeshCommBase::kMaxPending

  TxTimeTable();

  // A transmission of msg_id was handed to the radio as packet `handle`.
  void queued(const void* handle, uint16_t msg_id, uint8_t attempt);
  // The radio finished sending `handle`. Unknown handles (forwards, frames
  // without ACK) are ignored.
  void sent(const void* handle, uint32_t now_ms);
  // The radio gave up on `handle`.
  void failed(const void* handle);

  // When the last transmission of msg_id finished, and which try it was.
  // False until it has finished, or if msg_id is not known.
  bool lastSent(uint16_t msg_id, uint32_t& at_ms, uint8_t& attempt) const;

 private:
  struct Entry {
    bool used;
    bool done;
    const void* handle;  // the packet on its way out; cleared once sent
    uint16_t msg_id;
    uint8_t attempt;
    uint32_t at_ms;
  };
  Entry* find(const void* handle);

  Entry entries_[kCapacity];
  size_t next_;
};

}  // namespace solaris
