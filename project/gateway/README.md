# gateway/

The **Gateway & Security** layer: the bridge from the MeshCore radio network to MQTT, plus
buffering during outages, command authentication and key management.

Owner: Yair Cohen. Proposed as this layer's folder under constitution principle IV, where
the gateway folders are still `TODO(LAYER_FOLDERS)`.

## Status

| Path | What |
|---|---|
| `translate.py` | The core of the bridge: one radio frame in, the MQTT messages to publish out. |
| `tests/test_translate.py` | Runs every golden frame through the translator and checks each result against the MQTT contract. |
| `publish.py` | The publishing loop: frames in (one hex line each, from a file, stdin or the golden vectors), translated, published to the broker as the `publisher` user. Bad frames are counted and skipped; the loop never stops on one. While the clock is not synced, frames wait in arrival order and go out once it is, with their real receive time. While the broker is unreachable, messages wait in an outage buffer and go out in order when it is back (never out of order, so the retained value is always the newest). |
| `serial_source.py` | Reads the Gateway board over USB: the JSON line the board prints for each received frame (firmware based on `mesh_test_sink`) becomes a frame line for `publish.py`, encoded back to the wire bytes. `--log` keeps every raw line; `--sink-log` replays them (field test data). If the board disappears (cable pulled, board reset), it reconnects every 2 s and gives the board the time again; frames already received stay queued. |
| `tests/test_serial_source.py` | The board's exact line format, noise and errors, all the way to MQTT messages. No board needed. |
| `clock.py` | The receiving device's clock (contract §5.5 clock rule): every frame is stamped with a monotonic time on arrival; the real receive time is worked out once the wall clock is synced. `SystemClock` (a PC, always synced), `SyncAfterClock` (demo), `ManualClock` (tests). |
| `tests/test_publish.py` | The loop against a fake broker: radio fields, skipped types, bad lines, every golden frame. |
| `tools/fake_nodes.py` | Stand-in for the radio: a few fake nodes send real binary HEARTBEAT and BATTERY_STATUS frames every few seconds (batteries drain; the last node has no synced clock; `--loss` drops frames on the air). `--publish` feeds them straight into `publish.py`. |
| `tests/test_fake_nodes.py` | Every fake frame passes the Gateway; seq grows per node; lost frames leave seq gaps. |
| `tools/watch.py` | Prints every message on the broker as it arrives, marked `[RETAINED]` or `[LIVE]`, with the local receive time. Useful to every layer. |

Not written yet: the radio side (receiving frames from MeshCore), the command queue and
authentication. The hold and outage buffers are in memory: a restart loses what they hold
(counted in the summary); a board will need flash storage for them. `publish.py` reads text lines until the radio side exists;
only its input changes when it does.

## How the translator works

```
radio bytes -> tools/solaris_proto decode (Mesh) -> translate.py -> topic + JSON (contracts/mqtt-v0.1.md)
```

It defines no format of its own. Decoding comes from `../tools/solaris_proto`, and topics and
payload rules from `../contracts/validate_examples.py`. Every message is checked against the
contract before `translate()` returns it, so the Gateway cannot publish what the contract forbids.

| Frame | Published as | Notes |
|---|---|---|
| `HEARTBEAT` | `solaris/nodes/<id>/heartbeat` | |
| `BATTERY_STATUS` | `solaris/nodes/<id>/battery` | `voltage` from the header's `battery_mv` / 1000; `percentage` from the body. Not published when `battery_mv` is 0 (not measured): 0 V would raise a false critical-battery alert |
| `LOCATION` | `solaris/nodes/<id>/location` | `lat`/`lon` = `lat_e7`/`lon_e7` / 10⁷. `timestamp` = the **fix** time (node time − `fix_age_s`). Not published when `fix_age_s` = 65535 (stale) |
| `TAG_REPORT` | `solaris/tags/<tag_id>/location`, **one per tag** | Placed at the hearing node's position. `timestamp` = node time − the tag's `age_s`; `heard_by`, BLE `rssi`, `via` = `[tag:<id>, <node>, gateway]`, `accuracy_m` from the BLE `rssi` (table `TAG_ACCURACY_M` in `translate.py`, first calibration with a phone as the tag on 2026-11-26, distances estimated by eye: −65 dBm or stronger 3 m, −75 8 m, −85 15 m, −95 25 m, weaker 40 m). Nothing published with no usable position or no tags. `publish.py` drops a sighting that is not newer than the one already published for that tag (contract §3.5) |
| `SENSOR_DATA` | `solaris/nodes/<id>/sensors` | One message per frame, `readings[]` = every record: `sensor_id`, `name` and `unit` from the contract's registry table (§3.6, e.g. `°C`, `µT`), the scaled `value`, `null` for a failed read. A type not in the registry: `type_<hex>`, empty unit, raw value |
| anything else | nothing | No v0.1 topic. `Translation.skipped` says why. |

