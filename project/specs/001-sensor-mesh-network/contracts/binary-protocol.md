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
