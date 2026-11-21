---

description: "Task list for 002 Phase A MVP – Basic MQTT Contract, Extensibility Rules, Team Docker Setup & Core Alerts"
---

# Tasks: Phase A MVP – Basic MQTT Contract, Extensibility Rules, Team Docker Setup & Core Alerts

**Input**: Design documents from `specs/002-phase-a-mqtt-mvp/`.

- [plan.md](plan.md), [spec.md](spec.md)
- [research.md](research.md), with decisions D1–D10
- [data-model.md](data-model.md)
- [contracts/mqtt-v0.1.md](contracts/mqtt-v0.1.md)
- [quickstart.md](quickstart.md), with checks Q1–Q11

**Tests**: The spec does not ask for test-first development, so there are no separate unit-test
tasks. Two things act as the tests:

- The contract validator (FR-011). It is a deliverable, not a test.
- The quickstart checks Q1–Q11. Each story phase ends with them.

**Organization**: Tasks are grouped by user story. All paths are relative to `project/`,
except `../docs/README.md`, which is the team README at the repository root.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel: different files, no dependency on unfinished tasks.
- **[Story]**: US1–US6 from spec.md.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Folder skeleton, ignore rules and dependency pins (constitution IV, V).

- [X] T001 Create the folder skeleton from plan.md "Source Code".
  - Folders:
    - `contracts/schemas/`
    - `contracts/examples/v0.1/valid/`
    - `contracts/examples/v0.1/invalid/`
    - `docker/mosquitto/config/`
    - `docker/mosquitto/data/`
    - `docker/homeassistant/config/`
    - `ha/packages/`
    - `simulator/`
    - `docs/`
  - Add an empty `docker/mosquitto/data/.gitkeep`.
- [X] T002 [P] Create `docker/.gitignore`. It ignores:
  - `.env`
  - `mosquitto/config/passwd`
  - `mosquitto/data/*`, except `.gitkeep`
  - `homeassistant/config/*`, except `configuration.yaml`

  Secrets and HA runtime state must never be committed (research D10, constitution V).
- [X] T003 [P] Create `contracts/requirements.txt` with exactly `jsonschema==4.25.1`
  (research D1).
- [X] T004 [P] Create `simulator/requirements.txt` with exactly `paho-mqtt==2.1.0`
  (research D1).
- [X] T005 [P] Add a root `.gitignore` entry for `.venv/` in `.gitignore`. The Python venv
  lives in `project/.venv` (quickstart).

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The single source of the contract: the document, the schema, the valid fixtures
and the validator. Every story either publishes these fixtures or checks against them
(constitution II, III).

**⚠️ CRITICAL**: No user story work can start until this phase is complete.

- [X] T006 Move the contract document. Steps:
  - Move `specs/002-phase-a-mqtt-mvp/contracts/mqtt-v0.1.md` to `contracts/mqtt-v0.1.md`.
    Move it, do not copy it.
  - Create `specs/002-phase-a-mqtt-mvp/contracts/README.md`. It contains one line that points
    to `../../../contracts/mqtt-v0.1.md`.
  - Update the contract links in `specs/002-phase-a-mqtt-mvp/quickstart.md` and
    `specs/002-phase-a-mqtt-mvp/plan.md` to the new path.
  - Remove the "moves to project/contracts" sentence from the status line of
    `contracts/mqtt-v0.1.md`.
- [X] T007 Create `contracts/schemas/mqtt-v0.1.schema.json` (JSON Schema Draft 2020-12).
  - **Structure**:
    - a `$defs/base` with the shared fields;
    - a `$defs` entry each for `battery`, `heartbeat` and `location`;
    - a top-level `oneOf` dispatched on `type` with `const`.
  - **Fields** (constraints defined in data-model.md):
    - `BaseMessage.device_id`, `BaseMessage.type`, `BaseMessage.timestamp`;
    - the optional `BaseMessage.contract_version`;
    - the reserved optional `BaseMessage.seq_num`, `BaseMessage.rssi`, `BaseMessage.snr`,
      `BaseMessage.fw_ver`;
    - `BatteryMessage.voltage`, `BatteryMessage.percentage`;
    - `HeartbeatMessage.uptime_sec`;
    - `LocationMessage.lat`, `LocationMessage.lon`.
  - **Formats**: use `pattern` for the id and timestamp formats, not `format` (research D2).
  - **Tolerant reader**: `additionalProperties: true` everywhere (research D3, FR-016).
