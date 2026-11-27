# Feature Specification: Home Assistant Dashboard and Extended Telemetry

**Feature Branch**: `005-ha-dashboard-telemetry`

**Created**: 2026-11-24

**Status**: Draft. **Rescoped 2026-11-24**: User Story 0 (field test, deadline Thu 2026-11-26)
comes first; everything else follows it. **Added 2026-11-24**: User Story 9 (Field Console, P2),
started only after the spec 004 bench test (Fri 2026-11-27) passes.

**Input**: User description: "Home Assistant dashboard and extended telemetry (feature 005).
Input: docs/design/ha-integration-proposal.md (adapt, don't copy). Keep contract v0.1 topics and
device_id rules and the existing auto-registration in ha/packages/solaris.yaml (constitution VII),
no second discovery script. In scope: the dashboard (overview / fields / livestock / devices
views, built-in cards first), network KPI sensors published by the data service from its existing
reports, alert events, automations (silent sensor, low battery, Advanced Node link down),
expire_after = 3 × report interval per kind, via_device = the Advanced Node that carried the frame.
Sensor readings, node alerts, infrastructure health and TAG_SEEN need contract work. Latency comes
from the data service, never from the payload. Thresholds and report intervals are placeholders
until the real hardware confirms them."

## Overview

Phase A made nodes appear in Home Assistant (HA) with battery, location and online status, and
Phase B (feature 003) stores every message and measures the network KPIs. What is missing is a
place where the team and, later, the farm operator **see** the network and the farm: is the network
healthy, what do the fields and animals report, which device needs attention, and what went wrong.

This feature builds that dashboard on top of what already exists. It does **not** replace the
proposal's own topic layout and discovery script: the proposal (`docs/design/ha-integration-proposal.md`)
was written for a different layout (`solaris/<ID>/state`, uppercase ids, a separate discovery
service). Here every reading keeps the contract's form `solaris/nodes/<device_id>/<type>`, device
ids stay lowercase per contract v0.1, and new devices are registered by the existing HA package.

**Priority change (2026-11-24)**: Yair's spec 004 (field test, PR #23, branch `spec/004-field-test`,
`specs/004-field-test-locations/spec.md`) must be done before Monday 2026-11-30. Its rows owned by
the Data & HA layer are **FR-008** (MQTT tags contract), **FR-009** (HA map with node pins and tag
circles) and **FR-010** (the ingestor stores node and tag positions). They become **User Story 0**
here (FR-040 to FR-047), due Thursday 2026-11-26 so the Friday bench test can use them. That spec
is Yair's and is not edited here; this feature only implements its Data & HA rows.

The rest of the feature has two parts with different readiness:
- **Ready now** (built on contract v0.1 data and the data service): network KPIs, staleness and
  battery alerts for every node, positions on the map, signal diagnostics, the dashboard frame.
- **Waits for contract work** (constitution I): field and animal readings, node alerts,
  Advanced Node and relay health, tag sightings, and which Advanced Node carried a frame. This spec
  defines what HA does with them; the message formats are proposed to the contract reviewers
  (FR-030 to FR-037) and only built once agreed.

### Actors

- **Farm operator**: looks at the dashboard and acts on notifications (irrigate, check an animal,
  fix a device). Not a network engineer. Non-admin HA user: sees all four views, changes no
  settings and removes no devices.
- **Network operator** (the team during the field test): watches delivery, latency and the
  backbone; fixes devices. HA admin: changes settings (FR-024) and removes devices.
- **Data service** (feature 003): already computes delivery and latency; here it also publishes
  them. Device online state and "nodes reporting" stay in HA.
- **Contract reviewers**: agree the new message types (constitution I).

### KPI impact (constitution VIII)

Makes the two SRS KPIs, **Packet Delivery Ratio** and **mesh latency**, visible live, computed by
the data service from stored raw data (feature 003), not re-computed in HA and never taken from a
message payload. It does not change how they are measured.

## Clarifications

### Session 2026-11-24

- Q: Which side counts "nodes reporting", the data service or Home Assistant? → A: Home Assistant,
  from its own per-device online state and the operator's per-kind intervals. The data service KPI
  message carries delivery ratio, latency p50/p95 and store & forward count only.
- Q: What can the farm operator see and change compared with the network team? → A: One
  dashboard, two roles: the farm operator is a non-admin user who sees all four views; changing
  settings and removing devices is for admins only.
- Q: Where should alert notifications reach the farm operator? → A: (revised by Ron's decision,
  same day) Every alert goes to one notify group, `notify.solaris_operators`, never to a single
  phone; every alert also creates a persistent notification, so nothing is lost without phones.
  Supersedes the first answer (push split by farm/network audience).
