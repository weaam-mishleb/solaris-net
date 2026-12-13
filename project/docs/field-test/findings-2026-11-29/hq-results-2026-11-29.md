# FT-01 v1.2 — HQ Station Results (§8), 2026-11-29

## Findings Summary

- **End to end worked**: 3 real nodes → radio → Gateway board (COM11) → `publish.py` → MQTT → ingestor/HA for 42 min (16:02–16:44Z): 364 frames, 281 published, 0 Gateway errors, 0 rejected, 0 contract violations; positions stored exactly as sent (82/82, 0 m), 20/20 sensor channels on every node, battery % / V continuous.
- **Nodes**: `631fb25d`, `c8f12a14`, `e0c2a74b`. Only `e0c2a74b` reported without a break (202 frames, 0 offline). The other two had 11 offline periods (631fb25d 4, c8f12a14 7), almost all around **reboots**: 8 by epoch count (631fb25d 5, c8f12a14 3; 7 seen as `sequence_reset`). HQ flagged Offline ~90 s after the last frame and Online on the first frame back, every time.
- **GPS fix late**: first fix e0c2a74b 16:19:27Z, c8f12a14 16:21:38Z, 631fb25d 16:25:44Z (17–23 min after power-on). Until then no positions and no tags reach HQ (TAG_REPORT without a fix is skipped by design: 68 TAG_REPORT → 21 stored sightings). c8f12a14 fixes up to 429 s old and scattered up to ~300 m.
- **Tags / BLE range**: our 4 tags (`00000001`–`00000004`) were heard by all 3 nodes at −37…−64 dBm at the start (16:02–16:07Z, all together); later mostly by e0c2a74b at −74…−91 dBm. Last heard 16:33:35Z (00000002 −85, 00000003 −89 dBm at e0c2a74b; 00000003 −75 at c8f12a14, −68 at 631fb25d), never after = the ~50 m move. **Practical BLE limit seen: ~−85…−89 dBm at ~50 m.** 6 foreign BLE ids also heard (−83…−95 dBm), 3 of them stored as tags.
- **Failed**: F02 (no 10 min with all 3 nodes continuous: reboots), F03 (IMU channels 20–27 null on 1088/2740 rows: tilt/lift not visible). Not run: F04 (no node move in the data), F05 handover (tags moved away and lost, not walked A → B), F06 (no planned out-of-range), F07 (42 of 60 min).
- **Other numbers**: 0 heartbeats (expected: `edge_demo` always has measurements); 3 ERROR frames code 33; 4 cut-off USB log lines; console profile `default`, not `field-test` (runbook §1.2 not applied); no screenshots.
- **Open questions**
  - **Oshri**: ERROR code 33 (detail 4 / 2) from c8f12a14 at 16:04:44, 16:04:47, 16:32:59Z, each 1–2 s after a reboot: what is it? Why did c8f12a14 (3×) and 631fb25d (5×) reboot (DEVICE_STATUS `reset_reason=1`, `uptime_s=5`)? Is the IMU fitted (channels 20–27 always null)?
  - **Yair**: the board sends `hops=0` on every frame, but no MQTT message carries it (`link` topic `hops: null`). 4 cut-off lines in the `--log` file, yet 82 positions were stored for 81 complete LOCATION lines: is the cut only in the log file?
  - **Everyone**: GPS first fix took 17–23 min. Warm-start the nodes outdoors before the next test? Filter foreign BLE ids?

Filled only from evidence: `session-2026-11-29.txt`, `export/`, `usb-2026-11-29.jsonl`, `mqtt-2026-11-29.log`, plus Ron's field notes (start ~16:00Z, first tags outdoors ~16:30Z, tags moved ~50 m and lost, c8f12a14 rebooted, profile `default`).

## Session Metadata

| Field | Value |
|---|---|
| Date | `2026-11-29` |
| Site name & coordinates | `field-site`, Gateway at `32.1035840, 35.2091529` (= HA home location) · antenna height: ___ |
| Session start (`--since`, UTC) | `2026-11-29T16:01:23Z` (18:01:23 local) |
| Session end (`--until`, UTC) | `2026-11-29T16:44:57Z` (18:44:57 local) · 43 min 34 s; board frames 16:02:19Z – 16:44:39Z |
| Report interval / Offline rule | `30 s` (`60 s` fallback) / `3 × 30 s = 90 s` (10 s sweep) |
| Radio settings | `433.875 MHz, BW 62.5 kHz, SF8, 10 dBm` (template value, not recorded in the logs) |
| Console profile / Map mode | `default` (`SOLARIS_CONSOLE_PROFILE` not set; runbook §1.2 not applied) / `Online map` (checked before the test) |
| HQ versions file | `hq-versions.txt` (`main @ a38a113`, HA `2026.11.2`, PostgreSQL `18.7`, ingestor built 2026-11-27) |
| Raw USB log (for `link_report.py`) | `usb-2026-11-29.jsonl` (369 lines, 364 frames, 4 cut-off lines) |
| Raw MQTT log | `mqtt-2026-11-29.log` (604 messages, 16:02:48Z – 16:44:34Z) |
| Ingestor export folder | `export/` (positions 82, tag_sightings 21, sensor_readings 2740, battery 41, heartbeat 0, rejected 0, audit 127) |
| Gateway (`publish.py --serial COM11`) | 364 frames, 281 published, 0 errors (from its per-message log; the end summary line was cut by Ctrl+C) |