Every node message gets `timestamp_source`, `gw_received_at`, `fw_ver` and `seq_num`
(= epoch × 65536 + seq), plus `rssi`/`snr` when the caller knows them. Tag messages get
`timestamp_source`, `gw_received_at` and `seq_num`; their `rssi` is the tag's BLE signal. When the node's `timestamp` is 0 or its `clock_unsynced` status bit is
set, `timestamp` is the Gateway receive time and `timestamp_source` is `"gateway"` (contract
§5.5).

## Setup (from `project/`)

```bash
python -m venv .venv
.venv/Scripts/pip install -r gateway/requirements.txt      # Linux/macOS: .venv/bin/pip
```

`paho-mqtt` is pinned to the same version as `simulator/requirements.txt`.

## Usage

Translate one frame by hand (hex, as it came off the radio):

```bash
python gateway/translate.py 13044433221102010100020000f15365100410000100
```

From the Gateway board on USB (find the port in Device Manager → Ports, e.g. `COM5`):

```bash
python gateway/publish.py --serial COM5 --log usb-2026-11-29.jsonl   # live, and keep the raw lines
python gateway/publish.py --sink-log usb-2026-11-29.jsonl --dry-run  # replay them later
```

Publish frames. Try it without a broker first (`--dry-run` prints instead of publishing):

```bash
python gateway/publish.py --vectors --dry-run     # every golden frame, valid and invalid
python gateway/publish.py --vectors               # the same, to the broker
python gateway/publish.py frames.txt              # one frame per line: <hex> [rssi] [snr]
```

Against the team Docker stack, set `SOLARIS_MQTT_USER` / `SOLARIS_MQTT_PASSWORD` to the
`publisher` user first (same variables as `simulator/publish_fixture.py`). At the end it prints
how many frames were published, skipped (no v0.1 topic) or dropped (bad frame), and why.

Watch the broker, against a local Mosquitto that allows anonymous access:

```bash
python gateway/tools/watch.py
```

Against the team Docker stack (`../docker/README.md`), which requires a username and password:

```bash
python gateway/tools/watch.py --user observer --password '<observer-password>'
```

`observer` is the broker's read-only user (`../docker/README.md`). The tool also reads
`MQTT_OBSERVER_USER` and `MQTT_OBSERVER_PASSWORD`, the names used in `docker/.mqtt-credentials`.

| Option | Meaning |
|---|---|
| `--topic X` | Topic filter to watch (default `solaris/#`; try `homeassistant/#` to see discovery) |
| `--host`, `--port` | Broker address (default `localhost:1883`, or `SOLARIS_MQTT_HOST/PORT`) |
| `--user`, `--password` | Broker credentials (or `MQTT_OBSERVER_USER/PASSWORD`) |

## Test

Translator, standard library plus `jsonschema` (pytest optional):

```bash
python gateway/tests/test_translate.py
python gateway/tests/test_publish.py
```

A live stream through the Gateway, until Ctrl+C (watch it with `tools/watch.py`):

```bash
python gateway/tools/fake_nodes.py --publish                 # 3 nodes, a round every 5 s
python gateway/tools/fake_nodes.py --publish --loss 0.1      # 10% of frames lost on the air
python gateway/tools/fake_nodes.py --publish --tags 12       # + node positions and 12 tags, one walking
python gateway/tools/fake_nodes.py --publish --gateway-sync-after 12
                       # Gateway clock unsynced for 12 s: frames wait, then go out with their real times
```

### Polling demo (SCRUM-65, contract v0.2, approved in #53)

