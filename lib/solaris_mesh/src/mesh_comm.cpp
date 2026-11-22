#include "solaris/mesh_comm.h"

#include <string.h>

namespace solaris {

using namespace proto;

namespace {
// Wrap-safe "a is at or after b" for millisecond timestamps.
inline bool reached(uint32_t now, uint32_t at) { return (int32_t)(now - at) >= 0; }

inline void setAttempt(uint8_t* encoded, uint8_t attempt) {
  // flags live at byte offset 2 of the header
  encoded[2] = (uint8_t)((encoded[2] & ~kAttemptMask) | ((attempt << kAttemptShift) & kAttemptMask));
}
}  // namespace

MeshCommBase::MeshCommBase(uint32_t node_id, const ReliabilityConfig& cfg)
    : node_id_(node_id), cfg_(cfg), seen_next_(0), seq_initialized_(false), seq_(0) {
  if (cfg_.max_retries > 3) cfg_.max_retries = 3;  // attempt field is 2 bits
  memset(&stats_, 0, sizeof(stats_));
  memset(pending_, 0, sizeof(pending_));
  memset(seen_, 0, sizeof(seen_));
}

uint16_t MeshCommBase::nextSeq() {
  if (!seq_initialized_) {
    // Random start so a rebooted node is not mistaken for duplicates of the
    // frames it sent before the reboot.
    seq_ = (uint16_t)randomUpTo(0xFFFF);
    seq_initialized_ = true;
  }
  return seq_++;
}

size_t MeshCommBase::pendingCount() const {
  size_t n = 0;
  for (size_t i = 0; i < kMaxPending; i++) n += pending_[i].used ? 1 : 0;
  return n;
}

uint32_t MeshCommBase::retryDelay(uint8_t attempt) {
  // attempt 1 waits ack_timeout, attempt 2 waits 2x, later attempts 4x
  uint8_t shift = attempt > 0 ? (uint8_t)(attempt - 1) : 0;
  if (shift > 2) shift = 2;
  uint32_t d = cfg_.ack_timeout_ms << shift;
  return d + randomUpTo(cfg_.max_jitter_ms);
}

int32_t MeshCommBase::send(Frame& frame, const SendOptions& opts) {
  Header& h = frame.header;
  h.version = kVersion;
  h.src_id = node_id_;
  h.seq = nextSeq();
  h.timestamp = unixTimeNow();
  h.flags &= ~(kFlagAckRequested | kFlagHighPriority | kAttemptMask);
  bool want_ack = opts.ack && h.msg_type != MSG_ACK && h.dst_id != kDestBroadcast;
  if (want_ack) h.flags |= kFlagAckRequested;
  if (opts.high_priority) h.flags |= kFlagHighPriority;

  uint8_t buf[kMaxFrameSize];
  int len = encode(frame, buf, sizeof(buf));
  if (len < 0) return len;

  Pending* slot = NULL;
  if (want_ack) {
    for (size_t i = 0; i < kMaxPending; i++) {
      if (!pending_[i].used) { slot = &pending_[i]; break; }
    }
    if (slot == NULL) return ERR_BUFFER_TOO_SMALL;  // too many unacknowledged sends
  }

  uint32_t delay = opts.high_priority ? 0 : randomUpTo(cfg_.max_jitter_ms);
  if (!transmit(buf, (size_t)len, delay)) {
    stats_.tx_errors++;
    return ERR_BUFFER_TOO_SMALL;
  }
  stats_.tx_frames++;

  if (slot != NULL) {
    slot->used = true;
    slot->attempt = 0;
    slot->seq = h.seq;
    slot->len = (uint8_t)len;
    memcpy(slot->data, buf, (size_t)len);
    slot->next_at = millisNow() + delay + retryDelay(1);
  }
  return h.seq;
}

void MeshCommBase::loop() {
  uint32_t now = millisNow();
  for (size_t i = 0; i < kMaxPending; i++) {
    Pending& p = pending_[i];
    if (!p.used || !reached(now, p.next_at)) continue;

    if (p.attempt >= cfg_.max_retries) {
      p.used = false;
      stats_.delivery_failures++;
      if (delivery_handler_) delivery_handler_(p.seq, false);
      continue;
    }
    p.attempt++;
    // A different attempt number changes the bytes, so MeshCore repeaters do
    // not drop the retry as a copy of the first transmission.
    setAttempt(p.data, p.attempt);
    if (transmit(p.data, p.len, 0)) {
      stats_.tx_retries++;
    } else {
      stats_.tx_errors++;
    }
    p.next_at = now + retryDelay((uint8_t)(p.attempt + 1));
  }
}

bool MeshCommBase::isForMe(const Header& h) const {
  if (h.dst_id == node_id_ || h.dst_id == kDestBroadcast) return true;
  return h.dst_id == kDestGateway && cfg_.accept_gateway_dest;
}

bool MeshCommBase::checkAndRecordSeen(uint32_t src, uint16_t seq) {
  for (size_t i = 0; i < kSeenSize; i++) {
    if (seen_[i].used && seen_[i].src == src && seen_[i].seq == seq) return true;
  }
  seen_[seen_next_].used = true;
  seen_[seen_next_].src = src;
  seen_[seen_next_].seq = seq;
  seen_next_ = (seen_next_ + 1) % kSeenSize;
  return false;
}

void MeshCommBase::sendAck(const Header& original) {
  Frame ack;
  initFrame(ack, MSG_ACK, original.src_id);
  ack.body.ack.acked_seq = original.seq;
  ack.body.ack.result = 0;
  // ACKs go out immediately so the sender's timer does not expire.
  if (send(ack, SendOptions()) >= 0) stats_.acks_sent++;
}

void MeshCommBase::handleAck(const Frame& f) {
  stats_.acks_received++;
  for (size_t i = 0; i < kMaxPending; i++) {
    Pending& p = pending_[i];
    if (p.used && p.seq == f.body.ack.acked_seq) {
      p.used = false;
      stats_.delivered++;
      if (delivery_handler_) delivery_handler_(p.seq, true);
      return;
    }
  }
  // Late or repeated ACK for something already settled: nothing to do.
}

void MeshCommBase::handleIncoming(const uint8_t* data, size_t len, const RxInfo& info) {
  Frame f;
  if (decode(data, len, f) != OK) {
    stats_.rx_invalid++;
    return;
  }
  const Header& h = f.header;
  if (h.src_id == node_id_) return;  // our own packet echoed back by a repeater

  stats_.last_rssi_dbm = info.rssi_dbm;
  stats_.last_snr_db = info.snr_db;
  stats_.last_hops = info.hops;

  bool for_me = isForMe(h);
  if (!for_me && !cfg_.promiscuous) {
    stats_.rx_not_for_me++;
    return;
  }

  if (cfg_.max_age_s > 0 && h.timestamp != 0) {
    uint32_t now_s = unixTimeNow();
    if (now_s != 0 && now_s > h.timestamp && now_s - h.timestamp > cfg_.max_age_s) {
      stats_.rx_expired++;
      return;
    }
  }

  bool duplicate = checkAndRecordSeen(h.src_id, h.seq);

  // Re-ACK duplicates: the copy means our first ACK may have been lost.
  bool ack_requested = (h.flags & kFlagAckRequested) != 0 && h.dst_id != kDestBroadcast;
  if (for_me && ack_requested) sendAck(h);

  if (duplicate) {
    stats_.rx_duplicates++;
    return;
  }

  if (h.msg_type == MSG_ACK && h.dst_id == node_id_) {
    handleAck(f);
    return;
  }

  stats_.rx_frames++;
  if (rx_handler_) rx_handler_(f, info);
}

}  // namespace solaris
