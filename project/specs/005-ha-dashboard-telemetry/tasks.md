---
description: "Task list for feature 005: Home Assistant dashboard and extended telemetry"
---

# Tasks: Home Assistant Dashboard and Extended Telemetry

**Input**: Design documents from `specs/005-ha-dashboard-telemetry/`.

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md) (R1–R16),
[data-model.md](data-model.md) (§10 for US0), [contracts/](contracts/README.md), [quickstart.md](quickstart.md)
(F1–F8 for US0, V1–V25; V21–V25 for US9).

**Tests**: included where the plan asks for them (research R14):
- pytest for the generator, the KPI publisher and `late_count`;
- for HA behaviour, quickstart scenarios plus a live demo script.

**Paths**: relative to `project/`. Field rules are cited as `data-model.md §N Entity.field` and are
not repeated here.

**Contract gate**: tasks marked **⛔ contract** use topics or fields from the drafts P1–P7
([contracts/contract-proposals.md](contracts/contract-proposals.md),
[contracts/kpi-topic.md](contracts/kpi-topic.md)).
- They may be coded and tested on a dev broker that uses `acl.proposed`.
- They MUST NOT be enabled on the default ACL or HA subscriptions until the contracts PR (T039) is
  merged (constitution I).

**Story order**: **US0 (field test, deadline Thu 2026-11-26) comes first** and depends on no other
phase. Then US2 and US8 (needed by every view), then US1, whose KPI topic needs the reviewers'
agreement.

**US0 contract gate**: the tags contract PR (T001–T006) must be merged by Wed 2026-11-25. Until then
the tag topic is used only on a dev broker with `acl.proposed` (T014).
The pull request with the ingestor, HA and simulator work (T007–T018) is opened only after the tags
contract PR is merged, so no merged code ever uses a topic the contract does not define
(constitution I). If the contract changes in review, T004's validator changes and the examples
drive the fixes, and the mocks (T016) change in the same PR as the code.

## Format: `[ID] [P?] [Story] Description`

---

## Phase 0: User Story 0 – Field test: nodes and tags on the map (P0, deadline Thu 2026-11-26) 🎯

**Goal**: spec 004 FR-008 (tags contract), FR-009 (HA map), FR-010 (ingestor) for the Friday bench
test. Fields: `data-model.md §10`; design: research R15.

**Independent Test**: quickstart F1–F8.

### Contract (separate PR, branch `contract/mqtt-v0.1-tags` from `origin/main`, `contracts/` only)

