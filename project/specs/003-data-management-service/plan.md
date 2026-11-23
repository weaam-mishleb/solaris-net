# Implementation Plan: Phase B – Extensible Data Management Service

**Branch**: `003-data-management-service` | **Date**: 2026-11-23 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/003-data-management-service/spec.md`

## Summary

A new Python service, `ingestor/`, joins the team Compose stack next to a PostgreSQL database.
It connects to Mosquitto as the read-only `observer` user. It also receives Home Assistant's
online/offline state per node.

For every node message, the ingestor:
1. **Validates** it with the shared contract validator (constitution III).
2. **Normalizes** it into a typed Pydantic v2 model. Declared fields become columns, and every
   other field goes into `extra_data` JSONB.
3. **Derives timing**: `latency_sec` for `battery`/`heartbeat`, and `location_age_sec` for
   `location`.
4. **Classifies the sequence number** as normal, gap, duplicate/out-of-order, reset or replay.
5. **Scores** voltage and latency against a NumPy sliding window (|z| > 2.5).
6. **Writes** the record, any audit entries, any missing-data event and the updated node state in
   one atomic step, through the abstract `TelemetryRepository`.

A small `ingestor.report` CLI gives the KPI owner per-node delivery ratio and latency
p50/p95 for any time window. The fixture publisher gains a `--loop` mode that generates
multi-node traffic with battery drain, skipped sequence numbers and unsynchronized clocks.

**Contract dependency (spec FR-009, option A)**: latency needs 2 new **optional** fields,
`gw_received_at` and `timestamp_source`. They are proposed as contract **v0.2**, an additive
minor version, in [contracts/mqtt-v0.2-amendment.md](contracts/mqtt-v0.2-amendment.md).
Latency work (US3) waits for sign-off. Everything else can start now.

## Technical Context

**Language/Version**: Python 3.12 (container `python:3.12.16-slim-trixie`); SQL (PostgreSQL 18);
Docker Compose v2 YAML.

**Primary Dependencies** (exact pins, verified 2026-11-23 with `pip index versions` and
`docker buildx imagetools inspect`, research R1):
- `postgres:18.7-trixie` (digest `sha256:eb63372c…41e1a`)
- `python:3.12.16-slim-trixie` (digest `sha256:5e2bdb1b…4fa5b`)
- `SQLAlchemy==2.0.58`, the latest 2.0.x (2.1 exists; the request names 2.0)
- `alembic==1.20.1`
- `psycopg[binary]==3.3.9`
- `pydantic==2.14.4`
- `numpy==2.5.5`
- `pytest==9.2.0`
- `paho-mqtt==2.1.0` and `jsonschema==4.25.1`, both unchanged from Phase A, so there is one pin
  per library across the project

**Storage**: PostgreSQL 18 in the named volume `solaris-pgdata`. It has 4 tables:
`telemetry_records`, `audit_logs`, `missing_data_events` and `node_state`
([data-model.md](data-model.md)). Migrations are Alembic, applied automatically on container
start.

**Testing**: pytest in `ingestor/tests/`:
- unit tests: models, stats, sequence logic, the worker handler with the in-memory repository;
- one **repository contract suite**, parametrized over `InMemoryTelemetryRepository` and
  `PostgresTelemetryRepository` (FR-027, SC-008).

PostgreSQL tests run against the throwaway database `solaris_test` inside the stack. The
quickstart scenarios B1–B12 cover end to end, with the shared validator extended for v0.2.

**Target Platform**: Developer laptops (Windows 11 / macOS / Linux) with Docker Desktop or
Engine. Later, the pilot LAN host.

**Project Type**: Long-running background service (MQTT consumer to database) with a reporting
CLI, inside the existing infrastructure-as-config project.

**Performance Goals**:
- Each message is stored within 2 s of arrival (SC-002).
- A 1 000-message burst from 10 nodes is absorbed with no loss.
- The stack is healthy in under 2 min with images present (SC-001).

**Constraints**:
- Read-only on MQTT; never publishes.
- Secrets only in `docker/.env` (git-ignored) with placeholders in `.env.example`.
- Exact pins (constitution V).
- Audit entries immutable (FR-020).
- Processing order is preserved per node.
- In-memory buffer of at most 10 000 messages during a storage outage.

**Scale/Scope**: up to 50 nodes (SRS pilot), about 4 messages per node per hour, roughly
1.75 M rows per year at full pilot scale. That is small for PostgreSQL, and there is no
retention policy in Phase B.

No item is left as NEEDS CLARIFICATION. All are resolved in [research.md](research.md) (R1–R17).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.* Constitution
**v2.0.1**.

| # | Principle | Pre-research | Post-design | Evidence / action |
|---|---|---|---|---|
| I | Contracts First | PASS (action) | PASS (action) | The 2 new fields are proposed as contract v0.2 ([amendment](contracts/mqtt-v0.2-amendment.md)), signed by the same 4 reviewers as v0.1 **before** US3 tasks start. The contract doc's own §5.3 vs "seq_num required in v0.2" conflict is raised as an open question, not resolved silently (R3) |
| II | Work Against Mocks | PASS | PASS | The `--loop` fixture publisher mocks the Gateway, and every message it sends passes the shared validator. `InMemoryTelemetryRepository` mocks storage. No hardware is needed |
| III | Single Source of Truth | PASS | PASS | Topic grammar, field ranges and formats come only from `contracts/` (schema plus `validate_examples.py`), imported by the ingestor and the publisher. The Pydantic models declare only column types and never repeat ranges (R4, R5). Audit event types are one Python enum mirrored by one DB `CHECK` from the same list in the migration |
| IV | Layer Ownership | **FAIL → action** | **PASS** | `ingestor/` is a new top-level folder. Done 2026-11-23: constitution PATCH **v2.0.2** adds `ingestor/` to "Data & Home Assistant (Ron)" (R17). Contract files change only through the v0.2 sign-off |
| V | Reproducible Environments | PASS | PASS | All images and libraries pinned (R1). `POSTGRES_PASSWORD` and `MQTT_OBSERVER_PASSWORD` come from `docker/.env`, with placeholders in `.env.example`, and compose fails fast if they are missing. `ingestor/README.md` documents run and test |
| VI | Observability & Integrity | PASS (deviation narrowed) | PASS | Each record stores the ingestor receive time `received_at` (constitution VI.3) next to `gw_received_at`. Missing, duplicate and late messages are detected and counted (FR-013–FR-018). Residual deviation from Phase A: `seq_num` stays optional (v0.2 does not make it required, R3), so un-numbered messages are reported as "not countable" |
| VII | Simplicity | PASS (justified) | PASS (justified) | Two new services, a repository abstraction with 2 implementations, Alembic and a 4th table are justified in Complexity Tracking. One process, one processing thread, no message broker or ORM-level async. Statistics are plain NumPy functions |
| VIII | Measurable Outcomes | PASS | PASS | Makes **Packet Delivery Ratio** and **latency** measurable (spec *KPI impact*). Reproducible with `python -m ingestor.report` from stored raw rows (R14). Quickstart B-runs record raw data |

**Gate: PASS**. The IV action is done (constitution v2.0.2). Open: the contract v0.2 sign-off
that gates US3 (I). Complexity is justified (VII).

## Project Structure

### Documentation (this feature)

```text
specs/003-data-management-service/
├── plan.md                     # This file
├── research.md                 # Phase 0: decisions R1–R17
├── data-model.md               # Phase 1: tables, models, state machines, audit catalogue
├── quickstart.md               # Phase 1: validation scenarios B1–B12
├── contracts/
│   ├── README.md               # what each contract here is and who signs it
│   ├── mqtt-v0.2-amendment.md  # proposed contract v0.2 delta (for team sign-off)
│   ├── repository.md           # TelemetryRepository interface: methods and behaviour
│   └── cli.md                  # ingestor.report and publish_fixture --loop interfaces
├── checklists/requirements.md
└── tasks.md                    # /speckit-tasks
```

### Source Code (repository root = `project/`)

```text
ingestor/                               # Ron (after constitution PATCH, R17)
├── README.md                           # what, run, test, report
├── Dockerfile                          # python:3.12.16-slim-trixie; build context = project/
├── Dockerfile.dockerignore             # keeps .venv, HA/Mosquitto state, specs out of the context
├── requirements.txt                    # exact pins (R1)
├── alembic.ini
├── entrypoint.sh                       # alembic upgrade head && exec python -m ingestor.worker
├── __init__.py
├── config.py                           # env settings (MQTT_*, DATABASE_URL, thresholds)
├── models/
│   ├── __init__.py
│   └── telemetry.py                    # Pydantic v2: Base/Battery/Heartbeat/Location (extra="allow");
│                                       #   latency_sec vs location_age_sec (R5)
├── analytics/
│   ├── __init__.py
│   └── stats.py                        # NumPy: window stats, percentiles, min-max, z-score (R9)
├── storage/
│   ├── __init__.py
│   ├── base.py                         # TelemetryRepository ABC + record/result dataclasses (R10)
│   ├── memory.py                       # InMemoryTelemetryRepository (FR-027)
│   └── postgres.py                     # PostgresTelemetryRepository, SQLAlchemy 2.0 Core (R11)
├── migrations/
│   ├── env.py                          # reads DATABASE_URL
│   ├── script.py.mako
│   └── versions/0001_initial.py        # 4 tables, indexes, audit immutability trigger
├── worker.py                           # MQTT observer subscriber; sequence/clock/online logic;
│                                       #   audit building; processing thread (R6–R8, R12)
├── report.py                           # CLI: delivery, latency, stats, audit (R14)
└── tests/
    ├── conftest.py                     # repo fixture parametrized: memory, postgres (if TEST_DATABASE_URL)
    ├── test_models.py                  # normalization, extras, UTC, selective timing
    ├── test_stats.py                   # window stats, percentiles, min-max, z, edge cases
    ├── test_sequence.py                # gap / duplicate / reset / wrap / replay / restart
    ├── test_repository_contract.py     # one suite, both implementations; audit immutability
    └── test_worker.py                  # handler end-to-end on memory repo, online/clock audits

