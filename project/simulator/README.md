# simulator/

The **fixture publisher**, `publish_fixture.py`, is the team's Gateway mock (constitution II).
It has two modes:
- **fixtures** (Phase A): publishes the contract's valid example messages
  (`../contracts/examples/v0.1/valid/`);
- **`--loop`** (Phase B): continuous multi-node traffic with battery drain and skipped sequence
  numbers, to exercise the data service (`../ingestor/`).

Owner: Ron (Data & HA).

## Setup (from `project/`)

```bash
python -m venv .venv
.venv/Scripts/pip install -r contracts/requirements.txt -r simulator/requirements.txt   # Linux/macOS: .venv/bin/pip
```

Credentials are for the `publisher` broker user (see `../docker/README.md`). Pass them with
`--user`/`--password`, or set them in the environment:

```bash
set -a; . docker/.mqtt-credentials; set +a      # bash: exports SOLARIS_MQTT_USER / _PASSWORD
```

## Usage

```bash
python simulator/publish_fixture.py --list                         # what can be sent
python simulator/publish_fixture.py --now battery__nominal heartbeat__with_uptime location__nominal
python simulator/publish_fixture.py --now --device-id node-02 battery__nominal
python simulator/publish_fixture.py --now --all
```

| Option | Meaning |
|---|---|
| `--now` | Replace `timestamp` with the current UTC time |
| `--device-id X` | Publish as node `X` (rewrites the topic and `device_id`) |
| `--host`, `--port` | Broker address (default `localhost:1883`, or `SOLARIS_MQTT_HOST/PORT`) |

Every message is validated against the contract before it is sent. The tool refuses to
publish anything the contract forbids.

## Continuous mode (`--loop`)

```bash
python simulator/publish_fixture.py --loop                     # 3 nodes, one tick every 5 s, until Ctrl-C
python simulator/publish_fixture.py --loop --nodes 10 --interval 1 --count 50 --drop-rate 0.1 --seed 7
```

| Option | Default | Meaning |
|---|---|---|
| `--loop` | off | continuous mode. Without it, the tool behaves exactly as above |
| `--nodes N` | 3 | simulated nodes `sim-01` … `sim-NN` |
| `--interval SEC` | 5 | seconds between ticks |
| `--drop-rate P` | 0 | 0–1: share of messages that get a `seq_num` but are **not sent** (a gap) |
| `--count M` | unlimited | stop after M ticks per node |
| `--seed S` | random | reproducible run (same drops, same noise) |

Per node and tick: a `heartbeat` and a `battery` message, plus a `location` every 10th tick.
Every message is retained, QoS 1, and checked with the contract validator first (exit 1 if one
ever fails: that is a simulator bug).

- **Sequence numbers** start at 0 on every run, like a freshly booted node, so the data service
  logs one `sequence_reset` per node when you run again.
- **Battery** starts at 100 % / 4.10 V, drains 0.01 % per tick (a full battery in about 104 days
  at 15-minute reports) with uniform ±0.01 V noise. Much faster drains make the anomaly detector
  flag the trend itself (see `specs/003-data-management-service/research.md` R9).
- A node's **first** message, and with `--count` its **last** message, are never skipped. A gap is
  only detectable between two delivered messages, so the `skipped` column below equals the
  data service's `missing` count exactly.

On exit (also on Ctrl-C) it prints one line per node:

```text
node      sent  skipped  first_seq  last_seq
sim-01      99        6          0       104
```

Compare with `python -m ingestor.report delivery --since <start>` (see `../ingestor/README.md`).

## Alert walk-through (quickstart Q6/Q7)

```bash
python simulator/publish_fixture.py --now battery__warning     # warning notification
python simulator/publish_fixture.py --now battery__critical    # same notification, now critical
python simulator/publish_fixture.py --now battery__recovered   # notification cleared
```

For the offline alert, set *Solaris expected reporting interval* to 1 min and *offline after
missed reports* to 2 in HA. Then stop publishing for that node. The alert appears 2–3 minutes
after the last message.

## Test

`python contracts/validate_examples.py` checks the fixtures this tool sends. End-to-end checks
are quickstart Q4 (Phase A) and B10 (Phase B, `--loop`) against the running stack.
