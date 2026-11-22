# Contract: Home Assistant UI, Alerts and Controls

Delivered as HA packages in `ha/packages/` (Phase A: `solaris_alerts.yaml`; later
`solaris_controls.yaml` for scripts/helpers) and `ha/dashboards/solaris.yaml` (Lovelace),
mounted into the HA container (research R19, R21). Entities come from MQTT Discovery
([mqtt-topics.md](mqtt-topics.md)).

## Dashboard views

| View | Content | Requirement |
|---|---|---|
| Overview | Map/grid of nodes: name, primary value, battery, last seen, online/offline, active alerts | FR-026, US1 |
| Node detail | All sensors, battery, RSSI/SNR/hops, firmware, config version, history graphs, buttons (report now, reboot, identify), interval editor | FR-026/027/029/030 |
| History | Grafana panels from InfluxDB (original timestamps incl. backfill) | FR-027, SC-007 |
| Network | Gateway diagnostics, active node count, rx/fail counters, buffer %, per-node link quality table | FR-024, US7 |
| Fleet | Firmware versions (outdated highlighted), groups, pending nodes with approve/reject, replace wizard, backup/restore | FR-028/040/041/042 |
| Alerts | Active and recent alerts with resolve history | FR-031 |

## Alerts (automations)

Normative policy: `project/docs/alert-policy.md` (types, default thresholds, offline formula,
clear rules, audit events). Implemented generically in `ha/packages/solaris_alerts.yaml`
(research R22).

| Alert | Source topic | Raise | Clear |
|---|---|---|---|
| `low_battery` | `nodes/+/presence` | `battery_mv < low_batt_mv` or `status.low_battery` | `battery_mv ≥ low_batt_mv + 100` and bit clear |
| `offline` | `nodes/+/presence` (1-min sweep) | `now − last_seen > 3 × checkin_period_s + 60 s` | next live presence |
| `out_of_bounds` | `nodes/+/sensor` | valid reading `< alert_low` or `> alert_high` | reading back in bounds |
| `hw_fault` | `nodes/+/sensor`, `nodes/+/error` | `status.sensor_fault`, invalid reading, or ERROR `E_SENSOR_FAULT`/`E_HW_FAULT` | next report with no fault |
| `gateway_offline` | `status` | `state = offline` for > 120 s, or `ts` older than 180 s | `state = online` |
| `buffer_drop` | `status` | `buffer_dropped` increased | operator dismisses |
| `security_reject` | `status` | any `rx_rejected.*` counter increased (≤ 1 per 10 min) | operator dismisses |
| `cmd_failed` | `nodes/+/cmd_status` | stage `failed` or `expired` | operator dismisses |

Live messages only (`buffered: false`). Notifications: persistent notification with id
`alert_id`, plus optional `notify` service set in a helper.

## Controls

- Approve/reject pending: script `solaris_approve(node, name, group)` → `admin/approve`.
- Interval/thresholds: `number`/`input_number` helpers → `nodes/<node>/cmd` (CONFIG_UPDATE); status shown from
  `nodes/<node>/cmd_status` (pending / applied / failed).
- Group change: script targeting `group/<group>/config/set`.
- Backup/restore: scripts calling `admin/backup` / `admin/restore`; backup stored in
  `/config/solaris/backups/`.
