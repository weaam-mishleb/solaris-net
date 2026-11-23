// Config Manager, the part with no hardware: applying a CONFIG_UPDATE to the
// node's configuration (binary-protocol.md "Config TLV items", data-model.md
// "Node Configuration"). Saving it is in src/edge/config_store.*.
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include "solaris/edge/node_config.h"
#include "solaris/frame.h"

namespace solaris {
namespace edge {

enum ConfigUpdateResult {
  CONFIG_APPLIED,    // out holds the new configuration; save it
  CONFIG_UNCHANGED,  // config_version is not newer than the current one (a repeat): ACK, change nothing
  CONFIG_INVALID,    // rejected as a whole: reply ERROR(E_CFG_INVALID), keep the current one
};

struct ConfigUpdateOutcome {
  ConfigUpdateResult result;
  ConfigField field;  // which field made it invalid, FIELD_NONE otherwise
};

// Applies the TLV items of `update` on top of `current` and writes the result to
// `out` (always a valid configuration: on CONFIG_UNCHANGED or CONFIG_INVALID it
// is `current`). Rules from the contract:
//   - unknown tags are ignored (forward compatibility);
//   - a known tag with the wrong length, or an item cut short -> invalid;
//   - any value out of range -> the whole update is rejected;
//   - a threshold item replaces that sensor's threshold, or adds one.
ConfigUpdateOutcome applyConfigUpdate(const NodeConfig& current, const proto::ConfigUpdate& update,
                                      NodeConfig& out);

const char* configUpdateResultName(ConfigUpdateResult r);

}  // namespace edge
}  // namespace solaris
