#include "solaris/edge/node_config.h"

#include "solaris/frame.h"

namespace solaris {
namespace edge {

NodeConfig defaultNodeConfig() {
  NodeConfig c;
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
  return FIELD_NONE;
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
