// Start-up helpers shared by the T-Beam firmwares, so every role derives its
// device_id and stores its boot counter the same way.
#pragma once

#include <Identity.h>
#include <Preferences.h>
#include <stdint.h>

namespace solaris {

// 32 hex characters -> 16 bytes. False unless the text is exactly that.
bool parseHexKey(const char* hex, uint8_t out[16]);

// Stable 32-bit ID from the factory MAC. Interim: data-model.md derives
// device_id from the node's Ed25519 key once Device ID (T026) exists.
uint32_t deriveDeviceId();

// Boot counter in NVS (research R3: epoch). Minimal version; the Edge sequence
// manager (T028) replaces it. `prefs` must already be open.
uint16_t nextBootEpoch(Preferences& prefs);
void saveEpoch(Preferences& prefs, uint16_t epoch);

// The MeshCore identity (Ed25519 key pair) kept in NVS, so the device keeps the
// same path hash across reboots and routes learned through it stay valid (the
// relay needs this; T040 will for Edges too). `fresh` creates one on first
// boot, e.g. the variant's radio_new_identity(). Stored in plain NVS for now;
// encrypted NVS comes with the partition table (T003) and research R4.
mesh::LocalIdentity loadOrCreateIdentity(Preferences& prefs, mesh::LocalIdentity (*fresh)());

}  // namespace solaris
