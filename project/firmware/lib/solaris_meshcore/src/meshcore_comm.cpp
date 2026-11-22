#include "solaris/meshcore_comm.h"

#include <Arduino.h>
#include <Utils.h>
#include <string.h>

namespace solaris {

// RTC values before this mean "clock never set" (the PCF8563 boots at 2000-01-01).
static const uint32_t kMinValidUnixTime = 1700000000;

MeshCoreComm::MeshCoreComm(mesh::Radio& radio, mesh::MillisecondClock& ms, mesh::RNG& rng, mesh::RTCClock& rtc,
                           mesh::PacketManager& mgr, mesh::MeshTables& tables, uint32_t device_id,
                           const MeshConfig& cfg)
    : mesh::Mesh(radio, ms, rng, rtc, mgr, tables),
      MeshCommBase(device_id, cfg),
      route_saver(0),
      epoch_saver(0),
      radio_(radio),
      forwarding_(false),
      max_hops_(0),
      neighbors_(device_id),
      direct_routing_(false) {
  memset(&channel_, 0, sizeof(channel_));
  memset(&relay_stats_, 0, sizeof(relay_stats_));
}

void MeshCoreComm::setForwarding(bool enabled, uint8_t max_hops) {
  forwarding_ = enabled;
  max_hops_ = max_hops;
}

void MeshCoreComm::setDirectRouting(bool enabled, const RouteTable::Config& cfg) {
  direct_routing_ = enabled && config().role == ROLE_NODE;
  route_ = RouteTable(cfg);
}

bool MeshCoreComm::restoreRoute(const RouteTable::Snapshot& snap) {
  return direct_routing_ && route_.restore(snap, millis());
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

bool MeshCoreComm::transmit(const uint8_t* data, size_t len, uint32_t delay_ms, const TxInfo& info) {
  if (len > proto::kMaxFrameSize) return false;
  // GRP_DATA layout shared by MeshCore apps: data_type (u16 LE), length, data.
  uint8_t buf[3 + proto::kMaxFrameSize];
  buf[0] = (uint8_t)(proto::kMeshCoreDataType & 0xFF);
  buf[1] = (uint8_t)(proto::kMeshCoreDataType >> 8);
  buf[2] = (uint8_t)len;
  memcpy(&buf[3], data, len);

  mesh::Packet* pkt = createGroupDatagram(PAYLOAD_TYPE_GRP_DATA, channel_, buf, 3 + len);
  if (pkt == NULL) return false;  // packet pool exhausted

  // Direct: only the relays on the path transmit, each removing itself from it.
  // An empty path (Gateway in range) goes out once, and no relay repeats it.
  bool direct = direct_routing_ && route_.useDirect(millis());
  if (direct) {
    sendDirect(pkt, route_.path(), route_.pathLen(), delay_ms);
  } else {
    sendFlood(pkt, delay_ms);
  }
  if (direct_routing_) route_.noteSent(info.msg_id, direct, info.ack_req);
  if (info.ack_req) tx_times_.queued(pkt, info.msg_id, info.attempt);
  return true;
}

// MeshCore's Dispatcher calls these when a packet has left the radio (or the
// radio gave up). Forwarded packets are not in the table and are ignored.
void MeshCoreComm::logTx(mesh::Packet* packet, int len) {
  (void)len;
  tx_times_.sent(packet, millis());
}

void MeshCoreComm::logTxFail(mesh::Packet* packet, int len) {
  (void)len;
  tx_times_.failed(packet);
}

bool MeshCoreComm::transportWantsAck(uint8_t msg_type) {
  (void)msg_type;
  return direct_routing_ && route_.takeProbe(millis());
}

void MeshCoreComm::onAckTimeout(uint16_t msg_id) {
  if (direct_routing_) route_.onAckTimeout(msg_id);  // the retry floods if the path failed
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
  if (type != PAYLOAD_TYPE_GRP_DATA || len < 3) return;
  uint16_t data_type = (uint16_t)data[0] | ((uint16_t)data[1] << 8);
  if (data_type != proto::kMeshCoreDataType) return;  // another app on the same channel
  size_t frame_len = data[2];
  if (frame_len > len - 3) return;  // decrypted data is padded to 16 bytes; never read past it
  const uint8_t* frame = &data[3];
  uint32_t now = millis();

  // A flood carries the relays it passed. A direct-routed packet arrives with
  // an empty path, so its hop count comes from what we know about the route.
  bool flood = packet->isRouteFlood();
  uint8_t hops = flood ? packet->getPathHashCount() : kHopsUnknown;
  uint8_t msg_type;
  uint32_t device_id;
  if (peekHeader(frame, frame_len, msg_type, device_id)) {
    bool from_gateway = !proto::isUplinkType(msg_type);
    if (config().role == ROLE_GATEWAY) {
      if (!from_gateway && flood) hop_table_.remember(device_id, hops);
      if (!from_gateway && !flood) {
        // A node that sends direct never floods while its path works, so after a
        // Gateway restart its NETWORK_STATUS (hops = its path length) is how the
        // Gateway learns the hop count again.
        if (msg_type == proto::MSG_NETWORK_STATUS) {
          proto::Frame f;
          if (proto::decode(frame, frame_len, f) == proto::OK && f.body.network.hops != kHopsUnknown) {
            hop_table_.remember(device_id, f.body.network.hops);
          }
        }
        hop_table_.lookup(device_id, hops);
      }
    } else if (from_gateway) {
      if (direct_routing_ && flood) {
        if (route_.learnFromFlood(packet->path, packet->path_len, now) && route_saver) {
          RouteTable::Snapshot snap;
          route_.save(snap);
          route_saver(snap);
        }
      } else if (direct_routing_) {
        route_.confirm(now);  // the Gateway reached us along our path
      }
      if (!flood && route_.valid()) hops = route_.hopCount();
    }
  }

  float rssi = radio_.getLastRSSI();
  neighbors_.note(frame, frame_len, hops, rssi, packet->getSNR(), now);
  handleIncoming(frame, frame_len, rssi, packet->getSNR(), hops);
}

}  // namespace solaris
