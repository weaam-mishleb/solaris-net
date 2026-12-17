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
  void hex(const uint8_t* p, size_t n) {
    for (size_t i = 0; i < n; i++) add("%02x", p[i]);
  }
  int result() const { return ok_ ? (int)pos_ : -1; }

 private:
  char* buf_;
  size_t cap_;
  size_t pos_;
  bool ok_;
};

void sensorRecord(Out& o, const SensorRecord& r, bool first) {
  const SensorTypeInfo* info = sensorTypeInfo(r.sensor_type);
  o.add("%s{\"sensor_id\":%u,\"sensor_type\":%u,\"name\":\"%s\",\"raw\":%ld,\"value\":", first ? "" : ",",
        (unsigned)r.sensor_id, (unsigned)r.sensor_type, info ? info->name : "custom", (long)r.value);
  if (r.value == kSensorReadFailure || info == 0) {
    o.add("null}");
  } else {
    o.add("%.6g}", (double)r.value * pow(10.0, info->scale_exp));
  }
}

}  // namespace

int frameToJson(const Frame& f, char* buf, size_t cap) {
  Out o(buf, cap);
  const Header& h = f.header;
  o.add("{\"type\":\"%s\",\"device_id\":\"%08lx\",\"msg_id\":%u,\"epoch\":%u,\"seq\":%u,\"timestamp\":%lu,"
        "\"ack_req\":%s,\"auth\":%s,\"priority\":%u,\"status\":%u,\"battery_mv\":%u,\"fw_ver\":\"%u.%u.%u\","
        "\"body\":{",
        msgTypeName(h.msg_type), (unsigned long)h.device_id, (unsigned)h.msg_id, (unsigned)h.epoch,
        (unsigned)h.seq, (unsigned long)h.timestamp, h.ack_req ? "true" : "false", h.auth ? "true" : "false",
        (unsigned)h.priority, (unsigned)h.status, (unsigned)h.battery_mv, h.fw_ver[0], h.fw_ver[1], h.fw_ver[2]);

  switch (h.msg_type) {
    case MSG_SENSOR_DATA:
      o.add("\"records\":[");
      for (uint8_t i = 0; i < f.body.sensor.count && i < kMaxSensorRecords; i++) {
        sensorRecord(o, f.body.sensor.records[i], i == 0);
      }
      o.add("]");
      break;
    case MSG_SENSOR_BATCH: {
      const SensorBatch& b = f.body.batch;
      o.add("\"samples\":[");
      for (uint8_t i = 0; i < b.sample_count && i < kMaxBatchSamples; i++) {
        const BatchSample& s = b.samples[i];
        o.add("%s{\"age_s\":%u,\"records\":[", i == 0 ? "" : ",", (unsigned)s.age_s);
        for (uint8_t j = 0; j < s.count && s.first + j < kMaxBatchRecords; j++) {
          sensorRecord(o, b.records[s.first + j], j == 0);
        }
        o.add("]}");
      }
      o.add("]");
      break;
    }
    case MSG_DEVICE_STATUS:
      o.add("\"reset_reason\":%u,\"uptime_s\":%lu,\"free_heap\":%lu,\"state\":%u", f.body.device.reset_reason,
            (unsigned long)f.body.device.uptime_s, (unsigned long)f.body.device.free_heap, f.body.device.state);
      break;
    case MSG_BATTERY_STATUS:
      o.add("\"pct\":%u,\"charging\":%u,\"solar_mv\":%u", f.body.battery.pct, f.body.battery.charging,
            f.body.battery.solar_mv);
      break;
    case MSG_HEARTBEAT:
      break;
    case MSG_CONFIG_UPDATE: {
      o.add("\"config_version\":%u,\"items\":[", f.body.config.config_version);
      size_t off = 0;
      ConfigItem item;
      bool first = true;
      while (nextConfigItem(f.body.config, off, item)) {
        o.add("%s{\"tag\":%u,\"value\":\"", first ? "" : ",", item.tag);
        o.hex(item.value, item.len);
        o.add("\"}");
        first = false;
      }
      o.add("]");
      break;
    }
    case MSG_COMMAND:
      o.add("\"cmd_id\":%u,\"gw_seq\":%lu,\"cmd\":%u,\"params\":\"", f.body.command.cmd_id,
            (unsigned long)f.body.command.gw_seq, f.body.command.cmd);
      o.hex(f.body.command.params, f.body.command.params_len);
      o.add("\"");
      break;
    case MSG_ACK:
      o.add("\"acked_msg_id\":%u,\"result\":%u", f.body.ack.acked_msg_id, f.body.ack.result);
      if (f.body.ack.has_gw_time) {
        o.add(",\"gw_time\":%lu,\"embedded\":\"", (unsigned long)f.body.ack.gw_time);
        o.hex(f.body.ack.embedded, f.body.ack.embedded_len);
        o.add("\"");
      }
      break;
    case MSG_ERROR:
      o.add("\"ref_msg_id\":%u,\"code\":%u,\"detail\":%u", f.body.error.ref_msg_id, f.body.error.code,
            f.body.error.detail);
      break;
    case MSG_NETWORK_STATUS: {
      const NetworkStatus& b = f.body.network;
      o.add("\"hops\":%u,\"rssi\":%d,\"snr_q4\":%d,\"neighbor_count\":%u,\"tx_retries\":%u,\"tx_drops\":%u", b.hops,
            b.rssi, b.snr_q4, b.neighbor_count, b.tx_retries, b.tx_drops);
      break;
    }
    case MSG_POLL:
      o.add("\"poll_id\":%lu", (unsigned long)f.body.poll.poll_id);
      break;
    case MSG_POLL_RESPONSE: {
      const PollResponse& b = f.body.poll_response;
      // battery_pct 255 = no reading, kept as on the wire (the Python codec decodes it the same)
      o.add("\"poll_id\":%lu,\"node_rssi\":%d,\"node_snr_q4\":%d,\"battery_pct\":%u", (unsigned long)b.poll_id,
            b.node_rssi, b.node_snr_q4, b.battery_pct);
      break;
    }
    case MSG_LOCATION: {
      const Location& b = f.body.location;
      o.add("\"lat_e7\":%ld,\"lon_e7\":%ld,\"alt_m\":%d,\"satellites\":%u,\"fix_age_s\":%u", (long)b.lat_e7,
            (long)b.lon_e7, b.alt_m, b.satellites, b.fix_age_s);
      break;
    }
    case MSG_TAG_REPORT: {
      const TagReport& b = f.body.tags;
      o.add("\"lat_e7\":%ld,\"lon_e7\":%ld,\"fix_age_s\":%u,\"tags\":[", (long)b.lat_e7, (long)b.lon_e7,
            b.fix_age_s);
      for (uint8_t i = 0; i < b.count && i < kMaxTagRecords; i++) {
        o.add("%s{\"tag_id\":\"%08lx\",\"rssi\":%d,\"age_s\":%u}", i == 0 ? "" : ",",
              (unsigned long)b.tags[i].tag_id, b.tags[i].rssi, b.tags[i].age_s);
      }
      o.add("]");
      break;
    }
    default:
      break;
  }
  o.add("}");
  if (h.auth) {
    o.add(",\"auth_tag\":\"");
    o.hex(f.auth_tag, kAuthTagSize);
    o.add("\"");
  }
  o.add("}");
  return o.result();
}

}  // namespace proto
}  // namespace solaris
