# Contract: Gateway ⇄ Monitoring Platform (MQTT v1, rev. 2)

> **Superseded (2026-11-22).** The normative MQTT contract is `project/contracts/mqtt-v0.1.md`,
> agreed by its reviewers Yair (Gateway & Security) and Ron (Data & HA). This file is kept as
> design notes for later versions and is not normative. Where the two differ, `mqtt-v0.1.md`
> wins. The artifacts listed below were never created.

**Status**: DRAFT for sign-off. Reviewers: Yair, Ron for the uplink and Gateway status.
Oshri, Viam, Yair and Ron for the command channel.
**Normative artifacts** (Phase A deliverables, these win once merged):
- `project/contracts/mqtt-uplink.schema.json`
- `project/contracts/mqtt-downlink.schema.json`
- `project/contracts/mqtt-discovery.md`
- `project/contracts/examples/`

This file records the design. Field-level detail lives in the schemas, not here
(constitution III). Rationale: research R14–R18.

## Conventions

- Broker: Mosquitto 2.1. Each client has its own authenticated user with an ACL (R19).
- `<gw>` and `<node>` are `device_id`s as 8 lowercase hex chars.
- Payloads are UTF-8 JSON objects with `"schema": "solaris.mqtt/v1"`.
- Timestamps are ISO-8601 UTC with milliseconds and a `Z` suffix (R15).
- QoS 1 for everything. Discovery configs are retained (R14 table).
- Unknown fields are not allowed (`additionalProperties: false`). Additive changes bump the
  schema's minor version in `$id`; breaking changes need `solaris.mqtt/v2`.

## Uplink (Gateway → platform)

| Topic | Retain | Payload ($def in uplink schema) | Binary origin |
|---|---|---|---|
| `solaris/<gw>/nodes/<node>/sensor` | yes | `sensor_data` | 0x01 SENSOR_DATA |
| `solaris/<gw>/nodes/<node>/device` | yes | `device_status` | 0x02 DEVICE_STATUS |
| `solaris/<gw>/nodes/<node>/battery` | yes | `battery_status` | 0x03 BATTERY_STATUS |
| `solaris/<gw>/nodes/<node>/heartbeat` | yes | `heartbeat` | 0x04 HEARTBEAT |
| `solaris/<gw>/nodes/<node>/network` | yes | `network_status` | 0x09 NETWORK_STATUS |
| `solaris/<gw>/nodes/<node>/error` | no | `error` | 0x08 ERROR |
| `solaris/<gw>/nodes/<node>/ack` | no | `ack` | 0x07 ACK (node → gw) |
| `solaris/<gw>/nodes/<node>/presence` | yes | `presence` | Gateway-derived |
| `solaris/<gw>/status` | yes (+ LWT) | `gateway_status` | Gateway diagnostics (R16) |

All 7 node-originated payloads share the envelope in
[data-model.md](../data-model.md) (section "MQTT Message Envelope").
`body` differs per type. The Gateway applies the sensor `scale` and publishes values in
display units. It never publishes keys, auth tags or raw ciphertext (FR-038).

## Downlink: command channel (HA → Gateway → node)

| Topic | Direction | Retain | Payload ($def in downlink schema) |
|---|---|---|---|
| `solaris/<gw>/nodes/<node>/cmd` | HA → Gateway | **no** | `command_request` or `config_update_request` |
| `solaris/<gw>/nodes/<node>/cmd_status` | Gateway → HA | no | `cmd_status` |

Lifecycle, `request_id` semantics, `superseded`, and invalid-request handling: research R17.
The Gateway converts a request to the binary COMMAND/CONFIG_UPDATE frame, adds the HMAC
(binary-protocol.md), and delivers it in the node's next RX window (OD-5).

## Outage buffer flush (FR-021, US4)

1. During an upstream outage the Gateway stores accepted frames in its persistent buffer
   (LittleFS ring, R8) with their original `gw_rx_ts`.
2. On reconnect, it first publishes `status` online. It then flushes the buffer in strict
   arrival order (per node this is ascending `(epoch, seq)`), with `buffered: true`, the
   original `node_ts` and `gw_rx_ts`, and a fresh `pub_ts`.
3. Frames that arrive live during the flush are appended to the buffer tail. They are not
   published ahead of older frames, so the last retained value on every topic is the
   newest one.
4. After the flush completes, `presence` is republished once per node that had buffered
   frames.
5. A buffer entry is removed only after its PUBACK.
6. Evicted entries (FR-022) increase `buffer_dropped` in `status`.

Consumers MUST treat `buffered: true` as history only: no live alerts (R22). They MUST NOT
assume `pub_ts − gw_rx_ts` is small.

## Home Assistant MQTT Discovery

Topic templates `homeassistant/<component>/<node>/<metric>/config`, entity map and device
block: `project/contracts/mqtt-discovery.md`. The Gateway publishes discovery when a node is
approved and clears it (empty retained payload) when the node is revoked or retired.

## Deferred to Phase D (unchanged meaning from rev. 1, new prefix TBD)

`pending/<node>`, `admin/approve|reject|revoke|replace|backup|restore`, `group/<g>/config/set`,
`security`. Until they are specified, security rejections are visible only as
`status.rx_rejected.*` counters.

## HTTP (Gateway)

`GET /health` returns `200` with the `gateway_status` document. `GET /metrics` returns the
same counters in Prometheus text format. Both are read-only and LAN only.
