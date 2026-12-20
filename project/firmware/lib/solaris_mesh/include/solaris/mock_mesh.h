// In-memory mesh for tests and for building other layers without radios
// (constitution II). Follows the same contract as the real transport.
//
//   solaris::MockMeshBus bus;
//   solaris::MeshConfig gw_cfg; gw_cfg.role = solaris::ROLE_GATEWAY;
//   solaris::MockMeshComm node(bus, 0xA001), gateway(bus, 0xB001, gw_cfg);
//   node.send(frame);
//   bus.advance(100);  // moves the fake clock, delivers due packets, runs loop()
//
// Every packet reaches every other node, like one LoRa channel where everyone
// hears everyone. setDropFilter() loses packets on purpose.
#pragma once

#include <functional>
#include <map>
#include <vector>

#include "solaris/mesh_comm.h"

namespace solaris {

class MockMeshComm;

class MockMeshBus {
 public:
  // Return true to drop a packet travelling from -> to.
  typedef std::function<bool(uint32_t from, uint32_t to, const uint8_t* data, size_t len)> DropFilter;

  MockMeshBus() : now_ms_(0), rng_(12345), packets_on_air_(0), unix_time_(0) {}

  void setDropFilter(DropFilter f) { drop_ = f; }
  uint32_t now() const { return now_ms_; }
  void setUnixTime(uint32_t t) { unix_time_ = t; }
  uint32_t unixTime() const { return unix_time_ == 0 ? 0 : unix_time_ + now_ms_ / 1000; }

  // Advance the clock in 1 ms steps, delivering packets and running loop().
  void advance(uint32_t ms);

  uint32_t packetsOnAir() const { return packets_on_air_; }

  // Time on air: base_ms + us_per_byte per frame byte. Default 50 ms for any frame.
  // Each node has one radio, so its frames go out one after another.
  void setAirtime(uint32_t base_ms, uint32_t us_per_byte) {
    airtime_base_ms_ = base_ms;
    airtime_us_per_byte_ = us_per_byte;
  }
  uint32_t airtimeFor(size_t len) const { return airtime_base_ms_ + (uint32_t)(airtime_us_per_byte_ * len / 1000); }

  // Deliver raw bytes to every node now, as if `from` sent them (replay tests).
  void inject(uint32_t from, const std::vector<uint8_t>& data);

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
  void deliverToAll(const InFlight& p);
  uint32_t nextRandom();

  std::vector<MockMeshComm*> nodes_;
  std::vector<InFlight> in_flight_;
  DropFilter drop_;
  uint32_t now_ms_;
  uint32_t rng_;
  uint32_t packets_on_air_;
  uint32_t airtime_base_ms_ = 50;
  uint32_t airtime_us_per_byte_ = 0;
  std::map<uint32_t, uint32_t> radio_free_at_;  // device_id -> end of its last queued frame
  uint32_t unix_time_;
};

class MockMeshComm : public MeshCommBase {
 public:
  MockMeshComm(MockMeshBus& bus, uint32_t device_id, const MeshConfig& cfg = MeshConfig());
  ~MockMeshComm();

  float rx_rssi_dbm;
  float rx_snr_db;
  uint8_t rx_hops;
  RxPath rx_path;  // what the transport reports as the path of frames we receive

  // Every transmitted frame, for assertions.
  std::vector<std::vector<uint8_t> > sent;
  // Last clock received from a Gateway ACK, 0 = none.
  uint32_t gateway_time = 0;
  // false: the scheduler is not told the airtime (the behaviour before SCRUM-27).
  bool reports_airtime = true;

 protected:
  void onGatewayTime(uint32_t unix_time) override { gateway_time = unix_time; }
  bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms) override;
  uint32_t millisNow() override { return bus_.now(); }
  uint32_t randomUpTo(uint32_t max_inclusive) override;
  uint32_t unixTimeNow() override { return bus_.unixTime(); }
  uint32_t airtimeMs(size_t len) override { return reports_airtime ? bus_.airtimeFor(len) : 0; }

 private:
  friend class MockMeshBus;
  void deliver(const uint8_t* data, size_t len) { handleIncoming(data, len, rx_rssi_dbm, rx_snr_db, rx_hops, &rx_path); }

  MockMeshBus& bus_;
};

}  // namespace solaris
