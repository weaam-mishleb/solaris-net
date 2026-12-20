# Contract: Solaris Protocol v1 (over-the-air application frame)

Carried as the plaintext of a MeshCore encrypted datagram between a node and the Gateway.
All multi-byte integers **little-endian**. Single source of truth:
`firmware/lib/solaris_protocol/`; Python mirror `tools/solaris_proto/`; golden vectors
`firmware/test/vectors/`. Changes follow constitution Principle V.

## Frame layout

| Off | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 1 | `ver_flags` | bits 7-4 protocol version (=1); bit 3 `ack_req`; bit 2 `auth` (tag present); bits 1-0 priority (0 = highest) |
| 1 | 1 | `msg_type` | see table |
| 2 | 4 | `device_id` | sender (or target, for Gateway→node frames) |
| 6 | 2 | `msg_id` | per-sender rolling id; echoed in ACK/ERROR |
| 8 | 2 | `epoch` | boot counter (replay window) |
| 10 | 2 | `seq` | per-epoch counter (replay window) |
| 12 | 4 | `timestamp` | Unix seconds (node clock, synced from Gateway); 0 = unknown |
| 16 | 1 | `status` | status bitfield, see below |
| 17 | 2 | `battery_mv` | 0 = not measured |
| 19 | 3 | `fw_ver` | major, minor, patch |
| 22 | n | `body` | type-specific |
| 22+n | 8 | `auth_tag` | only if `auth`=1: HMAC-SHA256(k_node, bytes[0..22+n))[0..8] |

Header = **22 bytes**. Max frame = MeshCore datagram payload limit (verify in Phase A;
expected ~184 B before padding) — encoders MUST reject frames that exceed it.

## Message types