- Q: What language should the dashboard and notifications use? → A: (revised by Ron's decision,
  same day) One source definition in `ha/` generates two dashboards, Hebrew and English; each user
  sets theirs as default. Only titles, headings and markdown text are translated; entity ids, units
  and YAML keys stay English. The Hebrew dashboard reads correctly right-to-left. Supersedes the
  first answer (titles following each user's HA language).
- Q: How far back should map trails and history graphs go? → A: Trails 24 h, graphs 7 days;
  older data lives in the data service.
- Q: Which language should alert notifications use, given one shared notify group? → A: Both in
  each message: Hebrew first, then English; values (device id, numbers, units) written once. Same
  text in the push and the persistent notification, from the same translation table as the
  dashboards.
- Q: Should high mesh latency also make the "network healthy" indicator a problem? → A: Yes: a
  problem also when p95 mesh latency exceeds 60 s (placeholder, admin setting).

### Session 2026-11-24 (Field Console, Ron's decision)

- Q: What is the Field Console and where does it live? → A: A Home Assistant sidebar page (custom
  panel "Field Console") with the look of the Mesh Field Console simulator
  (`docs/design/mesh-field-console.html`, kept unchanged), showing live data. Priority P2, after the
  field-test story; it is merged and used in the field only after the Friday bench test passes
  (built early on Ron's request, see Assumptions).
- Q: Where does its data come from? → A: Only from Home Assistant's own state (no new topic, no
  direct broker or database access): node and tag trackers, battery and last-seen entities, the
  registries, the data service's KPI entities (US1), and HA's state-change stream for the log.
- Q: Does it need the internet? → A: No. Map library and fonts are vendored; the base map is the
  "Fields" vector layer from a site file generated before the test. Online tiles are optional.
- Q: Which language? → A: The 005 decision: English and Hebrew labels from the shared translation
  table; the layout reads correctly right-to-left.
- Q: Is the simulator itself shown? → A: Yes, unchanged, as a second sidebar page "Network design
  (simulated)", clearly marked as simulated.

### Session 2026-11-25 (one console for any data source and any site; operator view, Ron)

- Q: Live data and the simulation in one console? → A: Yes. One view (layout, map, panels; the
  simulator's look) and a data source chosen by configuration: **ha** (live, from HA's state) or
  **sim** (the design simulator's engine, moved out of the page). Both give the view the same
  things: devices, tags, KPIs, links, a stream of events, the site map.
- Q: What may the code know about a site or a demo? → A: Nothing. The site map, device kinds and
  their capabilities (infrastructure, mobile, role, uplink, sensors), sensor definitions and units,
  report intervals, fault scenarios and walkthrough texts live in data files. Report intervals stay
  in the package's DeviceKind table (one source). A 3-node field test and the full design with
  Advanced Nodes and relays run on the same code.
- Q: Where does the simulation run? → A: In the console panel when its config says `source: sim`,
  and on a standalone page served next to it (no HA needed); both offline.
- Q: What should an operator see in HA? → A: Only what they need: Field Console (the default page),
  the two Solaris dashboards, Map, Activity (logbook) and Settings; HA's other panels are hidden,
  not deleted. Test leftovers (nodes, tags, retained messages, scratch dashboards, orphaned helpers)
  are removed by a repeatable script, so a used stack and a fresh clone look the same.
- Q: What decides where the console map looks? → A: The devices. The view frames all current node
  and tag positions (median centre, so one bad GPS fix does not drag it; positions more than 20 km
  from the median, without a fix or stale are left out of the framing). The site map is picked from
  a set of area files by the devices' centre; with no matching file the map is a plain background,
  with online tiles if they load. The simulation is generated around a chosen centre (Gateway, HA
  home or a position) instead of one fixed site.

### Session 2026-11-26 (contract #29, Jira SCRUM-33/19/21, Gateway branches, online map; Ron)

- Q: How is delivery measured now that a `seq_num` gap is not a lost message (contract #29 on main,
  SCRUM-33 a)? → A: The official field-test PDR comes from the Gateway board's USB log
  (`tools/kpi/link_report.py` on `gateway/publish.py --log`), not from the data service. The data
  service keeps every gap for analysis as an INFO `seq_gap` audit (never "missing" or "lost") and
  its delivery report shows, per node, LOCATION report cycles received ÷ expected at the report
  interval, labelled as the reporting rate at HQ.
- Q: Topics for SENSOR_DATA, DEVICE_STATUS, NETWORK_STATUS (SCRUM-33 c)? → A: None before Monday
  2026-11-30; they belong to contract v0.2 (US3, US5, US6 keep waiting). PR #26 (a revert of #21)
  was not intended and is closed by Ron (SCRUM-33 b).
- Q: Which sensor names (Weaam, SCRUM-19)? → A: The binary protocol's list: `temperature`,
  `humidity`, `pressure`, `illuminance`, `soil_moisture`, `voltage` (not `air_temp`/`rh`).
  `INT32_MIN` in a reading means the read failed: the value is null, never a number.
- Q: Tag ids and the field-test interval (Oshri, SCRUM-21)? → A: The Gateway derives `tag_id`:
  iBeacon `major << 16 | minor`, Eddystone-UID the last 4 bytes of the instance (8 hex digits, the
  contract's form). Field-test nodes report every 60 s, so in the field-test profile a node or tag
  is stale after 150 s (2.5 × 60 s). *Decision 2026-11-26 (evening, Ron)*: the field test uses
  Oshri's `edge_demo` build (PR #36), which wakes every **30 s**: stale after 75 s; the alternative,
  with 4 nodes or a busy channel, is 60 s (`EDGE_INTERVAL_S=60`).
- Q: What do Yair's Gateway branches change for us (`feature/gateway-seq-num`, `gateway-hold`,
  `gateway-outbox`, `gateway-serial`)? → A: Frames can arrive late (held until the Gateway's clock
  is synced, then published with their real receive time) or in a burst after a broker outage,
  always in order per node; a Gateway restart loses what it held (seq gaps, INFO). The data service
  and the console accept both without false alarms and count report cycles by the node's own
  timestamp, not by arrival.
- Q: Which online map (decision 2026-11-26)? → A: OpenStreetMap's standard tiles, online only, with
  Referer and attribution and no prefetch or bulk download (OSM tile policy); if they are refused,
  Esri World Street Map. Offline stays the Fields layer from area files (OSM data), plus a live area
  fetch from Overpass when online and no area file matches (kept in the browser, with "Save area for
  offline"). The field-test profile requests no tile and fetches nothing.

### Session 2026-11-26 (evening, Ron: Sunday's demo)

- Q: How do the nodes' sensor readings reach HA for Sunday's demo (2026-11-29), before contract
  v0.2? → A: A new v0.1 topic `solaris/nodes/<device_id>/sensors` (contract change on branch
  `contract/mqtt-v0.1-sensors`, all reviewers, needed by Sat 28): one retained message per
  SENSOR_DATA frame, `readings: [{sensor_id, name, unit, value}]`, names and units from the binary
  registry (SCRUM-19 and Edge #36), `null` for a failed read. DEVICE_STATUS, NETWORK_STATUS and
  ERROR after the demo (SCRUM-33 c).
- Q: How does HA show them without per-type code? → A: One sensor entity per (node, name,
  sensor_id), `unique_id` `solaris_<id>_<name>_<sensor_id>`, registered on first sight by the
  ingest automation; device class and unit from a small mapping of known names; chip voltages and
  temperatures as diagnostics; the Field Console shows them as sensor tiles with sparklines.
- Q: Report interval of the demo build? → A: 30 s (`edge_demo`, PR #36); 60 s with 4 nodes.

## User Scenarios & Testing *(mandatory)*

### User Story 0 – Field test: nodes and tags on the map (Priority: P0, deadline Thu 2026-11-26)

For the field test (spec 004), the operator opens Home Assistant's Map and sees the 3 sensor nodes
as pins and every BLE tag a node heard as a circle at that node's position. Selecting a tag shows
which node heard it, how strongly, when, and the path its report took (`tag › node › gateway`).
Every node and tag report is also stored, so the team can compute the tag detection and placement
KPIs after the test.

**Why this priority**: the field test is the project's main result and has a fixed date (spec 004
timeline: contracts merged Wed 25, every layer done against mocks Thu 26, bench test Fri 27). The
rest of this feature does not block it.

**Independent Test**: With the stack running, the tag simulator places 20 tags around 3 simulated
nodes and walks one tag between two nodes. On the HA Map: 3 node pins, 20 tag circles; the walking
tag moves from node A's position to node B's and its `heard_by` changes. `python -m ingestor.report
tags` exports every sighting as CSV, and `--latest` gives one row per tag.

**Acceptance Scenarios**:

1. **Given** a valid tag message on `solaris/tags/<tag_id>/location`, **Then** HA shows the tag on
   the Map within 1 minute: a circle at `lat`/`lon` with radius `accuracy_m`, an icon different
   from the node pins, and attributes `heard_by`, `rssi`, `timestamp` and the path (`via` joined
   with " › ").
2. **Given** a tag already shown, **When** a newer message for it arrives from another node,
   **Then** the same HA entity moves to the new position and shows the new `heard_by`; no second
   entity appears.
3. **Given** a tag id `0000a1b2` and a node whose device id is `tag_0000a1b2`, **Then** both have
   their own HA entity; neither replaces the other.
4. **Given** a node's `location` messages (contract v0.1), **Then** the node pin is on the same Map
   (feature 002) and the ingestor stores the position, as today.
5. **Given** any tag message, valid or not, **Then** the ingestor stores a valid one as one row in
   the tag sightings table (every message, also when two nodes heard the same tag), and rejects an
   invalid one with a `message_rejected` audit, like node messages.
6. **Given** one node frame that carried 17 tags (17 tag messages with the same `seq_num`), **Then**
   that node's sequence tracking counts the frame once: the first message advances it, the other 16
   count as frame repeats with no audit (no `seq_gap`), and the frame counts once for that node.
7. **Given** a time window, **When** `python -m ingestor.report tags --since … [--latest]` runs,
   **Then** it prints every sighting (or the newest per tag) as a table or CSV with the columns
   needed for the detection and placement KPIs.

---

### User Story 1 – Network health at a glance (Priority: P1)

The operator opens the dashboard's Overview and sees within seconds whether the network is healthy:
how many nodes are reporting out of how many known, the delivery ratio, mesh latency (median and
95th percentile), how many messages arrived late through store & forward, and a map of where the
devices are. A single "network healthy" indicator turns to "problem" when the reporting rate drops below its
threshold.

**Why this priority**: It is the first thing anyone needs, and everything it shows already exists
(feature 003 data, Phase A positions).

**Independent Test**: With the stack running and the fixture publisher sending a 10-node run with
10 % of LOCATION messages dropped, open the Overview: nodes reporting = 10 of 10, reporting rate ≈ 90 %, latency
p50/p95 shown in seconds, all 10 nodes on the map. Stop 3 nodes: once their
silence window passes, "nodes reporting" drops to 7 (computed in HA, FR-008).

**Acceptance Scenarios**:

1. **Given** the data service is running, **When** the Overview is opened, **Then** it shows nodes
   reporting / total, delivery ratio (%), latency p50 and p95 (s), store & forward count and the
   time of the last KPI update; the data service values all cover the same rolling window.
2. **Given** the delivery ratio falls below the health threshold (placeholder 95 %), **When** the
   next KPI update arrives, **Then** the "network healthy" indicator shows a problem; the same
   happens when p95 mesh latency rises above its threshold (placeholder 60 s).
3. **Given** the data service stops publishing, **When** two KPI periods pass, **Then** the KPI
   values show as unavailable rather than keep their last value.
4. **Given** nodes with a known position, **Then** they appear on the Overview map; mobile devices
   show a trail of the last 24 h (FR-022).

---

### User Story 2 – Silent devices and low batteries are flagged per kind (Priority: P1)

Each kind of device reports at its own pace (a soil station every 15 minutes, a collar every 10, an
ATV every 5). A reading that is older than the missed-reports setting (default 3) times its
device's report interval shows as
unavailable instead of an old value, and the existing offline alert uses the same per-kind window.
Low-battery alerts work for every kind of device.

**Why this priority**: Stale values that look current are the most misleading thing a dashboard can
show; Phase A only knows one global interval.

**Independent Test**: Register a 15-minute node and a 5-minute node, then stop both. The 5-minute
node's readings show unavailable and its offline alert fires after about 15 minutes; the 15-minute
node's after about 45 minutes. A battery below the warning level raises the existing warning.

**Acceptance Scenarios**:

1. **Given** a device of a kind with report interval *I* and missed-reports setting *M* (default 3),
   **When** no message arrives for *M* × *I*,
   **Then** its readings show as unavailable and one offline alert is raised (feature 002 rules:
   one per outage, cleared on the next message).
2. **Given** the operator changes a kind's report interval, **Then** both the staleness window and
   the offline alert follow it, for new and existing devices of that kind.
3. **Given** any device kind with a battery, **When** its battery crosses the warning or critical
   level, **Then** the existing battery alert fires (feature 002), unchanged.
4. **Given** a device whose kind is not known, **Then** it uses the default interval (15 min) and is
   listed in the Devices view under "kind unknown".

---

### User Story 3 – Field readings and crop alerts (Priority: P2)

The operator sees soil moisture, soil and air temperature, humidity, pressure, light, leaf wetness,
insect-trap counts and water levels, grouped as Soil, Weather, Crop protection and Water, with
history graphs. When soil moisture stays below a threshold (placeholder 16 %), an "irrigation
needed" notification names the station.

**Why this priority**: It is the farm's main value, but the readings need a new contract message
type first (FR-030).

**Independent Test**: With the contract type agreed, publish field readings for one soil station
and one weather station with the fixture publisher: both appear in the Fields view with the right
units; a soil moisture of 15 % held for the configured time raises one irrigation notification.

**Acceptance Scenarios**:

1. **Given** a field-reading message from a soil, weather, trap, leaf-wetness or water-level device,
   **Then** each reading appears as its own value with its unit and history, under the device.
2. **Given** soil moisture below the irrigation threshold for the configured duration, **Then** one
   notification names the station and value; it is not repeated until the value has recovered.
3. **Given** a reading type the dashboard does not know yet, **Then** it is still recorded (feature
   003) and shown on the device page, but not placed in a view.

---

### User Story 4 – Livestock and vehicles (Priority: P2)

The operator sees each collar's body temperature and activity, the ATV's and tractor's speed, and
where every animal and vehicle is (with recent trails). A body temperature above a threshold
(placeholder 39.5 °C) for a set time raises a "possible fever" notification.

**Why this priority**: Positions already work (contract `location`); temperature, activity and
speed need the same new reading type as US3.

**Independent Test**: Publish locations for two collars and the ATV (works today), then, once the
reading type is agreed, collar readings with 39.8 °C held for the configured time: one fever
notification for that collar.

**Acceptance Scenarios**:

1. **Given** location messages from collars and vehicles, **Then** they appear on the Livestock map
   with a trail of the last 24 h.
2. **Given** collar readings, **Then** body temperature and activity appear per animal with history.
3. **Given** body temperature above the fever threshold for the configured duration, **Then** one
   notification names the animal and value.

---

### User Story 5 – Backbone health: Advanced Nodes and relays (Priority: P2)

The operator sees, for each Advanced Node (AN) and relay: online, LTE link (AN only), queue length,
duty cycle on 915 MHz and 433 MHz, and an overall state (ok, buffering, duty, isolated, warn,
down). When an AN's LTE link is down for longer than its failover delay, a notification says so.
In the device list, each node appears under the AN that last carried its data.

**Why this priority**: Essential for the field test, but every value needs new contract types
(FR-032, FR-033).

**Independent Test**: With the contract types agreed, publish health for AN-1 with LTE down: after
the configured delay (placeholder 10 min) one "AN link down" notification; the Overview's backbone
card and the Devices view show AN-1 as buffering. A node whose messages came through AN-1 is shown
under AN-1.

**Acceptance Scenarios**:

1. **Given** an infrastructure-health message, **Then** each value appears on that AN's or relay's
   device page and in the Overview backbone section.
2. **Given** an AN reports its LTE link down for longer than the failover delay, **Then** one
   notification is raised; it clears when the link is back.
3. **Given** a node's message carried the identity of the AN that received it, **Then** the node is
   shown under that AN; if a later message arrives through another AN, the hierarchy follows it.

---

### User Story 6 – Alerts raised by nodes (Priority: P3)

When a node itself reports a problem (a sensor fault, an error, an alert it detected), HA shows it
as an alert event with the device, a code, a message and a value; it appears in the Devices view's
alert log and is sent as a notification.

**Why this priority**: Useful, but needs a contract message type (FR-031) and the HA-side alerts of
US2–US5 cover most needs first.

**Independent Test**: Publish one node alert: it appears in the alert log within a minute with
device, code and message, and one notification is sent.

**Acceptance Scenarios**:

1. **Given** a node alert message, **Then** one alert event is recorded with device, code, message,
   value and the node's time, and one notification is sent.
2. **Given** an alert code the dashboard does not know, **Then** it is recorded as a generic alert,
   not dropped.

---

### User Story 7 – Tags seen by the network (Priority: P3)

**Superseded by User Story 0 (2026-11-24)**: tag sightings use the field-test tag topic
`solaris/tags/<tag_id>/location` (FR-040), not a `tag_seen` type. What remains here after US0 is a
"Tags" section in the Devices view of the dashboard (US8).

The operator sees which node last saw each BLE/LoRa tag and when, so a tagged item or animal can be
found.

**Why this priority**: Least urgent; the data comes from US0.

**Independent Test**: Publish two sightings of the same tag by different nodes: the tag shows the
later node and time.

**Acceptance Scenarios**:

1. **Given** a tag sighting, **Then** the tag shows the node that saw it, the time and (if sent)
   the signal strength; a later sighting replaces it.

---

### User Story 8 – A dashboard that keeps up with the network (Priority: P1)

The dashboard has four views (Overview, Fields, Livestock, Devices) built from Home Assistant's
built-in cards. When a new device joins, it appears in the right view without anyone hand-editing
the dashboard. The existing registration (feature 002) assigns each new device a grouping by its
kind (an HA area or label), and the views show each group with built-in cards that list a group's
members automatically. No roster file to maintain and no add-on card needed.

**Why this priority**: Without it, every new device needs manual dashboard edits, which defeats the
zero-per-node-YAML rule of feature 002.

**Independent Test**: Register a new soil station and a new collar by publishing their first
messages: both appear in the Fields and Livestock views respectively, with no dashboard edit.

**Acceptance Scenarios**:

1. **Given** the dashboard is installed from the repository, **Then** it has the four views and
   uses only built-in cards (any add-on card is optional and the dashboard works without it).
2. **Given** a new device of a known kind registers, **Then** it appears in its kind's view.
3. **Given** a device is removed with the existing remove action (feature 002), **Then** it
   disappears from all views.

---

### User Story 9 – Field Console: the live network on one page (Priority: P2; built early, merged and used in the field only after the bench test)

During and after the field test, the team opens one Home Assistant page, the **Field Console**, and
sees the whole test network the way the design simulator shows it: a strip of network KPIs, a map
of the site's fields with every node and tag, the selected device's details, a live log of what HQ
receives, and a table of all devices. Unlike the simulator, everything on it is live data from Home
Assistant. Nobody configures anything per node or per tag: a new node or tag appears by itself.
The simulator stays available, unchanged, as a second page marked as simulated.

**Why this priority**: the HA Map (US0) is enough to run the field test; the console makes the
result readable at a glance and matches the design the team presented. It must not distract from
the field test: it was built early on Ron's request (2026-11-24/25) without touching the US0 data
path, and it is merged and used in the field only after the Friday bench test passes.

**Independent Test**: with the stack running and the simulator publishing 3 nodes, 20 tags and one
walking tag (`simulator/map_demo.py --tags 20 --walk-tag …`), open *Field Console*: every node and
tag is on the Fields map, the walking tag moves and its route line follows `tag › node › Gateway ›
HQ`, the log shows new rows at the top, and the device table lists every node with its status. Then
disconnect the laptop from the internet and reload: the page, map and fonts still load.

**Acceptance Scenarios**:

1. **Given** the stack is installed from the repository, **Then** the sidebar has *Field Console*
   and *Network design (simulated)* for admins and non-admins, with no add-on (HACS) and no build
   step.
2. **Given** a node reports a position, **Then** it appears on the console map within 1 minute with
   a status ring: **ok**, **stale** (no report for 2.5 × its kind's interval) or **offline** (the
   same rule as the offline alert), in the simulator's colours.
3. **Given** a tag message, **Then** the tag appears as a circle of radius `accuracy_m` at its
   position; selecting it shows `heard_by`, `rssi`, time and path, and draws the route line
   `tag › node › Gateway › HQ`.
4. **Given** new Solaris states arrive, **Then** each appears as a row at the top of the ingest log
   (newest first, at most 80 rows) without reloading the page.
5. **Given** the data service publishes its KPIs (US1), **Then** the KPI strip shows delivery %,
   latency p50/p95 and store & forward; before that, those tiles show "–" with the reason, and
   "Nodes reporting" (FR-008's rule) still works from HA's own state.
6. **Given** no internet connection, **Then** the console loads completely (code, map library,
   fonts, Fields map); only the optional online map layers are unavailable, and it says so.
7. **Given** a user whose HA language is Hebrew, **Then** every label is in Hebrew and the layout
   reads right-to-left; the map itself is not mirrored.
8. **Given** the console configured with `source: sim` and the full-design scenario on any site
   file, **Then** it shows the simulated network with the simulator's controls (speed, coverage,
   faults, walkthrough), marked as a simulation, and every walkthrough step can be completed.
9. **Given** the 3-node field-test scenario on a different site file, **Then** the same code shows 3
   nodes, one Gateway and the tags, with 433 MHz node → Gateway and USB → HQ, and its own faults and
   walkthrough; no code change is needed to switch scenario or site.
10. **Given** an operator opens HA, **Then** the Field Console is the first page and the sidebar
    shows only Field Console, the Solaris dashboards, Map, Activity and Settings.
11. **Given** nodes and tags reporting anywhere (e.g. around Ariel), **Then** the console map frames
    all of them with a margin, refits when a new device appears, stops refitting once the operator
    pans or zooms, and frames them again on *Fit to devices*; one position more than 20 km away is
    left out of the framing and named in a note; stale positions are drawn faded.
12. **Given** an area file whose circle contains the devices' centre, **Then** its fields, roads,
    water and places are the base map; **given** none, the map is a plain background (online tiles
    if they load) and the console names the tool that makes the area file.

---

### User Story 11 – Node sensors in HA for Sunday's demo (Priority: P1; deadline Sat 2026-11-28)

At Sunday's demo the Edge nodes run the `edge_demo` build, which sends every on-board sensor every
30 s: BME280 temperature, humidity, pressure and altitude, battery and USB voltage, PMU, processor
and IMU temperatures, acceleration, rotation and magnetic field per axis, tilt and compass
heading. The operator opens a node in HA or in the Field Console and sees each value with its
unit, history and a sparkline; a sensor that failed to read shows "unknown", never a fake number.

**Why this priority**: it is what the demo shows; the contract change it needs must be reviewed by
Saturday.

**Independent Test**: the simulator publishes `sensors` messages for 3 fake nodes with the 20
`edge_demo` readings (one of them failing); within one minute each node has 20 sensor entities
with the right units and classes (5 of them diagnostic), the Field Console shows the tiles with
sparklines, and the data service stores one row per reading.

**Acceptance Scenarios**:

1. **Given** a valid `sensors` message (contract §3.6) from a node, **Then** HA has one sensor per
   reading (`unique_id` `solaris_<id>_<name>_<sensor_id>`), named after the reading (e.g.
   "Temperature 1"), with device class and unit for known names and none otherwise; chip voltages
   and temperatures (Edge ids 10–13, 27) are diagnostic.
2. **Given** a reading with `value: null`, **Then** its entity shows unknown and the data service
   stores a null value (never 0).
3. **Given** a later message without a reading the node sent before, **Then** that entity keeps
   its last value and is not removed (contract §3.6).
4. **Given** a reading type nobody mapped (e.g. `type_86`), **Then** it still gets an entity, with
   the message's unit and no device class.
5. **Given** the node is removed (`script.solaris_remove_node`), **Then** its sensor entities go
   too; its next message registers them again.
6. **Given** a node's readings, **Then** `python -m ingestor.report sensors --latest` lists the
   newest value per node and sensor.

### User Story 10 – Full telemetry v0.2: everything the board measures, over any link (Priority: P3; not for the field test, needs contract v0.2)

Requirement from the project lead (Boaz, 2026-11-26). Every device sends everything its board can
measure, and a device's position and the tags it hears still reach HQ when LoRa cannot carry them,
over cellular or satellite. The operator sees each device's full state on its page and in the
Field Console, and knows which link each message came over. Nothing here is used before contract
v0.2 is agreed by its reviewers (constitution I); the field test (Mon 2026-11-30) stays on v0.1.

What a board can measure (to be confirmed per board in Q10-4):
- **GPS**: speed, course, HDOP, satellites in use, GPS time (besides the position of v0.1);
- **BME280**: temperature, humidity, pressure (the binary list's keys, FR-072);
- **PMU**: battery voltage and current, charge state, solar/USB input, board temperature;
- **radio**: RSSI, SNR, airtime and duty cycle, retries, queue length;
- **device status**: uptime, reset reason, firmware version, free memory;
- **errors**: error codes with a value (US6);
- **IMU / compass**, if fitted: heading, tilt, acceleration.

**Why this priority**: it makes the network observable well beyond the field test (diagnosis,
power budget, coverage), but it needs a contract change, new frame types and energy figures first;
none of it is needed for Monday's test.

**Independent Test** (once v0.2 exists): a simulated device publishes one v0.2 message of each
group, then location and tags over a second transport while LoRa is "down"; every value appears on
the device page and in the console with its unit and history, the second-transport messages are
stored once and marked with their transport, and the KPIs show each transport separately.

**Acceptance Scenarios** (draft, to be fixed with the contract):

1. **Given** a v0.2 telemetry message with any subset of the groups above, **Then** each value
   appears on its device page and in the Field Console's device detail with its unit and history;
   diagnostics (radio, status) as diagnostic entities; a failed reading (`INT32_MIN`) is null.
2. **Given** LoRa is down and a device sends its location and tags over cellular or satellite,
   **Then** they are stored and shown like LoRa ones, marked with their transport, and the same
   frame arriving over two links is stored once.
3. **Given** a value type the dashboard does not know, **Then** it is stored and shown as a
   generic sensor (US3-AS3).
4. **Given** messages over several transports, **Then** the reporting rate (FR-071) and latency
   are reported per transport as well as in total.

**Open questions (owner, needed before the contract proposal)**:
- **Q10-1 Rates** (Boaz, Weaam, Oshri): report interval per group (GPS details, BME280, PMU, radio
  stats, status, IMU), and the airtime, duty-cycle and energy cost of each (constitution: any
  feature adding airtime or awake time states its mWh/day).
- **Q10-2 Satellite subset** (Boaz, Yair): which provider and payload size; whether only location +
  tags go over satellite (and how many tags per message); cost per message; latency expected.
- **Q10-3 Transport field** (contract reviewers): name and values (`lora` | `cellular` |
  `satellite`), set by whom (node, Gateway or Advanced Node), on every message or only on
  non-LoRa ones, and how duplicates across links are recognised (`device_id`, `seq_num`,
  `timestamp`).
- **Q10-4 Boards** (Oshri, Weaam): which boards carry an IMU/compass and which PMU fields each
  board exposes.


- **Uppercase ids from the proposal** (`SM-3`): not valid under contract v0.1. Devices use the
  lowercase form (`sm-3`); the dashboard shows the device name, so operators can still read it as
  "SM-3".
- **Store & forward batches**: messages arrive late and in bursts. Readings use the node's
  timestamp; staleness and offline alerts use HA's own arrival time, so a batch arriving within the
  silence window (missed reports × interval) raises nothing, as in feature 003.
- **Data service down**: KPI values become unavailable after two missed updates (US1-AS3); device
  readings keep working, because they come from the nodes, not from the data service.
- **Latency in a payload** (the proposal's `latency_s`): ignored by HA. Latency is shown only from the
  data service's KPIs (computed from `gw_received_at`, feature 003).
- **A device changes the AN it reports through**: the device hierarchy follows the latest AN (US5-AS3);
  no history is lost.
- **Unknown reading key or unknown device kind**: stored and shown on the device page (US3-AS3,
  US2-AS4), never dropped or rejected by HA.
- **Thresholds and intervals**: all are operator-adjustable settings with placeholder defaults; a
  change applies without restart.
- **No phone in the notify group**: the alert still creates its persistent notification and
  appears in the alert log; nothing is lost, and an empty group is not itself an error.
- **The two dashboards drift apart**: not possible by design; both are generated from one source
  (FR-026), and a check fails if a generated dashboard differs from what the source produces.
- **Contract types not agreed yet**: the HA package must not subscribe to or invent topics the
  contract does not define; the views for them stay empty until the contract change is merged.
- **Field Console without a site file**: the map still shows every positioned device on a plain
  background, centred on them, and says the site's Fields map is missing.
- **Field Console with a device that has no position**: it is listed in the device table and the
  log, not on the map.
- **Field Console when the KPI entities do not exist yet (before US1)**: the KPI tiles say "waiting
  for the data service" instead of showing 0.

## Requirements *(mandatory)*

### Functional Requirements

**Field test: nodes and tags on the map (US0; spec 004 FR-008, FR-009, FR-010)**

- **FR-040**: MQTT contract (spec 004 FR-008), changed in a separate contracts PR from `origin/main`
  with all contract reviewers: topic **`solaris/tags/<tag_id>/location`**, retained, QoS 1. Fields:
  `tag_id` (8 lowercase hex digits, MUST equal the topic's `<tag_id>`), `type` = `"location"` (MUST
  equal the last topic level), `timestamp` (when the node heard the tag: node time − `age_s` of the
  TAG_REPORT record), `lat`, `lon`, `accuracy_m`, `heard_by` (the node's `device_id`), `rssi` (the
  tag's BLE signal at that node, dBm), `via` (array, the path), `hops`, `seq_num` (the TAG_REPORT
  frame's, shared by every tag of that frame), `gw_received_at` (contract §5.5 clock rule from
  PR #21: only when the receiving device's clock is synced) and optional `timestamp_source`
  (`"node"` or `"gateway"`, PR #24 review; absent means `"node"`). Schema entry, valid and invalid
  examples, validator support.
- **FR-041**: Publisher rule in the contract: the retained message on `solaris/tags/<tag_id>/location`
  is always the newest sighting; any older sighting arriving live (e.g. `retain=false`) is still
  stored by the ingestor and ignored by HA's live tracker template so the map pin never moves
  backward.
- **FR-042**: Broker ACL: `publisher` may publish `solaris/tags/+/location`; `homeassistant` and
  `observer` may subscribe to it.
- **FR-043**: The ingestor MUST subscribe to `solaris/tags/+/location`, validate each message with
  the shared validator, and store every valid message as one row of a new **tag sightings** table
  (no merging of sightings; only an exact re-delivery of a stored message, such as a retained
  message after a reconnect, is skipped, as for node messages). Invalid messages get a
  `message_rejected` audit (spec 004 FR-010).
- **FR-044**: The tag message's `seq_num` MUST feed the `heard_by` node's sequence tracking (feature
  003 rules). Repeats of the same `seq_num` from one frame count as frame repeats without an audit;
  the first one counts as one received frame for `heard_by` (once per `heard_by`, contract §3.5).
- **FR-045**: `python -m ingestor.report tags` MUST export tag sightings for a window (filters: tag,
  node; `--latest` = newest sighting per tag), as a table or CSV, for the tag detection and
  placement KPIs of spec 004.
- **FR-046**: The HA package MUST register each new tag automatically (no per-tag YAML) as one
  `device_tracker` whose unique id is `solaris_tag_<tag_id>`, which can never equal a node entity's
  unique id. Its GPS accuracy is `accuracy_m` (drawn as the circle); attributes `heard_by`, `rssi`,
  `timestamp`, `hops` and `path` (`via` joined with " › "). Tags use a different icon from nodes, and
  are not nodes: no battery, offline or registry entry for them.
- **FR-047**: Nodes and tags MUST appear together on HA's Map (spec 004 FR-009). A simulator MUST
  publish fake tag messages (N tags spread over the nodes, one tag walking between nodes) through
  the shared validator, so US0 can be tested without hardware; `simulator/map_demo.py` gains these
  options.

**Dashboard**

- **FR-001**: The repository MUST contain a dashboard (in two language versions, FR-026) with four
  views: **Overview** (network health,
  backbone, field map), **Fields** (soil, weather, crop protection, water), **Livestock** (herd,
  vehicles, map with trails) and **Devices** (needs attention, signal and battery, alert log).
- **FR-002**: The dashboard MUST use only built-in HA cards. Add-on cards MAY be offered as optional
  extras, but the four views MUST work without them.
- **FR-003**: New devices MUST appear in the right view without hand-editing the dashboard.
  The existing registration MUST assign each device a grouping by its kind (FR-013), and each view
  MUST list its groups' members automatically with built-in cards. No per-device dashboard entry
  and no roster file.
- **FR-004**: The "needs attention" list MUST show every device that is unavailable, has a low
  battery, an infrastructure state other than ok, or an AN with its link down; and nothing else.

**Network KPIs (from the data service)**

- **FR-005**: The data service MUST publish a network KPI message at a fixed period (default 60 s),
  retained, with: delivery ratio (%), latency p50 and p95 (s), store & forward count, and the window
  and time it covers. It MUST compute these from its existing reports
  (feature 003), not from message payloads.
- **FR-006**: Latency MUST come only from the data service (mesh latency, `gw_received_at` −
  `timestamp`, feature 003). HA MUST NOT read latency from any node message.
- **FR-007**: "Store & forward count" MUST be the number of messages in the window whose arrival at
  HQ was later than their `gw_received_at` by more than a threshold (default 90 s).
- **FR-008**: "Nodes reporting" MUST be computed by HA, not the data service: the number of
  registered devices currently online (FR-012, the same per-kind interval), out of all registered
  devices. It therefore always matches the online state shown per device.
- **FR-009**: The data service's publishing MUST use its own broker identity with write access
  only to the KPI topic; the existing read-only `observer` identity stays read-only.
- **FR-010**: HA MUST show each KPI as a value with history, mark them unavailable after two missed
  periods, and provide a "network healthy" indicator that is a problem when the reporting rate (FR-071) is below a
  threshold (default 95 %), p95 mesh latency is above a threshold (default 60 s), or any AN link
  is down (once US5 data exists).

**Staleness and alerts**

- **FR-011**: Each device kind MUST have a report interval (operator-adjustable, placeholder
  defaults in *Assumptions*). Every reading of a device MUST become unavailable after the
  missed-reports setting (feature 002, default 3) × its kind's interval without a message.
- **FR-012**: The existing offline alert (feature 002) MUST use the same per-kind interval, so a
  device is flagged offline exactly when its readings become unavailable.
- **FR-013**: HA MUST derive each device's kind from a lowercase device-id prefix (`sm-`, `wx-`,
  `tr-`, `lw-`, `wl-`, `cow-`, `atv-`, `trk-`, `r-`, `an-`, `tg-`). An id with no known prefix
  is "kind unknown" (default interval, Devices view). The convention is recorded in the contract
  (FR-037). It stays within the v0.1 device_id pattern, so v0.1 messages are unchanged. A `kind`
  field sent by the node MAY replace it later through a separate contract change.
- **FR-014**: Low-battery alerts (feature 002) MUST apply to every device kind that reports a
  battery, with the existing thresholds and hysteresis.
- **FR-015**: The AN-link-down alert MUST fire once when an AN reports its LTE link down for longer
  than a delay (placeholder 10 min, the AN's failover delay) and clear when the link is back.
- **FR-016**: Crop and animal alerts (irrigation needed: soil moisture below a threshold for a
  duration; possible fever: body temperature above a threshold for a duration) MUST be one
  notification per episode, with operator-adjustable thresholds and durations.
- **FR-017**: Node alert messages (US6) MUST become HA alert events with device, code, message,
  value and node time, appear in the Devices view's alert log, and be sent as notifications.
  Unknown codes MUST be kept as "generic".
- **FR-018**: All alerts MUST reuse the existing notification and alert-event mechanism of feature
  002 (`docs/alert-policy.md`), so they appear in the same logbook and can be routed the same way.
  Every alert MUST be sent to the notify group `notify.solaris_operators`, never to a single
  phone; which phones are in the group is a deployment setting, not an automation edit. Every alert
  MUST also create a persistent notification (as in feature 002), so it is not lost when no phone
  is configured. Each notification text MUST be bilingual: Hebrew first, then English, with values
  (device id, numbers, units) written once; push and persistent notification use the same text.

**Registration and device structure**

- **FR-019**: New devices and their readings MUST be registered by the existing HA package
  (`ha/packages/solaris.yaml`). No second discovery service or script.
- **FR-020**: Each reading MUST be registered with its unit, kind of measurement and a staleness
  window per FR-011; diagnostics (battery, signal, last report) MUST be marked as diagnostics.
- **FR-021**: When a message identifies the AN that carried it (FR-035), the device MUST be shown
  under that AN in HA's device structure, following the latest AN.
- **FR-022**: Devices with a position MUST appear on the maps; fixed devices at their reported
  position, mobile devices with a trail of the last 24 h. History graphs (readings and
  KPIs) MUST show the last 7 days; HA MUST keep at least that much history (older data lives in the
  data service, feature 003).
- **FR-023**: Reserved signal fields already in contract v0.1 (`rssi`, `snr`, `fw_ver`) MUST be shown
  as diagnostics when present.

**Settings**

- **FR-024**: Every threshold, duration and report interval that HA uses in this feature MUST be an
  operator-adjustable setting with a placeholder default, seeded once like the feature 002 settings,
  and MUST take effect without a restart. The data service's KPI period, KPI window and store &
  forward threshold are deployment configuration: changed in the environment, applied by restarting
  the KPI publisher.
- **FR-025**: Both roles MUST use the same dashboard (each in their chosen language, FR-026); there
  is no separate farm or network dashboard. A non-admin user (farm operator) MUST see
  all four views and receive the notifications, but MUST NOT be able to change settings (FR-024) or
  remove devices; both are for admins (network operator) only.
- **FR-026**: One source dashboard definition in `ha/` MUST generate two dashboards, **Hebrew** and
  **English**, with the same views, cards and entities; each user sets one as their default. Only
  titles, headings and markdown text are translated; entity ids, units and configuration keys stay
  English. The Hebrew dashboard MUST read correctly right-to-left. Notification texts (FR-018)
  come from the same translation table. A change to the source MUST
  reach both dashboards by regenerating them, never by editing one by hand.

**Contract work this feature depends on** (jointly owned `contracts/`; each needs the contract
reviewers' agreement, constitution I; who exactly is settled in task T067 of feature 003)

- **FR-030**: A **field-reading** message type on `solaris/nodes/<device_id>/sensor_data` (contract
  §5.1 already plans `sensor_data`): a set of named readings with units, for soil, weather, trap,
  leaf wetness, water level, collar (body temperature, activity) and speed.
- **FR-031**: A **node alert** message type on `solaris/nodes/<device_id>/error` (planned type
  `error`), covering both ERROR and ALERT: code, message, value, severity.
- **FR-032**: An **infrastructure health** message type for ANs and relays on
  `solaris/nodes/<device_id>/device_status` (planned type `device_status`): online, LTE link (AN),
  LTE down since, queue length, duty cycle 915 MHz and 433 MHz, state (ok, buffering, duty,
  isolated, warn, down), battery.
- **FR-033**: The publisher rules for FR-032: who sends it (the AN or relay itself, through the
  Gateway) and how often (placeholder: every 5 min).
- **FR-034**: *Superseded by FR-040* (2026-11-24): tag sightings use `solaris/tags/<tag_id>/location`.
  No `tag_seen` type is proposed.
- **FR-035**: A reserved optional field naming the **receiving AN** of a frame (set by the receiving
  device, like `gw_received_at`), used for FR-021.
- **FR-036**: The **network KPI topic** for FR-005 (a topic outside `solaris/nodes/`, e.g.
  `solaris/data/network/stats`), its fields and its publisher.
- **FR-037**: The **device-id kind prefix convention** of FR-013, recorded in the contract as a
  naming rule for firmware and provisioning (a SHOULD within the existing pattern, not a new
  validation rule). Until it is agreed, HA applies it on its side, and ids without a prefix fall
  back to "kind unknown".

**Field Console (US9)**

- **FR-050**: The repository MUST serve the folder `ha/www/solaris/` at `/local/solaris/` (read-only
  mount, no copy) and register, in the HA package, a custom panel: name `solaris-field-console`,
  sidebar title "Field Console", icon `mdi:access-point-network`, URL path `field-console`, module
  `/local/solaris/field-console.js`, visible to non-admin users. The module URL carries a version
  query (`?v=N`, raised on every change), because HA serves `/local/` with a 31-day browser cache.
- **FR-051**: The design simulator `docs/design/mesh-field-console.html` MUST be kept byte-for-byte
  unchanged and served from that one copy as a second sidebar page "Network design (simulated)",
  shown in a frame and labelled as simulated example data.
- **FR-052**: The console MUST be one web component (the view) plus its data-source modules, plain
  ES modules with no build step, no npm and no HACS. The view reuses the simulator's colour
  variables, light/dark palettes (following HA's dark mode, else the browser's), layout and markup:
  KPI strip, Leaflet map with the "Fields" base, device detail, ingest log, device table, legend;
  the simulator's speed, coverage, fault and walkthrough controls appear only when the data source
  provides them (FR-061).
- **FR-053**: With `source: ha`, the console MUST read only the `hass` object HA gives every panel
  (states, entity and device registries, and its websocket connection). Nodes are found by their
  `solaris_<device_id>` device and tags by their `solaris_tag:<tag_id>` device, with no per-node or
  per-tag configuration (constitution VII); a new node or tag appears within 1 minute without
  reloading.
- **FR-054**: Tags MUST be drawn as circles of radius `gps_accuracy` at their position, with
  `heard_by`, `rssi`, time and path in the detail panel, and a route line `tag › node › Gateway ›
  HQ` built from the tag's path for the selected tag (a node's route ends `node › Gateway › HQ`).
- **FR-055**: The KPI strip MUST show the data service's KPI entities (delivery %, latency p50 and
  p95, store & forward; `data-model.md §6`) and "nodes reporting" with FR-008's rule (registry
  records not offline / known; the stale count is shown beside it); missing KPI entities show "–"
  and the reason, never a made-up number.
- **FR-056**: The ingest log MUST subscribe to HA's `state_changed` events through the panel's
  connection, keep only Solaris node and tag entities, show newest first and keep at most 80 rows.
- **FR-057**: Each node MUST show a status ring: **offline** when the node registry marks it
  offline (the offline alert's rule, FR-012), else **stale** when HA received nothing from it for
  more than 2.5 × its kind's interval, else **ok**; colours as in the simulator.
- **FR-058**: The console MUST work offline: Leaflet 1.9.4 (BSD-2-Clause) and the IBM Plex fonts
  (OFL-1.1) are vendored with exact versions, checksums and licences under `ha/www/solaris/vendor/`,
  and nothing is loaded from a CDN or Google Fonts at run time. The base map is the "Fields" vector
  layer from an area file in `ha/www/solaris/areas/` (FR-067), generated before the test for the
  test site with `simulator/tools/fetch_area.py`; online tiles are optional layers that fall back
  to Fields (FR-075): Map = OpenStreetMap's standard tiles, or Esri World Street Map when OSM
  refuses; Satellite = Esri World Imagery (never CARTO, which needs an API key since 2026); every
  tile request sends the page origin as Referer (`strict-origin-when-cross-origin`) and every layer
  carries its attribution; a layer that refuses or answers with a placeholder for every tile is
  replaced or hidden after one check; after 4 errors with no tile the console shows Fields and a
  short note, never error tiles.
- **FR-059**: Labels MUST come from the shared translation table (FR-026, keys `console.*`) in
  English and Hebrew, picked from the user's HA language; the layout reads right-to-left in Hebrew
  and the map is never mirrored.
- **FR-060**: Legend and labels MUST follow the devices present: the field test shows 433 MHz node →
  Gateway and USB Gateway → HQ; relays, Advanced Nodes, 915 MHz hops and LTE are drawn and listed
  only when such devices exist.
- **FR-061**: The data source MUST be chosen by configuration (the panel's `config.source`: `ha` or
  `sim`; URL parameters on the standalone page) and both sources MUST give the view the same
  interface: devices, tags, KPIs, links, coverage, uplinks, ingest log, device detail, legend, the
  site map, the current time, and a stream of events (`data-model.md §11`). The `sim` source is the
  design simulator's engine (radio model, routing, store and forward, failover, walkthrough) moved
  out of the simulator page, with the same behaviour.
- **FR-062**: Nothing specific to a site or a demo MAY be written in the console's code: the site map
  (`area`), device kinds and capabilities, sensor definitions and units (catalog), report intervals
  (the package's DeviceKind table, FR-005, carried into the catalog by the generator), radio model,
  device placement, faults, roles and walkthrough texts (scenario files, English and Hebrew) are
  data. A check fails if a site, node or carrier name appears in the modules.
- **FR-063**: A standalone page MUST run the console without HA (default `source: sim`), served from
  the same folder, for demonstrations and tests; the simulator's area download (internet) is
  replaced by site files, which can also be cut offline out of a larger site file.
- **FR-064**: An operator's HA MUST show the Field Console as the default page and, in the sidebar,
  only Field Console, the Solaris dashboards, Map, Activity and Settings; HA's other panels are
  hidden, never deleted. HA keeps the sidebar per user, so it is set per user.
- **FR-065**: Test leftovers MUST be removable by one repeatable command that uses the supported
  path (clear the retained data topics, then `script.solaris_remove_node` / `solaris_remove_tag`):
  test nodes and tags, scratch dashboards and orphaned `solaris_*` registry entries; it runs as a
  dry run unless asked to apply, and never touches stored history.
- **FR-066**: The console map MUST be framed by the device positions, not by a site file: it fits
  all current node and tag positions with a margin (one device: centred at a fixed zoom), refits
  when a new device appears, stops refitting once the operator pans or zooms and fits again on a
  *Fit to devices* button. The centre is the median latitude and longitude of the positions; a
  position more than 20 km from the median is left out of the framing and named (note and browser
  log); positions without a fix (0,0) and stale ones (by report age) are left out too (stale ones
  are used only when nothing fresh exists) and stale positions are drawn faded. With no position the
  map centres on the Gateway if known, else on HA's home location. The dashed ring is the devices'
  extent plus a margin.
- **FR-067**: Site maps MUST be area files (`ha/www/solaris/areas/<name>.json`, listed in
  `areas/index.json`, `data-model.md §11`). The console loads the area file whose circle contains
  the devices' centre (the smallest if several) and opens on Fields; with none, the first online
  layer whose check passes (Map, then Satellite), else a plain background; only layers whose check
  failed are hidden. With no device yet the map shows HA's home location (or the Gateway) at about
  zoom 13 with a short "no devices yet" hint. Profiles (`console/profiles/`): `dev` (default)
  allows that online fallback, `field-test` never requests a tile (online layers hidden); HA picks the profile from
  `SOLARIS_CONSOLE_PROFILE`. The Gateway position of an area file is used only when that area is
  the one shown.
- **FR-068**: `simulator/tools/fetch_area.py` MUST make an area file from either a centre and radius
  or the current `solaris_` device-tracker positions in HA (`--from-ha`, token in
  `docker/.ha-token`), with the same OpenStreetMap queries and simplification as the design
  simulator, and update the index. It is run for the test site before going to the field.
- **FR-069**: The simulation MUST be generated around a chosen centre (configuration `center`:
  `gateway`, `home` or `lat,lon`; default the Gateway, else the centre, of the index's default
  area) using the area file containing that centre (none: the fixed layout runs on a plain
  background), not one fixed site.

- **FR-070**: A `seq_num` gap MUST NOT be reported as a lost or missing message anywhere (contract
  v0.1 §5.5 and Q2 after #29). The data service records it as an INFO `seq_gap` audit with the
  previous and received `seq_num` and the number skipped, and keeps it (table
  `missing_data_events`, documented as "seq gaps") for analysis. Wherever this spec says "delivery
  ratio" for the live KPIs (US1, FR-005, FR-036, FR-055), it means the reporting rate of FR-071.
- **FR-071**: `python -m ingestor.report delivery` MUST show, per node and window, LOCATION report
  cycles received ÷ expected at the report interval (`--interval-s`, default 30 s, the field-test
  interval): cycles are interval slots counted by the node's `timestamp` from the node's first
  LOCATION in the window, each slot with at least one LOCATION counts once (late or burst frames
  land in their own slot; repeats count once). The output names it "reporting rate at HQ" and
  points to `tools/kpi/link_report.py` (Gateway USB log) as the official field-test PDR. It also
  shows messages received, `seq_gap` totals (skipped, not lost) and uncountable messages.
- **FR-072**: Sensor keys MUST follow the binary protocol's list (`temperature`, `humidity`,
  `pressure`, `illuminance`, `soil_moisture`, `voltage`; spec 001 `binary-protocol.md`); a failed
  reading (`INT32_MIN`) is null and never shown as a number. Keys outside the list (soil
  temperature, leaf wetness, water level, collar and trap values) stay proposals for contract v0.2.
- **FR-073**: The field-test profile MUST use the field test's report interval (30 s, `edge_demo`;
  60 s is the documented alternative with 4 nodes): a node or tag is stale after 2.5 intervals
  (75 s) in the Field Console. The data service's `LOCATION_INTERVAL_S` holds the same value; the
  expected cycles of the reporting rate come from it.
- **FR-074**: Late frames (held by the Gateway until its clock is synced) and bursts (after a broker
  outage) MUST be stored in arrival order without false alarms: no `seq_gap` for in-order frames,
  latency from `gw_received_at` (FR-006), report cycles by the node's `timestamp` (FR-071), and the
  console's log, KPIs and packet animation stay bounded (80 log rows, capped animations).
- **FR-075**: The Map layer MUST be OpenStreetMap's standard tiles (`tile.openstreetmap.org`, max
  zoom 19, "© OpenStreetMap contributors"), loaded only for the current view (no prefetch, no bulk
  download); if a two-tile check fails (refused or placeholder), the console uses Esri World Street
  Map instead and says which one is active (attribution and the Map button's tooltip). Default
  base: Fields when an area matches the devices; otherwise Map, then Satellite, then a plain
  background.
- **FR-076**: When online, no area file matches the devices' centre and the profile allows it, the
  console MUST fetch the area live from Overpass (the same queries, classes and simplification as
  `fetch_area.py`), draw it, keep it in the browser (IndexedDB) for later offline use, and offer
  "Save area for offline" (an area file to add to `ha/www/solaris/areas/` with
  `fetch_area.py --reindex`). The field-test profile never fetches.

- **FR-082** (US11): The data service MUST store every reading of a `sensors` message (contract
  §3.6) as one row (node, `timestamp`, `received_at`, `gw_received_at`, `seq_num`, `sensor_id`,
  `name`, `unit`, value or null), in the same transaction as the message's record; the message's
  `seq_num` feeds the node's sequence like any node message; exact re-deliveries are skipped.
- **FR-083** (US11): `python -m ingestor.report sensors` MUST export readings for a window (filters:
  node, `--latest` = newest per node and `sensor_id`), as table or CSV.
- **FR-084** (US11): HA MUST register, on first sight and without per-type code, one sensor entity
  per (node, `name`, `sensor_id`) reading the node's `sensors` topic: `unique_id`
  `solaris_<id>_<name>_<sensor_id>`, device class and unit from one mapping of known names
  (temperature, humidity, pressure, voltage, illuminance, distance for altitude), otherwise the
  message's unit and no class; diagnostic category for chip voltages and temperatures (one list of
  `sensor_id`s); `expire_after` as the node's other sensors; `null` → unknown; an absent reading
  keeps its last value. The registry remembers registered readings, and the remove script clears
  their configs.
- **FR-085** (US11): The Field Console MUST show a node's non-diagnostic readings in its device
  panel as sensor tiles with unit and a sparkline of the recent history (HA's history for the
  hours before the page opened, then live values).
- **FR-086** (US11): The simulator MUST be able to publish `sensors` messages with the `edge_demo`
  readings (names, units, ids of `edge/docs/field-demo.md`, including a failed read), so the chain
  is tested without boards.
- **FR-087** (US11): Until the contract change is merged, its `publisher` line is in
  `acl.proposed` only and the data-service tests for `sensors` skip when the shared validator does
  not know the type; after the merge the line moves to `acl` (like T073).
- **FR-077** (US10, contract v0.2): The dashboard MUST show every measurement group of US10 that a
  device sends (GPS details, BME280, PMU, radio stats, device status, errors, IMU/compass) with
  unit and history, keys following the binary list (FR-072) and new codes agreed in v0.2; radio and
  status values as diagnostics; unknown keys as generic sensors.
- **FR-078** (US10, contract v0.2): Every message MUST carry its transport (Q10-3); the data
  service stores it, the console shows it, and the reporting rate and latency are reported per
  transport and in total.
- **FR-079** (US10, contract v0.2): The same frame arriving over two transports MUST be stored once
  (duplicate rule per Q10-3) and counted once.
- **FR-080** (US10, contract v0.2): Over satellite only the agreed subset (Q10-2: location and tags
  at least) MUST be expected; the dashboard MUST NOT flag the other groups as missing for a device
  that is on satellite only.
- **FR-081** (US10): No v0.2 topic or field MAY be used, mocked as final or required before the
  reviewers agree the contract change (constitution I); until then US10 is specification only.

### Key Entities

- **Device kind**: soil station, weather station, insect trap, leaf wetness, water level, livestock
  collar, field ATV, tractor repeater, relay, Advanced Node, tag. Each has a report interval and a
  set of expected readings, and decides the view a device appears in.
- **Reading**: one named measurement of a device (e.g. soil moisture, body temperature) with a unit,
  the node's timestamp and a staleness window.
- **Network KPI snapshot**: delivery ratio, latency p50/p95, store & forward count, window, time.
  Published by the data service. "Nodes reporting / known" is computed in HA (FR-008).
- **Infrastructure status**: per AN or relay: online, LTE link, queue, duty cycles, state.
- **Alert event**: device, code, message, value, time, severity; from HA's own checks (feature 002
  and this feature) or from a node (US6).
- **Tag sighting** (US0): one tag message: tag id, the node that heard it (`heard_by`), when,
  position and accuracy, BLE signal, path, hops, the frame's `seq_num`, and the receiving time.
  Stored as one row each; HA keeps only the newest per tag (one tracker).
- **Setting**: an operator-adjustable threshold, duration or interval with a placeholder default.
- **Sensor reading** (US11): one measurement of one sensor (or axis) of a node at one time:
  `sensor_id` (node-local), registry `name` and `unit`, scaled value or null (failed read).
- **Transport** (US10, v0.2): the link a message came over (`lora`, `cellular`, `satellite`; Q10-3).
- **Telemetry group** (US10, v0.2): a set of measurements sent together at its own rate (GPS
  details, BME280, PMU, radio, status, IMU/compass; Q10-1).
- **Area file** (US9, formerly "site file"): one site's map data (fields, roads, water, place names
  from OpenStreetMap, its centre and radius) and optionally the Gateway/HQ position, generated
  before the test and served with the console; an index lists every area file with its circle.
- **Console catalog** (US9): per device kind its capabilities (map shape, mobile, infrastructure,
  role node/relay/mule/sink, uplink LTE/USB, failover, sensors) and per sensor its unit, decimals,
  frame size and simulation model; report intervals come from the DeviceKind table.
- **Scenario** (US9, simulation): radio model, how devices are placed (generated from the site's
  fields, or a fixed layout relative to the Gateway), tags, faults, walkthrough roles and steps.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An operator can tell whether the network is healthy within 10 seconds of opening the
  dashboard (one indicator plus four KPI values on the first screen).
- **SC-002**: The KPI values on the dashboard are never older than 2 minutes while the data service
  runs, and match the data service's own delivery and latency reports for the same window exactly.
- **SC-003**: A silent device shows as unavailable and raises its offline alert within 1 minute after
  the missed-reports setting (default 3) × its kind's report interval, for every kind; and never
  earlier.
- **SC-004**: A newly registered device appears in its view within 1 minute of its first message,
  with no manual dashboard change.
- **SC-005**: Each alert (offline, low battery, AN link down, irrigation, fever, node alert) is
  delivered exactly once per episode within 1 minute of its condition being met.
- **SC-006**: In a run where some messages arrive up to 10 minutes late through store & forward, no
  device is flagged offline because of the delay, and the store & forward count equals the number of
  late messages.
- **SC-007**: The dashboard works on a fresh install with no add-on cards installed.
- **SC-008**: Logged in as a non-admin user, an operator sees all four views, and every attempt to
  change a setting or remove a device is refused.
- **SC-009**: The Hebrew and English dashboards have the same views, cards and entities; every
  title, heading and markdown text is translated in the Hebrew one and reads right-to-left; a user
  whose default is the Hebrew dashboard sees it on opening HA. Every alert text contains both its
  Hebrew and English versions, none missing.
- **SC-010** (US0): With 3 simulated nodes and 50 simulated tags, every tag appears on HA's Map as
  its own circle within 1 minute of its first message, at the position and with the `heard_by` of
  its newest message; no node pin is replaced by a tag.
- **SC-011** (US0): For a simulated run, the ingestor stores exactly as many tag sightings as valid
  tag messages were published (exact re-deliveries excepted), and each node counts each tag frame
  once (frame repeats, no `seq_gap`).
- **SC-012** (US0): The bench test of spec 004 (Fri 2026-11-27) is recorded in `docs/validation/`
  with setup, raw outputs and the tag detection and placement numbers from `report tags`
  (constitution VIII).
- **SC-013** (US9): With the simulator publishing 3 nodes, 20 tags and one walking tag, the Field
  Console shows every node and tag within 1 minute of its first message, the walking tag's position
  and route line follow each new message, and the run is recorded in `docs/validation/` with
  screenshots (constitution VIII).
- **SC-014** (US9): With no internet connection, the Field Console loads completely and makes no
  request outside the HA host (checked in the browser's network log).
- **SC-015** (US9): A non-admin user opens both pages; a Hebrew-language user sees Hebrew labels
  and a right-to-left layout, an English one English labels.
- **SC-016** (US9): With `source: sim`, the full-design scenario on the default site and the 3-node
  field-test scenario on a second site both load offline (no request outside the serving host), and
  every walkthrough step of each reaches "seen"; switching scenario or site changes only
  configuration.
- **SC-017**: After the tidy-up command on a used stack, HA has no test node, tag, retained test
  message or scratch dashboard, also after a restart; the default page is the Field Console and the
  sidebar shows only the operator set (FR-064).
- **SC-019** (#29): A run with skipped `seq_num` values shows no "missing" or "lost" wording in any
  report or audit; `report delivery` gives LOCATION cycles received ÷ expected per node that match a
  hand count, and a burst of held frames with old timestamps counts in their own cycles.
- **SC-020** (US9): In HA (light and dark), the Map layer shows OpenStreetMap tiles, or Esri World
  Street Map when OSM refuses them, with the active provider named; with no area file and internet
  the area is fetched live and survives a reload offline; the field-test profile makes no request
  outside the HA host.
- **SC-022** (US11): With the simulator sending the 20 `edge_demo` readings for 3 nodes every 30 s,
  each node shows 20 entities within 1 minute (units and classes as FR-084, 5 diagnostic), the
  failed reading is unknown, the Field Console shows tiles with sparklines, and `report sensors
  --latest` returns 60 rows; recorded in `docs/validation/` before Sunday's demo.
- **SC-021** (US10, after contract v0.2): with a simulated device sending every group and switching
  to a second transport, 100 % of values appear with unit and transport within 1 minute, a frame
  sent over two links is stored once, and the per-transport reporting rate matches a hand count.
- **SC-018** (US9): Fake nodes and tags around a location with no area file (Ariel) are all framed
  on opening; after `fetch_area.py --from-ha` the same console shows that site's fields under them;
  the framing rules (empty, one device, outlier, stale) and the area choice pass their unit tests.

## Open questions

### Answered

| Question | Answer | Who | When |
|---|---|---|---|
| `SENSOR_DATA` format, sensor names and failed reads | Generic topic `solaris/nodes/<device_id>/sensors` (§3.6), `readings[{sensor_id, name, unit, value}]`; names and units from the binary sensor type registry (`temperature`, `humidity`, `pressure`, `illuminance`, `soil_moisture`, `voltage`, plus `0x80`–`0x85`: `altitude`, `acceleration`, `angular_rate`, `magnetic_field`, `heading`, `tilt`), never `air_temp`/`rh`; `INT32_MIN` → `value: null` (unknown in HA, never 0). | Weaam (SCRUM-19), Oshri (PR #36), Ron (§3.6) | 2026-11-25 |
| Is a `seq_num` gap a lost message? | **No.** `seq` advances on every radio transmission (retries, ACKs, frames without an MQTT topic). Gaps are logged as INFO `seq_gap`, never reported as missing or lost. | Weaam (PR #29) | 2026-11-25 |
| Official delivery KPI for the field test | `tools/kpi/link_report.py` on the Gateway USB log (`gateway/publish.py --log`). `ingestor.report delivery` and `data-kpi` report LOCATION cycles received ÷ expected ("reporting rate at HQ"). | Ron / team (SCRUM-33) | 2026-11-25 |
| How is `tag_id` derived from BLE beacons? | 32-bit id (8 lowercase hex digits): iBeacon `major << 16 \| minor`; Eddystone-UID = last 4 bytes of the 6-byte instance id. | Oshri (SCRUM-21) | 2026-11-25 |
| Receiving-device clock sync and frame hold | Synced from GPS (T-Beam L76K) and NTP over cellular; while unsynced, no time is sent to nodes and frames are held with monotonic `rx_millis`, published with computed `gw_received_at` once synced. | Yair (PR #21) | 2026-11-23 / 2026-11-24 |
| Tag sightings topic and ordering | `solaris/tags/<tag_id>/location` (§3.5), incl. optional `timestamp_source`; retained message = newest sighting; older sightings arriving live (`retain=false`) are stored by the ingestor and ignored by HA's tracker template. | Ron, Yair, Weaam (PR #24) | 2026-11-25 |
| Demo and field-test report interval | **30 s** (`edge_demo`, `EDGE_INTERVAL_S=30`, `LOCATION_INTERVAL_S=30`, `field-test.json` `report_interval_s: 30`, stale = 2.5 intervals = 75 s; 60 s alternative with 4 nodes). | Oshri (PR #36), Ron | 2026-11-25 |

### Still open (US10, contract v0.2 — after the demo and field test)

See User Story 10 (`Q10-1` rates and energy, `Q10-2` satellite subset, `Q10-3` transport field,
`Q10-4` board sensors). None blocks US0, US9 or US11.

## Assumptions

### Scope and dependencies

- **US0 first**: US0 (FR-040 to FR-047) is built and validated before any other story. Its
  contract change is its own PR (`contract/mqtt-v0.1-tags`), separate from PR #21 and from the
  FR-030 to FR-037 proposals. Tag position is "near the node that heard it" (spec 004 D7):
  `accuracy_m` is the publisher's BLE range estimate, not a measured error.

- **US9 after the bench test**: the Field Console (FR-050 to FR-063) uses no new topic or
  contract field; it reads what US0, US2 and (when merged) US1 already put into HA. It was planned
  after the spec 004 bench test and was built early on Ron's request (2026-11-24/25) without
  touching the US0 data path; it never blocks the field test.

- **Contract**: contract v0.1 stays the source of truth (topics `solaris/nodes/<device_id>/<type>`,
  lowercase device ids, tolerant reader). The proposal's topic layout, uppercase ids and payload
  shapes are **not** adopted; its useful ideas (views, unit mapping, staleness window, per-kind
  intervals, KPI sensors, automations) are. Everything needing new message types is FR-030 to
  FR-037 and is built only after the reviewers agree; until then the matching views stay empty.
- **Parts ready now**: US2, US8, positions in US4 and signal diagnostics (FR-023) use only contract
  v0.1 data. US1's data and reports already exist in the data service, but its KPI topic (FR-036)
  is a new topic and needs the reviewers' agreement like any other before HA subscribes to it.
- **Data service** (feature 003): it gains a publisher for KPIs only (FR-005, FR-009). Its read-only
  ingestion and its storage stay unchanged.
- **Out of scope**: the proposal's separate discovery script and bridged-broker setup; HQ/cloud
  deployment; per-device latency sensors (latency stays network-wide, from the data service);
  downlink commands (feature 003 note A1); data export; HACS add-on cards as requirements.

### Defaults (placeholders until the real hardware confirms them)

| Kind (proposed id prefix) | Report interval | Staleness window (default 3 missed reports) |
|---|---|---|
| Soil station (`sm-`), weather (`wx-`), insect trap (`tr-`), leaf wetness (`lw-`), water level (`wl-`) | 15 min | 45 min |
| Livestock collar (`cow-`) | 10 min | 30 min |
| Field ATV (`atv-`), tractor repeater (`trk-`) | 5 min | 15 min |
| Advanced Node (`an-`), relay (`r-`): health | 5 min | 15 min |
| Unknown kind | 15 min | 45 min |

- **Thresholds**: irrigation needed below **16 %** soil moisture for 10 min; possible fever above
  **39.5 °C** for 20 min; network healthy while the reporting rate ≥ **95 %** and p95 mesh latency
  ≤ **60 s**; AN link-down alert after **10 min**; map trails **24 h**; history graphs **7 days**.
- **Data-service configuration** (FR-024, changed by restarting the KPI publisher): store & forward
  threshold **90 s**; KPI period **60 s** (at most 60 s, data-model §6); KPI window **60 min**.
- **Battery** thresholds: unchanged from feature 002.
- **Phones**: push needs the HA Companion app on each operator's phone, signed in to the HA
  instance, and the phone added to `notify.solaris_operators`. Both are deployment steps,
  documented in this feature's quickstart, not built by the feature.

### Technology inputs (decided in `/speckit-plan`)

From the proposal and the request, for planning only: HA MQTT discovery (already used by feature
002), `expire_after` for staleness, `via_device` for the AN hierarchy, `device_tracker` for
positions, an MQTT `event` entity for node alerts, a `sections` dashboard with built-in cards
(tile, gauge, history-graph, statistics-graph, map, entity-filter, logbook), and the proposal's
reading-to-unit table as a starting point for FR-020.

Decided by Ron (2026-11-24), for the plan to implement:
- **Dashboard language (FR-026)**: one source definition in `ha/` plus a translation table
  generates two dashboards (Hebrew, English); each user sets theirs as default. Entity ids, units and
  YAML keys stay English; only titles, headings and markdown text are translated; the Hebrew one
  must read correctly RTL. The plan chooses the generator; it lives in `ha/` and its dependencies
  are exact-pinned (constitution V).
- **Notifications (FR-018)**: automations target the notify group `notify.solaris_operators`,
  never a single phone. Installing the HA Companion app and adding phones to the group is a
  deployment step documented in the quickstart. Every alert also creates a persistent notification.
