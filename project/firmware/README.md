# firmware/

PlatformIO project for every ESP32-S3 role. Today it has the shared protocol and mesh libraries, the
Mesh layer's two-board test firmware and the Edge firmware skeleton. The `gateway` env (Yair) gets
added here.

| Path | What | Owner |
|---|---|---|
| `lib/solaris_protocol/` | Frame codec ([binary-protocol.md](../specs/001-sensor-mesh-network/contracts/binary-protocol.md)), replay window, JSON debug output. No Arduino, so it builds on the PC too. | Oshri, Weaam, Yair (contract reviewers) |
| `lib/solaris_mesh/` | Mesh Comm API ([mesh-comm-api.md](../specs/001-sensor-mesh-network/contracts/mesh-comm-api.md)) + `MockMeshComm` | Weaam |
| `src/mesh_test/` | Two-board test firmware: `MeshCoreComm` transport, node and sink roles | Weaam |
| `lib/solaris_edge/` | Edge logic without Arduino: node configuration (defaults and ranges from data-model.md), Sensor Manager (Acquisition → Processing → Validation), power policy (low battery, sleep time) | Oshri |
| `src/edge/` | Edge Node firmware, env `edge`: one wake-up per interval (battery, BME280, deep sleep); no radio yet | Oshri |
| `test/native/` | Unity tests, run on the PC | per library |
| `test/vectors/frames.json` | Golden frames shared with `tools/solaris_proto` | contract reviewers |
| `boards/` | T-Beam Supreme board file, copied from MeshCore | Weaam |
| `lib/ed25519/` | Unmodified copy from MeshCore (zlib license); PlatformIO can't reach it inside the MeshCore dependency | Weaam |

## Run the tests (no boards)

```bash
brew install platformio
```

```bash
cd project/firmware && pio test -e native
```

Expect `58 test cases: 58 succeeded`.

On Windows, the `native` tests need a host `gcc`/`g++`, and long include paths can break the board
builds (`CreateProcess: No such file or directory`). Running the same commands in WSL (Ubuntu 24.04,
like CI) avoids both.

## Edge firmware

```bash
pio run -e edge -t upload
```

```bash
pio device monitor -e edge
```

Each wake-up: read the battery from the AXP2101, update low-battery mode, power the BME280, read it,
print the SENSOR_DATA frame the node would send, switch the rails off and deep sleep until the next
interval (15 min by default, ×4 on low battery). GPS, magnetometer, SD card and header rails are off
the whole time. The radio rail (ALDO3) stays off until the duty cycle uses the mesh.

Expect a `boot` line with `"role":"edge"`, `"config_error":"none"` and `"pmu":true`, then one `reading`
line per wake-up with `"sensors_found":1`, the battery (`mv`, `percent`, `low`) and the frame.

**Bench mode.** While USB is plugged in (`"usb":true`) the node does **not** deep sleep, because USB
serial would disconnect and flashing would need the BOOT button. It prints `"event":"bench"` and runs
the next wake-up after 30 s. On battery only, it prints `"event":"sleep"` and really sleeps. To test
deep sleep while watching serial, build with `-D EDGE_SLEEP_ON_USB=1` (in `platformio.local.ini`);
to flash again after that, hold BOOT while pressing RESET.

**Measuring sleep current** (Phase B acceptance: ≤ 150 µA, `../edge/docs/energy-budget.md`): put
a meter between the 18650 and the board, unplug USB, and read the current between wake-ups.

Troubleshooting:
- `"pmu":false`: the AXP2101 did not answer on Wire1 (GPIO 42/41). Rails stay as they are, and the
  battery reads 0.
- `"sensors_found":0`, readings `null` and `"failed":3`: the BME280 did not answer at 0x77. Check that
  it is fitted on this board (an I²C scan on GPIO 17/18).

## Two-board test (Phase B)

Hardware: 2 × LilyGO T-Beam Supreme, **433 MHz** version. **Screw on the antennas before powering a
board.** Transmitting without one can damage the SX1262.

1. Flash board A as the node and board B as the sink (one board plugged in at a time):

```bash
pio run -e mesh_test_node -t upload
```

```bash
pio run -e mesh_test_sink -t upload
```

2. Watch the sink:

```bash
pio device monitor -e mesh_test_sink
```

3. Optional: give the sink the time, so its ACKs carry `gw_time` and the node's clock gets set. Type
   `time ` followed by the current Unix time.

What you should see:
- a `boot` line on each board, with `"freq_mhz":433.875` and an `epoch` that grows by 1 on every reset;
- on the sink, `rx` lines for `HEARTBEAT` (30 s), `BATTERY_STATUS` (60 s), `NETWORK_STATUS` (5 min);
- on the node, `"event":"delivery",…,"ok":true` for each battery report, which means the ACK came back;
- the OLED shows tx / ok / fail / rx / missing / duplicates and the last RSSI, SNR and hops.

Serial commands: `id`, `status` (all counters as JSON), `send` (node: battery report now), `time <unix>`.

Results so far: [2026-11-22 bench test](../docs/validation/2026-11-22-phase-b-two-board-bench.md). The
link works, with no loss at 1 m. Range and relay are not tested yet.

## Relay (Phase C)

Flash MeshCore's stock repeater firmware: env `T_Beam_S3_Supreme_SX1262_repeater` in a MeshCore checkout
at commit `75b04ef`, or the MeshCore web flasher. Then in its serial console:

```
set radio 433.875,62.5,8,5
set tx 10
set name solaris-relay-1
reboot
```

Place node and sink out of each other's range with the relay in between. `"hops":1` on the sink
confirms the path.

## Settings

`src/mesh_test/solaris_config.h`. Each value can be overridden in a git-ignored `platformio.local.ini`.
- Radio: 433.875 MHz, BW 62.5 kHz, SF8, CR 4/5, **10 dBm** until the legal limit is confirmed (OQ-9).
- Channel key: the default is a public bench key. Phase B only, research R4 replaces it.
- Report intervals: heartbeat 30 s, battery 60 s, network status 300 s, each +0–10 % random.
