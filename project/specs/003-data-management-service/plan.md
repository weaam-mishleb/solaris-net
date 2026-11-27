# Implementation Plan: Phase B – Extensible Data Management Service

**Branch**: `003-data-management-service` | **Date**: 2026-11-23, revised 2026-11-23 after
Yair's review (spec decisions D1–D3) | **Spec**: [spec.md](spec.md)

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
4. **Classifies the sequence number** (`seq_num` = epoch × 65 536 + per-boot counter, D3; the
   per-boot counter wraps into the next epoch, A4) as next, gap within a boot, duplicate/late,
   reset (`reboot`, `backward`, `zero`, `forward_jump`), or replay (R7).
5. **Scores** voltage and latency against a NumPy sliding window (|z| > 2.5).
6. **Writes** the record, any audit entries, any missing-data event and the updated node state in
   one atomic step, through the abstract `TelemetryRepository`.

A small `ingestor.report` CLI gives the KPI owner per-node delivery ratio and latency
p50/p95 for any time window. The fixture publisher gains a `--loop` mode that generates
multi-node traffic with battery drain, skipped sequence numbers, reboots, unsynchronized clocks
and store-and-forward delays.

**Contract (revised, D1)**: latency uses `gw_received_at` and `timestamp_source`, which contract
**v0.1 §5.5** already defines and the Gateway already sends. No contract v0.2, no sign-off gate.
`gw_received_at` is the first device off the mesh, so latency is **mesh latency** (D2, R18).
Three in-place v0.1 contract changes remain for the reviewers: the common-fields check
(FR-031), the §5.5 wording of `gw_received_at` (FR-032) and of `seq_num` (FR-033) (R3).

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
quickstart scenarios B1–B14 cover end to end.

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

No item is left as NEEDS CLARIFICATION. All are resolved in [research.md](research.md) (R1–R18).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.* Constitution
**v2.0.3** (`contracts/mqtt-v0.1.md`, all listed reviewers approve).

| # | Principle | Pre-research | Post-design | Evidence / action |
|---|---|---|---|---|
| I | Contracts First | PASS (action) | PASS (action) | Revised (D1): the 2 timing fields are already in v0.1 §5.5; no new version. The 3 remaining contract changes (FR-031–FR-033) go through the reviewers in the contract header before they are merged into `contracts/`. Per the constitution's procedure, T085 records D2/D3 and Yair's answers A1–A4 in contract §7 (answered entries) and proposes the §5.5 wording **before** T072 codes the new `seq_num` rule (R3) |
| II | Work Against Mocks | PASS | PASS | The `--loop` fixture publisher mocks the Gateway, and every message it sends passes the shared validator. `InMemoryTelemetryRepository` mocks storage. No hardware is needed |
| III | Single Source of Truth | PASS | PASS | Topic grammar, field ranges and formats come only from `contracts/` (schema plus `validate_examples.py`), imported by the ingestor and the publisher. The Pydantic models declare only column types and never repeat ranges (R4, R5). Audit event types are one Python enum mirrored by one DB `CHECK` from the same list in the migration |
| IV | Layer Ownership | **FAIL → action** | **PASS** | `ingestor/` is a new top-level folder. Done 2026-11-23: constitution PATCH **v2.0.2** adds `ingestor/` to "Data & Home Assistant (Ron)" (R17). Contract files change only with their reviewers (FR-031–FR-033) |
| V | Reproducible Environments | PASS | PASS | All images and libraries pinned (R1). `POSTGRES_PASSWORD` and `MQTT_OBSERVER_PASSWORD` come from `docker/.env`, with placeholders in `.env.example`, and compose fails fast if they are missing. `ingestor/README.md` documents run and test |
| VI | Observability & Integrity | PASS (deviation narrowed) | PASS | Each record stores the ingestor receive time `received_at` (constitution VI.3) next to `gw_received_at`. Missing, duplicate and late messages are detected and counted (FR-013–FR-018). `seq_num` stays optional, so un-numbered messages (today: all real Gateway traffic, until G2/FR-033) are reported as "not countable". Gaps are counted within a boot; reboots are visible, not counted as loss (R7) |
| VII | Simplicity | PASS (justified) | PASS (justified) | Two new services, a repository abstraction with 2 implementations, Alembic and a 4th table are justified in Complexity Tracking. One process, one processing thread, no message broker or ORM-level async. Statistics are plain NumPy functions |
| VIII | Measurable Outcomes | PASS | PASS | Makes **Packet Delivery Ratio** and **latency** measurable (spec *KPI impact*). Reproducible with `python -m ingestor.report` from stored raw rows (R14). Quickstart B-runs record raw data |

**Gate: PASS**. IV done (constitution v2.0.2). I: no gate on US3 any more; the contract work
FR-031–FR-033 needs reviewer agreement before it is merged (it does not block the ingestor).
Complexity is justified (VII).

## Project Structure

### Documentation (this feature)

```text
specs/003-data-management-service/
├── plan.md                     # This file
├── research.md                 # Phase 0: decisions R1–R18
├── data-model.md               # Phase 1: tables, models, state machines, audit catalogue
├── quickstart.md               # Phase 1: validation scenarios B1–B14
├── contracts/
│   ├── README.md               # what each contract here is and who signs it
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

contracts/                              # jointly owned; changes need the header's reviewers (R3)
├── mqtt-v0.1.md                        # §5.5 wording: gw_received_at (FR-032), seq_num (FR-033)
├── schemas/mqtt-v0.1.schema.json       # seq_num description (FR-033)
├── examples/v0.1/valid/                # + location with gw_received_at (fix age), if missing
└── validate_examples.py                # + validate_common_fields() for unknown types (FR-031)

docker/                                 # Ron
├── docker-compose.yml                  # + postgres, + data-ingestor
├── .env.example                        # + POSTGRES_PASSWORD, MQTT_OBSERVER_PASSWORD, POSTGRES_PORT
├── postgres/init/10-test-db.sql        # creates solaris_test on first init
└── README.md                           # new services, env vars, reset of the DB volume

simulator/                              # Ron
├── publish_fixture.py                  # + --loop --nodes --interval --drop-rate --count --seed
│                                       #   --reboot-rate --gateway-clock-rate --forward-nodes --forward-delay --epoch
├── .sim-state.json                     # per-node boot counters between runs (git-ignored, R15)
├── test_phase_b_dummy.py               # live demo, 14 cases with PASS/FAIL (numbering per D3)
├── map_demo.py                         # nodes on the HA map (numbering per D3)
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
| `TelemetryRepository` abstraction with 2 implementations | Explicit request and FR-026/027: storage must be swappable in later phases (TimescaleDB/Elasticsearch). The in-memory implementation also makes unit tests DB-free (II) | Direct SQLAlchemy calls from the worker: storage could not be swapped, and every test would need PostgreSQL |
| Alembic migrations | FR-002: schema created and upgraded automatically without data loss. later contract fields will add columns | `metadata.create_all()`: creates but never upgrades, which breaks FR-002 at the first schema change |
| 4th table `node_state` (not in the request's 3) | FR-013/FR-021: last `seq_num`, last time source and last online state must survive restarts after counter resets (R8) | Deriving from `MAX(seq_num)`: wrong after a counter reset or wrap, and gives no online/clock state |
| **VI residual deviation**: `seq_num` still optional | Making it required is a **major** change under contract §5.4. With D3 the field's meaning is being redefined in place (FR-033); requiring it is left to a later major version | Requiring it in v0.2 silently breaks §5.4 and every v0.1 publisher |