- [X] T001 [US0] Create the branch `contract/mqtt-v0.1-tags` from `origin/main`. Only `contracts/` files go into it; it is reviewed by all MQTT contract reviewers and does not touch PR #21's branch. Do not commit or push until Ron says.
- [X] T002 [US0] In `contracts/mqtt-v0.1.md`:
  - header: an "Amended 2026-11-24" line for tags (pending review);
  - §1: name the second topic family, `solaris/tags/<tag_id>/<type>`;
  - new §3.5 "Tag location" with the field table of `data-model.md §10` (every field, required or optional, with ranges), a JSON example, the meaning of `rssi` for tags (BLE at `heard_by`, not §5.5's LoRa last hop), `timestamp` = node time − `age_s`, `seq_num` = the TAG_REPORT frame's, `gw_received_at` per the §5.5 clock rule, and the publisher rule (publish only a newer `timestamp` per tag, so the retained message is the newest; FR-041);
  - §6: `publisher` may publish `solaris/tags/+/location`; `homeassistant` and `observer` may subscribe (FR-042);
  - §7: one open-question row for the tags proposal (owner Ron, 2026-11-24), closed on approval.
- [X] T003 [US0] Add `$defs/tag_location` to `contracts/schemas/mqtt-v0.1.schema.json` with every field and constraint of `data-model.md §10` (TagSighting.tag_id, .type, .timestamp, .lat, .lon, .accuracy_m, .heard_by, .rssi, .via, .seq_num required; .hops, .gw_received_at optional). Tolerant reader: extra fields allowed. The root `oneOf` keeps validating node payloads only; the description says tag payloads use `$defs/tag_location`.
- [X] T004 [US0] In `contracts/validate_examples.py`: add `TAG_TOPIC_RE`, `TAG_TOPIC_TEMPLATE`, `TAG_TYPES = ("location",)`; `validate_message` picks the schema by topic family and checks `tag_id`/`type` against the topic; `_doc_payloads` builds a tag topic for payloads that carry `tag_id`. Node behaviour unchanged (all existing examples still pass).
- [X] T005 [P] [US0] Add examples under `contracts/examples/v0.1/`: valid `tag_location__nominal.json`, `tag_location__minimal.json` (no optional fields); invalid `tag_location__tag_id_mismatch.json` (`tag_id`), `tag_location__tag_id_uppercase.json` (`tag_id`), `tag_location__missing_heard_by.json` (`heard_by`), `tag_location__via_not_array.json` (`via`), `tag_location__rssi_positive.json` (`rssi`), `tag_location__type_mismatch.json` (`type`).
- [X] T006 [US0] Run `python contracts/validate_examples.py` (exit 0) and `--strict`. Update `contracts/README.md` (tags family). Write the PR body draft in the local-only `docs/pr/` (reviewers listed in the body, no @-mentions).

### Ingestor (spec 004 FR-010)

- [X] T007 [US0] Add migration `ingestor/migrations/versions/0002_tag_sightings.py` (table, CHECKs, replay index, append-only trigger per `data-model.md §10`), and in `ingestor/storage/base.py` the `TagSighting` dataclass (every field of `data-model.md §10` plus `received_at`, `frame_repeat`, `extra_data`), `TagReplayKey`, `IngestResult.tag`, abstract `is_tag_replay` and `tag_sightings(since, until, tag_id=None, heard_by=None, latest=False)`.
- [X] T008 [US0] Implement the tag methods and `save` of `IngestResult.tag` in `ingestor/storage/memory.py`, with the same CHECKs as the migration; `delivery_counts` adds non-repeat tag sightings to `received` of `heard_by`.
- [X] T009 [US0] Same in `ingestor/storage/postgres.py` (Table object, insert `ON CONFLICT DO NOTHING`, reads, `delivery_counts`).
- [X] T010 [P] [US0] Repository contract tests in `ingestor/tests/test_repository_contract.py` (both back ends): round trip incl. `via`; replay stored once; window, tag and node filters; `latest`; delivery counts a frame once; invalid `tag_id` refused.
- [X] T011 [US0] In `ingestor/config.py` add `TAG_SUBSCRIPTION = "solaris/tags/+/location"`; in `ingestor/worker.py` subscribe to it and add `Handler.handle_tag`: validate with the shared validator (reject → `message_rejected`), skip exact replays, run `classify_seq` on the `heard_by` node's state (onboarding, gap, reset as for node messages; `duplicate` → `frame_repeat = true`, no audit), save sighting, audits and node state atomically (FR-043, FR-044).
- [X] T012 [P] [US0] Worker tests in `ingestor/tests/test_worker.py`: a 17-tag frame advances the node once and stores 17 rows (16 `frame_repeat`, no audit); next frame after a gap gives one `sequence_gap`; invalid tag message rejected; retained re-delivery stored once; a tag frame between node messages keeps the node's sequence continuous.
- [X] T013 [US0] Add `python -m ingestor.report tags` in `ingestor/report.py` (`--since/--until`, `--tag`, `--device` = heard_by, `--latest`, `--format table|csv`; columns: received_at, timestamp, tag_id, heard_by, lat, lon, accuracy_m, rssi, hops, path, seq_num, gw_received_at, frame_repeat) and tests in `ingestor/tests/test_report.py` (FR-045).

### Broker, Home Assistant, simulator (spec 004 FR-009)

- [X] T014 [US0] Make the ACL file selectable in `docker/docker-compose.yml` (Mosquitto installs `/mosquitto/config/${MOSQUITTO_ACL:-acl}`), add `MOSQUITTO_ACL=acl` to `docker/.env.example`, and create `docker/mosquitto/config/acl.proposed` = `acl` plus `publisher` write `solaris/tags/+/location` and `homeassistant` read `solaris/tags/#` (`observer` already reads `solaris/#`). After the tags PR (**PR #24**, branch `contract/mqtt-v0.1-tags`) is merged, copy those two lines into `acl` (FR-042).
- [X] T015 [US0] In `ha/packages/solaris.yaml`: tag registry `sensor.solaris_tag_registry` (events `solaris_tag_seen`, `solaris_tag_removed`, excluded from the recorder); automation `solaris_tag_ingest` (MQTT trigger `solaris/tags/+/location`, queued, validates `data-model.md §10` TagSighting.tag_id, .type, .timestamp, .lat, .lon, .accuracy_m, .heard_by against the topic); on a new tag publish the `device_tracker` discovery config of `data-model.md §10` (unique id, device, icon, `gps_accuracy`, attributes, path joined with " › "); `script.solaris_remove_tag`; node `location` trackers get `icon: mdi:access-point` (FR-046, FR-047).
- [X] T016 [P] [US0] In `simulator/map_demo.py` add `--tags N` (tags spread over the nodes, one frame per node sharing one `seq_num`, `via` = tag › node › gateway, `accuracy_m` from RSSI), `--walk-tag STEPS` (one tag walking from map-01 to map-02, `heard_by` switching at the midpoint, only newer timestamps) and tag topics in `--clear`. Every message passes the shared validator (FR-047). Update `simulator/README.md`.

### Validation (constitution VIII, spec 004 US3)

- [X] T017 [US0] Run on the stack with `acl.proposed`: validator, `ingestor/tests` in the stack (both back ends), `map_demo.py --tags 50 --walk-tag 30`, HA Map check, `report tags` CSV. Record raw outputs in `docs/validation/2026-11-24-field-test-us0-sim.md` (quickstart F1–F8) and update `docs/STATUS.md`.
- [X] T018 [P] [US0] Update `ingestor/README.md` (tags pipeline, `report tags`), `ha/README.md` (tags on the Map, `solaris_remove_tag`) and `docker/README.md` (`MOSQUITTO_ACL`).
- [X] T094 [P] [US0] **Done 2026-11-25** Create `simulator/tag_kpis.py` and `simulator/test_tag_kpis.py`: tag detection rate and tag placement (spec 004 KPI table) from a `truth.csv` written on the day and `report tags --latest --format csv`, plus true-vs-shown distance per tag; stdlib only. Re-ran F1–F8 on the rebased branch: all PASS (`docs/validation/2026-11-25-field-test-us0-rerun.md`); prepared the T019 runbook and empty record `docs/validation/2026-11-27-field-test-bench.md`.
- [ ] T019 [US0] After the Friday 2026-11-27 bench test (spec 004): record setup, true positions, raw data location and the tag detection and placement numbers from `report tags --latest` in `docs/validation/2026-11-27-field-test-bench.md` (SC-012). Needs the real hardware.

**Checkpoint**: F1–F8 pass on the simulator; the contract PR is merged; the default `acl` has the tag lines.

---

## Phase 1: Setup

- [X] T020 [P] Create `ha/requirements.txt` with `PyYAML==6.0.4` (exact pin, research R10) and `pytest==9.2.0` (same pin as `ingestor/requirements.txt`)
- [X] T021 [P] Add `MQTT_DATAPUBLISHER_PASSWORD` and `MOSQUITTO_ACL=acl` to `docker/.env.example` with comments. In `docker/.gitignore`, re-include the folder `homeassistant/config/notify_members/` but ignore its contents except `.gitkeep` and `phone.yaml.example` (the folder must exist on a fresh clone, U1).
- [X] T022 [P] Create the folder `docker/homeassistant/config/notify_members/` with a committed `.gitkeep` and `phone.yaml.example` (one line, `action: mobile_app_<name>`; the `.example` suffix keeps HA from loading it). Each real phone is one git-ignored `<name>.yaml` file in that folder (contracts/ha-entities.md, Notify group). A fresh clone therefore has an empty folder, which loads as an empty member list.
- [X] T023 Mount `../ha/dashboards` read-only at `/config/solaris_dashboards` in the HA service of `docker/docker-compose.yml` (the selectable ACL file is done in T014).
- [X] T024 Verify the automatic-section YAML form in HA 2026.11.2 (research R2). **Done 2026-11-24**: see research "R2 verification"; empty notify group → no-op member, research R9. In a scratch UI dashboard:
  - build one "Entities" automatic section filtered by area and one map card with `show_all: true`;
  - copy the raw YAML into a new section "R2 verification" of `specs/005-ha-dashboard-telemetry/research.md`;
  - confirm that the section works in a YAML-mode dashboard;
  - confirm that `suggested_area` creates a missing area.
  - confirm that a legacy notify group whose `services: !include_dir_list` points at an empty folder loads, and that HA starts with it (U1, SC-007).
  If any check fails, record the fallback in research.md before Phase 2: area card per kind, a one-time area step in quickstart Q8, or (empty group rejected) a committed member `persistent_notification.yaml` with `script.solaris_notify` then skipping its own persistent notification so there is still exactly one.

---

## Phase 2: Foundational (blocks all stories)

**Purpose**: the kind table, settings, the single discovery script, the generator and the notify
path. Every story uses them.

- [X] T025 **Done 2026-11-24**: table `&solaris_kinds` in `solaris_seed_defaults_v2`; the one prefix lookup runs in `solaris_ingest` on a node's first message (and once for nodes registered before 005) and is stored via `solaris_node_seen.kind`. Add the DeviceKind table to `ha/packages/solaris.yaml` as one anchored `variables` block, `&solaris_kinds`. It has one row per kind with every field of `data-model.md §1 DeviceKind.key`, `.prefix`, `.area`, `.view`, `.default_interval_min` and `.name_key`. The prefix lookup (longest prefix first) is written **once**, in the registry's first-seen branch (T027); every other template reads `data-model.md §3 NodeRecord.kind` instead of re-parsing the id (HA packages cannot share Jinja macros, so a second copy would break constitution III; research R1).
- [X] T026 **Done 2026-11-24**: new flag `solaris_defaults_seeded_v2` (installs seeded before 005 get the new defaults). The old global interval is removed without copying its value (its helper no longer exists at start to be read); `unknown` is seeded with the same 15 min. Add the new helpers of `data-model.md §2 Settings` to `ha/packages/solaris.yaml`: 12 `input_number.solaris_interval_<kind>_min` plus the irrigation, fever, AN-link, health delivery and health p95 helpers, with the ranges given there.
  - Extend `solaris_seed_defaults` with their defaults. That automation stays the only place defaults live.
  - Retire `input_number.solaris_report_interval_min`: on the first start after the upgrade, if it exists, copy its value into `solaris_interval_unknown_min`; then remove it (research R3).
- [X] T027 Extend the registry template sensor in `ha/packages/solaris.yaml` with `data-model.md §3 NodeRecord.kind`, `.an_id`, `.readings` and `.conditions`:
  - set `kind` on the first `solaris_node_seen`, via the T025 lookup;
  - add new event fields `an_id` and `reading_keys` to `solaris_node_seen`, merged into the record;
  - add a new trigger event `solaris_condition_state` (`device_id`, `alert_type`, `since`, `active`; `since: null` clears) that updates only `NodeRecord.conditions[alert_type]` (U2);
  - keep the existing single-writer rule.
- [X] T028 Extract discovery into `script.solaris_publish_discovery(device_id)` in `ha/packages/solaris.yaml` (research R4):
  - the same 5 configs as today, plus `device.suggested_area` from the kind (`data-model.md §1 DeviceKind.area`);
  - `expire_after` = missed_reports × kind interval × 60 for every sensor (`data-model.md §4`);
  - `entity_category: diagnostic` on battery and last-seen.
  Replace the inline list in `solaris_ingest` with a call to this script, and make `solaris_remove_node` clear exactly the configs this script publishes (one list, constitution III).
- [X] T029 Create the generator `ha/dashboards/build.py` per [contracts/dashboard-build.md](contracts/dashboard-build.md):
  - a `!t key` YAML tag and deterministic output with a "generated" header;
  - `<div dir="rtl">` wrapping of markdown text in the Hebrew build;
  - output of `generated/solaris_en.yaml`, `generated/solaris_he.yaml` and `ha/packages/solaris_notify.yaml`;
  - `--check` (exit 1), and exit 2 for missing keys or placeholder mismatches (`data-model.md §9 TranslationTable`).
- [X] T030 [P] Write `ha/tests/test_build.py`, covering:
  - `--check` passes on the committed files;
  - a missing key in either language gives exit 2;
  - placeholders that differ between languages give exit 2;
  - both dashboards have the same structure apart from strings;
  - entity ids are never translated.
- [X] T031 Create `ha/dashboards/source.yaml` as the frame of 4 views (Overview, Fields, Livestock, Devices) with their sections and `!t` titles, and no data cards yet (FR-001). Create `ha/dashboards/i18n/en.yaml` and `he.yaml` with the view and section keys and the kind names (`data-model.md §1 DeviceKind.name_key`).
- [X] T032 Add the alert message keys `alert.offline.*`, `alert.offline_cleared.*`, `alert.low_battery.*` and `alert.low_battery_cleared.*` to both i18n files, with the same placeholders.
  - Generate `script.solaris_notify` into `ha/packages/solaris_notify.yaml` (research R9). It creates or dismisses the persistent notification, then calls `notify.solaris_operators` with `continue_on_error: true` and the same Hebrew-then-English text, then fires `solaris_alert` (`data-model.md §8 AlertEvent`).
  - Run `build.py` and commit the outputs.
- [X] T033 **Done 2026-11-24**: no-op member (research R9); offline, back-online and low-battery go through `script.solaris_notify` (`announce` = severity changed, so push and event stay once per episode). Add the notify group `notify.solaris_operators` (legacy group platform, `services: !include_dir_list ../notify_members`, plus the committed no-op member `00-noop.yaml` → `command_line` notify `solaris_noop`, research R9) to `ha/packages/solaris.yaml`. With the folder empty (fresh clone) HA MUST start and alerts MUST still create their persistent notification (SC-007, quickstart V13).
  - Switch the existing offline and low-battery notifications in `solaris_offline_sweep`, the offline→online branch of `solaris_ingest` and `solaris_evaluate_battery` to `script.solaris_notify`. Alert behaviour (one per episode, hysteresis) stays unchanged.
- [X] T034 Register the two dashboards in `docker/homeassistant/config/configuration.yaml`:
  - `lovelace: dashboards:` with `solaris-he` and `solaris-en`, `mode: yaml`, files under `/config/solaris_dashboards/generated/`, `require_admin: false`, `show_in_sidebar: true`;
  - `recorder: purge_keep_days: 10` (FR-022).
- [X] T035 [P] Extend `simulator/publish_fixture.py` with `--kinds sm-1,cow-1,…` (explicit device ids, which may carry kind prefixes) for one-shot and `--loop` modes. Update `simulator/README.md`.

**Checkpoint**: HA starts with both (empty-frame) dashboards. Existing feature 002 behaviour passes
quickstart V6 and V13, and `build.py --check` passes.

---

## Phase 3: User Story 2 – Silent devices and low batteries per kind (P1) 🎯 MVP

**Goal**: staleness and offline alerts follow each kind's interval, and low battery works for every
kind.

**Independent Test**: quickstart V4, V5, V6.

- [X] T036 [US2] **Done 2026-11-24 with T026** (the global interval it used was retired). Change `solaris_offline_sweep` in `ha/packages/solaris.yaml` to compute each record's timeout from `data-model.md §3 NodeRecord.kind` and its `solaris_interval_<kind>_min` helper (`data-model.md §2 Settings`), times `solaris_offline_missed_reports`, instead of the global interval (FR-011, FR-012).
- [X] T037 [US2] Add the automation `solaris_interval_changed` in `ha/packages/solaris.yaml`. It triggers on a state change of any `input_number.solaris_interval_*` helper and calls `script.solaris_publish_discovery` for every registry record of that kind, so `expire_after` follows (US2-AS2, research R3).
- [X] T038 [US2] Update `docs/alert-policy.md`:
  - per-kind intervals table, replacing the global interval;
  - timeout = missed reports × kind interval;
  - the notify group and bilingual text;
  - the retired helper.

**Checkpoint**: V4 to V6 pass on the running stack.

---

## Phase 4: User Story 8 – A dashboard that keeps up with the network (P1)

**Goal**: new devices appear in their kind's view with no dashboard edit, through built-in cards only.

**Independent Test**: quickstart V2, V3, V3b, V12.

- [ ] T039 [US8] Prepare the contracts PR, a branch from `origin/main` that touches `contracts/` only. Do not merge it; the reviewers do.
  - Move proposals P1–P7 (contracts/contract-proposals.md, contracts/kpi-topic.md) into `contracts/mqtt-v0.1.md` §2, §5 and §6.
  - Add schema entries to `contracts/schemas/mqtt-v0.1.schema.json`.
  - Add valid and invalid examples under `contracts/examples/v0.1/`.
  - Run `contracts/validate_examples.py`.
  - Add one row per proposal P1–P7 to `contracts/mqtt-v0.1.md` §7 (owner Ron, date, proposed change), as constitution I requires; the rows are closed when the reviewers approve.
  - The PR body lists the reviewers per constitution I, with no @-mentions.
  - This task is listed under US8 because FR-037 (kind prefixes) is its first consumer.
- [ ] T040 [US8] Fill the Fields, Livestock and Devices views in `ha/dashboards/source.yaml` with the automatic sections verified in T024:
  - one section per area of `data-model.md §1 DeviceKind.area`, mapped per `.view`;
  - Devices view: a "Kind unknown" section for `solaris_unknown` and a "Signal and battery" section filtered to diagnostic entities;
  - the Livestock map: built-in map card, `show_all: true`, conditions limiting it to the herd and vehicle areas, `hours_to_show: 24` (FR-022).
  No settings and no remove action on any card (FR-025). Add the new keys to both i18n files and regenerate.
- [ ] T041 [US8] Add the "Needs attention" markdown card to the Devices view in `ha/dashboards/source.yaml`. It is a template over the registry and lists the devices that are offline, have battery severity ≠ none, or (once US5 exists) have an AN link or state alert (FR-004). The heading is translated; device ids are not. Regenerate.
- [ ] T042 [P] [US8] Register RSSI, SNR and firmware diagnostics (`data-model.md §4`) on the first message that carries `rssi`, `snr` or `fw_ver`, via `script.solaris_publish_discovery` in `ha/packages/solaris.yaml` (FR-023).

**Checkpoint**: V2, V3, V3b and V12 pass, and SC-004 holds (in view within 1 min).

---

## Phase 5: User Story 1 – Network health at a glance (P1)

**Goal**: live delivery %, latency p50/p95, store & forward count, nodes reporting and a health
indicator on the Overview.

**Independent Test**: quickstart V7 to V11.

- [X] T043 [P] [US1] **Done 2026-11-26**. Add `late_count(since, until, threshold_s)` to `ingestor/storage/base.py`, `memory.py` and `postgres.py`, as specified in `data-model.md §7 late_count`.
- [X] T044 [P] [US1] **Done 2026-11-26**: `test_late_count` on both back ends (in its own time window, the test database is shared). Add `late_count` cases to `ingestor/tests/test_repository_contract.py`, run on both back ends:
  - no `gw_received_at`;
  - exactly at the threshold;
  - above the threshold;
  - outside the window.
- [X] T045 [US1] **Done 2026-11-26**: also `KPI_PERIOD_MAX_S`, `KPI_HEARTBEAT_FILE`, `KPI_PUBACK_TIMEOUT_S`; `kpi.check_period` refuses 61 (and 0). Add `KPI_TOPIC = "solaris/data/network/stats"`, `KPI_PERIOD_S`, `KPI_WINDOW_MIN` and `KPI_LATE_THRESHOLD_S` to `ingestor/config.py`, read from the environment with the defaults in `data-model.md §2`. This is the one place the topic name lives (constitution III). `ingestor/kpi.py` MUST refuse to start (log the reason, exit non-zero) when `KPI_PERIOD_S` is above 60, because HA's fixed 120 s expiry assumes it (`data-model.md §6`); `ingestor/tests/test_kpi.py` covers 60 (accepted) and 61 (refused).
- [X] T046 [US1] **Done 2026-11-26**: `ingestor/kpi.py`; a dry run on the stack's database gave a valid payload (reporting rate 8.89 %, 8/90 cycles of the day's demos). Create `ingestor/kpi.py`, run with `python -m ingestor.kpi`, per research R6. It builds the payload with every field of `data-model.md §6 NetworkKPISnapshot`:
  - `reporting_rate_pct`, `cycles_received` and `cycles_expected` from the `location_cycles` totals at `LOCATION_INTERVAL_S`
    (`ingestor/analytics/cycles.py`), as the TOTAL row of `report delivery`, and `seq_gap_skipped` = the sum of
    `missing_count` of the window's seq gaps (diagnostic only). **Never** a delivery figure from `seq_num` gaps
    (contract #29); the official field-test PDR is `tools/kpi/link_report.py` (data-model.md §6
    `NetworkKPISnapshot.reporting_rate_pct`, `.cycles_received`, `.cycles_expected`, `.seq_gap_skipped`);
  - `latency_p50_s`, `latency_p95_s` and `latency_samples` from `percentiles` over all `latency_values`, as in `report.cmd_latency`;
  - `store_forward_count` from `late_count`;
  - nulls for empty windows.
  It publishes retained, QoS 1, MQTT v5, as `datapublisher` every period, logs each publish, and touches the heartbeat file only on a successful PUBACK (T048).
- [X] T047 [P] [US1] **Done 2026-11-26**: 9 tests (payload = `report delivery` TOTAL and `report latency` ALL from the CLI's CSV, seq gaps alone keep 100 %, nulls, contract fields, period, PUBACK 0x87/0x00, timeout). Write `ingestor/tests/test_kpi.py`, covering:
  - for a seeded in-memory repository, payload numbers equal `report delivery` TOTAL (reporting rate, cycles) and `report latency` ALL for the same window (SC-002); a window with seq gaps but every LOCATION cycle present gives 100 % (gaps are not losses);
  - an empty window gives nulls;
  - the payload validates against the field table in [contracts/kpi-topic.md](contracts/kpi-topic.md);
  - a PUBACK with reason code 0x87 leaves the heartbeat file untouched and logs an error; reason code 0 touches it (I2).
- [X] T048 [US1] **Done 2026-11-26**: `data-kpi` with profile `kpi`, healthcheck heartbeat < 150 s; password step in `docker/README.md`, service in `ingestor/README.md`. Not started on the stack: the local broker has no `datapublisher` user yet (Ron's password). Add the service `data-kpi` to `docker/docker-compose.yml`:
  - same image as `data-ingestor`, command `python -m ingestor.kpi`;
  - `MQTT_USER=datapublisher`, `MQTT_PASS=${MQTT_DATAPUBLISHER_PASSWORD}`;
  - Compose profile `kpi`, so `docker compose up` on the default ACL does not start it; it runs only with `--profile kpi` (on `acl.proposed` until T073);
  - healthcheck on a heartbeat file that `ingestor/kpi.py` touches **only after the broker acknowledged a publish**: connect with MQTT v5 and treat a PUBACK reason code ≥ 0x80 (Mosquitto answers 0x87 "not authorized" for an ACL denial) as a failed publish, logged as an error, file not touched (I2).
  Document the `datapublisher` password step in `docker/README.md` and `ingestor/README.md`.
- [X] T049 [US1] **Done 2026-11-26**. ⛔ contract: add the `datapublisher` user and `homeassistant` read on `solaris/data/#` (contracts/kpi-topic.md, ACL lines) to `docker/mosquitto/config/acl.proposed` now. Copy them into `docker/mosquitto/config/acl` only after T039 is merged.
- [ ] T050 [US1] ⛔ contract: in `ha/packages/solaris.yaml`, add MQTT sensors on the KPI topic for each numeric field of `data-model.md §6 NetworkKPISnapshot`, with `expire_after: 120` (US1-AS3) and history, and a "KPI updated" timestamp sensor. Entity ids `sensor.solaris_kpi_<field>` (`data-model.md §6`; the Field Console, T078, reads them).
- [ ] T051 [US1] Add `sensor.solaris_nodes_reporting` (attribute `known`) and `binary_sensor.solaris_network_problem` to `ha/packages/solaris.yaml`, per `data-model.md §6`. Health uses `solaris_health_min_delivery_pct` and `solaris_health_max_p95_s` (`data-model.md §2 Settings`) and any active `an_link_down` condition; it is unavailable when the KPI sensors are (FR-008, FR-010).
- [ ] T052 [US1] Fill the Overview view in `ha/dashboards/source.yaml`:
  - health tile;
  - nodes reporting / known;
  - delivery %, p50 and p95 gauges or tiles;
  - store & forward count;
  - last KPI update;
  - 7-day history graphs;
  - an empty backbone section (filled in US5);
  - the field map (map card, `show_all`).
  All built-in cards (FR-001, FR-002, SC-001). Add keys to both languages and regenerate.

**Checkpoint**: V7 to V11 pass, on the `acl.proposed` broker until T039 is merged.

---

## Phase 6: User Story 3 – Field readings and crop alerts (P2) ⛔ contract

**Goal**: soil, weather, crop protection and water readings with history, and the irrigation alert.

**Independent Test**: quickstart V14.

- [ ] T053 [US3] Add the reading catalogue (`data-model.md §5`, one anchored table) to `ha/packages/solaris.yaml`.
- [ ] T054 [US3] ⛔ contract: add the `sensor_data` trigger to ingest in `ha/packages/solaris.yaml`. It validates P1, and for each key missing from `data-model.md §3 NodeRecord.readings` it calls `script.solaris_publish_discovery` with the new key (catalogue unit and device class, generic sensor for unknown keys) and records it (FR-020, US3-AS3).
- [ ] T055 [US3] Add the minute sweep `solaris_condition_sweep` to `ha/packages/solaris.yaml` (research R8). For `sm` devices: soil moisture below `solaris_irrigation_below_pct` for `solaris_irrigation_for_min` raises an `irrigation` alert through `script.solaris_notify`; recovery clears it. State lives in `data-model.md §3 NodeRecord.conditions`; the sweep never writes the registry directly but fires `solaris_condition_state` (T027) for each transition in data-model §3 (FR-016).
- [ ] T056 [P] [US3] Add the `alert.irrigation.*` keys to both i18n files and regenerate.
- [ ] T057 [P] [US3] Create `simulator/publish_extended.py` with a `sensor-data` subcommand (`--device`, `--<key> value`, `--every`). It is for dev brokers on `acl.proposed` only, and says so in `--help` and `simulator/README.md` (research R13). Add the P1–P4 topics for `publisher` to `docker/mosquitto/config/acl.proposed`.

**Checkpoint**: V14 passes on the `acl.proposed` broker.

---

## Phase 7: User Story 4 – Livestock and vehicles (P2)

**Goal**: collar temperature and activity, vehicle speed, trails, and the fever alert.

**Independent Test**: quickstart V15. Positions and trails work with v0.1 data (T040).

- [ ] T058 [US4] Extend `solaris_condition_sweep` in `ha/packages/solaris.yaml` with the `fever` alert for `cow` devices, using `solaris_fever_above_c` and `solaris_fever_for_min` (`data-model.md §2 Settings`, §3 `NodeRecord.conditions`) (FR-016).
- [ ] T059 [P] [US4] Add the `alert.fever.*` keys to both i18n files, plus Herd and Vehicles section content (temperature, activity and speed history) to `ha/dashboards/source.yaml`. Regenerate.

**Checkpoint**: V15 passes on the `acl.proposed` broker.

---

## Phase 8: User Story 5 – Backbone health (P2) ⛔ contract

**Goal**: AN and relay health, the AN-link-down alert and the device hierarchy under the carrying AN.

**Independent Test**: quickstart V16, V17.

- [ ] T060 [US5] ⛔ contract: add the `device_status` trigger in `ha/packages/solaris.yaml`. It validates P3 and registers the infrastructure entities of `data-model.md §4` for `an` and `r` devices through `script.solaris_publish_discovery`.
- [ ] T061 [US5] ⛔ contract: in `solaris_ingest` (`ha/packages/solaris.yaml`), read `gw_id` (P5). When it differs from `data-model.md §3 NodeRecord.an_id`, store it and republish discovery with `device.via_device = "solaris_<an_id>"` (research R5, FR-021).
- [ ] T062 [US5] Extend `solaris_condition_sweep` with `an_link_down`: LTE down for longer than `solaris_an_link_down_min` (FR-015). Add the `alert.an_link_down.*` keys to both i18n files and regenerate.
- [ ] T063 [US5] Fill the Overview backbone section and the Devices backbone section in `ha/dashboards/source.yaml` (state, LTE, queue, duty 915/433), using the `solaris_backbone` area. Extend "Needs attention" (T041) to cover state ≠ ok. Regenerate.
- [ ] T064 [P] [US5] Add `device-status` and `--gw-id` to `simulator/publish_extended.py`.

**Checkpoint**: V16 and V17 pass on the `acl.proposed` broker.

---

## Phase 9: User Story 6 – Alerts raised by nodes (P3) ⛔ contract

**Goal**: node alerts become alert events, log entries and notifications.

**Independent Test**: quickstart V18.

- [ ] T065 [US6] ⛔ contract: register `event.solaris_<id>_node_alert` (`data-model.md §4`) and add an `error` trigger in `ha/packages/solaris.yaml`. It validates P2 and calls `script.solaris_notify` with `type: node_alert` (`data-model.md §8 AlertEvent`). Unknown codes are shown as "generic" (FR-017).
- [ ] T066 [P] [US6] Add the `alert.node_alert.*` keys and an alert-log (logbook) card in the Devices view of `ha/dashboards/source.yaml`. Regenerate. Add an `error` subcommand to `simulator/publish_extended.py`.

**Checkpoint**: V18 passes on the `acl.proposed` broker.

---

## Phase 10: User Story 7 – Tags seen by the network (P3)

**Goal**: the dashboard shows the tags that US0 already registers (superseded data path: no
`tag_seen` type, FR-034).

**Independent Test**: quickstart V19.

- [ ] T067 [US7] Give the US0 tag trackers (`data-model.md §10`) the area `solaris_tags` through `suggested_area` in the tag discovery config of `ha/packages/solaris.yaml`, so the dashboard's automatic sections can list them.
- [ ] T068 [P] [US7] Add a Tags section (list with `heard_by`, time, path) to the Devices view in `ha/dashboards/source.yaml`, plus the keys. Regenerate.

**Checkpoint**: V19 passes.

---

## Phase 10b: User Story 9 – Field Console (P2, after the bench test passes)

**Goal**: a Home Assistant sidebar page with the simulator's look on live data, offline, bilingual,
with zero per-node configuration (spec FR-050 to FR-060, research R16, `data-model.md §11`).

**Gate**: start after T019 (spec 004 bench test, Fri 2026-11-27) passes. (Built early, on Ron's request of 2026-11-24, uncommitted; the gate still applies to merging and to using it in the field.) It touches no US0 file
except additive lines in `ha/packages/solaris.yaml` and `docker/docker-compose.yml`.

**Independent Test**: quickstart V21–V25.

- [X] T074 [P] [US9] **Done 2026-11-24**: sha256 `efefa1ec…4e25`, byte-identical to the file received. Save the design simulator unchanged as `docs/design/mesh-field-console.html` (sha256 recorded in the validation record).
- [X] T075 [P] [US9] **Done 2026-11-24**: 22 files, 369 KB; tarball integrity checked. Vendor Leaflet 1.9.4 and IBM Plex 5.3.0 woff2 files into `ha/www/solaris/vendor/` from the npm tarballs (integrity checked), with licences, `README.md` (source, version, licence per item) and `MANIFEST.sha256` (FR-058).
- [X] T076 [P] [US9] **Done 2026-11-24**: live Overpass run checked (2 km, scratch file); `area.json` from `--from-html` (103 fields). Create `simulator/fetch_osm_area.py`: port of the simulator's area loader (Overpass queries, classes, simplification) writing the site file of `data-model.md §11` (`--lat --lon --radius-km --gateway LAT,LON --out`), plus `--from-html` to extract the simulator's embedded area. Commit `ha/www/solaris/area.json` from `--from-html` until the site is chosen (spec 004 Q4).
- [X] T077 [US9] **Done 2026-11-24**: 84 `console.*` keys. Add the `console.*` keys to `ha/dashboards/i18n/en.yaml` and `he.yaml`, and make `ha/dashboards/build.py` write `ha/www/solaris/i18n.json` (`console.*` and `kind.*`, both languages; `--check` covers it). Regenerate (FR-059).
- [X] T078 [US9] **Done 2026-11-24**: seven defects found in the browser run and fixed (validation record). Create `ha/www/solaris/field-console.js` (FR-052 to FR-060, `data-model.md §11`): one custom element `solaris-field-console`; shadow-root CSS from the simulator (variables, palettes, layout), `@font-face` once in the document; Leaflet and `area.json` loaded from `/local/solaris/`; nodes, tags, KPIs, rings, route lines, detail, log (`state_changed`, 80 rows), table, legend; HA dark mode and language; menu button for narrow screens.
- [X] T079 [P] [US9] **Done 2026-11-24**: `panel_iframe` no longer exists in HA 2026.11 (research R16), so this is a custom panel. Create `ha/www/solaris/network-design.js`: custom element `solaris-network-design` that frames `/local/solaris_design/mesh-field-console.html` under a "simulated example data" bar (FR-051).
- [X] T080 [US9] **Done 2026-11-24**: module URLs carry `?v=1` (HA serves `/local/` with a 31-day cache). Register both panels (`panel_custom`) in `ha/packages/solaris.yaml`, and mount `../ha/www/solaris` at `/config/www/solaris:ro` and `../docs/design/mesh-field-console.html` at `/config/www/solaris_design/mesh-field-console.html:ro` in `docker/docker-compose.yml` (FR-050, FR-051).
- [X] T081 [P] [US9] **Done 2026-11-24**: 14 tests; `ha/tests` 23 pass. Create `ha/tests/test_console.py`: vendor files match `MANIFEST.sha256`; `field-console.js` and `network-design.js` reference no external host except the optional tile layers; `area.json` follows `data-model.md §11`; `fetch_osm_area.py` conversion (simplify, ring, `--from-html`) on fixtures; `i18n.json` has every `console.*` key in both languages.
- [X] T082 [US9] **Done 2026-11-24**: `docs/validation/2026-11-24-field-console.md` + 7 screenshots; V21, V22, V23, V25 pass; V24 language pass, non-admin browser login still open. Run V21–V25 with the simulator (fake nodes, fake tags, one walking tag) and record them with screenshots in `docs/validation/<date>-field-console.md` (SC-013 to SC-015, constitution VIII).
- [X] T083 [P] [US9] **Done 2026-11-24**. Update `ha/README.md` (Field Console, site file, vendor policy), `simulator/README.md` (`fetch_osm_area.py`) and `docker/README.md` (mounts).

**Checkpoint**: V21–V25 pass; `pytest ha/tests` and `build.py --check` pass.

### Phase 10c: User Story 9 – one console, any data source, any site (2026-11-25, Ron)

**Goal**: split the console into a view and data sources (live HA, simulation), and move everything
site- or demo-specific into data files (spec FR-052, FR-053, FR-060 to FR-063, `data-model.md §11`).

**Independent Test**: quickstart V26–V28.

- [X] T084 [US9] **Done 2026-11-25**: Split `ha/www/solaris/field-console.js` into the view (layout, CSS, map, panels; unchanged look) and `console/ha-source.js` (HaSource, the former `hass` reading) with the shared interface of `data-model.md §11` (`devices`, `tags`, `kpis`, `links`, `coverage`, `uplinks`, `log`, `detail`, `legend`, `area`, `now`, events). The source is picked from the panel's `config.source`; `ha/packages/solaris.yaml` panel `config: {source: ha, area: area.json}`, `?v=5`. The `?v=` of the module URL is passed on to every module it loads (31-day cache); the element starts on `hass` or an explicit source and replays properties set before its upgrade.
- [X] T085 [US9] **Done 2026-11-25**: Create `console/sim-source.js` (SimSource): the simulator's engine (radio model, routing, store and forward, failover, mobility, sensor models, walkthrough checks) moved out of `docs/design/mesh-field-console.html` (kept unchanged), driven by the catalog and a scenario; generic fault types (`power_off`, `uplink_down`, `fade`), role pickers and done-checks; sinks with USB or LTE uplink (FR-061).
- [X] T086 [P] [US9] **Done 2026-11-25**: Create `ha/dashboards/console.yaml` (kind capabilities, sensors) and make `ha/dashboards/build.py` write `ha/www/solaris/console/catalog.json`, merging `data-model.md §1 DeviceKind.interval` and `DeviceKind.name_key` from the package (one source; `--check` covers it). 104 new `console.*` keys (sensors, simulation statuses, facts, KPIs, controls) in `en.yaml` and `he.yaml`; `console.subtitle`/`footnote` became `console.ha.*` (FR-062).
- [X] T087 [P] [US9] **Done 2026-11-25**: Create `console/scenarios/design.json` (the simulator's full network, numbers unchanged: AN, relays, tractor, ATV, herd, 6 tags, 3 faults, 6 walkthrough steps) and `console/scenarios/field-test.json` (3 nodes + Gateway + 3 tags with one walking, 433 MHz access, USB uplink, 2 faults, 5 steps), English and Hebrew (FR-062).
- [X] T088 [P] [US9] **Done 2026-11-25**: `simulator/fetch_osm_area.py --from-area FILE --lat --lon --radius-km` cuts a smaller site offline; `console/areas/field-test-demo.json` (2 km, 14 fields, Gateway). Create the standalone page `ha/www/solaris/console.html` (URL parameters; default `source=sim`) (FR-063).
- [X] T089 [US9] **Done 2026-11-25**: Extend `ha/tests/test_console.py`: no site/node/carrier names in the modules, catalog generated and in sync with the package intervals, every scenario complete with the same placeholders in both languages, offline crop, panel config; translations check covers the new keys. `ha/tests` 32 pass.
- [X] T090 [US9] **Done 2026-11-25**: `docs/validation/2026-11-25-console-generalized.md` + 9 screenshots: full design on the default site and the field test on the demo site in a browser (light, dark, Hebrew RTL), 0 requests outside the host; headless run of every walkthrough step of both scenarios; HaSource in HA unchanged (V26–V28, SC-016).

**Checkpoint**: V26–V28 pass; `pytest ha/tests` and `build.py --check` pass.

### Phase 10d: User Story 9 – a map driven by device locations (2026-11-25, Ron)

**Goal**: the map follows the devices, not a fixed demo site; site maps are area files picked by
the devices' centre; the simulation runs around any centre (spec FR-066 to FR-069, SC-018).

**Independent Test**: quickstart V29–V30.

- [X] T095 [P] [US9] **Done 2026-11-25**: 9 Node-run tests. Create `ha/www/solaris/console/fit.js` (pure, no imports): `fitPoints(items, {fallback})` (median centre, positions > 20 km from the median → outliers, 0,0 (no fix) / stale left out, stale used only when nothing fresh, ring = extent + margin, one device → single) and `pickArea(index, center)` (smallest area circle containing the centre), `data-model.md §11` "framing" (FR-066, FR-067).
- [X] T096 [P] [US9] **Done 2026-11-25**: `git mv`; index written by `fetch_area.py --reindex`, default `western-negev.json`. Move site maps into `ha/www/solaris/areas/` (`western-negev.json` from `area.json`, `field-test-demo.json` from `console/areas/`) with `areas/index.json` (name, file, centre, radius, gateway); panel config `areas: areas/index.json`, `?v=6`; standalone page parameters `center`, `gateway`, `areas` (FR-067).
- [X] T097 [US9] **Done 2026-11-25**: 4 new `console.*` keys, `console.no_area` and `console.sim.too_few_fields` reworded. View (`field-console.js`): auto-fit on all current positions with padding, refit on a new device, stop on a user pan/zoom, *Fit to devices* button; ring from the fit; outliers in the map note and `console.warn`; stale markers and tags faded; area chosen from the fit centre (reloaded when the centre leaves it), else plain background and the optional online tiles; Gateway of the shown area only. New `console.*` keys in `en.yaml`/`he.yaml`, regenerate (FR-066, FR-067).
- [X] T098 [US9] **Done 2026-11-25**. HaSource: `stale` on nodes (status not ok) and tags (older than 2.5 × the tag kind's interval), HA home as fallback, Gateway from config or the shown area (FR-066).
- [X] T099 [US9] **Done 2026-11-25**: design default unchanged (51 devices on the Western Negev). SimSource: generated around the chosen centre (`center: gateway | home | lat,lon`), the area re-projected to that centre; the fixed layout needs no area; `stale` on stale devices (FR-069).
- [X] T100 [P] [US9] **Done 2026-11-25**: `ariel-map-demo.json` made with `--from-ha` (5 fields, 108 roads). Create `simulator/tools/fetch_area.py`: `--lat/--lon/--radius-km` or `--from-ha` (median of the `solaris_` device trackers, outliers > 20 km dropped, radius = extent + 1 km, at least 2 km), the same Overpass queries and simplification (`fetch_osm_area.py`), writes `ha/www/solaris/areas/<name>.json` and updates the index; `--from-area` crops offline (FR-068).
- [X] T101 [US9] **Done 2026-11-25**: `ha/tests` 54 pass; all 217 passed, 33 skipped. Tests: `ha/tests/test_console_fit.py` runs `fit.js` under Node (skipped without it): empty, one device, outlier, stale, no fix, ring, area choice; `ha/tests/test_fetch_area.py`: centre from HA states, radius, slug, index update; existing tests moved to `areas/` (SC-018).
- [X] T102 [US9] **Done 2026-11-25**: V29, V30 pass, `docs/validation/2026-11-25-console-device-map.md` (screenshots reduced in T103). Validation: fake nodes and tags around Ariel (`map_demo.py`) in HA, screenshots before and after `fetch_area.py --from-ha`, the fit button, a user zoom, an outlier and the sim around Ariel; record in `docs/validation/2026-11-25-console-device-map.md`; quickstart V29–V30 and "before the field" step; runbook site-file row (SC-018).

- [X] T103 [US9] **Done 2026-11-25** (Ron's review): Map layer off `tile.openstreetmap.org` (403 "Access blocked" without a Referer) to CARTO `light_all`/`dark_all` by theme (subdomains `abcd`, max zoom 20, "© OpenStreetMap contributors © CARTO"), `referrerPolicy: 'strict-origin-when-cross-origin'` on every tile layer, failed tiles hidden, the 4-error fallback to Fields kept, Fields the default where an area matches (Map only as the automatic fallback, which returns to Fields once an area matches). **Finding**: CARTO now answers every keyless tile with an "API KEY REQUIRED" placeholder (HTTP 200), so a one-time two-tile probe hides a layer that serves placeholders; Esri Satellite loads and stays. Satellites check removed (0,0 = no fix). Profiles `console/profiles/dev.json` (`online_fallback: true`) and `field-test.json` (`false`), panel `profile: !env_var SOLARIS_CONSOLE_PROFILE dev`, `docker/.env.example`; quickstart "before leaving" step and V31; `?v=8`. Screenshots cut to 3 offline views (201 KB). Tests in `ha/tests/test_console.py`.

- [X] T104 [US9] **Done 2026-11-26** (Ron's report: Map hidden, plain background at 100 km): CARTO diagnosed as global, not local (keyless basemaps get an "API KEY REQUIRED" placeholder since late August 2026; same bytes and CARTO ETag on the host, through Avast's HTTPS scanning, with or without Referer or `@2x`). Fallback where no area matches: Map → Satellite → plain background, hiding only bases whose check failed (Esri passes here, so it opens on Satellite). No device: HA home at zoom 13 with a "no devices yet" hint (`console.no_devices_*`); a fit skipped while the map has no size is retried (the likely cause of the 100 km view). `online_fallback: false` hides Map and Satellite (no tile request at all). `?v=9`. Re-tested no devices / devices without an area file / Ariel, light and dark (validation record V31).

- [X] T105 [US9] **Done 2026-11-26** (Ron's decision: no CARTO): Map layer = Esri World Street Map (`server.arcgisonline.com/.../World_Street_Map/MapServer/tile/{z}/{y}/{x}`, no key, max zoom 19, the service's own credits "Tiles © Esri — Sources: Esri, HERE, Garmin, … © OpenStreetMap contributors, and the GIS User Community"); layer id `osm` → `map` (`console.base.map`); the theme switch of the layer removed (one style); tests forbid `tile.openstreetmap.org` and `cartocdn`. `?v=10`. In HA, light and dark: no device → opens on Map at HA's home (zoom 13); Ariel → Fields, Map and Satellite load with their attribution; 0 errors.

**Checkpoint**: V29–V31 pass; `pytest ha/tests` and `build.py --check` pass.

---

## Phase 11: Polish & cross-cutting

- [ ] T069 [P] Create `simulator/test_ha_dashboard_demo.py`: PASS/FAIL per quickstart case.
  - Reads HA's REST API with the token from `.ha-token`, which is never printed.
  - Looks entities up by `unique_id`.
  - Runs the v0.1 cases by default and the ⛔ cases with `--proposed`.
  - Includes a negative case: a v0.1 message with an extra `latency_s` field registers no latency entity, and the KPI latency does not change (FR-006).
- [ ] T070 [P] Update `ha/README.md` (dashboards, generator, kinds, settings, notify group) and `simulator/README.md`, plus `ingestor/README.md` for `data-kpi`.
- [ ] T071 Run quickstart V1–V13 (incl. V3b, V9b) on the stack, and V14–V19 on an `acl.proposed` broker.
  - Run the demo, `ha/tests` and `ingestor/tests` in the stack.
  - Record raw outputs in `docs/validation/<date>-feature-005.md`.
- [ ] T072 Update `docs/STATUS.md`: feature 005 state, the contracts PR number from T039, and open items (contract agreement, placeholders awaiting hardware, the known non-admin API limit from research R11).
- [X] T091 **Done 2026-11-25** Create `simulator/ha_tidy.py` (FR-065): dry run by default; `--apply` clears the retained data topics of matching nodes and tags as the publisher, runs `script.solaris_remove_node` / `solaris_remove_tag`, deletes scratch storage dashboards, removes orphaned `solaris_*` registry entries (also `restored: true` after a restart), sets the system default page and the token user's sidebar (FR-064). Stdlib WebSocket client + paho.
- [X] T092 [P] **Done 2026-11-25** Create `ha/tests/test_tidy.py`: every node sensor in `script.solaris_publish_discovery` except position and online is `entity_category: diagnostic` (guards T042's RSSI/SNR/firmware/seq entities), the remove script clears what discovery publishes, the tidy defaults select only test devices, the operator sidebar set. `ha/tests` 37 pass.
- [X] T093 **Done 2026-11-25** Run the tidy-up on the dev stack with before/after screenshots: 51 → 4 devices (HA's own), 228 → 0 retained topics, "test" dashboard and 2 orphaned entries removed, Field Console as default page, operator sidebar; survives a restart. Record in `docs/validation/2026-11-25-ha-tidy.md`; document in `simulator/README.md` and `docker/README.md` (SC-017).
- [ ] T073 After T039 is merged:
  - copy the T049 lines and the `publisher` lines for P1–P4 into `docker/mosquitto/config/acl`;
  - remove the `kpi` profile from `data-kpi` in `docker/docker-compose.yml`, so it starts by default;
  - remove the ⛔ gate notes from `ha/README.md`;
  - rerun V8 to V19 on the default ACL;
  - mark the result in the validation record.

---

## Phase 11b: 2026-11-26 inputs (contract #29, Jira SCRUM-33/19/21, Gateway branches, online map)

**Goal**: delivery stops being computed from `seq_num` gaps (#29), the field-test leftovers are
closed before the deadline, and the console's online map follows the OSM decision (spec Session
2026-11-26, FR-070 to FR-076, SC-019, SC-020). Order: B, then US0 leftovers, then C.

**Independent Test**: quickstart V32–V34; F6 again with the new delivery report.

### B: seq gaps are not losses (contract #29), blocking the KPIs

- [X] T106 [P] **Done 2026-11-26**: migration ran on the stack's database (CHECK has `seq_gap`, keeps `sequence_gap`). Add `AuditEvent.SEQ_GAP = "seq_gap"` to `ingestor/storage/base.py` (keep `SEQUENCE_GAP` for stored history) and `ingestor/migrations/versions/0003_seq_gap_audit.py`, which recreates the `audit_logs.event_type` CHECK with every `AuditEvent` value (data-model.md §7 `AuditEvent.event_type`) (FR-070).
- [X] T107 **Done 2026-11-26**: details `previous_seq`, `received_seq`, `expected_seq`, `skipped_count`, `epoch`, `seq_gap_id`. In `ingestor/worker.py`, a gap becomes an INFO `seq_gap` audit with `previous_seq`, `received_seq`, `skipped_count`; the gap row is still stored (`missing_data_events`, documented as "seq gaps", data-model.md §7 `SeqGapEvent`); `memory.py`/`postgres.py` link it to the `seq_gap` audit (`details.seq_gap_id`); no "missing"/"lost" in any message text (FR-070).
- [X] T108 **Done 2026-11-26**: history read from `since` without an upper bound on arrival, so held frames count in their own cycle. Create `ingestor/analytics/cycles.py` (`location_cycles(rows, since, until, interval_s)`, data-model.md §7 `LocationCycles`) and rewrite `report delivery` in `ingestor/report.py`: per node LOCATION messages, cycles received ÷ expected, rate, `seq_gap` skipped total, uncountable; `--interval-s` (config `LOCATION_INTERVAL_S`, default 60); the header names it the reporting rate at HQ and points to `tools/kpi/link_report.py` as the official field-test PDR (FR-071).
- [X] T109 [P] **Done 2026-11-26**: stack 181 passed (both back ends); dummy demo 33/33; new `test_cycles.py` (8), per-`heard_by` and hold/burst tests. Tests on both back ends: `ingestor/tests/test_worker.py`, `test_sequence.py`, `test_tags.py` (one count per TAG_REPORT `seq_num` per `heard_by`), `test_repository_contract.py`, `test_report.py`, new `test_cycles.py` (late frames, burst after an outage with old timestamps, repeats, interval slots) and a migration check; `simulator/test_phase_b_dummy.py` cases for `seq_gap` and the new report (FR-070, FR-071, FR-074, SC-019).
- [X] T110 [P] **Done 2026-11-26**: the simulation's tile keeps a true (simulated) delivery under its own label `console.sim.kpi.pdr`. Docs: `ingestor/README.md`; spec 005 `data-model.md §6/§7`, `contracts/kpi-topic.md` (reporting rate instead of a seq-gap ratio), research R18; notes in the US0 validation records and the bench runbook (official PDR = `link_report.py`); the console's KPI tile (`ha/www/solaris/console/ha-source.js`) reads `reporting_rate_pct`, `cycles_received`/`cycles_expected` and the translations follow (kpi-topic.md); proposed wording for spec 003 (US2, FR-013–FR-016, SC-010) and spec 004 (KPI "Node position delivery") in `research.md` R18 for their owners (those folders are not edited here).

### US0 leftovers (deadline Thu 2026-11-26)

- [X] T111 [US0] **Done 2026-11-26**: broker restarted on `acl`; `map_demo.py --tags 3` stored by the data service (tag topic allowed for `publisher`, read by `homeassistant`). #24 is merged: copy the tag lines of `docker/mosquitto/config/acl.proposed` into the default `acl` (T073's step for tags) and switch `docker/.env.example` back to `MOSQUITTO_ACL=acl`.
- [X] T112 [P] [US0] **Done 2026-11-26; updated 2026-11-25 (T130)**. Field-test profile: `report_interval_s: 30` in `ha/www/solaris/console/profiles/field-test.json` (updated from 60 to 30 for `edge_demo` PR #36; 60 s kept as the 4-node alternative); HaSource uses it for node and tag staleness (75 s = 2.5 × 30 s) when set (FR-073).
- [X] T113 [P] [US0] **Done 2026-11-26**: catalog regenerated; the design simulation shows temperature, humidity, pressure and illuminance (lx) on a weather station. Sensor keys follow the binary list (FR-072): `ha/dashboards/console.yaml` (`air_temp` → `temperature`, `rh` → `humidity`, `illuminance` in lx, `voltage`), the console translations, `data-model.md §5` (with `INT32_MIN` → null and the v0.2 proposals marked); regenerate the catalog.
- [X] T114 [P] [US0] **Done 2026-11-26** (with B): `test_held_frames_arrive_late_in_order_without_alarm`, `test_burst_after_an_outage_and_a_lost_hold_is_only_info`; console log (80 rows) and packet cap (60) unchanged. Gateway hold/outbox: an ingestor test for a held batch and an outage burst in order (no `seq_gap`, latency from `gw_received_at`, cycles by timestamp); the console log cap and packet cap checked; findings in research R18 (FR-074).
- [X] T115 [US0] **Done 2026-11-26**: also `docker/README.md`, `simulator/README.md`, `map_demo.py` say the tag topic is in `acl`. Quickstart "before leaving": set the field-test profile, the area file, and the HA interval helper of the field-test kind to 1 min; bench runbook KPI rows (`link_report.py` for PDR and range, `report delivery` for the reporting rate).
- [X] T129 [US0] **Done 2026-11-25**: contract #24 alignment for tags (`data-model.md §10 TagSighting.timestamp_source`): migration `0005_tag_timestamp_source`, repository/worker storage and `clock_unsynchronized`/`clock_resynchronized` tracking on `heard_by`, `report tags` `timestamp_source` column, HA `solaris_tag_ingest` validation + `timestamp_source` attribute + newest-timestamp guard when older sightings arrive with `retain=false`, Field Console `timeSource`, and `simulator/map_demo.py` `ibeacon_tag_id` (`major << 16 | minor`, `--tag-major`) and `retain=false` older sightings (FR-040, FR-041, FR-046).
- [X] T130 [US0] **Done 2026-11-25**: single 30 s report interval config (`LOCATION_INTERVAL_S=30` in `ingestor/config.py`, `docker/docker-compose.yml` for both `data-ingestor` and `data-kpi`, and `docker/.env.example`; `report_interval_s: 30` in `field-test.json`, stale = 75 s = 2.5 intervals) (FR-071, FR-073).

### C: OpenStreetMap online, OSM data offline

- [X] T116 [US9] **Done 2026-11-26**: OpenStreetMap is active from HA (200 with Referer, real tiles); Esri World Street Map stays the fallback; `?v=11`. Map layer: OSM standard tiles (`tile.openstreetmap.org`, max zoom 19, "© OpenStreetMap contributors", `referrerPolicy`), Esri World Street Map as the fallback when the two-tile check fails; the active provider named in the Map button's tooltip; default base Fields → Map → Satellite → plain; no prefetch (FR-075).
- [X] T117 [US9] **Done 2026-11-26**: one combined Overpass query, backoff on busy answers, 60 s timeout per mirror (public Overpass was at capacity during the run). Live area fetch: `ha/www/solaris/console/osm-area.js` (the Overpass queries, classes and simplification of `fetch_osm_area.py`, in JS) and `console/area-store.js` (IndexedDB); fetched when online, no area file matches and the profile allows it; drawn as Fields; "Save area for offline" downloads the area file; the field-test profile never fetches (FR-076).
- [X] T118 [P] [US9] **Done 2026-11-26**: `ha/tests` 63 passed (`test_console_osm_area.py`: conversion = Python, rounding, combined query, backoff, timeout). Tests: every tile layer has `referrerPolicy` and an attribution (replaces the test that forbade OSM); `osm-area.js` conversion matches `fetch_osm_area.convert` on the same fixture (Node); profile rules (SC-020).
- [X] T119 [US9] **Done 2026-11-26**: `docs/validation/2026-11-26-console-osm.md` (2 screenshots, 234 KB); V34's Overpass answer recorded with Python because the public servers were at capacity. Validation in HA (light and dark; Ariel and a spot with no area file; field-test profile): which Map provider is active, live fetch and reload offline, 0 outside requests in the field-test profile; `docs/validation/2026-11-26-console-osm.md`; quickstart V32–V34 (SC-020).

**Checkpoint**: V32–V34 and F6 pass; ingestor tests on both back ends, `ha/tests`, the dummy demo
and `validate_examples.py` pass.

---

## Phase 12a: User Story 11 – Node sensors in HA for Sunday's demo (P1, deadline Sat 2026-11-28)

**Goal**: every on-board sensor of the `edge_demo` build shown in HA and in the Field Console
(spec US11, FR-082 to FR-087, SC-022). **Independent Test**: quickstart V35–V37.

- [X] T121 [US11] Contract PR #37 (`contract/mqtt-v0.1-sensors`) **merged into `main` (2026-11-26)**: §3.6 `sensors` (`readings[]`, registry names/units incl. #38 `°C`/`µT`, `null` = failed read), schema, validator, examples (`18 valid, 25 invalid, 5 doc examples -> OK`).
- [X] T122 [P] [US11] Promoted `solaris/nodes/+/sensors` and `datapublisher`/`solaris/data/#` from `acl.proposed` into default `docker/mosquitto/config/acl`; `MOSQUITTO_ACL=acl` active.
- [X] T123 [US11] Ingestor: `SensorsMessage` in `ingestor/models/telemetry.py`; `SensorReading` and `IngestResult.readings` in `ingestor/storage/base.py`; migration `0004_sensor_readings` (data-model.md §12 `SensorReading.device_id`, `.timestamp`, `.received_at`, `.gw_received_at`, `.seq_num`, `.sensor_id`, `.name`, `.unit`, `.value`); `memory.py`/`postgres.py` save and `sensor_readings(since, until, device_id, latest)`; worker stores one row per reading (FR-082). Done; migration applied on the stack (0003 -> 0004).
- [X] T124 [US11] `report sensors` (`--device`, `--latest`, CSV) in `ingestor/report.py`; tests on both back ends (`ingestor/tests/test_sensors.py`) (FR-083, FR-087). Done: 213 passed in the stack.
- [X] T125 [US11] HA: `solaris_ingest` takes `solaris/nodes/+/sensors` (contract checks), registers new `<name>_<sensor_id>` keys through one script `solaris_publish_sensor_discovery` with the mapping `&solaris_sensor_classes` and the diagnostic ids (data-model.md §12), adds them to `NodeRecord.readings`; `solaris_remove_node` clears them; `ha/tests` check the mapping and the removal (FR-084). Done: `ha/tests/test_sensors_ha.py`; V35 live.
- [X] T126 [US11] Field Console: HaSource readings with sparklines (HA history over the last hours, then live state changes), all 20 `edge_demo` channels ordered by `sensor_id` with 4 visible states (`value`, `failed`, `stale`, `never`) and `20/20` counter; no per-type code (FR-085, FT-01 F03). Done: panel `?v=14`.
- [X] T127 [P] [US11] Simulator: `map_demo.py --sensors` publishes the 20 `edge_demo` readings per node every `--interval` (slow random walks, the tilt failing), validated by the shared contract validator (FR-086). Done.
- [X] T128 [US11] Validation V35–V37 on the stack (`docs/validation/2026-11-27-node-sensors.md`) and 10-minute end-to-end Gateway validation with Yair's merged PRs #39/#40/#41 (`docs/validation/2026-11-26-e2e-gateway.md`; FR-005/FR-007 and SCRUM-34 no longer block). Done: PASS.

### Phase 12b: FT-01 v1.2 Field-Test HQ Readiness (2026-11-26)

- [X] T131 [US0] **Done 2026-11-26**: Offline detection in seconds (`input_number.solaris_report_interval_s`, default 30 s, min 10 s, step 5 s, 10 s sweep, migration `solaris_defaults_seeded_v3`) shared by HA and Field Console (`ha-source.js`) so both agree on stale (`75 s`) and offline (`90 s`) (FT-01 F06).
- [X] T132 [US0] **Done 2026-11-26**: Node link metrics (`RSSI`, `SNR`, `hops`, `seq_num`) published via `solaris/ha/nodes/<id>/link` as HA diagnostic sensors and shown with sparklines in Field Console device panel; `seq_gap` stays `INFO` only (FT-01 F02).
- [X] T133 [US11] **Done 2026-11-26**: 4 visible sensor states (`value`, `failed (null)`, `stale` with age via `in_last_frame`, `never received`) and `20/20` channel counter per node in Field Console (`?v=14`) (FT-01 F03).
- [X] T134 [US0] **Done 2026-11-26**: Exact unrounded lat/lon on node trackers with `fix_age_s` and `satellites` attributes displayed in Field Console (FT-01 F04, §6).
- [X] T135 [US0] **Done 2026-11-26**: Clean start helper `simulator/tools/clean_for_field.py` (process check, retained `solaris/#` & discovery clear, HA tidy, session start marker) and software versions reporter `simulator/tools/hq_versions.py` (FT-01 §6, §8).
- [X] T136 [US0] **Done 2026-11-26**: Evidence exporter `python -m ingestor.report export --since ... --until ... --out <dir>` writing per-kind CSVs + `summary.json`/`summary.txt` (incl. `20/20` channels and `offline_periods`) with unit tests (FT-01 §8).
- [X] T137 [US9] **Done 2026-11-26**: Automatic online/offline map in `field-console.js` (1-tile online probe every 60 s, `Online map`/`Offline map`/`No map data` badge, Overpass background fetch `2–15 km` with ≥ 60 s cooldown, `Prepare map for site`, `My location` click-only, `Set Gateway`, and `50 m – 1 km` Gateway distance rings ON by default when offline) + `ha/tests` coverage (`71 passed`).
- [X] T138 [US0] **Done 2026-11-26**: Field-day material (`docs/field-test/hq-runbook.md`, `docs/field-test/hq-results-template.md`) and 10-minute E2E Gateway validation (`docs/validation/2026-11-26-e2e-gateway.md` with light + dark screenshots).
- [X] T139 [US0] **Done 2026-11-27** (#47 review 1–3, Yair): `docs/field-test/hq-runbook.md` §2 step 3 runs the Gateway on the HQ laptop (board B on USB, no `--host`): `pip install -r gateway/requirements.txt`, `SOLARIS_MQTT_USER`/`SOLARIS_MQTT_PASSWORD` set first. Missing heartbeats in the 11-26 e2e run (f0000002 17 vs 21): not in the ingestor (no stored, duplicate or rejected row; replay key includes `device_id`; a replay of the same stream through `gateway/translate.py` and the Handler stores 21/21, and the live `fake_nodes.py` run 2026-11-27 stored 24/24); regression test `test_same_seq_and_time_on_two_nodes_both_stored` (both back ends). Constitution v2.0.4: Gateway & Security owns `gateway/`.
- [ ] T140 After the demo (#47 review 4): move `solaris/data/network/stats` (contracts/kpi-topic.md) into `contracts/mqtt-v0.1.md` in a contracts-only PR with all reviewers (part of T039); until then the topic stays a proposal with its ACL line.

**Checkpoint**: #37/#38/#39/#40/#41 merged on `main`; default `acl` active; 10-minute E2E Gateway validation (F01–F06, 50 tags, 20/20 channels) PASS.

---

## Phase 12: User Story 10 – Full telemetry v0.2 (P3, specification only)

**Goal**: everything the board measures, over LoRa, cellular or satellite (spec US10, FR-077 to
FR-081, SC-021). Not for the field test. **No implementation task until Q10-1 to Q10-4 are answered
and contract v0.2 is agreed by its reviewers** (constitution I, FR-081).

- [ ] T120 [US10] Collect the answers to Q10-1 (rates and energy), Q10-2 (satellite subset), Q10-3 (transport field) and Q10-4 (boards) from their owners; record them in the spec's Clarifications; then run `/speckit-plan` and `/speckit-tasks` for US10 and prepare the contract v0.2 proposal as a separate `contracts/`-only PR.

---

## Dependencies & Execution Order

- **US0 (T001–T019)**: first, independent of every other phase. T001 → T002–T005 → T006 (PR ready
  by Wed). T004 before T011 (the worker imports the validator). T007 → T008, T009 → T010; T011 →
  T012; T013 after T008. T014 before T015–T017. T019 needs the hardware (Fri 27).

- **Setup (T020–T024)**: T024 must finish before T040, and its result can change T028 and T040.
- **Foundational (T025–T035)**:
  - T025 → T026 → T027 → T028 → T033;
  - T029 → T030, T031, T032;
  - T032 → T033;
  - T034 after T023 and T031.
- **US2 (T036–T038)**: after Phase 2.
- **US8 (T039–T042)**: after Phase 2. T039 can start at any time and gates every ⛔ task's move to the default ACL (T073).
- **US1 (T043–T052)**:
  - T043 → T044, T046;
  - T045 → T046 → T047, T048;
  - T049 and T050 need `acl.proposed` (T023);
  - T051 after T050;
  - T052 after T051.
- **US3 → US4**: T058 extends T055's sweep. US5 also extends it (T062).
- **US5, US6, US7**: each after Phase 2 and T057 (the `publish_extended.py` base); independent of each other.
- **US9 (T074–T083)**: after T019 passes (bench test). T074, T075, T076 in parallel → T077 →
  T078 → T080 → T082; T079 any time before T080; T081 after T076–T078; T083 last. KPI tiles fill
  once T050 exists; until then they show "–".
- **US9 generalized (T084–T090)**: after T078. T084 → T085; T086, T087, T088 in parallel with T085;
  T089 after T086–T088; T090 last. Built early with T074–T083 (Ron, 2026-11-24/25).
- **US11 (T121–T128, deadline Sat 28)**: T121 (contract) first, T122 and T127 in parallel; T123 → T124; T125 → T126; T128 last.
- **US10 (T120)**: specification only; waits for contract v0.2 (FR-081).
- **2026-11-26 inputs (T106–T119)**: B first (T106 → T107 → T108 → T109, T110 in parallel), then the
  US0 leftovers (T111–T115, before the deadline), then C (T116 → T117 → T118 → T119).
- **US9 device map (T095–T105)**: after T090. T095, T096, T100 in parallel → T097 → T098, T099 →
  T101 → T102 → T103 → T104 → T105.
- **Operator view (T091–T093)**: after T080 (the Field Console panel it makes the default page).
- **Polish**: T069 to T072 after the stories in scope. T073 only after the contracts PR merges.

### Parallel opportunities

- Setup: T020, T021 and T022 together.
- Phase 2: T030 and T035 alongside the package work.
- US1: T043 and T044 alongside T045 and T046; T047 once T046 exists.
- US3: T056 and T057 together.
- After Phase 2, US2, US8 and the data-service half of US1 (T043–T048) can proceed in parallel: different files (`ha/packages` vs `ingestor/`).

## Parallel example: User Story 1

```text
Task: "T043 late_count in ingestor/storage/base.py, memory.py, postgres.py"
Task: "T044 late_count cases in ingestor/tests/test_repository_contract.py"
Task: "T045 KPI settings in ingestor/config.py"
```

## Implementation strategy

0. **US0 now** (deadline Thu 2026-11-26): contract PR first, then ingestor and HA, then the
   simulated validation run. The rest of feature 005 waits until US0 is done.
1. **MVP = Phase 1–2 + US2 + US8.** It runs entirely on contract v0.1: kinds, per-kind
   staleness and offline, bilingual dashboards that fill themselves, and notifications through the group.
2. **US1** next: the data-service half now; HA's KPI sensors on `acl.proposed` until T039 merges.
3. **Open the contracts PR (T039) early**, so review runs while US1 and the extended stories are
   built and tested on the dev broker.
4. **US3 → US4 → US5 → US6 → US7**, each validated by its quickstart scenario.
4b. **US9 Field Console** once the bench test has passed: no contract dependency.
5. **T073** switches everything to the default ACL once the contracts are agreed.

## Notes

- Commit only when Ron asks. Never commit `docker/.env`, `.mqtt-credentials`, `.ha-token`, certs
  or the phone files in `docker/homeassistant/config/notify_members/`.
- Generated files (`ha/dashboards/generated/*`, `ha/packages/solaris_notify.yaml`) are always
  regenerated, never edited. `build.py --check` must pass before every commit that touches `ha/`.
