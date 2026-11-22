# Solaris Net mesh protocol v1

Owner: Weaam (Mesh layer). Reviewers: Oshri (edge node), Yair (gateway).
Status: draft for review. Code: `lib/solaris_protocol` (C++), `tools/solaris_protocol.py` (Python).

## 1. Where the frame lives

```
LoRa packet (MeshCore)
└─ PAYLOAD_TYPE_GRP_DATA on the private "Solaris Net" channel
   ├─ channel hash (1 B)  ─┐
   ├─ MAC (2 B)            │  MeshCore: AES-128 with the channel key
   └─ encrypted data ──────┘
      ├─ data_type   u16 = 0xFF53   (MeshCore dev range, see below)
      ├─ length      u8
      └─ Solaris frame (this document), max 165 bytes
```

MeshCore already provides, for every packet: flood routing through repeaters (relay nodes run MeshCore's
stock repeater firmware), packet-level de-duplication, hop limit (`flood.max` on repeaters), and
encryption with the channel key. Group packets have **no** ACK or retry in MeshCore, so section 4 adds them.

`0xFF53` is in MeshCore's FF00–FFFF testing range (`docs/number_allocations.md` in MeshCore). Before the
project is published we should request a permanent data-type ID.

## 2. Header (17 bytes, little-endian)

| Offset | Size | Field | Notes |
|---|---|---|---|
| 0 | 1 | `version` | `1`. Receivers drop other versions. |
| 1 | 1 | `msg_type` | Section 3. |
| 2 | 1 | `flags` | bit 0 `ACK_REQUESTED`, bit 1 `HIGH_PRIORITY`, bits 2–3 `attempt` (0–3), bits 4–7 reserved (send 0). |
| 3 | 4 | `src_id` | Sender's node ID. On T-Beam: first 4 bytes of SHA-256(factory MAC). |
| 7 | 4 | `dst_id` | `0x00000000` = the gateway, `0xFFFFFFFF` = everyone, otherwise one node. |
| 11 | 2 | `seq` | Per-sender counter, starts at a random value on boot. `(src_id, seq)` is the message ID. |
| 13 | 4 | `timestamp` | Unix seconds, `0` if the sender has no valid clock. |

## 3. Message types

All bodies are little-endian. "Size" is the body only; add 17 for the full frame.

| Code | Type | Body | Size |
|---|---|---|---|
| `0x01` | `SENSOR_DATA` | `count u8`, then `count` × (`sensor_id u8`, `kind u8`, `value f32`) | 1 + 6n (n ≤ 24) |
| `0x02` | `DEVICE_STATUS` | `fw_major u8`, `fw_minor u8`, `fw_patch u8`, `status_code u16`, `uptime_s u32`, `battery_mv u16` | 13 |
| `0x03` | `BATTERY_STATUS` | `battery_mv u16`, `percent u8` (0–100, `0xFF` unknown), `flags u8` (bit 0 charging, bit 1 external power) | 4 |
| `0x04` | `HEARTBEAT` | `uptime_s u32`, `battery_mv u16` | 6 |
| `0x05` | `CONFIG_UPDATE` | `count u8`, then `count` × (`key u8`, `value i32`) | 1 + 5n (n ≤ 24) |
| `0x06` | `COMMAND` | `command_id u8`, `arg_len u8`, `args[arg_len]` | 2 + n (n ≤ 32) |
| `0x07` | `ACK` | `acked_seq u16`, `result u8` (0 = accepted) | 3 |
| `0x08` | `ERROR` | `error_code u16`, `detail_len u8`, `detail[detail_len]` ASCII | 3 + n (n ≤ 64) |
| `0x09` | `NETWORK_STATUS` | `last_rssi_dbm i16`, `last_snr_q4 i8` (dB × 4), `rx_count u16`, `tx_count u16`, `fail_count u16`, `neighbor_count u8` | 10 |
| `0x0A` | `LOCATION` | `lat_e7 i32`, `lon_e7 i32` (degrees × 10⁷), `alt_m i16`, `satellites u8` | 11 |

