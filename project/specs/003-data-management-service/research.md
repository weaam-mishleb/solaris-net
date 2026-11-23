# Research: Phase B – Extensible Data Management Service

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-23

Each decision has a Decision, a Rationale and the Alternatives considered. Requirement ids
(FR-, SC-, US) refer to the spec.

## R1. Versions and pins (constitution V)

- **Decision**: these versions, all verified 2026-11-23.

  | Item | Pin | How verified |
  |---|---|---|
  | PostgreSQL image | `postgres:18.7-trixie`, digest `sha256:eb63372c1e05c755f55fa30cbd07aecc443676fc6c0fa90b9002d01537841e1a` | `docker buildx imagetools inspect`; `postgres --version` → 18.7 |
  | Python image | `python:3.12.16-slim-trixie`, digest `sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b` | same; `python --version` → 3.12.16, Debian 13 |
  | SQLAlchemy | `2.0.58` | `pip index versions`, newest 2.0.x (2.1.9 exists) |
  | Alembic | `1.20.1` | newest |
  | psycopg | `psycopg[binary]==3.3.9` | newest |
  | Pydantic | `2.14.4` | newest |
  | NumPy | `2.5.5` | newest |
  | pytest | `9.2.0` | newest |
  | paho-mqtt / jsonschema | `2.1.0` / `4.25.1` | **kept** from Phase A (one pin per library in the project) |

- **Rationale**:
  - PostgreSQL 18 meets "16+". It is the newest major with a year of patch releases (19 shipped
    only in Sep 2026), and it supports `UNIQUE NULLS NOT DISTINCT` (PG 15+), which R6 needs.
  - Python 3.12 matches the project plan. Phase A tooling also runs on 3.13.
  - SQLAlchemy 2.0.x follows the request exactly. 2.0 and 2.1 share the 2.0-style API, so a
    later bump is a pin change.
- **Alternatives**:
  - `postgres:16` (oldest allowed; fewer years of support).
  - `postgres:19` (too new for a field test).
  - Floating `:18` (violates V).
  - SQLAlchemy 2.1 (not what was asked).
  - Upgrading paho/jsonschema now (a needless change to Phase A).

## R2. Module layout and responsibilities

- **Decision**: the user's layout, plus 4 spec-driven additions (plan *Structure Decision*).
  Dependencies point one way:
  `worker → {models, analytics, storage.base}`; `storage.postgres → storage.base`;
  `report → {storage.base, analytics}`. Nothing imports `worker`, and only `config.py` chooses the
  concrete repository.
- **Rationale**: it is the separation of concerns the request asks for, and FR-026 needs it
  ("message handling, validation and statistics MUST NOT depend on a storage technology"). A
  test (`test_repository_contract.py`) asserts that `worker`, `models` and `analytics` do not
  import `sqlalchemy`.
- **Alternatives**:
  - A separate `ingestor/sequence.py`: cleaner, but the request puts the gap detector in
    `worker.py`. Pure functions there keep it just as testable.
  - A web API for reports: not needed for 1 KPI owner (VII).

## R3. Contract v0.2 amendment (spec FR-009, option A)

- **Decision**:
  1. `contracts/mqtt-v0.2.md` is a **delta document**: "v0.2 = v0.1 + these additive changes",
     with its own sign-off table (the same 4 reviewers as v0.1). v0.1 is frozen once v0.2 is
     signed. The draft text is in
     [contracts/mqtt-v0.2-amendment.md](contracts/mqtt-v0.2-amendment.md).
  2. It adds **2 optional fields** on every node message:
     - `gw_received_at`: same format as `timestamp`;
     - `timestamp_source`: enum `node` | `gateway`, `node` when absent.
  3. `contracts/schemas/mqtt-v0.2.schema.json` is a full copy of v0.1 plus those 2 properties.
  4. `contracts/examples/v0.2/` gets new valid and invalid fixtures.
  5. `validate_examples.py` becomes version-aware. It validates against the newest signed schema,
     and it runs **every v0.1 fixture against the v0.2 schema** to prove v0.2 is additive.
  6. The validator gains a **common-fields-only check for unknown types**, as contract §5.1
     says: new types keep the 3 common fields. It is used by consumers (the ingestor), never by
     the publisher, which only sends known types.
  7. `seq_num` stays **optional** in v0.2.
