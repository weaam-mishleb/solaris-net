#include "config_store.h"

#include <string.h>

using solaris::edge::NodeConfig;

namespace edge_store {

static const char* kKey = "edge_cfg";

// Bump when NodeConfig changes shape, so an old blob is not read as a new one.
static const uint16_t kLayout = 1;

struct Stored {
  uint16_t layout;
  uint16_t size;
  NodeConfig cfg;
};

NodeConfig loadConfig(Preferences& prefs, bool& from_nvs) {
  from_nvs = false;
  Stored s;
  if (prefs.getBytes(kKey, &s, sizeof(s)) == sizeof(s) && s.layout == kLayout &&
      s.size == sizeof(NodeConfig) && solaris::edge::validate(s.cfg) == solaris::edge::FIELD_NONE) {
    from_nvs = true;
    return s.cfg;
  }
  return solaris::edge::defaultNodeConfig();
}

bool saveConfig(Preferences& prefs, const NodeConfig& cfg) {
  Stored s;
  memset(&s, 0, sizeof(s));
  s.layout = kLayout;
  s.size = sizeof(NodeConfig);
  s.cfg = cfg;
  return prefs.putBytes(kKey, &s, sizeof(s)) == sizeof(s);
}

void eraseConfig(Preferences& prefs) { prefs.remove(kKey); }

static const char* kGwSeqKey = "edge_gwseq";

uint32_t loadGwSeq(Preferences& prefs) { return prefs.getUInt(kGwSeqKey, 0); }

bool saveGwSeq(Preferences& prefs, uint32_t gw_seq) { return prefs.putUInt(kGwSeqKey, gw_seq) == sizeof(uint32_t); }

}  // namespace edge_store
