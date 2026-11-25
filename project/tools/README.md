# tools/

Python helpers that run on a PC.

| Path | What |
|---|---|
| `solaris_proto/` | Python mirror of the Solaris Protocol v1 codec (`firmware/lib/solaris_protocol`), for the Gateway bridge, the simulator and test scripts |
| `tests/test_proto_vectors.py` | Checks the Python codec against `firmware/test/vectors/frames.json` |
| `kpi/link_report.py` | Delivery, RSSI/SNR, hops and latency per node, and the range KPI, from the Gateway board's USB log (spec 004) |
| `tests/test_link_report.py` | Tests for `link_report.py` (stdlib only) |
| `kpi/frame_budget.py` | Bytes, airtime and duty cycle per node per day, and the Gateway → HQ cost as JSON, binary and compressed batches (SCRUM-30, [analysis](../docs/analysis/2026-11-25-data-volume.md)) |
| `tests/test_frame_budget.py` | Tests for `frame_budget.py`: layout, codec, airtime, the Edge schedule |
| `mesh_sim/` | Simulation of the radio side (SCRUM-29): BLE tags, sensor nodes, LoRa links and relays. Writes the Gateway board's USB lines, so the real Gateway and KPI tools run on it |
| `tests/test_mesh_sim.py` | Checks the simulator: radio numbers, flood and relays, frames, tags, calibration |

## Run

Decode one frame (hex):

```bash
cd project/tools && python3 -m solaris_proto 13044433221102010100020000f15365100410000100
```

Run the tests. They use the standard library only, and pytest is optional:

```bash
cd project/tools && python3 tests/test_proto_vectors.py
cd project/tools && python3 tests/test_mesh_sim.py
```

## Range and delivery from a field test

The Gateway board prints every frame it accepts, of every type, so its USB log is where delivery is
counted. (MQTT `seq_num` gaps are not lost messages: a node's seq also advances on frames that have no
MQTT topic, on retries and on ACKs.)

1. Record the log while the Gateway runs:

```bash
python gateway/publish.py --serial /dev/cu.usbmodem1101 --log usb-2026-11-29.jsonl
```

2. For each measuring point, write its distance and the local start and end times in a CSV like
   `kpi/points.example.csv`. Stay at least 10 minutes per point. The board's clock must be set
   (publish.py does it, or type `time <unix>` on the board), because frames are placed by `rx_unix`.

3. Report:

```bash
python tools/kpi/link_report.py usb-2026-11-29.jsonl --points points.csv --csv range.csv
```

The table has, per point and node: frames received and missing (seq gaps inside the point; frames lost
while walking between points count for neither), delivery, RSSI and SNR (average and minimum), hops and
the median latency. The last line is the range KPI: the farthest point with at least 90 % delivery
(`--min-delivery` to change it).

## Mesh simulation (`mesh_sim/`)

`sim.py` plays the field test on a map: tags wander near the sensor nodes (now and then one walks
over to another node), each node hears the tags in BLE range on every wake-up and sends
DEVICE_STATUS, LOCATION, TAG_REPORT and BATTERY_STATUS frames built with the real codec. Each frame
is flooded over the LoRa links (log-distance path loss, shadowing, the spreading factor's SNR floor)
and through the relays, as MeshCore does. Every frame that reaches the Gateway becomes one `rx` line,
the same line the Gateway board prints over USB.

From `project/`:

```bash
python3 tools/mesh_sim/sim.py tools/mesh_sim/scenario.example.json --out sim-sink.jsonl --truth sim-truth.jsonl
python3 gateway/publish.py --sink-log sim-sink.jsonl --dry-run    # Yair's Gateway on it (feature/gateway-serial)
python3 tools/kpi/link_report.py sim-sink.jsonl                   # delivery, RSSI, SNR, hops
```

- `scenario.example.json`: the field test of spec 004 (3 nodes, 50 tags, one relay).
- `scenario.range.json`: one node every 250 m from the Gateway, to predict the range walk.
- `--set KEY=VALUE` changes one value without editing the file, for example
  `--set radio.freq_mhz=918.5 --set radio.bw_khz=125 --set radio.tx_dbm=16` for the 917-920 MHz boards.
- `--truth` writes where every node and tag really was, and which tags each node heard.

The radio numbers are first guesses. After the field test, fit them to what was measured:

```bash
python3 tools/kpi/link_report.py usb.jsonl --points points.csv --csv link.csv
python3 tools/mesh_sim/calibrate.py link.csv      # prints path_loss_exponent and shadowing_db
```

Not simulated: collisions between frames, ACK retries, and the Gateway -> HQ links. Ron's
`simulator/` is the other end: it publishes MQTT messages straight to the broker, without the radio.
