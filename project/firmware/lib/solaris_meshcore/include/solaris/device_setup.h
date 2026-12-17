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

// data-model.md Node.device_id (T026): the first 4 bytes of SHA-256 of the
// node's Ed25519 public key, read little-endian like every header field. 0 is
// not used. The Edge uses it; the other roles can move to it from deriveDeviceId().
uint32_t deviceIdFromPublicKey(const uint8_t pub_key[PUB_KEY_SIZE]);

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

// Advert name: "SOL-<device_id, 8 hex>" and, if given, " <name>", cut to fit
// MeshCore's 31 characters. HQ reads the device_id back with ^SOL-([0-9a-f]{8}).
const size_t kAdvertNameMax = 31;
void advertName(uint32_t device_id, const char* name, char out[kAdvertNameMax + 1]);

}  // namespace solaris
