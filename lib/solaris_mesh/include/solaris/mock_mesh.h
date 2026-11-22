// In-memory mesh for tests and for developing without radios.
//
//   solaris::MockMeshBus bus;
//   solaris::MockMeshComm node(bus, 0x1111), gateway(bus, 0x2222, gwConfig);
//   node.send(frame, solaris::SendOptions::reliable());
//   bus.advance(100);   // moves the fake clock, delivers due packets, runs loop()
//
// Every frame a node transmits reaches every other node on the bus, like a
// single LoRa channel where all nodes hear each other. setDropFilter() lets a
// test lose packets on purpose.
#pragma once

#include <functional>
#include <vector>

#include "solaris/mesh_comm.h"

namespace solaris {

class MockMeshComm;

class MockMeshBus {
 public:
  // Return true to drop a packet travelling from -> to.
  typedef std::function<bool(uint32_t from, uint32_t to, const uint8_t* data, size_t len)> DropFilter;

  MockMeshBus() : now_ms_(0), rng_(12345) {}

  void setDropFilter(DropFilter f) { drop_ = f; }
  uint32_t now() const { return now_ms_; }

  // Advance the clock in 1 ms steps, delivering packets and running loop().
  void advance(uint32_t ms);

  uint32_t packetsOnAir() const { return packets_on_air_; }

 private:
  friend class MockMeshComm;
  struct InFlight {
    uint32_t from;
    uint32_t deliver_at;
    std::vector<uint8_t> data;
  };
  void attach(MockMeshComm* node) { nodes_.push_back(node); }
  void detach(MockMeshComm* node);
  void enqueue(uint32_t from, const uint8_t* data, size_t len, uint32_t delay_ms);
  uint32_t nextRandom();

  std::vector<MockMeshComm*> nodes_;
  std::vector<InFlight> in_flight_;
  DropFilter drop_;
  uint32_t now_ms_;
  uint32_t rng_;
  uint32_t packets_on_air_ = 0;
};

class MockMeshComm : public MeshCommBase {
 public:
  MockMeshComm(MockMeshBus& bus, uint32_t node_id, const ReliabilityConfig& cfg = ReliabilityConfig());
  ~MockMeshComm();

  // Fixed RxInfo reported for every received packet.
  RxInfo rx_info;

 protected:
  bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms) override;
  uint32_t millisNow() override { return bus_.now(); }
  uint32_t randomUpTo(uint32_t max_inclusive) override;

 private:
  friend class MockMeshBus;
  void deliver(const uint8_t* data, size_t len) { handleIncoming(data, len, rx_info); }

  MockMeshBus& bus_;
};

}  // namespace solaris
