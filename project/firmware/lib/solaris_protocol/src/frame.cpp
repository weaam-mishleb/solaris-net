#include "solaris/frame.h"

#include <string.h>

namespace solaris {
namespace proto {

namespace {

// Little-endian writer that refuses to overflow.
class Writer {
 public:
  Writer(uint8_t* buf, size_t cap) : buf_(buf), cap_(cap), pos_(0), ok_(true) {}
  void u8(uint8_t v) {
    if (room(1)) buf_[pos_++] = v;
  }
  void u16(uint16_t v) {
    u8((uint8_t)(v & 0xFF));
    u8((uint8_t)(v >> 8));
  }
  void u32(uint32_t v) {
    for (int i = 0; i < 4; i++) u8((uint8_t)(v >> (8 * i)));
  }
  void bytes(const uint8_t* src, size_t n) {
    if (!room(n)) return;
    memcpy(buf_ + pos_, src, n);
    pos_ += n;
  }
  void varint(uint32_t v) {
    while (v >= 0x80) {
      u8((uint8_t)(v | 0x80));
      v >>= 7;
    }
    u8((uint8_t)v);
  }
  bool ok() const { return ok_; }
  size_t size() const { return pos_; }

 private:
  bool room(size_t n) {
    if (!ok_ || pos_ + n > cap_) ok_ = false;
    return ok_;
  }
  uint8_t* buf_;
  size_t cap_;
  size_t pos_;
  bool ok_;
};

class Reader {
 public:
  Reader(const uint8_t* buf, size_t len) : buf_(buf), len_(len), pos_(0) {}
  uint8_t u8() { return pos_ < len_ ? buf_[pos_++] : 0; }
  uint16_t u16() {
    uint16_t lo = u8();
    return (uint16_t)(lo | ((uint16_t)u8() << 8));
  }
  uint32_t u32() {
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) v |= (uint32_t)u8() << (8 * i);
    return v;
  }
  void bytes(uint8_t* dst, size_t n) {
    memcpy(dst, buf_ + pos_, n);
    pos_ += n;
  }
  size_t remaining() const { return len_ - pos_; }
  void skip(size_t n) { pos_ = n > remaining() ? len_ : pos_ + n; }

  // Shortest-form unsigned LEB128, at most 5 bytes for 32 bits. False if it runs
  // past the end, is longer than 5 bytes, overflows, or is not the shortest form.
  bool varint(uint32_t& v) {
    v = 0;
    for (int i = 0; i < 5; i++) {
      if (pos_ >= len_) return false;
      uint8_t b = buf_[pos_++];
      if (i == 4 && (b & 0xF0) != 0) return false;  // more than 32 bits
      v |= (uint32_t)(b & 0x7F) << (7 * i);
      if ((b & 0x80) == 0) return i == 0 || b != 0;  // a trailing 0x00 is not shortest form
    }
    return false;
  }

