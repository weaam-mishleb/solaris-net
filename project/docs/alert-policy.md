# Solaris Net Alert Policy (v0.1)

**Applies to**: MQTT contract v0.1 (`../contracts/mqtt-v0.1.md`) · **Implemented in**:
`../ha/packages/solaris.yaml` · **Owner**: Ron Perelman (Data & HA) · **Date**: 2026-11-21

v0.1 has two alert types, **low battery** and **node offline**. Both work the same way for
every node, and no per-node configuration is needed. Thresholds are global and can be changed
by the Operator in Home Assistant.

## 1. Settings and defaults

Change them in HA under *Settings → Devices & services → Helpers*. Changes apply to all
nodes at their next evaluation and survive restarts.

| Setting | Helper | Default | Range |
|---|---|---|---|
| Battery warning below | `input_number.solaris_battery_warn_pct` / `…_warn_v` | **20 %** / **3.40 V** | 1–99 % / 2.50–4.50 V |
| Battery critical below | `input_number.solaris_battery_crit_pct` / `…_crit_v` | **10 %** / **3.20 V** | 0–98 % / 2.50–4.50 V |
| Recovery margin | `input_number.solaris_battery_recovery_pct` / `…_recovery_v` | **2 pp** / **0.05 V** | 0–20 pp / 0–0.50 V |
| Missed reports before offline | `input_number.solaris_offline_missed_reports` | **3** | 1–20 |
| Expected reporting interval | `input_number.solaris_report_interval_min` | **15 min** | 1–1440 min |

The defaults are seeded once on first start. They are defined in one place, the
`solaris_seed_defaults` automation.

**Invalid settings**: if a critical threshold is not below its warning threshold (for example
critical 25 % and warning 20 %), HA shows the notification `solaris_settings_invalid` and uses
the defaults above until the settings are fixed.

## 2. Low battery

Evaluated on every valid `battery` message, using `percentage` and `voltage`.

| Severity | Raised when | |
|---|---|---|
| **critical** | `percentage < 10` **or** `voltage < 3.20 V` | the more severe condition wins |
| **warning** | `percentage < 20` **or** `voltage < 3.40 V` | |
| *(cleared)* | `percentage ≥ 20 + 2` **and** `voltage ≥ 3.40 + 0.05 V` | both must recover |

- **One alert per node.** Notification id `solaris_low_battery_<device_id>`. Escalating from
  warning to critical **replaces** that notification instead of adding a second one.
- **Latest reading.** While the alert is active, each battery message refreshes the
  notification with the newest reading. After an HA restart, the notification returns with the
  node's retained battery message. `solaris_alert` events fire only when the severity changes.
- **Step-down**: when a critical node rises above the critical threshold but is still below
  the recovery level, the alert becomes a warning.
- **Hysteresis**: between the warning threshold and the recovery level, an active alert stays
  active. That stops the alert flapping when a value hovers around 20 % or 3.40 V.
- Percentage and voltage can disagree. For example, 50 % at 3.25 V gives a **warning**,
  because of the voltage.

### Worked example (defaults)

| Message | Result |
|---|---|
| 64 % / 3.71 V | no alert |
| 15 % / 3.60 V | **warning** raised: "node-01 reports 15.0 % / 3.60 V" |
| 8 % / 3.60 V | same notification becomes **critical** |
| 12 % / 3.60 V | steps down to **warning** (above 10 %, still below 22 %) |
| 21 % / 3.80 V | stays **warning** (21 % < 22 % recovery level) |
| 23 % / 3.80 V | **cleared** |

## 3. Node offline

A node is **offline** when HA has received no valid message of any type from it for longer
than:

```text
offline timeout = missed_reports × expected_reporting_interval     (default 3 × 15 min = 45 min)
```

- **Receive time, not node time.** The timer uses the time HA *received* the last message, not
  the message's `timestamp`. A node with a wrong clock can't hide, or fake, an offline state.
- **Checked every minute.** The alert appears between the timeout and timeout + 1 min. The
  spec target is ≤ timeout + 2 min.
- **On raise**: notification `solaris_offline_<device_id>` ("No message from node-01 since
  …"). The node's **Online** entity turns off. HA publishes `offline` to
  `solaris/ha/nodes/<device_id>/online`.
- **On clear**: the next valid message from the node immediately dismisses the alert and turns
  **Online** back on.
- **After an HA or broker restart**, every node's timer starts again from the restart time.
  You get no burst of false alerts after a long restart, and a node that is really dead
  still alerts one full timeout later.
- `last_seen` on the device page shows the latest **heartbeat** `timestamp` (contract §4). The
  offline rule counts *any* message type.

### Worked example

With interval 15 min and 3 missed reports, node-01's last message arrives at 10:00:00. If
nothing more arrives, the alert is raised by the sweep between 10:45 and 10:46. A heartbeat at
10:52 clears it at once.

## 4. Notifications

v0.1 uses HA persistent notifications only: the bell icon in the sidebar. Mobile and email
are out of scope.

| Alert | Notification id |
|---|---|
| Low battery | `solaris_low_battery_<device_id>` |
| Offline | `solaris_offline_<device_id>` |
| Invalid settings | `solaris_settings_invalid` |

## 5. Alert events (audit trail)

Every raise, escalation, step-down and clear fires the HA event **`solaris_alert`**. It
appears in the logbook, and the v0.2 ingest layer can store it.

| Field | Example | Meaning |
|---|---|---|
| `alert_id` | `solaris_low_battery_node-01` | The notification id |
| `type` | `low_battery` \| `offline` | |
| `severity` | `warning` \| `critical` | Offline is always `warning` |
| `device_id` | `node-01` | |
| `value` | `15.0 % / 3.60 V` or the last receive time (ISO-8601) | What triggered it |
| `raised_at` | `2026-11-21T15:20:00.123+00:00` or `null` | Set on raise and escalation |
| `cleared_at` | ISO-8601 or `null` | Set on clear |
| `state` | `active` \| `cleared` | |

Example:

```json
{"alert_id": "solaris_offline_node-01", "type": "offline", "severity": "warning",
 "device_id": "node-01", "value": "2026-11-21T10:00:00.000+00:00",
 "raised_at": "2026-11-21T10:45:00.412+00:00", "cleared_at": null, "state": "active"}
```

## 6. Not in v0.1

These are out of scope for v0.1:

- per-node thresholds or intervals;
- alerts for out-of-bounds sensor values or hardware faults (they need `sensor_data` and
  `error` messages, v0.2+);
- delivery-ratio alerts (they need `seq_num`, v0.2);
- mobile and email notifications.
