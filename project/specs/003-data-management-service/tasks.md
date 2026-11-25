---

description: "Task list for feature 003: Phase B – Extensible Data Management Service"
---

# Tasks: Phase B – Extensible Data Management Service

**Input**: Design documents from `specs/003-data-management-service/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/](contracts/), [quickstart.md](quickstart.md)

**Tests**: Requested. The spec requires a storage behaviour suite run against both back ends
(FR-027, SC-008), and the plan defines `ingestor/tests/` (R16). Write each story's tests first and
check they fail before implementing.

**Organization**: Tasks are grouped by user story so each story can be built and tested on its
own.

**Status 2026-11-24**: the feature work up to here was merged into `main` as **PR #20**; the contract wording (T085) is **PR #21**, open for review.

**Revision 2026-11-23** (spec decisions D1–D3, Yair's review): finished tasks keep their IDs and
`[X]`. The former v0.2 tasks T035–T038, T057 and T067 are rewritten in place for D1. The new work
for D2/D3 and Yair's answers A1–A4 is Phase 11 (T070–T086; T085 runs first). Superseded behaviour inside finished tasks (the old `seq_num`
reset rule of T023/T024/T026/T027, the "+1 per message" simulator numbering of T056) is replaced
by Phase 11, not by reopening them.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: the user story from spec.md (US1–US7)
- All paths are relative to `project/`. "DM §n" means [data-model.md](data-model.md) section n.

## Gates (from the plan's Constitution Check)

- **Constitution IV**: done. Constitution v2.0.2 (2026-11-23) lists `ingestor/` under Ron.
- **No contract v0.2 (D1)**: `gw_received_at` and `timestamp_source` are already in contract v0.1
  §5.5, so nothing in the ingestor waits for a sign-off.
- **Contract reviewers** (constitution I): T035, T036 and T085 edit the jointly owned
  `contracts/`. Each is prepared as a change and merged only after the reviewers agree (who exactly
  is settled in T067). T085 must be **opened** before T072; ingestor tasks never wait for a merge,
  except T040 (needs T035).

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: the `ingestor/` package skeleton, pins and container build.

- [X] T001 Create the package skeleton from the plan's Source Code tree: `ingestor/__init__.py`, `ingestor/models/__init__.py`, `ingestor/analytics/__init__.py`, `ingestor/storage/__init__.py`, `ingestor/tests/__init__.py` (empty files)
- [X] T002 [P] Write `ingestor/requirements.txt` with the exact pins from research R1: SQLAlchemy==2.0.58, alembic==1.20.1, psycopg[binary]==3.3.9, pydantic==2.14.4, numpy==2.5.5, pytest==9.2.0, paho-mqtt==2.1.0, jsonschema==4.25.1 (same pins as `contracts/requirements.txt` and `simulator/requirements.txt`)
- [X] T003 [P] Implement `ingestor/config.py`: one frozen `Settings` read from the environment (`MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASS`, `DATABASE_URL`, `TEST_DATABASE_URL`, `LOG_LEVEL`) plus the constants `WINDOW_SIZE=50`, `MIN_SAMPLES=10`, `Z_THRESHOLD=2.5`, `RESET_THRESHOLD=1000`, `QUEUE_MAX=10_000`, `HEALTH_FILE="/tmp/ingestor-alive"`, and `make_repository(url)`, the only place that picks a concrete repository (research R2)
- [X] T004 [P] Write `ingestor/Dockerfile` (`FROM python:3.12.16-slim-trixie@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b`, build context `project/`, copies `contracts/` and `ingestor/`, installs `ingestor/requirements.txt`, non-root user, `ENTRYPOINT ["ingestor/entrypoint.sh"]`) and `ingestor/Dockerfile.dockerignore` (excludes `.venv/`, `**/__pycache__`, `docker/homeassistant/`, `docker/mosquitto/`, `specs/`, `.env*`, `.git/`)
- [X] T005 [P] Write `ingestor/entrypoint.sh` (`set -eu`; `alembic -c ingestor/alembic.ini upgrade head`; `exec python -m ingestor.worker`), with LF line endings (add `ingestor/entrypoint.sh text eol=lf` to `.gitattributes` if one exists, otherwise create `.gitattributes` with that line)
- [X] T006 [P] Add `POSTGRES_PASSWORD=change-me`, `MQTT_OBSERVER_PASSWORD=change-me` and `# POSTGRES_PORT=5432` with comments to `docker/.env.example` (placeholders only, never real values)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: the storage boundary, the schema, both repositories, and the two new Compose
services. Every story depends on these.

**⚠️ CRITICAL**: no user story work can begin until this phase is complete.

