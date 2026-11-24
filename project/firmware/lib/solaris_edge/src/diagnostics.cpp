#include "solaris/edge/diagnostics.h"

#include <math.h>
#include <string.h>

namespace solaris {
namespace edge {

static const uint8_t kHwPmuBit = 0x01;
static const uint8_t kHwSensorBit = 0x02;

static void add(FaultReport& r, uint16_t code, uint16_t detail) {
  if (r.count >= kMaxFaultErrors) {
    r.dropped++;
    return;
  }
  proto::Error& e = r.errors[r.count++];
  e.ref_msg_id = 0;  // not about a frame the Gateway sent
  e.code = code;
  e.detail = detail;
}

// A lasting fault: report when it appears, forget it when it clears. A fault
// that did not fit in this wake-up's ERRORs stays unreported, so it goes next time.
static void lasting(FaultReport& r, uint8_t& active, uint8_t bit, bool present, uint16_t code, uint16_t detail) {
  if (!present) {
    active &= (uint8_t)~bit;
    return;
  }
  if (active & bit) return;
  if (r.count < kMaxFaultErrors) active |= bit;
  add(r, code, detail);
}

FaultReport checkFaults(const HealthInput& h, const SensorReport& report, FaultMemory& mem) {
  FaultReport r;
  memset(&r, 0, sizeof(r));

  if (h.cold_boot && h.reset == RESET_BROWNOUT) add(r, proto::E_HW_FAULT, HW_BROWNOUT_RESET);
  if (h.cold_boot && h.reset == RESET_CRASH) add(r, proto::E_HW_FAULT, HW_CRASH_RESET);

  lasting(r, mem.hw_active, kHwPmuBit, !h.pmu_ok, proto::E_HW_FAULT, HW_PMU_MISSING);
  bool sensor_missing = h.sensors_found < h.sensors_expected;
  lasting(r, mem.hw_active, kHwSensorBit, sensor_missing, proto::E_HW_FAULT, HW_SENSOR_MISSING);

  for (uint8_t i = 0; i < 8; i++) {
    uint8_t bit = (uint8_t)(1u << i);
    bool faulty = i < report.data.count && (report.fault_mask & bit);
    if (faulty && sensor_missing) {
      mem.sensor_active |= bit;  // covered by HW_SENSOR_MISSING
      continue;
    }
    lasting(r, mem.sensor_active, bit, faulty, proto::E_SENSOR_FAULT, report.data.records[i].sensor_id);
  }
  return r;
}

uint8_t sendFaultErrors(MeshCommBase& comm, const FaultReport& faults) {
  uint8_t sent = 0;
  for (uint8_t i = 0; i < faults.count; i++) {
    proto::Frame f;
    proto::initFrame(f, proto::MSG_ERROR);
    f.body.error = faults.errors[i];
    if (comm.send(f) >= 0) sent++;
  }
  return sent;
}

// ---- NETWORK_STATUS ------------------------------------------------------------

static int8_t clampI8(float v) {
  if (isnan(v)) return 0;
  if (v > 127) return 127;
  if (v < -128) return -128;
  return (int8_t)lroundf(v);
}

static uint16_t clampU16(uint32_t v) { return v > 0xFFFF ? 0xFFFF : (uint16_t)v; }

void recordWakeLink(LinkMemory& mem, const WakeLink& w) {
  mem.recorded = true;
  mem.neighbor_count = w.neighbor_count;
  mem.tx_retries += w.tx_retries;
  mem.tx_drops += w.delivery_failures;
  if (w.gateway_heard) {
    mem.gateway_heard = true;
    mem.hops = w.hops;
    mem.rssi = clampI8(w.rssi_dbm);
    mem.snr_q4 = clampI8(w.snr_db * 4);
  }
}

bool networkStatusDue(const WakePlan& plan, const LinkMemory& mem) { return plan.battery_status && mem.recorded; }

proto::NetworkStatus networkStatusFrom(const LinkMemory& mem) {
  proto::NetworkStatus n;
  memset(&n, 0, sizeof(n));
  n.hops = mem.gateway_heard ? mem.hops : kHopsUnknown;
  n.rssi = mem.rssi;
  n.snr_q4 = mem.snr_q4;
  n.neighbor_count = mem.neighbor_count;
  n.tx_retries = clampU16(mem.tx_retries);
  n.tx_drops = clampU16(mem.tx_drops);
  return n;
}

int32_t sendNetworkStatus(MeshCommBase& comm, const LinkMemory& mem) {
  proto::Frame f;
  proto::initFrame(f, proto::MSG_NETWORK_STATUS);
  f.body.network = networkStatusFrom(mem);
  return comm.send(f);
}

}  // namespace edge
}  // namespace solaris
