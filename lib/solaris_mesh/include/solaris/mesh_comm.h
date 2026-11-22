// Mesh Comm API: the one interface the rest of the firmware uses to talk to
// the mesh. Edge-node code (Oshri) and the gateway (Yair) depend only on this
// header, so they can develop against MockMeshComm before radios are ready.
//
// What MeshCore already gives us, per packet: flood routing through
// repeaters, packet-level de-duplication, AES-128 + MAC with the channel key.
// What MeshCore does NOT give group/channel packets, and this layer adds:
// end-to-end ACK, retries with backoff, de-duplication of our own retries,
// per-node sequence numbers, optional message expiry, and link statistics.
#pragma once

#include <functional>
#include <stddef.h>
#include <stdint.h>

#include "solaris/protocol.h"

namespace solaris {

struct RxInfo {
  float rssi_dbm;
  float snr_db;
  uint8_t hops;  // repeaters the packet passed through, 0 = direct
};

struct SendOptions {
  bool ack;            // ask the receiver to ACK, retry until it does
  bool high_priority;  // send now, skip the random spreading delay
  SendOptions() : ack(false), high_priority(false) {}
  static SendOptions reliable() { SendOptions o; o.ack = true; return o; }
  static SendOptions urgent() { SendOptions o; o.ack = true; o.high_priority = true; return o; }
};

struct LinkStats {
  uint32_t tx_frames;          // first transmissions
  uint32_t tx_retries;         // extra attempts
  uint32_t tx_errors;          // transport refused the packet
  uint32_t rx_frames;          // delivered to the application
  uint32_t rx_duplicates;      // dropped, already seen (src, seq)
  uint32_t rx_invalid;         // failed to decode
  uint32_t rx_not_for_me;      // valid but addressed to another node
  uint32_t rx_expired;         // older than max_age_s
  uint32_t acks_sent;
  uint32_t acks_received;
  uint32_t delivered;          // reliable sends that got their ACK
  uint32_t delivery_failures;  // reliable sends that ran out of retries
  float last_rssi_dbm;
  float last_snr_db;
  uint8_t last_hops;
};

struct ReliabilityConfig {
  uint32_t ack_timeout_ms;  // wait before the first retry; doubles per retry
  uint8_t max_retries;      // retries after the first attempt (max 3)
  uint32_t max_jitter_ms;   // random spread for routine sends and retries
  uint32_t max_age_s;       // drop frames older than this, 0 = never
  bool accept_gateway_dest; // this node answers for kDestGateway
  bool promiscuous;         // deliver frames for any destination (no ACKs)
  ReliabilityConfig()
      : ack_timeout_ms(10000),
        max_retries(3),
        max_jitter_ms(2000),
        max_age_s(0),
        accept_gateway_dest(false),
        promiscuous(false) {}
};

class MeshComm {
 public:
  typedef std::function<void(const proto::Frame&, const RxInfo&)> ReceiveHandler;
  typedef std::function<void(uint16_t seq, bool delivered)> DeliveryHandler;

  virtual ~MeshComm() {}

  virtual uint32_t nodeId() const = 0;

  // Fills in src_id, seq, flags and timestamp, then sends. Returns the seq
  // used (0..65535), or a negative value if the frame could not be sent.
  virtual int32_t send(proto::Frame& frame, const SendOptions& opts = SendOptions()) = 0;

  virtual void onReceive(ReceiveHandler handler) = 0;

  // Called once per reliable send: delivered=true when the ACK arrives,
  // false when retries run out.
  virtual void onDelivery(DeliveryHandler handler) = 0;

  // Call from the main loop, as often as possible.
  virtual void loop() = 0;

  virtual const LinkStats& stats() const = 0;
};

// Transport-independent implementation of the reliability rules. Subclasses
// provide the radio (MeshCoreComm) or an in-memory bus (MockMeshComm).
class MeshCommBase : public MeshComm {
 public:
  MeshCommBase(uint32_t node_id, const ReliabilityConfig& cfg);

  uint32_t nodeId() const override { return node_id_; }
  int32_t send(proto::Frame& frame, const SendOptions& opts = SendOptions()) override;
  void onReceive(ReceiveHandler handler) override { rx_handler_ = handler; }
  void onDelivery(DeliveryHandler handler) override { delivery_handler_ = handler; }
  void loop() override;
  const LinkStats& stats() const override { return stats_; }

  size_t pendingCount() const;
  ReliabilityConfig& config() { return cfg_; }

  static const size_t kMaxPending = 8;
  static const size_t kSeenSize = 32;

 protected:
  // Hand an encoded frame to the radio, optionally after delay_ms.
  virtual bool transmit(const uint8_t* data, size_t len, uint32_t delay_ms) = 0;
  virtual uint32_t millisNow() = 0;
  virtual uint32_t randomUpTo(uint32_t max_inclusive) = 0;
  // Unix seconds, 0 if the node has no valid clock.
  virtual uint32_t unixTimeNow() { return 0; }

  // Subclasses call this for every Solaris frame that arrives.
  void handleIncoming(const uint8_t* data, size_t len, const RxInfo& info);

 private:
  struct Pending {
    bool used;
    uint8_t attempt;
    uint16_t seq;
    uint32_t next_at;
    uint8_t len;
    uint8_t data[proto::kMaxFrameSize];
  };
  struct Seen {
    bool used;
    uint32_t src;
    uint16_t seq;
  };

  bool isForMe(const proto::Header& h) const;
  bool checkAndRecordSeen(uint32_t src, uint16_t seq);
  void sendAck(const proto::Header& original);
  void handleAck(const proto::Frame& f);
  uint32_t retryDelay(uint8_t attempt);
  uint16_t nextSeq();

  uint32_t node_id_;
  ReliabilityConfig cfg_;
  ReceiveHandler rx_handler_;
  DeliveryHandler delivery_handler_;
  LinkStats stats_;
  Pending pending_[kMaxPending];
  Seen seen_[kSeenSize];
  size_t seen_next_;
  bool seq_initialized_;
  uint16_t seq_;
};

}  // namespace solaris
