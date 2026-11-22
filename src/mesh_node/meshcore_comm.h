// MeshComm on top of MeshCore: Solaris frames travel as PAYLOAD_TYPE_GRP_DATA
// packets on one private channel, flooded through stock MeshCore repeaters.
#pragma once

#include <Mesh.h>

#include "solaris/mesh_comm.h"

namespace solaris {

class MeshCoreComm : public mesh::Mesh, public MeshCommBase {
 public:
  MeshCoreComm(mesh::Radio& radio, mesh::MillisecondClock& ms, mesh::RNG& rng, mesh::RTCClock& rtc,
               mesh::PacketManager& mgr, mesh::MeshTables& tables, uint32_t node_id,
               const ReliabilityConfig& cfg);

  // key: 16-byte channel key. Call before begin().
  void setChannelKey(const uint8_t key[16]);
  void begin();
  void loop() override;

 protected:
  // MeshCommBase transport hooks
  bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms) override;
  uint32_t millisNow() override;
  uint32_t randomUpTo(uint32_t max_inclusive) override;
  uint32_t unixTimeNow() override;

  // mesh::Mesh callbacks
  int searchChannelsByHash(const uint8_t* hash, mesh::GroupChannel channels[], int max_matches) override;
  void onGroupDataRecv(mesh::Packet* packet, uint8_t type, const mesh::GroupChannel& channel, uint8_t* data,
                       size_t len) override;

 private:
  mesh::Radio& radio_;
  mesh::GroupChannel channel_;
};

}  // namespace solaris
