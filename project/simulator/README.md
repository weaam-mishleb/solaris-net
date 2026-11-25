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
| `--kinds A,B,…` | Publish the fixtures once per device id. The id prefix is the HA device kind (`sm-`, `wx-`, `cow-`, `atv-`, …, specs/005); an id without a known prefix is "kind unknown". With `--loop` the ids replace `sim-NN` |
| `--host`, `--port` | Broker address (default `localhost:1883`, or `SOLARIS_MQTT_HOST/PORT`) |

Every message is validated against the contract before it is sent. The tool refuses to
publish anything the contract forbids.

## Map demo with tags (`map_demo.py`)

```bash
python simulator/map_demo.py --nodes 3 --tags 20                       # 3 node pins + 20 tag circles (major 0xa1b2)
python simulator/map_demo.py --nodes 3 --tags 20 --tag-major 0         # iBeacon major 0 -> 00000001..00000014
python simulator/map_demo.py --nodes 3 --tags 20 --walk-tag 20         # + one tag walking map-01 -> map-02
python simulator/map_demo.py --nodes 3 --tags 20 --walk-tag 20 --clear
```

Plays the Gateway for spec 004: each node reports the tags it "hears" in one frame, published as
one `solaris/tags/<tag_id>/location` message per tag with that frame's `seq_num` (`epoch × 65 536 + seq`,
persisted in `simulator/.sim-state.json`, a new boot per run) and `timestamp_source`. Newest sightings
are published with `retain=True` (so the retained message is always the newest sighting, contract §3.5);
older sightings are published with `retain=False` so the ingestor records all sightings without
replacing the retained one. Tag ids follow the Edge iBeacon rule (`major << 16 | minor`, default major
`0xa1b2` → `a1b20001`…, walker minor `0xffff`; `--tag-major 0` → `00000001`…). Every message passes the
contract validator first. The tag topic is in the default broker ACL since the tags contract (#24) was
merged (`docker/README.md`).

### Node sensor readings (`--sensors ROUNDS`, specs/005 US11)

```bash
python simulator/map_demo.py --nodes 3 --sensors 20 --interval 30   # 20 rounds of edge_demo readings per node
```

Sends `solaris/nodes/<id>/sensors` (contract §3.6, retained, QoS 1) with the 20 readings of the
Edge `edge_demo` build (PR #36): BME280 temperature/humidity/pressure/altitude (ids 1–4), battery
and USB voltage (10, 11), PMU, CPU and IMU temperature (12, 13, 27), acceleration and angular rate
(20–25), tilt (26, always `null`, a failed reading), magnetic field (30–32), heading (33). Values
drift a little each round so the Field Console's sparklines move. Needs a broker ACL that allows
the topic: `acl.proposed` until the sensors contract is merged (`docker/README.md`).

## Area files for the Field Console (`tools/fetch_area.py`)

```bash
# where the devices are now (median of HA's solaris_ device trackers; token HA_TOKEN or docker/.ha-token)
python simulator/tools/fetch_area.py --from-ha --name "Test site" --gateway 31.27510,34.52470
# around a position
python simulator/tools/fetch_area.py --lat 31.27524 --lon 34.52484 --radius-km 3 --name "Test site"
# offline: cut a smaller area out of an existing area file
python simulator/tools/fetch_area.py --from-area ha/www/solaris/areas/western-negev.json --lat 31.20462 --lon 34.48853 --radius-km 2 --gateway 31.20462,34.48853 --name "Field-test demo (Western Negev)"
# after adding or deleting area files by hand
python simulator/tools/fetch_area.py --reindex
```

Writes `ha/www/solaris/areas/<name>.json` and updates `areas/index.json`; the Field Console shows
the area whose circle contains the devices' centre (specs/005 FR-067, data-model §11). The
OpenStreetMap Overpass queries, land-use classes and simplification are the design simulator's
"Load area", shared with `fetch_osm_area.py` (a standard-library port; `--from-html` still takes
the area embedded in the simulator). Run it once with internet before the test; the console
itself never goes online. `--from-html` takes the area embedded in the simulator (no
internet). To watch the console move, run `map_demo.py` at the site centre, e.g.
`--lat 31.275241 --lon 34.524839 --nodes 3 --tags 20 --walk-tag 30`.

## Tidy Home Assistant after tests (`ha_tidy.py`)

Tests leave nodes, tags and dashboards in HA. `ha_tidy.py` removes them the supported way and sets
the operator view, so a used dev stack looks like a fresh clone. Dry run first:

```bash
python simulator/ha_tidy.py                      # shows what would change
python simulator/ha_tidy.py --apply              # demo-* and map-01..06 nodes, the tags they heard,
                                                 # dashboard "dashboard-test", orphaned solaris_* entries
python simulator/ha_tidy.py --apply --nodes '*'  # every Solaris node (before the field test)
```

Per node it clears the retained data topics `solaris/nodes/<id>/{battery,heartbeat,location}` (as
the publisher) and runs `script.solaris_remove_node`; per tag `solaris/tags/<id>/location` and
`script.solaris_remove_tag`. It sets Field Console as the default page for every user and, for the
user whose token it uses, a sidebar of Field Console, Solaris (English), Solaris (עברית), Map,
Activity and Settings; HA's own panels are hidden, not deleted. HA keeps the sidebar per user:
other users use Profile > Edit sidebar, or run the script with their own token (`HA_TOKEN`).
Stored history in Postgres is not touched. Needs `docker/.ha-token` and `docker/.mqtt-credentials`.

## Tag KPIs after the field test (`tag_kpis.py`)

Tag detection rate and tag placement (spec 004) from the table of true positions written on the day
and the data service's newest sighting per tag:

```bash
docker compose -f docker/docker-compose.yml exec -T data-ingestor python -m ingestor.report     tags --since <start> --until <end> --latest --format csv > latest.csv
python simulator/tag_kpis.py --truth truth.csv --latest latest.csv --csv tag_kpis.csv
```

`truth.csv`: `tag_id,placed_next_to,lat,lon,note` (`placed_next_to` empty for tags between nodes or
carried). Tests: `python -m pytest -q simulator/test_tag_kpis.py`. Runbook:
`docs/validation/2026-11-27-field-test-bench.md`.

## Continuous mode (`--loop`)

```bash
python simulator/publish_fixture.py --loop                     # 3 nodes, one tick every 5 s, until Ctrl-C
python simulator/publish_fixture.py --loop --nodes 10 --interval 1 --count 50 --drop-rate 0.1 --gateway-clock-rate 0.05 --seed 7
python simulator/publish_fixture.py --loop --nodes 5 --interval 1 --count 100 --reboot-rate 0.05 --drop-rate 0.1 --seed 11
python simulator/publish_fixture.py --loop --nodes 4 --forward-nodes 2 --forward-delay 600 --interval 15 --count 80 --seed 5
```

| Option | Default | Meaning |
|---|---|---|
| `--loop` | off | continuous mode. Without it, the tool behaves exactly as above |
| `--nodes N` | 3 | simulated nodes `sim-01` … `sim-NN` (unless `--kinds` names them) |
| `--interval SEC` | 5 | seconds between ticks |
| `--drop-rate P` | 0 | 0–1: share of messages that get a `seq_num` but are **not sent** (a gap) |
| `--reboot-rate R` | 0 | 0–1: per node and tick, chance the node cold-boots (`epoch + 1`, `seq = 0`) |
| `--gateway-clock-rate P` | 0 | 0–1: share of messages with `timestamp_source: "gateway"` and `timestamp = gw_received_at` |
| `--forward-nodes K` | 0 | hold the first K nodes' messages and release them in order (store & forward) |
| `--forward-delay SEC` | 300 | with `--forward-nodes`: release held messages in batches every SEC seconds, keeping original `gw_received_at` |
| `--epoch E` | next | boot counter for this run (default: last run's + 1 from `simulator/.sim-state.json`, git-ignored) |
| `--count M` | unlimited | stop after M ticks per node |
| `--seed S` | random | reproducible run (same drops, reboots, clock state and noise) |

Per node and tick: a `heartbeat` and a `battery` message, plus a `location` every 10th tick.
Every message carries `gw_received_at` (now) and `timestamp` (`now` minus simulated mesh latency
0.2–2 s with 1 % 10–20 s spikes, or 10–120 s fix age for `location`; equal to `gw_received_at` when
`timestamp_source` is `"gateway"`), is retained, QoS 1, and checked with the contract validator first
(exit 1 if one ever fails: that is a simulator bug).

- **Sequence numbers** follow the firmware and Gateway (`seq_num = epoch × 65 536 + seq`, contract
  v0.1 §5.5): `seq` starts at 0 on each boot and wraps past 65 535 into `epoch + 1`, `seq = 0`.
  Each node's latest epoch is saved in `simulator/.sim-state.json` (git-ignored), so every new run
  starts at `epoch + 1` and logs one `sequence_reset` (`reason: reboot`) per node.
- **Battery** starts at 100 % / 4.10 V, drains 0.01 % per tick (a full battery in about 104 days
  at 15-minute reports) with uniform ±0.01 V noise. Much faster drains make the anomaly detector
  flag the trend itself (see `specs/003-data-management-service/research.md` R9).
- Never skipped: the **first** message of every boot, either side of a `65 535 → 0` wrap, and with
  `--count` the **last** message. Reboots and wraps are not gaps, so keeping their boundaries intact
  guarantees `skipped` equals the data service's `seq_gap` skipped total.
- Held messages (`--forward-nodes`) are flushed in order before exit, so every `delayed` message is
  `sent` too.

On exit (also on Ctrl-C) it prints one line per node:

```text
node      sent  skipped  reboots  delayed  first_seq   last_seq
sim-01      99        6        1        0     327680     393229
```

Compare with `python -m ingestor.report delivery --since <start>` and `report latency --since <start>`
(see `../ingestor/README.md`).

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
