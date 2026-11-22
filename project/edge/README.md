# edge/

The **Edge Node** layer: battery-powered sensor nodes that wake up, read their sensors, send
one report through the mesh, listen briefly for commands, and go back to deep sleep.

Owner: Oshri Zalman. Proposed as this layer's folders under constitution principle IV, where
the Edge folders are still `TODO(LAYER_FOLDERS)`:

| Folder | What |
|---|---|
| `edge/` | Layer documents and PC tools (this folder) |
| `firmware/src/edge/` | Edge firmware `main` (PlatformIO env `edge`, coming) |
| `firmware/lib/solaris_edge/` | Edge libraries: sensors, power, duty cycle (coming) |
| `firmware/test/native/test_edge/` | Edge unit tests on the PC (coming) |

The edge firmware talks to the radio **only** through the Mesh Comm API
(`../specs/001-sensor-mesh-network/contracts/mesh-comm-api.md`), and its tests use
`MockMeshComm`. It does not call MeshCore directly.

## Status

Phase A: design proposals, no firmware yet.

| Path | What |
|---|---|
| [`docs/hardware.md`](docs/hardware.md) | Reference board, first sensor (BME280), battery, power circuit, firmware framework |
| [`docs/energy-budget.md`](docs/energy-budget.md) | Battery-life target, energy budget in mWh/day, and what it requires from the firmware |
| `tools/energy_budget.py` | The model behind the energy budget tables |

## Run

From `project/`, with Python 3.10 or later and no extra packages:

```bash
python edge/tools/energy_budget.py
```

It prints the tables in `docs/energy-budget.md`. To update them, edit the numbers at the top
of the script (for example with measured currents), rerun it, and paste the output.

## Test

Nothing to test yet. The firmware tests will run with `pio test -e native` from `firmware/`.