## Per-Node Evidence

| Node | Frames | First GPS fix (UTC) | Position (median, from Gateway) | Offline periods (UTC) | Reboots (epoch) | Battery |
|---|---|---|---|---|---|---|
| `e0c2a74b` | 202 | 16:19:27 | 89–110 m, spread ≤ 14 m until 16:35, then GPS scatter up to 256 m | none | none (epoch 17) | 96 → 88 % (4.19 → 4.00 V) |
| `c8f12a14` | 95 | 16:21:38 | 43–128 m, scattered (fix age up to 429 s) | 7: 16:10:20–16:19:00, 16:20:40–16:21:38, 16:23:10–16:24:41, 16:26:20–16:27:13, 16:28:50–16:29:10, 16:30:50–16:31:14, 16:35:30–16:36:59 | 3: 16:04:43, 16:21:38, 16:32:57 (22 → 25) | 100 → 98 % (4.15 → 4.13 V) |
| `631fb25d` | 67 | 16:25:44 | 96–124 m (8 fixes) | 4: 16:09:50–16:11:17, 16:13:20–16:25:44, 16:32:20–16:32:47, 16:35:00–16:39:58 | 5: 16:25:44, 16:32:47, 16:32:54, epoch 30 unheard, 16:39:58 (26 → 31) | 94 → 90 % (4.07 → 4.05 V) |

## Tag Evidence (USB TAG_REPORT, including frames before a GPS fix)

| Tag | First heard (UTC, node, RSSI) | RSSI over time | Last heard (UTC, node, RSSI) |
|---|---|---|---|
| `00000001` | 16:02:32, c8f12a14, −51 | all 3 nodes −37…−63 until 16:06; −57…−82 at 16:07; then only e0c2a74b, mostly −77…−81 (16:10–16:23) | 16:23:29, e0c2a74b, −78 |
| `00000002` | 16:02:32, c8f12a14, −62 | all 3 nodes −40…−72 until 16:06; −50…−78 16:07–16:08; 631fb25d −59…−61 (16:10–16:11); e0c2a74b −69…−91 (16:14–16:16) | 16:33:35, e0c2a74b, −85 |
| `00000003` | 16:02:32, c8f12a14, −48 | all 3 nodes −43…−69 until 16:06; e0c2a74b −82…−86 (16:15–16:23); 16:33 all 3 again: −68 / −75 / −89 | 16:33:35, e0c2a74b, −89 |
| `00000004` | 16:02:32, c8f12a14, −55 | all 3 nodes −49…−61 until 16:04; e0c2a74b −74…−83 (16:10–16:12) | 16:12:41, e0c2a74b, −74 |
| foreign (`00010000`, `8b8cc623`, `d181d01d`, `3047d8fa`, `cc83d01d`, `275165c1`) | 16:03–16:33 | 1–4 sightings each, −83…−95 | 16:40:32 (`00010000`, c8f12a14, −91) |

After 16:33:35Z e0c2a74b sent no more TAG_REPORT (it sends none when it hears no tag): our tags were out of range.

---

## Scenario & Acceptance Results

