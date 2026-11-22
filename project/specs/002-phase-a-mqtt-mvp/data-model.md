# Data Model: Phase A MVP (v0.1)

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

Locations: **W** = on the wire (MQTT), **HA** = Home Assistant (helpers/entities/attributes),
**F** = fixture files in `contracts/examples/v0.1/`.

## BaseMessage (W): fields shared by every v0.1 message

| Field | Type | Required | Rules |
|---|---|---|---|
| `device_id` | string | yes | `^[a-z0-9][a-z0-9_-]{0,31}$` (D2). MUST equal topic level 3 |
| `type` | string enum | yes | `battery` \| `heartbeat` \| `location`. MUST equal the last topic level |
| `timestamp` | string | yes | UTC ISO-8601, `^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$` (D2). Node time of measurement |
| `contract_version` | string | no | `^\d+\.\d+$`. Absent ⇒ `"0.1"` (D3) |
| `seq_num` | integer | no (reserved) | 0 … 4 294 967 295 (D3) |
| `rssi` | integer | no (reserved) | dBm, −200 … 0 |
| `snr` | number | no (reserved) | dB, −50 … 50 |
| `fw_ver` | string | no (reserved) | `^\d+\.\d+\.\d+$` |
| *(any other)* | any | no | Tolerated and ignored by consumers (FR-016). Flagged as a warning by `validate_examples.py --strict` |

**Topic**: `solaris/nodes/<device_id>/<type>`. Retain = true, QoS 1 (D5).

## BatteryMessage (W) = BaseMessage + `type: "battery"`

| Field | Type | Required | Rules |
|---|---|---|---|
| `voltage` | number | yes | Volts, 0 … 10 (upper bound catches mV-instead-of-V mistakes) |
| `percentage` | number | yes | 0 … 100 inclusive |

## HeartbeatMessage (W) = BaseMessage + `type: "heartbeat"`

| Field | Type | Required | Rules |
|---|---|---|---|
| `uptime_sec` | integer | no | ≥ 0. Seconds since last boot |

## LocationMessage (W) = BaseMessage + `type: "location"`

| Field | Type | Required | Rules |
|---|---|---|---|
| `lat` | number | yes | −90 … 90, decimal degrees WGS-84 |
| `lon` | number | yes | −180 … 180, decimal degrees WGS-84 |

## Reserved topics (W): MUST NOT be published in v0.1 (FR-018)

| Topic | Purpose (v0.2+) | Enforcement |
|---|---|---|
| `solaris/nodes/<device_id>/cmd` | downlink commands | ACL: `publisher` cannot write |
| `solaris/gateway/<gateway_id>/status` | gateway status | ACL |
| `solaris/v<N>/#` | future major versions (D3) | ACL |

## HA-owned topic (W)

| Topic | Payload | Retain | Writer |
|---|---|---|---|
| `solaris/ha/nodes/<device_id>/online` | `online` \| `offline` | yes | HA only (ACL) |

## NodeRecord (HA): one entry in `sensor.solaris_node_registry` attribute `nodes` (D6)

| Field | Type | Rules |
|---|---|---|
| `device_id` | string | Map key. Same format as `BaseMessage.device_id` |
| `first_seen` | ISO-8601 | HA receive time of the first accepted message. Set once |
| `last_rx` | ISO-8601 | HA receive time of the latest accepted message (any type). Reset to "now" on HA start (D6) |
| `battery_severity` | enum | `none` \| `warning` \| `critical`. Default `none` |
| `offline` | bool | Default `false` |

**Writes** (single writer, the registry template sensor):
- `solaris_node_seen {device_id, rx, battery_severity?}`: create or update the record, and set
  `offline=false`.
- `solaris_alert_state {device_ids}`: set `offline=true`.
- `solaris_node_removed {device_id}`: delete the record.
- HA start: reset `last_rx`.

**Lifecycle**: created by the first accepted message (this also triggers discovery, D4).
Updated on every accepted message and alert transition. Deleted by
`script.solaris_remove_node`.

**Offline state machine** (D8):

```text
online ──(now − last_rx > missed_reports × report_interval_min × 60 s, checked every 60 s)──► offline
offline ──(any accepted message)──► online
```

**Battery severity state machine** (D7):

```text
none ──warn──► warning ──crit──► critical
warning/critical ──(pct ≥ warn_pct + recovery_pct AND v ≥ warn_v + recovery_v)──► none
critical ──(not crit, still below recovery)──► warning
```

## Alert (HA persistent notification + audit event)

| Field | Type | Rules |
|---|---|---|
| `alert_id` | string | `solaris_low_battery_<device_id>` or `solaris_offline_<device_id>`. One active per id (FR-024) |
| `type` | enum | `low_battery` \| `offline` |
| `severity` | enum | `warning` \| `critical` for `low_battery`. Always `warning` for `offline` |
| `device_id` | string | |
| `value` | string | Battery: `"<percentage> % / <voltage> V"`. Offline: last-seen time |
| `raised_at` | ISO-8601 | HA time when raised or escalated |
| `cleared_at` | ISO-8601, nullable | HA time when cleared |
| `state` | enum | `active` \| `cleared` |

