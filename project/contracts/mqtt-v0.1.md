# Solaris Net MQTT Contract v0.1

**Status**: DRAFT for sign-off (see §8). This file is the normative MQTT contract; it supersedes
`specs/001-sensor-mesh-network/contracts/mqtt-topics.md`.
**Amended 2026-11-22**: reserved fields `gw_received_at` and `timestamp_source` (§5.5), from
the Gateway review (Yair), agreed with Ron.
**Amended 2026-11-23** (pending this change's review): §5.5 meaning of `seq_num` (boot counter ×
65 536 + per-boot counter) and of `gw_received_at` (first device off the mesh), and the Advanced
Node clock rule; answered questions Q2–Q5 in §7. From Yair's review of Phase B. Revised
2026-11-24 after Yair's PR review: "cold boot" wording, and the clock rule for frames received
before the receiving device is synced.
**Amended 2026-11-25** (pending this change's review): §5.5 and Q2, a `seq_num` gap is not a lost
message, and where delivery is measured instead. From the Mesh layer (Weaam).
**Author**: Ron Perelman (Data & HA) · **Reviewers**: Yair Cohen (Gateway & Security), Oshri
Zalman (Edge Node), Weaam Mishleb (Mesh)
**Machine-checkable form**: `contracts/schemas/mqtt-v0.1.schema.json` · examples
`contracts/examples/v0.1/` · check `python contracts/validate_examples.py`
**Amended 2026-11-24** (pending this change's review): tag locations, a second topic family
`solaris/tags/<tag_id>/location` (§1, §3.5, §6, Q6), for the field test (spec 004 FR-008).
**Amended 2026-11-26** (pending this change's review): node sensor readings
`solaris/nodes/<device_id>/sensors` (§1, §2, §3.6, §4, §5.5, §6, Q7), one message per SENSOR_DATA
frame, names and units from the binary sensor registry. Additive. Needed for Sunday's demo
(2026-11-29, Edge `edge_demo` build).

## 1. What v0.1 covers

v0.1 has 4 message types that any publisher (the Gateway, a simulator, or a developer) sends
upward to the platform:

| Type | Topic | Purpose |
|---|---|---|
| `battery` | `solaris/nodes/<device_id>/battery` | Battery voltage and charge |
| `heartbeat` | `solaris/nodes/<device_id>/heartbeat` | "I'm alive", optional uptime |
| `location` | `solaris/nodes/<device_id>/location` | Node position for the map |
| `sensors` | `solaris/nodes/<device_id>/sensors` | The node's sensor readings, one message per SENSOR_DATA frame (§3.6) |

Every message: **JSON object, UTF-8, QoS 1, retain = true.** The broker requires a username
and password, so there is no anonymous access.

A second topic family carries what nodes **observe** rather than what they are:

| Type | Topic | Purpose |
|---|---|---|
| `location` | `solaris/tags/<tag_id>/location` | Where a BLE tag was heard, and by which node (§3.5) |

Sections 2 to 3.4 and 3.6 describe `solaris/nodes/…` messages; §3.5 describes tag messages.

## 2. Common fields (all types)

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | 1–32 chars, lowercase `a-z 0-9 _ -`, must start with a letter or digit. **Must equal the `<device_id>` in the topic.** |
| `type` | string | ✔ | `battery`, `heartbeat`, `location` or `sensors`. **Must equal the last topic level.** |
| `timestamp` | string | ✔ | Time of measurement, UTC ISO-8601 with `Z`: `2026-11-21T15:04:05Z` or `2026-11-21T15:04:05.123Z` |

## 3. Message payloads

### 3.1 `battery`

| Field | Type | Required | Unit / range |
|---|---|---|---|
| `voltage` | number | ✔ | volts, 0 – 10 (send **V**, not mV) |
| `percentage` | number | ✔ | %, 0 – 100 |

```json
{"device_id": "node-01", "type": "battery", "timestamp": "2026-11-21T15:04:05Z",
 "voltage": 3.71, "percentage": 64}
```

### 3.2 `heartbeat`

| Field | Type | Required | Unit / range |
|---|---|---|---|
| `uptime_sec` | integer | – | seconds since last boot, ≥ 0 |

```json
{"device_id": "node-01", "type": "heartbeat", "timestamp": "2026-11-21T15:04:05Z",
 "uptime_sec": 86400}
```

### 3.3 `location`

| Field | Type | Required | Unit / range |
|---|---|---|---|
| `lat` | number | ✔ | decimal degrees WGS-84, −90 – 90 |
| `lon` | number | ✔ | decimal degrees WGS-84, −180 – 180 |

```json
{"device_id": "node-01", "type": "location", "timestamp": "2026-11-21T15:04:05Z",
 "lat": 32.7767, "lon": 35.0231}
```

`location` is a v0.1 addition and is not an SRS message type. It may later move into
`device_status`, following the rules in §5.

### 3.4 Invalid messages

Consumers ignore a message that breaks any rule above: a missing required field, a wrong type,
an out-of-range value, or a `device_id`/`type` that does not match the topic. Previous values
stay displayed and no alert is raised from it.

### 3.5 Tag location: `solaris/tags/<tag_id>/location`

One message per tag that a node heard over BLE. The Gateway publishes one per tag record of a
TAG_REPORT frame (binary type `0x0B`), with the position of the node that heard it, so a tag is
placed "near the node that heard it". Same transport rules as §1: JSON object, UTF-8, QoS 1,
retain = true. §3.4 applies: a message that breaks a rule below is ignored.

| Field | Type | Required | Rule |
|---|---|---|---|
| `tag_id` | string | ✔ | exactly 8 lowercase hex digits (`0000a1b2`), the beacon's fixed 32-bit id. **Must equal the `<tag_id>` in the topic** |
| `type` | string | ✔ | `location`. **Must equal the last topic level** |
| `timestamp` | string | ✔ | when the node **heard** the tag: the node's time minus the record's `age_s` (or the Gateway's receive time minus `age_s`, see `timestamp_source`). Format as §2 |
| `lat`, `lon` | number | ✔ | the hearing node's position, WGS-84, −90 – 90 / −180 – 180 |
| `accuracy_m` | number | ✔ | metres, ≥ 0: how far the tag may be from `lat`/`lon` (BLE range estimate from `rssi`) |
| `heard_by` | string | ✔ | `device_id` of the node that heard the tag (§2 pattern) |
| `rssi` | integer | ✔ | dBm, −127 – 0: the **tag's BLE signal at `heard_by`**, strongest in that scan. Not the LoRa last-hop `rssi` of §5.5 |
| `via` | array of string | ✔ | the path, from the tag, 1–8 entries of 1–40 chars, e.g. `["tag:0000a1b2", "sm-1", "gateway"]` |
| `seq_num` | integer | ✔ | 0 – 2³²−1: the `seq_num` (§5.5) of the TAG_REPORT frame. Every tag of one frame has the same value; consumers count the frame once for `heard_by` |
| `hops` | integer | – | ≥ 0, mesh hops the frame took |
| `gw_received_at` | string | – | as §5.5, including its clock rule: only when the receiving device's clock is synced |
| `timestamp_source` | string | – | `"node"` or `"gateway"`: which clock set `timestamp`, as §5.5. `"node"` = the node's time − `age_s`; `"gateway"` = the Gateway's receive time − `age_s`, sent when the node's time is unknown (0) or its `clock_unsynced` status bit is set. Absent means `"node"` |

```json
{"tag_id": "0000a1b2", "type": "location", "timestamp": "2026-11-27T10:15:03Z",
 "lat": 32.1054, "lon": 35.1742, "accuracy_m": 15, "heard_by": "sm-1", "rssi": -71,
 "via": ["tag:0000a1b2", "sm-1", "gateway"], "hops": 1, "seq_num": 65610,
 "gw_received_at": "2026-11-27T10:15:09.200Z"}
```

**Publisher rule**: publish a tag only if its `timestamp` is **newer** than the last one published
for that tag, so the retained message is always the newest sighting. When two nodes hear the same
tag, each sighting is published in time order.

Tags are not nodes: they get no `solaris/nodes/<id>/…` topics, no Home Assistant node discovery
(§4) and no battery or offline alerts. A `tag_id` may look like a `device_id`; the topic family
keeps them apart.

### 3.6 `sensors`: node sensor readings

One message per SENSOR_DATA frame (binary type `0x01`): every `SensorRecord` of the frame becomes
one entry of `readings`. Same transport rules as §1: JSON object, UTF-8, QoS 1, retain = true (the
retained message is the node's newest set of readings). §3.4 applies.

| Field | Type | Required | Rule |
|---|---|---|---|
| `readings` | array | ✔ | 1 – 64 entries, one per sensor record of the frame. `sensor_id` is unique within a message |
| `readings[].sensor_id` | integer | ✔ | 0 – 255: the record's `sensor_id`, which identifies the sensor (and the axis) **on that node**; the Edge build lists its ids (`edge/docs/field-demo.md`). With `name` it identifies one measurement of the node over time |
| `readings[].name` | string | ✔ | the record's `sensor_type` as its registry name (table below; binary-protocol.md, sensor type registry), lowercase `a-z 0-9 _`, 1–32 chars, starting with a letter. A type the Gateway does not know is sent as `type_<hex code>` (e.g. `type_86`) |
| `readings[].unit` | string | ✔ | the registry unit of `name` (table below), 0–16 chars; empty for a `type_<hex>` name |
| `readings[].value` | number or `null` | ✔ | the value **scaled** by the type's scale (°C, not centi-°C). **`null` = failed reading** (the record's value was `INT32_MIN`); never a number in its place |
| `seq_num` | integer | – | as §5.5: the `seq_num` of the SENSOR_DATA frame |

The other common and reserved fields (§2, §5.5) apply unchanged (`gw_received_at`,
`timestamp_source`, `rssi`, `snr`, `fw_ver`).

Names and units (the binary sensor type registry; new types are added there first, additively):

| `name` | `unit` | Code | `name` | `unit` | Code |
|---|---|---|---|---|---|
| `temperature` | `°C` | 0x01 | `altitude` | `m` | 0x80 |
| `humidity` | `%RH` | 0x02 | `acceleration` | `g` | 0x81 |
| `pressure` | `hPa` | 0x03 | `angular_rate` | `deg/s` | 0x82 |
| `illuminance` | `lx` | 0x04 | `magnetic_field` | `µT` | 0x83 |
| `soil_moisture` | `%` | 0x05 | `heading` | `deg` | 0x84 |
| `voltage` | `V` | 0x06 | `tilt` | `deg` | 0x85 |

```json
{"device_id": "sm-1", "type": "sensors", "timestamp": "2026-11-29T09:30:00Z", "seq_num": 65700,
 "readings": [
   {"sensor_id": 1, "name": "temperature", "unit": "°C", "value": 23.41},
   {"sensor_id": 2, "name": "humidity", "unit": "%RH", "value": 48.2},
   {"sensor_id": 3, "name": "pressure", "unit": "hPa", "value": 1009.87},
   {"sensor_id": 10, "name": "voltage", "unit": "V", "value": 3.912},
   {"sensor_id": 26, "name": "tilt", "unit": "deg", "value": null}]}
```

**Publisher rule**: publish the readings of each SENSOR_DATA frame as received; a node's battery
and location keep their own topics (§3.1, §3.3). Consumers MUST NOT treat a missing `sensor_id` in a
later message as a removed sensor (a frame may carry a subset), and MUST treat `value: null` as
"no reading", not as zero.

## 4. Home Assistant registration (MQTT Discovery)

**Who publishes**: Home Assistant itself. The first time it sees a message from a new
`device_id`, it publishes 5 retained configs. Publishers do **not** need to send discovery. A
Gateway MAY send identical configs, and HA de-duplicates them by `unique_id`.

**Removal**: the HA script `solaris_remove_node` clears the configs (empty retained payloads).
The next message from that `device_id` registers it again.

Config topic: `homeassistant/<component>/<device_id>/<object>/config`. For `sensors` (§3.6) HA adds
one sensor per (`name`, `sensor_id`) with `unique_id` `solaris_<device_id>_<name>_<sensor_id>`.

| Object | Component | Reads from | Shows |
|---|---|---|---|
| `battery_voltage` | sensor | `…/battery` → `voltage` | V |
| `battery_percentage` | sensor | `…/battery` → `percentage` | % |
| `last_seen` | sensor (timestamp) | `…/heartbeat` → `timestamp` | last heartbeat time |
| `location` | device_tracker (gps) | `…/location` → `lat`, `lon` | map pin |
| `online` | binary_sensor (connectivity) | `solaris/ha/nodes/<device_id>/online` | online/offline (set by HA alerts) |
| `<name>_<sensor_id>` | sensor | `…/sensors` → the reading with that `sensor_id` and `name` | its `value` in `unit`; registered the first time HA sees that pair; `null` → unknown |

Example config (`battery_voltage` for `node-01`):

```json
{
  "name": "Battery voltage",
  "unique_id": "solaris_node-01_battery_voltage",
  "state_topic": "solaris/nodes/node-01/battery",
  "value_template": "{{ value_json.voltage }}",
  "device_class": "voltage",
  "unit_of_measurement": "V",
  "state_class": "measurement",
  "device": {"identifiers": ["solaris_node-01"], "name": "Solaris node-01",
             "manufacturer": "Solaris Net", "model": "node (contract v0.1)"}
}
```

`solaris/ha/#` is written by Home Assistant only.

## 5. Extending the contract (v0.2+)

1. **New message types become new sub-topics**: `solaris/nodes/<device_id>/<new_type>`.
   Planned types from the SRS are `sensor_data`, `device_status`, `error`, `network_status`
   and `ack`. Each one keeps the 3 common fields. `sensors` (§3.6) is the v0.1 form of
   `sensor_data`.
2. **Tolerant reader**: consumers MUST ignore fields and sub-topics they don't know. Producers
   MAY add optional fields at any minor version.
3. **Minor version (0.1 → 0.2)**: additive changes only. These are new optional fields, new
   sub-topics, and new optional enum values. The topic root stays the same. A message MAY
   state `"contract_version": "0.2"`, and when the field is absent the message is 0.1.
4. **Major version (breaking)**: removing or renaming a field, changing a type or unit, or
   making an optional field required. A major version moves to `solaris/v<MAJOR>/nodes/…`.
   Publishers send both versions during the migration.
5. **Reserved optional fields.** Their meaning is fixed now, but no consumer depends on them
   in v0.1:

   | Field | Type | Meaning |
   |---|---|---|
   | `seq_num` | integer 0 – 2³²−1 | per-node message number = **epoch × 65 536 + seq**, where epoch is the node's **cold-boot** counter (power-on or reset, **not** a deep-sleep wake-up: after a wake-up epoch and seq continue from RTC memory) and seq its per-boot counter from the binary frame. seq starts at 0 at every cold boot; when it passes 65 535, epoch goes up by 1 and seq restarts at 0, so the value continues across that wrap (5:65 535 → 6:0) and only a cold boot makes it drop or jump. It is the seq of the **radio transmission** the message came from, and a node's seq advances on **every** transmission: frame types that have no MQTT topic (DEVICE_STATUS, NETWORK_STATUS, ERROR in v0.1; SENSOR_DATA before §3.6), each retry of a message (a retry takes a new seq, binary-protocol.md OQ-7) and the ACKs a node sends. One TAG_REPORT frame gives several tag messages with the same `seq_num` (§3.5). Consumers use `seq_num` for order and to spot a cold boot, and **MUST NOT count a gap as a lost message**. Delivery is measured where every frame is seen: the Gateway board's USB log (`tools/kpi/link_report.py`, proposed in `feature/kpi-link-report`). Optional: making it required would be a major change (§5.4). See Q2 |
   | `rssi` | integer, dBm | last-hop signal strength (Gateway-measured) |
   | `snr` | number, dB | last-hop signal-to-noise ratio |
   | `fw_ver` | string `M.m.p` | node firmware version |
   | `gw_received_at` | string, same format as `timestamp` | when the **first device that received the frame from the mesh** got it: the Gateway, or an Advanced Node in the extended network (Mesh Comm API `RxInfo`). It is **not** the arrival time at HQ after store & forward or cellular transfer. Set by that receiving device only, and only from a synced clock (rule below). Expected to be at or after `timestamp`; an earlier value means the clocks disagree, and consumers MUST NOT reject the message for it. See Q3 |
   | `timestamp_source` | `"node"` or `"gateway"` | which clock set `timestamp`. Absent means `"node"`. The Gateway sends `"gateway"` when the node's timestamp is 0 (unknown) or its `clock_unsynced` status bit is set; `timestamp` is then the receive time, from a synced clock only (rule below). The Gateway MUST NOT replace a node timestamp without this flag |

   **Receiving-device clock rule** (Q4): the Gateway and Advanced Nodes sync their clocks from GPS
   (T-Beam L76K) and from NTP over cellular when available. A receiving device MUST NOT publish
   times from an unsynced clock, and MUST NOT send time to nodes while unsynced. It keeps each
   frame received before sync with its monotonic receive time (`RxInfo.rx_millis`) and publishes
   it once synced, with `gw_received_at` (and, for `timestamp_source: "gateway"`, `timestamp`)
   computed as `now − (now_millis − rx_millis)`. Frames held across a restart of the receiving
   device are dropped and counted. So `gw_received_at` is filled only from a synced clock.
   Consumers treat a missing `gw_received_at` as "no latency for this message".

6. **Reserved topics.** Nothing may publish on these in v0.1, and the broker ACL blocks them:

   | Topic | For |
   |---|---|
   | `solaris/nodes/<device_id>/cmd` | downlink commands (v0.2+) |
   | `solaris/gateway/<gateway_id>/status` | gateway status (v0.2+) |
   | `solaris/v<N>/…` | future major versions |

## 6. Broker users

| User | May publish | May subscribe |
|---|---|---|
| `publisher` (Gateway, simulator, developers) | `solaris/nodes/+/battery`, `…/heartbeat`, `…/location`, `…/sensors`, `solaris/tags/+/location` | – |
| `homeassistant` | `homeassistant/#`, `solaris/ha/#` | `solaris/nodes/#`, `solaris/tags/#`, `solaris/ha/#`, `homeassistant/#` |
| `observer` (read-only monitoring, debugging) | – | `solaris/#`, `homeassistant/#` |

Passwords are never in the repository. Each developer creates them locally (see
`docker/README.md`).

## 7. Open questions

| # | Owner | Date | Question | Proposal |
|---|---|---|---|---|
| Q1 | Ron | 2026-11-21 | Should `last_seen` reflect any message, not only heartbeat? | v0.1: heartbeat only (spec US3). Offline detection already uses any message |
| Q2 | Ron (raised by Yair, Gateway G2) | 2026-11-23 | The binary frame has `epoch` (cold-boot counter) and `seq` (per-boot counter), not a "+1 per message" counter. What is `seq_num`? | **ANSWERED 2026-11-23** (Yair, matching Weaam's firmware `MeshCommBase::takeSeq`, which has a test): `seq_num` = epoch × 65 536 + seq. seq wraps into epoch + 1 after 65 535, so the value is continuous; only a cold boot (power-on or reset, not a deep-sleep wake-up) jumps. Consumers log a cold boot as a reset, not as lost messages. **Corrected 2026-11-25** (Weaam, Mesh): a gap within a boot is not a lost message either, because seq also advances on frames with no MQTT topic, on retries and on ACKs (§5.5). Delivery comes from the Gateway's view of every frame, not from `seq_num` gaps |
| Q3 | Ron | 2026-11-23 | In the extended network (Advanced Node, store & forward over cellular), what does `gw_received_at` mean? | **ANSWERED 2026-11-23** (Yair): the time the first device off the mesh received the frame, not arrival at HQ. Latency = `gw_received_at − timestamp` is mesh latency only. An HQ arrival time may become a separate field later |
| Q4 | Yair | 2026-11-23 | How is the receiving device's clock (Gateway, Advanced Node) synchronized? | **ANSWERED 2026-11-23** (Yair): GPS (T-Beam L76K) and NTP over cellular when available. Unsynced: no time to nodes and no published times; frames are held with their monotonic receive time and published once synced (§5.5 clock rule; revised 2026-11-24 in the PR review) |
| Q5 | Yair | 2026-11-23 | (downlink, v0.2+) How is command execution reported? | **ANSWERED 2026-11-23** (Yair): there is no execution report. A node sends ERROR when a command fails; success shows in its next report (e.g. REPORT_NOW reports at once). Command states: queued → delivered (ACK) → failed (ERROR), never "executed", unless the Edge layer adds an execution report later |
| Q7 | Ron (Boaz's demo request, SCRUM-19, Edge #36) | 2026-11-26 | How do SENSOR_DATA readings reach Data & HA (Sunday's demo shows every on-board sensor)? | §3.6: `solaris/nodes/<device_id>/sensors`, one retained message per SENSOR_DATA frame, `readings[]` with `sensor_id`, registry `name` and `unit`, scaled `value`, `null` for a failed read. DEVICE_STATUS, NETWORK_STATUS and ERROR stay without a topic until after the demo. Open until every reviewer approves this change |
| Q6 | Ron (spec 004 FR-008, Yair) | 2026-11-24 | How do tag sightings reach Data & HA for the field test? | §3.5: `solaris/tags/<tag_id>/location`, one retained message per tag, newest wins; `type` is `location` (the last topic level, as for nodes); `seq_num` is the TAG_REPORT frame's. Open until every reviewer approves this change |

## 8. Sign-off

Approve by filling in your row in the pull request that adds this file, or by leaving an
approving review that names this version. Before approving, check:

- [ ] Topics: `solaris/nodes/<device_id>/<type>` with `battery`, `heartbeat`, `location` (§1)
- [ ] Common fields and the 3 payloads, with types, units and ranges (§2, §3)
- [ ] Invalid-message handling (§3.4)
- [ ] Tag locations: topic, fields, publisher rule (§1, §3.5, Q6)
- [ ] Sensor readings: topic, `readings` fields, names and units, `null` for a failed read (§1, §3.6, §4, Q7)
- [ ] Home Assistant registers nodes itself; publishers send no discovery (§4)
- [ ] Extensibility rules, reserved fields and reserved topics (§5)
- [ ] Broker users and what each may publish (§6)
- [ ] `python contracts/validate_examples.py` exits 0 on your machine

| Reviewer | Layer | Decision | Date |
|---|---|---|---|
| Yair Cohen | Gateway & Security | | |
| Oshri Zalman | Edge Node | | |
| Weaam Mishleb | Mesh | | |
| Ron Perelman (author) | Data & HA | | |
