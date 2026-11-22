# Mesh layer (Weaam)

What this layer does, how to flash the T-Beams, and how to run the two-board test.
Message format: [protocol-v1.md](protocol-v1.md).

## Decision: build on MeshCore, add only what it lacks

Yair's point is right: MeshCore already does most of what SRS section 4 asks for. We use it as a library
and do not rewrite it.

| SRS requirement | Who does it |
|---|---|
| Multi-hop forwarding, relays | MeshCore. Relays run MeshCore's **stock repeater firmware**. |
| Packet de-duplication | MeshCore (per packet) + us (per message, across retries) |
| Encryption | MeshCore: AES-128 with a private channel key |
| Hop limit / TTL | MeshCore repeaters (`flood.max`) + optional message expiry (ours) |
| Binary payload, 9 message types | **Ours:** `lib/solaris_protocol` |
| ACK, retries, QoS priority | **Ours:** `lib/solaris_mesh`. MeshCore has none of these for channel packets. |
| RSSI/SNR, link statistics | MeshCore reports them per packet, we collect them in `LinkStats` |
| 433 MHz radio settings | **Ours.** MeshCore has no 433 MHz preset. |

Why a channel (`GRP_DATA`) and not MeshCore's per-contact messages: every node talks to "the gateway",
with no contact exchange or adverts. One shared key is the onboarding step. Yair can later replace it with
per-node keys if the security design needs that.

## Code map

```
lib/solaris_protocol/    frame codec + JSON, no Arduino: builds for ESP32 and the PC
lib/solaris_mesh/        MeshComm API, reliability rules, MockMeshComm (in-memory mesh)
src/mesh_node/           T-Beam firmware: MeshCoreComm + test app (node / sink roles)
tools/solaris_protocol.py  same codec in Python, for a PC-side gateway
test/                    unit tests (pio test -e native)
boards/                  T-Beam Supreme board file, copied from MeshCore
```

## Setup (once)

```bash
brew install platformio
```

```bash
pio test -e native
```

The tests need no boards. Expect `23 test cases: 23 succeeded`.

## Two-board test

Board A is a **node**, board B is the **sink** (the gateway side). Plug in one board at a time.

```bash
pio run -e tbeam_node -t upload
```

```bash
pio run -e tbeam_sink -t upload
```

Then plug both in and watch the sink:

```bash
pio device monitor -e tbeam_sink
```

What you should see:

1. A `boot` line on each board, with its node ID and `"freq_mhz":433.875`.
2. On the sink, every 30 s a `heartbeat` and every 60 s a `battery_status`, for example
   `{"event":"rx","rssi":-41.0,"snr":12.25,"hops":0,"frame":{"type":"battery_status","src":"…",…}}`
3. On the node, a `delivery` line with `"ok":true` for each battery report. That proves the ACK came back.
4. The OLED shows tx / ok / fail / rx counters and the last RSSI/SNR. You can walk away from the sink
   with the node and watch the numbers, no laptop needed.

Serial commands on both boards: `id`, `status` (all counters as JSON), `send` (battery report now).

**If nothing arrives:** check that both antennas are screwed on *before* power-up (transmitting without an
antenna can damage the SX1262). Check that both boards print the same frequency, and that the 433 MHz
antennas really are 433.

## Relay (third board, phase C)

No custom firmware needed:

1. Flash MeshCore's `T_Beam_S3_Supreme_SX1262_repeater` firmware (MeshCore web flasher, or `pio run -e
   T_Beam_S3_Supreme_SX1262_repeater -t upload` inside a MeshCore checkout).
2. In its serial console (115200):

```
set radio 433.875,62.5,8,5
set tx 10
set name solaris-relay-1
reboot
```

The relay cannot read our frames, since it doesn't have the channel key. It just forwards them. To test
multi-hop, put the node and the sink out of each other's range with the relay between them. On the sink,
`"hops":1` confirms the path.

## Settings

All in `src/mesh_node/solaris_config.h`, and each can be overridden in a git-ignored
`platformio.local.ini`:

```ini
[tbeam_base]
build_flags =
  ${tbeam_base.build_flags}
  -D SOLARIS_CHANNEL_KEY_HEX=\"<32 hex chars>\"
  -D SOLARIS_TX_POWER_DBM=10
```

- **Frequency 433.875 MHz, BW 62.5 kHz, SF8, CR 4/5.** Our boards are the 433 MHz version.
- **TX power 10 dBm** until we confirm the legal limit for 433 MHz in Israel (open item below).
- **Channel key:** the default is a known test key. Use a real one in `platformio.local.ini`, never in git.

## For the team

- **Oshri:** include `solaris/mesh_comm.h` and use `send()`; nothing else from the radio. Until the radio
  code is merged into your build, `MockMeshComm` behaves the same in tests. Battery percent in
  `main.cpp` is a rough estimate. Your power manager should replace it with the AXP2101 fuel gauge.
- **Yair:** the sink firmware is the radio half of a PC-side gateway. It prints one JSON line per frame on
  USB serial, so a Python gateway can read the port and publish to MQTT. `tools/solaris_protocol.py`
  decodes the same frames if you prefer raw bytes. If the gateway ends up on an ESP32, use
  `MeshCoreComm` with `accept_gateway_dest = true`.
- **Ron:** frame field names in the JSON match the Python decoder. The mapping to your MQTT contract is
  in protocol-v1.md section 6.

## Open items (mine)

- [ ] Confirm the legal power and duty cycle for 433.05–434.79 MHz in Israel, then set `SOLARIS_TX_POWER_DBM`.
- [ ] Measure range and PDR at 433 MHz with the two boards (indoor, outdoor), then pick SF.
- [ ] Agree on the wake-window design with Oshri and Yair (protocol-v1.md section 7).
- [ ] Relay power supply, with Oshri.
- [ ] Get the team to review protocol-v1.md.
- [ ] Request a permanent MeshCore data-type ID before the project is public.
