# Research: Home Assistant Dashboard and Extended Telemetry (feature 005)

**Date**: 2026-11-24 · **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)

Each entry gives the decision, why, and what else was considered. "HA" is Home Assistant
`2026.11.2`, the version pinned in `docker/docker-compose.yml`.

## R1. Kind of a device: id prefix, resolved in one place

- **Decision**: one kind table in `ha/packages/solaris.yaml` (an anchored `variables` block, like
  `&solaris_defaults` today) maps prefix → kind key, area, default interval and view. Order
  matters: longest prefix first (`trk-` before `tr-`, `cow-` before anything shorter). A device id
  that matches no prefix is `unknown`. The kind is stored in the node registry record when the
  device is first seen, so every later step reads it instead of re-parsing the id.
- **Rationale**: spec FR-013/FR-037; constitution III (one place). Re-parsing in each automation
  would copy the table.
- **Alternatives**: a `kind` payload field (needs a contract change, FR-013 keeps it for later);
  per-device operator setting (per-node work, against VII).

## R2. New devices reach the right view: areas from discovery + automatic sections

- **Decision**: each kind has an HA **area** (`solaris_soil`, `solaris_weather`, `solaris_trap`,
  `solaris_leaf`, `solaris_water`, `solaris_herd`, `solaris_vehicles`, `solaris_backbone`,
  `solaris_tags`, `solaris_unknown`). The discovery `device` block sets
  `suggested_area` to the kind's area name, so HA puts the device there when it is created. The
  dashboard views use built-in **automatic sections** ("Entities" type, filtered by area and
  entity domain/device class), which "stay up to date when you add or remove devices and
  entities". Maps use the built-in map card with `show_all: true` plus conditions (no entity
  list).
- **Verification step (first implementation task)**: the automatic-section YAML form is not
  documented as text; build one in the HA 2026.11.2 UI, open the raw editor, and copy its exact
  YAML into the dashboard source. If it cannot be expressed in YAML mode, fall back to the
  built-in **area card** per kind (also auto-listing) and record the change here.
- **Area creation**: HA creates an area from `suggested_area` when it does not exist yet, so no
  seed step is needed. If the 2026.11.2 check shows otherwise, the quickstart adds a one-time
  admin step that creates the 10 areas.
- **Rationale**: spec FR-003 (registration assigns the grouping; built-in cards list it), FR-002
  (built-in only), VII (no roster, no per-node YAML).
- **Alternatives**: labels (cannot be set from MQTT discovery; would need a per-device admin
  action); a roster file (per-node edits); HACS `auto-entities` (add-on, FR-002 forbids as a
  requirement); entity-filter (needs an explicit entity list).
- **Caveat**: `suggested_area` only applies when the device is created. A device whose kind
  changes (renamed id) is a new device anyway, so this is fine.

### R2 verification (task T024, 2026-11-24, HA 2026.11.2)

- **Automatic section = a `strategy:` section** (raw config of a UI-made dashboard, from Ron):

  ```yaml
  views:
    - type: sections
      sections:
        - strategy:
            type: entities
            entity_types: [light]
            target:
              area_id: living_room
            group_by: area
  ```

  `type: device` also exists but needs a per-installation `device_id`, so it is **not used** (it
  would break on a fresh clone).
- **Keys of `type: entities`** (read from the frontend bundle shipped in the HA image,
  `hass_frontend/frontend_latest/66086…js` and the editor in `45251…js`):
  - `target` is an HA target: `area_id`, `label_id`, `entity_id` (and device/floor), each a string
    or a list. `label_id` works.
  - `entity_types`: list of `domain` or `domain/device_class` strings, e.g. `sensor`,
    `device_tracker`, `binary_sensor/connectivity`, `sensor/battery`. Without `entity_types` or a
    target the section shows a "no criteria" message.
  - `group_by`: `area`, `floor` or `none` (default; the editor removes `none`).
  - `include_config_and_diagnostic: true` is needed to list **diagnostic** entities (battery and
    last-seen are diagnostic after T028); otherwise they are skipped unless they carry a label
    from `target.label_id`.
  - optional `title` (a heading card is added).