contracts/                              # jointly owned; changed only via v0.2 sign-off (R3)
├── mqtt-v0.2.md                        # delta over v0.1 + sign-off table
├── schemas/mqtt-v0.2.schema.json       # v0.1 schema + gw_received_at, timestamp_source
├── examples/v0.2/{valid,invalid}/      # new fixtures; v0.1 fixtures must still pass v0.2
└── validate_examples.py                # version-aware; base-only check for unknown types

docker/                                 # Ron
├── docker-compose.yml                  # + postgres, + data-ingestor
├── .env.example                        # + POSTGRES_PASSWORD, MQTT_OBSERVER_PASSWORD, POSTGRES_PORT
├── postgres/init/10-test-db.sql        # creates solaris_test on first init
└── README.md                           # new services, env vars, reset of the DB volume

simulator/                              # Ron
├── publish_fixture.py                  # + --loop --nodes --drop-rate --interval --gateway-clock-rate --count --seed
└── README.md

docs/validation/<date>-phase-b.md       # recorded quickstart results (constitution VIII)
```

**Structure Decision**: This follows the requested `ingestor/` layout with 4 additions, each
required by the spec:
- `storage/memory.py`, the second implementation that proves decoupling (FR-027);
- `report.py`, for the KPI queries (FR-018, FR-025);
- `config.py`, one place for settings and thresholds (III);
- `migrations/` with its `alembic.ini`.

The sequence, clock and online logic stays in `worker.py`, as requested, but as **pure
functions** separated from the MQTT loop, so `test_sequence.py` needs no broker. The image is
built from `project/` as context, so the ingestor imports the same `contracts/` validator as the
publisher. The Dockerfile-specific ignore file keeps that context small without adding a
root-level file.

## Complexity Tracking

| Item | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Two new Compose services (`postgres`, `data-ingestor`) | Long-term history and KPIs need a database and a consumer that runs all the time (spec US1, FR-001) | HA recorder/SQLite: HA purges history (10 days by default), keeps no extra fields and cannot express gap or audit logic. A cron script polling retained messages misses everything between polls |
| `TelemetryRepository` abstraction with 2 implementations | Explicit request and FR-026/027: storage must be swappable for v0.2+ (TimescaleDB/Elasticsearch). The in-memory implementation also makes unit tests DB-free (II) | Direct SQLAlchemy calls from the worker: storage could not be swapped, and every test would need PostgreSQL |
| Alembic migrations | FR-002: schema created and upgraded automatically without data loss. v0.2+ will add columns | `metadata.create_all()`: creates but never upgrades, which breaks FR-002 at the first schema change |
| 4th table `node_state` (not in the request's 3) | FR-013/FR-021: last `seq_num`, last time source and last online state must survive restarts after counter resets (R8) | Deriving from `MAX(seq_num)`: wrong after a counter reset or wrap, and gives no online/clock state |
| Contract v0.2 amendment (copied schema plus new fixtures) | Constitution I with option A. The validator needs one complete schema per version | A `$ref` from v0.2 to v0.1 across files: needs a `referencing` registry for little gain. Additivity is instead proven by running every v0.1 fixture against v0.2 |
| **VI residual deviation**: `seq_num` still optional | Making it required is a **major** change under contract §5.4, although §5 says "planned required in v0.2". This is raised as an open question (R3) | Requiring it in v0.2 silently breaks §5.4 and every v0.1 publisher |
