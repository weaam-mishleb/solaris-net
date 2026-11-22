#include "solaris/frame_json.h"

#include <math.h>
#include <stdarg.h>
#include <stdio.h>

namespace solaris {
namespace proto {

namespace {

class Out {
 public:
  Out(char* buf, size_t cap) : buf_(buf), cap_(cap), pos_(0), ok_(cap > 0) {
    if (ok_) buf_[0] = 0;
  }
  void add(const char* fmt, ...) {
    if (!ok_) return;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf_ + pos_, cap_ - pos_, fmt, ap);
    va_end(ap);
    if (n < 0 || (size_t)n >= cap_ - pos_) {
      ok_ = false;
      return;
    }
    pos_ += (size_t)n;
  }
  int result() const { return ok_ ? (int)pos_ : -1; }

 private:
  char* buf_;
  size_t cap_;
  size_t pos_;
  bool ok_;
};

const char* sensorKindName(uint8_t k) {
  switch (k) {
    case SENSOR_TEMPERATURE_C: return "temperature_c";
    case SENSOR_HUMIDITY_PCT: return "humidity_pct";
    case SENSOR_PRESSURE_HPA: return "pressure_hpa";
    case SENSOR_VOLTAGE_V: return "voltage_v";
    case SENSOR_CURRENT_MA: return "current_ma";
    case SENSOR_LIGHT_LUX: return "light_lux";
    case SENSOR_GENERIC: return "generic";
    default: return "unknown";
  }
}

void hex(Out& o, const uint8_t* p, size_t n) {
  for (size_t i = 0; i < n; i++) o.add("%02x", p[i]);
}

}  // namespace

int frameToJson(const Frame& f, char* buf, size_t cap) {
  Out o(buf, cap);
  const Header& h = f.header;
  o.add("{\"type\":\"%s\",\"src\":\"%08lx\",\"dst\":\"%08lx\",\"seq\":%u,\"timestamp\":%lu,"
        "\"ack_requested\":%s,\"high_priority\":%s,\"attempt\":%u,\"body\":{",
        msgTypeName(h.msg_type), (unsigned long)h.src_id, (unsigned long)h.dst_id, (unsigned)h.seq,
        (unsigned long)h.timestamp, (h.flags & kFlagAckRequested) ? "true" : "false",
        (h.flags & kFlagHighPriority) ? "true" : "false", (unsigned)attemptOf(h));

  switch (h.msg_type) {
    case MSG_SENSOR_DATA: {
      o.add("\"readings\":[");
      for (uint8_t i = 0; i < f.body.sensor.count && i < kMaxReadings; i++) {
        const SensorReading& r = f.body.sensor.readings[i];
        o.add("%s{\"sensor_id\":%u,\"kind\":\"%s\",\"value\":", i ? "," : "", (unsigned)r.sensor_id,
              sensorKindName(r.kind));
        if (isfinite(r.value)) o.add("%.7g}", (double)r.value);
        else o.add("null}");
      }
      o.add("]");
      break;
    }
    case MSG_DEVICE_STATUS: {
      const DeviceStatus& b = f.body.device;
      o.add("\"fw_major\":%u,\"fw_minor\":%u,\"fw_patch\":%u,\"status_code\":%u,\"uptime_s\":%lu,\"battery_mv\":%u",
            b.fw_major, b.fw_minor, b.fw_patch, b.status_code, (unsigned long)b.uptime_s, b.battery_mv);
      break;
    }
    case MSG_BATTERY_STATUS:
      o.add("\"battery_mv\":%u,\"percent\":%u,\"flags\":%u", f.body.battery.battery_mv, f.body.battery.percent,
            f.body.battery.flags);
      break;
    case MSG_HEARTBEAT:
      o.add("\"uptime_s\":%lu,\"battery_mv\":%u", (unsigned long)f.body.heartbeat.uptime_s,
            f.body.heartbeat.battery_mv);
      break;
    case MSG_CONFIG_UPDATE: {
      o.add("\"items\":[");
      for (uint8_t i = 0; i < f.body.config.count && i < kMaxConfigItems; i++) {
        o.add("%s{\"key\":%u,\"value\":%ld}", i ? "," : "", (unsigned)f.body.config.items[i].key,
              (long)f.body.config.items[i].value);
      }
      o.add("]");
      break;
    }
    case MSG_COMMAND:
      o.add("\"command_id\":%u,\"args\":\"", (unsigned)f.body.command.command_id);
      hex(o, f.body.command.args, f.body.command.arg_len);
      o.add("\"");
      break;
    case MSG_ACK:
      o.add("\"acked_seq\":%u,\"result\":%u", f.body.ack.acked_seq, f.body.ack.result);
      break;
    case MSG_ERROR: {
      o.add("\"error_code\":%u,\"detail\":\"", f.body.error.error_code);
      for (uint8_t i = 0; i < f.body.error.detail_len && i < kMaxErrorDetail; i++) {
        char c = f.body.error.detail[i];
        if (c == '"' || c == '\\') o.add("\\%c", c);
        else if (c >= 0x20 && c < 0x7F) o.add("%c", c);
        else o.add("?");
      }
      o.add("\"");
      break;
    }
    case MSG_NETWORK_STATUS: {
      const NetworkStatus& b = f.body.network;
      o.add("\"last_rssi_dbm\":%d,\"last_snr_q4\":%d,\"rx_count\":%u,\"tx_count\":%u,\"fail_count\":%u,"
            "\"neighbor_count\":%u",
            b.last_rssi_dbm, b.last_snr_q4, b.rx_count, b.tx_count, b.fail_count, b.neighbor_count);
      break;
    }
    case MSG_LOCATION: {
      const Location& b = f.body.location;
      o.add("\"lat_e7\":%ld,\"lon_e7\":%ld,\"alt_m\":%d,\"satellites\":%u", (long)b.lat_e7, (long)b.lon_e7,
            b.alt_m, b.satellites);
      break;
    }
    default:
      break;
  }
  o.add("}}");
  return o.result();
}

}  // namespace proto
}  // namespace solaris
