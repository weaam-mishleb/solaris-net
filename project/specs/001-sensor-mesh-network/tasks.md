---
description: "Task list for Solaris Net End-to-End Sensor Mesh Network"
---

# Tasks: Solaris Net End-to-End Sensor Mesh Network

**Input**: Design documents from `specs/001-sensor-mesh-network/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Included where the constitution requires them (Principle VI: protocol
encode/decode, gateway translation and buffering MUST have automated off-target tests;
Principle VII: hardware validation per phase). Other test tasks are HIL/validation steps
from [quickstart.md](quickstart.md).

**Organization**: Tasks are grouped by user story so each can be implemented and tested
independently. All paths are relative to `project/`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story the task belongs to (US1…US8)

---

## Phase 1: Setup (Shared Infrastructure) — SRS Phase A

**Purpose**: Repository layout, toolchains, and Phase A verifications that unblock design.

- [ ] T001 Create directory layout per plan.md (`firmware/`, `tools/`, `homeassistant/`, `docs/`) with README stubs in each
- [ ] T002 Create PlatformIO project with envs `edge`, `relay`, `gateway` (ESP32-S3, Arduino-ESP32 3.x) and `native` in firmware/platformio.ini, pinning MeshCore and RadioLib versions
- [ ] T003 [P] Create custom partition table with OTA A/B, NVS, encrypted-NVS keys and 1 MB LittleFS in firmware/partitions/solaris_8mb.csv
- [ ] T004 [P] Initialize Python 3.12 package with `paho-mqtt`, `influxdb-client`, `pytest` in tools/pyproject.toml
- [ ] T005 [P] Configure clang-format and ruff in firmware/.clang-format and tools/pyproject.toml
- [ ] T006 [P] Add CI workflow running `pio test -e native`, `pio run` for all envs, and `pytest` in .github/workflows/ci.yml
- [ ] T007 [P] Record Phase A verification of MeshCore datagram max payload size and crypto primitives (research R3/R7) in docs/hardware/meshcore-verification.md
- [ ] T008 [P] Record LoRa radio/antenna candidate comparison and regional band/duty-cycle limits for OD-1 in docs/hardware/radio-selection.md
- [ ] T009 [P] Create energy budget model (per-phase current × time → mWh/day, battery life) from research R12 in docs/energy-budget/model.md
- [ ] T010 [P] Create open-decision register OD-1..OD-7 with owner and target phase (constitution VIII) in docs/open-decisions.md

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Protocol, HAL, identity, config and mesh adapters shared by every story.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

### Protocol library (constitution V) — tests first

- [ ] T011 [P] Create golden test vectors (one per msg type, incl. auth-tagged COMMAND, max-size SENSOR_DATA, malformed cases) per contracts/binary-protocol.md in firmware/test/vectors/frames.json
- [ ] T012 [P] Write Unity tests for header encode/decode, TLV SensorRecord, length limits and rejection rules in firmware/test/test_native/test_protocol/test_frame.cpp
- [ ] T013 [P] Write Unity tests for replay window using data-model.md `Node.last_epoch` and `Node.last_seq` (strictly-greater acceptance, epoch rollover) in firmware/test/test_native/test_protocol/test_replay.cpp
- [ ] T014 [P] Write Unity tests for HKDF key derivation and 8-byte HMAC auth tag (valid, tampered, truncated) in firmware/test/test_native/test_protocol/test_auth.cpp
- [ ] T015 Implement frame header, message type enum and status/error/command codes per contracts/binary-protocol.md in firmware/lib/solaris_protocol/src/frame.h and frame.cpp
- [ ] T016 Implement SensorRecord TLV and sensor type registry (scale, unit, valid range per data-model.md `Sensor.sensor_type`, `Sensor.scale`, `Sensor.valid_min`, `Sensor.valid_max`) in firmware/lib/solaris_protocol/src/sensor_record.h and sensor_record.cpp
- [ ] T017 Implement replay window (data-model.md `Node.last_epoch`, `Node.last_seq`) in firmware/lib/solaris_protocol/src/replay_window.h and replay_window.cpp
- [ ] T018 Implement HKDF-SHA256 key derivation and HMAC auth tag with constant-time compare in firmware/lib/solaris_protocol/src/auth.h and auth.cpp
- [ ] T019 Implement Config TLV encode/decode with validation of data-model.md `NodeConfiguration.report_interval_s`, `NodeConfiguration.heartbeat_every_n`, `NodeConfiguration.low_batt_mv`, `NodeConfiguration.low_batt_interval_mult`, `NodeConfiguration.rx_window_ms`, `NodeConfiguration.retry_limit`, `NodeConfiguration.ttl_hops`, `NodeConfiguration.thresholds` in firmware/lib/solaris_protocol/src/config_tlv.h and config_tlv.cpp
- [ ] T020 [P] Write Unity tests for config TLV validation (each bound, unknown tag ignored, out-of-range → E_CFG_INVALID) in firmware/test/test_native/test_protocol/test_config.cpp
- [ ] T021 [P] Implement Python decoder mirror of Solaris Protocol v1 in tools/solaris_proto/frame.py
- [ ] T022 [P] Write pytest verifying Python decoder against firmware/test/vectors/frames.json in tools/tests/test_proto_vectors.py

### HAL and core managers (constitution III)

- [ ] T023 [P] Define HAL interfaces (I2C, ADC, GPIO power-gate, RTC memory, NVS, filesystem, clock) in firmware/lib/solaris_hal/src/hal.h
- [ ] T024 [P] Implement ESP32-S3 HAL (NVS encryption, RTC_DATA_ATTR store, ADC battery read) in firmware/lib/solaris_hal/src/esp32s3/
- [ ] T025 [P] Implement host fakes for HAL (in-memory NVS/FS/RTC) in firmware/lib/solaris_hal/src/fake/
- [ ] T026 Implement Device ID manager: Ed25519 identity generation, storage in encrypted NVS, `device_id` derivation per data-model.md `Node.device_id`, `Node.public_key` in firmware/lib/solaris_core/src/device_id.cpp
- [ ] T027 Implement Config manager (load/save/apply versioned config, keep previous on invalid; data-model.md `NodeConfiguration.config_version`) in firmware/lib/solaris_core/src/config_manager.cpp
- [ ] T028 Implement epoch/seq counter with NVS checkpoint every 64 messages and +64 jump on restore (research R3) in firmware/lib/solaris_core/src/sequence.cpp
- [ ] T029 [P] Write Unity tests for sequence checkpoint/restore monotonicity across simulated reboots in firmware/test/test_native/test_core/test_sequence.cpp
- [ ] T030 [P] Implement Diagnostics manager (reset reason, uptime, heap, fault flags → status bitfield) in firmware/lib/solaris_core/src/diagnostics.cpp
- [ ] T031 [P] Implement structured serial logger with secret redaction (FR-038) in firmware/lib/solaris_core/src/log.cpp

### Mesh adapters

- [ ] T032 Implement shared MeshCore adapter base (radio init from board config, datagram send/recv of Solaris frames, ACK/retry per `NodeConfiguration.retry_limit` and `NodeConfiguration.ack_policy` in data-model.md) in firmware/lib/solaris_mesh/src/solaris_mesh_base.cpp
- [ ] T033 [P] Create board/radio pin definitions for the selected ESP32-S3 + LoRa board in firmware/lib/solaris_hal/src/esp32s3/board_config.h
- [ ] T034 [P] Implement serial provisioning CLI (write gateway public key, region, board id) in tools/provision/__main__.py and firmware/lib/solaris_core/src/provisioning.cpp

**Checkpoint**: `pio test -e native` and `pytest` pass; all envs build.

---

## Phase 3: User Story 1 — See live sensor readings from a remote node (P1) 🎯 MVP

**Goal**: Edge → Relay → Gateway → MQTT → HA shows value, battery, RSSI/SNR, firmware,
last seen. (SRS phases B–E, minimal slice.)

**Independent Test**: quickstart V3 — Edge out of Gateway range via one Relay, readings
every interval for 24 h, PDR ≥ 95%.

### Tests for User Story 1

- [ ] T035 [P] [US1] Write Unity tests for gateway frame→JSON translation per contracts/mqtt-topics.md (`state`, `reading` payloads) in firmware/test/test_native/test_gateway/test_translate.cpp
- [ ] T036 [P] [US1] Write Unity tests for edge duty-cycle state machine (threshold crossing → priority 0, heartbeat every N, power-gating calls) using HAL fakes in firmware/test/test_native/test_edge/test_duty_cycle.cpp

### Implementation for User Story 1

- [ ] T037 [P] [US1] Implement sensor pipeline interfaces Driver → Acquisition → Processing/Validation (fault flag outside data-model.md `Sensor.valid_min`/`Sensor.valid_max`; INT32_MIN on read failure) in firmware/lib/solaris_sensors/src/pipeline.h and pipeline.cpp
- [ ] T038 [P] [US1] Implement pilot temperature/humidity driver (e.g., SHT4x) with power-gating in firmware/lib/solaris_sensors/src/drivers/sht4x.cpp
- [ ] T039 [US1] Implement Power manager: deep sleep, wake timer from data-model.md `NodeConfiguration.report_interval_s`, sensor rail gating, battery read in firmware/lib/solaris_core/src/power_manager.cpp
- [ ] T040 [US1] Implement EdgeMesh (allowPacketForward=false, learned path cached in RTC/NVS, flood fallback on direct failure) in firmware/lib/solaris_mesh/src/edge_mesh.cpp
- [ ] T041 [US1] Implement edge duty cycle (wake → health → read → thresholds → TX → RX window `NodeConfiguration.rx_window_ms` → sleep; heartbeat per `NodeConfiguration.heartbeat_every_n` in data-model.md) in firmware/src/edge/main.cpp
- [ ] T042 [US1] Implement time sync from ACK `gw_time` with RTC-timer offset (research R6) in firmware/lib/solaris_core/src/clock.cpp
- [ ] T043 [P] [US1] Build Relay firmware from MeshCore repeater with Solaris board config (Phase C baseline) in firmware/src/relay/main.cpp
- [ ] T044 [US1] Implement GatewayMesh: receive, validate (rules 1–5 in contracts/binary-protocol.md), attach `gw_rx_ts`, ACK with gw_time in firmware/lib/solaris_mesh/src/gateway_mesh.cpp
- [ ] T045 [US1] Implement Wi-Fi + MQTT client with LWT on `solaris/<gw>/status` in firmware/src/gateway/mqtt_bridge.cpp
- [ ] T046 [US1] Implement frame→JSON translation and publishing to `node/<node>/state`, `reading`, `availability` per contracts/mqtt-topics.md in firmware/src/gateway/translate.cpp
- [ ] T047 [US1] Implement HA MQTT Discovery publisher (device, per-sensor, battery, rssi, snr, hops, last_seen, fw) per contracts/mqtt-topics.md in firmware/src/gateway/discovery.cpp
- [ ] T048 [US1] Implement gateway main loop wiring mesh, bridge, discovery in firmware/src/gateway/main.cpp
- [ ] T049 [P] [US1] Create Overview and Node detail Lovelace views per contracts/home-assistant.md in homeassistant/dashboards/solaris.yaml
- [ ] T050 [US1] Implement KPI script for PDR and latency p95 from MQTT captures in tools/kpi/pdr_latency.py
- [ ] T051 [US1] Profile edge deep-sleep and duty-cycle current, update docs/energy-budget/model.md with measured values (constitution I/VII) in docs/validation/phaseB-power-profile.md
- [ ] T052 [US1] Run quickstart V3 (24 h, 2 hops) and record results in docs/validation/US1-multihop.md

**Checkpoint**: MVP — readings visible end-to-end; SC-001/SC-002 measured on bench.

---

## Phase 4: User Story 2 — Get alerted when something is wrong (P1)

**Goal**: Low battery, offline, out-of-bounds, hardware-fault alerts that clear on recovery.

**Independent Test**: quickstart V4 + V5 — inject each condition, exactly one alert each,
offline ≤ 3 missed intervals.

- [ ] T053 [P] [US2] Implement low-battery detection and adaptive interval (data-model.md `NodeConfiguration.low_batt_mv`, `NodeConfiguration.low_batt_interval_mult`; health reports continue) in firmware/lib/solaris_core/src/power_manager.cpp
- [ ] T054 [P] [US2] Emit ERROR(E_SENSOR_FAULT/E_HW_FAULT) and status bit0 from diagnostics on sensor/hardware fault in firmware/src/edge/main.cpp
- [ ] T055 [US2] Publish `node/<node>/event` for errors and threshold crossings and `problem` binary_sensor discovery in firmware/src/gateway/translate.cpp
- [ ] T056 [US2] Create alert automations (low_battery w/ 100 mV hysteresis, offline via last_seen × missed threshold, out_of_bounds using data-model.md `Sensor.alert_low`/`Sensor.alert_high`, hw_fault, gateway_offline) with resolve logic per contracts/home-assistant.md in homeassistant/packages/solaris.yaml
- [ ] T057 [US2] Add Alerts view (active + history) in homeassistant/dashboards/solaris.yaml
- [ ] T058 [US2] Run quickstart V4 and V5 and record alert latency in docs/validation/US2-alerts.md

**Checkpoint**: US1 + US2 = usable unattended monitoring.

---

## Phase 5: User Story 3 — Network keeps working when a relay fails (P2)

**Goal**: Automatic reroute and relay rejoin; TTL-bounded drops counted.

**Independent Test**: quickstart V6 — power off active relay, delivery resumes < 5 min.

- [ ] T059 [P] [US3] Write Unity test for edge path invalidation → flood fallback after `NodeConfiguration.retry_limit` failures (data-model.md) in firmware/test/test_native/test_edge/test_failover.cpp
- [ ] T060 [US3] Implement path invalidation and re-discovery on direct-route failure in firmware/lib/solaris_mesh/src/edge_mesh.cpp
- [ ] T061 [US3] Replace stock repeater with Solaris relay build: TTL enforcement (`NodeConfiguration.ttl_hops` in data-model.md), drop counters, auto-rejoin on boot in firmware/src/relay/main.cpp
- [ ] T062 [US3] Emit NETWORK_STATUS (hops, rssi, snr, neighbors, retries, drops) from relays and edges every N intervals in firmware/lib/solaris_mesh/src/solaris_mesh_base.cpp
- [ ] T063 [P] [US3] Implement recovery-time KPI script (gap from last delivery before failure to first after) in tools/kpi/recovery.py
- [ ] T064 [US3] Run quickstart V6 and range tests (SC-004) and record in docs/validation/US3-failover-range.md

---

## Phase 6: User Story 4 — No data lost during upstream outage (P2)

**Goal**: Persistent ordered buffer on Gateway, flushed with original timestamps;
timestamp-correct history in InfluxDB.

**Independent Test**: quickstart V7 — 1 h broker outage + gateway power cycle, all readings
present in order with original timestamps.

### Tests for User Story 4

- [ ] T065 [P] [US4] Write Unity tests for ring buffer: append, ordered flush, survive reopen, priority-segment retention and oldest-routine eviction (data-model.md `GatewayBufferEntry.priority_segment`, `GatewayBufferEntry.published`) using FS fake in firmware/test/test_native/test_gateway/test_buffer.cpp
- [ ] T066 [P] [US4] Write pytest for ingest: original `node_ts` written, `buffered` flag kept, gap detection by `Reading.epoch`/`Reading.seq` (data-model.md) in tools/tests/test_ingest.py

### Implementation for User Story 4

- [ ] T067 [US4] Implement LittleFS ring buffer with alert/routine segments and `buffer_dropped` counter in firmware/src/gateway/buffer.cpp
- [ ] T068 [US4] Route publishes through buffer: enqueue when broker down, advance on PUBACK (QoS 1), set `buffered:true`, update `state` only if newer in firmware/src/gateway/mqtt_bridge.cpp
- [ ] T069 [US4] Implement solaris-ingest service: subscribe `reading`, normalize units, write InfluxDB with `node_ts` (data-model.md `Reading.node_ts`, `Reading.gw_rx_ts`, `Reading.valid`, `Reading.buffered`), detect gaps in tools/solaris_ingest/service.py
- [ ] T070 [P] [US4] Add ingest run config/container (env vars for broker, InfluxDB) in tools/solaris_ingest/Dockerfile
- [ ] T071 [US4] Add History view embedding Grafana panels from InfluxDB in homeassistant/dashboards/solaris.yaml
- [ ] T072 [US4] Add `buffer_drop` alert automation in homeassistant/packages/solaris.yaml
- [ ] T073 [US4] Run quickstart V7 (and a 24 h outage for SC-007) and record in docs/validation/US4-outage.md

---

## Phase 7: User Story 5 — Securely add, replace, and identify nodes (P2)

**Goal**: Controlled onboarding, unauthorized/replay rejection, node replacement.

**Independent Test**: quickstart V1, V2, V9, V13.

### Tests for User Story 5

- [ ] T074 [P] [US5] Write Unity tests for allowlist state machine (data-model.md `Node.approval_state` transitions PENDING→APPROVED/REJECTED, APPROVED→REVOKED/RETIRED) and `device_id` collision rejection in firmware/test/test_native/test_gateway/test_allowlist.cpp

### Implementation for User Story 5

- [ ] T075 [US5] Implement allowlist store in NVS (data-model.md `Node.public_key`, `Node.approval_state`, `Node.name`, `Node.group_id`, `Node.replaced_by`) in firmware/src/gateway/allowlist.cpp
- [ ] T076 [US5] Enforce validation rules 2–4 (approved sender, replay, auth) in GatewayMesh and publish `solaris/<gw>/security` + `rx_rejected{…}` counters in firmware/lib/solaris_mesh/src/gateway_mesh.cpp
- [ ] T077 [US5] Implement edge onboarding: advert + DEVICE_STATUS(state=onboarding) until welcome CONFIG_UPDATE received in firmware/src/edge/main.cpp
- [ ] T078 [US5] Implement `pending/<node>` publishing and `admin/approve|reject|revoke|replace` handlers (replace copies name/group/config) per contracts/mqtt-topics.md in firmware/src/gateway/admin.cpp
- [ ] T079 [US5] Implement IDENTIFY command handling (LED blink) on edge in firmware/src/edge/commands.cpp
- [ ] T080 [P] [US5] Create Fleet view pending list with approve/reject and replace wizard scripts in homeassistant/dashboards/solaris.yaml and homeassistant/packages/solaris.yaml
- [ ] T081 [P] [US5] Write audit log writer for approve/reject/revoke/replace/security_reject (data-model.md `AuditEvent.action`) in tools/solaris_ingest/audit.py
- [ ] T082 [P] [US5] Implement replay/forgery injector tool in tools/replay/__main__.py
- [ ] T083 [US5] Enable NVS encryption (and flash encryption in development mode) and document reflash procedure in docs/hardware/secure-storage.md
- [ ] T084 [US5] Run quickstart V1, V2, V9, V13 and record in docs/validation/US5-onboarding-security.md

---

## Phase 8: User Story 6 — Remotely configure and command nodes (P3)

**Goal**: Queued, authenticated commands/config delivered in wake window; status in HA.

**Independent Test**: quickstart V8 + V10.

### Tests for User Story 6

- [ ] T085 [P] [US6] Write Unity tests for command queue state machine (data-model.md `Command.status` QUEUED→DELIVERED→APPLIED/FAILED, EXPIRED at `Command.expires_at`; group fan-out by `Command.target`) in firmware/test/test_native/test_gateway/test_cmd_queue.cpp

### Implementation for User Story 6

- [ ] T086 [US6] Implement persistent command queue with expiry and `gw_seq` (data-model.md `Command.cmd_id`, `Command.gw_seq`, `Command.expires_at`) in firmware/src/gateway/cmd_queue.cpp
- [ ] T087 [US6] Piggyback queued COMMAND/CONFIG_UPDATE (auth-tagged) on ACKs to waking nodes in firmware/lib/solaris_mesh/src/gateway_mesh.cpp
- [ ] T088 [US6] Handle CONFIG_UPDATE and COMMAND on edge: verify auth tag + gw_seq, apply or reply E_CFG_INVALID/E_AUTH_FAIL, ACK result in firmware/src/edge/commands.cpp
- [ ] T089 [US6] Implement `node/<node>/config/set`, `group/<group>/config/set`, `node/<node>/cmd` handlers and `cmd/<id>/result` publishing in firmware/src/gateway/admin.cpp
- [ ] T090 [P] [US6] Add HA `number`/`button` discovery entities and interval/threshold scripts with pending/applied status per contracts/home-assistant.md in firmware/src/gateway/discovery.cpp and homeassistant/packages/solaris.yaml
- [ ] T091 [US6] Run quickstart V8 and V10 and record in docs/validation/US6-remote-config.md

---

## Phase 9: User Story 7 — Monitor network and gateway health (P3)

**Goal**: Gateway diagnostics and per-node link quality visible in HA.

**Independent Test**: Network view shows all diagnostics fields, updating ≤ every interval.

- [ ] T092 [P] [US7] Implement gateway diagnostics collection and 60 s publish (data-model.md `GatewayDiagnostics` fields) in firmware/src/gateway/diagnostics_pub.cpp
- [ ] T093 [P] [US7] Implement HTTP `/health` and `/metrics` endpoints in firmware/src/gateway/http_health.cpp
- [ ] T094 [US7] Publish NETWORK_STATUS to `node/<node>/network` and add hops/rssi/snr history entities in firmware/src/gateway/translate.cpp
- [ ] T095 [US7] Create Network view (gateway counters, active nodes, buffer %, link table) in homeassistant/dashboards/solaris.yaml

---

## Phase 10: User Story 8 — Firmware updates and configuration backup (P3)

**Goal**: Fleet version tracking, safe OTA with rollback, backup/restore.

**Independent Test**: quickstart V12 + V14.

- [ ] T096 [US8] Implement OTA manager with A/B partitions, image hash check and rollback on failed boot in firmware/lib/solaris_core/src/ota_manager.cpp
- [ ] T097 [US8] Implement OTA_BEGIN command path (Wi-Fi-assisted download for relays/gateway; mesh-chunked transfer evaluated and documented for edges) in firmware/src/edge/commands.cpp and docs/hardware/ota-strategy.md
- [ ] T098 [P] [US8] Implement `admin/backup` and `admin/restore` handlers (names, groups, configs) in firmware/src/gateway/admin.cpp
- [ ] T099 [P] [US8] Add Fleet firmware table (outdated highlighted, data-model.md `Node.fw_version`) and backup/restore scripts in homeassistant/dashboards/solaris.yaml and homeassistant/packages/solaris.yaml
- [ ] T100 [US8] Run quickstart V12 and V14 and record in docs/validation/US8-ota-backup.md

---

## Phase 11: Polish & Cross-Cutting Concerns — SRS Phase F

- [ ] T101 [P] Write operator guide (install, onboarding, alerts, maintenance) in docs/operator-guide.md
- [ ] T102 [P] Write deployment/enclosure and antenna installation notes in docs/hardware/deployment.md
- [ ] T103 Scale test with ≥ 50 nodes (real + simulated senders) and 4 hops; record SC-003 in docs/validation/scale-test.md
- [ ] T104 Security review against FR-033..FR-038 (secrets in logs/MQTT, ACLs on admin topics, key storage) in docs/validation/security-review.md
- [ ] T105 Run 30-day field pilot; compute PDR, latency, recovery, mWh/day, data integrity (SC-011) in docs/validation/field-pilot.md
- [ ] T106 Close or update open decisions with measured evidence and update ../docs/SRS.md and docs/open-decisions.md
- [ ] T107 Run full quickstart.md validation V1–V14 and attach results

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)** → **Foundational (Phase 2)** → user stories → **Polish (Phase 11)**.
- T007/T008 (Phase A verifications) should complete before T015 freezes the frame size
  limit and before T033 board config.

### User Story Dependencies

- **US1 (P1)**: after Foundational. Base for all end-to-end tests.
- **US2 (P1)**: after Foundational; needs US1 gateway translation (T046) to observe alerts.
- **US3 (P2)**: after US1 (needs edge + relay builds).
- **US4 (P2)**: after US1 gateway bridge (T045/T046). Independent of US2/US3.
- **US5 (P2)**: after Foundational; integrates into US1 gateway mesh. During US1 the gateway
  runs with a temporary "accept all approved-by-config" allowlist.
- **US6 (P3)**: after US1; uses US5 auth keys (T018 already foundational).
- **US7 (P3)**: after US1 (and T062 from US3 for NETWORK_STATUS).
- **US8 (P3)**: after US6 (OTA_BEGIN is a command).

### Within Each User Story

- Tests before implementation; libraries before firmware `main`; firmware before HA YAML;
  HIL validation record last.

### Parallel Opportunities

- Phase 1: T003–T010 in parallel.
- Phase 2: T011–T014, T020–T025, T029–T031, T033–T034 in parallel.
- After US1: US2, US4, US5 can proceed in parallel by different team members
  (firmware-edge, gateway, HA/tools).

---

## Parallel Example: User Story 1

```text
Task: "T035 Unity tests for gateway translation in firmware/test/test_native/test_gateway/test_translate.cpp"
Task: "T036 Unity tests for edge duty cycle in firmware/test/test_native/test_edge/test_duty_cycle.cpp"
Task: "T037 Sensor pipeline in firmware/lib/solaris_sensors/src/pipeline.cpp"
Task: "T038 SHT4x driver in firmware/lib/solaris_sensors/src/drivers/sht4x.cpp"
Task: "T043 Relay firmware in firmware/src/relay/main.cpp"
Task: "T049 Overview/Node views in homeassistant/dashboards/solaris.yaml"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1 Setup (incl. Phase A verifications).
2. Phase 2 Foundational.
3. Phase 3 US1 → **STOP and VALIDATE** with quickstart V3 and power profile (T051).

### Incremental Delivery (aligned to SRS phases)

1. US1 (Phases B–E slice) → demo.
2. US2 alerts → unattended monitoring.
3. US3 failover + US4 outage buffer + US5 security → robust pilot candidate.
4. US6/US7/US8 → operations features.
5. Phase 11 → field pilot (Phase F).

### Parallel Team Strategy (5 members)

- Edge firmware & power (US1 edge, US2, US3 edge side)
- Mesh & relay (US1 relay, US3)
- Gateway (US1 gateway, US4, US5, US6)
- Home Assistant & data (dashboards, alerts, ingest, KPI tools)
- Hardware & validation (Phase A, power profiling, range, field pilot)

---

## Notes

- [P] tasks = different files, no dependencies on incomplete tasks.
- Every HIL validation task attaches raw data (constitution VI).
- Commit after each task or logical group; stop at checkpoints to validate stories.