- [X] T007 Implement `ingestor/storage/base.py`: the `AuditEvent` enum (the 11 values of the DM §4 audit catalogue), `Severity` enum, `MISSING` sentinel, frozen dataclasses `TelemetryRow`, `AuditEntry`, `MissingDataEvent`, `NodeState`, `ReplayKey`, `IngestResult`, `DeliveryCounts` (fields per DM §7), the exceptions `StorageError` and `StorageUnavailable`, and the abstract `TelemetryRepository` with every method of [contracts/repository.md](contracts/repository.md). No SQLAlchemy import
- [X] T008 Write the core of the repository contract suite in `ingestor/tests/conftest.py` and `ingestor/tests/test_repository_contract.py`: a `repo` fixture with `params=["memory", "postgres"]` (postgres skipped with a reason when `TEST_DATABASE_URL` is unset; once per session it runs `DROP SCHEMA public CASCADE; CREATE SCHEMA public` and `alembic upgrade head`), a `device_id` fixture with a uuid suffix, and tests for rules 1–5 of contracts/repository.md: atomic `save`, replay-safe insert (`seq_num` None matches None), UTC in/out, `get_node_state`, `records` window `[since, until)`, `audit_entries` and `missing_events` ordering. Tests must fail now
- [X] T009 Implement `ingestor/storage/memory.py`: `InMemoryTelemetryRepository` with lists and dicts, deep-copying on save so a failed save stores nothing (rule 1), until T008's memory parametrization passes
- [X] T010 [P] Write `ingestor/alembic.ini` (`script_location = ingestor/migrations`), `ingestor/migrations/env.py` (URL from `DATABASE_URL`, or the `-x url=` override used by the test fixture; `target_metadata = None`) and `ingestor/migrations/script.py.mako`
- [X] T011 Write the migration `ingestor/migrations/versions/0001_initial.py` creating the 4 tables exactly as specified, with every column's type, nullability, default and `CHECK` taken from: DM §3 `telemetry_records.id`, `.device_id`, `.msg_type`, `.timestamp`, `.received_at`, `.gw_received_at`, `.timestamp_source`, `.seq_num`, `.latency_sec`, `.location_age_sec`, `.voltage`, `.percentage`, `.lat`, `.lon`, `.extra_data`; DM §4 `audit_logs.id`, `.event_type`, `.device_id`, `.occurred_at`, `.severity`, `.details`, `.recorded_at`; DM §5 `missing_data_events.id`, `.device_id`, `.detected_at`, `.expected_seq`, `.received_seq`, `.missing_count`, `.audit_id`; DM §6 `node_state.device_id`, `.first_seen`, `.last_seq`, `.last_seq_at`, `.last_time_source`, `.last_online_state`, `.updated_at`. Add the DM §3/§4/§5 indexes (the replay key `UNIQUE NULLS NOT DISTINCT`, the GIN `jsonb_ops` index on `extra_data`), build the `audit_logs.event_type` CHECK list from `AuditEvent` in `ingestor/storage/base.py` (constitution III), and create the trigger function `solaris_forbid_change()` with row-level `BEFORE UPDATE OR DELETE` and statement-level `BEFORE TRUNCATE` triggers on `audit_logs` and `missing_data_events` (research R11). `downgrade()` drops everything
- [X] T012 Implement `ingestor/storage/postgres.py`: `PostgresTelemetryRepository(url)` with SQLAlchemy 2.0 Core `Table` definitions matching T011, `save()` in one transaction (audits in order, then the missing event linked to its `sequence_gap` audit id, then the record with `ON CONFLICT DO NOTHING`, then the `node_state` upsert), psycopg `OperationalError` mapped to `StorageUnavailable` and other DB errors to `StorageError`, and the query methods of contracts/repository.md, returning only the T007 dataclasses. Done when T008 passes for `postgres` inside the stack
- [X] T013 [P] Write `docker/postgres/init/10-test-db.sql` (`CREATE DATABASE solaris_test OWNER solaris;`)
- [X] T014 Add the `postgres` and `data-ingestor` services and the named volume `solaris-pgdata` to `docker/docker-compose.yml` as in research R13: image `postgres:18.7-trixie@sha256:eb63372c1e05c755f55fa30cbd07aecc443676fc6c0fa90b9002d01537841e1a`, `pg_isready` healthcheck, port `127.0.0.1:${POSTGRES_PORT:-5432}:5432`, the init folder mounted read-only; `data-ingestor` built with `context: ..` and `dockerfile: ingestor/Dockerfile`, env `MQTT_USER=observer`, `MQTT_PASS=${MQTT_OBSERVER_PASSWORD:?set it in docker/.env}`, `DATABASE_URL=postgresql+psycopg://solaris:${POSTGRES_PASSWORD:?set it in docker/.env}@postgres:5432/solaris`, `TEST_DATABASE_URL` pointing at `solaris_test`, `depends_on` mosquitto and postgres `service_healthy`, `restart: unless-stopped`, healthcheck `test $(( $(date +%s) - $(stat -c %Y /tmp/ingestor-alive) )) -lt 30`
- [X] T015 Run `docker compose -f docker/docker-compose.yml config` (must succeed with `docker/.env` filled and fail clearly without it), then `up -d postgres` and `docker compose run --rm --entrypoint "" data-ingestor alembic -c ingestor/alembic.ini upgrade head`, and check the 5 tables with `\dt` (quickstart B1, migration part)

**Checkpoint**: both repositories pass the T008 core suite; the database schema exists.

---

## Phase 3: User Story 1 – Every message becomes permanent history (Priority: P1) 🎯 MVP

**Goal**: every valid node message is stored with typed columns plus all extra fields in
`extra_data`; invalid messages are audited, not stored; replays are dropped.

**Independent Test**: quickstart B2 and B3. Publish the v0.1 examples plus a battery message with
`temperature: 24.5`; each becomes one row, the extra field is findable by name. A message with
`"voltage": "3.7"` creates no row and one `message_rejected` audit.

### Tests for User Story 1 ⚠️