The Gateway sends a poll every `--poll-interval` seconds (30 at SF10, see below) and each node answers after its own delay (2, 10, 15 s),
with RSSI/SNR measured on both sides. `polling.py` holds the timing and the v0.2 messages.
Publishing needs a broker whose ACL lets `publisher` write the v0.2 topics (#63).

```bash
python gateway/tools/fake_nodes.py --poll-demo --distance 80   # 3 fake nodes at 80 m, printed
python gateway/publish.py --serial COM7 --poll-interval 30 --log usb.jsonl          # publish
python gateway/publish.py --serial COM7 --poll-interval 30 --log usb.jsonl --dry-run  # print
                       # sends the board `poll <id>` every 30 s (needs SCRUM-63 on the board)
python gateway/tests/test_polling.py
```

Results of the RSSI test: the v0.2 messages (MQTT recording or the dry-run print) plus a
points file (`distance_m,start,end`, local times) give per distance and per node the answered
polls and the RSSI/SNR on both sides; `--csv` and `--plot` (matplotlib) are optional:

```bash
python gateway/tools/rssi_report.py mqtt.log --points points.csv --date 2026-12-10 --plot rssi.png
python gateway/tests/test_rssi_report.py
```

**Poll interval follows the radio setting.** The slowest node answers after its delay, plus
two airtimes (POLL and answer) plus ~0.8 s of USB and processing. Keep at least ~5 s spare
before the next poll:

| Radio (433.875 MHz, BW 62.5) | POLL / answer on air | Node 3 (15 s) answers after | `--poll-interval` |
|---|---|---|---|
| SF8, CR 4/5 (until 20.12, `_sf8` envs; 13.12 test) | ~0.39 s | ~16.6 s | 20 |
| SF10, CR 4/6 (firmware default since #66) | ~1.45 s | ~18.7 s | **30** |

Every board in one test runs the same setting: the Gateway board (B) and all nodes.

**Noise floor before the test (SCRUM-71, firmware #65).** `noise` is typed on the board's serial
console, and `publish.py` holds that port while it runs, so measure first and then start
`publish.py`. A POLL sent in the middle would also spoil the samples:

```bash
pio device monitor -p COM7 -b 115200     # on board B, nodes powered and quiet
noise 30                                 # 30 s with the screen on
noise 30 dark                            # 30 s with the screen off: is the board the source?
# Ctrl+C, then start publish.py; keep both "noise" lines with the test's files
```

Thermal noise at BW 62.5 kHz is about −120 dBm. On 13.12 the floor sat near −104 dBm.

On the board (SCRUM-62/63, on `main`): the board prints each POLL_RESPONSE as
an `rx` line; `publish.run()` turns it into `poll_response` (node SNR = `node_snr_q4 / 4`,
`battery_pct` 255 = no `percentage`) and sends the poll messages through the same outbox, in
order. `--names FILE` (JSON `{device_id: name}`) fills `name`. Run on boards in the 13.12
field test: 102 polls, `bad_frame=0`, `contract=0`.

Publisher end to end, against any running broker: start `gateway/tools/watch.py` in one
terminal, run `python gateway/publish.py --vectors` in another. The watcher shows the
heartbeat and battery messages as `[LIVE]`; the publisher's summary counts the rest.

Watch tool, manual, against any running broker:

1. In one terminal: `python gateway/tools/watch.py`
2. In another: `python simulator/publish_fixture.py --now battery__nominal`
3. The watcher prints the message as `[LIVE]`. Stop and restart the watcher: the same
   message now arrives at once as `[RETAINED]`, because v0.1 publishes with retain.

## Open questions

| # | Owner | Date | Question | Proposal |
|---|---|---|---|---|
| G1 | Yair | 2026-11-22 | The v0.1 ACL had no read-only user, so watching traffic needed the Home Assistant password. | **Resolved** by PR #5 (Ron): `observer` user with read on `solaris/#` and `homeassistant/#`. |
| G2 | Yair | 2026-11-22 | Contract v0.1 reserves `seq_num` as a per-node counter that goes up by 1 with every message. The binary frame has `epoch` (boot counter) and `seq` (per-epoch counter) instead, and `seq` restarts at every boot, so there is no exact match. The translator does not send `seq_num` until this is agreed. | Define `seq_num = epoch * 65536 + seq`: fits 32 bits and still increases, but jumps at a reboot. Missing messages are then counted within an epoch, and a jump in `epoch` counts as a reboot, not as lost messages. Needs Ron (contract) and Weaam (protocol). |
