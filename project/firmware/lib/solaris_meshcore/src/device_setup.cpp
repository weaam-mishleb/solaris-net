#include "solaris/device_setup.h"

#include <Arduino.h>
#include <Utils.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

namespace solaris {

bool parseHexKey(const char* hex, uint8_t out[16]) {
  if (hex == NULL || strlen(hex) != 32) return false;
  for (int i = 0; i < 16; i++) {
    char pair[3] = {hex[2 * i], hex[2 * i + 1], 0};
    char* end = NULL;
    long v = strtol(pair, &end, 16);
    if (end != pair + 2) return false;
    out[i] = (uint8_t)v;
  }
  return true;
}

uint32_t deriveDeviceId() {
  uint64_t mac = ESP.getEfuseMac();
  uint8_t mac_bytes[6];
  for (int i = 0; i < 6; i++) mac_bytes[i] = (uint8_t)(mac >> (8 * i));
  uint8_t h[4];
  mesh::Utils::sha256(h, sizeof(h), mac_bytes, sizeof(mac_bytes));
  uint32_t id = (uint32_t)h[0] | ((uint32_t)h[1] << 8) | ((uint32_t)h[2] << 16) | ((uint32_t)h[3] << 24);
  return id == 0 ? 1 : id;
}

uint32_t deviceIdFromPublicKey(const uint8_t pub_key[PUB_KEY_SIZE]) {
  uint8_t h[4];
  mesh::Utils::sha256(h, sizeof(h), pub_key, PUB_KEY_SIZE);
  uint32_t id = (uint32_t)h[0] | ((uint32_t)h[1] << 8) | ((uint32_t)h[2] << 16) | ((uint32_t)h[3] << 24);
  return id == 0 ? 1 : id;
}

uint16_t nextBootEpoch(Preferences& prefs) {
  uint16_t epoch = (uint16_t)(prefs.getUShort("epoch", 0) + 1);
  prefs.putUShort("epoch", epoch);
  return epoch;
}

void saveEpoch(Preferences& prefs, uint16_t epoch) { prefs.putUShort("epoch", epoch); }

mesh::LocalIdentity loadOrCreateIdentity(Preferences& prefs, mesh::LocalIdentity (*fresh)()) {
  uint8_t buf[PRV_KEY_SIZE + PUB_KEY_SIZE];
  mesh::LocalIdentity id;
  if (prefs.getBytes("mc_identity", buf, sizeof(buf)) == sizeof(buf)) {
    id.readFrom(buf, sizeof(buf));
    return id;
  }
  id = fresh();
  size_t len = id.writeTo(buf, sizeof(buf));
  prefs.putBytes("mc_identity", buf, len);
  return id;
}

void advertName(uint32_t device_id, const char* name, char out[kAdvertNameMax + 1]) {
  int n = snprintf(out, kAdvertNameMax + 1, "SOL-%08lx", (unsigned long)device_id);
  if (name != NULL && name[0] != 0 && n + 1 < (int)kAdvertNameMax) {
    size_t room = kAdvertNameMax - (size_t)n - 1;
    size_t len = strlen(name);
    if (len > room) len = room;
    // Do not cut a UTF-8 character in half.
    while (len > 0 && ((uint8_t)name[len] & 0xC0) == 0x80) len--;
    out[n] = ' ';
    memcpy(out + n + 1, name, len);
    out[n + 1 + len] = 0;
  }
}

}  // namespace solaris
