// Edge Node configuration: the values a CONFIG_UPDATE can change, with their
// defaults and allowed ranges.
//
// Single source (constitution III) for the Edge layer. The values come from
// specs/001-sensor-mesh-network/data-model.md, "Node Configuration". The TLV tags
// that carry them over the air are in solaris/frame.h (CFG_*), owned by the
// protocol library, and are not repeated here.
//
// No Arduino: this builds and is tested on the PC (pio test -e native).
#pragma once

#include <stdint.h>

namespace solaris {
namespace edge {

// Alert bounds for one sensor, in the protocol's scaled units (e.g. 10^-2 degC).
// A reading outside [low, high] is a threshold crossing (FR-003).
struct Threshold {
  uint8_t sensor_id;
  int32_t low;
  int32_t high;
};

const uint8_t kMaxThresholds = 4;

struct NodeConfig {
  uint16_t config_version;
  uint32_t report_interval_s;
  uint8_t heartbeat_every_n;
  uint16_t low_batt_mv;
  uint8_t low_batt_interval_mult;
  uint16_t rx_window_ms;
  uint8_t retry_limit;
  uint8_t ttl_hops;
  uint16_t ack_policy;  // bit n = ACK msg_type n by default
  uint8_t threshold_count;
  Threshold thresholds[kMaxThresholds];  // none by default (data-model.md)
};

// Allowed range of one field, inclusive on both ends.
struct Range {
  uint32_t min;
  uint32_t max;
  bool contains(uint32_t v) const { return v >= min && v <= max; }
};

const Range kReportIntervalS = {60, 86400};
const Range kHeartbeatEveryN = {1, 96};
const Range kLowBattMv = {2800, 4200};
const Range kLowBattIntervalMult = {1, 16};
const Range kRxWindowMs = {200, 10000};
const Range kRetryLimit = {0, 8};
const Range kTtlHops = {1, 16};

// Data-model defaults. ack_policy is the protocol's contract default.
NodeConfig defaultNodeConfig();

// Which field failed validation, so the caller can log it.
enum ConfigField {
  FIELD_NONE = 0,
  FIELD_REPORT_INTERVAL_S,
  FIELD_HEARTBEAT_EVERY_N,
  FIELD_LOW_BATT_MV,
  FIELD_LOW_BATT_INTERVAL_MULT,
  FIELD_RX_WINDOW_MS,
  FIELD_RETRY_LIMIT,
  FIELD_TTL_HOPS,
  FIELD_THRESHOLD,  // low >= high, or more than kMaxThresholds
  FIELD_FORMAT,     // CONFIG_UPDATE item with the wrong length, or cut short
};

// FIELD_NONE if every field is inside its range, otherwise the first field that
// is not. A config that fails is rejected as a whole (E_CFG_INVALID) and the
// node keeps its previous one (data-model.md).
ConfigField validate(const NodeConfig& cfg);

const char* configFieldName(ConfigField field);

// The threshold for this sensor, or nullptr if it has none.
const Threshold* findThreshold(const NodeConfig& cfg, uint8_t sensor_id);

// Seconds until the next wake-up: report_interval_s, multiplied by
// low_batt_interval_mult while the battery is low (FR-004).
uint32_t effectiveIntervalS(const NodeConfig& cfg, bool low_battery);

}  // namespace edge
}  // namespace solaris
