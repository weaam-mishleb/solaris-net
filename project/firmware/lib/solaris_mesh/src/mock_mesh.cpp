#include "solaris/mock_mesh.h"

#include <algorithm>

namespace solaris {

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
  // One radio per node: a frame starts when it is due and the previous one is off the air.
  uint32_t start = now_ms_ + delay_ms;
  std::map<uint32_t, uint32_t>::iterator free_at = radio_free_at_.find(from);
  if (free_at != radio_free_at_.end() && (int32_t)(free_at->second - start) > 0) start = free_at->second;
  p.deliver_at = start + airtimeFor(len);
  radio_free_at_[from] = p.deliver_at;
  p.data.assign(data, data + len);
  in_flight_.push_back(p);
  packets_on_air_++;
}

void MockMeshBus::deliverToAll(const InFlight& p) {
  std::vector<MockMeshComm*> targets = nodes_;  // a delivery may attach/detach nothing, but be safe
  for (size_t n = 0; n < targets.size(); n++) {
    MockMeshComm* node = targets[n];
    if (node->deviceId() == p.from) continue;
    if (drop_ && drop_(p.from, node->deviceId(), p.data.data(), p.data.size())) continue;
    node->deliver(p.data.data(), p.data.size());
  }
}

void MockMeshBus::inject(uint32_t from, const std::vector<uint8_t>& data) {
  InFlight p;
  p.from = from;
  p.deliver_at = now_ms_;
  p.data = data;
  deliverToAll(p);
}

void MockMeshBus::advance(uint32_t ms) {
  for (uint32_t step = 0; step < ms; step++) {
    now_ms_++;
    // Deliveries may enqueue new packets (ACKs), so take the due ones first.
    std::vector<InFlight> due;
    for (size_t i = 0; i < in_flight_.size();) {
      if ((int32_t)(now_ms_ - in_flight_[i].deliver_at) >= 0) {
        due.push_back(in_flight_[i]);
        in_flight_.erase(in_flight_.begin() + (long)i);
      } else {
        i++;
      }
    }
    for (size_t d = 0; d < due.size(); d++) deliverToAll(due[d]);
    std::vector<MockMeshComm*> targets = nodes_;
    for (size_t n = 0; n < targets.size(); n++) targets[n]->loop();
  }
}

MockMeshComm::MockMeshComm(MockMeshBus& bus, uint32_t device_id, const MeshConfig& cfg)
    : MeshCommBase(device_id, cfg), rx_rssi_dbm(-80.0f), rx_snr_db(7.5f), rx_hops(0), bus_(bus) {
  bus_.attach(this);
}

MockMeshComm::~MockMeshComm() { bus_.detach(this); }

bool MockMeshComm::transmit(const uint8_t* data, size_t len, uint32_t delay_ms) {
  sent.push_back(std::vector<uint8_t>(data, data + len));
  bus_.enqueue(deviceId(), data, len, delay_ms);
  return true;
}

uint32_t MockMeshComm::randomUpTo(uint32_t max_inclusive) {
  if (max_inclusive == 0) return 0;
  return bus_.nextRandom() % (max_inclusive + 1);
}

}  // namespace solaris