| ID | FT-01 Check (HQ Station) | Status | Observed / Notes | Evidence Files |
|---|---|---|---|---|
| **§6-1** | Clean start: zero simulator traffic, zero old retained MQTT topics or stale HA devices | `PASS` | `clean_for_field --apply` 16:01:23Z: simulator check OK, 0 nodes/tags removed or kept, 0 retained node/tag/ha topics left; MQTT log has only the 3 real node ids. | `session-2026-11-29.txt`, `mqtt-2026-11-29.log` |
| **§6-2** | Map positions match `LOCATION` (`≤ 2 m`, no rounding) and update within 1 report cycle (`≤ 30 s`) | `PASS` | 82/82 stored positions equal the board's `lat_e7/lon_e7` (0 m, no rounding); Gateway → stored ≤ 0.008 s; e0c2a74b 50 positions in 25 min (every ~30 s). No screenshot. | `positions.csv`, `usb-2026-11-29.jsonl` |
| **§6-3** | Tags shown near receiving node with path `tag → node → Gateway → HQ` and newest-sighting rule | `PASS` | 21 sightings of 6 ids, each at its hearing node's exact position; path `tag:<id> › <node> › gateway` on all 21; 21 published = 21 stored. Tags only after the node's GPS fix (by design). No screenshot. | `tag_sightings.csv`, `mqtt-2026-11-29.log` |
| **F01** | Deploy A/B/C (50/150/300 m): 3 nodes identified, `Last seen`, battery `%`/`V`, GPS fix on map | `PASS` | 3 nodes onboarded 16:02:32–16:02:50Z, battery % and V for all (41 rows); GPS fix 16:19:27 / 16:21:38 / 16:25:44Z (17–23 min). All 3 at ~90–130 m from the Gateway (not 50/150/300 m). 0 heartbeats expected. No screenshot. | `positions.csv`, `battery.csv`, `heartbeat.csv` |
| **F02** | 10 min static: continuous messages from A/B/C; `seq_num`, `RSSI`, `SNR`, `hops` shown & stored; `seq_gap` is `INFO` only; corrupt/invalid logged in `rejected.csv` | `FAIL` | Static (e0c2a74b within 14 m for 20 min) but not continuous: c8f12a14 and 631fb25d had 11 offline periods and 8 reboots, so no 10 min with all 3. HQ correct: 92 `seq_gap` all `info`, 0 rejected, seq/RSSI/SNR on every row. `hops` not stored: board `hops=0` on all 366 rx lines, MQTT `hops: null`. No screenshot. | `summary.json`, `audit.csv`, `rejected.csv`, `usb-2026-11-29.jsonl` |
| **F03** | Tilt/rotate/lift: `20/20` `edge_demo` channels per node, no cross-node mixup; 4 visible states (`value`, `failed (null)`, `stale`, `never received`) | `FAIL` | 20/20 channels on all 3 nodes, no mixup (separate seq epochs per node), failed reads stored as null, never 0. But accel/gyro/tilt/ch 27 (20–27) null on 1088/2740 rows (c8f12a14 and e0c2a74b never a value, 631fb25d 6), so tilt/lift cannot show; heading 19–318° and magnetic field did change (rotation visible). No screenshot. | `sensor_readings.csv`, `summary.json` |
| **F04** | Move B 100 m: B updates on map within 1 cycle (`≤ 30 s`); A and C keep reporting | `NOT RUN` | No node move in the data: e0c2a74b stayed within 14 m (16:15–16:35Z), later changes are GPS scatter (spread 240–300 m inside 5 min), not a 100 m step; field notes mention no node move. | `positions.csv` |
| **F05** | Tags near A/B/C + tag walked A → B: `heard_by`, `RSSI`, `timestamp`; handover to B within `≤ 2` cycles (`≤ 60 s`) | `NOT RUN` | Tags near nodes worked: `heard_by`, `rssi`, `timestamp` on all 21 sightings (−37…−64 dBm at the nodes). No A → B walk: tags were moved ~50 m and lost at 16:33:35Z (last RSSI −85 / −89 dBm). No screenshot. | `tag_sightings.csv`, `usb-2026-11-29.jsonl` |
| **F06** | Node C out of range & back: last message, `INFO` gaps, Offline at `~90 s` (`3 × 30 s`), back Online on return; no assumed gap recovery | `NOT RUN` | No planned out-of-range in the data or notes. HQ logic seen on the 11 unplanned outages: Offline ~90 s after the last frame (e.g. 631fb25d last 16:11:47 → Offline 16:13:20), Online on the first frame back (16:25:44), gaps `info` only. No screenshot. | `audit.csv`, `summary.json` |
| **F07** | 60 min all together: parallel reception (nodes + tags + sensors), faults, battery continuity | `NOT RUN` | Combined run 42 min (16:02:19 – 16:44:39Z), not 60. In that time: 3 nodes + tags + sensors in parallel; battery continuous; 0 rejected. No screenshot. | `summary.txt`, `battery.csv`, `export/` |

---

## Notes

- **0 heartbeats is expected**: `edge_demo` always has measurements, so the nodes send `SENSOR_DATA` (137) instead of `HEARTBEAT` (0).
- **3 ERROR frames, code 33**, all c8f12a14: 16:04:44Z (detail 4), 16:04:47Z (detail 2), 16:32:59Z (detail 2), each 1–2 s after that node's reboot (16:04:43, 16:32:57Z). Not published (no v0.1 topic); only in the USB log.
- **4 cut-off USB lines**: 4 of 369 lines in `usb-2026-11-29.jsonl` are partial JSON; one was an e0c2a74b LOCATION. The Gateway reported 0 errors and 82 positions were stored for 81 complete LOCATION lines.
- **hops** not carried from the board to MQTT.
- **Console profile** was `default`, not `field-test` (runbook §1.2 not applied).
- No screenshots (f01–f07) in the evidence folder.
