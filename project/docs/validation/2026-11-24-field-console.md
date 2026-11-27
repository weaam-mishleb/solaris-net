# Validation: Field Console (specs/005 User Story 9), simulated run

**Date**: 2026-11-24 · **By**: Ron (Data & HA) · **Stack**: team dev stack (`docker/`), Home Assistant
`2026.11.2`, Mosquitto with `MOSQUITTO_ACL=acl.proposed` (the tags contract PR #24 is not merged yet)
· **Scope**: quickstart V21–V25 (spec FR-050 to FR-060, SC-013 to SC-015) · **Result**: PASS for
V21, V22, V23, V25; V24 PASS for the language part, the non-admin part checked through the panel
registration only (see Open items).

The story is P2 and was planned to start after the Friday bench test; it was built early, on
request, without touching the US0 data path (only additive lines in `ha/packages/solaris.yaml` and
`docker/docker-compose.yml`). Nothing here is committed yet.

## Setup

| Item | Value |
|---|---|
| Design simulator | `docs/design/mesh-field-console.html`, sha256 `efefa1ec761f05fb8aec5058be5dc43d9d3e7ea123bdd325f9347db24a5c4e25` (byte-identical to the file received; served copy has the same sha256) |
| Panels | `panel_custom` `solaris-field-console` (`/field-console`) and `solaris-network-design` (`/network-design`), `require_admin: false`, module URLs `?v=1` |
| Mounts | `../ha/www/solaris:/config/www/solaris:ro`, `../docs/design/mesh-field-console.html:/config/www/solaris_design/mesh-field-console.html:ro` |
| Site file | `ha/www/solaris/area.json` from `simulator/fetch_osm_area.py --from-html` (the simulator's Western Negev area, 10 km, 103 fields, 285 roads, 20 water, 11 places); no Gateway position, so the Gateway is drawn at the centre |
| Vendored | Leaflet 1.9.4, IBM Plex Sans / Sans Condensed / Mono / Sans Hebrew 5.3.0 (npm tarball integrity checked; `vendor/MANIFEST.sha256`) |
| Simulator | `simulator/map_demo.py --nodes 3 --lat 31.275241 --lon 34.524839 --spread 450 --tags 20 --walk-tag 30 --interval 3` (nodes `map-01`…`map-03`, tags `a1b20001`…`a1b20014`, walker `a1b2ffff`) |
| Browser | headless Chrome (Playwright 1.65.2 in a scratch environment, not part of the repository), 1600 px wide, logged in with the admin's long-lived token; HA user profile in dark mode |
| Other data in HA | earlier test nodes (`sm-91`, `cow-91`, `atv-91`, `zz-91`, `demo-*`, `map-04`…`06` at Ariel, …), left in place: they are why "Nodes reporting" shows 13/20 and why two long 433 MHz lines leave the site map towards Ariel |

## Results

| # | Check | Result | Evidence |
|---|---|---|---|
| V21 | Panel loads with no add-on and no build step; nodes and tags on the Fields map; walking tag moves, `heard_by` and route line follow; log newest first, ≤ 80 rows; table lists nodes with rings | **PASS** | `v21-overview.png`, `v21-walk-1.png` (22:37:03, heard by `map-01`, route `tag:a1b2ffff › map-01 › Gateway › HQ`), `v21-walk-2.png` (22:37:54, heard by `map-02`, route follows; log shows the hand-over at 22:37:34; 17 live updates), `v21-table.png` (nodes with status, battery, tags heard; every tag with `heard_by`, RSSI, route). DOM probe: 14 node markers, 22 tags, 103 field polygons, 80 log rows, 42 table rows; 0 console errors |
| V22 | Status rings follow the kind's interval | **PASS** (natural case) | `atv-91` (kind `atv`, interval 5 min): last receive 22:16:51 (HA restart); console showed it **stale** from 12.5 min (screenshot at 22:29:51: "1 stale"), registry **offline** at 22:32:00 (15 min 09 s, the offline sweep's minute) with its alert (notifications 1 → 2); console "7 offline" at 22:32:04 |
| V23 | Offline: loads fully, no request leaves the HA host; online layers fall back | **PASS** | Every non-localhost request blocked: page, map, fonts (IBM Plex 400/500/600, Condensed 500/600, Mono 400/500 from `/local/solaris/vendor/`) and site map load; **0 external requests, 0 console errors**. With "Map" picked: 16 tile requests fail, the console switches back to Fields and shows "Online map tiles can't load here (no internet)…" (`v23-offline-fallback.png`) |
| V24 | Hebrew labels, RTL layout, map not mirrored; non-admin access | **PASS** (language) / registration only (non-admin) | `v24-hebrew.png`: HA language Hebrew → every console label Hebrew, page right-to-left, map left-to-right; numbers and durations stay in order (Unicode isolates). Both panels report `require_admin: False` in HA's `get_panels`; the frontend data the console uses (`state_changed`, device and entity registry) is allowed for non-admins (HA 2026.11.2 `SUBSCRIBE_ALLOWLIST`) |
| V25 | Network design page: the unchanged simulator, marked as simulated | **PASS** | `v25-network-design.png`; served file sha256 = `docs/design/` sha256 (above); bar "Network design (simulated) · Simulated example data…". It loads its own CDN libraries and Google Fonts (needs internet, by design) |

Tests: `python -m pytest -q ha/tests` → **23 passed** (9 generator + 14 console: simulator
unchanged, vendor checksums and pins, no external hosts in the modules, vendored files exist,
site file valid, `fetch_osm_area` conversion and `--from-html`, translations complete, panels
registered for everyone, mounts). `python ha/dashboards/build.py --check` → 0.
`fetch_osm_area.py` was also run live against Overpass (2 km, 10 fields) to a scratch file.

## Defects found during the run (fixed before the final screenshots)

1. Packet animation threw `Cannot read properties of undefined` on its first frame
   (`requestAnimationFrame`'s timestamp can be older than the packet's start): clamped at 0.
2. The selected route line was hidden under the 433 MHz links and the USB line created after it:
   brought to the front on each redraw.
3. "Fit to devices" did nothing on a vector-only map (no `maxZoom`): `maxZoom: 19`.
4. The "tiles unavailable" note was hidden by the switch back to Fields: order fixed.
5. Hebrew mixed numbers and units (`34.52484 ,31.27788`, `s 54 לפני`): values wrapped in Unicode
   isolates.
6. The Gateway label overlapped a node at the same spot (the simulator puts `map-01` there): label
   moved under the Gateway icon.
7. "Network design" frame only 150 px high (HA's panel container has no height): sized to the
   viewport.

## Open items

- **Site file for the real test site**: spec 004 Q4 (site and day) is open. Before the test, run
  `fetch_osm_area.py` for the site with `--gateway` and commit `area.json` (`ha/README.md`).
- **Non-admin check in a browser** (V24 second half): needs the farm-operator user's login; not
  done here.
- **KPI tiles**: show "waiting for the data service" until US1 (T050, `sensor.solaris_kpi_*`).
- **Light theme**: the screenshots are in HA dark mode (the profile's setting); the light palette is
  the simulator's and is selected from `hass.themes.darkMode`, not screenshot here.
