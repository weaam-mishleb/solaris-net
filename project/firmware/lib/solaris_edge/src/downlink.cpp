#include "solaris/edge/downlink.h"

#include <string.h>

#include "solaris/edge/config_update.h"

namespace solaris {
namespace edge {

static DownlinkOutcome outcome(DownlinkResult r, uint8_t actions = 0) {
  DownlinkOutcome o;
  memset(&o, 0, sizeof(o));
  o.result = r;
  o.actions = actions;
  return o;
}

static DownlinkOutcome withError(DownlinkResult r, const proto::Frame& f, uint16_t code, uint16_t detail) {
  DownlinkOutcome o = outcome(r);
  o.reply_error = true;
  o.error.ref_msg_id = f.header.msg_id;
  o.error.code = code;
  o.error.detail = detail;
  return o;
}

static DownlinkOutcome handleConfig(const proto::Frame& f, NodeConfig& config) {
  NodeConfig next;
  ConfigUpdateOutcome c = applyConfigUpdate(config, f.body.config, next);
  switch (c.result) {
    case CONFIG_APPLIED:
      config = next;
      return outcome(DL_CONFIG_APPLIED, ACT_SAVE_CONFIG);
    case CONFIG_UNCHANGED:
      return outcome(DL_CONFIG_UNCHANGED);
    case CONFIG_INVALID:
    default:
      return withError(DL_CONFIG_INVALID, f, proto::E_CFG_INVALID, configFieldTag(c.field));
  }
}

static DownlinkOutcome handleCommand(const proto::Frame& f, uint32_t& last_gw_seq) {
  const proto::Command& c = f.body.command;
  if (c.gw_seq == last_gw_seq) return outcome(DL_COMMAND_DUPLICATE);
  if (c.gw_seq < last_gw_seq) return withError(DL_COMMAND_REPLAY, f, proto::E_REPLAY, c.cmd);
  last_gw_seq = c.gw_seq;

  switch (c.cmd) {
    case proto::CMD_REPORT_NOW: return outcome(DL_COMMAND_ACCEPTED, ACT_REPORT_NOW);
    case proto::CMD_REBOOT: return outcome(DL_COMMAND_ACCEPTED, ACT_REBOOT);
    case proto::CMD_IDENTIFY: return outcome(DL_COMMAND_ACCEPTED, ACT_IDENTIFY);
    case proto::CMD_FACTORY_RESET: return outcome(DL_COMMAND_ACCEPTED, ACT_FACTORY_RESET);
    case proto::CMD_OTA_BEGIN:
      return withError(DL_COMMAND_UNSUPPORTED, f, proto::E_UNSUPPORTED, c.cmd);
    default:
      return withError(DL_COMMAND_UNKNOWN, f, proto::E_CMD_UNKNOWN, c.cmd);
  }
}

DownlinkOutcome handleDownlink(const proto::Frame& f, NodeConfig& config, uint32_t& last_gw_seq) {
  switch (f.header.msg_type) {
    case proto::MSG_CONFIG_UPDATE: return handleConfig(f, config);
    case proto::MSG_COMMAND: return handleCommand(f, last_gw_seq);
    default: return outcome(DL_IGNORED);
  }
}

WakePlan planReportNow(const NodeConfig& cfg, const SensorReport& report, uint8_t prev_outside_mask) {
  WakeContext ctx;
  ctx.cold_boot = false;
  ctx.wake_count = 1;
  ctx.prev_outside_mask = prev_outside_mask;
  WakePlan p = planWake(cfg, report, ctx);
  p.battery_status = true;
  p.device_status = true;
  return p;
}

int32_t sendError(MeshCommBase& comm, const proto::Error& error) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_ERROR);
  f.body.error = error;
  return comm.send(f);
}

uint16_t configFieldTag(ConfigField field) {
  switch (field) {
    case FIELD_NONE: return 0;
    case FIELD_REPORT_INTERVAL_S: return proto::CFG_REPORT_INTERVAL_S;
    case FIELD_HEARTBEAT_EVERY_N: return proto::CFG_HEARTBEAT_EVERY_N;
    case FIELD_LOW_BATT_MV: return proto::CFG_LOW_BATT_MV;
    case FIELD_LOW_BATT_INTERVAL_MULT: return proto::CFG_LOW_BATT_INTERVAL_MULT;
    case FIELD_RX_WINDOW_MS: return proto::CFG_RX_WINDOW_MS;
    case FIELD_RETRY_LIMIT: return proto::CFG_RETRY_LIMIT;
    case FIELD_TTL_HOPS: return proto::CFG_TTL_HOPS;
    case FIELD_THRESHOLD: return proto::CFG_THRESHOLD;
    case FIELD_FORMAT:
    default: return 0x00FF;
  }
}

const char* downlinkResultName(DownlinkResult r) {
  switch (r) {
    case DL_CONFIG_APPLIED: return "applied";
    case DL_CONFIG_UNCHANGED: return "unchanged";
    case DL_CONFIG_INVALID: return "invalid";
    case DL_COMMAND_ACCEPTED: return "accepted";
    case DL_COMMAND_DUPLICATE: return "duplicate";
    case DL_COMMAND_REPLAY: return "replay";
    case DL_COMMAND_UNKNOWN: return "unknown";
    case DL_COMMAND_UNSUPPORTED: return "unsupported";
    case DL_IGNORED: return "ignored";
  }
  return "?";
}

const char* commandName(uint8_t cmd) {
  switch (cmd) {
    case proto::CMD_REPORT_NOW: return "report_now";
    case proto::CMD_REBOOT: return "reboot";
    case proto::CMD_IDENTIFY: return "identify";
    case proto::CMD_OTA_BEGIN: return "ota_begin";
    case proto::CMD_FACTORY_RESET: return "factory_reset";
  }
  return "unknown";
}

}  // namespace edge
}  // namespace solaris