- **Rationale**:
  - Constitution I requires the sign-off.
  - A delta document avoids two near-identical contract texts. Field names keep the v0.1
    style (lower snake case, UTC `Z` timestamps).
  - Contract §5 says `seq_num` is "planned to become required in v0.2", but §5.4 defines
    "making an optional field required" as a **major** change. These conflict. The plan does not
    settle that silently: the amendment raises it as open question Q2 in contract §7, and
    proposes keeping it optional until v1.
- **Alternatives**:
  - Editing `mqtt-v0.1.md` in place (it was signed as v0.1).
  - A `$ref`-based v0.2 schema (needs a `referencing` registry; Complexity Tracking).
  - Making `seq_num` required (major).

## R4. Validation pipeline: contract first, Pydantic second

- **Decision**:
  1. Parse JSON. Non-UTF-8 or non-object input is rejected.
  2. Call the shared `validate_message(topic, payload, retain=True, root)`; for unknown types,
     call the common-fields check from R3.
  3. Only when there are no errors, build the Pydantic model.
  - **Retain**: the ingestor passes `retain=True`. A subscriber cannot see the publisher's
    retain flag for live messages, because Mosquitto clears it on live delivery. Retain stays a
    publisher obligation, checked by the publisher's own validator call and by Q9-style tests.
  - **Numeric strings** such as `"3.7"` are **rejected**, because the contract (invalid fixture
    `battery__voltage_as_string`) says so. Pydantic "coercion" therefore means only int→float
    and ISO text→`datetime` in UTC. This narrows the request's "coercing numeric fields"; the
    contract wins (constitution I).
- **Rationale**: there is one source of truth for ranges and formats (III). Using Pydantic
  alone would duplicate every rule and drift. Running the validator first means the model never
  sees an invalid payload, so it stays thin.
- **Alternatives**:
  - Pydantic-only validation (duplicates the schema).
  - Generating Pydantic models from the JSON Schema with a code generator (a new tool for 4
    small models, VII).

## R5. Pydantic model design (`models/telemetry.py`)

- **Decision**:
  - `TelemetryBase` (`model_config = ConfigDict(extra="allow", frozen=True)`) declares
    **only the fields that have a column**: `device_id`, `type`, `timestamp`, `seq_num`,
    `gw_received_at` and `timestamp_source`.
  - Subclasses: `BatteryMessage` (`voltage`, `percentage`) and `LocationMessage` (`lat`,
    `lon`). `HeartbeatMessage` declares nothing more; its `uptime_sec` goes to extras.
  - Everything else (`contract_version`, `rssi`, `snr`, `fw_ver`, `uptime_sec`, future fields)
    lands in `model_extra`, which is stored as `extra_data`.
  - `parse_message(payload) -> TelemetryBase` picks the class by `type`. Unknown types use
    `TelemetryBase`.
  - Timestamps are `AwareDatetime`, converted to UTC.
  - **Timing**, as two `computed_field`s:
    - `latency_sec`: set only for `battery`/`heartbeat` with `gw_received_at` present and
      `timestamp_source` absent or `node`. The value is `max(0.0, (gw_received_at − timestamp)
      in seconds)`. Otherwise it is `None`.
    - `location_age_sec`: set only for `location` with `gw_received_at`, `max(0.0, same)`.
      Otherwise `None`.
- **Rationale**: "declared = column, rest = extra" is a rule anyone can apply when a column is
  added later. It gives the request's `model_extra` behaviour exactly (FR-006), including the
  reserved `rssi`/`snr`/`fw_ver`. Computed fields keep the selective-latency rule in one tested
  place.
- **Alternatives**:
  - Declaring all reserved fields: they would then not reach `extra_data`, contrary to the
    request.
  - Computing timing in the worker: it would scatter the rule.

## R6. Replay detection (FR-017)

- **Decision**: a **replay key** of `(device_id, msg_type, timestamp, seq_num)`, unique in
  `telemetry_records` with `NULLS NOT DISTINCT`, so a missing `seq_num` still de-duplicates. The
  worker asks `repo.is_replay(key)` **before** any sequence, clock or analytics logic. A replay
  is dropped silently (debug log only). As a safety net, the insert uses
  `ON CONFLICT DO NOTHING`.
  - **Known limit**: rejected messages have no record, so they are not de-duplicated. A
    *retained invalid* message is therefore audited again on each service restart. That is
    acceptable and even useful, because it keeps a broken publisher visible until its retained
    topic is cleared.