- **Areas from discovery**: a throwaway MQTT discovery config with `device.suggested_area:
  "Solaris R2 probe"` (published through HA's `mqtt.publish`) **created** the missing area
  `solaris_r2_probe` and put the device in it (`area_devices` returned it). So no area setup step
  is needed; the area names of data-model §1 are created on the first device of each kind. Ron's
  concern (areas cannot be created from YAML) is met this way; labels stay unused because
  discovery cannot set them.
- **Side effect**: HA 2026.11 prefixes new entity ids with the area name
  (`sensor.solaris_r2_probe_solaris_r2_area_test_probe`). Entity ids are therefore not stable
  across kinds; tests and scripts look entities up by `unique_id` (as contracts/ha-entities.md
  already says), and dashboard sections select by area and type, never by entity id.
- **Leftover**: the empty area `solaris_r2_probe` from the probe stays in HA until deleted in the
  UI (*Settings → Areas*). The probe's device and config were removed.
- **Map card**: not captured; the plan keeps the documented `type: map` with `show_all: true` and
  `conditions` (dashboards docs); verified when T040 renders the dashboard.

## R3. Staleness and offline with one per-kind interval

- **Decision**: per kind, an `input_number.solaris_interval_<kind>_min` (12 helpers: 11 kinds +
  unknown), seeded once with the spec defaults. For a device of kind *k*:
  `timeout = missed_reports × interval_k` (existing `solaris_offline_missed_reports`, default 3).
  - **Staleness**: each discovered reading gets `expire_after = timeout` seconds.
  - **Offline**: the existing offline sweep uses the device's `timeout` instead of the global
    interval.
  - `input_number.solaris_report_interval_min` (global, feature 002) is **retired**: its value
    seeds `unknown` on upgrade, then it is removed from the package and from
    `docs/alert-policy.md`.
- **Interval change**: an automation triggered by any `solaris_interval_*` helper republishes the
  discovery configs of every registered device of that kind (same script as first registration,
  R4), so `expire_after` follows (spec US2-AS2).
- **Rationale**: FR-011, FR-012 ("exactly when"): both use the same number from the same helper.
- **Alternatives**: `expire_after` fixed at registration (does not follow changes); a template
  sensor per reading for staleness (per-node entities in YAML, against VII).

## R4. One discovery script

- **Decision**: move the discovery payload list out of `solaris_ingest` into
  `script.solaris_publish_discovery(device_id)`. It is the only place that builds discovery
  configs. Callers: ingest (new device), interval change (R3), first message of a new reading
  type (R7), and `solaris_remove_node` (which reads the same list to clear configs, so removal
  never misses an entity).
- **Rationale**: constitution III; FR-019 (no second discovery script, but one script in the
  package is the existing mechanism refactored).

## R5. AN hierarchy (`via_device`)

- **Decision**: when a message carries the receiving-AN field (FR-035, name proposed as
  `gw_id`, R12), and it differs from the device's stored AN, the package republishes the device's
  discovery configs with `device.via_device = "solaris_<an_id>"` and stores the new AN in the
  registry record. Until FR-035 is agreed, no `via_device` is set (devices are flat).
- **Rationale**: FR-021 ("following the latest AN"); republishing only on change keeps MQTT
  traffic low.

## R6. Network KPIs: a separate publisher process in the data service

- **Decision**: new module `ingestor/kpi.py`, run as its own Compose service `data-kpi` from the
  same image (`python -m ingestor.kpi`). Every `KPI_PERIOD_S` (60) it computes, for the window
  `[now − KPI_WINDOW_MIN, now)` (60 min), using the existing `TelemetryRepository`:
  - reporting rate at HQ (amended 2026-11-26, R18, contract #29): LOCATION cycles received ÷ expected
  from `location_cycles()` totals (the TOTAL row of `report delivery`), plus the cycle counts and
  `seq_gap_skipped` (diagnostic). Never a ratio from `seq_num` gaps; the official field-test PDR is
  `tools/kpi/link_report.py` on the Gateway USB log;
  - latency p50/p95: `percentiles()` over all `latency_values()` (same as `report latency` ALL);
  - store & forward count: a new repository method `late_count(since, until, threshold_s)`:
    records with `gw_received_at` set and `received_at − gw_received_at > threshold_s` (90 s).
  It publishes one retained QoS 1 JSON message on `solaris/data/network/stats` as broker user
  **`datapublisher`** (ACL: write that one topic only). The worker and `observer` are unchanged.
- **Rationale**: FR-005–FR-009, SC-002 ("match the reports exactly": same repository calls and
  same functions). A separate process keeps the ingest path untouched and gives the publishing
  identity its own credentials.
- **Alternatives**: a thread in the worker (mixes two broker identities in one process);
  HA SQL sensor on PostgreSQL (HA would compute KPIs, against spec "not re-computed in HA");
  writing as `observer` (FR-009 forbids).
- **Empty window**: no records → `reporting_rate_pct`, `latency_p50_s`, `latency_p95_s` are `null`;
  HA shows "unknown", not 0.

## R7. Field readings (after FR-030 is agreed)

- **Decision**: one MQTT trigger on `solaris/nodes/+/sensor_data`. The payload carries a
  `readings` object (`{"soil_moisture": 23.4, …}`, FR-030 proposal). For each key not yet
  registered for that device, the package publishes a sensor discovery config using a **reading
  catalogue** (key → unit, device class, state class, icon, view section), adapted from the
  proposal's unit table. Unknown keys get a generic sensor (no unit, no view section), so they
  show on the device page (US3-AS3). Registered keys per device are kept in the registry record.
- **Rationale**: zero per-node YAML; one catalogue (III).

## R8. Alerts: irrigation, fever, AN link down

- **Decision**: HA triggers cannot match entities by pattern, and per-device triggers would be
  per-node YAML, so one `solaris_condition_sweep` automation runs every minute (like the offline
  sweep) over the registry: for each device of the relevant
  kind, read the reading entity, track "below/above since" in the registry record, raise when the
  duration passes, clear on recovery. One persistent notification id per device and alert
  (`solaris_irrigation_<id>`, `solaris_fever_<id>`, `solaris_an_link_<id>`), and a
  `solaris_alert` event on raise and clear (feature 002 mechanism, FR-018).
- **Rationale**: the sweep matches the existing pattern and is testable the same way. SC-005's
  1-minute bound matches the sweep period.

## R9. Notifications: one notify group, bilingual text

- **Decision**: a script `script.solaris_notify(alert_id, key, values, state)` is the only place
  that sends alerts. It (1) creates or dismisses the persistent notification, (2) calls
  `notify.solaris_operators` with the same text, and (3) fires `solaris_alert` (existing event
  shape). The text comes from the `alert.*` keys of the same translation files as the dashboards
  (R10): `build.py` also generates `ha/packages/solaris_notify.yaml`, which holds only
  `script.solaris_notify` with the message table `{key: {he: "…", en: "…"}}` inlined. Hebrew line,
  then English line, values (id, numbers, units) substituted once into each. The group is a
  legacy `notify` group platform entry in the package whose members come from
  `!include_dir_list ../notify_members` (one git-ignored file per phone; the folder is committed
  empty, so a fresh clone starts, quickstart Q9). T005 checks that an empty group loads.
- **Verified 2026-11-24 (T024, HA 2026.11.2)**: a legacy group with **no** members passes the config
  check but HA does not create `notify.solaris_operators`, and a call to it stops the script even
  with `continue_on_error: true` ("Action notify.solaris_operators not found"). So the group always
  has one committed member, `notify_members/00-noop.yaml` → `notify.solaris_noop`, a built-in
  `command_line` notify that discards the message (`cat > /dev/null`). With it the group exists on
  a fresh clone, a call succeeds, and each alert still has exactly one persistent notification
  (created by `script.solaris_notify` with a fixed id, so it can be dismissed). The fallback named
  in T005 (a `persistent_notification` member) was rejected: it would add a second, undismissable
  notification per alert. A missing or empty group must not
  fail the script (`continue_on_error: true` on the notify call).
- **Rationale**: FR-018, clarification on language; one sending path (III).
- **Alternatives**: notify entity groups (UI-only); per-alert notify calls (duplicated text).

## R10. Two dashboards from one source

- **Decision**:
  - Source `ha/dashboards/source.yaml`: the full dashboard (4 views) with translatable strings
    written as `!t key`.
  - Translations `ha/dashboards/i18n/en.yaml`, `ha/dashboards/i18n/he.yaml` (flat `key: text`).
  - Generator `ha/dashboards/build.py` (Python 3.12, `PyYAML==6.0.4`, exact pin in
    `ha/requirements.txt`): writes `ha/dashboards/generated/solaris_en.yaml` and
    `solaris_he.yaml`, plus `ha/packages/solaris_notify.yaml` (R9); all committed, so HA needs no
    build step. `--check` regenerates in memory and
    exits 1 if a committed file differs or any key is missing in a language (SC-009).
  - The Hebrew build wraps markdown-card text in `<div dir="rtl">`; layout direction otherwise
    follows the user's HA language (HA renders RTL for Hebrew).
  - Registered as two YAML-mode dashboards in `docker/homeassistant/config/configuration.yaml`
    (`lovelace: dashboards: solaris-he / solaris-en`, `mode: yaml`), with `ha/dashboards`
    mounted read-only at `/config/solaris_dashboards`.
  - Each user picks their default dashboard in their HA profile (quickstart Q8).
- **Rationale**: Ron's decision (spec *Technology inputs*); constitution V (exact pin), IV (all in
  `ha/` and `docker/`).
- **Alternatives**: Jinja templates in cards (built-in cards do not template titles); HA's own
  translation (does not cover dashboard text); hand-kept twin files (drift).

## R11. Admin-only settings, non-admin farm operator

- **Decision**: settings (all `input_number` helpers, `script.solaris_remove_node`) appear on
  **no** card of the two Solaris dashboards. They are reachable only under *Settings →
  Helpers / Scripts*, which HA shows to admins only. The farm operator is a non-admin user.
- **Known limit**: HA has no per-entity permissions; a non-admin could still call a service
  through the API with their token. Acceptable for the field test; recorded, not mitigated
  (SC-008 is tested through the UI).

## R12. Contract proposals (FR-030 to FR-037)

- **Decision**: draft them in [contracts/contract-proposals.md](contracts/contract-proposals.md);
  they are moved into `project/contracts/mqtt-v0.1.md` §5 (as v0.2 additive types) in a separate
  contracts PR with all reviewers, as for T085 in feature 003. Topic names: `sensor_data`,
  `error`, `device_status` under `solaris/nodes/<device_id>/` (tags: R15); KPI topic
  `solaris/data/network/stats`; receiving-AN field `gw_id` (reserved optional, set by the
  receiving device like `gw_received_at`).
- **Rationale**: constitution I; the existing contract already plans `sensor_data`, `error`,
  `device_status` (§5.1). The ACL for `publisher` grows by those types only after agreement.

## R13. Mocks (constitution II)

- **Decision**: `simulator/publish_fixture.py` gains `--kinds` (device ids with kind prefixes)
  for the v0.1 parts now. A new `simulator/publish_extended.py` publishes FR-030–FR-034 sample
  messages; it is used only on a dev broker whose ACL has the proposed topics enabled
  (`docker/mosquitto/config/acl.proposed`, not the default) until the contract is agreed. A KPI
  fake is not needed: `data-kpi` runs against the stack.
- **Rationale**: work against mocks without pretending the contract is agreed.

## R14. Tests

- **Decision**:
  - `ingestor/tests/test_kpi.py`: KPI payload from the in-memory repository equals the report
    functions' numbers for the same window (SC-002); `late_count` on both back ends (repository
    contract tests).
  - `ha/tests/test_build.py` (pytest, run on host): `build.py --check` passes; every `!t` key
    exists in both languages; both outputs have identical structure apart from strings.
  - HA behaviour (staleness, offline per kind, alerts, notify, discovery, views) is validated by
    quickstart scenarios against the running stack, as in features 002 and 003, with a live demo
    script `simulator/test_ha_dashboard_demo.py` (PASS/FAIL per case, reads HA's REST API with
    the token from `.ha-token`, never printed).

