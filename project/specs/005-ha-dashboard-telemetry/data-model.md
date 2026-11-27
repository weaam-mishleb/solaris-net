# Data Model: Home Assistant Dashboard and Extended Telemetry (feature 005)

**Date**: 2026-11-24 · **Spec**: [spec.md](spec.md) · **Research**: [research.md](research.md)

Database additions: `tag_sightings` (§10, migrations `0002` and `0005`), `0003_seq_gap_audit` (§7),
`sensor_readings` (§12, migration `0004`), plus repository read method `late_count` (§7). Everything
else is HA state (helpers, registry attributes, discovered entities) and MQTT messages.

## 1. DeviceKind (static table in `ha/packages/solaris.yaml`, R1)

| Field | Type | Rule |
|---|---|---|
| `key` | string | one of `sm`, `wx`, `tr`, `lw`, `wl`, `cow`, `atv`, `trk`, `r`, `an`, `tg`, `unknown` |
| `prefix` | string | `<key>-`; matched longest first; `unknown` has none |
| `area` | string | HA area name, e.g. `Solaris · Soil`; HA derives the area id from it (`solaris_soil`, `solaris_kind_unknown`) and creates the area from `suggested_area` (research R2 verification) |
| `view` | enum | `fields`, `livestock`, `devices` (backbone kinds appear in Overview and Devices) |
| `default_interval_min` | integer | spec *Defaults* table: 15 (sm, wx, tr, lw, wl, unknown), 10 (cow), 5 (atv, trk, r, an), 15 (tg) |
| `name_key` | string | translation key for the kind's display name (FR-026) |

Kind → area → view:

| Kind | Area id | View / section |
|---|---|---|
| sm | `solaris_soil` | Fields / Soil |
| wx | `solaris_weather` | Fields / Weather |
| tr, lw | `solaris_crop` | Fields / Crop protection |
| wl | `solaris_water` | Fields / Water |
| cow | `solaris_herd` | Livestock / Herd |
| atv, trk | `solaris_vehicles` | Livestock / Vehicles |
| an, r | `solaris_backbone` | Overview / Backbone, Devices |
| tg | `solaris_tags` | Devices / Tags |
| unknown | `solaris_kind_unknown` | Devices / Kind unknown |

`tg` has an interval only for completeness; BLE tags heard by nodes come through the tag topic (§10, US0)
and normally publish nothing themselves.

## 2. Settings (HA helpers, seeded once, FR-024)

Defaults live only in the `solaris_seed_defaults` automation (existing rule). New helpers:

| Helper | Default | Range |
|---|---|---|
| `input_number.solaris_interval_<kind>_min` (12) | see §1 | 1–1440 min |
| `input_number.solaris_irrigation_below_pct` | 16 | 0–100 % |
| `input_number.solaris_irrigation_for_min` | 10 | 1–1440 min |
| `input_number.solaris_fever_above_c` | 39.5 | 35.0–43.0 °C |
| `input_number.solaris_fever_for_min` | 20 | 1–1440 min |
| `input_number.solaris_an_link_down_min` | 10 | 1–1440 min |
| `input_number.solaris_health_min_delivery_pct` | 95 | 0–100 %; labelled "minimum reporting rate" (FR-071; entity id kept, no HA migration) |
| `input_number.solaris_health_max_p95_s` | 60 | 1–3600 s |

Kept: battery helpers, `solaris_offline_missed_reports` (3). Retired:
`solaris_report_interval_min` (R3).

Data-service configuration is **not** an HA setting (spec FR-024): environment variables read by
`ingestor/config.py`, applied by restarting `data-kpi`: `KPI_PERIOD_S=60` (MUST be ≤ 60, see §6),
`KPI_WINDOW_MIN=60`, `KPI_LATE_THRESHOLD_S=90`.

## 3. NodeRecord (registry attribute `nodes[<device_id>]`, extended)

