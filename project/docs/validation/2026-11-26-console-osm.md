# Validation: OSM online, OSM data offline; seq gaps after contract #29 (specs/005 T106–T119)

**Date**: 2026-11-26 · **By**: Ron (Data & HA), run with Claude Code · **Branch**:
`005-ha-dashboard-telemetry` (local commits, not pushed) · **Stack**: team dev stack, broker on the
default `acl` (tag topic since #24), HA panel `?v=11`, ingestor with migration `0003_seq_gap_audit` ·
**Browser**: Chrome (Playwright, headless) · **Scenarios**: quickstart V32–V34, F6 ·
**Result**: **PASS** (SC-019, SC-020), with one finding on Overpass availability (below).
Screenshots (compressed, 234 KB): `2026-11-26-console-osm/`.

## V32: seq gaps are not losses (contract #29, FR-070, FR-071, FR-074)

| Check | Seen |
|---|---|
| Migration on the stack's database | `Running upgrade 0002_tag_sightings -> 0003_seq_gap_audit`; the CHECK allows `seq_gap` and keeps `sequence_gap` for stored rows |
| Ingestor tests in the stack (both back ends) | 181 passed |
| Dummy demo (`simulator/test_phase_b_dummy.py`) | 33 passed, 0 failed: seq gap 2 → 5 = one row (3/5/2 skipped) and one **INFO** `seq_gap` audit linked to it; `report delivery` header `location_msgs cycles_received cycles_expected reporting_rate received seq_skipped uncountable`, a note pointing to `tools/kpi/link_report.py`, no "missing" wording |
| Report cycles (`ingestor/tests/test_cycles.py`, `test_report.py`) | repeats in one cycle count once; a burst after an outage and frames held by the Gateway count in the cycle of their own timestamp, also when they arrive after the window; expected cycles start at a node's first LOCATION |
| Gateway hold and outbox (`test_worker.py`) | 5 held frames published together 10 min late: stored in order, latency 2 s each (from `gw_received_at`), no `seq_gap`, no reset; a lost hold buffer (seq 4–6) = one INFO `seq_gap` |
| TAG_REPORT once per `heard_by` (`test_tags.py`) | two nodes hearing the same three tags in their own frame: one received frame each, no `seq_gap` |
| Console KPI tile | "Reporting rate at HQ" (`reporting_rate_pct`, "{received} of {expected} position cycles"); the simulation keeps its own "Delivered to HQ (simulated)" |

## V33: OSM Map layer (FR-075), HA, light and dark

Fake nodes and tags at Ariel (`map_demo.py --nodes 3 --tags 20`), where an area file exists.

| Check | Seen |
|---|---|
| Opens on | **Fields** (area `Ariel (map_demo)`), no tile requested |
| Map | **OpenStreetMap is the active provider**: `tile.openstreetmap.org` answers 200 from HA (with Referer, no 403), real tiles; attribution "© OpenStreetMap contributors"; the Map button's tooltip says "Online map from OpenStreetMap"; console log `map layer = OpenStreetMap`. The Esri World Street Map fallback was not needed (`02-ariel-map-layer-osm-light.png`) |
| Satellite | Esri World Imagery, 200, attribution |
| Requests | only the tiles of the view (`updateWhenIdle`, `keepBuffer: 1`), 22 OSM + 22 Esri for three views |

## V34: live area and offline reload (FR-076)

Fake nodes at 32.70, 35.10, where no area file exists; `dev` profile.

| Check | Seen |
|---|---|
| Live fetch | one combined Overpass request (fields, water, places and roads in one query); the area drawn as Fields: 46 fields, 50 roads; name "Live area 32.7000, 35.1000 (OpenStreetMap)"; base back to Fields (`01-live-area-fields-light.png`) |
| Save area for offline | downloads `live-32.7000-35.1000-2000.json` (16 KB, an area file for `ha/www/solaris/areas/`) |
| Reload with every outside host blocked | the same area from IndexedDB, 46 fields, **0 requests outside the HA host**; light and dark |
| Field-test profile (standalone, a centre with no area file) | only the Fields button; no tile, no Overpass request: **0 requests outside the host** |
| Conversion | `osm-area.js` = `fetch_osm_area.convert` on the same answer (Node test, incl. Python's half-to-even rounding) |

**Finding: the public Overpass servers were at capacity during this run.** `overpass-api.de` answered
502 "currently at capacity … retry with exponential backoff", and `overpass.kumi.systems` did not
answer at all. Changes made: one combined query instead of two, backoff (4, 8, 16 s) on
429/502/503/504, and a 60 s timeout per request so a hanging mirror does not block (Node tests). For
V34 the browser was given a real Overpass answer for that spot, recorded with Python a minute
earlier (144 elements, 32 s), in place of the live servers; the console's conversion, storage, save and offline
reload are what this run checks. For the field test this changes nothing: the area file is made
before leaving (`fetch_area.py`) and the field-test profile never fetches.

Afterwards: `ha_tidy.py --apply --nodes '*' --tags '*'`; HA holds no Solaris device.

## Tests

`ha/tests` 63 passed (tile layers each with `referrerPolicy` and an attribution, CARTO forbidden,
profiles, live-area conversion, combined query, backoff, timeout); host suite (ingestor, ha,
gateway, tag KPIs) 236 passed, 33 skipped; ingestor in the stack (both back ends) 181 passed; dummy
demo 33/33; `validate_examples.py` OK (13 valid, 16 invalid, 4 doc examples); `build.py --check` OK.
