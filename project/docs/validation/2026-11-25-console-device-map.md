# Validation: Field Console map driven by device locations (specs/005 US9, T095–T103)

**Date**: 2026-11-25 · **By**: Ron (Data & HA), run with Claude Code · **Branch**:
`005-ha-dashboard-telemetry` (uncommitted) · **Stack**: team dev stack, HA restarted for each panel
config change (now `?v=8`, `areas: areas/index.json`, `profile: !env_var SOLARIS_CONSOLE_PROFILE
dev`), broker on `acl.proposed` · **Browser**: Chrome (Playwright, headless) · **Scenarios**:
quickstart V29, V30, V31 · **Result**: **PASS** (SC-018), with one finding on the Map layer (below).
Screenshots (offline views only, compressed, 201 KB): `2026-11-25-console-device-map/`.

## V29: the map follows the devices (HA, `source: ha`)

Fake nodes and tags from `map_demo.py --nodes 3 --tags 20 --spread 450 --seed 7` around Ariel.

| Step | Seen |
|---|---|
| Empty HA (no Solaris device) | centred on HA's home location at zoom 13 (no Gateway configured); no ring |
| The 3 nodes and 20 tags arrive | all 23 framed as they arrived (centre 32.1054, 35.1742, ring 478 m, zoom 17); auto-fit on |
| node `far-01` ~111 km away | left out of the framing; note "1 position(s) more than 20 km from the others left out of the view: far-01" and one `console.warn` with the distance; view unchanged |
| mouse-wheel zoom out | auto-fit off (*Fit to devices* not pressed), zoom 13.75 |
| node `late-01` ~1 km away | on the map and in the ring (978 m); **view unchanged** |
| *Fit to devices* | all 24 framed again (zoom 16.5), auto-fit on |

## V30: area file for where the devices are

`python simulator/tools/fetch_area.py --from-ha --name "Ariel (map_demo)"` read 5 `solaris_`
trackers, left out `far-01` (named on stderr), took the median 32.1054, 35.1742 and a 2 000 m
radius, downloaded from Overpass and wrote `areas/ariel-map-demo.json` (10 KB: 5 fields, 108 roads,
1 place, attribution "Fields, roads, villages © OpenStreetMap contributors (ODbL)") and the index.

| Check | Seen | Screenshot |
|---|---|---|
| Field Console, light | Ariel area under the devices, base **Fields** (an area file matches), subtitle "· Ariel (map_demo)", no request outside the host until a tile layer is picked | `01-ariel-area-fields-light.png` |
| Same, dark | same, dark palette | `02-ariel-area-fields-dark.png` |
| Hebrew | labels and layout right-to-left, map not mirrored, outlier note in Hebrew | (run, not kept) |
| Simulation: full design default; field test pinned to the demo area; field test around Ariel (`center=32.1054,35.1742`) | unchanged look; generated around the given centre on the matching area file; walkthrough step 1 "seen" in each | (run, not kept) |
| Standalone, `profile=field-test`, a centre with no area file, Hebrew | `online_fallback` false from the profile; plain background and the note naming `fetch_area.py`; **0 requests outside the host** | `03-sim-no-area-field-test-profile-he.png` |

## V31: tile layers (after the 403 report from `tile.openstreetmap.org`)

The Map layer was moved off `tile.openstreetmap.org` to CARTO (`light_all` / `dark_all` by theme,
subdomains `abcd`, max zoom 20, "© OpenStreetMap contributors © CARTO"), and every tile layer sends
`referrerPolicy: 'strict-origin-when-cross-origin'`.