- **Rationale**: retained messages are re-sent on every (re)subscribe (contract §2), and the
  MQTT retain flag cannot tell a replay from a deliberate re-publish. Identical content is the
  reliable test. Checking first keeps replays from producing false duplicates or gaps (SC-005).
- **Alternatives**:
  - Using the retain flag on delivery (it is also set for the first delivery after a restart of
    a message never stored).
  - A persistent MQTT session (`clean_session=False`): this still replays retained messages,
    and adds broker-side state.

## R7. Sequence classification (FR-013–FR-016)

- **Decision**: a pure function `classify_seq(last, s, threshold=1000)`. Let `d = s − last`.

  | Condition (checked in order) | Class | Effect |
  |---|---|---|
  | `s` is None | `uncounted` | none (reported as not countable) |
  | `last` is None (first numbered message) | `baseline` | `last := s` |
  | `s == 0 and last > 0` | `reset` | audit `sequence_reset` (info), `last := 0` |
  | `d == 1` | `next` | `last := s` |
  | `1 < d ≤ threshold` | `gap` | missing event and audit `sequence_gap`, `missing = d − 1`, `last := s` |
  | `d > threshold` | `reset` | audit `sequence_reset` (**warning**: forward jump), `last := s` |
  | `−threshold ≤ d ≤ 0` | `duplicate` | `extra_data._ingest.duplicate = true`, `last` unchanged |
  | `d < −threshold` | `reset` | audit `sequence_reset` (info; reboot or 2³² wrap), `last := s` |

- **Rationale**:
  - This is exactly spec FR-014 to FR-016, as a table that tests can enumerate.
  - The threshold of 1 000 is more than 10 days at 15-min reporting (spec *Assumptions*).
  - A wrap from 2³²−1 to small numbers falls in the last row.
- **Alternatives**:
  - Treating every decrease as a duplicate (a rebooted node would be ignored forever).
  - Using `uptime_sec` to detect reboots (it is optional, and absent from `battery`/`location`).

## R8. Per-node state (`node_state` table)

- **Decision**: a row per node holding:
  - `first_seen` (null until the first valid telemetry message);
  - `last_seq`, `last_seq_at`;
  - `last_time_source`;
  - `last_online_state` (`online` | `offline` | `removed` | null);
  - `updated_at`.

  It is written in the **same transaction** as the record and the audits. Rules:
  - **Onboarding**: an audit `node_onboarded` when `first_seen` becomes non-null.
  - **Clock**: audit only on a state change. The first message with `gateway` is audited as
    unsynchronized (FR-012).
  - **Online topic**: payload `online`, `offline` or `""` (removed). Audit only when it differs
    from `last_online_state` (FR-021). A message for an unknown node creates its `node_state`
    row with `first_seen` null.
- **Rationale**: one small table holds everything that must survive restarts. Atomic writes
  keep it consistent with the history.
- **Alternatives**: deriving state from `telemetry_records` and `audit_logs` on start (slow,
  and wrong after resets).

## R9. Analytics (`analytics/stats.py`, FR-022–FR-025)

- **Decision**:
  - **Windows**: per `(device_id, metric)`, a `collections.deque(maxlen=50)` of floats, in
    worker memory. Metrics are `voltage` (battery messages) and `latency` (battery/heartbeat
    with `latency_sec`).
  - **Statistics**: pure NumPy functions on `np.asarray(window)`:
    - `window_stats`: mean, min, max, std (population, `ddof=0`), count;
    - `percentiles`: p50 and p95 with `np.percentile(..., method="linear")`;
    - `minmax_scale(latest, window)`: 0 when max equals min;
    - `zscore(value, window)`.
  - **Anomaly**: the score uses the window **before** the new value is added, so an outlier
    cannot inflate its own baseline. Flag when `len(window) ≥ 10`, `std > 0` and `|z| > 2.5`.
    The audit details hold metric, value, mean, std, z, window size and the min-max-scaled
    value.
  - **Rebuild**: on a node's first message after start, load its last 50 values per metric
    with `repo.recent_values(...)` (FR-024).
  - `report.py` reuses the same functions on rows it queries, so live and reported numbers
    match.
- **Rationale**:
  - This is the textbook z-score on a trailing window, small and inspectable.
  - **SC-007 note**: with Gaussian noise, |z| > 2.5 flags about 1.2 % of normal values by
    definition. SC-007 ("< 1 % over 1 000 normal messages") is therefore met with the
    simulator's **bounded uniform** voltage noise (±0.01 V, whose maximum |z| is √3 ≈ 1.73)
    and a slow drain. That matches real ADC quantization better. This assumption is recorded
    in the quickstart, not hidden.
