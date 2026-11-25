# tools/

Python helpers that run on a PC.

| Path | What |
|---|---|
| `solaris_proto/` | Python mirror of the Solaris Protocol v1 codec (`firmware/lib/solaris_protocol`), for the Gateway bridge, the simulator and test scripts |
| `tests/test_proto_vectors.py` | Checks the Python codec against `firmware/test/vectors/frames.json` |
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
python3 tools/kpi/link_report.py sim-sink.jsonl                   # delivery, RSSI, SNR, hops (feature/kpi-link-report)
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