| Check (HA, light and dark) | Seen |
|---|---|
| Ariel (area file matches): opens on | Fields |
| Satellite (Esri) | real imagery, HTTP 200, 20 tiles; attribution shown; button kept |
| Map (CARTO) | **HTTP 200 but every tile is CARTO's "API KEY REQUIRED" placeholder** (ETag `wm-da89c20e77c1-light`, 2 049 bytes, same for every tile and every Referer, also outside the browser) |
| Map after the fix | the console fetches two world tiles once (z0 and z1); identical bytes → the layer is unusable: Map button hidden, Fields kept, short note "Online map tiles can't load here. Showing the Fields map instead."; no watermark wall |
| No area file (devices at 32.70, 35.10), `dev` profile | the automatic fallback tries Map, finds it unusable, stays on a plain background with the "no area file" note |
| Tile servers refusing (all CARTO and Esri requests answered 403 by the test) | after 4 errors: Fields and the short note; failed tiles hidden, never shown |
| Theme switch while Map is on | the layer is rebuilt from `light_all` to `dark_all` and back (seen before the placeholder probe hid Map) |

HA 2026.11.2's own Map panel loads **no** tiles at all here (plain background), so the "same as HA's
map card" premise no longer holds. Decision needed: a CARTO API key (or another keyless provider)
for the Map layer, or keep it hidden.

### Follow-up 2026-11-26 (T104, `?v=9`)

- **CARTO is not local**: the TLS certificate on this machine is issued by "Avast Web/Mail Shield"
  (HTTPS scanning), but the placeholder carries CARTO's own ETag (`wm-da89c20e77c1-light` / `-dark`)
  from their CDN, identical with and without Referer, for `@2x`, for `light_all`, `dark_all` and
  `voyager`. CARTO has required an API key since late August 2026 (HA community, Grafana, R mapview
  reports). Local fix impossible; options: a CARTO key, or another keyless provider.
- Fallback where no area matches: Map → Satellite → plain background; only failed bases hidden.

| Case (HA, light and dark) | Seen |
|---|---|
| No device | HA home (31.835, 35.233) at zoom 13, hint "No devices yet: the map shows HA's home location.", opens on Satellite (Map hidden after its check) |
| Devices at 32.70, 35.10, no area file | all framed (zoom 17), opens on Satellite; Fields gives the plain background and the "no area file" note |
| Devices at Ariel | opens on Fields with the Ariel area; Map hides when picked (its check fails); Satellite loads |
| `profile=field-test` | only the Fields button; 0 requests outside the host |

### Follow-up 2026-11-26 (T105, `?v=10`): Map = Esri World Street Map

Ron's decision: no CARTO. Map is now Esri's public World Street Map (no key; the same provider as
Satellite). Checked first outside the browser: z0 and z1 tiles differ (real content), a z15 tile
over Ariel shows streets. In HA, light and dark:

| Case | Seen |
|---|---|
| No device | opens on **Map** (first working fallback) at HA's home, zoom 13, with the "no devices yet" hint; attribution "Tiles © Esri — Sources: Esri, HERE, Garmin, … © OpenStreetMap contributors, and the GIS User Community" |
| Devices at Ariel | opens on Fields (area file); Map shows the streets under the devices (checked on screen, not kept); Satellite loads |
| Requests outside the host | only `server.arcgisonline.com`, street and imagery tiles, all HTTP 200; 0 errors |

Not reproduced here: the 100 km view (both 1366 and 1600 px wide opened at zoom 13); the likely
cause, a first fit while the panel had no size being recorded as done, is fixed (retried).

Afterwards: `ha_tidy.py --apply --nodes '*' --tags '*'`; HA holds no Solaris device.

## Unit tests (SC-018)

- `ha/tests/test_console_fit.py` (Node 20): empty (Gateway, home, none), one device, framed with
  the margin, outlier vs median, two far groups, stale and 0,0 (no fix) left out, only stale still
  framed, area choice, the shipped index matches the area files.
- `ha/tests/test_fetch_area.py`: HA positions (`solaris_` trackers, 0,0 dropped), median and
  radius, no device, file names, `--from-ha` end to end with Overpass faked, `--from-area`.
- `ha/tests/test_console.py`: no `tile.openstreetmap.org`, tile layers send a Referer and follow
  the theme, `dev` profile online / `field-test` offline, panel profile from `SOLARIS_CONSOLE_PROFILE`.

## Not shown on screen

- **Stale positions faded**: unit tests and code (`.stale`); no node went stale during the run.
- **No fix**: the contract has no satellites field and the Gateway publishes no position without a
  fix, so only 0,0 counts as "no fix".