- [X] T016 [P] [US1] Write `ingestor/tests/test_models.py` (normalization part): every `contracts/examples/v0.1/valid/` fixture parses to the right class; declared fields typed, everything else in `model_extra` (`rssi`, `snr`, `fw_ver`, `uptime_sec`, `contract_version`, `temperature`); `+02:00` timestamps become UTC; int voltage becomes float; an unknown `type` gives `TelemetryBase`; the model is frozen
- [X] T017 [P] [US1] Write `ingestor/tests/test_worker.py` (US1 part) driving `handle_message(topic, payload_bytes, received_at, repo)` on `InMemoryTelemetryRepository`: valid message → one record with `received_at` set and `extra_data` = extras; first message of a node → one `node_onboarded` audit (details per DM §4) and `first_seen` set; the second → no new onboarding; bad JSON, non-object payload, topic/`device_id` mismatch and `"voltage": "3.7"` → no record, one `message_rejected` with `topic`, `errors` and a `payload_excerpt` ≤ 200 chars; the same message twice → one record, no second audit
- [X] T018 [P] [US1] Add to `ingestor/tests/test_repository_contract.py`: `find_by_extra(key)` and `find_by_extra(key, value)` for nested and scalar values, and storing a record whose `extra_data` has 3 unseen fields (SC-006)

### Implementation for User Story 1

- [X] T019 [US1] Implement `ingestor/models/telemetry.py` (normalization part): `TelemetryBase` with `ConfigDict(extra="allow", frozen=True)` and fields per DM §1 `TelemetryBase.device_id`, `.type`, `.timestamp`, `.seq_num`, `.gw_received_at`, `.timestamp_source` (timestamps `AwareDatetime` converted to UTC); `BatteryMessage` (DM §1 `BatteryMessage.voltage`, `.percentage`), `HeartbeatMessage`, `LocationMessage` (DM §1 `LocationMessage.lat`, `.lon`); `parse_message(payload: dict) -> TelemetryBase` choosing by `type`. No ranges or formats in the models (research R4, R5). Done when T016 passes
- [X] T020 [US1] Implement the pure pipeline in `ingestor/worker.py`: `handle_message(topic, payload_bytes, received_at, repo, windows=None) -> IngestResult | None` following the DM §9 state machine up to "save": JSON parse, `validate_message(topic, payload, retain=True, root=…)` imported from `contracts/validate_examples.py`, `repo.is_replay(ReplayKey)` before any other logic, `parse_message`, onboarding via `NodeState.first_seen`, building the `TelemetryRow` (`extra_data` = `model_extra`) and calling `repo.save`. Rejections build `AuditEntry(message_rejected)` per DM §4. Done when T017 passes
- [X] T021 [US1] Implement the runtime in `ingestor/worker.py` (`main()`, run by `python -m ingestor.worker`): paho-mqtt `CallbackAPIVersion.VERSION2`, MQTT 3.1.1, `client_id="solaris-ingestor"`, `clean_session=True`, credentials from `config.py`, subscribe QoS 1 to `solaris/nodes/+/+` and `solaris/ha/nodes/+/online` in `on_connect` (so on every reconnect), `reconnect_delay_set(1, 30)`; `on_message` only enqueues `(topic, payload, datetime.now(UTC))` on `queue.Queue(QUEUE_MAX)`; one processing thread calls `handle_message`; health file touched at least every 10 s while connected and the last DB call succeeded; logging per research R12 (rejections at INFO, no payload secrets). Online-topic messages are routed to a stub that ignores them until T046
- [X] T022 [US1] Bring the stack up (`docker compose -f docker/docker-compose.yml up -d --build`), confirm 4 services healthy, and run quickstart B2 and B3 with `simulator/publish_fixture.py` and `mosquitto_pub -u publisher` (not HA `mqtt.publish`, research R15)

**Checkpoint**: US1 works end to end; this is the MVP.

---

## Phase 4: User Story 2 – Missing messages are detected and counted (Priority: P1)

**Goal**: per-node sequence tracking that records gaps, flags duplicates, handles resets and wrap,
survives restarts, and feeds a per-node delivery ratio.

**Independent Test**: quickstart B4 and B7. `seq_num` 1 then 4 gives one missing-data event of 2
and a matching `sequence_gap` audit; 3 is stored as a duplicate; 0 gives a reset; a restart causes
no gap and no duplicate rows.

### Tests for User Story 2 ⚠️

- [X] T023 [P] [US2] Write `ingestor/tests/test_sequence.py`: one parametrized case per row of the research R7 table (`uncounted`, `baseline`, `reset` zero, `next`, `gap` incl. d = threshold, `reset` forward jump d = threshold + 1, `duplicate` d = 0 and d = −threshold, `reset` backward d = −threshold − 1, wrap 4294967295 → 2), plus spec US2 AS1–AS4 as sequences
- [X] T024 [P] [US2] Add to `ingestor/tests/test_worker.py` (US2 part): 1 then 4 → one `MissingDataEvent` (expected 2, received 4, missing 2) and one `sequence_gap` audit whose `details.missing_event_id` matches; then 3 → stored with `extra_data["_ingest"]["duplicate"] is True` and no event; then 0 → `sequence_reset` reason `zero`; a new handler instance on the same repo (simulated restart) then 1 → no gap; a retained replay of an earlier message → nothing stored
- [X] T025 [P] [US2] Add to `ingestor/tests/test_repository_contract.py`: `delivery_counts` (received excludes duplicates and rows without `seq_num`, `missing` summed by `detected_at` window, `uncountable`, `ratio` None when the denominator is 0) and the missing-event ↔ audit link after `save`

### Implementation for User Story 2

