// Mesh Comm API: the only interface Edge (Oshri) and Gateway (Yair) code uses to
// send and receive Solaris frames. Contract:
// specs/001-sensor-mesh-network/contracts/mesh-comm-api.md.
//
// MeshCore provides routing, packet de-duplication and encryption. This layer adds
// what Solaris needs on top: msg_id/epoch/seq handling, ACK + retries per message
// class, the replay window (contract rule 3), duplicate/missing/late counters
// (constitution VI) and receive timestamps.
#pragma once

#include <functional>
#include <stddef.h>
#include <stdint.h>

#include "solaris/frame.h"
#include "solaris/replay_window.h"

namespace solaris {

enum Role {
  ROLE_NODE,     // Edge (or relay): sends uplinks, accepts Gateway->node frames addressed to it
  ROLE_GATEWAY,  // accepts uplinks from every node, ACKs them, sends commands
};

// RxInfo::hops when the path length is not known: a direct-routed packet
// arrives with an empty path, and the sender's route length was never seen.
const uint8_t kHopsUnknown = 0xFF;

struct RxInfo {
  float rssi_dbm;
  float snr_db;
  uint8_t hops;         // relays the packet passed, 0 = heard from the sender, or kHopsUnknown
  uint32_t rx_millis;   // local receive time (constitution VI)
  uint32_t rx_unix;     // 0 if this node has no valid clock
};

// What the transport learns about each transmission.
struct TxInfo {
  uint16_t msg_id;   // the same on every retry of a message
  uint8_t msg_type;
  bool ack_req;      // the sender waits for an ACK
  uint8_t attempt;   // 0 = first transmission, 1.. = retries
};

struct SendOptions {
  int8_t ack;       // -1 = per ack_policy, 0 = no, 1 = yes
  int8_t priority;  // -1 = contract default for the type, else 0..3 (0 = highest)
  SendOptions() : ack(-1), priority(-1) {}
  static SendOptions defaults() { return SendOptions(); }
  static SendOptions reliable() { SendOptions o; o.ack = 1; return o; }
  // Threshold crossed: highest priority and ACK, per the contract's message table.
  static SendOptions alert() { SendOptions o; o.ack = 1; o.priority = 0; return o; }
};

struct LinkStats {
  uint32_t tx_frames;          // first transmissions
  uint32_t tx_retries;
  uint32_t tx_errors;          // refused by the transport or the auth hook
  uint32_t rx_frames;          // delivered to the application
  uint32_t rx_duplicates;      // same (epoch, seq), or a retry of a msg_id already delivered
  uint32_t rx_missing;         // seq gaps within an epoch
  uint32_t rx_late;            // older (epoch, seq): replay or reordering, dropped
  uint32_t rx_malformed;       // failed decode()
  uint32_t rx_auth_fail;       // auth frame that verifyAuthTag() rejected
  uint32_t rx_not_for_me;
  uint32_t acks_sent;
  uint32_t acks_received;
  uint32_t delivered;          // ACKed sends
  uint32_t delivery_failures;  // retry_limit reached without an ACK
  float last_rssi_dbm;
  float last_snr_db;
  uint8_t last_hops;
};

struct MeshConfig {
  Role role;
  uint16_t ack_policy;      // bit n: ACK msg_type n by default (CONFIG_ACK_POLICY)
  uint8_t retry_limit;      // retries after the first attempt (CONFIG_RETRY_LIMIT)
  uint32_t ack_timeout_ms;  // wait before retry 1; doubles per retry, capped at 4x
  uint32_t max_jitter_ms;   // random spread for priority 2-3 sends and every retry
  MeshConfig()
      : role(ROLE_NODE),
        ack_policy(proto::defaultAckPolicy()),
        retry_limit(3),
        ack_timeout_ms(10000),
        max_jitter_ms(2000) {}
};

class MeshComm {
 public:
  typedef std::function<void(const proto::Frame&, const RxInfo&)> ReceiveHandler;
  typedef std::function<void(uint32_t device_id, uint16_t msg_id, bool delivered)> DeliveryHandler;

  virtual ~MeshComm() {}

  virtual uint32_t deviceId() const = 0;

  // Fills ver_flags, msg_id, epoch, seq, timestamp (and, for a node, device_id,
  // status, battery_mv, fw_ver), then sends. A Gateway sets header.device_id to
  // the target node. Returns the msg_id, or a negative proto::Result.
  virtual int32_t send(proto::Frame& frame, const SendOptions& opts = SendOptions()) = 0;

  virtual void onReceive(ReceiveHandler handler) = 0;
  virtual void onDelivery(DeliveryHandler handler) = 0;
  virtual void loop() = 0;
  virtual const LinkStats& stats() const = 0;
};

class MeshCommBase : public MeshComm {
 public:
  MeshCommBase(uint32_t device_id, const MeshConfig& cfg);

