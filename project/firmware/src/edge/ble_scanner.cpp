#include "ble_scanner.h"

#include <Arduino.h>
#include <BLEAdvertisedDevice.h>
#include <BLEDevice.h>
#include <BLEScan.h>

namespace edge_ble {

static BLEScan* scan = NULL;
static solaris::edge::TagTable* target = NULL;
static solaris::edge::TagFilter tag_filter;
static volatile bool done = true;
static volatile uint32_t seen = 0;

// Runs in the Bluetooth task, once per advertisement (duplicates included, so a
// tag's RSSI is updated all through the scan). The main task does not touch the
// table until done is set.
class TagCallbacks : public BLEAdvertisedDeviceCallbacks {
  void onResult(BLEAdvertisedDevice device) override {
    seen++;
    uint32_t id = 0;
    if (target != NULL &&
        solaris::edge::tagFromAdvertisement(device.getPayload(), device.getPayloadLength(), tag_filter,
                                            id) != solaris::edge::TAG_NONE) {
      target->heard(id, device.getRSSI(), millis());
    }
  }
};
static TagCallbacks callbacks;

static void onScanComplete(BLEScanResults) { done = true; }

bool startScan(uint32_t ms, const solaris::edge::TagFilter& filter, solaris::edge::TagTable& table) {
  if (scan == NULL) {
    BLEDevice::init("");
    scan = BLEDevice::getScan();
    if (scan == NULL) return false;
    // Passive (no scan requests: beacons put everything in the advertisement),
    // listening all the time.
    scan->setActiveScan(false);
    scan->setInterval(100);
    scan->setWindow(99);
    scan->setAdvertisedDeviceCallbacks(&callbacks, true);
  }
  tag_filter = filter;
  table.clear();
  target = &table;
  seen = 0;
  done = false;
  uint32_t seconds = (ms + 999) / 1000;
  if (!scan->start(seconds, onScanComplete, false)) {
    done = true;
    return false;
  }
  return true;
}

bool scanDone() {
  if (done && scan != NULL) scan->clearResults();  // the stack keeps every device it saw
  return done;
}

uint32_t advertisementsSeen() { return seen; }

}  // namespace edge_ble
