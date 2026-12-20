# ingestor/ – Solaris Net data management service (Phase B)

Owner: Ron (Data & HA). Spec, plan and design: `../specs/003-data-management-service/`.

`data-ingestor` is a Compose service. It listens to MQTT as the **read-only `observer`** user and
keeps every node message as permanent history in PostgreSQL. It also:
- tracks each node's `seq_num` (order, duplicates, reboots) and keeps every **seq gap** for analysis:
  a gap is **not** a lost message (contract v0.1 §5.5 after #29: seq also advances on frames with no
  topic, retries and ACKs). The field-test PDR comes from `tools/kpi/link_report.py` on the Gateway
  USB log; `report delivery` gives the **reporting rate at HQ** (LOCATION cycles received ÷ expected);
- keeps an append-only, tamper-proof **audit trail**;
- computes **mesh latency** (`gw_received_at − timestamp` on `battery` and `heartbeat` when
  `timestamp_source` is `"node"`, contract v0.1 §5.5; `location_age_sec` on `location`) and flags
  sudden voltage and latency changes with a z-score on a sliding window;
- stores **polls and poll answers** (contract v0.2, #53);
- answers KPI questions with a small report CLI (`delivery`, `latency`, `stats`, `audit`, `tags`, `sensors`,
  `polls`).

`data-ingestor` itself never publishes anything; the companion service `data-kpi` (`kpi.py`)
publishes the live network KPI snapshot as `datapublisher` (see below).

## Layout

| Path | Role |
|---|---|
| `models/telemetry.py` | Pydantic v2 message models (`battery`, `heartbeat`, `location`, `sensors`). Declared fields become columns; everything else goes to `extra_data` |
| `analytics/stats.py` | NumPy statistics: window stats, p50/p95, min-max scaling, z-score anomaly rule |
| `analytics/cycles.py` | Per-node LOCATION report-cycle slots (`location_cycles`) for `report delivery` and `data-kpi` |
| `analytics/polls.py` | Per-node poll results (answered, missed, delay and RSSI/SNR medians) for `report polls` and `export` |
| `storage/base.py` | The `TelemetryRepository` interface and the dataclasses that cross it |
| `storage/memory.py` | In-memory implementation (tests, decoupling proof) |
| `storage/postgres.py` | PostgreSQL implementation (SQLAlchemy 2.0 Core, psycopg 3) |
| `migrations/` | Alembic (`0001_initial` through `0006_polls`): tables and immutability triggers |
| `worker.py` | MQTT subscriber, message pipeline (`Handler`), sequence/clock/online logic, processing thread |
| `report.py` | `python -m ingestor.report`: delivery, latency, stats, audit, tags, sensors, polls, export |
| `kpi.py` | `python -m ingestor.kpi` (`data-kpi`): periodic network KPI publisher on `solaris/data/network/stats` |
| `config.py` | Settings and thresholds, and the only place that picks a storage back end |

Dependencies point one way: `worker → models, analytics, storage.base`;
`storage.postgres → storage.base`. A test checks that `worker`, `models`, `analytics` and
`report` never import SQLAlchemy or psycopg.

## What happens to one message

1. Parse JSON. Non-UTF-8, non-JSON or non-object payloads → `message_rejected` audit.
2. Validate with the shared contract validator (`../contracts/validate_examples.py`). If it fails
   → `message_rejected` audit naming the fields; nothing is stored. Numbers sent as text
   (`"3.7"`) are rejected, as the contract says.
3. Drop it silently if the same (node, type, timestamp, seq_num) is already stored. Retained
   messages are re-delivered on every reconnect.
4. Build the typed model. Unknown fields (`rssi`, `temperature`, …) go to `extra_data`.
5. First message of a node → `node_onboarded`. Clock-source transitions (`timestamp_source`:
   `"node"` ↔ `"gateway"`, absent means `"node"`) → `clock_unsynchronized` (warning) /
   `clock_resynchronized` (info), once per change.
6. Compute **mesh latency** (`gw_received_at − timestamp`, clamped ≥ 0) on `battery` and `heartbeat`
   when `gw_received_at` is present and `timestamp_source` is `"node"` (contract v0.1 §5.5, D2); for
   `location`, store that delta as `location_age_sec` and leave latency NULL. Store-and-forward
   batches arriving minutes later keep their original `gw_received_at` and in-order `seq_num`, so
   they cause no false gaps, duplicates or latency inflation (`received_at − gw_received_at` holds
   the HQ arrival delay, counted by `late_count` above 90 s).
7. Classify `seq_num` (`epoch × 65 536 + seq`, D3/A4) against the node's last one:
   - `d == 1`: `next` (also across the `e:65 535 → (e+1):0` wrap);
   - newer `epoch`: `sequence_reset` (`reason: reboot`, info, no gap);
   - older `epoch`: `sequence_reset` (`reason: backward`, info);
   - same `epoch`: `0` after higher → `sequence_reset` (`reason: zero`, info); `1 < d ≤ 1000` → seq
     gap row in `missing_data_events` and an INFO `seq_gap` audit (`skipped_count`, `epoch`; not a
     loss, contract #29); `d > 1000` → `sequence_reset` (`reason: forward_jump`, warning);
     `−1000 ≤ d ≤ 0` → late/duplicate (stored with `"_ingest": {"duplicate": true}`);
     `d < −1000` → `sequence_reset` (`reason: backward`, info);
   - a `sensors` message with the last `seq_num` (`d = 0`) and another timestamp is one more sample of the
     same radio frame (SENSOR_BATCH, binary contract OQ-14), not a duplicate: stored with
     `"_ingest": {"frame_repeat": true}`, and the frame counts once for delivery.
8. Score voltage and mesh latency against the node's last 50 values; |z| > 2.5 → `anomaly`.
9. Save record (plus any `sensor_readings`), audits, seq gap row and node state in **one transaction**.

Home Assistant's `solaris/ha/nodes/<id>/online` state gives `node_online`, `node_offline` or
`node_removed`, only when it changes. Restarts are therefore silent.

**Tag messages** (`solaris/tags/<tag_id>/location`, contract §3.5, specs/005 US0) are validated
the same way and stored one row each in `tag_sightings` (migration `0002_tag_sightings`); only an
exact re-delivery (same tag, node, timestamp, `seq_num`) is skipped. Their `seq_num` is the
TAG_REPORT frame's and counts for the node in `heard_by`: the first tag of a frame advances the
node's sequence (gaps and resets as above), the other tags of that frame are stored with
`frame_repeat = true`, raise no audit and are not counted again, so each frame counts once for
its `heard_by` (contract §3.5).

## Run

It starts with the stack (from `project/`):

```bash
docker compose -f docker/docker-compose.yml up -d --build    # migrations run automatically
docker compose -f docker/docker-compose.yml logs -f data-ingestor
```

`docker/.env` needs `POSTGRES_PASSWORD` and `MQTT_OBSERVER_PASSWORD` (see `../docker/README.md`).

| Variable | Set by | Meaning |
|---|---|---|
| `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASS` | compose | broker connection (`observer`) |
| `DATABASE_URL` | compose | `postgresql+psycopg://solaris:…@postgres:5432/solaris` |
| `TEST_DATABASE_URL` | compose | throwaway `solaris_test` database for the tests |
| `LOCATION_INTERVAL_S` | `.env` / compose | default `30` (field-test `edge_demo` interval; `60` with 4 nodes): expected LOCATION cycles |
| `LOG_LEVEL` | `INGESTOR_LOG_LEVEL` in `.env` | default `INFO`: one line per rejected or anomalous message |

Thresholds (window 50, minimum 10 samples, |z| > 2.5, reset jump 1000, buffer 10 000 messages)
are constants in `config.py`.

**Health**: the container is healthy while it is connected to MQTT and the database answers. If
the database goes away, messages wait in memory (up to 10 000) and are retried. A
`storage_outage` audit with start, end and dropped count is written once it is back.

## Reports

```bash
R="docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report"
$R delivery --since 2026-11-23T10:00Z [--until …] [--device sim-01] [--interval-s 30] [--format csv]
                   # per node: LOCATION msgs, cycles received / expected, reporting_rate,
                   # received, seq_skipped (not losses), uncountable; NOT the radio PDR
$R latency  --since 2026-11-23T10:00Z            # mesh latency: count, mean, min, max, p50, p95
$R stats    --device sim-01                      # the live window: mean, min, max, std, latest
$R audit    --since 2026-11-23T10:00Z [--type seq_gap]
$R tags     --since 2026-11-27T08:00Z [--tag 0000a1b2] [--device sm-1] [--latest] [--format csv]
```

`tags` lists tag sightings (field test, contract §3.5): every stored message, or with `--latest`
the newest per tag, which gives the tag detection and placement KPIs of spec 004.

Times are ISO-8601, UTC when no offset is given. Exit codes: 0 ok, 2 bad arguments,
3 database unreachable. Full description: `../specs/003-data-management-service/contracts/cli.md`.

## SQL access

From the host, the database is on `127.0.0.1:${POSTGRES_PORT:-5432}` (user `solaris`). Or:

```bash
docker compose -f docker/docker-compose.yml exec postgres psql -U solaris -d solaris
```

```sql
SELECT * FROM telemetry_records WHERE extra_data ? 'temperature';          -- by field name
SELECT * FROM telemetry_records WHERE extra_data @> '{"rssi": -97}';       -- by name and value
SELECT * FROM missing_data_events ORDER BY detected_at DESC LIMIT 20;   -- seq gaps (missing_count = skipped)
```

`audit_logs` and `missing_data_events` refuse `UPDATE`, `DELETE` and `TRUNCATE` (trigger
`solaris_forbid_change`), even for the table owner.

## Test

```bash
# host (fast; PostgreSQL tests are skipped with the reason shown):
.venv/Scripts/pip install -r ingestor/requirements.txt        # Linux/macOS: .venv/bin/pip
.venv/Scripts/python -m pytest ingestor/tests

# inside the stack (both storage back ends):
docker compose -f docker/docker-compose.yml run --rm --no-deps --entrypoint "" data-ingestor \
  python -m pytest ingestor/tests -p no:cacheprovider
```

All latency and clock-source tests run unconditionally against contract v0.1 §5.5 (there are zero
`xfail` markers).

## Adding a storage back end

Nothing outside `storage/` changes:
1. Add a class implementing `TelemetryRepository` (`storage/base.py`), following the rules in
   `../specs/003-data-management-service/contracts/repository.md`.
2. Add one entry to `BACKENDS` and the `repo` fixture in `tests/conftest.py`. The whole contract
   suite then runs against it.
3. Add one branch to `config.make_repository()` for its URL scheme.

## Schema changes

Add a migration in `migrations/versions/` (never edit an applied one), then add the column to
`storage/postgres.py`, the field to the dataclass and to the model. New contract fields need no
migration: they land in `extra_data` automatically.

## Seq gaps and delivery (contract #29, 2026-11-26)

A `seq_num` gap within a boot is recorded, never interpreted: one row in `missing_data_events`
(the table keeps its name; read it as "seq gaps", `missing_count` = values skipped) and one INFO
`seq_gap` audit (`previous_seq`, `received_seq`, `skipped_count`, `seq_gap_id`). Older rows may
carry the former WARNING `sequence_gap`; migration `0003_seq_gap_audit` allows the new type.
Delivery for the field test: `python tools/kpi/link_report.py usb-<date>.jsonl` (Gateway USB log,
`gateway/publish.py --serial … --log …`). At HQ, `report delivery` counts LOCATION cycles by the
node's own timestamp, so frames the Gateway held until its clock synced, or sent in a burst after an
outage, land in their own cycle (`LOCATION_INTERVAL_S`, default 30 s for the field test's edge_demo build, 60 s with 4 nodes, or `--interval-s`).

## Node sensor readings (`solaris/nodes/<id>/sensors`, specs/005 US11)

A valid `sensors` message (contract §3.6) is stored once in `telemetry_records` (as every type) and
as one row per reading in `sensor_readings` (migration `0004_sensor_readings`, append-only):
`sensor_id`, `name`, `unit`, `value` (NULL = a failed reading, never 0). A duplicate message stores
nothing new. Read them back:

```bash
python -m ingestor.report sensors --since 2026-11-29T00:00Z                     # every reading
python -m ingestor.report sensors --since 2026-11-29T00:00Z --latest --device map-01 --format csv
```

`--latest` gives the newest reading of each node and `sensor_id`. Tests: `ingestor/tests/test_sensors.py`
(the pipeline cases skip until the contract with `sensors` is in `contracts/`).

## Polls and answers (contract v0.2, #53, SCRUM-57)

Contract v0.2 was approved (#53, 09.12): the default `acl` lets `publisher` write both topics. The
dev feed `simulator/tools/poll_feed.py` (fake nodes) still publishes to a local broker only. The ingestor subscribes to `solaris/gateway/+/poll` (the `observer` reads `solaris/#` under
both ACLs); `poll_response` arrives under `solaris/nodes/+/+`.

Migration `0006_polls` adds two append-only tables:
- `polls`: one row per `poll` (`gateway_id`, `poll_id`, `sent_ts`, `interval_s`, `received_at`). Key
  (`gateway_id`, `poll_id`, `sent_ts`), because `poll_id` restarts with every Gateway run.
- `poll_responses`: one row per answer (`response_delay_ms`, Gateway `rssi`/`snr`, optional
  `node_rssi`/`node_snr`, `percentage`, `name`, …) plus `poll_ref`, the `polls` row it answers. Key
  (`device_id`, `poll_id`, `gw_received_at`).

A retained poll or answer re-delivered after a restart is skipped. Neither message onboards a node or
touches node state, sequence or latency: they are not v0.1 telemetry, and the Gateway is not a node.

**Matching.** A `poll_response` names no Gateway. It is matched to the latest stored poll with its
`poll_id` whose window holds the answer: `sent_ts <= gw_received_at < sent_ts + 2 × interval_s`. After a
Gateway restart the new run's poll is the latest, so an answer never matches the old run. An answer with
no such poll (e.g. the ingestor started after the poll) is stored with `poll_ref` NULL and an INFO
`poll_unmatched` audit, never rejected.

```bash
python -m ingestor.report polls --since 2026-12-10T10:00Z [--device f0000001] [--format csv]
                   # per node: polls, answered, missed, answer_rate, delay median/max (ms),
                   # Gateway and node RSSI/SNR medians, unmatched answers
python -m ingestor.report polls --since 2026-12-10T10:00Z --answers --format csv   # every answer
```

A node is counted per Gateway from the first poll of it that it answered (a poll names no targets; HA's
SCRUM-58 rule), against the polls whose match window (2 × `interval_s`) closed before `--until`; answers
with no stored poll, or whose poll is before `--since`, are counted apart. The ingestor rejects
`interval_s` above one day and `response_delay_ms` above 2³¹−1 (the draft schema sets no maximum). `export` also writes `polls.csv`,
`poll_responses.csv` and a `polling` section in `summary.json`. The per-distance radio analysis stays
in the Gateway's `rssi_report.py`. Tests: `ingestor/tests/test_polls.py`. The case that feeds Yair's
`poll_demo()` through the ingestor needs PR #54 (or `SOLARIS_GATEWAY_POLLING_DIR`).

## Live KPIs for Home Assistant (`python -m ingestor.kpi`, service `data-kpi`)

Every `KPI_PERIOD_S` (60, at most 60: HA expires the sensors after 120 s) it publishes, retained,
QoS 1, MQTT v5, as `datapublisher`, on `solaris/data/network/stats` (specs/005
`contracts/kpi-topic.md`): `reporting_rate_pct` with `cycles_received`/`cycles_expected` (the TOTAL
row of `report delivery` over `[now − KPI_WINDOW_MIN, now)`), `seq_gap_skipped` (diagnostic, not
losses), `latency_p50_s`/`latency_p95_s`/`latency_samples` (as `report latency` ALL) and
`store_forward_count` (HQ arrival more than `KPI_LATE_THRESHOLD_S` = 90 s after `gw_received_at`).
It never computes delivery from `seq_num` gaps (contract #29); the official field-test PDR is
`tools/kpi/link_report.py`. The heartbeat `/tmp/kpi-alive` is touched only after a successful
PUBACK; an ACL denial (0x87) is logged as an error and the service turns unhealthy. Setup (the
`datapublisher` password, the dev ACL): `docker/README.md`. Tests: `ingestor/tests/test_kpi.py`.

