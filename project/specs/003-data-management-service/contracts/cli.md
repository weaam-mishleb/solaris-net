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
| `delivery` | `--since T` (required), `--until T`, `--device ID`, `--interval-s SEC` (default `LOCATION_INTERVAL_S=30`) | `device_id, location_msgs, cycles_received, cycles_expected, reporting_rate, received, seq_skipped, uncountable` (`reporting_rate` with 4 decimals; `seq_skipped` = `seq_num` values skipped, not losses per contract #29; official PDR is `tools/kpi/link_report.py`), plus a `TOTAL` row |
| `latency` | `--since T` (required), `--until T`, `--device ID` | `device_id, count, mean_s, min_s, max_s, p50_s, p95_s` (3 decimals), plus `ALL` |
| `stats` | `--device ID` (required) | per metric (`voltage`, `latency`): `count, mean, min, max, std, p50, p95, latest, scaled` (p50/p95 for latency only) |
| `audit` | `--since T` (required), `--until T`, `--device ID`, `--type EVENT` | `occurred_at, event_type, severity, device_id, details` (details as compact JSON) |
| `tags` | `--since T` (required), `--until T`, `--device ID`, `--tag TAG_ID`, `--latest` | `received_at, timestamp, tag_id, heard_by, lat, lon, accuracy_m, rssi, hops, path, seq_num, gw_received_at, frame_repeat, timestamp_source` |
| `sensors` | `--since T` (required), `--until T`, `--device ID`, `--latest` | `received_at, timestamp, device_id, sensor_id, name, value, unit, seq_num` |

Example:

```text
$ python -m ingestor.report delivery --since 2026-11-25T20:00Z --until 2026-11-25T21:00Z
device_id  location_msgs  cycles_received  cycles_expected  reporting_rate  received  seq_skipped  uncountable
sim-01               115              115              120          0.9583       654           71            0
TOTAL                115              115              120          0.9583       654           71            0
```

## 2. `simulator/publish_fixture.py --loop` (developers): research R15, R18 (revised D2/D3)

Phase A usage is unchanged when `--loop` is absent (FR-030). New options:

| Option | Default | Meaning |
|---|---|---|
| `--loop` | off | continuous mode |
| `--nodes N` | 3 | simulated nodes `sim-01` … `sim-NN` |
| `--interval SEC` | 5 | seconds between ticks (each node sends `heartbeat` and `battery` per tick, and `location` every 10th tick) |
| `--drop-rate P` | 0 | 0–1, the share of messages numbered but **not sent** (a sequence gap) |
| `--reboot-rate R` | 0 | 0–1, per node and tick, the chance the node reboots: boot counter + 1, per-boot counter back to 0 |
| `--gateway-clock-rate P` | 0 | 0–1, the share of messages with `timestamp_source: "gateway"` and `timestamp = gw_received_at` |
| `--forward-nodes K` | 0 | the first K nodes sit behind a store-and-forward device: their messages are held and released in order |
| `--forward-delay SEC` | 300 | with `--forward-nodes`: release held messages in batches every SEC seconds; `gw_received_at` keeps the original time |
| `--epoch E` | next | boot counter for this run (default: last run's + 1 from `simulator/.sim-state.json`, git-ignored) |
| `--count M` | unlimited | stop after M ticks per node |
| `--seed S` | random | reproducible run |

Every message carries `gw_received_at` (now) and `timestamp` (now − a simulated mesh latency,
0.2–2 s, 1 % spikes of 10–20 s), as the Gateway does (contract v0.1 §5.5). There is no
`--contract` option: everything is v0.1.

Connection options (`--host`, `--port`, `--user`, `--password`) and the `SOLARIS_*` environment
variables are as in Phase A.

**Exit summary** (stdout, also on Ctrl-C), one line per node:

```text
node      sent  skipped  reboots  delayed  first_seq  last_seq
sim-01      99        6        1       0     327680    393229
```

`first_seq` / `last_seq` are full `seq_num` values (epoch × 65 536 + seq). Numbering follows
the firmware and the Gateway: seq starts at 0 and, past 65 535, epoch + 1 and seq back to 0.

Every message is checked with the shared contract validator before it is sent. If a check
fails, the run aborts with exit code 1, because that is a bug in the simulator.

Behaviour that keeps the summary exact and the data realistic:
- `seq_num` = epoch × 65 536 + seq (D3, A4). Each run is a new boot (epoch + 1), so a re-run gives
  one `sequence_reset` (reason `reboot`) per node.
- Never skipped: the first message of every boot, the message right after a per-boot wrap, and
  with `--count` the last message. A reboot or wrap is never counted as loss by the service (R7),
  so `skipped` equals its `missing`.
- Held messages (`--forward-nodes`) are all released before exit, so `delayed` messages are
  `sent` too.
- Battery drains 0.01 % per tick (research R15).
