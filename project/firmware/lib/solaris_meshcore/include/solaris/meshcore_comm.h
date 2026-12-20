// MeshComm over MeshCore, for every T-Beam firmware (test node/sink, relay,
// later Edge and Gateway). Phase B transport: Solaris frames travel as
// PAYLOAD_TYPE_GRP_DATA on one private channel, by flood. Phase C moves to
// per-node peer datagrams with direct routing (research R2/R4) once onboarding
// exists; see the contract's open questions.
//
// Forwarding is off by default: an Edge must not forward (data-model FR-008).
// The relay firmware turns it on with setForwarding().
#pragma once

#include <Mesh.h>

#include <functional>

#include "solaris/channel_text.h"
#include "solaris/mesh_comm.h"
#include "solaris/neighbor_table.h"

namespace solaris {

// What a relay did with other devices' packets.
struct RelayStats {
  uint32_t forwarded_flood;    // flood packets sent on, with our hash added to the path
  uint32_t forwarded_direct;   // direct-routed packets where we were the next hop
  uint32_t dropped_hop_limit;  // flood packets that already had max_hops relays in their path
};

// A MeshCore advert we heard (SCRUM-81): a device's public key, signed. Its first
// byte is the hash that device leaves in the path of every flood it forwards.
struct AdvertInfo {
  uint8_t pub_key[PUB_KEY_SIZE];
  uint32_t timestamp;  // sender's clock
  uint8_t type;        // ADV_TYPE_*: 1 chat (a phone), 2 repeater, 3 room, 4 sensor
  char name[MAX_ADVERT_DATA_SIZE];
  bool has_location;
  double lat, lon;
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

  // ---- text and adverts (SCRUM-81) ----
  // Plain MeshCore channel text on the Solaris channel, from us or any MeshCore app.
  void onChannelText(std::function<void(const ChannelText&, const RxInfo&)> handler) { text_handler_ = handler; }
  // Sends "<sender>: <text>" to the channel by flood. False if the pool is empty or
  // the sender is empty.
  bool sendChannelText(const char* sender, const char* text);
  // Every valid advert we hear (relays, sensors, phones).
  void onAdvert(std::function<void(const AdvertInfo&, const RxInfo&)> handler) { advert_handler_ = handler; }
  // Announces self_id by flood: type ADV_TYPE_*, name up to 31 characters.
  bool sendAdvert(uint8_t type, const char* name);

  // Devices heard directly and the link to the Gateway (NETWORK_STATUS).
  const NeighborTable& neighbors() const { return neighbors_; }

  // Persists the boot counter when seq wraps (set by main.cpp).
  void (*epoch_saver)(uint16_t epoch);

 protected:
  bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms) override;
  uint32_t millisNow() override;
  uint32_t randomUpTo(uint32_t max_inclusive) override;
  uint32_t unixTimeNow() override;
  uint32_t airtimeMs(size_t len) override;
  void onEpochAdvanced(uint16_t new_epoch) override;
  void onGatewayTime(uint32_t unix_time) override;

  mesh::DispatcherAction onRecvPacket(mesh::Packet* pkt) override;
  bool allowPacketForward(const mesh::Packet* packet) override;
  // MeshCore holds every weak flood packet before handling it, (10^(0.85-score)-1) x
  // its airtime (score 0..1 from SNR), so that relays with a better link forward
  // first. Up to ~6x airtime at the SNR limit: ~6 s for a 980 ms SENSOR_DATA. Only a
  // relay forwards, so only a relay keeps it; everyone else handles packets at once.
  int calcRxDelay(float score, uint32_t air_time) const override;
  int searchChannelsByHash(const uint8_t* hash, mesh::GroupChannel channels[], int max_matches) override;
  void onGroupDataRecv(mesh::Packet* packet, uint8_t type, const mesh::GroupChannel& channel, uint8_t* data,
                       size_t len) override;
  void onAdvertRecv(mesh::Packet* packet, const mesh::Identity& id, uint32_t timestamp, const uint8_t* app_data,
                    size_t app_data_len) override;

 private:
  mesh::Radio& radio_;
  mesh::GroupChannel channel_;
  bool forwarding_;
  uint8_t max_hops_;
  RelayStats relay_stats_;
  std::function<void(const mesh::Packet&, bool)> forward_handler_;
  NeighborTable neighbors_;
  std::function<void(const ChannelText&, const RxInfo&)> text_handler_;
  std::function<void(const AdvertInfo&, const RxInfo&)> advert_handler_;

  RxInfo rxInfoFor(const mesh::Packet* packet);
};

}  // namespace solaris
