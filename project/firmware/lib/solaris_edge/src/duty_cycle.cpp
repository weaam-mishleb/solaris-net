#include "solaris/edge/duty_cycle.h"

#include <string.h>

namespace solaris {
namespace edge {

// The reading for this sensor in the report, or nullptr if it has none or it failed.
static const proto::SensorRecord* validReading(const SensorReport& report, uint8_t sensor_id) {
  for (uint8_t i = 0; i < report.data.count; i++) {
    const proto::SensorRecord& r = report.data.records[i];
    if (r.sensor_id == sensor_id) return r.value == proto::kSensorReadFailure ? 0 : &r;
  }
  return 0;
}

WakePlan planWake(const NodeConfig& cfg, const SensorReport& report, const WakeContext& ctx) {
  WakePlan p;
  memset(&p, 0, sizeof(p));

  p.sensor_data = report.data.count > 0;
  p.heartbeat = !p.sensor_data;
  p.device_status = ctx.cold_boot;
  uint32_t n = cfg.heartbeat_every_n > 0 ? cfg.heartbeat_every_n : 1;
  p.battery_status = ctx.cold_boot || ctx.wake_count == 0 || (ctx.wake_count - 1) % n == 0;

  p.outside_mask = ctx.prev_outside_mask;
  for (uint8_t i = 0; i < cfg.threshold_count && i < kMaxThresholds && i < 8; i++) {
    const Threshold& t = cfg.thresholds[i];
    const proto::SensorRecord* r = validReading(report, t.sensor_id);
    if (r == 0) continue;  // no reading this time: keep the previous side
    bool outside = r->value < t.low || r->value > t.high;
    uint8_t bit = (uint8_t)(1u << i);
    p.outside_mask = outside ? (uint8_t)(p.outside_mask | bit) : (uint8_t)(p.outside_mask & ~bit);
  }
  p.alert = p.sensor_data && p.outside_mask != ctx.prev_outside_mask;
  return p;
}

MeshConfig edgeMeshConfig(const NodeConfig& cfg) {
  MeshConfig m;
  m.role = ROLE_NODE;
  m.retry_limit = cfg.retry_limit;
  m.ack_policy = cfg.ack_policy;
  m.max_jitter_ms = 0;  // keep one wake-up's frames in seq order, see the header
  return m;
}

SendResult sendWake(MeshCommBase& comm, const WakePlan& plan, const SensorReport& report,
                    const BatteryReading& battery, bool low_battery, const DeviceInfo& device,
                    uint8_t max_sensor_records) {
  if (max_sensor_records < 1 || max_sensor_records > proto::kMaxSensorRecords) {
    max_sensor_records = proto::kMaxSensorRecords;
  }
  SendResult res = {0, 0};
  uint8_t status = report.status;
  if (low_battery) status |= proto::kStatusLowBattery;
  if (plan.alert) status |= proto::kStatusThresholdCrossed;
  comm.setNodeState(status, battery.mv);

  proto::Frame f;
  if (plan.sensor_data) {
    // In order, each reading once; an alert goes out with every part.
    uint8_t start = 0;
    do {
      proto::initFrame(f, proto::MSG_SENSOR_DATA);
      uint8_t n = (uint8_t)(report.data.count - start);
      if (n > max_sensor_records) n = max_sensor_records;
      f.body.sensor.count = n;
      for (uint8_t i = 0; i < n; i++) f.body.sensor.records[i] = report.data.records[start + i];
      (comm.send(f, plan.alert ? SendOptions::alert() : SendOptions()) >= 0) ? res.sent++ : res.refused++;
      start = (uint8_t)(start + n);
    } while (start < report.data.count);
  }
  if (plan.device_status) {
    proto::initFrame(f, proto::MSG_DEVICE_STATUS);
    f.body.device.reset_reason = device.reset_reason;
    f.body.device.uptime_s = device.uptime_s;
    f.body.device.free_heap = device.free_heap;
    f.body.device.state = 0;  // 1 = onboarding, which comes with onboarding (research R4)
    (comm.send(f, SendOptions::reliable()) >= 0) ? res.sent++ : res.refused++;
  }
  if (plan.battery_status) {
    proto::initFrame(f, proto::MSG_BATTERY_STATUS);
    f.body.battery.pct = battery.percent;
    f.body.battery.charging = battery.charging ? 1 : 0;
    f.body.battery.solar_mv = 0;  // no solar input on the reference board
    // With an ACK, like the relay's: the Gateway's ACK carries gw_time, which sets
    // the node's clock (research R6), and shows the link still works.
    (comm.send(f, SendOptions::reliable()) >= 0) ? res.sent++ : res.refused++;
  }
  if (plan.heartbeat) {
    proto::initFrame(f, proto::MSG_HEARTBEAT);
    (comm.send(f) >= 0) ? res.sent++ : res.refused++;
  }
  return res;
}

}  // namespace edge
}  // namespace solaris
