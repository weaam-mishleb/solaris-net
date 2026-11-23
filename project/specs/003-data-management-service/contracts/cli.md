# Contract: command-line interfaces

## 1. `python -m ingestor.report` (KPI owner, Operator): research R14

Run inside the stack:
`docker compose -f docker/docker-compose.yml exec data-ingestor python -m ingestor.report <command> [options]`

Times are ISO-8601. A value without an offset is read as UTC. Windows are half-open
`[since, until)`; `--until` defaults to now. Every command accepts `--format table|csv`
(default `table`). Exit code: 0 on success, 2 on bad arguments, 3 if the database is
unreachable.

| Command | Options | Output columns |
|---|---|---|
| `delivery` | `--since T` (required), `--until T`, `--device ID` | `device_id, received, missing, uncountable, pdr` (pdr with 4 decimals, empty if undefined), plus a `TOTAL` row |
| `latency` | `--since T` (required), `--until T`, `--device ID` | `device_id, count, mean_s, min_s, max_s, p50_s, p95_s` (3 decimals), plus `ALL` |
| `stats` | `--device ID` (required) | per metric (`voltage`, `latency`): `count, mean, min, max, std, p50, p95, latest, scaled` (p50/p95 for latency only) |
| `audit` | `--since T` (required), `--until T`, `--device ID`, `--type EVENT` | `occurred_at, event_type, severity, device_id, details` (details as compact JSON) |

Example:

```text
$ python -m ingestor.report delivery --since 2026-11-23T10:00Z --until 2026-11-23T11:00Z
device_id  received  missing  uncountable  pdr
sim-01          654       71            0  0.9021
sim-02          649       76            0  0.8952
TOTAL          1303      147            0  0.8986
```

## 2. `simulator/publish_fixture.py --loop` (developers): research R15

Phase A usage is unchanged when `--loop` is absent (FR-030). New options:

| Option | Default | Meaning |
|---|---|---|
| `--loop` | off | continuous mode |
| `--nodes N` | 3 | simulated nodes `sim-01` … `sim-NN` |
| `--interval SEC` | 5 | seconds between ticks (each node sends `heartbeat` and `battery` per tick, and `location` every 10th tick) |
| `--drop-rate P` | 0 | 0–1, the share of messages numbered but **not sent** (a sequence gap) |
| `--gateway-clock-rate P` | 0 | 0–1, the share of messages with `timestamp_source: "gateway"` |
| `--count M` | unlimited | stop after M ticks per node |
| `--seed S` | random | reproducible run |
| `--contract 0.1\|0.2` | newest signed | `0.1` omits `gw_received_at` and `timestamp_source` |

Connection options (`--host`, `--port`, `--user`, `--password`) and the `SOLARIS_*` environment
variables are as in Phase A.

**Exit summary** (stdout, also on Ctrl-C), one line per node:

```text
node    sent  skipped  first_seq  last_seq
sim-01   654       71          1       725
```

Every message is checked with the shared contract validator before it is sent. If a check
fails, the run aborts with exit code 1, because that is a bug in the simulator.

Behaviour that keeps the summary exact and the data realistic (found during implementation):
- `seq_num` starts at **0** on every run, like a freshly booted node (FR-016), so a re-run gives
  one `sequence_reset` per node instead of a burst of "late" duplicates.
- A node's first message, and with `--count` its last message, are never skipped: a gap is only
  detectable between two delivered messages. So `skipped` equals the service's `missing`.
- Battery drains 0.01 % per tick (research R15).