| Code | Type | Direction | Default priority | ACK by default | Body |
|---:|---|---|---:|---|---|
| 0x01 | SENSOR_DATA | node→gw | 2 (0 if threshold crossed) | no (yes if alert) | `count:u8` + `count × SensorRecord` |
| 0x02 | DEVICE_STATUS | node→gw | 2 | no | `reset_reason:u8, uptime_s:u32, free_heap:u32, state:u8` (state 1 = onboarding) |
| 0x03 | BATTERY_STATUS | node→gw | 2 | no | `pct:u8, charging:u8, solar_mv:u16` |
| 0x04 | HEARTBEAT | node→gw | 3 | no | empty |
| 0x05 | CONFIG_UPDATE | gw→node | 1 | **yes**, auth **required** | `config_version:u16` + TLV config items |
| 0x06 | COMMAND | gw→node | 1 | **yes**, auth **required** | `cmd_id:u16, gw_seq:u32, cmd:u8, params…` |
| 0x07 | ACK | both | 1 | — | `acked_msg_id:u16, result:u8, gw_time:u32 (gw→node only)` + optional embedded CONFIG_UPDATE/COMMAND frame |
| 0x08 | ERROR | both | 0 | yes | `ref_msg_id:u16, code:u16, detail:u16` |
| 0x09 | NETWORK_STATUS | node→gw | 3 | no | `hops:u8, rssi:i8, snr_q4:i8, neighbor_count:u8, tx_retries:u16, tx_drops:u16` |
| 0x0A | LOCATION | node→gw | 3 | no | `lat_e7:i32, lon_e7:i32, alt_m:i16, satellites:u8, fix_age_s:u16` (13 B, OQ-3) |
| 0x0B | TAG_REPORT | node→gw | 2 | no | `lat_e7:i32, lon_e7:i32, fix_age_s:u16, count:u8` + `count × TagRecord` (OQ-12) |
| 0x0C | POLL | gw→all nodes | 1 | no | `poll_id:u32` (4 B). Header `device_id` = `ffffffff` (every node). Polling demo, OQ-13 |
| 0x0D | POLL_RESPONSE | node→gw | 1 | no | `poll_id:u32, node_rssi:i8, node_snr_q4:i8, battery_pct:u8` (7 B). `battery_pct` 0–100, `255` = no reading. Polling demo, OQ-13 |
| 0x0E | SENSOR_BATCH | node→gw | 2 | no | `sample_count:u8` + samples, see [SENSOR_BATCH](#sensor_batch-0x0e). Compact SENSOR_DATA, several samples per frame, OQ-14 |

Unknown `msg_type` or `version` ≠ supported → Gateway counts `rx_rejected{malformed}` and
drops; node replies `ERROR(E_UNSUPPORTED)` to Gateway frames.

### SensorRecord (6 bytes)

| Size | Field |
|---:|---|
| 1 | `sensor_id` |
| 1 | `sensor_type` (registry below) |
| 4 | `value` int32, scaled by type's `scale`; `INT32_MIN` = read failure |

### SENSOR_BATCH (0x0E)

The readings of SENSOR_DATA in fewer bytes, and readings from several measurement times
(samples) in one frame.

| Field | Size | Meaning |
|---|---:|---|
| `sample_count` | 1 | 1 … 16 |
| per sample: `age_s` | varint | seconds from the measurement to the header `timestamp`, 0 … 65535 |
| per sample: `count` | 1 | records in this sample, ≥ 1 |
| per record: `sensor_id`, `sensor_type` | 1 + 1 | as in SensorRecord |
| per record: `value` | varint | the SensorRecord value (same scale), zigzag-encoded |

- **varint**: unsigned LEB128, shortest form, at most 5 bytes / 32 bits. Anything longer, unfinished
  or not the shortest form is `bad_length`.
- **zigzag**: `(v << 1) ^ (v >> 31)`, so 0, −1, 1, −2 … become 0, 1, 2, 3 …. A value of ±63 takes
  1 byte, ±8191 2 bytes, ±1 048 575 3 bytes. `INT32_MIN` (read failure) takes 5.
- At most **46** records in all (one sample of 3-byte records), and the body must still fit in
  143 bytes. The body ends exactly where the last sample ends; a leftover byte is `bad_length`.
- **Only what changed:** a sample may leave out readings that did not change since the sample
  before it in the same frame. Every value is absolute, so a lost frame loses only its own
  readings, never the meaning of another frame's.
- The measurement time of a sample is `timestamp − age_s` (or the receive time − `age_s` when the
  node's clock is unknown), as for `fix_age_s`.
- The Gateway publishes one MQTT `sensors` message per sample, oldest first, each with its own
  `timestamp` and the frame's `seq_num`.

Example, the Edge field demo's 20 readings: SENSOR_DATA 143 B (1041 ms at SF8/62.5, 521 ms at
SF8/125) → one-sample SENSOR_BATCH 99 B (796 ms, **398 ms**: under the 400 ms dwell limit of
917–920 MHz, SCRUM-37). Two wake-ups in one frame: 151 B, 521 ms per wake-up at SF8/62.5. At the SF10 / CR 4/6 default (20.12) the same frames take 4.59 s → 3.41 s, and two wake-ups 2.3 s per wake-up instead of 4.59 s.

### Position fields (LOCATION, TAG_REPORT)

| Field | Meaning | Rule (codec rejects with `field_range`) |
|---|---|---|
| `lat_e7`, `lon_e7` | degrees × 10⁷ (WGS84) | −900 000 000 … 900 000 000 and −1 800 000 000 … 1 800 000 000 |
| `alt_m` | metres above sea level (LOCATION only) | any i16 |
| `satellites` | satellites in the fix (LOCATION only) | ≥ 1. 0 would mean "no fix": a node sends no LOCATION without a fix, and a frame with 0 is rejected |
| `fix_age_s` | seconds from the GPS fix to the frame's `timestamp` | `65535` = that old or older (stale). In TAG_REPORT it also means "no usable position": the tags are not placed |

The header `timestamp` stays the send time, as for every type (it is what latency is measured
from). The fix time is `timestamp − fix_age_s`, or the receive time − `fix_age_s` when the
node's clock is unknown.

### TagRecord (6 bytes)

| Size | Field |
|---:|---|
| 4 | `tag_id`: the BLE beacon's fixed 32-bit id (how it is derived from iBeacon/Eddystone: Edge layer, spec 004 Q2) |
| 1 | `rssi`: i8 dBm, −127 … 0, the beacon's strongest signal at this node in the scan (else `field_range`) |
| 1 | `age_s`: seconds from when the node last heard the tag to the frame's `timestamp`, 255 = that or more |

A TAG_REPORT holds at most **22** records (11 + 6 × 22 = 143 B, the largest body). A node that
heard more sends more TAG_REPORTs in the same cycle. `count` 0 is valid (nothing heard).

### Sensor type registry

| Code | Type | Unit | Scale | Valid range (default) |
|---:|---|---|---:|---|
| 0x01 | temperature | °C | 10⁻² | −40 … 85 |
| 0x02 | humidity | %RH | 10⁻² | 0 … 100 |
| 0x03 | pressure | hPa | 10⁻² | 300 … 1100 |
| 0x04 | illuminance | lx | 1 | 0 … 120000 |
| 0x05 | soil_moisture | % | 10⁻¹ | 0 … 100 |
| 0x06 | voltage | V | 10⁻³ | 0 … 30 |
| 0x80 | altitude (barometric) | m | 10⁻¹ | −500 … 9000 |
| 0x81 | acceleration (one axis) | g | 10⁻³ | −16 … 16 |
| 0x82 | angular_rate (one axis) | deg/s | 10⁻¹ | −2048 … 2048 |
| 0x83 | magnetic_field (one axis) | µT | 10⁻¹ | −3000 … 3000 |
| 0x84 | heading (from magnetic north) | deg | 10⁻¹ | 0 … 360 |
| 0x85 | tilt (from level) | deg | 10⁻¹ | 0 … 180 |
| 0x86–0xFE | project/custom | added to this table | | |

0x80–0x85 are the T-Beam Supreme's on-board sensors (barometer, QMI8658 IMU, QMC6310
magnetometer), sent by the Edge field-demo build (`edge/docs/field-demo.md`). An axis has its own
`sensor_id`; the node's sensor ids are listed there.

