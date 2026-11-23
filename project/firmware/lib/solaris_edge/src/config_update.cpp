#include "solaris/edge/config_update.h"

namespace solaris {
namespace edge {

// Values are little-endian on the wire (binary-protocol.md).
static uint32_t readU32(const uint8_t* p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint16_t readU16(const uint8_t* p) { return (uint16_t)(p[0] | (p[1] << 8)); }

// Expected value length of a known tag, 0 for an unknown tag.
static uint8_t expectedLength(uint8_t tag) {
  switch (tag) {
    case proto::CFG_REPORT_INTERVAL_S: return 4;
    case proto::CFG_HEARTBEAT_EVERY_N: return 1;
    case proto::CFG_LOW_BATT_MV: return 2;
    case proto::CFG_LOW_BATT_INTERVAL_MULT: return 1;
    case proto::CFG_RX_WINDOW_MS: return 2;
    case proto::CFG_RETRY_LIMIT: return 1;
    case proto::CFG_TTL_HOPS: return 1;
    case proto::CFG_ACK_POLICY: return 2;
    case proto::CFG_THRESHOLD: return 9;  // sensor_id u8, low i32, high i32
  }
  return 0;
}

// Replaces this sensor's threshold, or adds it. false if the table is full.
static bool putThreshold(NodeConfig& cfg, const Threshold& t) {
  for (uint8_t i = 0; i < cfg.threshold_count; i++) {
    if (cfg.thresholds[i].sensor_id == t.sensor_id) {
      cfg.thresholds[i] = t;
      return true;
    }
  }
  if (cfg.threshold_count >= kMaxThresholds) return false;
  cfg.thresholds[cfg.threshold_count++] = t;
  return true;
}

static ConfigUpdateOutcome outcome(ConfigUpdateResult r, ConfigField f) {
  ConfigUpdateOutcome o;
  o.result = r;
  o.field = f;
  return o;
}

ConfigUpdateOutcome applyConfigUpdate(const NodeConfig& current, const proto::ConfigUpdate& update,
                                      NodeConfig& out) {
  out = current;
  if (update.config_version <= current.config_version) return outcome(CONFIG_UNCHANGED, FIELD_NONE);

  NodeConfig next = current;
  size_t offset = 0;
  proto::ConfigItem item;
  while (proto::nextConfigItem(update, offset, item)) {
    uint8_t want = expectedLength(item.tag);
    if (want == 0) continue;  // unknown tag: ignored
    if (item.len != want) return outcome(CONFIG_INVALID, FIELD_FORMAT);
    const uint8_t* v = item.value;
    switch (item.tag) {
      case proto::CFG_REPORT_INTERVAL_S: next.report_interval_s = readU32(v); break;
      case proto::CFG_HEARTBEAT_EVERY_N: next.heartbeat_every_n = v[0]; break;
      case proto::CFG_LOW_BATT_MV: next.low_batt_mv = readU16(v); break;
      case proto::CFG_LOW_BATT_INTERVAL_MULT: next.low_batt_interval_mult = v[0]; break;
      case proto::CFG_RX_WINDOW_MS: next.rx_window_ms = readU16(v); break;
      case proto::CFG_RETRY_LIMIT: next.retry_limit = v[0]; break;
      case proto::CFG_TTL_HOPS: next.ttl_hops = v[0]; break;
      case proto::CFG_ACK_POLICY: next.ack_policy = readU16(v); break;
      case proto::CFG_THRESHOLD: {
        Threshold t;
        t.sensor_id = v[0];
        t.low = (int32_t)readU32(v + 1);
        t.high = (int32_t)readU32(v + 5);
        if (!putThreshold(next, t)) return outcome(CONFIG_INVALID, FIELD_THRESHOLD);
        break;
      }
    }
  }
  // nextConfigItem() also stops at an item cut short: then bytes are left over.
  if (offset != update.tlv_len) return outcome(CONFIG_INVALID, FIELD_FORMAT);

  ConfigField bad = validate(next);
  if (bad != FIELD_NONE) return outcome(CONFIG_INVALID, bad);

  next.config_version = update.config_version;
  out = next;
  return outcome(CONFIG_APPLIED, FIELD_NONE);
}

const char* configUpdateResultName(ConfigUpdateResult r) {
  switch (r) {
    case CONFIG_APPLIED: return "applied";
    case CONFIG_UNCHANGED: return "unchanged";
    case CONFIG_INVALID: return "invalid";
  }
  return "unknown";
}

}  // namespace edge
}  // namespace solaris