Existing fields: `device_id`, `first_seen`, `last_rx`, `offline`, `battery_severity`. New:

| Field | Type | Set when |
|---|---|---|
| `kind` | DeviceKind key | first message (R1); never changes |
| `an_id` | string or null | message carries `gw_id` different from the stored one (R5) |
| `readings` | list of reading keys | a new key is first registered (R7) |
| `conditions` | map `alert_type → {since, active}` | condition sweep (R8): `since` = first minute the condition held; `active` = alert raised |

Timeout for a record: `solaris_offline_missed_reports × solaris_interval_<kind>_min` minutes.

State transitions (per alert type in `conditions`):

```text
clear --condition holds--> pending(since=now) --held ≥ duration--> active (notify once)
pending --condition gone--> clear            active --recovered--> clear (dismiss, cleared event)
```

## 4. Discovered entities per device (R4)

| Entity | Source topic | Notes |
|---|---|---|
| Battery voltage, Battery % | `…/battery` | as feature 002, now with `expire_after` and `entity_category: diagnostic` |
| Last seen | `…/heartbeat` | diagnostic |
| Location (device_tracker) | `…/location` | unchanged |
| Online (binary_sensor) | `solaris/ha/nodes/<id>/online` | unchanged |
| RSSI, SNR, firmware | any v0.1 message carrying `rssi`/`snr`/`fw_ver` | diagnostic; registered on first appearance (FR-023) |
| One sensor per reading key | `…/sensor_data` | after FR-030; unit/device class from the reading catalogue (§5) |
| Infrastructure: online, LTE, LTE down since, queue, duty 915, duty 433, state | `…/device_status` | after FR-032; AN/relay only |
| Node alert (event entity) | `…/error` | after FR-031 |
| Tag tracker | `solaris/tags/<tag_id>/location` | US0, §10 (FR-034's `tag_seen` superseded) |

All entities of a device share `device.identifiers = ["solaris_<id>"]`, `suggested_area` (§1)
and, once known, `via_device = "solaris_<an_id>"`. `expire_after = timeout` (§3) in seconds for
every sensor except the online binary sensor and device tracker.

## 5. Reading catalogue (static table, R7)

Key → unit, HA device class, state class, section. The first six keys are the binary protocol's
sensor list (spec 001 `binary-protocol.md`, codes 0x01–0x06; Weaam, SCRUM-19, FR-072); a value of
`INT32_MIN` in the frame means the read failed and is carried as **null** (never a number). The
other rows are proposals for contract v0.2 (no binary code yet):

| Key | Unit | Device class | Section |
|---|---|---|---|
| `temperature` | °C | temperature | Weather |
| `humidity` | % | humidity | Weather |
| `pressure` | hPa | atmospheric_pressure | Weather |
| `illuminance` | lx | illuminance | Weather |
| `soil_moisture` | % | moisture | Soil |
| `voltage` | V | voltage | Devices |
| `soil_temp` (v0.2) | °C | temperature | Soil |
| `wind_speed` | m/s | wind_speed | Weather |
| `rain` | mm | precipitation | Weather |
| `leaf_wetness` | % | – | Crop protection |
| `trap_count` | insects | – (state class total) | Crop protection |
| `water_level` | cm | distance | Water |
| `body_temp` | °C | temperature | Herd |
| `activity` | steps/h | – | Herd |
| `speed` | km/h | speed | Vehicles |

Unknown key → generic sensor, no unit, no section (US3-AS3). Final keys are set by the contract
change FR-030; this table follows it.

## 6. Network KPI snapshot (MQTT, `solaris/data/network/stats`, FR-005, FR-036)

Retained, QoS 1, published by `datapublisher` every `KPI_PERIOD_S`.
Schema: [contracts/kpi-topic.md](contracts/kpi-topic.md).

| Field | Type | Rule |
|---|---|---|
| `published_at` | ISO 8601 UTC string | publish time |
| `window_start`, `window_end` | ISO 8601 UTC string | `[now − KPI_WINDOW_MIN, now)` |
| `reporting_rate_pct` | number 0–100 or null | LOCATION cycles received ÷ expected (§7 `LocationCycles`, totals over nodes); null when nothing is expected. Not a radio PDR (FR-070, FR-071) |
| `cycles_received`, `cycles_expected` | integer ≥ 0 | totals behind the rate |
| `seq_gap_skipped` | integer ≥ 0 | `seq_num` values skipped in the window (INFO, not losses) |
| `latency_p50_s`, `latency_p95_s` | number ≥ 0 or null | null when no latency values |
| `latency_samples` | integer ≥ 0 | |
| `store_forward_count` | integer ≥ 0 | `received_at − gw_received_at > KPI_LATE_THRESHOLD_S` |
| `kpi_version` | string `"1"` | for later additive changes |

HA side: one sensor per numeric field with a fixed `expire_after: 120` s, i.e. two periods at the
default 60 s (US1-AS3). Entity ids are `sensor.solaris_kpi_<field>` (e.g.
`sensor.solaris_kpi_reporting_rate_pct`, `sensor.solaris_kpi_latency_p95_s`); the Field Console
(§11) reads them by these ids. HA does not read `KPI_PERIOD_S`, so the period MUST stay ≤ 60 s; a longer
period needs this value changed in the same change (one value per layer, constitution III). Plus:
- `sensor.solaris_nodes_reporting` (template, FR-008): count of registry records with
  `offline == false`; attribute `known` = record count.
- `binary_sensor.solaris_network_problem` (template, FR-010): on when the reporting rate < setting, p95 >
  setting, or any `an` record has an active `an_link` condition; unavailable when KPIs are.

## 7. Repository addition (`ingestor/storage/base.py`, R6)

`late_count(since, until, threshold_s) -> int`: number of records in `[since, until)` on
`received_at` with `gw_received_at` not null and `received_at − gw_received_at > threshold_s`.
Implemented in both back ends, covered by the repository contract tests.

**Seq gaps (contract #29, FR-070)**:

| Entity.field | Rule |
|---|---|
| `AuditEvent.event_type` | adds `seq_gap` (severity `info`); `sequence_gap` stays allowed for stored history only, never written again. Migration `0003_seq_gap_audit` recreates the CHECK from every `AuditEvent` value |
| `SeqGapEvent` (table `missing_data_events`, unchanged name and columns) | one row per gap: `device_id`, `detected_at`, `expected_seq`, `received_seq`, `missing_count` (= the number of `seq_num` values **skipped**, not lost), `audit_id` → the `seq_gap` audit, whose `details` hold `previous_seq`, `received_seq`, `skipped_count`, `seq_gap_id` |
| `DeliveryCounts.missing` | read as "skipped": the sum of `missing_count`; reports call it `seq_skipped` |

**Report cycles (FR-071, FR-074)**: `LocationCycles(device_id, location_msgs, cycles_received,
cycles_expected, rate)` from `ingestor/analytics/cycles.py`. Slots are `interval_s` wide, counted
from `since`; a node's expected slots run from the slot of its first LOCATION `timestamp` in
`[since, until)` to the last slot before `until`; a slot with at least one LOCATION (by the node's
`timestamp`, so held or burst frames land in their own slot) counts once; `rate` =
`cycles_received / cycles_expected` (null when 0 expected).

## 8. Alert event (existing `solaris_alert`, extended types)

Unchanged shape: `alert_id, type, severity, device_id, value, raised_at, cleared_at, state`. New
`type` values: `irrigation`, `fever`, `an_link_down`, `node_alert` (with `code`, `message` in
`value`). Notification ids: `solaris_<type>_<device_id>`.

## 9. Translation table (`ha/dashboards/i18n/{en,he}.yaml`, R9–R10)

Flat `key: text`, one table for dashboards and alerts. Keys used in `source.yaml` (`!t key`) feed
the two dashboards; `alert.*` keys feed the generated `ha/packages/solaris_notify.yaml`. Every key
MUST exist in both files, and alert texts use the same `{placeholders}` in both languages;
`build.py --check` enforces it.

## 10. Tag sighting (User Story 0)

**MQTT** (`solaris/tags/<tag_id>/location`, retained, QoS 1; normative text: contract §3.5 after
the tags PR):

| Field | Type | Required | Rule |
|---|---|---|---|
| `tag_id` | string | yes | `^[0-9a-f]{8}$`, equals the topic's `<tag_id>` |
| `type` | string | yes | `"location"`, equals the last topic level |
| `timestamp` | timestamp (contract §2 format) | yes | when `heard_by` heard the tag (node time − `age_s`) |
| `lat`, `lon` | number | yes | WGS-84, −90…90 / −180…180 (the node's position) |
| `accuracy_m` | number | yes | ≥ 0, BLE range estimate (HA circle radius) |
| `heard_by` | string | yes | a node `device_id` (contract §2 pattern) |
| `rssi` | integer | yes | −127…0 dBm, the tag's BLE signal at `heard_by` |
| `via` | array of string | yes | 1–8 items, each 1–40 chars, path order from the tag |
| `seq_num` | integer | yes | 0…2³²−1, the TAG_REPORT frame's (shared by its tags) |
| `hops` | integer | no | ≥ 0, mesh hops of the frame |
| `gw_received_at` | timestamp | no | contract §5.5 / PR #21 clock rule |
| `timestamp_source` | `"node"` \| `"gateway"` | no | contract §3.5 / PR #24 review: which clock set `timestamp` (absent means `"node"`); tracks `heard_by`'s clock state |

**Database** (`tag_sightings`, migrations `0002_tag_sightings`, `0005_tag_timestamp_source`): `id`, `tag_id` (CHECK pattern),
`timestamp`, `received_at`, `gw_received_at`, `timestamp_source`, `heard_by`, `lat`, `lon`, `accuracy_m`, `rssi`,
`hops`, `via` (jsonb), `seq_num` (CHECK range), `frame_repeat` (bool, true when `classify_seq`
said `duplicate`), `extra_data` (jsonb, unknown fields). Unique replay index on
`(tag_id, heard_by, timestamp, seq_num)`. Append-only like the other tables.

**Repository** (`ingestor/storage/base.py`): `TagSighting` dataclass; `IngestResult.tag`;
`is_tag_replay(TagReplayKey)`; `tag_sightings(since, until, tag_id=None, heard_by=None,
latest=False)`; `delivery_counts` counts non-repeat tag sightings as received for `heard_by`.

**HA** (`ha/packages/solaris.yaml`): tag registry `sensor.solaris_tag_registry` (attribute `tags`:
`tag_id → first_seen`), one `device_tracker` per tag (unique id `solaris_tag_<tag_id>`, device
`solaris_tag:<tag_id>`, name `Tag <tag_id>`, icon `mdi:tag`), attributes `latitude`, `longitude`,
`gps_accuracy` (= `accuracy_m`), `heard_by`, `rssi`, `timestamp`, `hops`, `path` (`via` joined with
" › "). `script.solaris_remove_tag(tag_id)` clears it. The `tg-` kind of §1 is for a tag that
reports itself as a node; BLE tags heard by nodes are not nodes.

## 12. Sensor readings (User Story 11; contract §3.6, branch `contract/mqtt-v0.1-sensors`)

**Message** `solaris/nodes/<device_id>/sensors`: common fields + `readings: [{sensor_id, name, unit,
value}]` (contract §3.6; names/units = the binary registry; `value` null = failed read).

**Table `sensor_readings`** (migration `0004_sensor_readings`, append-only like the others):

| Entity.field | Type | Rule |
|---|---|---|
| `SensorReading.device_id` | text | the node (contract §2 pattern) |
| `SensorReading.timestamp`, `.received_at`, `.gw_received_at` | timestamptz | as the message (`gw_received_at` nullable) |
| `SensorReading.seq_num` | bigint, nullable | the SENSOR_DATA frame's |
| `SensorReading.sensor_id` | smallint | 0–255, node-local |
| `SensorReading.name` | text | `^[a-z][a-z0-9_]{0,31}$` |
| `SensorReading.unit` | text | ≤ 16 chars, may be empty |
| `SensorReading.value` | double precision, **nullable** | null = failed read; never 0 in its place |

Index `(device_id, sensor_id, timestamp)`. The message itself is also a `telemetry_records` row
(`msg_type` `sensors`), which carries the replay key and the node's sequence; readings are saved in
the same transaction (`IngestResult.readings`). Repository: `sensor_readings(since, until,
device_id=None, latest=False)`; `latest` = newest by `timestamp` per (`device_id`, `sensor_id`).

**HA** (FR-084): registry `NodeRecord.readings` holds the registered keys `<name>_<sensor_id>`;
discovery object `sensor/<name>_<sensor_id>`. Mapping of known names (package anchor
`&solaris_sensor_classes`): temperature → temperature °C, humidity → humidity % (from `%RH`),
pressure → atmospheric_pressure hPa, voltage → voltage V, illuminance → illuminance lx, altitude →
distance m; others: no class, the message's unit. Diagnostic `sensor_id`s (Edge field-demo table):
10, 11 (battery, USB voltage), 12, 13, 27 (PMU, processor, IMU temperature).

## 11. Field Console (User Story 9)

**Area file** `ha/www/solaris/areas/<name>.json` (format of the simulator's `MESH_AREA`; made by
`simulator/tools/fetch_area.py`, which shares `simulator/fetch_osm_area.py`'s queries; FR-067):

| Field | Type | Rule |
|---|---|---|
| `name` | string | shown in the map header |
| `center` | `[lat, lon]` | WGS-84; origin of every `x`/`y` below |
| `radius_m` | integer | 2 000–25 000; the area's circle, used to pick the file (the dashed ring is the devices' extent, FR-066) |
| `fields` | list of `{c, p, n?}` | `c` ∈ `crop`, `orchard`, `vineyard`, `pasture`, `greenhouse`, `yard`; `p` polygon of `[x, y]` metres (x east, y south); `n` optional name |
| `roads` | list of `{c, p}` | `c` ∈ `major`, `minor`, `track`; `p` polyline |
| `water` | list of polygons | `[x, y]` metres |
| `places` | list of `{n, k, x, y}` | village names |
| `attribution` | string | OSM ODbL notice, shown on the map |
| `gateway` | `{lat, lon, label?}` | optional; the Gateway and HQ laptop position (spec 004: recorded on the day). Used only while this area is the one shown; else the panel's `config.gateway`; else no Gateway is drawn. |

**Online layers and live areas** (FR-075, FR-076, 2026-11-26). Map: OSM standard tiles, else Esri
World Street Map (two-tile check: different bytes and HTTP 200); Satellite: Esri World Imagery;
each with `referrerPolicy` and an attribution. Live area: an area-file object built in the browser
from Overpass (`console/osm-area.js`, same queries, classes and simplification as
`fetch_osm_area.py`), stored in IndexedDB (`console/area-store.js`, database `solaris-console`,
store `areas`, key = file name `live-<lat>-<lon>-<radius>.json`), listed with the index's entries
for `pickArea`; "Save area for offline" downloads it. Live-fetch limits (Overpass fair use): radius =
devices' ring + 1 km, rounded up to 100 m, between 2 and 5 km (2 km with no device); at most one
fetch at a time and once per place (a new place = the centre moved ≥ 500 m); one combined query;
backoff 4/8/16 s on 429/502/503/504; 60 s timeout per mirror. Profiles: `online_fallback: false` (field
test) disables tiles and live fetch; `report_interval_s` (field test 30; 60 with 4 nodes) sets node and tag staleness
to 2.5 × that interval (FR-073).

**Area index** `ha/www/solaris/areas/index.json`, rewritten by `fetch_area.py` (`--reindex` after
hand edits): `{default, areas: [{file, name, center, radius_m, gateway?}]}`. The console shows the
area whose circle contains the devices' centre, the smallest if several; none → plain background
(plus online tiles if `online_fallback` is not `false` and they load). `default` is the simulation's
area when no centre is configured.

**Framing** (`console/fit.js`, FR-066). Input: every node and tag with a position (`id`, `lat`,
`lon`, `stale`). Positions at 0,0 have no fix and are skipped (the contract has no satellites field); stale ones
are skipped while a fresh one exists. Centre = median latitude and median longitude; a position more
than 20 km from it is an outlier (named in the map note and the browser log); two groups far apart:
the group of the point nearest the median. Ring = farthest framed position + max(150 m, 15 %),
at least 300 m. One position: centred at zoom 16. No position: the Gateway, else HA's home
(`hass.config`), else the simulation's centre. The map refits while auto-fit is on and a position
not framed before appears; a pan or zoom by the operator turns auto-fit off; *Fit to devices* turns
it on and refits. `stale`: HaSource = node status not ok, tag older than 2.5 × the profile's
`report_interval_s` when set (75 s in `field-test`), else 2.5 × 15 min; SimSource =
node stale by the simulator's rule.

**Data sources** (FR-061). The view (`field-console.js`) draws whatever its source returns; the
source is picked by configuration: panel_custom `config` in `ha/packages/solaris.yaml`
(`source: ha`, `areas: areas/index.json`) or the URL of the standalone page `console.html`
(`source`, `areas`, `area` (pin one file), `center` (`gateway` | `home` | `lat,lon`; the
simulation's centre, FR-069), `gateway`, `scenario`, `online_fallback`, `lang`, `theme`,
`hq_label`; default `source=sim`).

| Method / event | HaSource (`console/ha-source.js`) | SimSource (`console/sim-source.js`) |
|---|---|---|
| `start(ctx)` | ctx = labels, language, catalog, config; the view hands over the shown area with `setArea()` | + scenario, centre, the area containing the centre (re-projected onto the centre) |
| `devices()` | nodes from `hass` (view model below) + the Gateway (config or shown area) | simulated devices (catalog kinds), incl. sinks, relays, mules |
| `tags()` | tag trackers (§10) | tags near nodes, carried, or walking between nodes |
| `kpis()` | §6 entities and FR-008 (tiles below) | the simulator's six tiles: sensors reporting, delivered, latency, store & forward, peak duty cycle, HQ uplinks |
| `links()` / `coverage()` / `uplinks()` | node → AN or Gateway (433 MHz); none; Gateway USB → HQ | backbone links (relay → sink, sink ↔ sink, node → sink when access band = backbone band); access-band range of repeaters; sink → HQ by LTE (while uploading) or USB |
| `log()`, `detail(item)`, `legend()` | `state_changed` rows; facts from HA | ingested frames with latency, S&F/FAILOVER/ALERT; the simulator's facts and sparklines |
| `now()` | wall clock | simulated clock |
| events `change`, `packet`, `reset` | on `state_changed` | each hop and upload; on reset |
| `controls` | none | clock, play/pause, speed, coverage, faults, walkthrough |

Every item the view gets has: `id`, `kind`, `shape`, `lat`/`lon`, `ring` (`ok`/`warn`/`crit`/`off`),
`chip` (status text and class), `route` (ids, `HQ` last), and optional `battery`, `rssi`,
`lastRx`, `queue`, `delivered`, `tagsHeard`, `badge`, `stale`. Tags add `key` (`tag:<id>`), `acc`, `heardBy`.

**Catalog** `ha/www/solaris/console/catalog.json`: generated by `ha/dashboards/build.py` from
`ha/dashboards/console.yaml` and the DeviceKind table of §1 (`interval_min`, `name_key`), so
intervals have one source (constitution III).

| Field | Rule |
|---|---|
| `kinds.<key>.shape` | `node`, `mobile`, `mule`, `an`, `r`, `gw` |
| `kinds.<key>.mobile`, `.infra` | booleans (filters Mobile / Infrastructure) |
| `kinds.<key>.role` | `node` (default), `relay`, `mule`, `sink` |
| `kinds.<key>.uplink`, `.failover` | sinks: `lte` or `usb`; hands held frames to a peer sink |
| `kinds.<key>.sensors` | keys of `sensors` |
| `kinds.<key>.interval_min` | from §1; absent for `gateway` |
| `sensors.<key>` | `unit`, `dp` (decimals), `bytes` (payload format v1), `model` (`diurnal`, `wave`, `sawtooth`, `daylight`, `counter`, `speed` with their parameters) |

**Scenario** `ha/www/solaris/console/scenarios/<name>.json` (`design.json`: the simulator's full
network; `field-test.json`: 3 nodes, Gateway, 3 tags):

| Field | Rule |
|---|---|
| `subtitle`, `footnote`, `hq_label`, `uplink_note`, texts in `walkthrough` and `faults` | `{en, he}`, same placeholders in both |
| `radio` | `access_band`, `backbone_band`, `bands.<MHz>` (`tx_dbm`, `pl0_db`, `n`, `budget_s`, `duty_pct`), `sensitivity_dbm`, `slope_db`, frame sizes, `advert_s`, `uplink` (`period_s`, `failover_after_s`) |
| `generator` | `auto` (sensors on the site's fields, repeater grid, sinks near places, pump, fleet; parameters) or `fixed` (`devices` by `lat`/`lon` or `dx`/`dy` metres from the site's Gateway; `tags` `near`, `walk`, `on`) |
| `faults` | `{id, type: power_off \| uplink_down \| fade, target: {id} \| {kind} \| {busiest: kind}, db?, label}` |
| `roles` | named picks used by the walkthrough (`relayed`, `pump`, `fault`, `peer`, `reroute`, `edge`, `kind`, `mule`, `sensor`, `walker`) |
| `walkthrough.steps` | `title`, `desc`, `points`, `setup` (`faults`, `select` role, `speed`), `live` lines with `{role.queue}`-style values, `done` (`check` name + role), `done_text` |

**View model of HaSource** (in memory, rebuilt from `hass` on each update; nothing is stored):

| Item | From | Rule |
|---|---|---|
| node | device identifier `solaris_<device_id>` | position from its `device_tracker`; battery % from its battery sensor; kind, `offline`, `last_rx`, `an_id` from §3 |
| node status | §3 + §2 interval | `offline` if `offline`; `stale` if now − `last_rx` > 2.5 × interval of the kind; else `ok` |
| tag | device identifier `solaris_tag:<tag_id>` | attributes of §10; `path` split on " › " |
| route | node: `[node, an_id?, gateway, HQ]`; tag: `path` items mapped to known positions, then HQ | ids without a position are skipped |
| KPI | `sensor.solaris_kpi_*` (§6) | `unknown`/`unavailable`/missing → "–" |
| nodes reporting | §3 | records with `offline == false` / record count: the rule of `sensor.solaris_nodes_reporting` (§6), so both show the same number; stale count shown beside it |
| log row | `state_changed` of a node or tag entity | type `LOC`, `BAT`, `SEEN`, `UP`/`DOWN`, `TAG`; newest first; at most 80 |

**Translations**: keys `console.*` (and `kind.*` for kind names) in §9's tables; `build.py` writes
`ha/www/solaris/i18n.json` (`{"en": {…}, "he": {…}}`).