New types are additive (MINOR protocol change; gateway publishes unknown types generically).

### Status bitfield (`status`)

bit0 sensor_fault · bit1 low_battery · bit2 threshold_crossed · bit3 config_pending_apply ·
bit4 clock_unsynced · bit5 rtc_reset · bit6 ota_in_progress · bit7 reserved.

### ERROR codes

`0x0001` E_MALFORMED · `0x0002` E_UNSUPPORTED · `0x0003` E_AUTH_FAIL · `0x0004` E_REPLAY ·
`0x0010` E_CFG_INVALID · `0x0011` E_CMD_UNKNOWN · `0x0020` E_SENSOR_FAULT ·
`0x0021` E_HW_FAULT · `0x0030` E_OTA_FAIL.

### COMMAND codes

`0x01` REPORT_NOW · `0x02` REBOOT · `0x03` IDENTIFY (blink LED) · `0x04` OTA_BEGIN
(params: image hash, size, url-or-mesh) · `0x05` FACTORY_RESET.

### Config TLV items (CONFIG_UPDATE body)

`tag:u8, len:u8, value[len]` — tags: `0x01` report_interval_s:u32 · `0x02`
heartbeat_every_n:u8 · `0x03` low_batt_mv:u16 · `0x04` low_batt_interval_mult:u8 · `0x05`
rx_window_ms:u16 · `0x06` retry_limit:u8 · `0x07` ttl_hops:u8 · `0x08` ack_policy:u16 ·
`0x10` threshold: `sensor_id:u8, low:i32, high:i32`. Unknown tags are ignored (forward
compatibility); out-of-range values → whole update rejected with `E_CFG_INVALID`.

## Validation rules (receiver)

1. Length ≥ 22 and ≤ max; version supported; type known.
2. Sender `device_id` matches the MeshCore sender identity and is `APPROVED` (gateway).
3. `(epoch, seq)` strictly greater than last accepted from that sender, else `E_REPLAY`.
4. If `auth`=1 or type requires auth: tag verifies (constant-time compare), else
   `E_AUTH_FAIL`.
5. Body length consistent with type.

## Key derivation

`k_node = HKDF-SHA256(ikm = X25519(node, gateway) shared secret, salt = "solaris-v1",
info = device_id || gateway_device_id, L = 32)`.

## Versioning

Protocol version in `ver_flags`. Additive changes (new types, new TLV tags, new sensor
types) keep v1. Any change to header layout or existing field semantics → v2, with Gateway
supporting v1+v2 during migration.

## Open questions

Recorded under constitution I by the implementer of `firmware/lib/solaris_protocol`. Code follows the
contract above until each item is agreed by the reviewers (Oshri, Weaam, Yair).

