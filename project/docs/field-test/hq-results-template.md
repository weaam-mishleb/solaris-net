# FT-01 v1.2 — HQ Station Results Template (§8)

## Session Metadata

| Field | Value |
|---|---|
| Date | `YYYY-MM-DD` |
| Site name & coordinates | `TBD (lat, lon)` |
| Session start (`--since`, UTC) | `YYYY-MM-DDTHH:MM:SSZ` |
| Session end (`--until`, UTC) | `YYYY-MM-DDTHH:MM:SSZ` |
| Report interval / Offline rule | `30 s` (`60 s` fallback) / `3 × 30 s = 90 s` (10 s sweep) |
| Radio settings | `433.875 MHz, BW 62.5 kHz, SF8, 10 dBm` |
| Console profile / Map mode | `field-test` / `Offline map` or `Online map` |
| HQ versions file | `hq-versions-<date>.txt` (`simulator/tools/hq_versions.py`) |
| Raw USB log (for `link_report.py`) | `usb-<date>.jsonl` |
| Raw MQTT log | `mqtt-<date>.log` |
| Ingestor export folder | `export-<date>/` (`positions.csv`, `tag_sightings.csv`, `sensor_readings.csv`, `battery.csv`, `heartbeat.csv`, `rejected.csv`, `audit.csv`, `summary.json`, `summary.txt`) |

---

## Scenario & Acceptance Results

Mark each row `PASS`, `FAIL`, `BLOCKED`, or `NOT RUN`.

| ID | FT-01 Check (HQ Station) | Status | Observed / Notes | Evidence Files |
|---|---|---|---|---|
| **§6-1** | Clean start: zero simulator traffic, zero old retained MQTT topics or stale HA devices | `NOT RUN` | | `clean_for_field.py` output, `mqtt-<date>.log` |
| **§6-2** | Map positions match `LOCATION` (`≤ 2 m`, no rounding) and update within 1 report cycle (`≤ 30 s`) | `NOT RUN` | | `positions.csv`, `f01-deploy.png`, `f04-node-b-moved.png` |
| **§6-3** | Tags shown near receiving node with path `tag → node → Gateway → HQ` and newest-sighting rule | `NOT RUN` | | `tag_sightings.csv`, `f05-tag-handover.png` |
| **F01** | Deploy A/B/C (50/150/300 m): 3 nodes identified, `Last seen`, battery `%`/`V`, GPS fix on map | `NOT RUN` | | `f01-deploy.png`, `positions.csv`, `battery.csv`, `heartbeat.csv` |
| **F02** | 10 min static: continuous messages from A/B/C; `seq_num`, `RSSI`, `SNR`, `hops` shown & stored; `seq_gap` is `INFO` only; corrupt/invalid logged in `rejected.csv` | `NOT RUN` | | `f02-link-metrics.png`, `summary.txt`, `audit.csv`, `rejected.csv` |
| **F03** | Tilt/rotate/lift: `20/20` `edge_demo` channels per node, no cross-node mixup; 4 visible states (`value`, `failed (null)`, `stale`, `never received`) | `NOT RUN` | | `f03-sensors-20ch.png`, `sensor_readings.csv`, `summary.json` |
| **F04** | Move B 100 m: B updates on map within 1 cycle (`≤ 30 s`); A and C keep reporting | `NOT RUN` | | `f04-node-b-moved.png`, `positions.csv` |
| **F05** | Tags near A/B/C + tag walked A → B: `heard_by`, `RSSI`, `timestamp`; handover to B within `≤ 2` cycles (`≤ 60 s`) | `NOT RUN` | | `f05-tag-handover.png`, `tag_sightings.csv` |
| **F06** | Node C out of range & back: last message, `INFO` gaps, Offline at `~90 s` (`3 × 30 s`), back Online on return; no assumed gap recovery | `NOT RUN` | | `f06-offline-online.png`, `audit.csv`, `summary.json` (`offline_periods`) |
| **F07** | 60 min all together: parallel reception (nodes + tags + sensors), faults, battery continuity | `NOT RUN` | | `f07-combined-end.png`, `summary.txt`, `export-<date>/` |
