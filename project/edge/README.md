# edge/

The **Edge Node** layer: battery-powered sensor nodes that wake up, read their sensors, send
one report through the mesh, listen briefly for commands, and go back to deep sleep.

Owner: Oshri Zalman. Proposed as this layer's folders under constitution principle IV, where
the Edge folders are still `TODO(LAYER_FOLDERS)`:

| Folder | What |
|---|---|
| `edge/` | Layer documents and PC tools (this folder) |
| `firmware/src/edge/` | Edge firmware (PlatformIO env `edge`): board power, BME280 driver, wake-up cycle |
| `firmware/lib/solaris_edge/` | Edge logic without Arduino: node config, Sensor Manager, power policy, duty cycle, CONFIG_UPDATE/COMMAND handling, diagnostics |
| `firmware/test/native/test_edge/` | Edge unit tests on the PC |

The edge firmware talks to the radio **only** through the Mesh Comm API
(`../specs/001-sensor-mesh-network/contracts/mesh-comm-api.md`), and its tests use
`MockMeshComm`. It does not call MeshCore directly.

## Status

Phase A design proposals are below. Phase B firmware: the full duty cycle (battery, BME280,
thresholds, send through the mesh, RX window, deep sleep). In the RX window the node applies
CONFIG_UPDATE and runs COMMAND (REPORT_NOW, IDENTIFY, REBOOT, FACTORY_RESET) and replies ERROR to
what it rejects; over the air this waits for the security layer's auth tag. Diagnostics: an ERROR
when a sensor or hardware fault appears (once, until it clears), and NETWORK_STATUS with each
battery report. For the field test (spec 004): LOCATION from the GPS and TAG_REPORT from a BLE scan
for beacons on every wake-up. How to flash and test it: `../firmware/README.md`.

| Path | What |
|---|---|
| [`docs/hardware.md`](docs/hardware.md) | Reference board, first sensor (BME280), battery, power circuit, firmware framework |
| [`docs/field-demo.md`](docs/field-demo.md) | Field demo build `edge_demo`: every on-board sensor, 30 s wake-ups, what each node sends and where to see it |
| [`docs/field-test.md`](docs/field-test.md) | Field test (spec 004): GPS and BLE tags on the node, `tag_id` from beacons (Q2), wake-up interval (Q5), build flags, bench check |
| [`docs/energy-budget.md`](docs/energy-budget.md) | Battery-life target, energy budget in mWh/day, and what it requires from the firmware |
| [`docs/measurement-plan.md`](docs/measurement-plan.md) | Phase B/F: how to measure sleep, awake, scan and GPS current, and the mWh/day KPI from a node's log |
| [`docs/enclosure.md`](docs/enclosure.md) | Waterproof enclosure: requirements, design, parts list, checks before field use |
| `tools/energy_budget.py` | The model behind the energy budget tables, and `--log` for the KPI from a real node |
| `tools/test_energy_budget.py` | Tests for it |

## Run

From `project/`, with Python 3.10 or later and no extra packages:

```bash
python edge/tools/energy_budget.py
```

It prints the tables in `docs/energy-budget.md`. To update them, edit the numbers at the top
of the script (for example with measured currents), rerun it, and paste the output.

The Phase F KPI from a node's USB log (one `wake` line per wake-up), with measured currents:

```bash
python edge/tools/energy_budget.py --log edge-usb.log --interval-s 900 --sleep-ua 150
python edge/tools/test_energy_budget.py
```

## Test

Firmware unit tests: `pio test -e native` from `firmware/` (see `../firmware/README.md`).