| ID | Owner · date | Finding | Proposed change |
|---|---|---|---|
| OQ-1 | Weaam · 2026-11-22 | **Max frame size, measured** against MeshCore source (commit `75b04ef`): a Solaris frame can be at most **165 B** inside a channel `GRP_DATA` packet (184 − 1 channel hash − 15 padding − 3 data-type/length) and **167 B** inside a peer datagram. "~184 B" above is too high. | Set max frame = 165 B. Then SENSOR_DATA holds at most 23 records, or 22 with an auth tag. Implemented as `kMaxFrameSize`. |
| OQ-2 | Weaam · 2026-11-22 | **Cipher mode, for Yair.** MeshCore encrypts with AES-128 in **ECB** mode with zero padding (`Utils::encrypt`), not CBC as research R3 says. The MAC is HMAC-SHA256 truncated to 2 bytes, as R3 says. | Correct R3. Since ECB maps equal 16-byte blocks to equal ciphertext, the security design should not rely on MeshCore for confidentiality of repeated content. The 8-byte app auth tag decision stands. |
| OQ-3 | Weaam · 2026-11-22 | **Location.** `contracts/mqtt-v0.1.md` has a `location` message (lat/lon), but no frame type carries a position. | Add `0x0A LOCATION`, node→gw, priority 3, no ACK. Additive, so v1 stays. **Revised 2026-11-24 from Yair's review:** `satellites = 0` means "no position" and is rejected by the codec, and a `fix_age_s:u16` field (13 B body) gives the fix time without changing the header `timestamp` (still the send time, which latency is measured from). Yair: approved (2026-11-24). Oshri: pending. Implemented (codec C++ and Python, golden vectors). |
| OQ-4 | Weaam · 2026-11-22 | **Phase B transport.** "MeshCore encrypted datagram between a node and the Gateway" (peer datagrams, research R2/R4) needs per-node identities and onboarding, which are not built yet. | Phase B uses MeshCore `GRP_DATA` on one private channel (data-type `0xFF53`, MeshCore test range), flooded. Phase C moves to peer datagrams + direct routing. Only `MeshCoreComm` changes, see mesh-comm-api.md §8. |
| OQ-5 | Weaam · 2026-11-22 | **ACK body length rules.** The body is "`acked_msg_id, result, gw_time (gw→node only)` + optional embedded frame", but the receiver cannot tell the cases apart without a rule. | Decide by length: exactly 3 B = node→gw; ≥ 7 B = gw→node with `gw_time`, and any bytes after it are one complete embedded frame (≥ 22 B). 4–6 B, or 1–21 trailing bytes = malformed. Implemented this way. |
| OQ-6 | Weaam · 2026-11-22 | **Truncation of variable bodies.** CONFIG_UPDATE, COMMAND and ACK have no length field, so a frame cut short can still parse (rule 5 cannot catch it). | Accept: CONFIG_UPDATE and COMMAND always carry the auth tag, which fails on truncation, and an embedded frame carries its own tag. Telemetry types are fixed-size or counted and do catch it. |
| OQ-7 | Weaam · 2026-11-22 | **Retry semantics.** Rule 3 rejects a repeated `(epoch, seq)`, so a retry cannot reuse `seq`. | State it explicitly: a retry keeps `msg_id` and takes a new `seq`. Receivers de-duplicate retries by `msg_id`. Implemented (mesh-comm-api.md §4). |
| OQ-8 | Weaam · 2026-11-22 | **Framework version (research R1 / T002).** R1 picks Arduino-ESP32 3.x, but MeshCore builds its ESP32-S3 boards (T-Beam Supreme included) on `platformio/espressif32 6.11.0`, which is Arduino-ESP32 2.0.x. Its only 3.x build (ESP32-C6) is marked experimental. | Use espressif32 6.11.0 (Arduino 2.0.x) to match MeshCore, and revisit when MeshCore moves. `firmware/platformio.ini` pins it. |
| OQ-9 | Weaam · 2026-11-22 | **Radio (OD-1).** The team's boards are LilyGO T-Beam Supreme, **433 MHz** version. MeshCore has no 433 MHz preset. | Test radio settings: 433.875 MHz, BW 62.5 kHz, SF8, CR 4/5, 10 dBm, until the allowed power and duty cycle for 433.05–434.79 MHz in Israel are confirmed. **Answered 2026-11-25 (Boaz):** 917–920 MHz is preferred; 433 MHz is not ruled out. The field test (spec 004) stays at 433.875 MHz, 10 dBm, on the 433 MHz boards we have. The final system moves to 917–920 MHz (LoRaWAN plan AS923-4, opened in Israel), which needs the 915 MHz board version: a 433 MHz board is matched for 433. Limits there, per TTN and still to be checked against the official text: 16 dBm EIRP, 1 % duty cycle, 400 ms dwell time. Today a frame takes 386–468 ms (SF8, BW 62.5) and a 22-tag TAG_REPORT 1.12 s, so 917–920 needs SF8/BW 125 kHz with at most 12 tags per TAG_REPORT (398 ms), or SF7/BW 125 kHz (22 tags, 317 ms). **2026-12-17 (Boaz):** after the 13.12 range test, transmit at **20 dBm** at 433.875 MHz (firmware default since then; bench builds set 2 dBm). **2026-12-20 (Weaam):** default now **SF10, CR 4/6, 22 dBm** for range; SF8 / CR 4/5 stay as `_sf8` build envs. The allowed power at 433 MHz is still to be confirmed (SCRUM-28). |
| OQ-10 | Weaam · 2026-11-22 | **NETWORK_STATUS fields** have names but no defined meaning, and relays send it too (T062). | `hops`, `rssi`, `snr_q4`: the link to the Gateway, from the last Gateway frame heard (rssi/snr are the last hop only). `neighbor_count`: devices heard directly (0 hops) within the last 600 s, the Gateway counted once. `tx_retries`: own retransmissions since boot. `tx_drops`: own sends that got no ACK after all retries, plus, on a relay, packets not forwarded because they reached `ttl_hops`. Counters stop at 65535. Implemented this way. |
| OQ-12 | Weaam · 2026-11-24 | **Tags (spec 004 FR-004).** The field test reports which BLE tags each node heard, and every report must stand on its own. | Add `0x0B TAG_REPORT`, node→gw, priority 2, no ACK: the node's position (`lat_e7`, `lon_e7`, `fix_age_s` as LOCATION) and up to 22 TagRecords (`tag_id:u32`, `rssi:i8` −127…0, `age_s:u8`). Body 11 + 6 × count bytes. Additive, so v1 stays. Proposed by Yair in spec 004; reviewers Oshri, Weaam, Yair. Implemented (codec C++ and Python, golden vectors). The MQTT side is `solaris/tags/<tag_id>/location` (Ron, `contract/mqtt-v0.1-tags`). OQ-11 is taken by the direct-routing PR. |
| OQ-13 | Weaam · 2026-12-08 | **Polling demo (SCRUM-62, MQTT contract v0.2 / SCRUM-55).** For the demo the Gateway asks every node at once and each node answers after its own delay, with the RSSI and SNR it measured on the question and its battery. No v1 frame does this. | Add `0x0C POLL`, gw→all nodes, priority 1, no ACK, no auth: `poll_id:u32`, header `device_id` `ffffffff`. A node accepts a POLL only with that broadcast id; a Gateway ignores POLLs. Add `0x0D POLL_RESPONSE`, node→gw, priority 1, no ACK: `poll_id:u32` (echoed), `node_rssi:i8` (dBm), `node_snr_q4:i8` (SNR × 4, as NETWORK_STATUS), `battery_pct:u8` (255 = no reading). Priority 1, like ACK, so neither gets the 0–2 s jitter of priority 2–3 and the node's delay stays exact. No auth on POLL: it only asks for an answer and changes nothing on the node, unlike COMMAND. The node's name is not on the radio: HQ takes it from the names file (v0.2 OQ4). Additive, so v1 stays. Proposed by Yair in SCRUM-62; reviewers Oshri, Yair, Ron. Implemented (codec C++ and Python, golden vectors). |
| OQ-14 | Weaam · 2026-12-17 | **Compact sensor data (SCRUM-37, SCRUM-81).** A SENSOR_DATA record is 6 B whatever the value, and each wake-up is its own frame with its own 22 B header and MeshCore overhead. The 20 readings of the Edge field demo take 521 ms at 917–920 MHz SF8/125, over the 400 ms dwell limit. | Add `0x0E SENSOR_BATCH` (above), additive (v1). SENSOR_DATA stays: an Edge switches when its Gateway decodes SENSOR_BATCH (the Python codec and `gateway/translate.py` do). Open for the MQTT contract (Ron): the samples of one frame share a `seq_num`, so the ingestor marks every sample after the first `duplicate`, although it stores all of them; a sample index in MQTT, or `seq_num` kept per frame on purpose, would fix that. |
