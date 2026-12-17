#include "solaris/meshcore_comm.h"

#include <Arduino.h>
#include <Utils.h>
#include <helpers/AdvertDataHelpers.h>
#include <string.h>

namespace solaris {

// RTC values before this mean "clock never set" (the PCF8563 boots at 2000-01-01).
static const uint32_t kMinValidUnixTime = 1700000000;

MeshCoreComm::MeshCoreComm(mesh::Radio& radio, mesh::MillisecondClock& ms, mesh::RNG& rng, mesh::RTCClock& rtc,
                           mesh::PacketManager& mgr, mesh::MeshTables& tables, uint32_t device_id,
                           const MeshConfig& cfg)
    : mesh::Mesh(radio, ms, rng, rtc, mgr, tables),
      MeshCommBase(device_id, cfg),
      epoch_saver(0),
      radio_(radio),
      forwarding_(false),
      max_hops_(0),
      neighbors_(device_id) {
  memset(&channel_, 0, sizeof(channel_));
  memset(&relay_stats_, 0, sizeof(relay_stats_));
}

void MeshCoreComm::setForwarding(bool enabled, uint8_t max_hops) {
  forwarding_ = enabled;
  max_hops_ = max_hops;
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

// The frame as transmit() sends it: a flood GRP_DATA packet with no path yet. Header
// and path length (2), channel hash (1), MAC (2), then the 3-byte data header and the
// frame, AES-encrypted in 16-byte blocks.
uint32_t MeshCoreComm::airtimeMs(size_t len) {
  size_t cipher = ((3 + len + 15) / 16) * 16;
  return radio_.getEstAirtimeFor((int)(2 + 1 + 2 + cipher));
}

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

// MeshCore asks this before it forwards a packet: flood packets in
// routeRecvPacket() after its own duplicate check, direct ones when our hash is
// the next hop. Each flood packet reaches here once, so the drop count is exact.
bool MeshCoreComm::allowPacketForward(const mesh::Packet* packet) {
  if (!forwarding_) return false;
  if (packet->isRouteFlood() && packet->getPathHashCount() >= max_hops_) {
    relay_stats_.dropped_hop_limit++;
    return false;
  }
  return true;
}

// The hold only orders forwarding between relays. On a Node or the Gateway board it
// cost the most exactly where the link is weakest (13.12: answers 1-5 s late, all
// at the edge of range, hops 0):
//  - the Gateway ACKed a weak uplink seconds late, after the Node's ack_hold_ms
//    (3 s from the end of the frame) had run out, so the late ACK and the Node's
//    next frame were on the air together and one of them was lost;
//  - onGroupDataRecv() reads the radio's *last* RSSI, which after a hold may belong
//    to a later packet.
int MeshCoreComm::calcRxDelay(float score, uint32_t air_time) const {
  return forwarding_ ? mesh::Mesh::calcRxDelay(score, air_time) : 0;
}

// Every retransmit action MeshCore returns is a forward: our own packets go
// out through sendFlood() and never come back here (they are marked as seen).
mesh::DispatcherAction MeshCoreComm::onRecvPacket(mesh::Packet* pkt) {
  bool flood = pkt->isRouteFlood();
  mesh::DispatcherAction action = mesh::Mesh::onRecvPacket(pkt);
  if (action != ACTION_RELEASE && action != ACTION_MANUAL_HOLD) {
    if (flood) {
      relay_stats_.forwarded_flood++;
    } else {
      relay_stats_.forwarded_direct++;
    }
    if (forward_handler_) forward_handler_(*pkt, flood);
  }
  return action;
}

int MeshCoreComm::searchChannelsByHash(const uint8_t* hash, mesh::GroupChannel channels[], int max_matches) {
  if (max_matches < 1 || hash[0] != channel_.hash[0]) return 0;
  channels[0] = channel_;
  return 1;
}

void MeshCoreComm::onGroupDataRecv(mesh::Packet* packet, uint8_t type, const mesh::GroupChannel&, uint8_t* data,
                                   size_t len) {
  if (type == PAYLOAD_TYPE_GRP_TXT) {
    ChannelText msg;
    if (text_handler_ && parseChannelText(data, len, msg)) text_handler_(msg, rxInfoFor(packet));
    return;
  }
  if (type != PAYLOAD_TYPE_GRP_DATA || len < 3) return;
  uint16_t data_type = (uint16_t)data[0] | ((uint16_t)data[1] << 8);
  if (data_type != proto::kMeshCoreDataType) return;  // another app on the same channel
  size_t frame_len = data[2];
  if (frame_len > len - 3) return;  // decrypted data is padded to 16 bytes; never read past it
  RxInfo info = rxInfoFor(packet);
  neighbors_.note(&data[3], frame_len, info.hops, info.rssi_dbm, info.snr_db, millis());
  handleIncoming(&data[3], frame_len, info.rssi_dbm, info.snr_db, info.hops, &info.path);
}

// RSSI is the radio's last one, so it belongs to this packet only because nothing
// (but a relay) holds packets before handling them, see calcRxDelay().
RxInfo MeshCoreComm::rxInfoFor(const mesh::Packet* packet) {
  RxInfo info;
  bool flood = packet->isRouteFlood();
  info.rssi_dbm = radio_.getLastRSSI();
  info.snr_db = packet->getSNR();
  info.hops = flood ? packet->getPathHashCount() : 0;
  info.rx_millis = millis();
  info.rx_unix = unixTimeNow();
  if (flood) info.path.set(packet->path, packet->getPathHashSize(), packet->getPathHashCount());
  return info;
}

bool MeshCoreComm::sendChannelText(const char* sender, const char* text) {
  uint8_t buf[5 + ChannelText::kMaxText];
  uint32_t ts = getRTCClock()->getCurrentTime();
  size_t len = buildChannelText(ts, sender, text, buf, sizeof(buf));
  if (len == 0) return false;
  mesh::Packet* pkt = createGroupDatagram(PAYLOAD_TYPE_GRP_TXT, channel_, buf, len);
  if (pkt == NULL) return false;
  sendFlood(pkt);
  return true;
}

bool MeshCoreComm::sendAdvert(uint8_t type, const char* name) {
  uint8_t app_data[MAX_ADVERT_DATA_SIZE];
  AdvertDataBuilder builder(type, name);
  uint8_t len = builder.encodeTo(app_data);
  mesh::Packet* pkt = createAdvert(self_id, app_data, len);
  if (pkt == NULL) return false;
  sendFlood(pkt);
  return true;
}

void MeshCoreComm::onAdvertRecv(mesh::Packet* packet, const mesh::Identity& id, uint32_t timestamp,
                                const uint8_t* app_data, size_t app_data_len) {
  if (!advert_handler_) return;
  AdvertDataParser parser(app_data, (uint8_t)app_data_len);
  if (!parser.isValid()) return;
  AdvertInfo a;
  memcpy(a.pub_key, id.pub_key, PUB_KEY_SIZE);
  a.timestamp = timestamp;
  a.type = parser.getType();
  memset(a.name, 0, sizeof(a.name));
  if (parser.hasName()) strncpy(a.name, parser.getName(), sizeof(a.name) - 1);
  a.has_location = parser.hasLatLon();
  a.lat = a.has_location ? parser.getLat() : 0;
  a.lon = a.has_location ? parser.getLon() : 0;
  advert_handler_(a, rxInfoFor(packet));
}

}  // namespace solaris
