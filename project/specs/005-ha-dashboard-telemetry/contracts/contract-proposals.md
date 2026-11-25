# Proposals: contract changes feature 005 depends on (spec FR-030 to FR-037)

**Status**: drafts for the MQTT contract reviewers (constitution I). Nothing here is in force. Each
item becomes a change to `project/contracts/mqtt-v0.1.md` §5 (additive, so a minor version per §5.3),
with schema entries and valid/invalid examples, in one contracts PR. Field names, units and
intervals are proposals; the hardware owners (Oshri, Weaam, Yair) set the final values.

Every new type keeps the common fields (`device_id`, `type`, `timestamp`, §2) and the reserved
optional fields (`seq_num`, `rssi`, `snr`, `fw_ver`, `gw_received_at`, `timestamp_source`, §5.5).
Topics follow `solaris/nodes/<device_id>/<type>`; device ids stay lowercase (§2).

## P1. `sensor_data`: field readings (FR-030)

`solaris/nodes/<device_id>/sensor_data`, retained, QoS 1.

```json
{"device_id": "sm-3", "type": "sensor_data", "timestamp": "2026-11-24T10:00:00Z", "seq_num": 65601,
 "readings": {"soil_moisture": 23.4, "soil_temp": 18.1}}
```

- `readings`: object, 1–16 entries; key `^[a-z][a-z0-9_]{0,31}$`; value a number (no strings, no
  booleans). Units are fixed per key by a table in the contract (initial table: data-model §5); a
  sender MUST NOT send another unit for a known key.
- Unknown keys are allowed (tolerant reader); consumers show them without a unit.
- Covers soil, weather, trap, leaf wetness, water level, collar (`body_temp`, `activity`) and
  `speed`.

## P2. `error`: node alerts (FR-031)

`solaris/nodes/<device_id>/error`, **not retained** (an alert is an event), QoS 1.

```json
{"device_id": "wx-1", "type": "error", "timestamp": "2026-11-24T10:00:00Z",
 "severity": "warning", "code": "sensor_fault", "message": "BME280 not responding", "value": null}
```

- `severity`: `info` | `warning` | `critical` (covers ERROR and ALERT of the proposal).
- `code`: `^[a-z][a-z0-9_]{0,31}$`; a short list of known codes in the contract; unknown codes
  allowed (consumers treat them as generic).
- `message`: string ≤ 120 chars, optional. `value`: number or null, optional.

## P3. `device_status`: Advanced Node and relay health (FR-032, FR-033)

`solaris/nodes/<device_id>/device_status`, retained, QoS 1. Sent by the AN or relay itself (through
its own uplink; for a relay, through the mesh and an AN), every 5 min (placeholder) and at once on a
`state` change.

```json
{"device_id": "an-1", "type": "device_status", "timestamp": "2026-11-24T10:00:00Z",
 "state": "buffering", "lte_up": false, "lte_down_since": "2026-11-24T09:48:00Z",
 "queue_len": 42, "duty_915_pct": 3.1, "duty_433_pct": 0.4}
```

- `state`: `ok` | `buffering` | `duty` | `isolated` | `warn` | `down` (required).
- `lte_up`, `lte_down_since`: AN only, optional for relays.
- `queue_len`: integer ≥ 0. `duty_915_pct`, `duty_433_pct`: number 0–100 (share of the regulatory
  budget used in the last hour).
- Battery stays on the `battery` topic.

## P4. `tag_seen`: tag sightings (FR-034), SUPERSEDED

**Superseded 2026-11-24 by the field-test tag topic** `solaris/tags/<tag_id>/location` (spec FR-040,
contracts PR `contract/mqtt-v0.1-tags`). Not proposed. Kept below for the record only.

`solaris/nodes/<device_id>/tag_seen` (`device_id` = the node that saw the tag), not retained, QoS 1.

```json
{"device_id": "an-1", "type": "tag_seen", "timestamp": "2026-11-24T10:00:00Z",
 "tag_id": "tg-17", "tag_rssi": -88}
```

- `tag_id`: a device id (§2 pattern); `tag_rssi`: integer dBm, optional.

## P5. `gw_id`: receiving Advanced Node (FR-035)

Reserved optional field (§5.5 table), string, device-id pattern. Set by the same device that sets
`gw_received_at` (the first device off the mesh), never by the node. Meaning: which AN carried this
frame. Consumers MUST NOT reject a message without it.

## P6. Device-id kind prefixes (FR-037)

A naming rule (SHOULD) in §2, inside the existing pattern: `sm-` soil, `wx-` weather, `tr-` insect
trap, `lw-` leaf wetness, `wl-` water level, `cow-` livestock collar, `atv-` field ATV, `trk-`
tractor repeater, `r-` relay, `an-` Advanced Node, `tg-` tag. Ids without a known prefix stay valid;
consumers treat them as "kind unknown".

## P7. KPI topic and `datapublisher` user (FR-036, FR-009)

See [kpi-topic.md](kpi-topic.md).

## Broker ACL after agreement

`publisher` gains write on `solaris/nodes/+/sensor_data`, `…/error`, `…/device_status`.
(Tags: `solaris/tags/+/location`, in the separate tags PR.) Until then a dev-only `docker/mosquitto/config/acl.proposed` holds these lines for
`simulator/publish_extended.py`; it is never the default ACL.
