// Direct routing to the Gateway (task T040). Pure C++, tested on the PC;
// MeshCoreComm does the radio side.
//
// MeshCore floods carry the hashes of the relays they passed, in order. A flood
// from the Gateway that reached a node holds a working path Gateway -> node, and
// its reverse is a path node -> Gateway (links are assumed to work both ways).
// The node sends direct along it, so only the relays on the path transmit. The
// first direct send that misses its ACK drops the path, so the retry floods, and
// the Gateway's answer to that flood brings a fresh path.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {

// Path length byte as MeshCore sends it: hash size - 1 in bits 6-7, number of
// hashes (relays) in bits 0-5.
inline uint8_t pathHashCount(uint8_t path_len) { return (uint8_t)(path_len & 63); }
inline uint8_t pathHashSize(uint8_t path_len) { return (uint8_t)((path_len >> 6) + 1); }
// MeshCore's rule (Packet::isValidPathLen): hash size 4 is reserved, at most 64 bytes.
bool isValidPathLen(uint8_t path_len);

// msg_type and device_id from a raw Solaris frame (binary-protocol.md header).
// False if it is shorter than a header or of another protocol version.
bool peekHeader(const uint8_t* frame, size_t len, uint8_t& msg_type, uint32_t& device_id);

class RouteTable {
 public:
  static const size_t kMaxPathBytes = 64;  // MeshCore MAX_PATH_SIZE
  static const size_t kTrackedSends = 8;   // MeshCommBase::kMaxPending
  static const uint8_t kNoRoute = 0xFF;    // Snapshot::path_len when there is no path

  struct Config {
    uint32_t confirm_ms;    // a path not confirmed by a Gateway frame for this long gets checked
    uint32_t probe_gap_ms;  // at most one ACK request per this interval to check or find a path
    Config() : confirm_ms(300000), probe_gap_ms(60000) {}
  };

  struct Stats {
    uint32_t learned;       // a path was learned, or replaced by a different one
    uint32_t dropped;       // a direct send missed its ACK and the path was dropped
    uint32_t direct_sends;  // transmissions along the path
    uint32_t flood_sends;   // transmissions by flood
    uint32_t probes;        // sends that asked for an ACK to check or find the path
  };

  // The path, kept in RTC memory or NVS across deep sleep and reboots.
  struct Snapshot {
    uint8_t path_len;  // MeshCore encoding, or kNoRoute
    uint8_t path[kMaxPathBytes];
  };

  explicit RouteTable(const Config& cfg = Config());

  // A frame from the Gateway arrived by flood, with its path as received.
  // Returns true if the stored path changed (worth saving to NVS).
  bool learnFromFlood(const uint8_t* path, uint8_t path_len, uint32_t now_ms);
  // A frame from the Gateway arrived by direct route: the path still works.
  void confirm(uint32_t now_ms);

  // Should the next transmission go direct? Then path()/pathLen() are the route.
  // A path not confirmed for 2 x confirm_ms is no longer used.
  bool useDirect(uint32_t now_ms) const;
  // Should the next send ask for an ACK, to check the path or to find one?
  // True at most once per probe_gap_ms; each true answer counts as a probe.
  bool takeProbe(uint32_t now_ms);

  // Record each transmission of a frame, first try or retry. Frames that wait
  // for an ACK are remembered, so onAckTimeout() knows how they went.
  void noteSent(uint16_t msg_id, bool direct, bool awaits_ack);
  // A send waited for its ACK in vain. If its last transmission went direct,
  // the path is dropped so the retry floods. Returns true if it was dropped.
  bool onAckTimeout(uint16_t msg_id);

  bool valid() const { return valid_; }
  uint8_t hopCount() const { return valid_ ? pathHashCount(path_len_) : 0; }
  const uint8_t* path() const { return path_; }
  uint8_t pathLen() const { return path_len_; }
  const Stats& stats() const { return stats_; }

  void save(Snapshot& out) const;
  // A restored path is used at once, but the first send asks for an ACK to check it.
  bool restore(const Snapshot& in, uint32_t now_ms);

 private:
  struct Sent {
    bool used;
    bool direct;
    uint16_t msg_id;
  };
  bool needsCheck(uint32_t now_ms) const;

  Config cfg_;
  bool valid_;
  bool stored_;       // path_ holds the last learned path, even after it was dropped
  bool unconfirmed_;  // restored and not confirmed yet
  uint8_t path_len_;
  uint8_t path_[kMaxPathBytes];
  uint32_t confirmed_ms_;
  bool probed_;
  uint32_t last_probe_ms_;
  Sent sent_[kTrackedSends];
  size_t sent_next_;
  Stats stats_;
};

// Gateway side: how many hops each node's last flood took. A direct-routed
// frame arrives with an empty path, so this is its best hop count.
class HopTable {
 public:
  static const size_t kCapacity = 32;

  HopTable();
  void remember(uint32_t device_id, uint8_t hops);
  bool lookup(uint32_t device_id, uint8_t& hops) const;

 private:
  struct Entry {
    bool used;
    uint32_t device_id;
    uint8_t hops;
    uint32_t stamp;
  };
  Entry entries_[kCapacity];
  uint32_t stamp_;
};

}  // namespace solaris
