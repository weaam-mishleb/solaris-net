// MeshComm over MeshCore. Phase B transport: Solaris frames travel as
// PAYLOAD_TYPE_GRP_DATA on one private channel, flooded through stock MeshCore
// repeaters. Phase C moves to per-node peer datagrams with direct routing
// (research R2/R4) once onboarding exists; see the contract's open questions.
#pragma once

#include <Mesh.h>

#include "solaris/mesh_comm.h"

namespace solaris {

class MeshCoreComm : public mesh::Mesh, public MeshCommBase {
 public:
  MeshCoreComm(mesh::Radio& radio, mesh::MillisecondClock& ms, mesh::RNG& rng, mesh::RTCClock& rtc,
               mesh::PacketManager& mgr, mesh::MeshTables& tables, uint32_t device_id, const MeshConfig& cfg);

  // 16-byte channel key. Call before begin().
  void setChannelKey(const uint8_t key[16]);
  void begin();
  void loop() override;

  // Persists the boot counter when seq wraps (set by main.cpp).
  void (*epoch_saver)(uint16_t epoch);

 protected:
  bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms) override;
  uint32_t millisNow() override;
  uint32_t randomUpTo(uint32_t max_inclusive) override;
  uint32_t unixTimeNow() override;
  void onEpochAdvanced(uint16_t new_epoch) override;
  void onGatewayTime(uint32_t unix_time) override;

  int searchChannelsByHash(const uint8_t* hash, mesh::GroupChannel channels[], int max_matches) override;
  void onGroupDataRecv(mesh::Packet* packet, uint8_t type, const mesh::GroupChannel& channel, uint8_t* data,
                       size_t len) override;

 private:
  mesh::Radio& radio_;
  mesh::GroupChannel channel_;
};

}  // namespace solaris
