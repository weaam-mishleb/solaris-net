# Validation report: the Gateway on real radio frames, 2026-11-24 and 2026-11-25

**Owner**: Yair (Gateway & Security). **Jira**: SCRUM-14 (this record), SCRUM-13 (board time),
SCRUM-15 / SCRUM-23 (LOCATION and tags). **Spec**: 004, FR-005 and FR-007.
**Gateway code**: `gateway/publish.py --serial` from PRs #39–#41 (branch `feature/gateway-sensors`).
**Status**: ✅ Every frame the Gateway board received was translated and published, with no bad
frame and no contract violation. Node position and tags reach MQTT. Found and fixed one clock
problem: nodes took a wrong time from the Gateway board until the PC gave the board its time.

## Setup

| Item | Value |
|---|---|
| Boards | 2 × LilyGO T-Beam Supreme, 433 MHz version, stock antennas, about 1 m apart on a desk |
| Node | `a1be79d8`, firmware `mesh_test_node` (test position 32.1054, 35.1742 and made-up tags `7e570000…`, Weaam's bench firmware) |
| Gateway board | `mesh_test_sink` on USB (COM7), Windows 11 laptop |
| HQ side | `gateway/publish.py --serial COM7 --log <file>` → Mosquitto 2.x on the laptop; `gateway/tools/watch.py` as the subscriber |
| Radio | 433.875 MHz, BW 62.5 kHz, SF8, 10 dBm (field-test settings) |
| Raw data | `raw/2026-11-24-gateway-two-board.jsonl`, `raw/2026-11-25-gateway-location-tags.jsonl`, `raw/2026-11-25-gateway-demo.jsonl`: the board's USB lines kept by `--log` |

## Results

Gateway summaries, replayed from the raw logs with the current code
(`python gateway/publish.py --sink-log <file> --dry-run`):

| Run | Frames | Published | Skipped | Bad frame | Contract violation |
|---|---:|---:|---:|---:|---:|
| 24.11, heartbeat and battery (old firmware) | 6 | 5 | 1 (NETWORK_STATUS) | 0 | 0 |
| 25.11, demo before the presentation | 15 | 14 | 1 (NETWORK_STATUS) | 0 | 0 |
| 25.11, LOCATION and TAG_REPORT, two runs | 18 | 20 | 2 (NETWORK_STATUS) | 0 | 0 |

More messages than frames in the last row: one TAG_REPORT gives one message per tag (3 tags).

Radio link (`python tools/kpi/link_report.py <file>`), all at about 1 m:

| Run | Received | Missing | Delivery | RSSI dBm avg | SNR dB avg | Latency s (median) |
|---|---:|---:|---:|---:|---:|---:|
| 24.11 | 6 | 0 | 100 % | −38.2 | 12.08 | 2 |
| 25.11, run 1 (before the time fix) | 10 | 0 | 100 % | −35.1 | 12.30 | 3 |
| 25.11, run 2 (after the time fix) | 8 | 0 | 100 % | −34.9 | 12.31 | 2 |

What was checked on the subscriber:
- `solaris/nodes/a1be79d8/location`: `lat` 32.1054, `lon` 35.1742, `timestamp` = the fix time.
- `solaris/tags/7e570000/location` … `7e570002`: `heard_by` `a1be79d8`, BLE `rssi` −50 to −56,
  `accuracy_m` 10, `via` `["tag:7e570000", "a1be79d8", "gateway"]`, the frame's `seq_num`.

## Finding: the nodes took a wrong time from the Gateway board

In run 1, node messages were stamped **2025-10-15/16** with `timestamp_source: "node"`.
- The sink puts `gw_time` in every ACK (`MeshCommBase::sendAckFor`, role Gateway) whether or not
  its own clock was ever set, so it sent its unset RTC time.
- The node takes it, and flags its clock as unsynced only below `1700000000` (Nov 2023), so the
  2025 date passed as valid.
- Effect: latency off by a year, tags shown a year old in HA, and with the contract §3.5 "newer
  only" rule a wrong **future** time would block real sightings.

**Fix on the Gateway side** (PR #41, SCRUM-13): `publish.py --serial` sends the sink
`time <unix>` 2 s after opening the port; the board confirms with `{"event":"time"}`. In run 2
(`raw/…location-tags.jsonl` from the `time` line on), the node's first frames (seq 76, 77) still
had the old time; the ACK of the BATTERY_STATUS at seq 77 carried the PC's time, and every frame
from seq 78 on is stamped 2026-11-25, about 2 s before it was received.

**Open for the Mesh layer** (contract §5.5 clock rule): the Gateway role should not send
`gw_time` while its own clock is not set.

## Finding: restarting the Gateway software looks like lost frames

`link_report.py` on the whole 25.11 log gives 60 % delivery: 12 frames missing (seq 64–75).
Those were sent while `publish.py` was stopped between the two runs, so they never reached the
log. Each run alone is 100 %. For the field test: keep `publish.py --serial … --log` running
for the whole test, or cut the log at each restart (the board's `time` line marks one).

## Not covered

- Range: the boards were 1 m apart.
- SENSOR_DATA (`sensors`, PR #41): the bench firmware sends none; to check with Oshri's
  `edge_demo` at the bench test on 27.11.
- Home Assistant display: checked on the MQTT subscriber only.
- The `accuracy_m` table: every tag was at −50 to −56 dBm, so only its first band was used.