- **Finding during implementation (quickstart B10, 2026-11-23)**: a trailing-window z-score
  also reacts to a steady **trend**: the newest value always sits below the window mean. With
  the first simulator drain (0.2 %/tick ≈ 0.0016 V/tick, 20× a real node on 15-min reports),
  13 of ~450 normal battery messages (2.9 %) were flagged, all on windows of 10–24 values.
  Offline simulation of the same detector (10 nodes × 100 ticks × 20 seeds, 10 % drops):
  0.2 %/tick → 1.65 %; 0.02 % → 0.98 %; **0.01 % → 0.3 %**; no drain → 0.18 %. The simulator now
  drains 0.01 %/tick (a full battery in ~104 days at 15-min reports). For real nodes, a node
  discharging unusually fast is reported as `anomaly`, which is the wanted behaviour. A
  detrended score is a possible v0.2 analytics option.
- **Also found**: identical readings give a rounding-error std (~1e-16), not 0, so a constant
  window would flag every value. `zscore` treats std ≤ 1e-9 × |mean| as no spread.
- **Alternatives**:
  - pandas rolling windows (a heavy dependency for 50-value windows).
  - EWMA, or a median/MAD robust z (better against heavy tails, but not what was asked; it can
    be a v0.2 analytics option).

## R10. Repository interface (`storage/base.py`)

- **Decision**: an abstract `TelemetryRepository` with one **atomic write**,
  `save(result: IngestResult)`. An `IngestResult` holds an optional record, a list of audit
  entries, an optional missing-data event and the updated `NodeState`. There are also small
  query methods: `is_replay`, `get_node_state`, `recent_values`, `records`, `find_by_extra`,
  `audit_entries`, `missing_events`, `delivery_counts` and `latency_values`, plus `health()`.

  Plain frozen dataclasses (`TelemetryRow`, `AuditEntry`, `MissingDataEvent`, `NodeState`)
  cross the boundary, never ORM objects. There is **no update or delete** method for audits or
  records. The full contract is in [contracts/repository.md](contracts/repository.md).
- **Rationale**:
  - One `save` per message gives "all or nothing" for the record plus audits plus state, the
    same on both back ends.
  - Dataclasses keep SQLAlchemy out of every other module (FR-026).
  - `InMemoryTelemetryRepository` is about 100 lines with lists and dicts.
- **Alternatives**:
  - Generic CRUD per table (leaks the table structure into the worker).
  - A unit-of-work/session object exposed to the worker (needs a transaction concept in every
    back end).

## R11. PostgreSQL schema (`storage/postgres.py`, `migrations/`)

- **Decision**: SQLAlchemy 2.0 **Core** (`Table` objects plus `insert`/`select`). The migration
  `0001_initial` creates the 4 tables in [data-model.md](data-model.md). Choices:
  - `timestamptz` everywhere; `bigint` for sequence numbers (unsigned 32-bit);
    `double precision` for measurements.
  - `extra_data jsonb NOT NULL DEFAULT '{}'` with a **GIN index using the default
    `jsonb_ops`**. It supports both key-exists (`?`) and containment (`@>`), so a field can be
    searched by name, or by name and value (FR-006, SC-006).
  - `CHECK` constraints for `msg_type` format, `severity`, `timestamp_source` and the audit
    event-type list.
  - **Immutability**: a trigger function `solaris_forbid_change()` raises an exception on
    `UPDATE`/`DELETE` of `audit_logs` (row-level) and on `TRUNCATE` (statement-level) (FR-020,
    SC-009). It also covers `missing_data_events`, which are evidence for the PDR.
  - Migrations run at container start (`alembic upgrade head`) before the worker starts
    (FR-002).
- **Rationale**: Core fits the "dataclasses in, dataclasses out" boundary better than ORM
  sessions, and it is explicit and readable. The trigger enforces immutability even for direct
  SQL, which the spec requires ("the storage itself MUST refuse").
