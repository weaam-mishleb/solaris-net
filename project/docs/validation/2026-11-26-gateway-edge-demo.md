# Validation report: the Gateway with Oshri's `edge_demo` node, 2026-11-26 (night)

**Owner**: Yair (Gateway & Security). **Jira**: SCRUM-34 (sensors), SCRUM-5 (findings for the Edge).
**Firmware**: node `edge_demo` and Gateway board `mesh_test_sink`, both from `main` at `8e2d377`
(before Oshri's driver fixes in PR #46). **Gateway code**: `main` plus PR #45 (USB reconnect).
**Status**: ✅ Every frame from the real Edge node reached MQTT: SENSOR_DATA (20 channels),
LOCATION (outdoors), BATTERY_STATUS. 0 bad frames, 0 contract violations. Two Edge findings and one
demo risk below.

## Setup

| Item | Value |
|---|---|
| Boards | 2 × T-Beam Supreme 433 MHz, stock antennas |
| Node | `631fb25d`, `edge_demo` (wake-up every 30 s, every on-board sensor), on a phone charger |
| Gateway board | `mesh_test_sink` on USB (COM7), Windows laptop; `publish.py --serial COM7 --log …` → local Mosquitto |
| Runs | **indoor**: both boards on a desk; **outdoor**: node on a balcony, screen up, open sky; Gateway indoors |
| Raw data | `raw/2026-11-26-gateway-edge-demo-indoor.jsonl`, `raw/2026-11-26-gateway-edge-demo-gps-shifted.jsonl` |

**Privacy**: in the outdoor log every position was moved by one fixed offset so that the first fix
lands on the team's test position (32.1054, 35.1742). Relative movement is kept; the real place is not
in the repository.

## Results

| Run | Frames | Published | Skipped | Bad | Contract | Delivery (`link_report.py`) | RSSI avg | Latency median |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Indoor, ~3 min | 6 | 6 | 0 | 0 | 0 | 85.7 % (1 seq missing) | −28.3 dBm | 2 s |
| Outdoor, ~10 min | 44 | 44 | 0 | 0 | 0 | 89.8 % (5 seq missing) | −60.2 dBm | 2 s |

Outdoor frames: 20 SENSOR_DATA, 19 LOCATION, 5 BATTERY_STATUS.

**Sensors** (one `sensors` message every 30 s, 20 readings):

| Chip | Channels | Result |
|---|---|---|
| BME280 | temperature, humidity, pressure, altitude (ids 1–4) | ✅ 24.2 °C, 57 %RH, 948.7 hPa, 552 m |
| AXP2101 | battery V, USB V, PMU temperature (10–12) | ✅ 4.18 V, 5.16 V, 62.6 °C |
| ESP32-S3 | processor temperature (13) | ✅ 53.2 °C |
| QMC6310 | magnetic field X/Y/Z, heading (30–33) | ✅ answers; field −35.8 / −45.2 / −83.8 µT (about 100 µT, Earth ≈ 45), so heading needs calibration |
| QMI8658 | acceleration, angular rate, tilt, temperature (20–27) | ❌ never answered: all 8 `null`, `sensors_found` 3 of 4, `status` bit0 `sensor_fault` set |

The Gateway published the failed channels as `null` (contract §3.6), never as 0.

**GPS**: indoors 0 satellites (761 NMEA sentences, so the receiver works), so no LOCATION and no tag
placement. Outdoors: first fix within 31 s of the run start, 6 → 8 satellites, 19 LOCATION messages,
`fix_age_s` 0. Over 10 min the reported position wandered about 25 m, including one ~24 m step at
about 7 min (node next to a building).

**USB reconnect (PR #45)**: the Gateway board's cable was pulled mid-run. `publish.py` printed
`board on COM7 lost (ClearCommError failed (PermissionError(13, …)))`, kept running, and after the
cable was back: `board on COM7 back`, `board clock set`, and `sensors` / `location` continued.

## Findings

1. **IMU (QMI8658) does not answer** on this board: for Oshri. PR #46 (driver retries, data-ready
   fallback, BLDO1) is the follow-up; re-check with the new `sensors` command after it is merged.
2. **Magnetometer field strength about twice Earth's**: heading not trustworthy without calibration.
3. **One frame per battery cycle never arrives** (5 of 5 outdoors, always next to the
   BATTERY_STATUS, no NETWORK_STATUS ever received): systematic, not radio loss. For Oshri/Weaam to
   compare with the node's `sent` counters.
4. **Demo risk: no GPS fix indoors means no node position and no tags on the map** (tags are placed
   at the hearing node's position; `fix_age_s` 65535 → not placed, contract §3.5). The demo needs
   the nodes outdoors (about 10 min before), a fixed position for stationary nodes, or the
   `fake_nodes.py --tags N` fallback.

## Not covered

- Tags from a real BLE beacon (phone in iBeacon mode): next.
- Range (outdoor node ~10 m from the Gateway).
- Oshri's driver fixes (#46), not merged at the time.
