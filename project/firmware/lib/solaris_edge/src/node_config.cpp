#include "solaris/edge/node_config.h"

#include <string.h>

#include "solaris/frame.h"

namespace solaris {
namespace edge {

NodeConfig defaultNodeConfig() {
  NodeConfig c;
  memset(&c, 0, sizeof(c));  // no thresholds; also zeroes padding, so a saved blob is stable
  c.config_version = 1;
  c.report_interval_s = 900;
  c.heartbeat_every_n = 4;
  c.low_batt_mv = 3400;
  c.low_batt_interval_mult = 4;
  c.rx_window_ms = 1500;
  c.retry_limit = 3;
  c.ttl_hops = 6;
  c.ack_policy = proto::defaultAckPolicy();
  return c;
}

ConfigField validate(const NodeConfig& cfg) {
  if (!kReportIntervalS.contains(cfg.report_interval_s)) return FIELD_REPORT_INTERVAL_S;
  if (!kHeartbeatEveryN.contains(cfg.heartbeat_every_n)) return FIELD_HEARTBEAT_EVERY_N;
  if (!kLowBattMv.contains(cfg.low_batt_mv)) return FIELD_LOW_BATT_MV;
  if (!kLowBattIntervalMult.contains(cfg.low_batt_interval_mult)) return FIELD_LOW_BATT_INTERVAL_MULT;
  if (!kRxWindowMs.contains(cfg.rx_window_ms)) return FIELD_RX_WINDOW_MS;
  if (!kRetryLimit.contains(cfg.retry_limit)) return FIELD_RETRY_LIMIT;
  if (!kTtlHops.contains(cfg.ttl_hops)) return FIELD_TTL_HOPS;
  if (cfg.threshold_count > kMaxThresholds) return FIELD_THRESHOLD;
  for (uint8_t i = 0; i < cfg.threshold_count; i++) {
    if (cfg.thresholds[i].low >= cfg.thresholds[i].high) return FIELD_THRESHOLD;
  }
  return FIELD_NONE;
}

const Threshold* findThreshold(const NodeConfig& cfg, uint8_t sensor_id) {
  for (uint8_t i = 0; i < cfg.threshold_count && i < kMaxThresholds; i++) {
    if (cfg.thresholds[i].sensor_id == sensor_id) return &cfg.thresholds[i];
  }
  return 0;
}

const char* configFieldName(ConfigField field) {
  switch (field) {
    case FIELD_NONE: return "none";
    case FIELD_REPORT_INTERVAL_S: return "report_interval_s";
    case FIELD_HEARTBEAT_EVERY_N: return "heartbeat_every_n";
    case FIELD_LOW_BATT_MV: return "low_batt_mv";
    case FIELD_LOW_BATT_INTERVAL_MULT: return "low_batt_interval_mult";
    case FIELD_RX_WINDOW_MS: return "rx_window_ms";
    case FIELD_RETRY_LIMIT: return "retry_limit";
    case FIELD_TTL_HOPS: return "ttl_hops";
    case FIELD_THRESHOLD: return "threshold";
    case FIELD_FORMAT: return "format";
  }
  return "unknown";
}

uint32_t effectiveIntervalS(const NodeConfig& cfg, bool low_battery) {
  if (!low_battery) return cfg.report_interval_s;
  // 86,400 s x 16 fits easily in 32 bits, so no overflow check is needed.
  return cfg.report_interval_s * cfg.low_batt_interval_mult;
}

}  // namespace edge
}  // namespace solaris