## R15. User Story 0: tags on the map (spec 004 FR-008 to FR-010)

- **Contract placement**: a new §3.5 "Tag location" in `contracts/mqtt-v0.1.md`, a new topic family
  `solaris/tags/<tag_id>/<type>` beside `solaris/nodes/…`, a `$defs/tag_location` schema entry, and
  topic-family dispatch in `validate_examples.validate_message` (a `solaris/tags/…` topic is checked
  against `tag_location`, a `solaris/nodes/…` topic against the node types, as today). Kept out of
  §5.5 and the existing §7 rows, which PR #21 edits, so the two PRs touch different lines.
- **`type` is `"location"`** (not spec 004's `tag_location`): it equals the last topic level, the
  same rule as node messages (Ron decides the final shape, spec 004 FR-008).
- **Required fields**: `tag_id`, `type`, `timestamp`, `lat`, `lon`, `accuracy_m`, `heard_by`, `rssi`,
  `via`, `seq_num`. Optional: `hops`, `gw_received_at` (only when the receiving clock is synced,
  PR #21 rule). `seq_num` is required because every tag message comes from a numbered TAG_REPORT
  frame and feeds the node's delivery count.
- **`rssi` here is the tag's BLE signal at `heard_by`**, not the last-hop LoRa signal of §5.5. The
  §5.5 table applies to `solaris/nodes/…`; §3.5 states the tag meaning explicitly. Range −127…0
  (the frame's i8).
- **`via`**: array of 1–8 strings, path order from the tag (`["tag:0000a1b2", "sm-1",
  "gateway"]`); HA shows it joined with " › ".
- **Ingestor**: table `tag_sightings` (migration `0002_tag_sightings`), one row per valid message.
  Replay key `(tag_id, heard_by, timestamp, seq_num)` skips only exact re-deliveries (retained
  messages after a reconnect), like node records. Sequence: the message's `seq_num` goes through the
  same `classify_seq` as the `heard_by` node's other messages; a repeat from the same frame is
  `duplicate` (no audit), stored with `frame_repeat = true`. `delivery_counts` adds the node's
  non-repeat tag sightings to its `received`, so a frame counts once.
- **HA**: a separate automation and a separate tag registry (template sensor), not the node registry,
  so tags get no offline or battery logic. Discovery: config topic
  `homeassistant/device_tracker/solaris_tag_<tag_id>/tag/config` (object id `tag`, which no node
  object uses), unique id `solaris_tag_<tag_id>` (node unique ids always end in `_<object>`, and an
  8-hex id cannot be a node object name), device identifier `solaris_tag:<tag_id>` (`:` cannot occur
  in a device id). Icon `mdi:tag` for tags; node trackers get `mdi:access-point` (new nodes; existing
  ones on re-registration). HA's sidebar Map shows every `device_tracker`, so no dashboard is needed
  for the field test.
- **Simulator**: `simulator/map_demo.py --tags N --walk-tag STEPS`: N tags spread over the nodes, one
  TAG_REPORT-like frame per node (one `seq_num` shared by that node's tags), one tag walking between
  map-01 and map-02 with its `heard_by` switching at the midpoint. Every message passes the shared
  validator first.
- **Alternatives**: tags as nodes under `solaris/nodes/<id>/…` (would make tags nodes with offline
  alerts and clash with node ids); a `tag_seen` type per node (FR-034, superseded: HA would need one
  entity per node-tag pair).

## R16. Field Console (User Story 9)

- **Panel**: `panel_custom` in `ha/packages/solaris.yaml` (`name: solaris-field-console`,
  `module_url: /local/solaris/field-console.js`, `require_admin: false`). Checked on HA 2026.11.2:
  `panel_custom` accepts `module_url`, `config`, `require_admin`, `embed_iframe`. `panel_iframe` no
  longer exists, so the "Network design (simulated)" page is a second `panel_custom`
  (`solaris-network-design`) whose module only hosts an `<iframe>` of the unchanged simulator.
- **Serving**: `ha/www/solaris` is mounted read-only at `/config/www/solaris` (served as
  `/local/solaris/`). The simulator is mounted as one file from `docs/design/` at
  `/config/www/solaris_design/mesh-field-console.html`, so the repository keeps one copy
  (constitution III). Files under `/local/` need no login; nothing secret goes there (the site file
  holds public OSM data and the Gateway position).
- **Data**: from the panel's `hass` object only.
  - Nodes: `hass.devices` entries with identifier `solaris_<device_id>` (the frontend loads the
    full device registry, `config/device_registry/list`, verified in the 2026.11.2 bundle) and
    their entities from `hass.entities` (`device_tracker` = position, `sensor` with device class
    `battery` / `timestamp`, `binary_sensor` = online). Kind, offline flag and HA receive time come
    from `sensor.solaris_node_registry` (`data-model.md §3`). Fallback when a device has no
    identifiers: the device name `Solaris <device_id>`.
  - Tags: devices with identifier `solaris_tag:<tag_id>`; their tracker's attributes
    (`data-model.md §10`).
  - Intervals: `input_number.solaris_interval_<kind>_min`, readable by non-admins.
  - Log: `hass.connection.subscribeEvents(…, "state_changed")`. Checked: `state_changed` is in HA's
    `SUBSCRIBE_ALLOWLIST`, so a non-admin panel may subscribe; the filter keeps entities of Solaris
    devices.
  - KPIs: the US1 entities `sensor.solaris_kpi_<field>` (`data-model.md §6`); absent → "–".
- **Status ring**: offline = registry flag (the alert's rule, one definition); stale = HA receive
  time older than 2.5 × the kind's interval (display only; the factor is the simulator's
  "all heard in the last 2.5 intervals"); else ok.
- **Offline assets**: Leaflet 1.9.4 from the npm tarball `leaflet-1.9.4.tgz`, and IBM Plex Sans,
  Sans Condensed, Mono and Sans Hebrew 5.3.0 woff2 files from the `@fontsource` tarballs (only
  the weights the simulator uses, Latin plus Hebrew). Each tarball's npm sha512 integrity was
  checked on download; `vendor/MANIFEST.sha256` lists every file, and `ha/tests/test_console.py`
  fails if a file changes. `@font-face` rules are added to the document once (font faces declared
  inside a shadow root are not used by Chromium); everything else stays in the panel's shadow root.
- **Site file**: `ha/www/solaris/area.json`, the simulator's `MESH_AREA` format (centre, radius,
  fields, roads, water, places in metres from the centre) plus `gateway` (`lat`, `lon`). It is made
  by `simulator/fetch_osm_area.py`, a stdlib port of the simulator's "Load area" (same Overpass
  queries, classes and simplification). The simulator's own `sim/tools/fetch_osm.py` is not in this
  repository. Until the site is chosen (spec 004 Q4), the committed file is the simulator's
  embedded area (`--from-html`).
- **Language**: `build.py` writes `ha/www/solaris/i18n.json` from the `console.*` and `kind.*` keys
  of the shared tables (FR-026), so `--check` covers it. The console picks `he` when
  `hass.language` is Hebrew, else `en`; Hebrew sets `dir="rtl"` on the page, never on the map.
- **Alternatives**: a Lovelace dashboard with a custom card (needs a resource registration and
  still a custom element); a HACS map card (FR-002 and the "no HACS" decision); serving the panel from
  a separate web server (a second login and CORS); bundling with npm (the "no build step" decision).

## R17. One console, any data source, any site; operator view (2026-11-25)

- **Decision**: split `field-console.js` into a view and two data sources with one interface
  (`data-model.md §11`): HaSource (the former `hass` reading) and SimSource (the design simulator's
  engine, moved out of the page with its behaviour unchanged). Site- and demo-specific data moves to
  files: device kinds and sensors (`console/catalog.json`, generated by `build.py` from
  `ha/dashboards/console.yaml` plus the package's DeviceKind intervals, so intervals keep one
  source), scenarios (`console/scenarios/*.json`, English and Hebrew), sites (site files).
- **Verified**:
  - HA passes the panel `config` as `panel.config` next to `_panel_custom`.
  - The module has top-level imports that wait, so HA may create the element before it is defined:
    properties set before the upgrade must be replayed.
  - Modules imported by the panel module inherit no cache key: the `?v=` is appended to every import.
  - HA 2026.11 keeps the default page system-wide (`frontend/set_system_data`, key `core`,
    `default_panel`) and the sidebar per user (`frontend/set_user_data`, key `sidebar`,
    `panelOrder`/`hiddenPanels`); the default page cannot be hidden, and `get_panels` lists Overview
    (`home`) as not in the sidebar although the frontend shows it.
  - `core.autocrlf` rewrote checksummed files on Windows checkouts: they are `-text` in
    `.gitattributes`.
- **Rationale**: one look for the live network and the design; a field test and the full network
  run on the same code (constitution III, VII); the simulation works offline in the field.
- **Alternatives**: keep the simulator page only (no offline, no other sites, demo names in code);
  a second console for the simulation (two copies of the view); the simulator's in-browser
  OpenStreetMap download (needs internet: replaced by site files and an offline crop).

## R18. Delivery after contract #29, Gateway hold and outbox, sensor names (2026-11-26)

**Decision**: a `seq_num` gap is an INFO `seq_gap` audit, kept with its row for analysis, never a
loss. The field-test PDR is `tools/kpi/link_report.py` on the Gateway board's USB log; the data
service reports the **reporting rate at HQ** instead: LOCATION cycles received ÷ expected at the
report interval, counted by the node's timestamp (data-model §7).

**Rationale**: since #29 (contract §5.5, Q2) a node's seq advances on every radio transmission
(frames with no MQTT topic, retries, ACKs), so a gap at HQ does not mean a lost message; only the
Gateway's log sees every frame. The reporting rate answers the question HQ can answer: did each
node's position arrive once per cycle. Counting by the node's timestamp keeps late frames (the
Gateway holds frames until its clock is synced, `feature/gateway-hold`) and bursts (outage buffer,
`feature/gateway-outbox`) in their own cycle; both arrive in order per node, so they produce no
`seq_gap`. A Gateway restart loses what it held (in memory): those show as `seq_gap`, correctly not
as losses. `feature/gateway-seq-num` publishes `seq_num = epoch × 65 536 + seq`, as the ingestor
already expects; `feature/gateway-serial` adds `--log`, the input of `link_report.py`.

**Alternatives considered**: keep the PDR from gaps (wrong after #29); drop the delivery report
(the team still needs the HQ view during the test); count by arrival time (a burst after an outage
would fill one cycle and leave the others empty).

**Proposed wording for the owners of other specs** (not edited here, folders outside Data & HA):
- spec 003 (US2 "Missing messages are detected and counted", FR-013 to FR-016, SC-010): "A
  `seq_num` gap is recorded as an INFO `seq_gap` for analysis and is not a lost message (contract
  §5.5 after #29). Delivery for the field test is measured on the Gateway's USB log
  (`tools/kpi/link_report.py`); the data service reports LOCATION cycles received ÷ expected."
- spec 004, KPI table, "Node position delivery" (Ron): "Radio delivery per node and point:
  `tools/kpi/link_report.py` on the Gateway USB log (official PDR). At HQ: LOCATION cycles received
  ÷ expected at 60 s (`report delivery`)."

**Sensor names** (Weaam, SCRUM-19): the binary list (`temperature`, `humidity`, `pressure`,
`illuminance`, `soil_moisture`, `voltage`), `INT32_MIN` → null. **Tag ids** (Oshri, SCRUM-21):
derived by the Gateway, iBeacon `major << 16 | minor`, Eddystone-UID last 4 bytes of the instance;
no change on our side (8 hex digits). **Field-test interval** 60 s (later the same day: 30 s, `edge_demo`, PR #36; 60 s with 4 nodes) → stale after 2.5 intervals in the
field-test profile.

## R19. OpenStreetMap tiles online, area data offline (2026-11-26)

**Decision**: Map = OSM standard tiles (`tile.openstreetmap.org`), Referer
`strict-origin-when-cross-origin`, attribution "© OpenStreetMap contributors", tiles only for the
current view; if the two-tile check fails (403 "Access blocked" or a placeholder), Esri World Street
Map. Offline: Fields from area files; online with no matching area file: the area fetched live from
Overpass in the browser (same queries and simplification as `fetch_area.py`), kept in IndexedDB,
and offered as a file ("Save area for offline"). Field-test profile: no tiles, no fetch.

**Rationale**: OSM's tile policy allows interactive use with a valid Referer and attribution, and
forbids bulk download and prefetch; Overpass answers browsers (CORS). IndexedDB keeps a fetched area
across reloads without a server write; a file can be committed to `ha/www/solaris/areas/`.

**Alternatives considered**: CARTO (API key since 2026); Esri only (team prefers OSM); fetching
areas through HA (needs a backend change, no gain over the browser).