- [X] T008 [P] Create the 8 valid fixtures in `contracts/examples/v0.1/valid/`.
  - **Files**, as listed in data-model.md "Fixture" minimum set: `battery__nominal.json`,
    `battery__warning.json`, `battery__critical.json`, `battery__recovered.json`,
    `battery__extra_fields.json`, `heartbeat__with_uptime.json`, `heartbeat__minimal.json`,
    `location__nominal.json`.
  - **Fields**: `Fixture.topic`, `Fixture.retain` and `Fixture.payload` are required, and
    `Fixture.description` is optional (data-model.md).
  - **Device**: all use `device_id` `node-01`.
  - **Battery values**:
    - nominal: 64 %, 3.71 V
    - warning: 15 %, 3.60 V
    - critical: 8 %, 3.60 V
    - recovered: 23 %, 3.80 V
    - extra_fields: adds `rssi: -97`, `seq_num: 42`, `x_future: "ignored"`

    These values exercise each `AlertSettings` default in data-model.md.
  - **Payloads**: the `__nominal` payloads MUST equal the examples in §3 of
    `contracts/mqtt-v0.1.md`.
- [X] T009 Implement `contracts/validate_examples.py` (Python 3.12, `jsonschema` only).
  - **Constants block**: one module-level block that is importable without side effects.
    It defines:
    - `TOPIC_RE` = `^solaris/nodes/(?P<device_id>[^/]+)/(?P<type>[^/]+)$`;
    - `V01_TYPES` = (`battery`, `heartbeat`, `location`);
    - `RESERVED_TOPIC_RES`, from data-model.md "Reserved topics".
  - **Checks for every fixture**:
    - schema validation;
    - the topic matches `TOPIC_RE` and is not reserved;
    - `BaseMessage.device_id` equals the topic's device_id;
    - `BaseMessage.type` equals the topic's type;
    - `Fixture.retain` is true.
  - **Pass/fail rules**:
    - Every file in `valid/` MUST pass.
    - Every file in `invalid/` MUST fail, and the error MUST name its `Fixture.expect_error`
      path.
  - **Output**: one line per file (`PASS`/`FAIL`/`UNEXPECTED`). Exit 0 only if every file
    behaved as expected (FR-011, SC-003).
  - **Depends on**: T007, T008.

**Checkpoint**: `python contracts/validate_examples.py` passes on the valid set.

---

## Phase 3: User Story 1 – Start the shared dev stack with one command (Priority: P1) 🎯 MVP

**Goal**: Any team member starts Mosquitto and Home Assistant with one documented command,
and the state persists across restarts (FR-001..FR-004).

**Independent Test**: quickstart Q2, plus the stack part of Q10. From a fresh clone, follow
`docker/README.md`. Both services are healthy, and a restart keeps the HA configuration and
retained messages.

### Implementation for User Story 1

- [X] T010 [P] [US1] Create `docker/mosquitto/config/mosquitto.conf` (research D1, D10):
  - `listener 1883`
  - `persistence true`
  - `persistence_location /mosquitto/data/`
  - `log_dest stdout`
  - `allow_anonymous false`
  - `password_file /mosquitto/config/passwd`
  - `acl_file /mosquitto/config/acl`
- [X] T011 [P] [US1] Create `docker/mosquitto/config/acl` with users `homeassistant` and
  `publisher`, exactly as in the user table in §6 of `contracts/mqtt-v0.1.md` (research
  D10). `publisher` gets no write access to any topic in data-model.md "Reserved topics" or
  "HA-owned topic".
- [X] T012 [P] [US1] Create `docker/.env.example` with `TZ=UTC`, `MQTT_PORT=1883` and
  `HA_PORT=8123`. It holds no passwords.
- [X] T013 [P] [US1] Create `docker/homeassistant/config/configuration.yaml` with
  `default_config:` and
  `homeassistant: { packages: !include_dir_named packages }`.
