# Implementation Plan: Home Assistant Dashboard and Extended Telemetry

**Branch**: `005-ha-dashboard-telemetry` | **Date**: 2026-11-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/005-ha-dashboard-telemetry/spec.md`

## Summary

The feature extends the existing HA package and the data service. It adds no new discovery
service.

0. **User Story 0 first: field test, deadline Thu 2026-11-26** (spec 004 FR-008 to FR-010, research
   R15).
   - Contract PR `contract/mqtt-v0.1-tags` (from `origin/main`, all MQTT reviewers, merged by Wed
     2026-11-25): §3.5 `solaris/tags/<tag_id>/location`, schema `$defs/tag_location`, examples,
     validator topic-family dispatch, §6 broker users, §7 open-question row.
   - Ingestor: tags subscription, `tag_sightings` table (migration 0002), the frame's `seq_num`
     into the `heard_by` node's sequence, `report tags` CSV.
   - HA: one `device_tracker` per tag (unique id `solaris_tag_<tag_id>`, accuracy circle, `heard_by`,
     `rssi`, path), separate tag registry, node pins and tag circles on the sidebar Map.
   - Simulator: `map_demo.py --tags N --walk-tag STEPS`. Validation record for the bench test.

1. **Device kinds** (R1, R2): the kind comes from the device-id prefix. Registration stores the kind
   and puts the device in that kind's HA area through `suggested_area`. The dashboard views list
   each area with built-in automatic sections, so new devices appear without anyone editing the
   dashboard.
2. **One interval per kind** (R3, R4): every reading gets
   `expire_after = missed_reports × interval_kind`, and the offline sweep uses the same number.
   - Changing an interval republishes the discovery configs of that kind.
   - Discovery is built in one script, `script.solaris_publish_discovery`.
3. **KPIs** (R6): a new process in the data service, `data-kpi`, runs from the same image and has
   its own broker user, `datapublisher`.
   - Every 60 s it publishes delivery %, latency p50/p95 and the store & forward count for the
     last 60 min on `solaris/data/network/stats`.
   - It uses the same repository calls as `ingestor.report`.
   - HA computes "nodes reporting" itself and decides "network healthy".
4. **Alerts** (R8, R9): a minute sweep raises irrigation, fever and AN-link-down alerts. Every alert
   goes through `script.solaris_notify`, which:
   - creates a persistent notification;
   - sends to `notify.solaris_operators`;
   - fires a `solaris_alert` event;
   - writes the text in Hebrew, then English.
5. **Dashboards** (R10, R11): `ha/dashboards/build.py` generates a Hebrew and an English YAML
   dashboard, plus the notify script's message table, from one source and one translation table.
   - No card exposes a setting.
   - The farm operator is a non-admin user.
6. **Contract dependencies** (R12): FR-030 to FR-037 are drafted in
   [contracts/contract-proposals.md](contracts/contract-proposals.md) and
   [contracts/kpi-topic.md](contracts/kpi-topic.md). They go to the reviewers in a separate
   contracts PR.
   - Parts that depend on them are built behind the agreed-topic step.
   - Until the merge, they are tested only on a dev broker that uses `acl.proposed`.
7. **Field Console (US9, P2, after the bench test passes)** (R16): a Home Assistant sidebar panel
   with the simulator's look on live data.
   - One web component `ha/www/solaris/field-console.js`, no build step; `ha/www/solaris` is
     mounted read-only and served at `/local/solaris/`; `panel_custom` entries in the package.
   - Data only from the panel's `hass` object; nodes and tags found by their device identifiers.
   - Offline: vendored Leaflet 1.9.4 and IBM Plex fonts; base map from the area file containing the
     devices' centre (`areas/*.json`, made by `simulator/tools/fetch_area.py`).
   - Labels from the shared translation table (`console.*`), generated into `i18n.json`.
   - Generalized 2026-11-25 (R17): the view draws what a data source gives it; `source: ha`
     (live, HaSource) or `source: sim` (the simulator's engine, SimSource), by panel config or on
     the standalone page `console.html`. Kinds and sensors in `console/catalog.json` (generated
     with the package's intervals), scenarios in `console/scenarios/`, sites as area files.
   - Map driven by device locations 2026-11-25 (FR-066 to FR-069): `console/fit.js` frames the
     devices (median centre, outliers > 20 km, stale and no-fix left out, auto-fit until the
     operator moves the map); the area file is picked by the devices' centre from
     `areas/index.json`; the simulation is generated around a configured centre.
8. **Operator view** (R17): `simulator/ha_tidy.py` removes test leftovers the supported way and
   sets the Field Console as default page and the operator sidebar (FR-064, FR-065).
9. **Contract #29 and Gateway branches** (R18, 2026-11-26): seq gaps become INFO `seq_gap`
   (migration 0003); `report delivery` shows LOCATION cycles received ÷ expected
   (`ingestor/analytics/cycles.py`); the official field-test PDR is `tools/kpi/link_report.py`.
   Sensor keys follow the binary list; field-test interval 30 s (`edge_demo`), staleness 75 s.
11. **Node sensors for Sunday's demo** (US11, 2026-11-26): contract §3.6 on its own branch;
    ingestor table `sensor_readings` (migration 0004) and `report sensors`; HA generic
    registration per (node, name, sensor_id) from one mapping; Field Console tiles with sparklines
    from HA history; simulator `map_demo.py --sensors`.
10. **OSM online, OSM data offline** (R19): Map = OSM tiles with Esri World Street Map fallback;
    live Overpass area fetch in the browser (`console/osm-area.js`, IndexedDB `console/area-store.js`).
   - The unchanged simulator is a second panel, "Network design (simulated)".

## Technical Context

**Language/Version**:
- HA YAML package (Jinja templates) on `ghcr.io/home-assistant/home-assistant:2026.11.2`
  (unchanged pin).
- Python 3.12 for `ingestor/kpi.py` (existing image `python:3.12.16-slim-trixie`), the generator
  and the simulator.

**Primary Dependencies**:
- Existing pins: `paho-mqtt==2.1.0`, `SQLAlchemy==2.0.58`, `numpy==2.5.5`, `pytest==9.2.0`.
- New: `PyYAML==6.0.4` (latest, `pip index versions` 2026-11-24) in `ha/requirements.txt`, used by
  the generator only (host or CI, not in a container).
- US9, vendored (no package manager at run time): Leaflet `1.9.4` (BSD-2-Clause) and IBM Plex Sans,
  Sans Condensed, Mono, Sans Hebrew `5.3.0` woff2 (`@fontsource`, OFL-1.1); exact versions and
  sha256 in `ha/www/solaris/vendor/MANIFEST.sha256`.

**Storage**:
- PostgreSQL (feature 003): migrations `0002_tag_sightings` and `0005_tag_timestamp_source` (US0,
  `data-model.md §10`), `0003_seq_gap_audit` (#29, `§7`), `0004_sensor_readings` (US11, `§12`),
  and repository read methods `tag_sightings`, `sensor_readings`, `late_count`.
- HA state: helpers and the registry attributes. HA's recorder must keep at least 7 days
  (`purge_keep_days: 10`, the HA default, stated explicitly; FR-022).

**Testing**:
- pytest: `ingestor/tests/test_kpi.py`, repository contract tests for `late_count`,
  `ha/tests/test_build.py` and `ha/tests/test_console.py` (vendor checksums, no external hosts,
  site file, OSM conversion, console translations).
- Field Console (US9): quickstart V21–V25 in a browser, with screenshots.
- HA behaviour: quickstart scenarios V1–V20 and the live demo `simulator/test_ha_dashboard_demo.py`.

**Target Platform**: the team Docker Compose stack on Windows/Linux dev machines, and later the HQ
host.

**Project Type**: home-automation configuration plus a small service (an extension of the existing
layer).

**Performance Goals**:
- KPI publish every 60 s, computed in under 5 s for a 60-min window at field-test scale.
- Alerts within 1 min of their condition (SC-005).
- New device in its view within 1 min (SC-004).

**Constraints**:
- Built-in HA cards only (FR-002).
- Zero per-node YAML (constitution VII).
- Contract v0.1 topics only until the contracts PR merges.
- `observer` stays read-only.
- Thresholds and intervals are placeholders (spec *Defaults*).

**Scale/Scope**:
- Field test: up to about 50 devices, 11 kinds, 2–3 ANs.
- 4 views × 2 languages.
- About 25 helpers.

## Constitution Check

*GATE: checked before Phase 0, re-checked after Phase 1.*

| Principle | Check | Result |
|---|---|---|
| I. Contracts First (US0) | The tag topic is used only after the tags contract PR is merged by all reviewers; until then on a dev broker with `acl.proposed`. Its own PR, separate from PR #21. | PASS |
| I. Contracts First | The new topics, types and fields (FR-030–FR-037) are proposals only and are not used until all reviewers agree in a contracts PR. HA subscribes only to v0.1 topics. Reviewer set: resolved in constitution v2.0.3 (feature 003 T067 / I2: every listed contract reviewer approves `contracts/mqtt-v0.1.md`). | PASS |
| II. Work Against Mocks | Fixture publisher `--kinds`. `publish_extended.py` for the proposed types on a dev ACL. `data-kpi` runs against the in-memory repository in tests. | PASS |
| III. Single Source of Truth | One kind table, one reading catalogue, one discovery script, one notify script and one translation table, each in one place. The generator writes derived files; `--check` stops drift. Defaults stay only in `solaris_seed_defaults`. KPI topic name in `ingestor/config.py`. | PASS |
| IV. Layer Ownership | All changes are in `ha/`, `ingestor/`, `simulator/`, `docker/`, `docs/` (Ron). `contracts/` changes go through the separate reviewed PR. | PASS |
| V. Reproducible Environments | `PyYAML==6.0.4` exact; images unchanged. `MQTT_DATAPUBLISHER_PASSWORD` and the phone files in `notify_members/` come from example files and are git-ignored; the empty folder is committed so a fresh clone starts. | PASS |
| VI. Observability & Integrity | Latency comes only from `gw_received_at` via the data service. The store & forward count is exposed. `data-kpi` logs each publish. No payload latency is used. 2026-11-26 (#29, R18): `seq_num` gaps are still detected and counted (INFO `seq_gap` audit, `seq_skipped` in `report delivery`), duplicates and late frames too; since the contract (§5.5, agreed by its reviewers) says a gap at HQ is not a lost message, missing frames are counted where every frame is seen, the Gateway USB log (`tools/kpi/link_report.py`). The constitution's wording "detect and count missing … messages" may deserve a PATCH clarification by the team; not changed here. | PASS |
| VII. Simplicity | Two additions: the dashboard generator and the `data-kpi` process. Justified in Complexity Tracking. Every new top-level item has a README section. | PASS (justified) |
| VIII. Measurable Outcomes | KPIs: Packet Delivery Ratio and mesh latency, shown live and identical to the reports (SC-002, V8). | PASS |
| US9 Field Console | I: no new topic or field. III: one simulator copy (mounted), labels from the one translation table, offline rule from the registry, report intervals from the DeviceKind table (copied into the catalog by the generator). IV: everything under `ha/`, `simulator/`, `docs/`. V: Leaflet 1.9.4 and fonts 5.3.0 exact, with checksums (stored byte-exact, `-text`). VII: no per-node config; no site or demo name in code (test); the panel, the data-source split, the catalog and the scenario files are justified in Complexity Tracking. VIII: validation with screenshots (SC-013, SC-016). | PASS (justified) |
| US11 Node sensors | I: the new topic `solaris/nodes/<id>/sensors` is contract §3.6 on its own branch `contract/mqtt-v0.1-sensors` with all reviewers named (Yair, Weaam, Oshri); 005 does not commit `contracts/`, its `sensors` tests skip until the merge, the ACL line is in `acl.proposed` only (FR-087). III: names and units from the one binary registry (contract), HA classes from one mapping, diagnostic ids from one list. IV: `ingestor/`, `ha/`, `simulator/`, `docker/` (dev ACL), `docs/`. VII: no per-type or per-node code; one generic discovery script beside the existing one (same pattern); the `sensor_readings` table is justified in Complexity Tracking. VIII: validation with screenshots (SC-022). | PASS (justified) |

**Post-design re-check (after Phase 1)**: still PASS. The design adds no topic outside the
proposals, and every derived file has one source.

## Project Structure

### Documentation (this feature)

```text
specs/005-ha-dashboard-telemetry/
├── spec.md
├── plan.md              # this file
├── research.md          # R1–R14
├── data-model.md
├── quickstart.md        # setup, deployment steps Q8/Q9, validation V1–V20
├── contracts/
│   ├── README.md
│   ├── kpi-topic.md          # proposal (MQTT reviewers)
│   ├── contract-proposals.md # proposals FR-030–FR-037 (MQTT reviewers)
│   ├── ha-entities.md        # internal
│   └── dashboard-build.md    # internal
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root `project/`)

```text
ha/
├── README.md                    # + dashboards, generator, kinds, settings
├── requirements.txt             # new: PyYAML==6.0.4
├── packages/
│   ├── solaris.yaml             # kinds, per-kind intervals, discovery script, sweeps, KPI sensors, notify group
│   └── solaris_notify.yaml      # generated: script.solaris_notify + message table
├── dashboards/
│   ├── source.yaml              # one dashboard definition, strings as !t key
│   ├── i18n/en.yaml, he.yaml    # one translation table (dashboards + alert.* + console.*)
│   ├── build.py                 # generator (--check); also writes ha/www/solaris/i18n.json
│   └── generated/solaris_en.yaml, solaris_he.yaml
├── www/solaris/                 # US9: served at /local/solaris/ (read-only mount)
│   ├── field-console.js         # the Field Console view (web component)
│   ├── console/                 # data sources and data (R17)
│   │   ├── ha-source.js, sim-source.js, util.js, fit.js (framing, area choice)
│   │   ├── catalog.json         # generated by build.py from ha/dashboards/console.yaml + intervals
│   │   ├── scenarios/design.json, field-test.json
│   │   └── areas/field-test-demo.json
│   ├── console.html             # standalone page (source=sim by default)
│   ├── network-design.js        # frame around the unchanged simulator
│   ├── i18n.json                # generated
│   ├── areas/                   # area files + index.json (simulator/tools/fetch_area.py), FR-067
│   └── vendor/                  # Leaflet 1.9.4, IBM Plex woff2, licences, MANIFEST.sha256
└── tests/test_build.py, test_console.py, test_tidy.py

ingestor/
├── worker.py                    # US0: tag topic -> tag_sightings, seq into heard_by node
├── report.py                    # US0: `tags` command
├── migrations/versions/0002_tag_sightings.py   # US0
├── kpi.py                       # new: KPI publisher process (python -m ingestor.kpi)
├── config.py                    # + KPI_TOPIC, KPI_PERIOD_S, KPI_WINDOW_MIN, KPI_LATE_THRESHOLD_S
├── storage/base.py, memory.py, postgres.py   # + late_count
└── tests/test_kpi.py, test_repository_contract.py (+late_count)

simulator/
├── map_demo.py                  # US0: --tags N, --walk-tag STEPS
├── publish_fixture.py           # + --kinds
├── publish_extended.py          # new: proposed types (dev ACL only)
├── fetch_osm_area.py            # US9: OpenStreetMap queries, classes, simplification (port of the simulator's loader)
├── tools/fetch_area.py          # US9: area file for a centre or for HA's device positions; updates areas/index.json
├── ha_tidy.py                   # operator view: remove test leftovers, default page, sidebar
└── test_ha_dashboard_demo.py    # new: live PASS/FAIL demo

docker/
├── docker-compose.yml           # + data-kpi service; HA mounts ha/dashboards; ACL file selectable
├── .env.example                 # + MQTT_DATAPUBLISHER_PASSWORD, MOSQUITTO_ACL
├── mosquitto/config/acl         # + datapublisher, homeassistant read solaris/data/# (after KPI topic agreed)
├── mosquitto/config/acl.proposed  # dev only: proposed node types
└── homeassistant/config/
    ├── configuration.yaml       # + lovelace dashboards (yaml mode), recorder purge_keep_days
    └── notify_members/          # .gitkeep + phone.yaml.example committed; one git-ignored file per phone

docs/design/mesh-field-console.html   # US9: the design simulator, kept unchanged
docs/alert-policy.md             # per-kind intervals, new alert types, notify group, bilingual text
docs/validation/<date>-feature-005.md
docs/validation/2026-11-2x-field-test-us0.md   # US0 simulated run + Friday bench test

contracts/ (separate PR `contract/mqtt-v0.1-tags`, all MQTT reviewers)
├── mqtt-v0.1.md                 # §3.5 tags, §6 users, §7 row
├── schemas/mqtt-v0.1.schema.json  # $defs/tag_location
├── examples/v0.1/{valid,invalid}/tag_location__*.json
└── validate_examples.py         # topic-family dispatch, tag constants
```

**Structure Decision**: no new top-level folder. `ha/` gains `dashboards/` and `tests/`, and
`ingestor/` gains one process module. Contract text changes happen only in `project/contracts/`,
through the separate reviewed PR.

### Delivery order

0. **US0 (deadline Thu 2026-11-26)**: contract PR first (merged by Wed 25), then ingestor, HA,
   simulator, validation record. Broker ACL for tags goes into the default `acl` once the contract
   PR is merged (on `acl.proposed` before that).
1. **v0.1 part, buildable now**:
   - kinds, areas, per-kind intervals, `expire_after`, discovery script, diagnostics;
   - nodes reporting;
   - generator and both dashboards (empty sections for future types);
   - notify script and group; low battery and offline alerts through it.
2. **KPI part**: `late_count`, `data-kpi` and the KPI sensors and health indicator.
   - Code and tests can be done now.
   - The ACL lines and HA's subscription wait for the KPI topic agreement (kpi-topic.md).
   - Until then `data-kpi` sits behind the Compose profile `kpi`, and its healthcheck counts only
     publishes the broker acknowledged (MQTT v5 PUBACK reason code), so it never reports healthy
     while its topic is denied.
3. **Contracts PR**: P1–P7 into `project/contracts/`, with schema, examples and the
   validator, plus the ACL update for `publisher`.
4. **After the merge**: sensor_data, device_status, error, `gw_id`/`via_device`, and the
   irrigation, fever and AN-link-down alerts.
5. **US9 Field Console** (P2): only after the spec 004 bench test passes (Fri 2026-11-27). It needs
   no contract change; its KPI tiles fill once US1's sensors exist.

## Complexity Tracking

| Addition | Why needed | Simpler alternative rejected because |
|---|---|---|
| Dashboard generator (`ha/dashboards/build.py`, PyYAML) | Ron's decision: two language dashboards from one source; built-in cards cannot translate titles | Two hand-kept files drift (spec edge case). HA translations do not cover dashboard text. |
| Field Console panel (`ha/www/solaris/`, vendored Leaflet and fonts) | Ron's decision (US9): the simulator's look on live data, usable offline in the field | Built-in cards cannot draw the simulator's layout, route lines or rings; CDN assets fail without internet; an npm build is excluded by the decision. |
| Data-source split of the console (view + HaSource + SimSource, one interface; R17) | Ron's decision 2026-11-25: one console for the live network and the simulation, any site (FR-061). Two real uses exist (VII: abstraction only with a second real use) | Two consoles would copy the view; keeping the simulator page only leaves demo names in code, needs internet and fits one site. |
| Generated console catalog (`console/catalog.json` from `console.yaml` + package intervals) | FR-062: kinds, capabilities and sensors as data; intervals must keep their one source (III) | A hand-kept JSON would copy the intervals; reading the package YAML in the browser would need a YAML parser. |
| Scenario files (`console/scenarios/*.json`) | FR-062: the full design and the 3-node field test on the same code; texts in both languages | Scenarios in code put demo names (AN-1, TRK-1, carriers) and texts into the modules (FR-062 forbids it). |
| Live area fetch in the browser (`console/osm-area.js`) and its IndexedDB store (`console/area-store.js`) | FR-076: online with no area file, the operator still gets the site's fields; the fetched area survives a reload offline and can be saved as a file | Server-side fetch through HA needs a backend change; fetching on every load fails offline; only tiles gives no field shapes offline |
| `ingestor/analytics/cycles.py` and migration `0003_seq_gap_audit` | FR-070, FR-071: after #29 the report needs a measure HQ can give (cycles by node timestamp) and a new INFO audit type the CHECK must allow | Keeping the seq-gap ratio is wrong after #29; reusing `sequence_gap` (a WARNING named as a loss) would keep the wrong meaning |
| Field-test report interval 30 s (`edge_demo`, PR #36; 60 s with 4 nodes) as a **profile override** (`console/profiles/field-test.json` `report_interval_s`, `ingestor/config.py` `LOCATION_INTERVAL_S` default, HA interval helper set to 1 min by the checklist), not a new DeviceKind | FR-073 (Oshri, SCRUM-21: field-test nodes report every 60 s); FR-062 keeps the DeviceKind table as the one source of the kinds' intervals, and the field test is a run setting, not a kind | A `field-test` DeviceKind would need its own id prefix on the real nodes (not decided) and would change their HA area and views; one more interval row per kind would change production defaults for a two-day test |
| Table `sensor_readings` (migration 0004) beside `telemetry_records` | FR-082: one row per reading with a typed, nullable value, queryable per node and sensor; a message has up to 64 readings | Readings in `extra_data` JSON of the message row: no typed column, no index per sensor, `--latest` per sensor would scan JSON |
| Separate `data-kpi` process | FR-009: its own broker identity with write access to one topic; ingest path unchanged | A worker thread would mix two broker identities in one process. Writing as `observer` breaks its read-only rule. |
| Condition sweep in HA (minute loop) | Per-device duration alerts without per-device YAML | Per-entity triggers need per-node YAML (VII). Template binary sensors with `delay_on` need one per device. |
