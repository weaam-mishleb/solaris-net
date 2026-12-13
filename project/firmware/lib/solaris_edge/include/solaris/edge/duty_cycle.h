// Edge duty cycle (FR-001): Wake -> Health -> Read -> Thresholds -> TX -> RX
// window -> Sleep. This file is the part with no hardware:
//   planWake()  decides what this wake-up sends (Thresholds step);
//   sendWake()  builds those frames and sends them through the Mesh Comm API (TX).
// The firmware (src/edge/main.cpp) does the rest: powering things, running the
// mesh during the RX window, sleeping.
//
// What a wake-up sends:
//   SENSOR_DATA      every wake-up that has readings. As an alert (priority 0 +
//                    ACK, SendOptions::alert()) when a threshold was crossed.
//   HEARTBEAT        instead, when there are no readings at all: the node still
//                    shows it is alive (spec US1 scenario 2).
//   BATTERY_STATUS   on the first wake-up after a cold boot, then every
//                    heartbeat_every_n wake-ups (FR-004 health reports), with an
//                    ACK whose gw_time sets the node's clock. This is also what
//                    the Gateway's MQTT v0.1 translation shows in Home Assistant.
//   DEVICE_STATUS    on the first wake-up after a cold boot (reset reason).
//
// "Crossed" means the reading moved across a bound since the last wake-up,
// in either direction, so a value that stays out of range raises one alert, not
// one per wake-up. A failed reading keeps the previous side.
//
// No Arduino: tested on the PC against the mock mesh (pio test -e native).
#pragma once

#include <stdint.h>

#include "solaris/edge/node_config.h"
#include "solaris/edge/power_policy.h"
#include "solaris/edge/sensor_manager.h"
#include "solaris/mesh_comm.h"

namespace solaris {
namespace edge {

struct WakeContext {
  bool cold_boot;             // first wake-up since power-on or reset
  uint32_t wake_count;        // 1 on the first wake-up after a cold boot
  uint8_t prev_outside_mask;  // bit i: thresholds[i] was out of range last time (RTC memory)
};

struct WakePlan {
  bool sensor_data;
  bool alert;
  bool heartbeat;
  bool battery_status;
  bool device_status;
  uint8_t outside_mask;  // keep in RTC memory for the next wake-up
};

WakePlan planWake(const NodeConfig& cfg, const SensorReport& report, const WakeContext& ctx);

// Mesh Comm API settings for an Edge node, from its configuration: node role,
// retry_limit and ack_policy from the config, and NO random send delay.
//
// Why no jitter: MeshCommBase gives a frame its seq when send() is called but
// delays priority 2-3 frames by a random 0..max_jitter_ms. Several frames sent
// in one wake-up can then leave out of seq order, and the Gateway's replay
// window drops the older one as late (found by test_routine_wake_reaches_the_gateway).
// With no jitter the transport keeps them in order. Edge wake-up times differ
// per node anyway, so the spread jitter gives matters little here.
MeshConfig edgeMeshConfig(const NodeConfig& cfg);

struct DeviceInfo {
  uint8_t reset_reason;
  uint32_t uptime_s;
  uint32_t free_heap;
};

struct SendResult {
  uint8_t sent;     // frames accepted by the Mesh Comm API
  uint8_t refused;  // frames it refused (negative send() result)
};

// Sets the header state every frame carries (status bits, battery_mv), then
// sends the planned frames, the alert first.
//   SENSOR_DATA      in frames of at most max_sensor_records readings (SCRUM-37:
//                    10 keeps a frame under the 400 ms dwell limit at 917-920 MHz,
//                    SF8/125). Default: all in one frame.
//   DEVICE_STATUS    with an ACK: it carries the reset reason after a cold boot,
//                    the one frame that says why a node restarted (SCRUM-40).
//   BATTERY_STATUS   with an ACK, whose gw_time sets the clock.
SendResult sendWake(MeshCommBase& comm, const WakePlan& plan, const SensorReport& report,
                    const BatteryReading& battery, bool low_battery, const DeviceInfo& device,
                    uint8_t max_sensor_records = proto::kMaxSensorRecords);

}  // namespace edge
}  // namespace solaris
