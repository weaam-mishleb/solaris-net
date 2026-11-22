# Data Model: Solaris Net End-to-End Sensor Mesh Network

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Date**: 2026-11-21

Where each entity lives: **N** = node NVS/RTC, **G** = Gateway NVS/LittleFS,
**HA** = Home Assistant entities/helpers, **DB** = InfluxDB via `solaris-ingest`.

## Node  (G, HA, DB)

| Field | Type | Rules |
|---|---|---|
| `device_id` | uint32 | First 4 bytes of SHA-256(Ed25519 public key); unique in network; collisions rejected at approval |
| `public_key` | 32 bytes | Ed25519; immutable for a physical device |
| `role` | enum `edge` \| `relay` \| `gateway` | Edge MUST NOT forward (FR-008) |
| `name` | string ≤ 32 | Operator-assigned; unique |
| `group_id` | ref Group, nullable | |
| `approval_state` | enum | see state machine |
| `fw_version` | `major.minor.patch` (3×uint8) | From every frame header |
| `config_version` | uint16 | Last config version the node acknowledged |
| `last_seen` | timestamp | Gateway receive time of last valid frame |
| `battery_mv` | uint16 | From last frame |
| `rssi_dbm`, `snr_db` | int8, int8 (×4 fixed-point) | From radio at last hop into Gateway |
| `hop_count` | uint8 | From MeshCore path length |
| `last_epoch`, `last_seq` | uint16, uint16 | Replay window (FR-037) |
| `replaced_by` | ref Node, nullable | Set on replacement (FR-042) |

**Approval state machine**

```text
 (unknown key heard) ──► PENDING ──approve──► APPROVED ──revoke──► REVOKED
                            │                    │
                            └──reject──► REJECTED└──replace──► RETIRED (identity moved to new node)
```

Only `APPROVED` nodes' frames are accepted/published; others increment `rx_rejected{unauthorized}`.

**Liveness state** (derived in HA): `online` → `offline` when `now − last_seen >
N_miss × checkin_period_s + grace_s` (defaults `N_miss = 3`, `grace_s = 60`;
`checkin_period_s` from the presence topic) (FR-031, SC-008; alert-policy.md).

## Sensor  (N, HA, DB)