- [X] T014 [US1] Create `docker/docker-compose.yml` (research D1).
  - **Images**:
    - service `mosquitto`:
      `eclipse-mosquitto:2@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4`
    - service `homeassistant`: `ghcr.io/home-assistant/home-assistant:2026.11.2`
  - **Network**: bridge network `solaris-net`.
  - **Ports**: `${MQTT_PORT:-1883}:1883` and `${HA_PORT:-8123}:8123`.
  - **Volumes**:
    - `./mosquitto/config:/mosquitto/config`
    - `./mosquitto/data:/mosquitto/data`
    - `./homeassistant/config:/config`
    - `../ha/packages:/config/packages:ro`
  - **Other settings**:
    - `env_file: .env`
    - `restart: unless-stopped`
    - healthchecks per D1
    - HA `depends_on` mosquitto, condition healthy
  - **Depends on**: T010–T013.
- [X] T015 [US1] Verify both pins and the Windows permission risk.
  - **Pins**: check that the HA tag and the Mosquitto digest still resolve, using
    `docker buildx imagetools inspect`.
  - **Permission risk** (research D10):
    1. Create the `homeassistant` and `publisher` users with `mosquitto_passwd` as in the
       quickstart "Setup".
    2. Run `docker compose -f docker/docker-compose.yml up -d`.
    3. If Mosquitto refuses `passwd`/`acl` permissions, apply the named-volume fallback from
       D10 in `docker/docker-compose.yml`.
  - **Depends on**: T014.
- [X] T016 [US1] Write `docker/README.md`. It covers:
  - prerequisites;
  - start, stop and reset (wipe `mosquitto/data` and the HA config except
    `configuration.yaml`);
  - changing ports through `.env`;
  - creating MQTT users (commands from the quickstart);
  - adding the HA MQTT integration in the UI (broker `mosquitto`, port 1883, user
    `homeassistant`);
  - the Windows permission note and fallback;
  - a "Pinned versions" section with the image references and the date verified in T015.
- [X] T017 [US1] Run quickstart Q2, then `docker compose restart`. Confirm that the HA
  onboarding user and the MQTT integration survive, and that the retained message from
  `mosquitto_pub -r` is still delivered. Record the results in
  `docs/validation/2026-11-21-phase-a-mvp.md`, section US1.

**Checkpoint**: The stack runs and persists. The team can now use the broker.

---

## Phase 4: User Story 2 – Agree on and validate the v0.1 message contract (Priority: P1)

**Goal**: A readable, machine-checked contract that is ready for sign-off by Yair, Oshri and
Weaam (FR-005..FR-011, FR-014).

**Independent Test**: quickstart Q1. The validator exits 0. Each invalid fixture fails and
names its field. A reviewer can write a correct message from `contracts/mqtt-v0.1.md` alone.

### Implementation for User Story 2

- [X] T018 [P] [US2] Create the 8 invalid fixtures in `contracts/examples/v0.1/invalid/`.
  - **Files**, as listed in data-model.md "Fixture" minimum set:
    - `battery__missing_percentage.json`: `expect_error` `percentage`
    - `battery__voltage_as_string.json`: `voltage`
    - `battery__percentage_over_100.json`: `percentage`
    - `heartbeat__epoch_timestamp.json`: `timestamp`
    - `location__lat_out_of_range.json`: `lat`
    - `location__device_id_mismatch.json`: `device_id`
    - `battery__type_mismatch.json`: `type`
    - `reserved__cmd_topic.json`: `topic`
  - **Fields**: each file sets `Fixture.expect_error` (data-model.md). Each one breaks
    exactly one rule.