- **Alternatives**:
  - SQLAlchemy ORM (identity map and session state are unnecessary here).
  - `REVOKE UPDATE` (the container's DB user owns the table, and owners bypass grants).
  - Rules instead of triggers (rules are being phased out).

## R12. Worker runtime (`worker.py`)

- **Decision**:
  - **Client**: paho-mqtt 2.1 with `CallbackAPIVersion.VERSION2`, MQTT 3.1.1,
    `client_id="solaris-ingestor"` and `clean_session=True`. It subscribes with QoS 1 to
    `solaris/nodes/+/+` and `solaris/ha/nodes/+/online`, after connect and on every reconnect.
    The `cmd` topic is reserved: it is ignored by topic check, and the ACL already blocks it.
  - **Reconnect**: automatic (`reconnect_delay_set(1, 30)`).
  - **Threading**: the paho callback only puts `(topic, payload_bytes, received_at)` on a
    bounded `queue.Queue(maxsize=10_000)`. **One processing thread** handles messages in
    arrival order, which keeps per-node logic race-free.
  - **Storage outage**: while `save` fails, retry the same message with backoff (1 → 30 s),
    and let the queue absorb new arrivals. On overflow, the callback drops the message and
    counts it. On recovery, one audit `storage_outage` (critical) is written, with start, end
    and dropped count.
  - **Health**: the processing thread touches `/tmp/ingestor-alive` at least every 10 s while
    MQTT is connected and the last DB call succeeded. The compose healthcheck fails after 30 s
    without a touch.
  - **Logging**: one line per rejected or anomalous message at INFO, everything else at DEBUG,
    with no payload secrets.
- **Rationale**: this is the simplest design that is correct under load and outages.
  `received_at` is taken in the callback, which is the closest to arrival.
- **Alternatives**:
  - asyncio with `aiomqtt` (another library, and the team knows paho from Phase A).
  - Processing inside the paho thread (a slow database would stall keepalive).

## R13. Compose integration (`docker/`)

- **Decision**: the new services.
  - **`postgres`**: image pin (R1); `POSTGRES_DB=solaris`, `POSTGRES_USER=solaris`,
    `POSTGRES_PASSWORD` from `.env`; healthcheck `pg_isready -U solaris -d solaris`; port
    `127.0.0.1:${POSTGRES_PORT:-5432}`; init script `postgres/init/10-test-db.sql` (creates
    `solaris_test`).
  - **Volume**: data in the **named volume `solaris-pgdata`**, not a bind mount.
  - **`data-ingestor`**: built with `context: ..` and `dockerfile: ingestor/Dockerfile`.
    Environment:
    - `MQTT_HOST=mosquitto`, `MQTT_PORT=1883`, `MQTT_USER=observer`;
    - `MQTT_PASS=${MQTT_OBSERVER_PASSWORD:?…}`;
    - `DATABASE_URL=postgresql+psycopg://solaris:${POSTGRES_PASSWORD:?…}@postgres:5432/solaris`.

    It depends on `mosquitto` and `postgres` being healthy, uses `restart: unless-stopped`, and
    its entrypoint runs the migrations, then the worker.
- **Rationale**:
  - On Docker Desktop for Windows, a bind-mounted PostgreSQL data directory fails `initdb`'s
    ownership and permission checks. Mosquitto (D10 in feature 002) had the same class of
    problem.
  - `:?` makes a missing secret a clear compose error instead of a crash loop.
  - Binding to localhost lets the Operator use `psql` or a GUI without exposing the database
    to the LAN.
- **Alternatives**:
  - A bind mount under `docker/postgres/data` (permission failures on Windows).
  - Reading `.mqtt-credentials` through `env_file` (that file is optional; `.env` is the
    documented secret file).
  - A separate migrations service (one more container, VII).

## R14. Reporting CLI (`report.py`, FR-018, FR-025, SC-010)

- **Decision**:
  `docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report <cmd>`,
  where `<cmd>` is one of:
  - `delivery [--device ID] --since T --until T` gives per node: received, missing, not
    countable, and PDR = received ÷ (received + missing). Duplicates are not counted as
    received. Missing counts are attributed to the window of their `detected_at`.
  - `latency [--device ID] --since T --until T` gives count, mean, min, max, p50 and p95, from
    `battery`/`heartbeat` rows with a latency.
  - `stats --device ID` gives the current rolling statistics (last 50 values per metric).
  - `audit [--device ID] [--type T] --since T`.

  Output is an aligned table by default, or `--format csv` for the field-test report. The exact
  options are in [contracts/cli.md](contracts/cli.md).
- **Rationale**: the KPI owner gets reproducible numbers from raw rows (VIII), with the same
  NumPy code as the live service (R9).
- **Alternatives**: SQL views only (percentiles would duplicate NumPy logic in SQL); a
  dashboard (Phase E).

## R15. Continuous publisher mode (`simulator/publish_fixture.py`, FR-028–FR-030)

- **Decision**: new options `--loop`, `--nodes N` (node ids `sim-01…`), `--interval SEC`
  (default 5), `--drop-rate P` (0–1), `--gateway-clock-rate P` (0–1), `--count M` (stop after M
  messages per node; otherwise run until Ctrl-C) and `--seed S` (reproducible runs).

  Per node and tick:
  - **Messages**: `heartbeat` every tick, `battery` every tick, `location` every 10th tick.
  - **Sequence**: `seq_num` starts at 0 and increases per message; with probability `P` the
    message is **numbered but not sent** (it counts as skipped). A node's first and (with
    `--count`) last message are never skipped, so every skip is detectable.
  - **Battery**: starts at 100 % / 4.10 V, drains **0.01 %** per tick, with uniform ±0.01 V noise.
    *Changed during implementation (was 0.2 %)*: see the R9 trend finding.
  - **v0.2 fields**: `gw_received_at` = now; `timestamp` = now − latency, where latency is
    uniform 0.2–2.0 s, plus a 10–20 s spike with probability 1 %; location `timestamp` = now −
    10…120 s (the fix age). With probability `--gateway-clock-rate`: `timestamp_source:
    "gateway"` and `timestamp` = `gw_received_at`.

  Every message passes the shared validator (v0.2 once signed; before that, v0.2 fields are
  emitted only with `--contract 0.2`). On exit it prints per node: sent, skipped, first and last
  `seq_num`.