- [X] T026 [US2] Implement `classify_seq(last, s, threshold=RESET_THRESHOLD) -> SeqResult` as a pure function in `ingestor/worker.py` following the research R7 table, producing the class, the new `last`, and for gaps the values for DM §5 `missing_data_events.expected_seq`, `.received_seq`, `.missing_count`. Done when T023 passes
- [X] T027 [US2] Wire `classify_seq` into `handle_message` in `ingestor/worker.py`: build the `MissingDataEvent` and `sequence_gap` audit (DM §4 details), `sequence_reset` audits with `reason` and severity per DM §4, the `_ingest.duplicate` marker (DM §3), and the updated DM §6 `node_state.last_seq` / `.last_seq_at`. Done when T024 passes
- [X] T028 [US2] Implement `delivery_counts` in `ingestor/storage/memory.py` and `ingestor/storage/postgres.py` per contracts/repository.md until T025 passes on both back ends
- [X] T029 [US2] Implement `ingestor/report.py` with the argparse skeleton for all 4 commands of [contracts/cli.md](contracts/cli.md) §1 (shared `--since`/`--until`/`--device`/`--format table|csv`, naive times read as UTC, exit codes 0/2/3) and the `delivery` command with its `TOTAL` row; `latency`, `audit` and `stats` print "not implemented" and exit 2 until T043, T049 and T055
- [X] T030 [P] [US2] Add `ingestor/tests/test_report.py`: `delivery` on an in-memory repo prints the expected table and CSV (pdr 4 decimals, empty when undefined), bad arguments exit 2
- [X] T031 [US2] Run quickstart B4 and B7 against the stack, including the duplicate-row query and `report delivery`

**Checkpoint**: US1 and US2 both work; PDR is measurable. (The sequence rule of T023–T027 is
replaced by the boot-counter rule in Phase 11, D3.)

---

## Phase 5: User Story 3 – Network latency is measured without GPS noise (Priority: P2)

**Goal**: per-message latency for battery/heartbeat, fix age for location, and clock-source audits.

**Independent Test**: quickstart B5 and B6. `battery__gateway_fields` stores `latency_sec` 2.400;
a location message stores `location_age_sec` and a NULL latency; a gateway-sourced heartbeat gives
one `clock_unsynchronized`. Latency is mesh latency only (D2, research R18).

No gate (D1). The tests T032–T033 exist as strict `xfail`; remove the markers in T039/T041.

### Tests for User Story 3 ⚠️

- [X] T032 [P] [US3] Add to `ingestor/tests/test_models.py` (timing part): spec US3 AS1–AS3 and the DM §1 computed-field rules: battery/heartbeat with `gw_received_at` and source absent or `node` → `latency_sec = gw − ts`; source `gateway` → None; location → `latency_sec` None and `location_age_sec` set; negative differences clamp to 0.0; no `gw_received_at` → both None
- [X] T033 [P] [US3] Add to `ingestor/tests/test_worker.py` (US3 part): first message with `timestamp_source: "gateway"` → `clock_unsynchronized`; a second one → nothing; then a node-sourced one → `clock_resynchronized`; DM §6 `node_state.last_time_source` updated each time
- [X] T034 [P] [US3] Add to `ingestor/tests/test_repository_contract.py`: `latency_values` per node in a window, ignoring NULL latency and location rows

### Implementation for User Story 3

