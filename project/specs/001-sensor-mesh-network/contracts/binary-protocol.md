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

Unknown `msg_type` or `version` ≠ supported → Gateway counts `rx_rejected{malformed}` and
drops; node replies `ERROR(E_UNSUPPORTED)` to Gateway frames.

### SensorRecord (6 bytes)

| Size | Field |
|---:|---|
| 1 | `sensor_id` |
| 1 | `sensor_type` (registry below) |
| 4 | `value` int32, scaled by type's `scale`; `INT32_MIN` = read failure |

### Sensor type registry

| Code | Type | Unit | Scale | Valid range (default) |
|---:|---|---|---:|---|
| 0x01 | temperature | °C | 10⁻² | −40 … 85 |
| 0x02 | humidity | %RH | 10⁻² | 0 … 100 |
| 0x03 | pressure | hPa | 10⁻² | 300 … 1100 |
| 0x04 | illuminance | lx | 1 | 0 … 120000 |
| 0x05 | soil_moisture | % | 10⁻¹ | 0 … 100 |
| 0x06 | voltage | V | 10⁻³ | 0 … 30 |
| 0x80–0xFE | project/custom | declared in registry file | | |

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
| OQ-3 | Weaam · 2026-11-22 | **Location.** `contracts/mqtt-v0.1.md` has a `location` message (lat/lon), but no frame type carries a position. | Add `0x0A LOCATION`: `lat_e7:i32, lon_e7:i32, alt_m:i16, satellites:u8` (11 B), node→gw, priority 3, no ACK. Additive, so v1 stays. **Not implemented until agreed.** |
| OQ-4 | Weaam · 2026-11-22 | **Phase B transport.** "MeshCore encrypted datagram between a node and the Gateway" (peer datagrams, research R2/R4) needs per-node identities and onboarding, which are not built yet. | Phase B uses MeshCore `GRP_DATA` on one private channel (data-type `0xFF53`, MeshCore test range), flooded. Phase C moves to peer datagrams + direct routing. Only `MeshCoreComm` changes, see mesh-comm-api.md §8. |
| OQ-5 | Weaam · 2026-11-22 | **ACK body length rules.** The body is "`acked_msg_id, result, gw_time (gw→node only)` + optional embedded frame", but the receiver cannot tell the cases apart without a rule. | Decide by length: exactly 3 B = node→gw; ≥ 7 B = gw→node with `gw_time`, and any bytes after it are one complete embedded frame (≥ 22 B). 4–6 B, or 1–21 trailing bytes = malformed. Implemented this way. |
| OQ-6 | Weaam · 2026-11-22 | **Truncation of variable bodies.** CONFIG_UPDATE, COMMAND and ACK have no length field, so a frame cut short can still parse (rule 5 cannot catch it). | Accept: CONFIG_UPDATE and COMMAND always carry the auth tag, which fails on truncation, and an embedded frame carries its own tag. Telemetry types are fixed-size or counted and do catch it. |
| OQ-7 | Weaam · 2026-11-22 | **Retry semantics.** Rule 3 rejects a repeated `(epoch, seq)`, so a retry cannot reuse `seq`. | State it explicitly: a retry keeps `msg_id` and takes a new `seq`. Receivers de-duplicate retries by `msg_id`. Implemented (mesh-comm-api.md §4). |
| OQ-8 | Weaam · 2026-11-22 | **Framework version (research R1 / T002).** R1 picks Arduino-ESP32 3.x, but MeshCore builds its ESP32-S3 boards (T-Beam Supreme included) on `platformio/espressif32 6.11.0`, which is Arduino-ESP32 2.0.x. Its only 3.x build (ESP32-C6) is marked experimental. | Use espressif32 6.11.0 (Arduino 2.0.x) to match MeshCore, and revisit when MeshCore moves. `firmware/platformio.ini` pins it. |
| OQ-9 | Weaam · 2026-11-22 | **Radio (OD-1).** The team's boards are LilyGO T-Beam Supreme, **433 MHz** version. MeshCore has no 433 MHz preset. | Test radio settings: 433.875 MHz, BW 62.5 kHz, SF8, CR 4/5, 10 dBm, until the allowed power and duty cycle for 433.05–434.79 MHz in Israel are confirmed. |
| OQ-10 | Weaam · 2026-11-22 | **NETWORK_STATUS fields** have names but no defined meaning, and relays send it too (T062). | `hops`, `rssi`, `snr_q4`: the link to the Gateway, from the last Gateway frame heard (rssi/snr are the last hop only). `neighbor_count`: devices heard directly (0 hops) within the last 600 s, the Gateway counted once. `tx_retries`: own retransmissions since boot. `tx_drops`: own sends that got no ACK after all retries, plus, on a relay, packets not forwarded because they reached `ttl_hops`. Counters stop at 65535. Implemented this way. |
| OQ-11 | Weaam · 2026-11-22 | **Direct routing without onboarding (T040, T059).** OQ-4 waits for peer datagrams before direct routing, and T059 says to fall back to flood "after `retry_limit` failures", which would lose that message. | Route `GRP_DATA` frames direct along the reverse of the path of the Gateway's last flood (mesh-comm-api.md §8). Fall back to flood at the **first** missed ACK on a direct send, so the message's remaining retries flood and it still arrives. To keep paths checked, the transport may set `ack_req` on a routine frame, at most once a minute, when the path is over 5 min old. No frame or header change. Implemented this way. |
