// Who a device hears directly, for NETWORK_STATUS (neighbor_count) and for
// the link to the Gateway (hops, RSSI, SNR). Pure C++, tested on the PC.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace solaris {

class NeighborTable {
 public:
  static const size_t kCapacity = 16;

  struct GatewayLink {
    bool heard;
    uint8_t hops;  // of the last Gateway frame, any hop count
    float rssi_dbm;
    float snr_db;
    uint32_t last_ms;
  };

  explicit NeighborTable(uint32_t self_device_id);

  // Call with every Solaris frame received (raw bytes, before any filter).
  // - Frames that came through a relay (hops > 0) are not neighbours.
  // - Uplink frames count by their device_id. Our own are ignored.
  // - Gateway frames (ACK, ERROR, CONFIG_UPDATE, COMMAND) carry the target's
  //   device_id, so all of them count as one "gateway" neighbour. At any hop
  //   count they update gatewayLink().
  // Frames shorter than a header or of another protocol version are ignored.
  void note(const uint8_t* frame, size_t len, uint8_t hops, float rssi_dbm, float snr_db, uint32_t now_ms);

  // Neighbours heard within the last window_ms, the Gateway included.
  uint8_t count(uint32_t now_ms, uint32_t window_ms) const;

  const GatewayLink& gatewayLink() const { return gateway_; }

 private:
  struct Entry {
    bool used;
    uint32_t device_id;
    uint32_t last_ms;
  };
  void touch(uint32_t device_id, uint32_t now_ms);

  uint32_t self_;
  Entry entries_[kCapacity];
  bool gateway_direct_;
  uint32_t gateway_direct_ms_;
  GatewayLink gateway_;
};

}  // namespace solaris
