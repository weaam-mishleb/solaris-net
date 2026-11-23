# firmware/

PlatformIO project for every ESP32-S3 role. Today it has the shared protocol and mesh libraries, the
Mesh layer's test firmware, the relay and the Edge firmware. The `gateway` env (Yair) gets added
here.

| Path | What | Owner |
|---|---|---|
| `lib/solaris_protocol/` | Frame codec ([binary-protocol.md](../specs/001-sensor-mesh-network/contracts/binary-protocol.md)), replay window, JSON debug output. No Arduino, so it builds on the PC too. | Oshri, Weaam, Yair (contract reviewers) |
| `lib/solaris_mesh/` | Mesh Comm API ([mesh-comm-api.md](../specs/001-sensor-mesh-network/contracts/mesh-comm-api.md)), `MockMeshComm`, `NeighborTable`. No Arduino. | Weaam |
| `lib/solaris_meshcore/` | `MeshCoreComm` (the API over the radio, relay forwarding), start-up helpers (device ID, boot counter, saved identity), `solaris_config.h` settings. Every T-Beam firmware uses it. | Weaam |
| `src/mesh_test/` | Two-board test firmware: node and sink roles | Weaam |
| `src/relay/` | Relay firmware (T043, T061) | Weaam |
| `lib/solaris_edge/` | Edge logic without Arduino: node configuration (defaults and ranges from data-model.md), Sensor Manager (Acquisition → Processing → Validation), power policy (low battery, sleep time), CONFIG_UPDATE apply, duty cycle (what to send, sending through the Mesh Comm API) | Oshri |
| `src/edge/` | Edge Node firmware, env `edge`: the duty cycle: battery, BME280, thresholds, send through `MeshCoreComm`, RX window, deep sleep | Oshri |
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

Expect `87 test cases: 87 succeeded`.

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

Each wake-up is one duty cycle (FR-001): read the battery from the AXP2101, power the BME280 and
read it, check thresholds, send through the Mesh Comm API, keep the radio on for the RX window, then
switch the rails off and deep sleep until the next interval (15 min by default, ×4 on low battery).
GPS, magnetometer, SD card and header rails are off the whole time.

What a wake-up sends (`lib/solaris_edge/.../duty_cycle.h`):

| Frame | When |
|---|---|
| SENSOR_DATA | every wake-up with readings; as an alert (priority 0, ACK) when a threshold was crossed |
| BATTERY_STATUS (with ACK) | first wake-up after a cold boot, then every `heartbeat_every_n` wake-ups; the ACK sets the clock |
| DEVICE_STATUS | first wake-up after a cold boot |
| HEARTBEAT | instead of SENSOR_DATA when there are no readings at all |

Expect a `boot` line with `"role":"edge"`, `"device_id"`, `"epoch"`, `"pmu":true` and `"radio":true`,
a `config` line, then one `wake` line per wake-up: battery, `sensors_found`, what was sent, how long
the radio part took (`radio_ms`), and `delivered` (ACKs received).

**With a Gateway stand-in.** Flash a second board with `mesh_test_sink` (section below) and watch it:
the Edge's frames arrive as `rx` lines with its `device_id`, and the battery reports get ACKed
(`"delivered"` grows on the Edge). Type `time <unix seconds>` on the sink first, so its ACKs set the
Edge's clock.

**Bench mode.** While USB is plugged in (`"usb":true`) the node does **not** deep sleep, because USB
serial would disconnect and flashing would need the BOOT button. It prints `"event":"bench"` and runs
the next wake-up after 30 s. On battery only, it prints `"event":"sleep"` and really sleeps. To test
deep sleep while watching serial, build with `-D EDGE_SLEEP_ON_USB=1` (in `platformio.local.ini`);
to flash again after that, hold BOOT while pressing RESET.

**Configuration.** The node keeps its configuration in NVS (it survives a power cut) and its epoch
and sequence number in RTC memory (they survive deep sleep). A cold boot starts a new epoch. Over the air,
CONFIG_UPDATE needs the Gateway & Security layer's auth tag, which does not exist yet, so for now a
CONFIG_UPDATE is applied from the serial monitor in bench mode: `cfg` prints
the configuration, `cfg reset` goes back to the defaults, and `cfg <hex>` applies a CONFIG_UPDATE
body, `config_version` (u16, little-endian) followed by TLV items (binary-protocol.md):

```
cfg 020001042c010000
cfg 03001009010cfeffffac0d0000
```

The first sets `report_interval_s` to 300 (version 2). The second adds a threshold for sensor 1
(temperature) of −5.00 … 35.00 °C (version 3). Each prints `"result":"applied"` and `"saved":true`;
press RESET and the `config` line shows `"source":"nvs"` with the new values. A repeated version
gives `"unchanged"`, and a value out of range gives `"invalid"` with the field name. `status` prints
the Mesh Comm API counters.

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

```bash
pio run -e relay -t upload
```

The relay forwards every MeshCore packet it hears. A flood packet stops after `SOLARIS_RELAY_MAX_HOPS`
relays (`ttl_hops`, default 6). It reports to the sink like a node:
- `DEVICE_STATUS` at every boot, so the sink sees it come back after a power cut;
- `HEARTBEAT` every 60 s, `BATTERY_STATUS` and `NETWORK_STATUS` every 5 min. The battery report asks for
  an ACK, which sets the relay's clock and its link to the Gateway (`gw` on the OLED).

Its MeshCore identity is saved in NVS, so it keeps the same path hash (`#xx` on the OLED) after a reboot.

Two boards are enough for a first check: flash one as the relay and one as the sink. The sink shows the
relay's `DEVICE_STATUS` and `HEARTBEAT`, and the relay's OLED shows `gw h0`.

Three-board test (forwarding): node and sink out of each other's range, the relay in between.
- The sink shows `"hops":1` on frames from the node, and `h1` on its OLED.
- The relay prints one `fwd` line per forwarded packet, with its RSSI and SNR.
- The relay's OLED shows packets forwarded and dropped (`fwd`, `drop`), neighbours heard directly and how
  often copies were heard again (`nbr`, `again`), and its link to the Gateway (`gw`).
- Its `status` command prints all of it as JSON, plus airtime.

10 dBm carries far indoors, so you may need different floors. Never remove an antenna to shorten the range.

MeshCore's stock repeater (env `T_Beam_S3_Supreme_SX1262_repeater` at commit `75b04ef`, then
`set radio 433.875,62.5,8,5` and `set tx 10`) also forwards Solaris frames, but reports nothing.

## Settings

`lib/solaris_meshcore/include/solaris/solaris_config.h`. Each value can be overridden in a git-ignored
`platformio.local.ini`.
- Radio: 433.875 MHz, BW 62.5 kHz, SF8, CR 4/5, **10 dBm** until the legal limit is confirmed (OQ-9).
- Channel key: the default is a public bench key. Phase B only, research R4 replaces it.
- Report intervals: test node heartbeat 30 s, battery 60 s, network status 300 s. Relay: 60 s, 300 s,
  300 s. Each gets +0–10 % random.
- Relay: `SOLARIS_RELAY_MAX_HOPS` 6, `SOLARIS_RELAY_LOG_FORWARDS` 1 (one serial line per forward).
- Neighbours: a device counts while heard directly within `SOLARIS_NEIGHBOR_WINDOW_S` (600 s).