 private:
  const uint8_t* buf_;
  size_t len_;
  size_t pos_;
};

// Fixed body sizes; -1 = variable (checked per type).
int fixedBodySize(uint8_t t) {
  switch (t) {
    case MSG_DEVICE_STATUS: return 10;
    case MSG_BATTERY_STATUS: return 4;
    case MSG_HEARTBEAT: return 0;
    case MSG_ERROR: return 6;
    case MSG_NETWORK_STATUS: return 8;
    case MSG_LOCATION: return 13;
    case MSG_POLL: return 4;
    case MSG_POLL_RESPONSE: return 7;
    default: return -1;
  }
}

const SensorTypeInfo kSensorTypes[] = {
    // Units are UTF-8 and match binary-protocol.md: "\xC2\xB0" "C" is °C, "\xC2\xB5" "T" is µT (U+00B5).
    {SENSOR_TEMPERATURE, "temperature", "\xC2\xB0" "C", -2, -40.0, 85.0},
    {SENSOR_HUMIDITY, "humidity", "%RH", -2, 0.0, 100.0},
    {SENSOR_PRESSURE, "pressure", "hPa", -2, 300.0, 1100.0},
    {SENSOR_ILLUMINANCE, "illuminance", "lx", 0, 0.0, 120000.0},
    {SENSOR_SOIL_MOISTURE, "soil_moisture", "%", -1, 0.0, 100.0},
    {SENSOR_VOLTAGE, "voltage", "V", -3, 0.0, 30.0},
    {SENSOR_ALTITUDE, "altitude", "m", -1, -500.0, 9000.0},
    {SENSOR_ACCELERATION, "acceleration", "g", -3, -16.0, 16.0},
    {SENSOR_ANGULAR_RATE, "angular_rate", "deg/s", -1, -2048.0, 2048.0},
    {SENSOR_MAGNETIC_FIELD, "magnetic_field", "\xC2\xB5" "T", -1, -3000.0, 3000.0},
    {SENSOR_HEADING, "heading", "deg", -1, 0.0, 360.0},
    {SENSOR_TILT, "tilt", "deg", -1, 0.0, 180.0},
};

uint32_t zigzag(int32_t v) { return ((uint32_t)v << 1) ^ (uint32_t)(v >> 31); }
int32_t unzigzag(uint32_t v) { return (int32_t)((v >> 1) ^ (0u - (v & 1))); }

size_t varintSize(uint32_t v) {
  size_t n = 1;
  while (v >= 0x80) {
    v >>= 7;
    n++;
  }
  return n;
}

// Samples in order, each >= 1 record, together exactly record_count.
bool validBatch(const SensorBatch& b) {
  if (b.sample_count < 1 || b.sample_count > kMaxBatchSamples || b.record_count > kMaxBatchRecords) return false;
  size_t next = 0;
  for (uint8_t i = 0; i < b.sample_count; i++) {
    if (b.samples[i].count < 1 || b.samples[i].first != next) return false;
    next += b.samples[i].count;
  }
  return next == b.record_count;
}

bool validPosition(int32_t lat_e7, int32_t lon_e7) {
  return lat_e7 >= -kMaxLatE7 && lat_e7 <= kMaxLatE7 && lon_e7 >= -kMaxLonE7 && lon_e7 <= kMaxLonE7;
}

// Field rules shared by encode() and decode(), so a node can never send what a
// Gateway would reject.
bool validLocation(const Location& b) { return b.satellites >= 1 && validPosition(b.lat_e7, b.lon_e7); }

bool validTagReport(const TagReport& b) {
  if (b.count > kMaxTagRecords || !validPosition(b.lat_e7, b.lon_e7)) return false;
  for (uint8_t i = 0; i < b.count; i++) {
    if (b.tags[i].rssi > 0 || b.tags[i].rssi < -127) return false;
  }
  return true;
}

bool tlvWellFormed(const uint8_t* tlv, size_t len) {
  size_t i = 0;
  while (i < len) {
    if (i + 2 > len) return false;
    size_t item_len = tlv[i + 1];
    if (i + 2 + item_len > len) return false;
    i += 2 + item_len;
  }
  return true;
}

}  // namespace

const SensorTypeInfo* sensorTypeInfo(uint8_t code) {
  for (size_t i = 0; i < sizeof(kSensorTypes) / sizeof(kSensorTypes[0]); i++) {
    if (kSensorTypes[i].code == code) return &kSensorTypes[i];
  }
  return 0;
}

size_t sensorBatchBodySize(const SensorBatch& b) {
  size_t n = 1;
  for (uint8_t i = 0; i < b.sample_count && i < kMaxBatchSamples; i++) {
    n += varintSize(b.samples[i].age_s) + 1;
    for (uint8_t j = 0; j < b.samples[i].count; j++) {
      size_t k = (size_t)b.samples[i].first + j;
      if (k < kMaxBatchRecords) n += 2 + varintSize(zigzag(b.records[k].value));
    }
  }
  return n;
}

bool addBatchSample(SensorBatch& b, uint16_t age_s, const SensorRecord* records, uint8_t n) {
  if (n < 1 || b.sample_count >= kMaxBatchSamples || (size_t)b.record_count + n > kMaxBatchRecords) return false;
  size_t size = sensorBatchBodySize(b) + varintSize(age_s) + 1;
  for (uint8_t i = 0; i < n; i++) size += 2 + varintSize(zigzag(records[i].value));
  if (size > kMaxBodySize) return false;
  BatchSample& s = b.samples[b.sample_count++];
  s.age_s = age_s;
  s.first = b.record_count;
  s.count = n;
  memcpy(&b.records[b.record_count], records, n * sizeof(SensorRecord));
  b.record_count = (uint8_t)(b.record_count + n);
  return true;
}

uint8_t changedRecords(const SensorRecord* prev, uint8_t prev_n, const SensorRecord* cur, uint8_t n,
                       SensorRecord* out) {
  uint8_t k = 0;
  for (uint8_t i = 0; i < n; i++) {
    bool same = false;
    for (uint8_t j = 0; j < prev_n; j++) {
      if (prev[j].sensor_id == cur[i].sensor_id) {
        same = prev[j].sensor_type == cur[i].sensor_type && prev[j].value == cur[i].value;
        break;
      }
    }
    if (!same) out[k++] = cur[i];
  }
  return k;
}

uint8_t defaultPriority(uint8_t t) {
  switch (t) {
    case MSG_ERROR: return 0;
    case MSG_CONFIG_UPDATE:
    case MSG_COMMAND:
    case MSG_ACK:
    case MSG_POLL:
    case MSG_POLL_RESPONSE: return 1;  // no jitter: a node answers after its exact delay
    case MSG_HEARTBEAT:
    case MSG_NETWORK_STATUS:
    case MSG_LOCATION: return 3;
    default: return 2;
  }
}

bool defaultAck(uint8_t t) { return t == MSG_CONFIG_UPDATE || t == MSG_COMMAND || t == MSG_ERROR; }

bool requiresAuth(uint8_t t) { return t == MSG_CONFIG_UPDATE || t == MSG_COMMAND; }

uint16_t defaultAckPolicy() {
  uint16_t mask = 0;
  for (uint8_t t = 1; t <= kMaxMsgType; t++) {
    if (defaultAck(t)) mask |= (uint16_t)(1u << t);
  }
  return mask;
}

bool isUplinkType(uint8_t t) {
  return t == MSG_SENSOR_DATA || t == MSG_SENSOR_BATCH || t == MSG_DEVICE_STATUS || t == MSG_BATTERY_STATUS || t == MSG_HEARTBEAT ||
         t == MSG_NETWORK_STATUS || t == MSG_LOCATION || t == MSG_TAG_REPORT || t == MSG_POLL_RESPONSE;
}

void initFrame(Frame& f, MsgType type) {
  memset(&f, 0, sizeof(f));
  f.header.version = kVersion;
  f.header.msg_type = (uint8_t)type;
  f.header.priority = defaultPriority(type);
  f.header.ack_req = defaultAck(type);
  f.header.auth = requiresAuth(type);
}

int encode(const Frame& f, uint8_t* out, size_t out_cap) {
  const Header& h = f.header;
  if (h.msg_type < 1 || h.msg_type > kMaxMsgType) return ERR_UNKNOWN_TYPE;
  if (h.priority > 3) return ERR_FIELD_RANGE;
  if (requiresAuth(h.msg_type) && !h.auth) return ERR_AUTH_REQUIRED;
  if (out_cap > kMaxFrameSize) out_cap = kMaxFrameSize;

  // Build into a full-size scratch buffer so "too large" and "caller's buffer
  // too small" are reported separately.
  uint8_t scratch[kMaxFrameSize + 64];
  Writer w(scratch, sizeof(scratch));
  w.u8((uint8_t)((kVersion << kVersionShift) | (h.ack_req ? kFlagAckReq : 0) | (h.auth ? kFlagAuth : 0) |
                 (h.priority & kPriorityMask)));
  w.u8(h.msg_type);
  w.u32(h.device_id);
  w.u16(h.msg_id);
  w.u16(h.epoch);
  w.u16(h.seq);
  w.u32(h.timestamp);
  w.u8(h.status);
  w.u16(h.battery_mv);
  w.bytes(h.fw_ver, 3);

  switch (h.msg_type) {
    case MSG_SENSOR_DATA: {
      const SensorData& b = f.body.sensor;
      if (b.count > kMaxSensorRecords) return ERR_FIELD_RANGE;
      w.u8(b.count);
      for (uint8_t i = 0; i < b.count; i++) {
        w.u8(b.records[i].sensor_id);
        w.u8(b.records[i].sensor_type);
        w.u32((uint32_t)b.records[i].value);
      }
      break;
    }
    case MSG_SENSOR_BATCH: {
      const SensorBatch& b = f.body.batch;
      if (!validBatch(b)) return ERR_FIELD_RANGE;
      w.u8(b.sample_count);
      for (uint8_t i = 0; i < b.sample_count; i++) {
        const BatchSample& s = b.samples[i];
        w.varint(s.age_s);
        w.u8(s.count);
        for (uint8_t j = 0; j < s.count; j++) {
          const SensorRecord& r = b.records[s.first + j];
          w.u8(r.sensor_id);
          w.u8(r.sensor_type);
          w.varint(zigzag(r.value));
        }
      }
      break;
    }
    case MSG_DEVICE_STATUS:
      w.u8(f.body.device.reset_reason);
      w.u32(f.body.device.uptime_s);
      w.u32(f.body.device.free_heap);
      w.u8(f.body.device.state);
      break;
    case MSG_BATTERY_STATUS:
      if (f.body.battery.pct > 100) return ERR_FIELD_RANGE;
      w.u8(f.body.battery.pct);
      w.u8(f.body.battery.charging);
      w.u16(f.body.battery.solar_mv);
      break;
    case MSG_HEARTBEAT:
      break;
    case MSG_CONFIG_UPDATE: {
      const ConfigUpdate& b = f.body.config;
      if (b.tlv_len > sizeof(b.tlv) || !tlvWellFormed(b.tlv, b.tlv_len)) return ERR_FIELD_RANGE;
      w.u16(b.config_version);
      w.bytes(b.tlv, b.tlv_len);
      break;
    }
    case MSG_COMMAND: {
      const Command& b = f.body.command;
      if (b.params_len > sizeof(b.params)) return ERR_FIELD_RANGE;
      w.u16(b.cmd_id);
      w.u32(b.gw_seq);
      w.u8(b.cmd);
      w.bytes(b.params, b.params_len);
      break;
    }
    case MSG_ACK: {
      const Ack& b = f.body.ack;
      if (b.embedded_len > 0 && (!b.has_gw_time || b.embedded_len < kHeaderSize)) return ERR_FIELD_RANGE;
      if (b.embedded_len > sizeof(b.embedded)) return ERR_FIELD_RANGE;
      w.u16(b.acked_msg_id);
      w.u8(b.result);
      if (b.has_gw_time) w.u32(b.gw_time);
      w.bytes(b.embedded, b.embedded_len);
      break;
    }
    case MSG_ERROR:
      w.u16(f.body.error.ref_msg_id);
      w.u16(f.body.error.code);
      w.u16(f.body.error.detail);
      break;
    case MSG_NETWORK_STATUS: {
      const NetworkStatus& b = f.body.network;
      w.u8(b.hops);
      w.u8((uint8_t)b.rssi);
      w.u8((uint8_t)b.snr_q4);
      w.u8(b.neighbor_count);
      w.u16(b.tx_retries);
      w.u16(b.tx_drops);
      break;
    }
    case MSG_POLL:
      w.u32(f.body.poll.poll_id);
      break;
    case MSG_POLL_RESPONSE: {
      const PollResponse& b = f.body.poll_response;
      if (b.battery_pct > 100 && b.battery_pct != kBatteryPctUnknown) return ERR_FIELD_RANGE;
      w.u32(b.poll_id);
      w.u8((uint8_t)b.node_rssi);
      w.u8((uint8_t)b.node_snr_q4);
      w.u8(b.battery_pct);
      break;
    }
    case MSG_LOCATION: {
      const Location& b = f.body.location;
      if (!validLocation(b)) return ERR_FIELD_RANGE;
      w.u32((uint32_t)b.lat_e7);
      w.u32((uint32_t)b.lon_e7);
      w.u16((uint16_t)b.alt_m);
      w.u8(b.satellites);
      w.u16(b.fix_age_s);
      break;
    }
    case MSG_TAG_REPORT: {
      const TagReport& b = f.body.tags;
      if (!validTagReport(b)) return ERR_FIELD_RANGE;
      w.u32((uint32_t)b.lat_e7);
      w.u32((uint32_t)b.lon_e7);
      w.u16(b.fix_age_s);
      w.u8(b.count);
      for (uint8_t i = 0; i < b.count; i++) {
        w.u32(b.tags[i].tag_id);
        w.u8((uint8_t)b.tags[i].rssi);
        w.u8(b.tags[i].age_s);
      }
      break;
    }
  }
  if (h.auth) w.bytes(f.auth_tag, kAuthTagSize);

  if (!w.ok() || w.size() > kMaxFrameSize) return ERR_TOO_LARGE;
  if (w.size() > out_cap) return ERR_BUFFER_TOO_SMALL;
  memcpy(out, scratch, w.size());
  return (int)w.size();
}

Result decode(const uint8_t* in, size_t len, Frame& f) {
  memset(&f, 0, sizeof(f));
  if (len < kHeaderSize) return ERR_TRUNCATED;
  if (len > kMaxFrameSize) return ERR_TOO_LARGE;

  Reader r(in, len);
  Header& h = f.header;
  uint8_t vf = r.u8();
  h.version = (uint8_t)(vf >> kVersionShift);
  if (h.version != kVersion) return ERR_BAD_VERSION;
  h.ack_req = (vf & kFlagAckReq) != 0;
  h.auth = (vf & kFlagAuth) != 0;
  h.priority = (uint8_t)(vf & kPriorityMask);
  h.msg_type = r.u8();
  if (h.msg_type < 1 || h.msg_type > kMaxMsgType) return ERR_UNKNOWN_TYPE;
  h.device_id = r.u32();
  h.msg_id = r.u16();
  h.epoch = r.u16();
  h.seq = r.u16();
  h.timestamp = r.u32();
  h.status = r.u8();
  h.battery_mv = r.u16();
  r.bytes(h.fw_ver, 3);

  size_t tag = h.auth ? kAuthTagSize : 0;
  if (len < kHeaderSize + tag) return ERR_TRUNCATED;
  size_t body_len = len - kHeaderSize - tag;
  if (requiresAuth(h.msg_type) && !h.auth) return ERR_AUTH_REQUIRED;

  int fixed = fixedBodySize(h.msg_type);
  if (fixed >= 0 && body_len != (size_t)fixed) return ERR_BAD_LENGTH;

  switch (h.msg_type) {
    case MSG_SENSOR_DATA: {
      SensorData& b = f.body.sensor;
      if (body_len < 1) return ERR_BAD_LENGTH;
      b.count = r.u8();
      if (b.count > kMaxSensorRecords) return ERR_FIELD_RANGE;
      if (body_len != 1 + 6u * b.count) return ERR_BAD_LENGTH;
      for (uint8_t i = 0; i < b.count; i++) {
        b.records[i].sensor_id = r.u8();
        b.records[i].sensor_type = r.u8();
        b.records[i].value = (int32_t)r.u32();
      }
      break;
    }
    case MSG_SENSOR_BATCH: {
      // The body ends exactly where the last sample ends.
      SensorBatch& b = f.body.batch;
      Reader body(in + kHeaderSize, body_len);
      if (body_len < 1) return ERR_BAD_LENGTH;
      b.sample_count = body.u8();
      if (b.sample_count < 1 || b.sample_count > kMaxBatchSamples) return ERR_FIELD_RANGE;
      for (uint8_t i = 0; i < b.sample_count; i++) {
        uint32_t age;
        if (!body.varint(age) || body.remaining() < 1) return ERR_BAD_LENGTH;
        if (age > kMaxBatchAgeS) return ERR_FIELD_RANGE;
        uint8_t count = body.u8();
        if (count < 1 || (size_t)b.record_count + count > kMaxBatchRecords) return ERR_FIELD_RANGE;
        b.samples[i].age_s = (uint16_t)age;
        b.samples[i].first = b.record_count;
        b.samples[i].count = count;
        for (uint8_t j = 0; j < count; j++) {
          SensorRecord& rec = b.records[b.record_count++];
          if (body.remaining() < 3) return ERR_BAD_LENGTH;
          rec.sensor_id = body.u8();
          rec.sensor_type = body.u8();
          uint32_t z;
          if (!body.varint(z)) return ERR_BAD_LENGTH;
          rec.value = unzigzag(z);
        }
      }
      if (body.remaining() != 0) return ERR_BAD_LENGTH;
      r.skip(body_len);
      break;
    }
    case MSG_DEVICE_STATUS:
      f.body.device.reset_reason = r.u8();
      f.body.device.uptime_s = r.u32();
      f.body.device.free_heap = r.u32();
      f.body.device.state = r.u8();
      break;
    case MSG_BATTERY_STATUS:
      f.body.battery.pct = r.u8();
      f.body.battery.charging = r.u8();
      f.body.battery.solar_mv = r.u16();
      if (f.body.battery.pct > 100) return ERR_FIELD_RANGE;
      break;
    case MSG_HEARTBEAT:
      break;
    case MSG_CONFIG_UPDATE: {
      ConfigUpdate& b = f.body.config;
      if (body_len < 2) return ERR_BAD_LENGTH;
      b.config_version = r.u16();
      b.tlv_len = (uint8_t)(body_len - 2);
      r.bytes(b.tlv, b.tlv_len);
      if (!tlvWellFormed(b.tlv, b.tlv_len)) return ERR_BAD_LENGTH;
      break;
    }
    case MSG_COMMAND: {
      Command& b = f.body.command;
      if (body_len < 7) return ERR_BAD_LENGTH;
      b.cmd_id = r.u16();
      b.gw_seq = r.u32();
      b.cmd = r.u8();
      b.params_len = (uint8_t)(body_len - 7);
      r.bytes(b.params, b.params_len);
      break;
    }
    case MSG_ACK: {
      // 3 bytes: node->Gateway. 7+: Gateway->node with gw_time, then an optional
      // embedded frame (see the contract's open question on this layout).
      Ack& b = f.body.ack;
      if (body_len != 3 && body_len < 7) return ERR_BAD_LENGTH;
      b.acked_msg_id = r.u16();
      b.result = r.u8();
      if (body_len >= 7) {
        b.has_gw_time = true;
        b.gw_time = r.u32();
        b.embedded_len = (uint8_t)(body_len - 7);
        if (b.embedded_len > 0 && b.embedded_len < kHeaderSize) return ERR_BAD_LENGTH;
        r.bytes(b.embedded, b.embedded_len);
      }
      break;
    }
    case MSG_ERROR:
      f.body.error.ref_msg_id = r.u16();
      f.body.error.code = r.u16();
      f.body.error.detail = r.u16();
      break;
    case MSG_NETWORK_STATUS: {
      NetworkStatus& b = f.body.network;
      b.hops = r.u8();
      b.rssi = (int8_t)r.u8();
      b.snr_q4 = (int8_t)r.u8();
      b.neighbor_count = r.u8();
      b.tx_retries = r.u16();
      b.tx_drops = r.u16();
      break;
    }
    case MSG_POLL:
      f.body.poll.poll_id = r.u32();
      break;
    case MSG_POLL_RESPONSE: {
      PollResponse& b = f.body.poll_response;
      b.poll_id = r.u32();
      b.node_rssi = (int8_t)r.u8();
      b.node_snr_q4 = (int8_t)r.u8();
      b.battery_pct = r.u8();
      if (b.battery_pct > 100 && b.battery_pct != kBatteryPctUnknown) return ERR_FIELD_RANGE;
      break;
    }
    case MSG_LOCATION: {
      Location& b = f.body.location;
      b.lat_e7 = (int32_t)r.u32();
      b.lon_e7 = (int32_t)r.u32();
      b.alt_m = (int16_t)r.u16();
      b.satellites = r.u8();
      b.fix_age_s = r.u16();
      if (!validLocation(b)) return ERR_FIELD_RANGE;
      break;
    }
    case MSG_TAG_REPORT: {
      TagReport& b = f.body.tags;
      if (body_len < kTagReportFixedSize) return ERR_BAD_LENGTH;
      b.lat_e7 = (int32_t)r.u32();
      b.lon_e7 = (int32_t)r.u32();
      b.fix_age_s = r.u16();
      b.count = r.u8();
      if (b.count > kMaxTagRecords) return ERR_FIELD_RANGE;
      if (body_len != kTagReportFixedSize + 6u * b.count) return ERR_BAD_LENGTH;
      for (uint8_t i = 0; i < b.count; i++) {
        b.tags[i].tag_id = r.u32();
        b.tags[i].rssi = (int8_t)r.u8();
        b.tags[i].age_s = r.u8();
      }
      if (!validTagReport(b)) return ERR_FIELD_RANGE;
      break;
    }
  }
  if (h.auth) r.bytes(f.auth_tag, kAuthTagSize);
  return OK;
}

bool nextConfigItem(const ConfigUpdate& cfg, size_t& offset, ConfigItem& item) {
  if (offset + 2 > cfg.tlv_len) return false;
  item.tag = cfg.tlv[offset];
  item.len = cfg.tlv[offset + 1];
  if (offset + 2 + item.len > cfg.tlv_len) return false;
  item.value = &cfg.tlv[offset + 2];
  offset += 2 + item.len;
  return true;
}

bool addConfigItem(ConfigUpdate& cfg, uint8_t tag, const void* value, uint8_t len) {
  if ((size_t)cfg.tlv_len + 2 + len > sizeof(cfg.tlv)) return false;
  cfg.tlv[cfg.tlv_len] = tag;
  cfg.tlv[cfg.tlv_len + 1] = len;
  memcpy(&cfg.tlv[cfg.tlv_len + 2], value, len);  // values are little-endian on the wire
  cfg.tlv_len = (uint8_t)(cfg.tlv_len + 2 + len);
  return true;
}

const char* msgTypeName(uint8_t t) {
  switch (t) {
    case MSG_SENSOR_DATA: return "SENSOR_DATA";
    case MSG_DEVICE_STATUS: return "DEVICE_STATUS";
    case MSG_BATTERY_STATUS: return "BATTERY_STATUS";
    case MSG_HEARTBEAT: return "HEARTBEAT";
    case MSG_CONFIG_UPDATE: return "CONFIG_UPDATE";
    case MSG_COMMAND: return "COMMAND";
    case MSG_ACK: return "ACK";
    case MSG_ERROR: return "ERROR";
    case MSG_NETWORK_STATUS: return "NETWORK_STATUS";
    case MSG_LOCATION: return "LOCATION";
    case MSG_TAG_REPORT: return "TAG_REPORT";
    case MSG_POLL: return "POLL";
    case MSG_POLL_RESPONSE: return "POLL_RESPONSE";
    case MSG_SENSOR_BATCH: return "SENSOR_BATCH";
    default: return "UNKNOWN";
  }
}

const char* resultName(int r) {
  switch (r) {
    case OK: return "ok";
    case ERR_BUFFER_TOO_SMALL: return "buffer_too_small";
    case ERR_TRUNCATED: return "truncated";
    case ERR_TOO_LARGE: return "too_large";
    case ERR_BAD_VERSION: return "bad_version";
    case ERR_UNKNOWN_TYPE: return "unknown_type";
    case ERR_BAD_LENGTH: return "bad_length";
    case ERR_FIELD_RANGE: return "field_range";
    case ERR_AUTH_REQUIRED: return "auth_required";
    default: return r > 0 ? "ok" : "unknown_error";
  }
}

uint16_t errorCodeFor(Result r) {
  return (r == ERR_BAD_VERSION || r == ERR_UNKNOWN_TYPE) ? E_UNSUPPORTED : E_MALFORMED;
}

}  // namespace proto
}  // namespace solaris
