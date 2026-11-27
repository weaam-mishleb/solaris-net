# HA package interface (internal to Data & HA, approval: Ron)

What `ha/packages/solaris.yaml` (and the generated `solaris_notify.yaml`) expose to the dashboards,
operators and tests. Field-level detail: [data-model.md](../data-model.md).

## Entities

| Entity id pattern | Kind | Source |
|---|---|---|
| `sensor.solaris_<id>_battery_voltage`, `…_battery_percentage`, `…_last_seen` | per device | discovery (feature 002), plus `expire_after`, diagnostic |
| `device_tracker.solaris_<id>_location`, `binary_sensor.solaris_<id>_online` | per device | discovery (feature 002) |
| `sensor.solaris_<id>_rssi`, `…_snr`, `…_fw_ver` | per device, when present | discovery, diagnostic (FR-023) |
| `sensor.solaris_<id>_<reading_key>` | per device and reading | discovery after FR-030 |
| `sensor.solaris_<id>_state`, `…_queue_len`, `…_duty_915`, `…_duty_433`, `binary_sensor.solaris_<id>_lte` | AN / relay | discovery after FR-032 |
| `event.solaris_<id>_node_alert` | per device | discovery after FR-031 |
| `sensor.solaris_kpi_<field>` for each numeric field of data-model §6 (`…_reporting_rate_pct`, `…_cycles_received`, `…_cycles_expected`, `…_seq_gap_skipped`, `…_latency_p50_s`, `…_latency_p95_s`, `…_latency_samples`, `…_store_forward_count`), `sensor.solaris_kpi_updated` | global | MQTT sensors on the KPI topic, `expire_after` 120 s; the reporting rate at HQ, not a PDR from seq gaps (contract #29) |
| `sensor.solaris_nodes_reporting` (attr `known`) | global | template (FR-008) |
| `binary_sensor.solaris_network_problem` | global | template (FR-010) |

Entity ids follow HA's defaults from the discovery `object_id`; tests look entities up by
`unique_id` (`solaris_<id>_<object>`), not by entity id.

## Tags (User Story 0)

| Entity | Source |
|---|---|
| `device_tracker.tag_<tag_id>` (unique id `solaris_tag_<tag_id>`, icon `mdi:tag`) | discovery by `solaris_tag_ingest` on the first valid message; attributes from `solaris/tags/<tag_id>/location` |
| `sensor.solaris_tag_registry` (attribute `tags`) | template, events `solaris_tag_seen` / `solaris_tag_removed` |

Script `script.solaris_remove_tag(tag_id)` (admin) clears the tag's discovery config and registry
entry; the next message registers it again.

## Scripts

| Script | Fields | Who |
|---|---|---|
| `script.solaris_publish_discovery` | `device_id` | package only |
| `script.solaris_notify` | `alert_id`, `type`, `severity`, `device_id`, `key`, `values`, `state` (`active`/`cleared`) | package only (generated file) |
| `script.solaris_remove_node` | `device_id` | admin (Settings → Scripts), unchanged interface |

## Events

`solaris_alert` (shape unchanged, feature 002), new `type` values: `irrigation`, `fever`,
`an_link_down`, `node_alert`.

## Notify group

`notify.solaris_operators` (legacy group platform in the package). Members are a deployment
setting: one git-ignored file per phone in `docker/homeassistant/config/notify_members/`
(`action: mobile_app_<phone>`, copied from `phone.yaml.example`, quickstart Q9), loaded with
`!include_dir_list`. The folder is committed with `00-noop.yaml` (member `notify.solaris_noop`, a
`command_line` notify that discards the message), so the group exists on a fresh clone with no
phones (an empty group is not created by HA, research R9).

## Dashboards

`solaris-he` (Hebrew) and `solaris-en` (English), YAML mode, `require_admin: false`, shown in the
sidebar. No card exposes a setting or `solaris_remove_node` (FR-025).
