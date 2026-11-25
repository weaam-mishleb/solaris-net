// Config Manager, storage half: the node configuration in NVS, so it survives a
// power cut or a reflash of the same layout. Applying a CONFIG_UPDATE is in
// lib/solaris_edge config_update.h (tested on the PC).
//
// Uses the "solaris" Preferences namespace that the Mesh start-up helpers
// (solaris/device_setup.h) also use; the keys here start with "edge_".
#pragma once

#include <Preferences.h>

#include "solaris/edge/node_config.h"

namespace edge_store {

// The saved configuration if there is one, it has this firmware's layout and it
// passes validate(); otherwise the defaults. `from_nvs` tells which.
solaris::edge::NodeConfig loadConfig(Preferences& prefs, bool& from_nvs);

bool saveConfig(Preferences& prefs, const solaris::edge::NodeConfig& cfg);

// Back to the defaults (serial command "cfg reset", COMMAND FACTORY_RESET).
void eraseConfig(Preferences& prefs);

// The last COMMAND gw_seq accepted (lib/solaris_edge downlink.h), 0 = none.
// Written only when a command arrives, never erased: forgetting it would let
// old commands be replayed.
uint32_t loadGwSeq(Preferences& prefs);
bool saveGwSeq(Preferences& prefs, uint32_t gw_seq);

}  // namespace edge_store
