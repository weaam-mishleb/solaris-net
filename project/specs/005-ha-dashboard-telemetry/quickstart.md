# Quickstart and validation: feature 005

Run from `project/`. Start Docker Desktop first. Environment quirks (Avast TLS, port 5433) are in
`docs/STATUS.md`. HA: <http://localhost:8123>. Interfaces: [contracts/](contracts/), fields:
[data-model.md](data-model.md).

Scenarios marked **(v0.1)** run now. Scenarios marked **(after contract)** need the contracts PR
for FR-030 to FR-037 merged, or a dev broker started with `acl.proposed` (Q0b).

## Setup

**Q0. Stack and credentials**

```powershell
python -m pip install -r ha/requirements.txt
python ha/dashboards/build.py --check            # exit 0
docker compose -f docker/docker-compose.yml up -d --build
docker compose -f docker/docker-compose.yml ps   # all healthy
# KPI publisher (V8-V11): only on a Q0b broker until the KPI topic is agreed
docker compose -f docker/docker-compose.yml --profile kpi up -d data-kpi
```

`docker/.env` needs `MQTT_DATAPUBLISHER_PASSWORD` (new, see `docker/.env.example`), and the
Mosquitto password file a `datapublisher` user (`docker/README.md`). Never commit either.

**Q0b. Dev broker with proposed topics (only for "after contract" scenarios before the merge)**:
set `MOSQUITTO_ACL=acl.proposed` in `docker/.env`, restart Mosquitto. Undo afterwards.

## Deployment steps (documented here, not built by the feature)

**Q8. Users and default dashboard**: as admin, create a non-admin user for the farm operator
(*Settings → People*). Each user opens their profile and sets *Dashboard* to `Solaris (עברית)` or
`Solaris (English)`. Users who pick Hebrew also set *Language* to עברית so the whole UI is RTL.

**Q9. Phones**: install the HA Companion app on each operator's phone and sign in; the phone
appears as `notify.mobile_app_<name>`. For each phone, copy
`docker/homeassistant/config/notify_members/phone.yaml.example` to `<name>.yaml` in the same folder
(git-ignored) and set `action: mobile_app_<name>`; restart HA. Keep `00-noop.yaml`: with no
phone files the group holds only that no-op member, HA still starts and alerts still create
persistent notifications.

## Before going to the field (US9, FR-068)

