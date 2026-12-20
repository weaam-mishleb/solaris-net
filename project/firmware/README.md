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
| `lib/solaris_edge/` | Edge logic without Arduino: node configuration (defaults and ranges from data-model.md), Sensor Manager (Acquisition → Processing → Validation), power policy (low battery, sleep time), CONFIG_UPDATE apply, duty cycle (what to send, sending through the Mesh Comm API), CONFIG_UPDATE/COMMAND handling (`downlink.h`), diagnostics: fault ERRORs, NETWORK_STATUS (`diagnostics.h`), GPS position and LOCATION (`location.h`), BLE tags and TAG_REPORT (`tags.h`) | Oshri |
| `src/edge/` | Edge Node firmware, env `edge`: the duty cycle: battery, BME280, thresholds, GPS and BLE scan, send through `MeshCoreComm`, RX window with CONFIG_UPDATE/COMMAND, deep sleep | Oshri |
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

Expect `139 test cases: 139 succeeded`.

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

For the field demo, `pio run -e edge_demo -t upload` flashes the same firmware with every on-board
sensor (altitude, IMU, magnetometer, voltages, temperatures) and a wake-up every 120 s (30 s with `edge_demo_sf8`):
`../edge/docs/field-demo.md`.

Each wake-up is one duty cycle (FR-001): read the battery from the AXP2101, power the BME280 and
read it, check thresholds, read the GPS and scan BLE for tags (3 s, at the same time), send through the
Mesh Comm API, keep the radio on for the RX window, then switch the rails off and deep sleep until the
next interval (15 min by default, ×4 on low battery). The GPS stays on through deep sleep so it keeps
tracking (field-test default, `../edge/docs/field-test.md`); magnetometer, SD card and header rails
are off the whole time.

What a wake-up sends (`lib/solaris_edge/.../duty_cycle.h`):

| Frame | When |
|---|---|
| SENSOR_DATA | every wake-up with readings; as an alert (priority 0, ACK) when a threshold was crossed |
| BATTERY_STATUS (with ACK) | first wake-up after a cold boot, then every `heartbeat_every_n` wake-ups; the ACK sets the clock |
| DEVICE_STATUS | first wake-up after a cold boot |
| HEARTBEAT | instead of SENSOR_DATA when there are no readings at all |
| NETWORK_STATUS | with BATTERY_STATUS: the link to the Gateway seen at the last wake-ups, retries and drops since boot |
| LOCATION | every wake-up once the GPS has had a fix, with `fix_age_s` (spec 004 FR-002) |
| TAG_REPORT | when the BLE scan heard a tag: strongest first, 22 per frame, more frames if needed (FR-003, FR-006) |
| ERROR (with ACK) | when a fault appears, once until it clears: `E_SENSOR_FAULT` (detail = sensor_id) or `E_HW_FAULT` (detail 1 PMU missing, 2 sensor chip missing, 3 brownout reset, 4 crash/watchdog reset) |

Expect a `boot` line with `"role":"edge"`, `"device_id"`, `"epoch"`, `"pmu":true` and `"radio":true`,
a `config` line, then one `wake` line per wake-up: battery, `sensors_found`, what was sent, how long
the radio part took (`radio_ms`), and `delivered` (ACKs received). `status` also shows the faults
already reported and the stored Gateway link. To see a fault ERROR on the bench, unplug the BME280:
the next wake-up sends one `E_HW_FAULT` (detail 2) and `"errors":1`, and the ones after it send none.
The `wake` line also has `"gps"` (sentences read, `fix_now`, `fix_age_s`), `"ble"` (`scan_ms`, `adverts`
seen, `tags`), `"location"` and `"tag_frames"`. GPS and BLE on the bench, `tag_id` from beacons, the
field-test settings and build flags: `../edge/docs/field-test.md`.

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

