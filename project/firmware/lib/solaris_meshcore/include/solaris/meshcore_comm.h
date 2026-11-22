// MeshComm over MeshCore, for every T-Beam firmware (test node/sink, relay,
// later Edge and Gateway). Solaris frames travel as PAYLOAD_TYPE_GRP_DATA on one
// private channel. By default they flood. With setDirectRouting() a node sends
// along the path learned from the Gateway's floods instead (T040), and floods
// again when that path stops working. Per-node peer datagrams (research R2/R4)
// wait for onboarding; see the contract's open questions.
//
// Forwarding is off by default: an Edge must not forward (data-model FR-008).
// The relay firmware turns it on with setForwarding().
#pragma once

#include <Mesh.h>

#include <functional>

#include "solaris/mesh_comm.h"
#include "solaris/neighbor_table.h"
#include "solaris/routing.h"
#include "solaris/tx_times.h"

namespace solaris {

// What a relay did with other devices' packets.
struct RelayStats {
  uint32_t forwarded_flood;    // flood packets sent on, with our hash added to the path
  uint32_t forwarded_direct;   // direct-routed packets where we were the next hop
  uint32_t dropped_hop_limit;  // flood packets that already had max_hops relays in their path
};

class MeshCoreComm : public mesh::Mesh, public MeshCommBase {
 public:
  MeshCoreComm(mesh::Radio& radio, mesh::MillisecondClock& ms, mesh::RNG& rng, mesh::RTCClock& rtc,
               mesh::PacketManager& mgr, mesh::MeshTables& tables, uint32_t device_id, const MeshConfig& cfg);

  // 16-byte channel key. Call before begin().
  void setChannelKey(const uint8_t key[16]);
  void begin();
  void loop() override;

  // Relay mode: forward every MeshCore packet we hear (ours and other apps'),
  // flood packets only while fewer than max_hops relays carried them
  // (NodeConfiguration.ttl_hops, 1..16).
  void setForwarding(bool enabled, uint8_t max_hops);
  const RelayStats& relayStats() const { return relay_stats_; }
  // Called after each packet we forward, with our hash already in its path.
  void onForward(std::function<void(const mesh::Packet& pkt, bool flood)> handler) { forward_handler_ = handler; }

  // Devices heard directly and the link to the Gateway (NETWORK_STATUS).
  const NeighborTable& neighbors() const { return neighbors_; }

  // Direct routing to the Gateway, for nodes (T040). Off by default. A Gateway
  // keeps answering by flood, and those floods are what teach nodes their path.
  void setDirectRouting(bool enabled, const RouteTable::Config& cfg = RouteTable::Config());
  bool directRouting() const { return direct_routing_; }
  const RouteTable& route() const { return route_; }
  // Use a path saved earlier (NVS or RTC memory). Its first send checks it.
  bool restoreRoute(const RouteTable::Snapshot& snap);
  // Called when a different path is learned, so the app can save it.
  void (*route_saver)(const RouteTable::Snapshot& snap);

  // When the last transmission of an ACKed send finished on air, and which try
  // it was. In onDelivery(), millis() minus this is the round trip to the ACK.
  bool lastSentAt(uint16_t msg_id, uint32_t& at_ms, uint8_t& attempt) const {
    return tx_times_.lastSent(msg_id, at_ms, attempt);
  }

  // Persists the boot counter when seq wraps (set by main.cpp).
  void (*epoch_saver)(uint16_t epoch);

 protected:
  bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms, const TxInfo& info) override;
  bool transportWantsAck(uint8_t msg_type) override;
  void onAckTimeout(uint16_t msg_id) override;
  uint32_t millisNow() override;
  uint32_t randomUpTo(uint32_t max_inclusive) override;
  uint32_t unixTimeNow() override;
  void onEpochAdvanced(uint16_t new_epoch) override;
  void onGatewayTime(uint32_t unix_time) override;

  mesh::DispatcherAction onRecvPacket(mesh::Packet* pkt) override;
  bool allowPacketForward(const mesh::Packet* packet) override;
  void logTx(mesh::Packet* packet, int len) override;
  void logTxFail(mesh::Packet* packet, int len) override;
  int searchChannelsByHash(const uint8_t* hash, mesh::GroupChannel channels[], int max_matches) override;
  void onGroupDataRecv(mesh::Packet* packet, uint8_t type, const mesh::GroupChannel& channel, uint8_t* data,
                       size_t len) override;

 private:
  mesh::Radio& radio_;
  mesh::GroupChannel channel_;
  bool forwarding_;
  uint8_t max_hops_;
  RelayStats relay_stats_;
  std::function<void(const mesh::Packet&, bool)> forward_handler_;
  NeighborTable neighbors_;
  bool direct_routing_;
  RouteTable route_;
  HopTable hop_table_;  // Gateway: hop count of each node's last flood
  TxTimeTable tx_times_;
};

}  // namespace solaris