With internet, once the nodes are placed (or with the site's centre), make the area file the
console draws under them, and keep it with the repository:

```bash
# from where the devices are in HA (median of the solaris_ trackers; > 20 km away is left out)
python simulator/tools/fetch_area.py --from-ha --name "<site>" --gateway <GW_LAT>,<GW_LON>
# or from the planned centre
python simulator/tools/fetch_area.py --lat <LAT> --lon <LON> --radius-km 3 --name "<site>" --gateway <GW_LAT>,<GW_LON>
```

It writes `ha/www/solaris/areas/<site>.json` and updates `areas/index.json`; raise `?v=` of the
panel's `module_url` so browsers reload. The console needs no internet afterwards.

**Run `fetch_area.py` for the test site before leaving** (spec 004 Q4: the site and its lat/lon are
not chosen yet; fill them in here when they are):

```bash
# test site: <SITE NAME>, centre <LAT>, <LON>; Gateway / HQ laptop <GW_LAT>, <GW_LON>
python simulator/tools/fetch_area.py --lat <LAT> --lon <LON> --radius-km 2 --name "<SITE NAME>" --gateway <GW_LAT>,<GW_LON>
```

Then switch the Field Console to the field-test profile, which never goes online (no tile
requests even where no area file matches): set `SOLARIS_CONSOLE_PROFILE=field-test` in
`docker/.env` and restart HA (`docker compose -f docker/docker-compose.yml restart homeassistant`).
Development keeps `dev` (the default): online tiles as the fallback where no area file matches.

Also before leaving (field-test checklist, T115):
- **Report interval**: the `edge_demo` build wakes every 30 s (PR #36; 60 s with 4 nodes). The
  console's field-test profile and `LOCATION_INTERVAL_S` already use 30 s (stale after 75 s); in HA set
  the interval helper of the field-test nodes' kind to 1 min (its minimum)
  (Settings → Devices & services → Helpers → "Solaris interval <kind>"; `unknown` for ids without a
  known prefix), so HA's offline alerts follow the same cycle.
- **Broker**: the default `acl` has the tag topic since #24; set `MOSQUITTO_ACL=acl` in `docker/.env`.
- **Delivery KPI**: keep the Gateway's USB log (`gateway/publish.py --serial COM<n> --log usb-<date>.jsonl`);
  the PDR comes from `python tools/kpi/link_report.py usb-<date>.jsonl --points points.csv`.
  `report delivery` (30 s by default) gives the reporting rate at HQ.

## User Story 0: field test (do these first; deadline Thu 2026-11-26)

Until the tags contract PR is merged, start Mosquitto with `MOSQUITTO_ACL=acl.proposed` (Q0b).
After the merge the default `acl` has the tag lines. Fields: [data-model.md §10](data-model.md).

| # | Scenario | Steps | Expected | Spec |
|---|---|---|---|---|
| F1 | Contract consistent | `python contracts/validate_examples.py` | exit 0; tag examples pass or fail as named | FR-040 |
| F2 | Ingestor tests | `docker compose -f docker/docker-compose.yml exec data-ingestor python -m pytest -q ingestor/tests` | all pass on both back ends, incl. the tag tests | FR-043–FR-045 |
| F3 | Tags on the Map | `python simulator/map_demo.py --nodes 3 --tags 20` | HA Map: 3 node pins (`mdi:access-point`), 20 tag circles (`mdi:tag`) at their nodes; selecting a tag shows `heard_by`, `rssi`, time and path `tag:… › map-0N › gateway` | FR-046, FR-047, SC-010 |
| F4 | Walking tag | `python simulator/map_demo.py --nodes 3 --tags 20 --walk-tag 20` | the walking tag's circle moves from map-01 to map-02 and `heard_by` changes; still one entity | US0-AS2 |
| F5 | No clash with nodes | publish a node `location` for device id `tag_0000a1b2` and a tag `0000a1b2` | two separate entities | US0-AS3 |
| F6 | Stored and counted | after F3, `report tags --since <start> --format csv`; `report delivery --since <start>` | one row per published tag message; each tag frame counts once for its `heard_by` (frame repeats, no `seq_gap`); `report delivery` shows each map-0N's LOCATION cycles received ÷ expected | FR-043, FR-044, SC-011 |
| F7 | Newest per tag | `report tags --since <start> --latest` | one row per tag, the walking tag at map-02 | FR-045 |
| F8 | Invalid tag message | publish a tag message whose `tag_id` differs from the topic (dev tool) | `message_rejected` audit; HA shows nothing new | FR-043 |

## Validation scenarios

| # | Scenario | Steps | Expected | Spec |
|---|---|---|---|---|
| V1 | Generator in sync **(v0.1)** | `python ha/dashboards/build.py --check`; delete a key from `he.yaml` and rerun; restore | exit 0; then exit 2 naming the key | FR-026, SC-009 |
| V2 | Two dashboards, built-in only **(v0.1)** | Fresh HA config (no HACS); open both dashboards | both load, 4 views each, same cards; Hebrew titles RTL | FR-001, FR-002, SC-007 |
| V3 | New devices land in their view **(v0.1)** | `publish_fixture.py --kinds sm-91,cow-91,atv-91,zz-91 --count 1` | `sm-91` in Fields/Soil, `cow-91` and `atv-91` in Livestock, `zz-91` in Devices/Kind unknown, within 1 min; no dashboard edit | FR-003, FR-013, SC-004 |
| V3b | Removed device leaves every view **(v0.1)** | After V3, run `script.solaris_remove_node` with `sm-91` (admin) | `sm-91` gone from Fields/Soil, maps, Needs attention and the area within 1 min; its discovery configs empty | US8-AS3, FR-019 |
| V4 | Per-kind staleness and offline **(v0.1)** | Set `interval_atv` to 1 min and `interval_sm` to 2 min; publish one message each for `atv-92`, `sm-92`; wait | `atv-92` readings unavailable and one offline alert at 3 min (+≤1 min); `sm-92` at 6 min; never earlier | FR-011, FR-012, SC-003 |
| V5 | Interval change follows **(v0.1)** | With `sm-92` online, change `interval_sm` | discovery configs of all `sm-` devices republished with the new `expire_after` | US2-AS2 |
| V6 | Low battery any kind **(v0.1)** | Publish battery 15 % for `cow-91` | one warning (feature 002 rules), pushed to the group and persistent, bilingual text | FR-014, FR-018 |
| V7 | Nodes reporting **(v0.1)** | 10-node loop (`--loop --nodes 10`); stop 3 | 10/10, then 7/10 after their timeout | FR-008, US1 |
| V8 | KPIs match reports **(v0.1 data, new topic)** | Loop with `--drop-rate 0.1` for 10 min (the delivery KPI is the reporting rate at HQ, FR-071); compare `sensor.solaris_network_*` with `python -m ingestor.report delivery/latency --since <window_start> --until <window_end>` | same ratio, p50, p95 for the published window; updated every 60 s | FR-005, SC-002 |
| V9 | KPIs expire **(v0.1)** | `docker compose stop data-kpi`; wait 2 min | KPI sensors unavailable, network indicator unavailable | US1-AS3 |
| V9b | No false health on a denied topic | Start `data-kpi` (`--profile kpi`) on the default ACL (no `datapublisher` grant) | `data-kpi` becomes unhealthy; its log shows reason code 0x87 | FR-009 |
| V10 | Health indicator **(v0.1)** | `--drop-rate 0.2`; then set `health_max_p95_s` to 1 | problem when the reporting rate < 95 % (dropped LOCATION messages, not seq gaps); problem when p95 > setting | FR-010 |
| V11 | Store & forward **(v0.1)** | Publish 5 messages with `gw_received_at` 10 min old | `store_forward_count` +5; no device offline | FR-007, SC-006 |
| V12 | Non-admin cannot change settings **(v0.1)** | Log in as the farm operator | 4 views visible; no settings or remove action on any card; *Settings* not in the sidebar | FR-025, SC-008 |
| V13 | No phone, fresh clone **(v0.1)** | Fresh clone (empty `notify_members/`); start the stack; trigger V6 | HA starts with no configuration error; persistent notification and alert log entry; no error in HA log | FR-018 |
| V14 | Field readings and irrigation **(after contract)** | `publish_extended.py sensor-data --device sm-93 --soil-moisture 15` every minute for 11 min (irrigation duration set to 10) | readings in Fields/Soil with units; one irrigation notification; none repeated until > 16 % | FR-016, FR-020, US3 |
| V15 | Fever **(after contract)** | collar `cow-93` `body_temp` 39.8 for 21 min | one fever notification | FR-016, US4 |
| V16 | AN health and link down **(after contract)** | `device-status --device an-93 --lte-down` for 11 min | backbone shows `buffering`; one AN-link-down alert; clears when `lte_up` | FR-015, US5 |
| V17 | via_device **(after contract)** | messages from `sm-93` with `gw_id: an-93`, then `gw_id: an-94` | device shown under `an-93`, then under `an-94` | FR-021 |
| V18 | Node alert **(after contract)** | `error --device wx-93 --code sensor_fault`; then `--code zz_new` | two entries in the alert log, the second as generic; two notifications | FR-017, US6 |
| V19 | Tags in the dashboard | After F3, open Devices / Tags | every simulated tag listed with `heard_by`, time and path | US7 |
| V21 | Field Console: live map **(US9)** | `docker compose up -d homeassistant` (new mounts); `simulator/map_demo.py --tags 20 --walk-tag 12`; open *Field Console* | every node and tag on the Fields map within 1 min; the walking tag moves, its `heard_by` and route line `tag › node › Gateway › HQ` follow; log rows newest first, ≤ 80; device table lists the nodes with rings | FR-050–FR-057, SC-013 |
| V22 | Field Console: status rings **(US9)** | Set `interval_unknown` to 1 min; stop the simulator | each node turns stale after 2.5 min and offline at 3 min (+≤ 1 min), same moment as its offline alert | FR-057 |
| V23 | Field Console offline **(US9)** | Disconnect the internet; reload with the browser's network log open | page, map, fonts load; no request leaves the HA host; Map/Satellite say tiles are unavailable and fall back to Fields | FR-058, SC-014 |
| V24 | Field Console language and roles **(US9)** | Log in as the non-admin farm operator with HA language Hebrew, then English | both panels in the sidebar; Hebrew labels and RTL layout (map not mirrored), then English | FR-059, SC-015 |
| V25 | Network design page **(US9)** | Open *Network design (simulated)* | the unchanged simulator (same sha256 as `docs/design/`), marked as simulated | FR-051 |
| V26 | Simulation, full design **(US9)** | Open `/local/solaris/console.html` (or any static server on `ha/www/solaris/`); run the walkthrough | the simulated network on the default site, marked as a simulation; every step reaches "seen"; 0 requests outside the host | FR-061, FR-062, SC-016 |
| V27 | Simulation, field test on another site **(US9)** | `console.html?scenario=console/scenarios/field-test.json&area=areas/field-test-demo.json&lang=he` | 3 nodes, Gateway, 3 tags; 433 MHz and USB lines; Hebrew RTL; every step reaches "seen"; no code change | FR-060 to FR-063, SC-016 |
| V28 | Operator view **(FR-064, FR-065)** | `python simulator/ha_tidy.py` (dry run), then `--apply --nodes '*' --tags '*'`; restart HA | no test node, tag or retained topic left after the restart; Field Console is the first page; sidebar = Field Console, Solaris EN/HE, Map, Activity, Settings | SC-017 |
| V29 | Map follows the devices **(US9)** | Empty HA (`ha_tidy.py --apply --nodes '*' --tags '*'`); open *Field Console*; `map_demo.py --nodes 3 --tags 20` (Ariel); publish one node ~100 km away; zoom with the mouse; publish one more node nearby; press *Fit to devices* | centred on HA's home with no device; all nodes and tags framed when they appear; the far node named in a note and left out; after the zoom auto-fit is off and the new node does not move the view; the button frames all again | FR-066, SC-018 |
| V30 | Area file for where the devices are **(US9)** | After V29, `python simulator/tools/fetch_area.py --from-ha --name "<site>"`; reload; then `console.html?scenario=console/scenarios/field-test.json&center=<lat>,<lon>` and a centre with no area file plus `online_fallback=false` | the new area's fields and roads under the devices, 0 requests outside the host; the simulation generated around that centre on the same area; with no area file a plain background and the note naming `fetch_area.py` | FR-067 to FR-069, SC-018 |
| V31 | Tile layers **(US9)** | In HA (light and dark): pick Map, then Satellite; block the tile hosts (or go offline) and pick them again; open with `profile=field-test` at a centre with no area file | Map and Satellite load and carry their attribution, or the layer is hidden after one check when it answers with a placeholder (as CARTO does without a key); refused tiles → Fields and the short note, no error tiles; never a request to `tile.openstreetmap.org`; with no area file the console opens on the first working online layer (Map, then Satellite), else a plain background; with no device, HA's home at zoom 13 and the "no devices yet" hint; field-test profile: only Fields, 0 requests outside the host | FR-058, FR-067 |
| V32 | Seq gaps are not losses **(#29)** | Publish LOCATION for one node at 60 s steps with `seq_num` skipping values, one late batch (old timestamps, published together) and one repeat; `report delivery --since … --interval-s 60`; `report audit --type seq_gap` | no "missing"/"lost" wording; INFO `seq_gap` per skip; cycles received ÷ expected match a hand count; the late batch fills its own cycles; header points to `tools/kpi/link_report.py` | FR-070, FR-071, FR-074, SC-019 |
| V33 | OSM Map layer **(US9)** | In HA (light and dark), Ariel and a spot with no area file: pick Map | OSM tiles with "© OpenStreetMap contributors", or Esri World Street Map when OSM refuses, the active one named in the Map button's tooltip; only tiles of the view are requested | FR-075, SC-020 |
| V34 | Live area and offline reload **(US9)** | Devices where no area file exists, `dev` profile, online; then reload with the network blocked; then `profile=field-test` | the area is fetched from Overpass and drawn as Fields; after the reload it comes from the browser store; "Save area for offline" downloads an area file; field-test profile: 0 requests outside the host | FR-076, SC-020 |
| V35 | Node sensors in HA **(US11)** | Broker on `acl.proposed` (until the contract PR is merged); `python simulator/map_demo.py --nodes 3 --sensors --interval 30` | each node has 20 sensor entities within 1 min (`solaris_<id>_<name>_<sensor_id>`), units and classes per FR-084, 5 diagnostic, tilt unknown; remove a node: its sensors go | FR-084, SC-022 |
| V36 | Readings stored **(US11)** | after V35, `report sensors --since <start> --latest --format csv` | 60 rows (3 nodes × 20), the failed read empty (null) | FR-082, FR-083 |
| V37 | Console sensor tiles **(US11)** | open *Field Console*, select a node | the readings as tiles with units and sparklines (history, then live) | FR-085 |
| V20 | Live demo | `python simulator/test_ha_dashboard_demo.py` | PASS for every v0.1 case (and the after-contract cases on a Q0b broker) | all |

Record results in `docs/validation/<date>-feature-005.md` (method, setup, raw output), as for
features 002 and 003.