- [X] T019 [US2] Extend `contracts/validate_examples.py` to also extract every ```` ```json ````
  block from §3 of `contracts/mqtt-v0.1.md` and validate it as a payload. This keeps the
  document's examples honest (constitution III).
- [X] T020 [P] [US2] Write `contracts/README.md`. It covers:
  - what each file is;
  - how to install (`pip install -r contracts/requirements.txt`) and run the validator;
  - how to add a fixture;
  - the change rule: a change to anything in `contracts/` needs approval from all
    reviewers listed in §8 of `contracts/mqtt-v0.1.md` (constitution I).
- [X] T021 [US2] Run quickstart Q1 and fix any mismatch between the schema, the fixtures and
  the document. Record the validator output in `docs/validation/2026-11-21-phase-a-mvp.md`,
  section US2. **Depends on**: T018, T019.
- [X] T022 [US2] Prepare sign-off: add a "Review checklist" under §8 of
  `contracts/mqtt-v0.1.md`, covering the topics, the 3 payloads, discovery, the extensibility
  rules and the ACL. Leave the approval rows for Yair, Oshri and Weaam to fill in through the
  PR (SC-008). This is a manual handoff; the reviewers do the approving.

**Checkpoint**: The contract is validated and ready for review. Gateway work can start against
the fixtures.

---

## Phase 5: User Story 3 – Nodes appear on the dashboard automatically (Priority: P1)

**Goal**: The first accepted message from a new `device_id` makes HA create one device with 5
entities, with no per-node configuration (FR-012, FR-013; research D4–D6).

**Independent Test**: quickstart Q4 and Q5. Publishing node-01 fixtures creates the device
within 10 s. Publishing as node-02 creates a second device and leaves node-01 unchanged.

### Implementation for User Story 3

- [X] T023 [P] [US3] Implement `simulator/publish_fixture.py` (paho-mqtt 2.1).
  - **Imports**: `TOPIC_RE` and `V01_TYPES` from `contracts/validate_examples.py`, so topic
    rules exist in one place.
  - **Connection**: `--host`, `--port`, `--user` and `--password` (default from the
    `SOLARIS_MQTT_*` env vars).
  - **Selecting fixtures**: positional fixture names, or `--all`. Fixtures load only from
    `contracts/examples/v0.1/valid/`.
  - **Rewrites**:
    - `--device-id X` rewrites the topic and `BaseMessage.device_id` together.
    - `--now` rewrites `BaseMessage.timestamp` to the current UTC time, in the data-model.md
      format.
  - **Publishing**: QoS 1, using each `Fixture.retain`. Validate before publishing.
- [X] T024 [P] [US3] Write `simulator/README.md`. State that Phase A contains only the
  fixture publisher, not the Phase B simulator, and give usage examples from quickstart Q4–Q7.
- [X] T025 [US3] Create the first part of `ha/packages/solaris.yaml`: the node registry
  (research D6).
  - Add trigger-based template sensor `sensor.solaris_node_registry`:
    - Its state is the node count. Its attribute `nodes` maps `NodeRecord.device_id` to
      `NodeRecord.first_seen`, `NodeRecord.last_rx`, `NodeRecord.battery_severity` and
      `NodeRecord.offline` (all in data-model.md).
    - It updates on the events `solaris_node_seen`, `solaris_alert_state` and
      `solaris_node_removed`.
    - It resets every `NodeRecord.last_rx` to now on `homeassistant` start.
  - Exclude the registry from the recorder in the same package.
- [X] T026 [US3] Add the ingest automation to `ha/packages/solaris.yaml`.
  - **Trigger**: MQTT on `solaris/nodes/+/battery`, `solaris/nodes/+/heartbeat` and
    `solaris/nodes/+/location`.
  - **Mode**: `queued`.
  - **Variables block**: one block that derives `device_id` and `type` from `trigger.topic`.
  - **Guard conditions**: the topic and payload must agree on `BaseMessage.device_id` and
    `BaseMessage.type`. The required fields for the type must be present and in range
    (data-model.md: `BatteryMessage.voltage`, `BatteryMessage.percentage`,
    `LocationMessage.lat`, `LocationMessage.lon`). Otherwise stop silently (spec Edge
    Cases).
  - **Action**: fire `solaris_node_seen` with the receive time.
  - **Depends on**: T025.
- [X] T027 [US3] Add HA-side discovery to the ingest automation in `ha/packages/solaris.yaml`
  (research D4).
  - **When**: the `device_id` is not yet in the registry `nodes`.
  - **Action**: publish the 5 retained configs for objects `battery_voltage`,
    `battery_percentage`, `last_seen`, `location` and `online`, exactly as in data-model.md
    "Discovery Entity".
  - **Same action**: publish `online` (retained) to `solaris/ha/nodes/<device_id>/online`
    (data-model.md "HA-owned topic").
  - **Rules**: build the config topics and `unique_id`s from the shared variables. Value
    templates read only named keys (FR-016).
  - **Depends on**: T026.
- [X] T028 [US3] Add `script.solaris_remove_node` (field `device_id`) to
  `ha/packages/solaris.yaml`. It:
  - publishes empty retained payloads to the 5 discovery config topics and to
    `solaris/ha/nodes/<device_id>/online`;
  - fires `solaris_node_removed` (FR-013).
- [X] T029 [P] [US3] Write `ha/README.md`. It covers:
  - how the package is mounted;
  - what it creates: the registry, the helpers, discovery, the alerts and the remove script;
  - how to remove a node;
  - that no per-node YAML is ever needed.
- [X] T030 [US3] Run quickstart Q3 (check_config), Q4 and Q5. Confirm that HA receives its own
  retained discovery publishes (research D4 risk). Record the time from publish to device
  visible for SC-004 in `docs/validation/2026-11-21-phase-a-mvp.md`, section US3.

**Checkpoint**: US1, US2 and US3 make up the MVP. Any conforming publisher shows up on the
dashboard.

---

## Phase 6: User Story 4 – Be alerted about low batteries and silent nodes (Priority: P2)

**Goal**: Low-battery warning/critical alerts with hysteresis, and offline alerts, with
thresholds the Operator can tune (FR-019..FR-025; research D7–D9).

**Independent Test**: quickstart Q6 and Q7, plus the alert part of Q10.

### Implementation for User Story 4

- [X] T031 [US4] Add the 8 alert-settings helpers to `ha/packages/solaris.yaml`.
  - **Helpers**: `input_number` entities for `AlertSettings.warn_pct`,
    `AlertSettings.crit_pct`, `AlertSettings.warn_v`, `AlertSettings.crit_v`,
    `AlertSettings.recovery_pct`, `AlertSettings.recovery_v`,
    `AlertSettings.missed_reports` and `AlertSettings.report_interval_min`. Use the entity
    ids, ranges, steps and units from data-model.md, **without `initial`** (research D9).
  - **Seeding**: add `input_boolean.solaris_defaults_seeded`. Add a start-up automation that
    sets the data-model.md defaults once, when the boolean is off, and then turns it on. The
    defaults live only in this automation's `variables`.
- [X] T032 [US4] Add the battery alert automation to `ha/packages/solaris.yaml` (research D7).
  - **Trigger and mode**: MQTT `solaris/nodes/+/battery`, `mode: queued`, with the same guard
    conditions as T026.
  - **Evaluation**: compute the new `NodeRecord.battery_severity` from
    `BatteryMessage.percentage`, `BatteryMessage.voltage`, the 8 helpers, and the previous
    severity from the registry. Use the D7 formula, including the step-down rule.
  - **When the severity changes**:
    - create or replace the notification `Alert.alert_id` = `solaris_low_battery_<device_id>`.
      The message carries `Alert.severity`, `Alert.value` and `Alert.raised_at`
      (data-model.md);
    - on `none`, dismiss it;
    - fire `solaris_alert_state` and `solaris_alert` with `Alert.type`, `Alert.state` and
      `Alert.cleared_at`.
  - **Misconfiguration**: if `crit_pct ≥ warn_pct` or `crit_v ≥ warn_v`, raise
    `solaris_settings_invalid` once and keep the last valid pair (data-model.md
    "AlertSettings" validation).
- [X] T033 [US4] Add the offline sweep automation to `ha/packages/solaris.yaml` (research D8).
  - **Trigger**: `time_pattern` every minute.
  - **Check**: for each registry entry whose
    `now − NodeRecord.last_rx > AlertSettings.missed_reports × AlertSettings.report_interval_min × 60 s`
    and that is not already `NodeRecord.offline`.
  - **Actions**:
    - create notification `solaris_offline_<device_id>`, with `Alert.value` = last-seen time;
    - publish retained `offline` to `solaris/ha/nodes/<device_id>/online`;
    - fire `solaris_alert_state` and `solaris_alert`.
- [X] T034 [US4] Extend the ingest automation in `ha/packages/solaris.yaml` to clear offline.
  When the registry shows `NodeRecord.offline` true, it dismisses `solaris_offline_<id>`,
  publishes retained `online`, and fires `solaris_alert_state` and `solaris_alert` with
  `Alert.state` = `cleared` (FR-022). **Depends on**: T033.
- [X] T035 [P] [US4] Write `docs/alert-policy.md` (FR-025). It covers:
  - both alert types and their severities;
  - the thresholds and defaults, cited from data-model.md "AlertSettings";
  - the hysteresis and step-down rule (D7);
  - the offline formula, the sweep interval, and why receive time is used (D8);
  - restart behaviour (D6);
  - the notification ids (`Alert.alert_id`);
  - the `solaris_alert` event fields (data-model.md "Alert");
  - how the Operator changes the settings;
  - one worked example per alert.
- [X] T036 [US4] Run quickstart Q6 and Q7, then Q10 (no burst of offline alerts after a
  restart, and helper edits kept). Record the raise and clear timings for SC-005 and SC-006 in
  `docs/validation/2026-11-21-phase-a-mvp.md`, section US4.

**Checkpoint**: Alerts work for any number of nodes with zero per-node configuration.

---

## Phase 7: User Story 5 – Know how to extend the contract later (Priority: P2)

**Goal**: The extensibility rules are documented and enforced, so v0.2 can be added without
breaking v0.1 (FR-015..FR-018; research D3).

**Independent Test**: quickstart Q8 and Q9. Unknown fields and sub-topics cause no errors or
value changes, and `publisher` cannot write to reserved topics.

### Implementation for User Story 5

- [X] T037 [US5] Add a `--strict` flag to `contracts/validate_examples.py`. It prints a
  `WARN` line for every payload field not defined in the schema, without failing. Producers
  can then lint while consumers stay tolerant. The optional and reserved fields
  `BaseMessage.contract_version`, `BaseMessage.seq_num`, `BaseMessage.rssi`,
  `BaseMessage.snr` and `BaseMessage.fw_ver` count as defined (data-model.md).
- [X] T038 [US5] Review §5 of `contracts/mqtt-v0.1.md` against research D3 and FR-015..FR-018,
  and fill any gap. It must cover:
  - future types as sub-topics;
  - the tolerant reader rule;
  - the minor-version rule with `BaseMessage.contract_version`;
  - the major-version rule with `solaris/v<MAJOR>/…`;
  - the reserved fields table;
  - the reserved topics table, matching data-model.md "Reserved topics".
- [X] T039 [US5] Run quickstart Q8 (with `battery__extra_fields` and a raw `sensor_data`
  publish) and Q9 (reserved topic denied by the ACL). Record the results in
  `docs/validation/2026-11-21-phase-a-mvp.md`, section US5.

**Checkpoint**: v0.2 can be specified without breaking anything.

---

## Phase 8: User Story 6 – README shows the current team (Priority: P3)

**Goal**: The team README lists exactly the 4 active members (FR-026).

**Independent Test**: quickstart Q11.

### Implementation for User Story 6

- [X] T040 [US6] Verify that the "Project Team" section of `../docs/README.md` lists exactly
  Oshri Zalman, Weaam Mishleb, Yair Cohen and Ron Perelman. Also confirm with a grep of
  `../docs/` that "Ariel Swissa" appears nowhere else.
- [X] T041 [US6] Stage the README move for the feature PR: `git add ../docs/README.md` and
  `git rm ../README.md`. Do not commit without the user's go-ahead. Note in the PR
  description that GitHub renders `docs/README.md` as the repository README (SC-009).

---

## Phase 9: Polish & Cross-Cutting Concerns

- [X] T042 [P] Write `docs/README.md` (project docs index). It links to `alert-policy.md` and
  `validation/` (constitution VII: README per top-level folder).
- [X] T043 [P] Check that every new top-level folder (`contracts/`, `docker/`, `ha/`,
  `simulator/`, `docs/`) has a README with what it is, how to run it and how to test it
  (constitution VII). Fix any gaps in the respective `README.md`.
- [ ] T044 Run the full quickstart Q1–Q11 from a fresh clone, timing setup for SC-001. Finalize
  `docs/validation/2026-11-21-phase-a-mvp.md` with every result, the timings and a device-page
  screenshot (constitution VIII).
- [ ] T045 Constitution follow-up. Once all reviewers have signed §8 of
  `contracts/mqtt-v0.1.md`, propose `/speckit-constitution` to update the "MQTT topics &
  payload" row of the contract table in `.specify/memory/constitution.md` to point at
  `contracts/mqtt-v0.1.md` (TODO(CONTRACT_FILES)). Do not edit the constitution in this
  feature.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (1)** → **Foundational (2)** → user stories.
- **US1 (stack)** needs Phase 1 only. It does not need the contract files.
- **US2 (contract)** needs Phase 2.
- **US3 (registration)** needs Phase 2 and US1. The publisher imports the validator (T009),
  and HA needs the running stack.
- **US4 (alerts)** needs US3. It extends the same `ha/packages/solaris.yaml` and the node
  registry.
- **US5 (extensibility)** needs US2 (validator, contract) and US1 (ACL). Its check Q8 also
  needs US3.
- **US6 (README)** is independent and can run any time.
- **Polish (9)** comes after all stories.

### Shared-file sequencing (no [P] between these)

- `ha/packages/solaris.yaml`: T025 → T026 → T027 → T028 → T031 → T032 → T033 → T034.
- `contracts/validate_examples.py`: T009 → T019 → T037.
- `contracts/mqtt-v0.1.md`: T006 → T022 → T038.

### Parallel Opportunities

- Phase 1: T002–T005 together.
- Phase 2: T008 alongside T007.
- US1: T010, T011, T012 and T013 together, then T014.
- US2 can run in parallel with US1, because they touch different folders. Inside US2, T018
  and T020 run together.
- US3: T023, T024 and T029 alongside the `solaris.yaml` chain.
- US4: T035 (the policy doc) alongside T031–T034.
- US6 can run at any point.

---

## Parallel Example: User Story 1

```text
Task: "T010 Create docker/mosquitto/config/mosquitto.conf"
Task: "T011 Create docker/mosquitto/config/acl"
Task: "T012 Create docker/.env.example"
Task: "T013 Create docker/homeassistant/config/configuration.yaml"
# then T014 docker-compose.yml, T015 verify, T016 README, T017 validate
```

## Parallel Example: User Story 3

```text
Task: "T023 simulator/publish_fixture.py"
Task: "T024 simulator/README.md"
Task: "T029 ha/README.md"
# meanwhile, sequentially: T025 → T026 → T027 → T028 in ha/packages/solaris.yaml
```

---

## Implementation Strategy

### MVP First (US1 + US2 + US3, all P1)

1. Phase 1 and Phase 2, which give the contract source of truth.
2. US1. **Stop and validate** with Q2. The team can now use the broker.
3. US2. **Stop and validate** with Q1, then send the contract for sign-off.
4. US3. **Stop and validate** with Q4/Q5. This is the end-to-end demo: publish → device on
   the dashboard.

### Incremental Delivery

5. US4 alerts (Q6, Q7, Q10).
6. US5 extensibility checks (Q8, Q9).
7. US6 README (Q11), then Polish and the full quickstart run.

### Team Strategy

Ron owns all files here (`docker/`, `ha/`, `simulator/`, `docs/`; constitution IV).
`contracts/` changes go through Yair, Oshri and Weaam's review (T022). Yair can start the
Gateway serializer against `contracts/examples/v0.1/valid/` as soon as Phase 2 is done.

---

## Notes

- Every data-model.md constrained field is cited in at least one task:
  - `BaseMessage.*`: T007, T009, T023, T026, T037
  - `BatteryMessage.*`, `HeartbeatMessage.uptime_sec` and `LocationMessage.*`: T007, T026,
    T032
  - `NodeRecord.*`: T025, T032–T034
  - `Alert.*`: T032–T035
  - `AlertSettings.*`: T031–T033, T035
  - `Fixture.*`: T008, T009, T018, T023
  - "Discovery Entity": T027
  - "Reserved topics" and "HA-owned topic": T009, T011, T027, T038
- Validation runs (T017, T021, T030, T036, T039, T044) need the user at the machine for HA
  onboarding, the MQTT integration and choosing passwords.
- Commit after each phase checkpoint, and only with the user's go-ahead.