| Field | Type | Rules |
|---|---|---|
| `node` | ref Node | |
| `sensor_id` | uint8 | Unique per node |
| `sensor_type` | uint8 enum | See [binary-protocol.md](contracts/binary-protocol.md#sensor-type-registry) |
| `unit` | derived from type | |
| `scale` | derived from type | Value = raw × 10^scale |
| `valid_min`, `valid_max` | number | Physical range; outside → fault flag (FR-002) |
| `alert_low`, `alert_high` | number, nullable | Configurable thresholds (FR-029) |

## Reading  (DB; latest value in HA)

| Field | Type | Rules |
|---|---|---|
| `device_id`, `sensor_id` | | |
| `value` | number | Normalized to SI/display units (FR-032) |
| `valid` | bool | false if fault flag set |
| `node_ts` | Unix seconds | Primary time axis |
| `gw_rx_ts` | Unix ms | Gateway receive time (FR-019) |
| `epoch`, `seq` | uint16, uint16 | Gap detection (FR-032) |
| `buffered` | bool | Delivered from gateway outage buffer |

## Message (wire)  (transient)

See [contracts/binary-protocol.md](contracts/binary-protocol.md). Key attributes: `proto_ver`,
`msg_type`, `flags` (ack_req, priority, auth), `msg_id`, `epoch/seq`, `timestamp`, `status`,
`battery_mv`, `fw_ver`, TLV body, optional `auth_tag`.

Priority classes (FR-012): `P0` ERROR/fault & threshold alerts, `P1` CONFIG/COMMAND/ACK,
`P2` SENSOR_DATA/BATTERY/DEVICE_STATUS, `P3` HEARTBEAT/NETWORK_STATUS.

## Node Configuration  (N, G, HA)

| Field | Type | Default | Validation |
|---|---|---|---|
| `config_version` | uint16 | 1 | Monotonic |
| `report_interval_s` | uint32 | 900 | 60 … 86,400 |
| `heartbeat_every_n` | uint8 | 4 | 1 … 96; heartbeat if no data sent for N intervals |
| `low_batt_mv` | uint16 | 3,400 | 2,800 … 4,200 |
| `low_batt_interval_mult` | uint8 | 4 | 1 … 16 (FR-004) |
| `rx_window_ms` | uint16 | 1,500 | 200 … 10,000 |
| `retry_limit` | uint8 | 3 | 0 … 8 |
| `ack_policy` | bitmask per msg type | alerts+config ACK'd | |
| `ttl_hops` | uint8 | 6 | 1 … 16 |
| `thresholds[]` | (sensor_id, low, high) | none | low < high, within valid range |

Invalid config → node replies `ERROR(E_CFG_INVALID)` and keeps previous config (edge case).

## Command  (G queue, HA)

| Field | Type | Rules |
|---|---|---|
| `cmd_id` | uint16 | Gateway-unique |
| `target` | device_id or group_id | Group expands to one queued cmd per node |
| `type` | enum `REPORT_NOW`, `REBOOT`, `SET_CONFIG`, `OTA_BEGIN`, `IDENTIFY`, `FACTORY_RESET` | |
| `params` | bytes | per type |
| `issued_at`, `expires_at` | timestamp | default TTL 24 h |
| `gw_seq` | uint32 | Gateway→node replay counter |
| `status` | enum | state machine below |

```text
QUEUED ──node wakes, sent in ACK──► DELIVERED ──node ACK ok──► APPLIED
   │                                  │
   ├──expires_at reached──► EXPIRED   └──node ERROR / no ACK after retries──► FAILED
   └──newer CONFIG_UPDATE for same node──► SUPERSEDED   (rev. 2, research R17)
```

`request_id` (UUID, chosen by HA) is stored with each command and echoed on every
`cmd_status` event. The Gateway ignores a repeated `request_id` (QoS 1 redelivery).

## Alert  (HA)

`type` ∈ {`low_battery`, `offline`, `out_of_bounds`, `hw_fault`, `gateway_offline`,
`buffer_drop`, `security_reject`, `cmd_failed`}; `alert_id`
(`solaris_<type>_<device_id>[_<sensor_id>]`, or `solaris_<type>_<gateway_id>` for Gateway
alerts), `gateway_id`, `device_id?`, `sensor_id?`, `value`, `bound?`, `raised_at`,
`resolved_at`, `state` ∈ {`active`, `resolved`}. Conditions, defaults and clear rules:
`project/docs/alert-policy.md` (research R22). Event-type alerts (`buffer_drop`,
`security_reject`, `cmd_failed`) are raised once and resolved by the Operator dismissing them.

## Group  (G, HA)

`group_id` (uint8), `name`, member nodes, shared config (applied as per-node SET_CONFIG).

## Gateway Buffer Entry  (G LittleFS)

`offset`, `priority_segment` (alert / routine), `gw_rx_ts`, raw decoded frame (JSON-ready),
`published` (bool). Eviction: oldest routine first; counter `buffer_dropped` (FR-022).

## Gateway Diagnostics  (G → HA)

`uptime_s`, `mesh_link_state`, `active_nodes`, `rx_ok`, `rx_rejected{malformed,
unauthorized, replay, auth_fail}`, `tx_ok`, `tx_fail`, `buffer_used_pct`, `buffer_dropped`,
`heap_free`, `psram_free`, `fw_version` (FR-024).

Published as the retained `solaris/<gw>/status` document together with `state`
(`online`/`offline`), `ts`, `fw`, `buffer_pending`, `cmd_queue_depth` (research R16).

## Audit Event  (HA event `solaris_audit` in Phase A; DB from Phase E)

| Field | Type | Rules |
|---|---|---|
| `schema` | const `solaris.audit/v1` | |
| `event_id` | UUID string | Unique; idempotency key for the ingest layer |
| `ts` | ISO-8601 UTC ms | When the event happened |
| `actor` | `{kind: operator\|gateway\|node\|system, id: string}` | `system` = HA automation |
| `category` | enum `alert`, `config`, `command`, `onboarding`, `replacement`, `security`, `ota` | |
| `action` | string | e.g. `raised`, `resolved`, `issued`, `queued`, `applied`, `failed`, `expired`, `approve`, `reject`, `revoke`, `replace` |
| `gateway_id` | 8 hex | |
| `device_id`, `sensor_id` | 8 hex / uint8, optional | |
| `ref` | string, optional | `alert_id` or command `request_id` |
| `details` | object | Free-form; MUST NOT contain keys or credentials (FR-038) |

Full definition and per-alert examples in `project/docs/alert-policy.md` (FR-032).

## MQTT Message Envelope  (G → HA; normative schema `project/contracts/mqtt-uplink.schema.json`)

Common to the 7 node-originated categories (research R14/R15):

| Field | Type | Source |
|---|---|---|
| `schema` | const `solaris.mqtt/v1` | Gateway |
| `msg_type` | enum of the 9 types | frame `msg_type` |
| `gateway_id`, `device_id` | 8 lowercase hex | Gateway / frame |
| `msg_id`, `epoch`, `seq` | uint16 | frame header |
| `node_ts` | ISO-8601 UTC ms or `null` | frame `timestamp` (0 → null) |
| `gw_rx_ts`, `pub_ts` | ISO-8601 UTC ms | Gateway |
| `buffered` | bool | true if delivered from the outage buffer |
| `priority` | 0–3 | `ver_flags` |
| `link` | `{hops, rssi_dbm, snr_db}` | Gateway radio, last hop |
| `battery_mv` | int or `null` | header (0 → null) |
| `fw` | `"M.m.p"` | header |
| `status` | object of 7 named booleans | header bitfield |
| `body` | per type (SENSOR_DATA → `readings[]` of `{sensor_id, type, type_code, value, unit, valid, alert_low, alert_high}` with scale applied, `value: null` on read failure) | frame body |

**Presence** (`…/presence`, Gateway-derived, retained): `gateway_id`, `device_id`, `name?`,
`role`, `last_seen` (= latest `gw_rx_ts`), `last_msg_type`, `link`, `battery_mv`,
`status`, `fw`, `config_version`, `report_interval_s`, `low_batt_mv`,
`checkin_period_s` = `report_interval_s × heartbeat_every_n × (low_battery ?
low_batt_interval_mult : 1)` (the longest silence a healthy node may show).

**Command request** (`…/cmd`, HA → Gateway): `schema`, `msg_type` ∈ {`COMMAND`,
`CONFIG_UPDATE`}, `request_id` (UUID), `issued_at`, `issuer`, `ttl_s` (60 … 604,800, default
86,400), then `command` + `params` (COMMAND) or `config` (partial Node Configuration with
named fields, `thresholds[]` with `sensor_id`, `low`, `high` in display units).
No auth material: the Gateway signs (FR-035, FR-038).

**Command status** (`…/cmd_status`): `kind: cmd_status`, `request_id`, `cmd_id`, `stage`
(see Command state machine), `reason?`, `ts`, `config_version?`.

## Relationships

```text
Group 1─* Node 1─* Sensor 1─* Reading
Node 1─1 NodeConfiguration
Node 1─* Command        Node 1─* Alert       Node 1─* AuditEvent
Node(old) ──replaced_by──► Node(new)
```
