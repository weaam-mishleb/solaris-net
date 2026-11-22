#include "solaris/mock_mesh.h"

#include <algorithm>

namespace solaris {

// Transmission time of a short LoRa packet at SF8 / BW62.5 is a few hundred
// ms; a fixed figure keeps the tests deterministic.
static const uint32_t kAirtimeMs = 50;

void MockMeshBus::detach(MockMeshComm* node) {
  nodes_.erase(std::remove(nodes_.begin(), nodes_.end(), node), nodes_.end());
}

uint32_t MockMeshBus::nextRandom() {
  rng_ = rng_ * 1103515245u + 12345u;
  return rng_ >> 8;
}

void MockMeshBus::enqueue(uint32_t from, const uint8_t* data, size_t len, uint32_t delay_ms) {
  InFlight p;
  p.from = from;
  p.deliver_at = now_ms_ + delay_ms + kAirtimeMs;
  p.data.assign(data, data + len);
  in_flight_.push_back(p);
  packets_on_air_++;
}

void MockMeshBus::advance(uint32_t ms) {
  for (uint32_t step = 0; step < ms; step++) {
    now_ms_++;
    // Deliveries may enqueue new packets (ACKs), so collect the due ones first.
    std::vector<InFlight> due;
    for (size_t i = 0; i < in_flight_.size();) {
      if ((int32_t)(now_ms_ - in_flight_[i].deliver_at) >= 0) {
        due.push_back(in_flight_[i]);
        in_flight_.erase(in_flight_.begin() + (long)i);
      } else {
        i++;
      }
    }
    for (size_t d = 0; d < due.size(); d++) {
      std::vector<MockMeshComm*> targets = nodes_;
      for (size_t n = 0; n < targets.size(); n++) {
        MockMeshComm* node = targets[n];
        if (node->nodeId() == due[d].from) continue;
        if (drop_ && drop_(due[d].from, node->nodeId(), due[d].data.data(), due[d].data.size())) continue;
        node->deliver(due[d].data.data(), due[d].data.size());
      }
    }
    std::vector<MockMeshComm*> targets = nodes_;
    for (size_t n = 0; n < targets.size(); n++) targets[n]->loop();
  }
}

MockMeshComm::MockMeshComm(MockMeshBus& bus, uint32_t node_id, const ReliabilityConfig& cfg)
    : MeshCommBase(node_id, cfg), bus_(bus) {
  rx_info.rssi_dbm = -80.0f;
  rx_info.snr_db = 7.5f;
  rx_info.hops = 0;
  bus_.attach(this);
}

MockMeshComm::~MockMeshComm() { bus_.detach(this); }

bool MockMeshComm::transmit(const uint8_t* data, size_t len, uint32_t delay_ms) {
  bus_.enqueue(nodeId(), data, len, delay_ms);
  return true;
}

uint32_t MockMeshComm::randomUpTo(uint32_t max_inclusive) {
  if (max_inclusive == 0) return 0;
  return bus_.nextRandom() % (max_inclusive + 1);
}

}  // namespace solaris