**Commands** (`lib/solaris_edge/.../downlink.h`). A CONFIG_UPDATE or COMMAND that arrives in the RX
window is handled there, and the node prints a `downlink` line. The Mesh Comm API ACKs it on arrival;
a rejected one also gets an ERROR back: `E_CFG_INVALID` (detail = TLV tag), `E_REPLAY` (a command
`gw_seq` older than the last one), `E_CMD_UNKNOWN`, or `E_UNSUPPORTED` for OTA_BEGIN. The last
`gw_seq` is kept in RTC memory and NVS; the same `gw_seq` again (a retry) is not run twice.

| COMMAND | What the node does |
|---|---|
| REPORT_NOW | reads again and sends SENSOR_DATA, BATTERY_STATUS and DEVICE_STATUS |
| IDENTIFY | blinks the charge LED at 4 Hz for 10 s, awake |
| REBOOT | restarts after the RX window (a cold boot: new epoch, DEVICE_STATUS) |
| FACTORY_RESET | erases the configuration, then restarts. The identity and `gw_seq` stay |

Over the air this needs the auth tag, so until the security layer exists use the serial stand-in:
`cmd identify`, `cmd report_now`, `cmd reboot`, `cmd factory_reset` or `cmd <hex code>`, with an
optional `gw_seq` (default: last + 1). For example, on a new node `cmd identify` blinks the LED
with `gw_seq` 1; `cmd identify 1` again prints `"result":"duplicate"`, and after `cmd report_now`
(`gw_seq` 2), `cmd reboot 1` prints `"result":"replay"`. A serial command never sends an ERROR.
The Gateway puts a queued command in its ACK, so a node only gets one on a wake-up that asks for an
ACK: by default every `heartbeat_every_n` wake-ups (1 hour), or after an alert.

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
- on the sink, `rx` lines for `HEARTBEAT` (90 s), `BATTERY_STATUS` (3 min), `NETWORK_STATUS` (15 min); with the `_sf8`
  envs 30 s, 60 s and 5 min;
- on the node, `"event":"delivery",…,"ok":true` for each battery report, which means the ACK came back;
- the OLED shows tx / ok / fail / rx / missing / duplicates and the last RSSI, SNR and hops.

