#include "solaris/protocol.h"

#include <string.h>

namespace solaris {
namespace proto {

namespace {

// Little-endian writer that refuses to overflow.
class Writer {
 public:
  Writer(uint8_t* buf, size_t cap) : buf_(buf), cap_(cap), pos_(0), ok_(true) {}

  void u8(uint8_t v) {
    if (!room(1)) return;
    buf_[pos_++] = v;
  }
  void u16(uint16_t v) {
    if (!room(2)) return;
    buf_[pos_++] = (uint8_t)(v & 0xFF);
    buf_[pos_++] = (uint8_t)(v >> 8);
  }
  void u32(uint32_t v) {
    if (!room(4)) return;
    for (int i = 0; i < 4; i++) buf_[pos_++] = (uint8_t)(v >> (8 * i));
  }
  void i8(int8_t v) { u8((uint8_t)v); }
  void i16(int16_t v) { u16((uint16_t)v); }
  void i32(int32_t v) { u32((uint32_t)v); }
  void f32(float v) {
    uint32_t bits;
    memcpy(&bits, &v, 4);
    u32(bits);
  }
  void bytes(const void* src, size_t n) {
    if (!room(n)) return;
    memcpy(buf_ + pos_, src, n);
    pos_ += n;
  }

  bool ok() const { return ok_; }
  size_t size() const { return pos_; }

 private:
  bool room(size_t n) {
    if (!ok_ || pos_ + n > cap_) {
      ok_ = false;
      return false;
    }
    return true;
  }
  uint8_t* buf_;
  size_t cap_;
  size_t pos_;
  bool ok_;
};

class Reader {
 public:
  Reader(const uint8_t* buf, size_t len) : buf_(buf), len_(len), pos_(0), ok_(true) {}

  uint8_t u8() {
    if (!have(1)) return 0;
    return buf_[pos_++];
  }
  uint16_t u16() {
    if (!have(2)) return 0;
    uint16_t v = (uint16_t)buf_[pos_] | ((uint16_t)buf_[pos_ + 1] << 8);
    pos_ += 2;
    return v;
  }
  uint32_t u32() {
    if (!have(4)) return 0;
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) v |= (uint32_t)buf_[pos_ + i] << (8 * i);
    pos_ += 4;
    return v;
  }
  int8_t i8() { return (int8_t)u8(); }
  int16_t i16() { return (int16_t)u16(); }
  int32_t i32() { return (int32_t)u32(); }
  float f32() {
    uint32_t bits = u32();
    float v;
    memcpy(&v, &bits, 4);
    return v;
  }
  void bytes(void* dst, size_t n) {
    if (!have(n)) return;
    memcpy(dst, buf_ + pos_, n);
    pos_ += n;
  }

  bool ok() const { return ok_; }

