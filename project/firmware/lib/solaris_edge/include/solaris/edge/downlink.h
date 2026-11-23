// Gateway -> node frames an Edge node receives in its RX window (T088, T079):
// CONFIG_UPDATE and COMMAND. This file decides what each one does; the firmware
// (src/edge/main.cpp) carries it out (saving, the LED, restarting).
//
// Before a frame gets here, the Mesh Comm API has already checked its auth tag
// (contract rule 4) and sent the ACK the Gateway asked for. So the ACK means
// "received"; a frame the node then rejects gets an ERROR as well, and the
// Gateway marks the command FAILED (data-model.md "Command" state machine).
//
// Rules:
//   CONFIG_UPDATE  applyConfigUpdate() (config_update.h). A config_version that
//                  is not newer is a repeat: nothing changes, no ERROR. Invalid:
//                  ERROR(E_CFG_INVALID), detail = TLV tag of the field
//                  (configFieldTag()), the node keeps its configuration.
//   COMMAND        gw_seq is the Gateway's counter for commands (data-model.md
//                  Command.gw_seq). The node keeps the last one it accepted, in
//                  RTC memory and NVS, because the Mesh Comm API's own replay
//                  state starts fresh on every wake-up.
//                    gw_seq >  last  new command: carry it out, remember gw_seq
//                    gw_seq == last  the same command again (its ACK was lost):
//                                    not run twice, no ERROR
//                    gw_seq <  last  ERROR(E_REPLAY)
//                  The Gateway's first gw_seq is 1. The ERROR detail of a
//                  command is its cmd code.
//     REPORT_NOW     send SENSOR_DATA, BATTERY_STATUS and DEVICE_STATUS now
//     REBOOT         restart after the RX window (so the ACK leaves first)
//     IDENTIFY       blink the LED for a few seconds
//     FACTORY_RESET  erase the configuration, then restart. The identity (so
//                    the device_id) and the last gw_seq stay: replacing a node
//                    is onboarding's job, and forgetting gw_seq would let old
//                    commands be replayed.
//     OTA_BEGIN      ERROR(E_UNSUPPORTED) until OTA exists (T097)
//     anything else  ERROR(E_CMD_UNKNOWN)
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include <stdint.h>

#include "solaris/edge/duty_cycle.h"
#include "solaris/edge/node_config.h"
#include "solaris/frame.h"
#include "solaris/mesh_comm.h"

namespace solaris {
namespace edge {

// What the firmware must do, as bits in DownlinkOutcome.actions.
enum DownlinkAction {
  ACT_SAVE_CONFIG = 0x01,    // the configuration changed: save it to NVS, update the mesh settings
  ACT_REPORT_NOW = 0x02,
  ACT_IDENTIFY = 0x04,
  ACT_REBOOT = 0x08,
  ACT_FACTORY_RESET = 0x10,
};

enum DownlinkResult {
  DL_CONFIG_APPLIED,
  DL_CONFIG_UNCHANGED,  // repeat of a config already applied
  DL_CONFIG_INVALID,    // ERROR(E_CFG_INVALID)
  DL_COMMAND_ACCEPTED,
  DL_COMMAND_DUPLICATE,  // same gw_seq as the last one
  DL_COMMAND_REPLAY,     // older gw_seq: ERROR(E_REPLAY)
  DL_COMMAND_UNKNOWN,    // ERROR(E_CMD_UNKNOWN)
  DL_COMMAND_UNSUPPORTED,  // known but not built yet: ERROR(E_UNSUPPORTED)
  DL_IGNORED,            // not a CONFIG_UPDATE or COMMAND
};

struct DownlinkOutcome {
  DownlinkResult result;
  uint8_t actions;    // DownlinkAction bits
  bool reply_error;   // send `error` to the Gateway
  proto::Error error;
};

// Handles one received frame. Changes `config` (CONFIG_UPDATE applied) and
// `last_gw_seq` (COMMAND accepted, also an unknown one: it was a real command).
DownlinkOutcome handleDownlink(const proto::Frame& frame, NodeConfig& config, uint32_t& last_gw_seq);

// REPORT_NOW: a normal plan for these readings (so a crossed threshold still
// alerts), plus BATTERY_STATUS and DEVICE_STATUS.
WakePlan planReportNow(const NodeConfig& cfg, const SensorReport& report, uint8_t prev_outside_mask);

// Sends an ERROR (priority 0, ACK, per the contract). Returns send()'s result.
int32_t sendError(MeshCommBase& comm, const proto::Error& error);

// The CONFIG_UPDATE TLV tag of a field, for ERROR.detail. 0x00FF for
// FIELD_FORMAT (an item with the wrong length or cut short), 0 for FIELD_NONE.
uint16_t configFieldTag(ConfigField field);

const char* downlinkResultName(DownlinkResult result);
const char* commandName(uint8_t cmd);

}  // namespace edge
}  // namespace solaris
