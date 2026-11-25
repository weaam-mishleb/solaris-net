# Edge Node in the field test (spec 004)

**Owner**: Oshri (Edge Node). **Spec**: `../../specs/004-field-test-locations/spec.md`.
**Covers**: FR-002 (LOCATION), FR-003 (BLE scan), FR-006 (more than one TAG_REPORT), and answers
to Q2 (`tag_id`) and Q5 (wake-up interval). The energy figures are in
[energy-budget.md](energy-budget.md).

## What a node does on each wake-up

```
wake → battery → BME280 → thresholds → GPS + BLE scan (same 3 s) → TX → RX window → sleep
                                          │            │
                                          │            └─ TagTable: per tag, strongest RSSI, last heard
                                          └─ last good fix kept in RTC memory, with its time
TX adds: LOCATION (once the node has had a fix) and TAG_REPORT × ⌈tags / 22⌉
```

- **LOCATION** goes out on every wake-up once the GPS has had a fix, with `fix_age_s` = seconds
  since that fix. A node whose GPS lost the sky keeps sending where it was, and the age shows
  how old that is. Before the first fix there is no LOCATION (`satellites = 0` is rejected).
- **TAG_REPORT** goes out when the scan heard at least one tag: strongest first, 22 per frame
  (`SOLARIS_MAX_TAGS_PER_FRAME`, 12 at 917–920 MHz), as many frames as needed (FR-006). Each frame
  has the node's last position; without one it says `fix_age_s = 65535` and the tags are not placed.
- The table keeps up to 64 tags. When it is full, a stronger tag replaces the weakest one: the
  weaker one is the farther away. The `wake` line counts any that were left out (`"dropped"`).
- **GPS power**: always on by default (`EDGE_GPS_REFRESH_S=0`), so a node that is moved shows its
  new place at the next report (US1 step 3). The GPS rail and its enable pin stay on through deep
  sleep, so the receiver keeps tracking and a wake-up reads a fresh fix instead of a cold start.
  For nodes that stay put, `EDGE_GPS_REFRESH_S=3600` keeps it on only until it has a fix, then off
  for an hour.
- **Clock**: a GPS fix also sets the node's clock if it has no time yet, or if it is off by more than
  2 s. Frames then carry a real timestamp even before the Gateway's ACK sets it.

## Q2: how `tag_id` is taken from a beacon

| Beacon | `tag_id` (u32) |
|---|---|
| iBeacon | `major << 16 \| minor` |
| Eddystone-UID | the last 4 bytes of the 6-byte instance id |
| anything else | ignored |

- **Not the MAC address.** Phones change it every few minutes, and so do many beacons, so the same
  tag would show up as a new one again and again. Major and minor (or the Eddystone instance) are set
  once, when the beacon is set up.
- **Set up each tag** with the team's UUID and a different minor (major 0), for example tag 1 =
  minor 1 → `tag_id` `00000001`. A phone with a beacon app (iBeacon mode) works the same way (Q1).
- **Filter**: build with `EDGE_TAG_UUID="<the team UUID>"` so other people's beacons around the site
  are not counted. Without it, every iBeacon and Eddystone-UID is accepted, which is what the bench
  needs.
- Code: `lib/solaris_edge/.../tags.h`, tests in `test/native/test_edge/test_location_tags.cpp`.

## Q5: is the wake-up interval enough for a walking person?

Not at the default 15 minutes. At 60 s, yes.

| | Value |
|---|---|
| Walking speed | ~1.4 m/s |
| BLE range of a beacon outdoors | ~30–50 m, so a circle about 60–100 m across |
| Time a walker spends in one node's range | ~45–70 s |
| Chance that a 3 s scan happens while the walker is in range | interval 900 s: ~8 %; 300 s: ~25 %; **60 s: ~100 %** (one or two sightings per node) |

**For the field test: `report_interval_s` = 60** (the lowest the configuration allows). US2 step 2
("the map shows it at B within two report cycles") then takes at most 2 minutes. Set it on each node
from the serial monitor (bench mode, USB plugged in) before the test:

```
cfg 0a0001043c000000
```

That is `config_version` 10, item `report_interval_s` = 60. It is kept in NVS, so it survives
unplugging. `cfg reset` goes back to 15 minutes after the test.

The cost: a wake-up every minute, with a 3 s scan and the GPS always on, uses far more than the
23 mWh/day budget. It is fine for a test of a few hours, not for a deployment
([energy-budget.md](energy-budget.md)).

## Build flags

In `firmware/platformio.local.ini` (git-ignored), under `[env:edge]` `build_flags`, all optional:

| Flag | Default | What |
|---|---|---|
| `EDGE_GPS` | 1 | 0 = no GPS: no LOCATION, tags go out without a position |
| `EDGE_GPS_REFRESH_S` | 0 | 0 = GPS always on. n = on until a fix, then off until it is n s old |
| `EDGE_BLE_SCAN_MS` | 3000 | BLE scan per wake-up; 0 = no scan |
| `EDGE_TAG_UUID` | any | only iBeacons with this UUID, e.g. `'"E2C56DB5-DFFB-48D2-B060-D0F5A71096E0"'` |
| `EDGE_TAG_NAMESPACE` | any | only Eddystone-UIDs with this 10-byte namespace (20 hex digits) |

## Checking it on the bench (before 27.11)

1. Flash with `pio run -e edge -t upload`, open `pio device monitor -e edge`. The `boot` line shows
   `"gps":true`, `"ble_scan_ms":3000` and `"tag_filter"`.
2. Near a window or outdoors: within a few minutes `wake` lines show `"gps":{"on":true,"sentences":N,...}`
   with N growing (the GPS answers), then `"fix_now":true` and `"location":true`. `status` prints the
   stored fix.
3. Switch on a beacon (or a phone app in iBeacon mode) next to the node: `"ble":{"tags":1,...}`,
   `"tag_frames":1`. The `mesh_test_sink` prints the LOCATION and TAG_REPORT as `rx` lines.
4. Write down the node's true position from a phone for the position-error KPI.

Troubleshooting:

- `"sentences":0`: the GPS is not answering on Serial1 (ESP32 RX GPIO 9, TX GPIO 8, 9600 baud). Check
  that the board has a GPS fitted and that the rail is on (`"on":true`).
- `"sentences"` grows but no fix for 10+ minutes: no sky view. A cold start needs open sky.
- `"adverts":0`: Bluetooth heard nothing at all, so the scan is not running. `"adverts"` > 0 with
  `"tags":0`: devices around, but no iBeacon / Eddystone-UID (or the filter rejects them).
