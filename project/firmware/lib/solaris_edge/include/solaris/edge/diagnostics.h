// Edge diagnostics (T030, T054, T062): fault ERRORs and NETWORK_STATUS.
//
// Faults. Every frame already carries status bit0 (sensor_fault) while a
// reading is bad. On top of that, the node sends ERROR when a fault APPEARS, so
// Home Assistant's hw_fault alert (contracts/home-assistant.md) says what broke:
//   E_HW_FAULT      detail HW_PMU_MISSING      the AXP2101 did not answer (no battery reading)
//                   detail HW_SENSOR_MISSING   a sensor chip did not answer at begin()
//                   detail HW_BROWNOUT_RESET   the last reset was a brownout (battery sagging)
//                   detail HW_CRASH_RESET      the last reset was a panic or a watchdog
//   E_SENSOR_FAULT  detail = sensor_id         a reading failed or is outside its valid range
// One ERROR per fault until it clears: a sensor that stays broken does not send
// an ERROR every 15 minutes. FaultMemory (RTC memory) holds what was reported; a
// cold boot clears it, so after a reboot faults are reported again. A missing
// sensor chip is one HW_SENSOR_MISSING, not one E_SENSOR_FAULT per reading.
// The two reset faults are events: reported once, on the cold boot after them.
// These ERRORs refer to no frame (ref_msg_id 0), and go out with priority 0 and
// an ACK, as the contract says for ERROR.
//
// NETWORK_STATUS (field meaning: binary-protocol.md OQ-10). An Edge's mesh
// starts fresh on every wake-up, so the link to the Gateway is taken at the end
// of each RX window (recordWakeLink(), into RTC memory) and sent with the next
// BATTERY_STATUS, every heartbeat_every_n wake-ups:
//   hops, rssi, snr_q4  from the last Gateway frame heard, on any wake-up;
//                       hops 0xFF and rssi/snr 0 if none was heard since the cold boot
//   neighbor_count      devices heard directly during the last RX window
//   tx_retries          retransmissions since the cold boot
//   tx_drops            sends that got no ACK after every retry, since the cold boot
//
// No Arduino: tested on the PC (pio test -e native).
#pragma once

#include <stdint.h>

#include "solaris/edge/duty_cycle.h"
#include "solaris/edge/sensor_manager.h"
#include "solaris/frame.h"
#include "solaris/mesh_comm.h"

namespace solaris {
namespace edge {

// ERROR detail for E_HW_FAULT.
enum HwFaultDetail {
  HW_PMU_MISSING = 0x0001,
  HW_SENSOR_MISSING = 0x0002,
  HW_BROWNOUT_RESET = 0x0003,
  HW_CRASH_RESET = 0x0004,
};

enum ResetKind {
  RESET_NORMAL,    // power-on, reset button, software restart, deep sleep
  RESET_BROWNOUT,
  RESET_CRASH,     // panic or watchdog
};

struct HealthInput {
  bool cold_boot;
  ResetKind reset;  // only looked at on a cold boot
  bool pmu_ok;
  uint8_t sensors_expected;  // drivers added to the Sensor Manager
  uint8_t sensors_found;     // drivers whose begin() succeeded this wake-up
};

// Faults already reported (RTC memory, zero after a cold boot).
struct FaultMemory {
  uint8_t hw_active;      // bit0 PMU missing, bit1 sensor missing
  uint8_t sensor_active;  // bit i: SensorReport record i (first 8)
};

static const uint8_t kMaxFaultErrors = 4;

struct FaultReport {
  uint8_t count;
  proto::Error errors[kMaxFaultErrors];
  uint8_t dropped;  // new faults beyond kMaxFaultErrors: reported on a later wake-up
};

// Compares this wake-up with `mem`, returns the ERRORs to send and updates `mem`.
FaultReport checkFaults(const HealthInput& health, const SensorReport& report, FaultMemory& mem);

// Sends them (priority 0, ACK). Returns how many the Mesh Comm API accepted.
uint8_t sendFaultErrors(MeshCommBase& comm, const FaultReport& faults);

// ---- NETWORK_STATUS ------------------------------------------------------------

static const uint8_t kHopsUnknown = 0xFF;

// RTC memory, zero after a cold boot.
struct LinkMemory {
  bool recorded;       // at least one RX window was recorded
  bool gateway_heard;  // ever, since the cold boot
  uint8_t hops;
  int8_t rssi;    // dBm
  int8_t snr_q4;  // SNR dB * 4
  uint8_t neighbor_count;
  uint32_t tx_retries;
  uint32_t tx_drops;
};

// What one RX window saw: the Mesh Comm API counters of this wake-up and the
// link to the Gateway (MeshCoreComm::neighbors()).
struct WakeLink {
  uint32_t tx_retries;
  uint32_t delivery_failures;
  bool gateway_heard;
  uint8_t hops;
  float rssi_dbm;
  float snr_db;
  uint8_t neighbor_count;
};

void recordWakeLink(LinkMemory& mem, const WakeLink& wake);

// NETWORK_STATUS goes with BATTERY_STATUS, once there is something to report.
bool networkStatusDue(const WakePlan& plan, const LinkMemory& mem);

proto::NetworkStatus networkStatusFrom(const LinkMemory& mem);

// Sends NETWORK_STATUS (priority 3, no ACK). Returns send()'s result.
int32_t sendNetworkStatus(MeshCommBase& comm, const LinkMemory& mem);

}  // namespace edge
}  // namespace solaris
