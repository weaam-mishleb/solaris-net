# Validation report: a real BLE tag through the Gateway, and the `accuracy_m` table, 2026-11-26

**Owner**: Yair (Gateway & Security). **Spec**: 004 FR-007 (tags), US2.
**Firmware**: node `edge_demo` and Gateway board `mesh_test_sink` from `main` at `8e2d377` (the Gateway
board without Weaam's USB flush fix, PR #43). **Gateway code**: `main` plus PR #45.
**Status**: ✅ A phone in iBeacon mode was heard by the node, sent in TAG_REPORT with the node's GPS
position, and published by the Gateway as `solaris/tags/00000001/location`: 36 frames, 36 published,
0 bad frames, 0 contract violations. The RSSI at distances estimated by eye (about 1–20 m) sets a first `accuracy_m` table.

## Setup

| Item | Value |
|---|---|
| Tag | Phone with a beacon app in **iBeacon** mode, major 0, minor 1 → `tag_id` `00000001` (Edge rule, SCRUM-21) |
| Node | `631fb25d`, `edge_demo`, outdoors (balcony, open sky), on a charger; GPS fix throughout (`fix_age_s` 0) |
| Gateway board | `mesh_test_sink` on USB, indoors; `publish.py --serial … --log …` → local Mosquitto |
| Raw data | `raw/2026-11-26-gateway-tags-shifted.jsonl`. Positions shifted by one fixed offset onto the team's test point (32.1054, 35.1742); the real place is not in the repository |

## Result

On the subscriber (`watch.py`), each tag message carried `tag_id` `00000001`, `heard_by` `631fb25d`,
`via` `["tag:00000001", "631fb25d", "gateway"]`, `timestamp_source` `node`, the node's position, and
the frame's `seq_num`. The tag time (node time − `age_s`) was about 3 s before `gw_received_at`.

## RSSI against distance (phone as the tag)

**The distances were estimated by eye, not measured** (no tape measure), so each one is approximate;
the table below is a first calibration. Re-measure with a tape at the bench or field test.

| Distance from the node | RSSI dBm (each TAG_REPORT) |
|---|---|
| 1 m | −63, −62 |
| 2–3 m | −72, −73 |
| 5 m | −68, −70 |
| 10 m | −80, −78 |
| 20 m | −93 |

The 2–3 m readings are weaker than the 5 m ones: BLE RSSI at one distance moves by about 10 dB with
the phone's orientation and the hand or body around it. So a band says "within", not "at".

New table in `gateway/translate.py` (`TAG_ACCURACY_M`), an upper bound so the map circle holds the tag:

| RSSI | `accuracy_m` | Covers |
|---|---:|---|
| −65 or stronger | 3 | 1 m |
| −66 … −75 | 8 | 2–5 m |
| −76 … −85 | 15 | 10 m |
| −86 … −95 | 25 | 20 m |
| weaker | 40 | farther |

The old guessed table said 30 m for a phone 2–3 m away (−73 dBm). A test checks that each measured
distance falls inside its band. Phones transmit weaker than dedicated beacons: re-measure if the
field test uses beacons.

## Findings

1. **The Gateway board's USB output lost 3.5 minutes** (23:45:53–23:49:24 local): no line at all,
   one cut line, and 17 seq values skipped, while the node kept sending (its seq ran on). One later
   message reached `publish.py` 18 s after the board received it. Both fit the buffering that Weaam's
   PR #43 fixes (the board's USB lines flushed at once); this board had not been reflashed with it.
   **Reflash the Gateway board from `main` before the bench test.** With the gap, `link_report.py`
   shows 64.3 % for this log, which is not radio loss.
2. The frame missing next to every BATTERY_STATUS (seq +1 each time) is the same systematic one as in
   `2026-11-26-gateway-edge-demo.md`.

## Not covered

- Several tags, and two nodes hearing one tag (the walk from node to node): needs the bench test.
- Dedicated BLE beacons.
