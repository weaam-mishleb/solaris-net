# Validation report: LOCATION and TAG_REPORT over the air, 433 and 918 MHz, 2026-11-25

**Owner**: Weaam (Mesh). **Jira**: SCRUM-24 (frames), SCRUM-27 (bench test, Mesh side), SCRUM-32 (917–920 MHz).
**Firmware**: `mesh_test_node` / `mesh_test_sink` and the `*_918` envs, branch `feature/mesh-bench-location-918`
(on top of `feature/protocol-location-tags`).
**Status**: ✅ Both new frame types cross the radio intact at 433 MHz and at 918.5 MHz, with no lost frames.
The 433 MHz boards lose about 77 dB at 918.5 MHz, so 917–920 MHz needs the 915 MHz board version.

## Setup

| Item | Value |
|---|---|
| Boards | 2 × LilyGO T-Beam Supreme, 433 MHz version, stock antennas, about 1 m apart on a desk, on USB power (no battery, so `battery_mv` 0) |
| Node | `e190d5d7`, USB `usbmodem101` |
| Sink | `d29efae8`, USB `usbmodem1101` |
| Frames | The test node has no GPS or BLE code, so it sends a **fixed test position** (32.1054, 35.1742, 4 "satellites") and made-up tags `7e570000…`. Each is logged with `"test":true` |
| Capture | 100 s of both boards' USB JSON, with scripted commands: `id`, `tags 22` at 40 s, `loc` at 55 s, `status` at 92 s |

## Test 1: 433.875 MHz, BW 62.5 kHz, SF8, 10 dBm (the field-test settings)

| What | Result |
|---|---|
| LOCATION | received twice, every field exact: `lat_e7` 321054000, `lon_e7` 351742000, `alt_m` 0, `satellites` 4, `fix_age_s` 0 |
| TAG_REPORT, 3 tags | received, `tag_id`, `rssi`, `age_s` exact |
| TAG_REPORT, **22 tags** (165-byte frame, the largest) | received with all 22 records (about 1.12 s on air) |
| Other frames | HEARTBEAT, BATTERY_STATUS with ACK (`delivery ok`) |
| Sink counters | `rx` 14, `missing` 0, `duplicates` 0, `malformed` 0 |
| Node counters | `tx` 11, `retries` 0, `failed` 0 |
| Link | RSSI −6 to −7 dBm, SNR 12 to 12.75 dB |

## Test 2: 918.5 MHz, BW 125 kHz, SF8, 2 dBm (`*_918` envs, SCRUM-32)

| What | Result |
|---|---|
| LOCATION, TAG_REPORT, BATTERY_STATUS with ACK | all received, `missing` 0, `malformed` 0 |
| `tags 22` | sent as **12** tags (`SOLARIS_MAX_TAGS_PER_FRAME`, the 400 ms dwell limit at SF8 / BW 125) |
| Link | RSSI **−91 dBm** at the sink, −96 dBm at the node; SNR 9.25 to 11.5 dB |

## What it shows

- **The frames work end to end** at the field-test settings: the codec, the sink's acceptance of the new
  types, and the sink's USB JSON, which the Gateway software reads.
- **433 MHz boards are not usable at 917–920 MHz beyond a desk.** RSSI fell from −6 to −91 dBm. Only 8 dB of
  that is the lower power (10 → 2 dBm). Roughly the other 77 dB is the 433 MHz RF match and antennas at 918 MHz.
  917–920 MHz needs the 915 MHz board version (SCRUM-32).
- The 918 profile's limits behave as intended: BW 125 kHz and at most 12 tags keep every frame under 400 ms.

## Not covered

- Real GPS positions and real BLE tags (the Edge firmware's part).
- Three nodes at once (the full bench test of 27.11).
- The Gateway software and MQTT on top of the sink (needs Yair's LOCATION/TAG_REPORT translation).
- Range at either frequency.

## Raw data

[`raw/2026-11-25-bench-location-tags-433.jsonl`](raw/2026-11-25-bench-location-tags-433.jsonl) and
[`raw/2026-11-25-bench-location-tags-918.jsonl`](raw/2026-11-25-bench-location-tags-918.jsonl): one line per USB
line of either board, with seconds since the capture started.