 private:
  bool have(size_t n) {
    if (!ok_ || pos_ + n > len_) {
      ok_ = false;
      return false;
    }
    return true;
  }
  const uint8_t* buf_;
  size_t len_;
  size_t pos_;
  bool ok_;
};

}  // namespace

void initFrame(Frame& frame, MsgType type, uint32_t dst_id) {
  memset(&frame, 0, sizeof(frame));
  frame.header.version = kVersion;
  frame.header.msg_type = (uint8_t)type;
  frame.header.dst_id = dst_id;
}

int encode(const Frame& f, uint8_t* out, size_t out_cap) {
  if (out_cap > kMaxFrameSize) out_cap = kMaxFrameSize;
  Writer w(out, out_cap);

  const Header& h = f.header;
  w.u8(kVersion);
  w.u8(h.msg_type);
  w.u8(h.flags);
  w.u32(h.src_id);
  w.u32(h.dst_id);
  w.u16(h.seq);
  w.u32(h.timestamp);

  switch (h.msg_type) {
    case MSG_SENSOR_DATA: {
      const SensorData& b = f.body.sensor;
      if (b.count > kMaxReadings) return ERR_FIELD_RANGE;
      w.u8(b.count);
      for (uint8_t i = 0; i < b.count; i++) {
        w.u8(b.readings[i].sensor_id);
        w.u8(b.readings[i].kind);
        w.f32(b.readings[i].value);
      }
      break;
    }
    case MSG_DEVICE_STATUS: {
      const DeviceStatus& b = f.body.device;
      w.u8(b.fw_major);
      w.u8(b.fw_minor);
      w.u8(b.fw_patch);
      w.u16(b.status_code);
      w.u32(b.uptime_s);
      w.u16(b.battery_mv);
      break;
    }
    case MSG_BATTERY_STATUS: {
      const BatteryStatus& b = f.body.battery;
      if (b.percent > 100 && b.percent != kBatteryPercentUnknown) return ERR_FIELD_RANGE;
      w.u16(b.battery_mv);
      w.u8(b.percent);
      w.u8(b.flags);
      break;
    }
    case MSG_HEARTBEAT:
      w.u32(f.body.heartbeat.uptime_s);
      w.u16(f.body.heartbeat.battery_mv);
      break;
    case MSG_CONFIG_UPDATE: {
      const ConfigUpdate& b = f.body.config;
      if (b.count > kMaxConfigItems) return ERR_FIELD_RANGE;
      w.u8(b.count);
      for (uint8_t i = 0; i < b.count; i++) {
        w.u8(b.items[i].key);
        w.i32(b.items[i].value);
      }
      break;
    }
    case MSG_COMMAND: {
      const Command& b = f.body.command;
      if (b.arg_len > kMaxCommandArgs) return ERR_FIELD_RANGE;
      w.u8(b.command_id);
      w.u8(b.arg_len);
      w.bytes(b.args, b.arg_len);
      break;
    }
    case MSG_ACK:
      w.u16(f.body.ack.acked_seq);
      w.u8(f.body.ack.result);
      break;
    case MSG_ERROR: {
      const Error& b = f.body.error;
      if (b.detail_len > kMaxErrorDetail) return ERR_FIELD_RANGE;
      w.u16(b.error_code);
      w.u8(b.detail_len);
      w.bytes(b.detail, b.detail_len);
      break;
    }
    case MSG_NETWORK_STATUS: {
      const NetworkStatus& b = f.body.network;
      w.i16(b.last_rssi_dbm);
      w.i8(b.last_snr_q4);
      w.u16(b.rx_count);
      w.u16(b.tx_count);
      w.u16(b.fail_count);
      w.u8(b.neighbor_count);
      break;
    }
    case MSG_LOCATION: {
      const Location& b = f.body.location;
      w.i32(b.lat_e7);
      w.i32(b.lon_e7);
      w.i16(b.alt_m);
      w.u8(b.satellites);
      break;
    }
    default:
      return ERR_UNKNOWN_TYPE;
  }

  if (!w.ok()) return ERR_BUFFER_TOO_SMALL;
  return (int)w.size();
}

Result decode(const uint8_t* in, size_t len, Frame& f) {
  memset(&f, 0, sizeof(f));
  if (len < kHeaderSize) return ERR_TRUNCATED;
  Reader r(in, len);

  Header& h = f.header;
  h.version = r.u8();
  if (h.version != kVersion) return ERR_BAD_VERSION;
  h.msg_type = r.u8();
  h.flags = r.u8();
  h.src_id = r.u32();
  h.dst_id = r.u32();
  h.seq = r.u16();
  h.timestamp = r.u32();

  switch (h.msg_type) {
    case MSG_SENSOR_DATA: {
      SensorData& b = f.body.sensor;
      b.count = r.u8();
      if (b.count > kMaxReadings) return ERR_FIELD_RANGE;
      for (uint8_t i = 0; i < b.count; i++) {
        b.readings[i].sensor_id = r.u8();
        b.readings[i].kind = r.u8();
        b.readings[i].value = r.f32();
      }
      break;
    }
    case MSG_DEVICE_STATUS: {
      DeviceStatus& b = f.body.device;
      b.fw_major = r.u8();
      b.fw_minor = r.u8();
      b.fw_patch = r.u8();
      b.status_code = r.u16();
      b.uptime_s = r.u32();
      b.battery_mv = r.u16();
      break;
    }
    case MSG_BATTERY_STATUS: {
      BatteryStatus& b = f.body.battery;
      b.battery_mv = r.u16();
      b.percent = r.u8();
      b.flags = r.u8();
      if (r.ok() && b.percent > 100 && b.percent != kBatteryPercentUnknown) return ERR_FIELD_RANGE;
      break;
    }
    case MSG_HEARTBEAT:
      f.body.heartbeat.uptime_s = r.u32();
      f.body.heartbeat.battery_mv = r.u16();
      break;
    case MSG_CONFIG_UPDATE: {
      ConfigUpdate& b = f.body.config;
      b.count = r.u8();
      if (b.count > kMaxConfigItems) return ERR_FIELD_RANGE;
      for (uint8_t i = 0; i < b.count; i++) {
        b.items[i].key = r.u8();
        b.items[i].value = r.i32();
      }
      break;
    }
    case MSG_COMMAND: {
      Command& b = f.body.command;
      b.command_id = r.u8();
      b.arg_len = r.u8();
      if (b.arg_len > kMaxCommandArgs) return ERR_FIELD_RANGE;
      r.bytes(b.args, b.arg_len);
      break;
    }
    case MSG_ACK:
      f.body.ack.acked_seq = r.u16();
      f.body.ack.result = r.u8();
      break;
    case MSG_ERROR: {
      Error& b = f.body.error;
      b.error_code = r.u16();
      b.detail_len = r.u8();
      if (b.detail_len > kMaxErrorDetail) return ERR_FIELD_RANGE;
      r.bytes(b.detail, b.detail_len);
      break;
    }
    case MSG_NETWORK_STATUS: {
      NetworkStatus& b = f.body.network;
      b.last_rssi_dbm = r.i16();
      b.last_snr_q4 = r.i8();
      b.rx_count = r.u16();
      b.tx_count = r.u16();
      b.fail_count = r.u16();
      b.neighbor_count = r.u8();
      break;
    }
    case MSG_LOCATION: {
      Location& b = f.body.location;
      b.lat_e7 = r.i32();
      b.lon_e7 = r.i32();
      b.alt_m = r.i16();
      b.satellites = r.u8();
      break;
    }
    default:
      return ERR_UNKNOWN_TYPE;
  }

  return r.ok() ? OK : ERR_TRUNCATED;
}

const char* msgTypeName(uint8_t t) {
  switch (t) {
    case MSG_SENSOR_DATA: return "sensor_data";
    case MSG_DEVICE_STATUS: return "device_status";
    case MSG_BATTERY_STATUS: return "battery_status";
    case MSG_HEARTBEAT: return "heartbeat";
    case MSG_CONFIG_UPDATE: return "config_update";
    case MSG_COMMAND: return "command";
    case MSG_ACK: return "ack";
    case MSG_ERROR: return "error";
    case MSG_NETWORK_STATUS: return "network_status";
    case MSG_LOCATION: return "location";
    default: return "unknown";
  }
}

const char* resultName(int r) {
  switch (r) {
    case OK: return "ok";
    case ERR_BUFFER_TOO_SMALL: return "buffer_too_small";
    case ERR_TRUNCATED: return "truncated";
    case ERR_BAD_VERSION: return "bad_version";
    case ERR_UNKNOWN_TYPE: return "unknown_type";
    case ERR_FIELD_RANGE: return "field_range";
    default: return r > 0 ? "ok" : "unknown_error";
  }
}

}  // namespace proto
}  // namespace solaris
