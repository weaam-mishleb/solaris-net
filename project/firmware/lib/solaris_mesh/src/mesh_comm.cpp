#include "solaris/mesh_comm.h"

#include <string.h>

namespace solaris {

using namespace proto;

namespace {
// Wrap-safe "now is at or after `at`" for millisecond timestamps.
inline bool reached(uint32_t now, uint32_t at) { return (int32_t)(now - at) >= 0; }
const uint32_t kGatewayReplayKey = 0;  // a node tracks one sender: the Gateway
}  // namespace

MeshCommBase::MeshCommBase(uint32_t device_id, const MeshConfig& cfg)
    : device_id_(device_id),
      cfg_(cfg),
      recent_next_(0),
      next_msg_id_(0),
      msg_id_initialized_(false),
      epoch_(0),
      seq_(0),
      status_(0),
      battery_mv_(0),
      sched_set_(false),
      busy_until_ms_(0),
      hold_set_(false),
      hold_until_ms_(0) {
  memset(&stats_, 0, sizeof(stats_));
  memset(pending_, 0, sizeof(pending_));
  memset(recent_, 0, sizeof(recent_));
  memset(fw_ver_, 0, sizeof(fw_ver_));
}

void MeshCommBase::setNodeState(uint8_t status, uint16_t battery_mv) {
  status_ = status;
  battery_mv_ = battery_mv;
}

void MeshCommBase::setFirmwareVersion(uint8_t major, uint8_t minor, uint8_t patch) {
  fw_ver_[0] = major;
  fw_ver_[1] = minor;
  fw_ver_[2] = patch;
}

void MeshCommBase::setSequence(uint16_t epoch, uint16_t seq) {
  epoch_ = epoch;
  seq_ = seq;
}

uint16_t MeshCommBase::takeSeq() {
  uint16_t s = seq_++;
  if (seq_ == 0) {
    // seq is per epoch and must keep growing; a wrap starts a new epoch.
    epoch_++;
    onEpochAdvanced(epoch_);
  }
  return s;
}

size_t MeshCommBase::pendingCount() const {
  size_t n = 0;
  for (size_t i = 0; i < kMaxPending; i++) n += pending_[i].used ? 1 : 0;
  return n;
}

// The longest ACK on the wire: header, acked_msg_id, result, gw_time and the auth tag.
static const size_t kAckWireLen = kHeaderSize + 2 + 1 + 4 + kAuthTagSize;
// Frame + ACK airtimes one ACK wait covers. A flood relay waits up to ~2.6x a packet's
// airtime before forwarding it (MeshCore getRetransmitDelay), so one relay costs up to
// ~4.6x (frame + ACK) and two relays ~4.6x typically: 6x covers both.
static const uint32_t kAckRoundTrips = 6;
// After a frame that asked for an ACK: the Gateway's turnaround, before the ACK's airtime.
static const uint32_t kAckTurnaroundMs = 2500;

// At SF8 / CR 4/5 this is ack_timeout_ms (10 s) for every frame size; at SF10 / CR 4/6
// it is 22 s for a short frame and 41 s for a full one.
uint32_t MeshCommBase::ackWaitMs(size_t len) {
  uint32_t by_air = kAckRoundTrips * (airtimeMs(len) + airtimeMs(kAckWireLen));
  return by_air > cfg_.ack_timeout_ms ? by_air : cfg_.ack_timeout_ms;
}

// ack_hold_ms (3 s) is set for SF8, where an ACK is ~0.5 s on air. At SF10 / CR 4/6 it
// is ~1.8 s, so the hold grows with it. 0 stays off.
uint32_t MeshCommBase::ackHoldMs() {
  if (cfg_.ack_hold_ms == 0) return 0;
  uint32_t by_air = airtimeMs(kAckWireLen) + kAckTurnaroundMs;
  return by_air > cfg_.ack_hold_ms ? by_air : cfg_.ack_hold_ms;
}

uint32_t MeshCommBase::retryDelay(uint8_t attempt, size_t len) {
  uint8_t shift = attempt > 0 ? (uint8_t)(attempt - 1) : 0;
  if (shift > 2) shift = 2;
  return (ackWaitMs(len) << shift) + randomUpTo(cfg_.max_jitter_ms);
}

// Every transmission, first or retry, gets its own seq and timestamp; the
// msg_id stays the same so the receiver can tell it is the same message.
int MeshCommBase::encodeForWire(Frame& f, uint8_t* out) {
  f.header.epoch = epoch_;
  f.header.seq = takeSeq();
  f.header.timestamp = unixTimeNow();
  int len = encode(f, out, kMaxFrameSize);
  if (len < 0) return len;
  if (f.header.auth) {
    if (!computeAuthTag(out, (size_t)len - kAuthTagSize, out + len - kAuthTagSize)) return ERR_AUTH_REQUIRED;
  }
  return len;
}

int32_t MeshCommBase::send(Frame& frame, const SendOptions& opts) {
  Header& h = frame.header;
  uint8_t type = h.msg_type;
  if (type < 1 || type > kMaxMsgType) return ERR_UNKNOWN_TYPE;

  h.version = kVersion;
  if (cfg_.role == ROLE_NODE) h.device_id = device_id_;  // a Gateway sets the target itself
  h.status = status_;
  h.battery_mv = battery_mv_;
  memcpy(h.fw_ver, fw_ver_, 3);
  if (requiresAuth(type)) h.auth = true;
  h.priority = opts.priority >= 0 ? (uint8_t)opts.priority : defaultPriority(type);
  bool by_policy = ((cfg_.ack_policy >> type) & 1u) != 0;
  h.ack_req = type != MSG_ACK && (opts.ack >= 0 ? opts.ack == 1 : by_policy);

  if (!msg_id_initialized_) {
    // Random start, so msg_ids from before a reboot are not mistaken for retries.
    next_msg_id_ = (uint16_t)randomUpTo(0xFFFF);
    msg_id_initialized_ = true;
  }
  h.msg_id = next_msg_id_++;

  Pending* slot = 0;
  if (h.ack_req) {
    for (size_t i = 0; i < kMaxPending && slot == 0; i++) {
      if (!pending_[i].used) slot = &pending_[i];
    }
    if (slot == 0) return ERR_BUFFER_TOO_SMALL;  // too many sends waiting for an ACK
  }

  uint8_t buf[kMaxFrameSize];
  int len = encodeForWire(frame, buf);
  if (len < 0) {
    stats_.tx_errors++;
    return len;
  }
  uint32_t delay = h.priority <= 1 ? 0 : randomUpTo(cfg_.max_jitter_ms);
  if (cfg_.role == ROLE_NODE) delay = scheduleDelay(delay, h.ack_req, (size_t)len);
  if (!transmit(buf, (size_t)len, delay)) {
    stats_.tx_errors++;
    return ERR_BUFFER_TOO_SMALL;
  }
  stats_.tx_frames++;

  if (slot != 0) {
    slot->used = true;
    slot->attempt = 0;
    slot->frame = frame;
    slot->next_at = millisNow() + delay + retryDelay(1, (size_t)len);
  }
  return h.msg_id;
}

void MeshCommBase::loop() {
  uint32_t now = millisNow();
  for (size_t i = 0; i < kMaxPending; i++) {
    Pending& p = pending_[i];
    if (!p.used || !reached(now, p.next_at)) continue;

    if (p.attempt >= cfg_.retry_limit) {
      p.used = false;
      stats_.delivery_failures++;
      if (delivery_handler_) delivery_handler_(p.frame.header.device_id, p.frame.header.msg_id, false);
      continue;
    }
    p.attempt++;
    uint8_t buf[kMaxFrameSize];
    int len = encodeForWire(p.frame, buf);
    uint32_t delay = cfg_.role == ROLE_NODE && len > 0 ? scheduleDelay(0, true, (size_t)len) : 0;
    if (len > 0 && transmit(buf, (size_t)len, delay)) {
      stats_.tx_retries++;
    } else {
      stats_.tx_errors++;
    }
    p.next_at = now + retryDelay((uint8_t)(p.attempt + 1), len > 0 ? (size_t)len : kMaxFrameSize);
  }
}

// Node only. Returns the delay to use for a send whose own delay (jitter) would be
// `delay`.
// 1. Not before a frame queued earlier is off the air, so frames leave in seq order.
//    The receiver's replay window rejects a frame older than the last one it
//    accepted (LATE). With independent jitter a later frame could overtake an
//    earlier one, and the earlier one was then rejected (bench test 27.11:
//    NETWORK_STATUS after BATTERY_STATUS).
// 2. After the hold of an earlier frame that asked for an ACK (MeshConfig::ack_hold_ms),
//    counted from when that frame is off the air, not from its scheduled start. A
//    20-channel SENSOR_DATA is about 1 s on air at SF8/BW62.5, so the BATTERY_STATUS
//    queued behind it left up to 1 s late and the hold ended while the Gateway was
//    still answering it (SCRUM-27, 27.11: the frame after BATTERY_STATUS lost on
//    every battery cycle, 89.3 % delivery).
uint32_t MeshCommBase::scheduleDelay(uint32_t delay, bool asks_ack, size_t len) {
  uint32_t now = millisNow();
  if (sched_set_ && !reached(now + delay, busy_until_ms_)) delay = busy_until_ms_ - now;
  uint32_t hold = ackHoldMs();
  if (hold > 0 && hold_set_ && !reached(now + delay, hold_until_ms_)) delay = hold_until_ms_ - now;
  uint32_t end = now + delay + airtimeMs(len);
  busy_until_ms_ = end;
  sched_set_ = true;
  if (asks_ack && hold > 0) {
    hold_until_ms_ = end + hold;
    hold_set_ = true;
  }
  return delay;
}

bool MeshCommBase::acceptsFromRole(const Header& h) const {
  if (cfg_.role == ROLE_NODE) {
    // Gateway->node frames carry the target's device_id; a POLL is for every node.
    if (h.msg_type == MSG_POLL) return h.device_id == kBroadcastDeviceId;
    return h.device_id == device_id_ && !isUplinkType(h.msg_type);
  }
  return h.device_id != device_id_ && h.msg_type != MSG_COMMAND && h.msg_type != MSG_CONFIG_UPDATE &&
         h.msg_type != MSG_POLL;
}

uint32_t MeshCommBase::replayKey(const Header& h) const {
  return cfg_.role == ROLE_NODE ? kGatewayReplayKey : h.device_id;
}

bool MeshCommBase::checkAndRecordMsgId(uint32_t key, uint16_t msg_id) {
  for (size_t i = 0; i < kRecentMsgIds; i++) {
    if (recent_[i].used && recent_[i].key == key && recent_[i].msg_id == msg_id) return true;
  }
  recent_[recent_next_].used = true;
  recent_[recent_next_].key = key;
  recent_[recent_next_].msg_id = msg_id;
  recent_next_ = (recent_next_ + 1) % kRecentMsgIds;
  return false;
}

void MeshCommBase::sendAckFor(const Header& original) {
  Frame ack;
  initFrame(ack, MSG_ACK);
  ack.body.ack.acked_msg_id = original.msg_id;
  ack.body.ack.result = 0;
  if (cfg_.role == ROLE_GATEWAY) {
    ack.header.device_id = original.device_id;
    ack.body.ack.has_gw_time = true;
    ack.body.ack.gw_time = unixTimeNow();
    ack.body.ack.embedded_len =
        (uint8_t)takeQueuedDownlink(original.device_id, ack.body.ack.embedded, sizeof(ack.body.ack.embedded));
  }
  if (send(ack) >= 0) stats_.acks_sent++;
}

void MeshCommBase::handleAck(const Frame& f) {
  stats_.acks_received++;
  if (cfg_.role == ROLE_NODE && f.body.ack.has_gw_time && f.body.ack.gw_time != 0) {
    onGatewayTime(f.body.ack.gw_time);
  }
  for (size_t i = 0; i < kMaxPending; i++) {
    Pending& p = pending_[i];
    if (!p.used || p.frame.header.msg_id != f.body.ack.acked_msg_id) continue;
    if (cfg_.role == ROLE_GATEWAY && p.frame.header.device_id != f.header.device_id) continue;
    p.used = false;
    stats_.delivered++;
    if (delivery_handler_) delivery_handler_(p.frame.header.device_id, p.frame.header.msg_id, true);
    return;
  }
  // A late or repeated ACK for something already settled: nothing to do.
}

void MeshCommBase::handleIncoming(const uint8_t* data, size_t len, float rssi_dbm, float snr_db, uint8_t hops,
                                  const RxPath* path) {
  rx_path_ = path ? *path : RxPath();
  Frame f;
  if (decode(data, len, f) != OK) {
    stats_.rx_malformed++;
    return;
  }
  const Header& h = f.header;
  stats_.last_rssi_dbm = rssi_dbm;
  stats_.last_snr_db = snr_db;
  stats_.last_hops = hops;

  if (!acceptsFromRole(h)) {
    stats_.rx_not_for_me++;
    return;
  }
  // Rule 4 before rule 3, so a forged frame cannot move the replay window.
  if (h.auth && !verifyAuthTag(data, len - kAuthTagSize, data + len - kAuthTagSize)) {
    stats_.rx_auth_fail++;
    return;
  }

  uint32_t key = replayKey(h);
  uint32_t missing = 0;
  ReplayWindow::Verdict v = replay_.check(key, h.epoch, h.seq, &missing);
  if (v == ReplayWindow::LATE) {
    stats_.rx_late++;
    return;
  }
  if (v == ReplayWindow::DUPLICATE) {
    stats_.rx_duplicates++;
    if (h.ack_req) sendAckFor(h);
    return;
  }
  // On a node the Gateway's counter also advances for frames sent to other
  // nodes, so gaps only mean loss on the Gateway side.
  if (cfg_.role == ROLE_GATEWAY) stats_.rx_missing += missing;

  if (h.msg_type != MSG_ACK && checkAndRecordMsgId(key, h.msg_id)) {
    // A retry of a message already delivered: our ACK was probably lost.
    stats_.rx_duplicates++;
    if (h.ack_req) sendAckFor(h);
    return;
  }
  if (h.ack_req) sendAckFor(h);

  if (h.msg_type == MSG_ACK) {
    handleAck(f);
    if (cfg_.role == ROLE_NODE && f.body.ack.embedded_len > 0) {
      deliverEmbedded(f.body.ack.embedded, f.body.ack.embedded_len, rssi_dbm, snr_db, hops);
    }
    return;
  }
  deliver(f, rssi_dbm, snr_db, hops);
}

void MeshCommBase::deliver(const Frame& f, float rssi_dbm, float snr_db, uint8_t hops) {
  stats_.rx_frames++;
  if (!rx_handler_) return;
  RxInfo info;
  info.rssi_dbm = rssi_dbm;
  info.snr_db = snr_db;
  info.hops = hops;
  info.rx_millis = millisNow();
  info.rx_unix = unixTimeNow();
  info.path = rx_path_;
  rx_handler_(f, info);
}

// A COMMAND / CONFIG_UPDATE piggybacked on the Gateway's ACK. It skips the
// replay window: the Gateway encoded it earlier, so its seq is older than the
// ACK's. The outer ACK already passed the window, the inner frame carries its
// own auth tag, and commands carry gw_seq for the node's own replay check.
void MeshCommBase::deliverEmbedded(const uint8_t* data, size_t len, float rssi_dbm, float snr_db, uint8_t hops) {
  Frame inner;
  if (decode(data, len, inner) != OK) {
    stats_.rx_malformed++;
    return;
  }
  const Header& h = inner.header;
  if (h.device_id != device_id_ || (h.msg_type != MSG_COMMAND && h.msg_type != MSG_CONFIG_UPDATE)) {
    stats_.rx_malformed++;
    return;
  }
  if (!verifyAuthTag(data, len - kAuthTagSize, data + len - kAuthTagSize)) {
    stats_.rx_auth_fail++;
    return;
  }
  if (checkAndRecordMsgId(kGatewayReplayKey, h.msg_id)) {
    stats_.rx_duplicates++;
    if (h.ack_req) sendAckFor(h);
    return;
  }
  if (h.ack_req) sendAckFor(h);
  deliver(inner, rssi_dbm, snr_db, hops);
}

void RxPath::set(const uint8_t* path, uint8_t size, uint8_t n) {
  hash_size = (size >= 1 && size <= 4) ? size : 1;
  uint8_t fit = (uint8_t)(kMaxBytes / hash_size);
  count = n < fit ? n : fit;
  if (count > 0) memcpy(bytes, path, (size_t)count * hash_size);
}

int pathToJson(const RxPath& path, char* buf, size_t cap) {
  // "[" + count x ("hh..hh" quoted, comma) + "]" + NUL
  size_t need = 3 + (size_t)path.count * (path.hash_size * 2 + 3);
  if (cap < need) return -1;
  size_t pos = 0;
  buf[pos++] = '[';
  static const char kHex[] = "0123456789abcdef";
  for (uint8_t i = 0; i < path.count; i++) {
    if (i) buf[pos++] = ',';
    buf[pos++] = '"';
    for (uint8_t b = 0; b < path.hash_size; b++) {
      uint8_t v = path.bytes[i * path.hash_size + b];
      buf[pos++] = kHex[v >> 4];
      buf[pos++] = kHex[v & 15];
    }
    buf[pos++] = '"';
  }
  buf[pos++] = ']';
  buf[pos] = 0;
  return (int)pos;
}

}  // namespace solaris