Each raise, escalation and clear also fires the HA event `solaris_alert` with these fields, so
the logbook gives a history (audit; a full audit schema comes in v0.2).

## AlertSettings (HA input_number helpers, D9)

| Field | Entity | Default | Min … Max | Step | Unit |
|---|---|---|---|---|---|
| `warn_pct` | `input_number.solaris_battery_warn_pct` | 20 | 1 … 99 | 1 | % |
| `crit_pct` | `input_number.solaris_battery_crit_pct` | 10 | 0 … 98 | 1 | % |
| `warn_v` | `input_number.solaris_battery_warn_v` | 3.40 | 2.50 … 4.50 | 0.01 | V |
| `crit_v` | `input_number.solaris_battery_crit_v` | 3.20 | 2.50 … 4.50 | 0.01 | V |
| `recovery_pct` | `input_number.solaris_battery_recovery_pct` | 2 | 0 … 20 | 1 | pp |
| `recovery_v` | `input_number.solaris_battery_recovery_v` | 0.05 | 0 … 0.50 | 0.01 | V |
| `missed_reports` | `input_number.solaris_offline_missed_reports` | 3 | 1 … 20 | 1 | – |
| `report_interval_min` | `input_number.solaris_report_interval_min` | 15 | 1 … 1440 | 1 | min |

Validation: if `crit_pct ≥ warn_pct` or `crit_v ≥ warn_v`, the evaluation treats it as a
misconfiguration and raises a single persistent notification `solaris_settings_invalid`. It
then uses the **defaults** until the settings are fixed. (Implementation change: the design
said "the last valid pair", which needs extra storage; the defaults are deterministic.) Seeding guard: `input_boolean.solaris_defaults_seeded`.

## Discovery Entity (W → HA), 5 per node (FR-012, D4)

Config topic `homeassistant/<component>/<device_id>/<object>/config`, retained. Every config
has:
- a device block: `identifiers: ["solaris_<device_id>"]`, `name: "Solaris <device_id>"`,
  `manufacturer: "Solaris Net"`, `model: "node (contract v0.1)"`;
- `unique_id: "solaris_<device_id>_<object>"`;
- `availability` not set, so values stay visible while the node is offline.

| `<object>` | Component | State source | Key options |
|---|---|---|---|
| `battery_voltage` | `sensor` | `solaris/nodes/<id>/battery`, `{{ value_json.voltage }}` | `device_class: voltage`, `unit_of_measurement: V`, `state_class: measurement` |
| `battery_percentage` | `sensor` | `…/battery`, `{{ value_json.percentage }}` | `device_class: battery`, `unit_of_measurement: %`, `state_class: measurement` |
| `last_seen` | `sensor` | `…/heartbeat`, `{{ value_json.timestamp }}` | `device_class: timestamp` (spec US3-AS2: heartbeat timestamp) |
| `location` | `device_tracker` | `json_attributes_topic: …/location`, template maps `lat→latitude`, `lon→longitude` | `source_type: gps` |
| `online` | `binary_sensor` | `solaris/ha/nodes/<id>/online` | `device_class: connectivity`, `payload_on: online`, `payload_off: offline` |

Value templates MUST tolerate unknown fields (FR-016). They read only the named keys.

## Fixture (F)

| Field | Type | Rules |
|---|---|---|
| `topic` | string | Required |
| `retain` | bool | Required. MUST be `true` for valid v0.1 fixtures |
| `payload` | object | Required. The exact message JSON |
| `expect_error` | string | Required in `invalid/` only: the JSON path of the field that MUST be named in the error (e.g. `percentage`, `topic`) |
| `description` | string | Optional. One line |

Filename: `<type>__<case>.json`. Minimum set:
- **valid**: `battery__nominal`, `battery__warning`, `battery__critical`,
  `battery__recovered`, `battery__extra_fields` (has `rssi`, `seq_num`, `x_future`),
  `heartbeat__with_uptime`, `heartbeat__minimal`, `location__nominal`.
- **invalid**: `battery__missing_percentage`, `battery__voltage_as_string`,
  `battery__percentage_over_100`, `heartbeat__epoch_timestamp`,
  `location__lat_out_of_range`, `location__device_id_mismatch` (topic ≠ payload),
  `battery__type_mismatch` (topic `heartbeat`, payload `battery`), `reserved__cmd_topic`.

## Relationships

```text
NodeRecord 1─1 Device (HA) 1─5 Discovery Entity
NodeRecord 1─0..1 active Alert(low_battery)   NodeRecord 1─0..1 active Alert(offline)
AlertSettings 1─* evaluations (global, no per-node override in v0.1)
BaseMessage ─(type)→ Battery | Heartbeat | Location
```
