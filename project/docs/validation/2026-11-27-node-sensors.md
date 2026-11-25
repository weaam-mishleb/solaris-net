# Validation: node sensor readings in HA (specs/005 US11, T121–T128)

**Date**: 2026-11-25/27 · **By**: Ron (Data & HA), run with Claude Code · **Branch**:
`005-ha-dashboard-telemetry` (local commits, not pushed), contract from `contract/mqtt-v0.1-sensors`
(pushed, PR open for review, not merged: its files are in the working tree only) · **Stack**: team dev
stack, broker on `acl.proposed` (sensors topic and `datapublisher`), ingestor with migration
`0004_sensor_readings`, `data-kpi` running (profile `kpi`), HA panel `?v=12` · **Browser**: Chrome
(Playwright, headless) · **Scenarios**: quickstart V35–V37 · **Result**: **PASS** (SC-022) with
simulated readings; the boards' own `edge_demo` frames are still to be seen (needs the Gateway to
publish `sensors`, SCRUM-33 c). Screenshots (257 KB): `2026-11-27-node-sensors/`.

## V35: one entity per reading, no per-type code (FR-084, FR-085)

`simulator/map_demo.py --nodes 3 --sensors 3 --interval 5 --seed 11` (the 20 `edge_demo` readings;
a 5 s interval instead of SC-022's 30 s to save time: the entities are registered on a node's first
`sensors` message, so the timing does not depend on the interval, and 8 s after the run all 60 were
there, well inside SC-022's 1 minute):

| Check | Seen |
|---|---|
| Entities | 20 sensor entities per node (map-01..03), unique_id `solaris_<id>_<name>_<sensor_id>` |
| Classes and units | temperature °C / humidity % / atmospheric_pressure hPa / voltage V / distance m (altitude) from the one mapping; acceleration g, angular_rate deg/s, magnetic_field µT, heading deg, tilt deg with the message's unit and no class |
| Diagnostic | 5 per node: battery and USB voltage (10, 11), PMU, CPU and IMU temperature (12, 13, 27) |
| Failed reading | tilt (26, `value: null`) shows *unknown*, not 0 |
| Subset message | a message with temperature_1 only: temperature 30.5, humidity_2 kept its value |
| Remove | `script.solaris_remove_node` map-03: 0 entities left (sensor configs cleared with the others) |

## V36: stored one row per reading (FR-083)

| Check | Seen |
|---|---|
| Migration | `0003_seq_gap_audit -> 0004_sensor_readings` on the stack's database; table append-only (triggers) |
| `report sensors --latest --format csv` | 60 rows for map-01..03 (3 × 20); tilt rows have an empty value |
| Duplicates | a repeated message stores no new rows (`ingestor/tests/test_sensors.py`, both back ends) |

## V37: Field Console device panel (FR-086)

Selecting map-01: 12 sensor tiles (the panel's limit, ordered by sensor_id), 11 with a sparkline
from HA's history (6 h, 60 points), tilt shows "—". New values are appended live. No page errors.
`01-device-panel-sensors.png` (panel), `02-console-sensors.png` (whole console).

## KPI publisher (decision 2, T046)

`data-kpi` as `datapublisher` on `acl.proposed`: healthy, retained `solaris/data/network/stats`
(reporting rate 2.57 %, 10 of 389 cycles, `seq_gap_skipped` 5 on the dev database's mixed test
data). As `publisher` (no write right): "PUBACK reason code Not authorized" logged, no heartbeat,
service unhealthy, as specified.

## Tests

| Suite | Result |
|---|---|
| Host (`ingestor/tests`, `simulator`) | 175 passed, 38 skipped (Postgres cases, no DB on the host) |
| Stack (`data-ingestor`, Postgres) | 208 passed, 1 skipped (the specs/ field table, not in the image) |
| HA (`ha/tests`) | 66 passed, incl. `test_sensors_ha.py` |
| Contract (`contracts/validate_examples.py`, branch files) | 18 valid, 25 invalid, 5 doc examples, OK |
| Dummy demo (`simulator/test_phase_b_dummy.py`) | 33 passed, 0 failed |

## Open

- Contract PR `contract/mqtt-v0.1-sensors` needs Yair, Weaam and Oshri by Sat 28; until it merges
  the broker needs `acl.proposed` and 005 does not commit `contracts/`.
- The Gateway does not publish `sensors` yet (SCRUM-33 c: SENSOR_DATA gets its topic for Sunday's
  demo; DEVICE_STATUS, NETWORK_STATUS and ERROR after it).