- [X] T035 [US3] **Prepared locally 2026-11-25 on branch `contract/mqtt-v0.1-common-fields` (`ebab101`, not pushed; PR body `docs/pr/contract-common-fields-pr-body.md`, needs reviewers before merge)**. Contract change FR-031 (reviewers): add `validate_common_fields(topic, payload)` to `contracts/validate_examples.py` (topic shape, the 3 common fields, `device_id`/type match; no per-type rules) for sub-topic types it does not know (contract §5.1), with a unit check in its `main()` run; `python contracts/validate_examples.py` exits 0. Open it as a change for the reviewers in the contract header (research R3)
- [X] T036 [P] [US3] **Prepared locally 2026-11-25 on branch `contract/mqtt-v0.1-common-fields` (`ebab101`, not pushed)**. Contract change (reviewers; Yair reviews the contracts PR): add only the example still missing, `contracts/examples/v0.1/valid/location__fix_age.json` (a `location` with `gw_received_at` 40 s after `timestamp`, `timestamp_source` `node`). `battery__gateway_fields`, `heartbeat__clock_unsynced` and the invalid `battery__timestamp_source_unknown_value`, `heartbeat__gw_received_at_epoch` are already on `main` (PR #6, answer A2); `validate_examples.py` passes

> T037 and T038 (the §5.5 wording of `gw_received_at` and `seq_num`) are retired: merged
> into T085 (Phase 11), which runs before T072.

- [X] T039 [US3] Add the `latency_sec` and `location_age_sec` `computed_field`s to `ingestor/models/telemetry.py` exactly per DM §1 "Computed fields" (no `gw_received_at` → `None`, A3) and store them in DM §3 `telemetry_records.latency_sec` / `.location_age_sec` from `handle_message`. Remove the strict `xfail` markers (`V02_PENDING`) in `ingestor/tests/test_models.py`; done when T032 and T086 pass
- [ ] T040 [US3] (needs T035 merged) Use `validate_common_fields` for unknown `type` values in `handle_message` in `ingestor/worker.py`, so future sub-topics are stored with `TelemetryBase` instead of rejected; add a worker test with a `sensor_data` message — **Status 2026-11-24**: still waiting for T035 (not part of PR #21)
- [X] T041 [US3] Add the clock-source tracking to `handle_message` in `ingestor/worker.py` (absent = `node`; audit only on change; first `gateway` message audited) with `clock_unsynchronized` / `clock_resynchronized` details per DM §4 and DM §6 `node_state.last_time_source`. Remove the `xfail` marker in `ingestor/tests/test_worker.py`; done when T033 passes
- [X] T042 [US3] Rebuild the image and run quickstart B5 and B6 (`latency_values` already exists in both repositories, T034); check `report latency`

### Report for User Story 3

- [X] T043 [US3] Implement the `latency` command in `ingestor/report.py` (count, mean, min, max, p50, p95 with 3 decimals, plus `ALL`) using `window_stats` and `percentiles` from `ingestor/analytics/stats.py` if T052 is done, otherwise add those two functions there first; extend `ingestor/tests/test_report.py`

**Checkpoint**: latency (mesh latency) is a KPI.

---

## Phase 6: User Story 4 – A tamper-proof audit trail (Priority: P2)

**Goal**: online/offline/removed changes from Home Assistant are audited once per change, storage
outages are audited, and audit entries cannot be changed or deleted.

**Independent Test**: quickstart B8 and B9. Offline then online in HA gives exactly two entries,
none after an ingestor restart; `UPDATE`, `DELETE` and `TRUNCATE` on `audit_logs` all fail.

### Tests for User Story 4 ⚠️

- [X] T044 [P] [US4] Add to `ingestor/tests/test_worker.py` (US4 part): online payloads `online`, `offline`, `""` and an invalid value against DM §2; same state twice → one audit; unknown node → `node_state` row created with `first_seen` null; a restart (new handler, same repo) replaying the retained state → no audit
- [X] T045 [P] [US4] Add to `ingestor/tests/test_repository_contract.py` (postgres only, marked): `UPDATE`, `DELETE` and `TRUNCATE` on `audit_logs` and `missing_data_events` through a raw connection raise, and the row count is unchanged (SC-009); for both back ends, assert the repository has no update/delete methods

### Implementation for User Story 4

- [X] T046 [US4] Implement `handle_online(topic, payload_bytes, received_at, repo)` in `ingestor/worker.py` per DM §2, updating DM §6 `node_state.last_online_state`, and route `solaris/ha/nodes/+/online` to it from the processing thread (replacing the T021 stub). Done when T044 passes
- [X] T047 [US4] Implement the storage-outage handling in the processing thread in `ingestor/worker.py` (research R12): retry the same message on `StorageUnavailable` with backoff 1 → 30 s, count queue overflows in `on_message`, and on recovery save one `storage_outage` audit (critical, `started_at`, `ended_at`, `dropped`); `StorageError` is logged and the message skipped. Add a unit test with a repository stub that fails twice in `ingestor/tests/test_worker.py`
- [X] T048 [US4] Verify the T011 triggers satisfy T045 inside the stack, fixing `ingestor/migrations/versions/0001_initial.py` if not (a new migration if 0001 was already applied anywhere shared)
- [X] T049 [US4] Implement the `audit` command in `ingestor/report.py` (`--type`, details as compact JSON) and extend `ingestor/tests/test_report.py`; then run quickstart B8 and B9

**Checkpoint**: US1–US4 work; the audit trail is complete and immutable.

---

## Phase 7: User Story 5 – Rolling statistics and anomaly flags (Priority: P3)

**Goal**: per-node sliding-window statistics for voltage and latency, z-score anomaly audits,
windows rebuilt after restart, and a `stats` report.

**Independent Test**: quickstart B11. 40 stable battery messages, then one 0.5 V lower, gives
exactly one `anomaly` audit; `report stats` shows the window.

### Tests for User Story 5 ⚠️

- [X] T050 [P] [US5] Write `ingestor/tests/test_stats.py`: `window_stats` (ddof 0), `percentiles` (linear p50/p95), `minmax_scale` (0 when max = min), `zscore`; `is_anomaly` returns False with fewer than 10 values or std 0 and True for |z| > 2.5 scored against the window **before** the value is added; spec US5 AS1–AS2; 1 000 values of 3.70 ± uniform 0.01 V give no anomaly (SC-007, research R9 note)
- [X] T051 [P] [US5] Add to `ingestor/tests/test_worker.py` (US5 part): 40 stable messages then a −0.5 V drop → one `anomaly` audit with DM §4 details; a latency spike likewise (if US3 is done); a new handler on the same repo rebuilds the windows from `recent_values` and still flags the drop

### Implementation for User Story 5

- [X] T052 [US5] Implement `ingestor/analytics/stats.py` (pure NumPy, no storage or MQTT imports): `window_stats`, `percentiles`, `minmax_scale`, `zscore`, `is_anomaly`, and a `Windows` class holding `deque(maxlen=WINDOW_SIZE)` per `(device_id, metric)` with `rebuild(device_id, repo)` per DM §8. Done when T050 passes
- [X] T053 [US5] Implement `recent_values` in both repositories per contracts/repository.md, with a contract test in `ingestor/tests/test_repository_contract.py`
- [X] T054 [US5] Wire `Windows` into `handle_message` in `ingestor/worker.py`: rebuild on a node's first message after start, score voltage (battery) and latency (when `latency_sec` is set) before saving, add `anomaly` audits, append the values after a successful save. Done when T051 passes
- [X] T055 [US5] Implement the `stats` command in `ingestor/report.py` (per metric: count, mean, min, max, std, p50/p95 for latency, latest, scaled) and extend `ingestor/tests/test_report.py`

**Checkpoint**: anomaly detection works and survives restarts.

---

## Phase 8: User Story 6 – Continuous test traffic from the fixture publisher (Priority: P3)

**Goal**: `publish_fixture.py --loop` generates multi-node traffic with drain, gaps and clock
issues, and prints exact counts.

**Independent Test**: quickstart B10. With `--nodes 10 --count 50 --drop-rate 0.1 --seed 7`, the
service's missing count per node equals the publisher's `skipped` exactly.

- [X] T056 [US6] Add `--loop`, `--nodes`, `--interval`, `--drop-rate`, `--count`, `--seed` to `simulator/publish_fixture.py` per [contracts/cli.md](contracts/cli.md) §2 and research R15: node ids `sim-01…`, heartbeat and battery every tick, location every 10th tick, per-node `seq_num` incremented per message, skipped messages numbered but not sent, battery drain 0.2 %/tick from 4.10 V with uniform ±0.01 V noise, every message validated before sending (exit 1 on failure), and the per-node exit summary also on Ctrl-C. Without `--loop`, behaviour is unchanged (FR-030)
- [X] T057 [US6] **Done 2026-11-25**. In `simulator/publish_fixture.py --loop`: always send `gw_received_at` (now) and `timestamp` = now − simulated mesh latency (uniform 0.2–2 s, 1 % spikes of 10–20 s; location: fix age 10–120 s), and add `--gateway-clock-rate P` (`timestamp_source: "gateway"`, `timestamp = gw_received_at`) per [contracts/cli.md](contracts/cli.md) §2 and research R15. No `--contract` option
- [X] T058 [P] [US6] Document the new options and an example run in `simulator/README.md`
- [X] T059 [US6] Run quickstart B10 (about 1 000 messages) and compare `report delivery` with the publisher summary; check `received_at − arrival < 2 s` (SC-002, SC-003)

**Checkpoint**: continuous end-to-end runs are reproducible.

---

## Phase 9: User Story 7 – Storage can be replaced without touching the rest (Priority: P3)

**Goal**: prove that only the storage package knows the storage technology.

**Independent Test**: quickstart B12. The one contract suite passes 100 % against both back ends,
and no module outside `ingestor/storage/postgres.py` and `ingestor/migrations/` imports SQLAlchemy.

- [X] T060 [P] [US7] Add an import-boundary test to `ingestor/tests/test_repository_contract.py`: importing `ingestor.worker`, `ingestor.models.telemetry`, `ingestor.analytics.stats` and `ingestor.storage.base` in a fresh subprocess leaves `sqlalchemy` and `psycopg` out of `sys.modules` (research R2)
- [X] T061 [US7] Review `ingestor/tests/test_repository_contract.py` against every method and rule in [contracts/repository.md](contracts/repository.md) and add any missing case, so the suite alone defines a back end
- [X] T062 [P] [US7] Add a section "Adding a storage back end" to `ingestor/README.md`: one class implementing `TelemetryRepository`, one `params` entry in `ingestor/tests/conftest.py`, one branch in `config.make_repository`
- [X] T063 [US7] Run quickstart B12: host `pytest ingestor/tests` (postgres skipped with the reason shown) and in-stack `docker compose -f docker/docker-compose.yml run --rm data-ingestor pytest ingestor/tests` (both back ends, 100 %)

**Checkpoint**: all 7 stories are done.

---

## Phase 10: Polish & Cross-Cutting Concerns

- [X] T064 [P] Complete `ingestor/README.md`: what it does, run, test, report commands, environment variables, the processing order of DM §9
- [X] T065 [P] Update `docker/README.md`: the 2 new services, the new `.env` entries, connecting with `psql` on `127.0.0.1`, and resetting the `solaris-pgdata` volume (and that it deletes all history)
- [X] T066 [P] Update the plan's Constitution Check row IV to PASS (constitution v2.0.2) in `specs/003-data-management-service/plan.md`
- [X] T067 **Done 2026-11-25 (`dc4ba9e`, constitution v2.0.3, local commit)**. Through `/speckit-constitution`, point the "MQTT topics & payload" row of the contract table in `.specify/memory/constitution.md` at `contracts/mqtt-v0.1.md` and record the rule in force ("every listed contract reviewer approves"); the former v0.2 follow-up is void (research R17)
- [X] T068 Run the full quickstart B1–B12 from a stopped stack, timing B1 and B10, and record commands, timings, publisher summaries and the `report delivery`/`latency` outputs in `docs/validation/<date>-phase-b.md` (constitution VIII)
- [X] T069 Run a final secrets check before any commit: `git status` shows no `docker/.env`, `docker/.mqtt-credentials`, `docker/.ha-token` or Mosquitto `passwd`

---

## Phase 11: Revision D2/D3 – boot-counter sequence numbers, store & forward (US2, US6)

**Purpose**: apply decisions D3 (`seq_num` = epoch × 65 536 + per-boot counter) and D2 (mesh
latency, store & forward) to the ingestor, the simulator and the demos.

**Independent Test**: quickstart B4, B7 (boot:counter numbering), B13 (store & forward) and B14
(reboots): `missing` = the publisher's `skipped`, one `sequence_reset` (reason `reboot`) per reboot,
no duplicates or offline alerts from forwarded batches.

### Contract record first (constitution I) ⚠️

- [X] T085 [US2] Contract change for the reviewers in the contract header (jointly owned `contracts/`; Yair reviews), **opened before T072**: in `contracts/mqtt-v0.1.md` §7 add answered entries (owner, date 2026-11-23): Q2 `seq_num` = epoch × 65 536 + seq with the wrap rule (D3, A4; Gateway G2), Q3 `gw_received_at` = first device that received the frame from the mesh, not arrival at HQ (D2), Q4 receiving-device clock: GPS (T-Beam L76K) + NTP over cellular, an unsynced Advanced Node sends no time to nodes and fills no `gw_received_at` (A3), Q5 command execution has no report: HA states queued → delivered (ACK) → failed (ERROR), never "executed" (A1); in §5.5 reword `gw_received_at` (D2), add the AN sync rule (A3), and redefine `seq_num` (D3, A4) replacing "+1 per message" and "planned to become required in v0.2"; update the matching descriptions in `contracts/schemas/mqtt-v0.1.schema.json`. `python contracts/validate_examples.py` exits 0 — **Status 2026-11-24**: opened as **PR #21** (branch `contract/mqtt-v0.1-seq-and-an-clock`, commit `f278b15`, validator OK), open for review by Yair, Weaam and Oshri; the contract text is final only when #21 is merged

### Tests for the revision ⚠️

- [X] T086 [US3] (after T071, same file) Add to `ingestor/tests/test_worker.py`: a `battery` and a `heartbeat` **without** `gw_received_at` are stored with DM §3 `telemetry_records.latency_sec` NULL (answer A3), and one with `gw_received_at` but `timestamp_source: "gateway"` also NULL. (Passes today; it guards T039)

- [X] T070 [P] [US2] Rewrite `ingestor/tests/test_sequence.py` for the research R7 table (DM §11), one case per row: `uncounted`, `baseline`, `next` incl. the wrap 5:65 535 → 6:0, `reboot` 3:65 000 → 4:0 (not a gap of 535) and 3:57 → 6:4, `backward` 6:0 → 5:9, same-epoch `zero`, `gap` 5:10 → 5:14 (missing 3), `forward_jump` (d = threshold + 1, warning), `duplicate` (d = 0 and d = −threshold), same-epoch `backward` (d = −threshold − 1); plus spec US2 AS1–AS6 as sequences
- [X] T071 [P] [US2] Rewrite the US2 part of `ingestor/tests/test_worker.py`: B4/B7 in boot:counter form; a reboot gives one `sequence_reset` (info, `reason: reboot`, `previous_epoch`, `new_epoch`, `previous_seq`, `received_seq`), no gap and no missing event; the wrap 5:65 535 → 6:0 gives no audit; an older boot gives a `backward` reset that updates DM §6 `node_state.last_seq`; `forward_jump` stays a warning

### Implementation for the revision

- [X] T072 [US2] (after T085 is opened) Rewrite `classify_seq(last, s, threshold=RESET_THRESHOLD)` in `ingestor/worker.py` per research R7 / DM §11: `d = s − last`; `next` if `d == 1` first (covers the wrap, no special case); newer epoch → reset `reboot`; older epoch → reset `backward`; same epoch → the existing `zero` / `gap` / `forward_jump` / `duplicate` / `backward` rules. Keep `RESET_THRESHOLD` in `ingestor/config.py`. Done when T070 passes
- [X] T073 [US2] Update the wiring in `handle_message` in `ingestor/worker.py`: `sequence_reset` details per DM §4 (`reason` incl. `reboot`; `previous_epoch`/`new_epoch` for `reboot`; info, warning only for `forward_jump`), `sequence_gap` details with `epoch`, DM §6 `node_state.last_seq` per DM §11 (unchanged only on `duplicate`). Done when T071 passes
- [X] T074 [US6] **Done 2026-11-25**. Boot counters in `simulator/publish_fixture.py --loop`, numbered like the firmware and the Gateway (A4): `seq_num` = epoch × 65 536 + seq, seq from 0, past 65 535 epoch + 1 and seq back to 0; per-node epochs in `simulator/.sim-state.json` (add it to `.gitignore`), + 1 per run, `--epoch E` override; `--reboot-rate R` (epoch + 1, seq = 0); never skip the first message of a boot, the message after a wrap, or (with `--count`) the last one; exit summary columns `sent skipped reboots delayed first_seq last_seq` ([contracts/cli.md](contracts/cli.md) §2, research R15)
- [X] T075 [US6] **Done 2026-11-25**. Store & forward in `simulator/publish_fixture.py --loop`: `--forward-nodes K --forward-delay SEC` hold the first K nodes' messages and release them in order in batches every SEC seconds, keeping the original `gw_received_at`; flush everything before exit; count `delayed` (research R18)
- [X] T076 [US6] **Done 2026-11-25**. Number messages per D3/A4 in `simulator/map_demo.py` (reuse the `.sim-state.json` boot counter, a new boot per run) and in `simulator/test_phase_b_dummy.py` (cases 4–6 and 10–12 in boot:counter form; case 11 becomes a reboot to the next epoch with reason `reboot`; case 12 stays a same-epoch `forward_jump`; add the wrap 5:65 535 → 6:0 as "next"); the demo still ends 0 failed (34/34 PASS). Needs T074
- [X] T077 [US6] **Done 2026-11-25**. Update `simulator/README.md` for T057, T074 and T075 (options, numbering incl. the wrap, `.sim-state.json`, summary columns). After T074/T075
- [X] T078 [P] [US2] **Done 2026-11-25**. Update `ingestor/README.md` ("What happens to one message": the boot-counter rule, reasons, mesh latency, store & forward note) and `docs/STATUS.md` (no v0.2, D1–D3, open questions OQ-1 to OQ-3)

### Validation for the revision

- [X] T079 [US2] **Done 2026-11-25**: PASS (`docs/validation/2026-11-25-phase-b-revision.md`). Rebuild and run quickstart B4 and B7 with boot:counter numbers (`docker compose -f docker/docker-compose.yml up -d --build data-ingestor`); run the full test suite in the stack (both back ends)
- [X] T080 [US6] **Done 2026-11-25**: PASS (5 nodes, 100 ticks, `--reboot-rate 0.05 --drop-rate 0.1 --seed 11`: exact per-node match on `sent`, `skipped` and `reboots`). Run quickstart B14 (reboots): per node, `sequence_reset` count = the publisher's `reboots`, `missing` = `skipped` (SC-012)
- [X] T081 [US6] **Done 2026-11-25**: PASS (`600.05 s` arrival delay, mesh latency `0.2–2 s`, 0 duplicates, 0 gaps, 0 `node_offline` audits, HA `offline: false`). Run quickstart B13 (store & forward, default HA offline window): no duplicate markers, no extra gaps, latency 0.2–2 s while `received_at − gw_received_at` reaches ~600 s, no `node_offline` audit, no HA offline alert (SC-011)
- [X] T082 [US3] **Done 2026-11-25**: PASS (947 sent, 103 skipped, `ALL` p50 `1.042 s`, p95 `1.921 s`, 0 gateway-clock rows with latency). Run quickstart B10 again with `--gateway-clock-rate 0.05` and record `report delivery` and `report latency` (needs T039, T041, T057)
- [X] T083 [US2] **Done 2026-11-25 (`docs/validation/2026-11-25-phase-b-revision.md`)**. Record B4–B7, B10, B13 and B14 in a revision section of `docs/validation/2026-11-23-phase-b.md` (or a new dated file), with raw outputs (constitution VIII)
- [X] T084 [US2] **Done 2026-11-25 (`075b96c`)**. Send the open questions to their owners and record the answers in spec.md *Open questions*: OQ-1 (Yair: receiving-device clock sync and hold, #21), OQ-2/OQ-3 (Weaam: encoding agreement, per-boot counter start, wrap, and seq_num not a loss counter, #21/#29), plus OQ-4 (`link_report.py`, SCRUM-33), OQ-5 (`SENSOR_DATA` registry names, SCRUM-19/#36), OQ-6 (`tag_id`, SCRUM-21) and OQ-7 (30 s interval, #36); R7/FR-014/FR-018 updated for #29

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (Phase 1)**: none.
- **Foundational (Phase 2)**: needs Setup. **Blocks every story.**
- **US1 (Phase 3)**: needs Foundational. Every later story extends `handle_message`, so US1 comes
  first.
- **US2, US4, US5, US7**: need US1. They are otherwise independent of each other.
- **US3**: no external gate (D1). T039/T041 any time; T040 after T035 is merged; T042 after T039
  and T041. The contract changes T035–T038 wait only for reviewer agreement.
- **US6**: T056 needs only Phase A; T059 needs US2. T057 any time.
- **Polish**: after the stories you deliver.
- **Phase 11**: T085 opened first (reviewers) → T070/T071 → T072 → T073 → T079. T086 before
  T039. T074 → T075 → T080/T081. T076 and T077 after T074 (T077 also after T057, T075). T082 needs
  T039, T041, T057. T083 after the runs. T084 any time. T037/T038 are retired (merged into T085).

### Story dependency graph

```text
Setup ─► Foundational ─► US1 ─┬─► US2 ─► US6 (T059)
                              ├─► US4
                              ├─► US5   (latency part uses US3 if done)
                              ├─► US7
                              ├─► US3   (T040 ◄── T035 contract change merged)
                              └─► Phase 11 (D3 sequence rule, simulator, demos)
```

### Within each story

- Tests first, and they must fail.
- Models → `handle_message` logic → repository queries → report command → quickstart run.
- `ingestor/worker.py`, `ingestor/report.py` and the test files are shared, so tasks that edit
  the same file in different stories run one after another.

## Parallel Opportunities

- Setup: T002–T006 together.
- Foundational: T010 and T013 alongside T009; T011 → T012 in sequence.
- US1: T016, T017, T018 together.
- US2: T023, T024, T025 together; T030 alongside T028.
- US3: T035 and T036 together; T039 and T041 touch different files from T035/T036.
- Phase 11: T070 and T071 together (T086 after T071, same file); T074/T075 (simulator) alongside T072/T073 (ingestor);
  T078 any time.
- US4/US5/US7 test tasks (T044, T045, T050, T051, T060) can be written together once US1 is done.
- US6 T056 can be built at any time by a second person (it touches only `simulator/`).

### Parallel example: User Story 1

```text
Task: "Write ingestor/tests/test_models.py (normalization part)"          T016
Task: "Write ingestor/tests/test_worker.py (US1 part)"                     T017
Task: "Add find_by_extra cases to ingestor/tests/test_repository_contract.py"  T018
```

### Parallel example: User Story 2

```text
Task: "Write ingestor/tests/test_sequence.py"                              T023
Task: "Add US2 cases to ingestor/tests/test_worker.py"                     T024
Task: "Add delivery_counts cases to ingestor/tests/test_repository_contract.py" T025
```

## Implementation Strategy

### MVP first (User Story 1 only)

1. Phase 1 and Phase 2.
2. Phase 3 (US1).
3. **Stop and validate** with quickstart B1–B3. Every message is now permanent history.

### Incremental delivery

1. MVP (US1), then US2: PDR becomes measurable, the first KPI.
2. Open the contract changes T035–T038 for the reviewers **now**; they don't block the ingestor.
3. US4 (audit trail), then US3: latency, the second KPI (no gate since D1).
4. US5, US6 and US7 in any order.
5. Polish, with the recorded quickstart run.
6. Phase 11 (D2/D3): boot-counter numbering and store & forward, then re-validate.

### Remaining work after the revision (suggested order)

1. Open T085 (contract record) for the reviewers, then T070 → T073 (sequence rule) and T086,
   T039, T041 (latency, clock): small, test-first, ingestor only.
2. T074, T075, T057 (simulator), then T076–T078 (demos, docs).
3. T079–T083 (validation runs and record).
4. In parallel, with the reviewers: T085, T035, T036, then T040; T067; T084.

## Notes

- `[P]` = different files and no unfinished dependency.
- Mark each task `[X]` when it is done.
- Commit only when asked; never commit secrets (T069).
- Contract files under `contracts/` change only with the reviewers in the contract header
  (constitution I).