`LOCATION` is not in the SRS list of nine. It is added because the T-Beam has GPS and the MQTT contract
v0.1 already has a `location` message.

Sensor `kind`: 1 temperature °C, 2 humidity %, 3 pressure hPa, 4 voltage V, 5 current mA, 6 light lux,
255 generic, 0 unknown. CONFIG_UPDATE keys and COMMAND IDs are defined together with Oshri and Yair and are
not part of v1 yet.

## 4. Reliability rules (`lib/solaris_mesh`)

1. **ACK.** A frame with `ACK_REQUESTED`, addressed to one node or to the gateway, is answered with an
   `ACK` frame (`dst_id` = original `src_id`, `acked_seq` = original `seq`). Broadcasts are never ACKed.
2. **Retries.** Without an ACK the sender retries up to 3 times, waiting 10 s, 20 s, 40 s, then 40 s
   before giving up, plus up to 2 s random jitter each time. That is about 2 minutes worst case.
3. **Attempt bits.** Each retry sets `attempt` to 1, 2 or 3. That changes the bytes, so MeshCore repeaters
   do not throw the retry away as a copy of the first try.
4. **De-duplication.** Receivers keep the last 32 `(src_id, seq)` pairs. A repeat is not passed to the
   application again, but it **is** ACKed again, since the first ACK was probably lost.
5. **Priority.** Routine sends wait a random 0–2 s, so nodes that woke together do not collide.
   `HIGH_PRIORITY` (alerts) and ACKs go out immediately.
6. **Expiry (optional).** If `max_age_s` is set and both clocks are valid, frames older than that are
   dropped. Off by default, since most nodes have no clock until the gateway or GPS sets it.
7. **Hop limit** is MeshCore's: repeaters drop floods that passed more than `flood.max` repeaters.

## 5. Compatibility

- Receivers **ignore bytes after the known body**. A sender may append new fields at the end of a body
  without changing `version`.
- New message types can be added without changing `version`. Old receivers report them as unknown and
  drop them.
- Anything that changes existing offsets or meanings needs `version = 2`.

## 6. Mapping to the MQTT contract (v0.1)

Ron's `contracts/mqtt-v0.1.md` defines `battery`, `heartbeat` and `location`. The gateway (Yair) maps:

| Mesh frame | MQTT message | Extra fields the gateway can fill in |
|---|---|---|
| `BATTERY_STATUS` | `battery` | `seq_num` ← `seq`, `rssi`/`snr` from the radio |
| `HEARTBEAT` | `heartbeat` | same, plus `fw_ver` from the last `DEVICE_STATUS` |
| `LOCATION` | `location` | same |

Exact JSON field names follow Ron's contract. That contract is not on GitHub yet, so the mapping must be
confirmed when it is pushed.

## 7. Commands for sleeping nodes (proposal)

Use a **wake window**, not continuous listening. After each report, the node keeps its radio in receive
mode for about 3 s. The gateway queues `COMMAND` and `CONFIG_UPDATE` frames for a node and sends them as
soon as it hears any frame from that node. So a command waits at most one reporting interval. The dashboard
shows it as *pending* until the node's `ACK` arrives, as Yair asked.

## 8. Test vectors

Every implementation must produce exactly these bytes.

`BATTERY_STATUS` from `11223344` to the gateway, seq `0x0102`, timestamp 1700000000, ACK requested,
3987 mV, 85 %:

```
01 03 01 44 33 22 11 00 00 00 00 02 01 00 F1 53 65 93 0F 55 00
```

`SENSOR_DATA` from `a1b2c3d4`, seq 7, no clock, temperature 23.5 °C (sensor 1), humidity 61.25 %
(sensor 2):

```
01 01 00 D4 C3 B2 A1 00 00 00 00 07 00 00 00 00 00 02 01 01 00 00 BC 41 02 02 00 00 75 42
```

Checked by `pio test -e native` and `python3 tools/solaris_protocol.py`.