- **Rationale**: one file, already the team's mock (II). Exit counts make SC-003 checkable
  exactly.
- **Finding: manual tests through Home Assistant's `mqtt.publish` do not reach the
  ingestor.** The request keeps manual testing "centered on Home Assistant (`mqtt.publish`)".
  But HA publishes as the `homeassistant` broker user, which the ACL (feature 002) lets write
  only `homeassistant/#` and `solaris/ha/#`. A node message sent from HA's UI is therefore
  **silently dropped** by the broker. Manual node messages use `mosquitto_pub -u publisher` or
  this publisher instead. Widening the HA user's ACL was rejected: it would let HA impersonate
  nodes and break the single-writer rule of feature 002.
- **Alternatives**: a new simulator package (the request rejects it); random gaps in the
  ingestor tests only (they would not exercise MQTT end to end).

## R16. Test strategy

- **Decision**:
  - `pytest ingestor/tests` on the host runs everything against the in-memory repository, and
    skips the PostgreSQL contract tests with a clear reason.
  - `docker compose … run --rm data-ingestor pytest ingestor/tests` sets
    `TEST_DATABASE_URL=…/solaris_test`. Once per session, the PostgreSQL fixture rebuilds the
    schema (`DROP SCHEMA public CASCADE`, then `alembic upgrade head`). The immutability
    triggers do not block `DROP`. Tests isolate themselves with **unique `device_id`s** (a uuid
    suffix) and filter every query by them, so nothing needs to be truncated.
  - `test_repository_contract.py` is **one suite** with `@pytest.fixture(params=["memory",
    "postgres"])` (SC-008).
  - Spec scenarios map to tests one to one where they are logic: US2 AS1–AS4 →
    `test_sequence.py`; US3 AS1–AS3 → `test_models.py`; US5 AS1–AS2 → `test_stats.py`.
- **Rationale**: fast feedback without Docker, plus a real database in the same suite when
  available.
- **Alternatives**: testcontainers (adds a dependency, and needs Docker access from inside the
  test process); SQLite as a fake Postgres (JSONB, GIN and triggers differ).

## R17. Folder ownership (constitution IV)

- **Decision**: before the first implementation task, run `/speckit-constitution` for a
  **PATCH** (v2.0.1 → v2.0.2) that adds `ingestor/` to "Data & Home Assistant (Ron)". After the
  v0.2 sign-off, also update the "MQTT topics & payload" row of the contract table to
  `contracts/mqtt-v0.2.md`.
- **Rationale**: it is a clarification of ownership for a new folder, with no new principle.
  The constitution's own versioning makes that a PATCH.
- **Alternatives**: putting the service under `docker/` or `simulator/` to avoid the amendment
  (it mixes concerns, VII).
