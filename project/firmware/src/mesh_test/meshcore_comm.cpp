#include "meshcore_comm.h"

#include <Arduino.h>
#include <Utils.h>
#include <string.h>

namespace solaris {

// RTC values before this mean "clock never set" (the PCF8563 boots at 2000-01-01).
static const uint32_t kMinValidUnixTime = 1700000000;

MeshCoreComm::MeshCoreComm(mesh::Radio& radio, mesh::MillisecondClock& ms, mesh::RNG& rng, mesh::RTCClock& rtc,
                           mesh::PacketManager& mgr, mesh::MeshTables& tables, uint32_t device_id,
                           const MeshConfig& cfg)
    : mesh::Mesh(radio, ms, rng, rtc, mgr, tables), MeshCommBase(device_id, cfg), epoch_saver(0), radio_(radio) {
  memset(&channel_, 0, sizeof(channel_));
}

void MeshCoreComm::setChannelKey(const uint8_t key[16]) {
  // Same derivation as MeshCore's BaseChatMesh::addChannel: the 16-byte key in a
  // zero-padded 32-byte secret, channel hash = first byte of SHA-256(key).
  memset(channel_.secret, 0, sizeof(channel_.secret));
  memcpy(channel_.secret, key, 16);
  mesh::Utils::sha256(channel_.hash, sizeof(channel_.hash), channel_.secret, 16);
}

void MeshCoreComm::begin() { mesh::Mesh::begin(); }

void MeshCoreComm::loop() {
  mesh::Mesh::loop();
  MeshCommBase::loop();
}

bool MeshCoreComm::transmit(const uint8_t* data, size_t len, uint32_t delay_ms) {
  if (len > proto::kMaxFrameSize) return false;
  // GRP_DATA layout shared by MeshCore apps: data_type (u16 LE), length, data.
  uint8_t buf[3 + proto::kMaxFrameSize];
  buf[0] = (uint8_t)(proto::kMeshCoreDataType & 0xFF);
  buf[1] = (uint8_t)(proto::kMeshCoreDataType >> 8);
  buf[2] = (uint8_t)len;
  memcpy(&buf[3], data, len);

  mesh::Packet* pkt = createGroupDatagram(PAYLOAD_TYPE_GRP_DATA, channel_, buf, 3 + len);
  if (pkt == NULL) return false;  // packet pool exhausted
  sendFlood(pkt, delay_ms);
  return true;
}

uint32_t MeshCoreComm::millisNow() { return millis(); }

uint32_t MeshCoreComm::randomUpTo(uint32_t max_inclusive) {
  if (max_inclusive == 0) return 0;
  return (uint32_t)random(0, (long)max_inclusive + 1);
}

uint32_t MeshCoreComm::unixTimeNow() {
  uint32_t t = getRTCClock()->getCurrentTime();
  return t >= kMinValidUnixTime ? t : 0;
}

void MeshCoreComm::onEpochAdvanced(uint16_t new_epoch) {
  if (epoch_saver) epoch_saver(new_epoch);
}

void MeshCoreComm::onGatewayTime(uint32_t unix_time) {
  if (unix_time >= kMinValidUnixTime) getRTCClock()->setCurrentTime(unix_time);
}

int MeshCoreComm::searchChannelsByHash(const uint8_t* hash, mesh::GroupChannel channels[], int max_matches) {
  if (max_matches < 1 || hash[0] != channel_.hash[0]) return 0;
  channels[0] = channel_;
  return 1;
}

void MeshCoreComm::onGroupDataRecv(mesh::Packet* packet, uint8_t type, const mesh::GroupChannel&, uint8_t* data,
                                   size_t len) {
  if (type != PAYLOAD_TYPE_GRP_DATA || len < 3) return;
  uint16_t data_type = (uint16_t)data[0] | ((uint16_t)data[1] << 8);
  if (data_type != proto::kMeshCoreDataType) return;  // another app on the same channel
  size_t frame_len = data[2];
  if (frame_len > len - 3) return;  // decrypted data is padded to 16 bytes; never read past it
  uint8_t hops = packet->isRouteFlood() ? packet->getPathHashCount() : 0;
  handleIncoming(&data[3], frame_len, radio_.getLastRSSI(), packet->getSNR(), hops);
}

}  // namespace solaris