Serial commands: `id`, `status` (all counters as JSON), `send` (node: battery report now), `time <unix>`,
`say <text>` and `advert` (node), see [Text, paths and adverts](#text-paths-and-adverts-scrum-81).

Results so far: [2026-11-22 bench test](../docs/validation/2026-11-22-phase-b-two-board-bench.md). The
link works, with no loss at 1 m. Range and relay are not tested yet.

## LOCATION and TAG_REPORT on the bench (spec 004)

The test node also sends a LOCATION every `SOLARIS_LOCATION_S` (120 s) and a TAG_REPORT with
`SOLARIS_TEST_TAG_COUNT` (3) made-up tags every `SOLARIS_TAGS_S` (180 s). It has no GPS or BLE code, so the
position is fixed (`SOLARIS_TEST_LAT_E7` / `SOLARIS_TEST_LON_E7`) and each one is logged with `"test":true`.
Serial commands `loc` and `tags [n]` send one now (`tags 22` is a full frame). The sink prints both types as
JSON. Results: [2026-11-25 bench test](../docs/validation/2026-11-25-bench-location-tags.md).

## Polling demo (SCRUM-62/63/64, MQTT contract v0.2)

The Gateway asks every node at once; each node answers after its own delay with the RSSI and SNR it
measured on the question and its battery. Frames `0x0C POLL` and `0x0D POLL_RESPONSE`
(binary-protocol.md OQ-13).

- **Gateway board** (`mesh_test_sink`): `poll <id>` sends a POLL to every node and prints
  `{"event":"poll_sent","poll_id":<id>,…}`. Each answer is a normal `rx` line (`POLL_RESPONSE`, with the
  board's `rssi`, `snr` and `rx_unix`). The Gateway software picks `poll_id` and the interval (20 s).
- **Node** (`mesh_poll_node`): listens all the time, sends nothing but answers, and shows name (or id),
  the last poll's number, RSSI, SNR, battery % and its delay on the OLED. Set once per board over USB,
  kept in flash:

```bash
pio run -e mesh_poll_node -t upload
pio device monitor -e mesh_poll_node
delay 2000        # node 1: 2000, node 2: 10000, node 3: 15000
name Node A       # as in HQ's names file; "name -" clears it
id                # prints the id and the saved name and delay
```

Without a name the screen shows the device id. `battery_pct` 255 on the wire means no battery reading.

### Answer timing (SCRUM-72)

- **About 0.8 s in every answer** is not the node's delay: it is the PC writing `poll <id>` to the
  Gateway board over USB serial, the POLL's ~0.4 s on the air at SF8, and the POLL_RESPONSE's ~0.4 s on the
  air back. `response_delay_ms` (contract v0.2) includes it.
- **Answers 1–5 s late at the edge of range (13.12, all with hops 0)** were neither retries (POLL and
  POLL_RESPONSE ask for no ACK) nor CAD. MeshCore holds each weak *flood* packet before handling it, so
  that relays with a better link forward first: (10^(0.85 − score) − 1) × its airtime, score 0..1 from the
  SNR. For a 37-byte packet at SF8 (386 ms on air) that is 0 at SNR 0, ~0.6 s at −5, ~1.5 s at −8 and
  ~2.3 s at −10 and below. The node held the POLL, then the Gateway board held the answer: 1.3–4.7 s
  together. Since 17.12 only a relay keeps that hold (`MeshCoreComm::calcRxDelay`); nodes and the Gateway
  board handle every packet at once.
- **Why it mattered beyond the timing:** the Gateway held a weak 959 ms SENSOR_DATA for 3.2 s at SNR −5
  and 5.8 s at −10 before ACKing it, so the ACK went out after the node's 3 s `ack_hold_ms` had ended and
  collided with the node's next frame. This loss happened only at long range, where SNR is low.

## Range settings (17.12, 20.12)

Default since 20.12: **433.875 MHz, BW 62.5 kHz, SF10, CR 4/6, 22 dBm.**

- **22 dBm** (10 until 17.12, then 20): the SX1262's most. About 100 mA more while transmitting than at
  10 dBm. On one desk use `-D SOLARIS_TX_POWER_DBM=2` (in `platformio.local.ini`).
- **SF10, CR 4/6** (SF8, CR 4/5 until 20.12; SCRUM-72): about 5 dB more sensitivity, and a stronger
  error-correcting code. Every frame is about 4× longer on air:

  | Packet on air | SF8, CR 4/5 | SF10, CR 4/6 |
  |---|---|---|
  | 37 B (HEARTBEAT, ACK, POLL) | 386 ms | 1.45 s |
  | 181 B (a full frame) | 1.12 s | 4.99 s |

  `edge_demo` therefore sends its 20 readings as 2 frames of 10.
- **Report intervals follow the SF** (`solaris_config.h`, `LORA_SF`): 3× longer at SF10, so a test node uses
  ~4.6 % of the channel with its ACKs (not ~14 %) and a relay ~1.2 %. `edge_demo` wakes every 120 s
  (~8.8 %, as 30 s did at SF8; it was ~35 %). An Edge alert waits up to 55 s for its ACK (25 s at SF8).
- **Home Assistant:** the offline rule is 3 × `solaris_report_interval_s` without a message. With the
  30 s default that is 90 s, shorter than these intervals: set it to 120 s (6 min) for SF10.
- **Timing follows the airtime.** The wait for an ACK before a retry is at least 6 × (frame + ACK airtime):
  22 s for a short frame and 41 s for a full one at SF10 (10 s at SF8, as before). The `ack_hold_ms` after a
  frame that asks for an ACK is at least the ACK's airtime + 2.5 s (4.3 s at SF10). See
  `MeshCommBase::ackWaitMs`.
- **All boards in one network run the same SF and CR.** To compare with the old setting, or for a fast bench
  test, flash the `_sf8` envs on every board: `mesh_test_sink_sf8`, `mesh_test_node_sf8`,
  `mesh_poll_node_sf8`, `relay_sf8`, `edge_demo_sf8`.
- **Noise floor** (SCRUM-71): on the Gateway board or a test/poll node, `noise [seconds] [dark]` (default
  10 s, at most 60) samples the instantaneous RSSI while nothing is on the air and prints
  `{"event":"noise","min":…,"p10":…,"median":…,"p90":…,"max":…,"busy":…,"meshcore_floor":…}`. `dark`
  turns the OLED off and stops its I2C traffic while sampling. Thermal noise at BW 62.5 kHz is about
  −120 dBm, so a median near −104 dBm (13.12) is interference. Measure each case for 30 s:

  ```text
  noise 30           # as in the field
  noise 30 dark      # screen off: does the board's own screen add noise?
  ```

  Then, with the same board: on a laptop on battery with a long USB cable, and at a quiet place away from
  houses. A floor that follows the board (USB, screen) is ours; one that follows the place is the
  environment. `status` now also reports MeshCore's own estimate, `noise_floor` (clamped at −120).

## Text, paths and adverts (SCRUM-81)

Three additions on the Gateway board (`mesh_test_sink`), the test nodes and the relay. None of them
changes the Solaris binary contract: they use MeshCore's own packets.

**Path.** Every `rx` line now carries `"path"`: the hash of each relay the frame passed, in order.
`[]` means the frame came directly. A hash is the first byte of the relay's public key, the `#xx` on its
OLED.

```json
{"event":"rx","rssi":-97.0,"snr":7.25,"hops":1,"path":["3f"],"rx_ms":123456,"rx_unix":0,"frame":{…}}
```

**Adverts: which board a hash belongs to.** Relays and test nodes send a MeshCore advert at boot (after a
random 5–30 s) and then every 12 h (`SOLARIS_ADVERT_INTERVAL_S`). It is signed with the board's key and
named `SOL-<device_id>`, plus ` relay` or the node's name. Every advert the board hears becomes an
`advert` line, so HQ can match `hash` to a `device_id`:

```json
{"event":"advert","hash":"3f","pub_key":"3f9a…","type":"repeater","name":"SOL-1a2b3c4d relay","sent_unix":0,"rssi":-88.0,"snr":9.5,"hops":0,"path":[],"rx_ms":4567}
```

`type` is `repeater` for a relay, `sensor` for a test node, and `chat` for a phone. MeshCore's apps see
our relays as repeaters. `advert` on the serial console sends one now. The test nodes now keep their
MeshCore identity in NVS like the relay, so their hash survives a reboot. Every `boot` line shows
`path_hash`.

**Text.** A text is a MeshCore channel message on the Solaris channel: `timestamp`, then `"<sender>:
<text>"`, up to 160 bytes (about 75 Hebrew letters). So a phone can take part:
1. Install the MeshCore app and pair it with a MeshCore companion radio (a T-Beam or Heltec with MeshCore's
   companion firmware).
2. Set the radio to 433.875 MHz, BW 62.5, SF 8 (or 10 with the `_sf10` envs), CR 5.
3. Add a private channel with the Solaris key, `SOLARIS_CHANNEL_KEY_HEX` in `solaris_config.h`.

On the Gateway board, `say <text>` sends from `HQ`. On a test node it sends from `SOL-<device_id> <name>`.
Every text the board hears becomes a `text` line, and the OLED shows it for 15 s. The OLED font has no
Hebrew letters, so Hebrew shows as symbols; the serial line is correct UTF-8.

```json
{"event":"text","from":"Ron","text":"מגיע לנקודה 3","sent_unix":1766000000,"rssi":-101.0,"snr":3.25,"hops":1,"path":["3f"],"rx_ms":7890,"rx_unix":1766000002}
```

After `say`, the board prints `text_sent`, or `text_error` if it could not send.

Not done yet:
- Yair's Gateway software ignores `text` and `advert` lines and the new `path` field. They still need MQTT
  topics, which come with Ron's contract v0.3.
- The Edge firmware (Oshri) sends no adverts. An Edge never forwards, so it never appears in a path.
- Direct messages to one board, and texts from a button on the board, are not done.
- The channel key is the development key, so anyone who has it can read the texts. A separate key for
  texts can come with the real keys.

## SENSOR_BATCH: compact sensor data (SCRUM-37)

`0x0E SENSOR_BATCH` carries the same readings as SENSOR_DATA in fewer bytes. Values are varints, so a
temperature takes 2 bytes instead of 4. It can also hold several wake-ups (samples), each with its
`age_s`, and a later sample may hold only the readings that changed. The layout is in
`binary-protocol.md` (OQ-14).

- **Sizes:** the Edge demo's 20 readings take 143 B as SENSOR_DATA and 99 B as one sample. Two wake-ups
  together take 151 B.
- **Building one:** `addBatchSample()` adds a sample and refuses one that no longer fits.
  `changedRecords()` keeps only the readings that changed.
- **Who decodes it:** the Gateway's Python codec, and `gateway/translate.py`, which publishes one MQTT
  `sensors` message per sample, at that sample's time.
- **Not switched yet:** the Edge firmware still sends SENSOR_DATA. Switching is Oshri's change, once the
  Gateway in the field runs this version.

Bench check: on a test node, type `batch`. That sends 3 made-up samples 30 s apart, and the sink prints
them as an `rx` line with `"type":"SENSOR_BATCH"` and `"samples":[{"age_s":60,…},…]`. `batch 8` sends
8 samples.

## 917–920 MHz (desk tests only)

Envs `mesh_test_node_918` and `mesh_test_sink_918` (section `[radio_il918]`): 918.5 MHz, BW 125 kHz, SF8,
2 dBm, at most 12 tags per TAG_REPORT (400 ms dwell time), longer intervals (under 1 % airtime). Our 433 MHz
boards lose about 77 dB at 918 MHz, so these envs are for checking the software on a desk; range needs the
915 MHz board version (Jira SCRUM-32, contract OQ-9).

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

20 dBm carries far indoors, so you may need different floors. Never remove an antenna to shorten the range.

MeshCore's stock repeater (env `T_Beam_S3_Supreme_SX1262_repeater` at commit `75b04ef`, then
`set radio 433.875,62.5,8,5` and `set tx 20`) also forwards Solaris frames, but reports nothing.

## Settings

`lib/solaris_meshcore/include/solaris/solaris_config.h`. Each value can be overridden in a git-ignored
`platformio.local.ini`.
- Radio: 433.875 MHz, BW 62.5 kHz, **SF10, CR 4/6, 22 dBm** (20.12; SF8, CR 4/5 and 10 → 20 dBm before; see Range settings).
- Channel key: the default is a public bench key. Phase B only, research R4 replaces it.
- Report intervals at SF10 (20.12): test node heartbeat 90 s, battery 180 s, network status 900 s, location
  360 s, tags 540 s. Relay: 180 s, 900 s, 900 s. At SF8 (`_sf8` envs) a third of that: 30, 60, 300, 120,
  180; relay 60, 300, 300. Each gets +0–10 % random.
- Relay: `SOLARIS_RELAY_MAX_HOPS` 6, `SOLARIS_RELAY_LOG_FORWARDS` 1 (one serial line per forward).
- Neighbours: a device counts while heard directly within `SOLARIS_NEIGHBOR_WINDOW_S` (600 s).