  uint32_t deviceId() const override { return device_id_; }
  int32_t send(proto::Frame& frame, const SendOptions& opts = SendOptions()) override;
  void onReceive(ReceiveHandler handler) override { rx_handler_ = handler; }
  void onDelivery(DeliveryHandler handler) override { delivery_handler_ = handler; }
  void loop() override;
  const LinkStats& stats() const override { return stats_; }

  // Node state copied into every header this node sends (Edge power/diagnostics).
  void setNodeState(uint8_t status, uint16_t battery_mv);
  void setFirmwareVersion(uint8_t major, uint8_t minor, uint8_t patch);
  // Restore counters after a reboot or deep sleep (Edge sequence manager, T028).
  void setSequence(uint16_t epoch, uint16_t seq);
  uint16_t epoch() const { return epoch_; }
  uint16_t nextSeq() const { return seq_; }

  size_t pendingCount() const;
  MeshConfig& config() { return cfg_; }

  static const size_t kMaxPending = 8;
  static const size_t kRecentMsgIds = 32;

 protected:
  // ---- transport (MeshCoreComm, MockMeshComm) ----
  virtual bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms, const TxInfo& info) = 0;
  virtual uint32_t millisNow() = 0;
  virtual uint32_t randomUpTo(uint32_t max_inclusive) = 0;
  virtual uint32_t unixTimeNow() { return 0; }

  // ---- security hooks (Gateway & Security layer, T018/T076) ----
  // Fill the 8-byte tag over bytes [0, len). Default: no key, auth frames can't be sent.
  virtual bool computeAuthTag(const uint8_t* data, size_t len, uint8_t tag[proto::kAuthTagSize]) {
    (void)data; (void)len; (void)tag;
    return false;
  }
  // Default: auth frames are rejected until the security layer provides keys.
  virtual bool verifyAuthTag(const uint8_t* data, size_t len, const uint8_t tag[proto::kAuthTagSize]) {
    (void)data; (void)len; (void)tag;
    return false;
  }

  // ---- Gateway command queue hook (T087) ----
  // Called when the Gateway ACKs an uplink: write a queued COMMAND/CONFIG_UPDATE
  // frame for that node into `out` and return its length (0 = nothing queued).
  virtual size_t takeQueuedDownlink(uint32_t device_id, uint8_t* out, size_t cap) {
    (void)device_id; (void)out; (void)cap;
    return 0;
  }

  // ---- routing hooks (MeshCoreComm direct routing, T040) ----
  // Asked by send() for a frame that would go without an ACK, and only when a
  // pending slot is free. True asks for an ACK anyway, to check or find a route.
  // An explicit SendOptions::ack of 0 is never overridden.
  virtual bool transportWantsAck(uint8_t msg_type) {
    (void)msg_type;
    return false;
  }
  // A send's ACK did not arrive in time: before each retry, and before giving up.
  virtual void onAckTimeout(uint16_t msg_id) { (void)msg_id; }

  // Called when seq wraps and epoch advances, so the app can persist it.
  virtual void onEpochAdvanced(uint16_t new_epoch) { (void)new_epoch; }

  // Node only: an ACK from the Gateway carried its clock (research R6).
  virtual void onGatewayTime(uint32_t unix_time) { (void)unix_time; }

  // Transport calls this for every Solaris frame that arrives.
  void handleIncoming(const uint8_t* data, size_t len, float rssi_dbm, float snr_db, uint8_t hops);

 private:
  struct Pending {
    bool used;
    uint8_t attempt;
    uint32_t next_at;
    proto::Frame frame;  // re-encoded per attempt with a fresh seq
  };
  struct RecentMsg {
    bool used;
    uint32_t key;
    uint16_t msg_id;
  };

  int encodeForWire(proto::Frame& frame, uint8_t* out);
  Pending* freeSlot();
  bool acceptsFromRole(const proto::Header& h) const;
  uint32_t replayKey(const proto::Header& h) const;
  bool checkAndRecordMsgId(uint32_t key, uint16_t msg_id);
  void sendAckFor(const proto::Header& original);
  void handleAck(const proto::Frame& f);
  void deliver(const proto::Frame& f, float rssi_dbm, float snr_db, uint8_t hops);
  void deliverEmbedded(const uint8_t* data, size_t len, float rssi_dbm, float snr_db, uint8_t hops);
  uint32_t retryDelay(uint8_t attempt);
  uint16_t takeSeq();

  uint32_t device_id_;
  MeshConfig cfg_;
  ReceiveHandler rx_handler_;
  DeliveryHandler delivery_handler_;
  LinkStats stats_;
  Pending pending_[kMaxPending];
  RecentMsg recent_[kRecentMsgIds];
  size_t recent_next_;
  proto::ReplayWindow replay_;
  uint16_t next_msg_id_;
  bool msg_id_initialized_;
  uint16_t epoch_;
  uint16_t seq_;
  uint8_t status_;
  uint16_t battery_mv_;
  uint8_t fw_ver_[3];
};

}  // namespace solaris
