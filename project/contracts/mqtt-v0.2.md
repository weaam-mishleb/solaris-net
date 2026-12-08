# Solaris Net MQTT Contract v0.2 — DRAFT (polling demo)

**Status**: **PROPOSAL, not agreed.** Nothing may publish these topics until every reviewer
approves (the open questions were closed on 05.12, see Decisions below). Until then
`mqtt-v0.1.md` is the only normative contract.
**Change type**: additive minor version (v0.1 §5.3). **Every v0.1 topic, field and rule stays
exactly as it is.** v0.2 = v0.1 + the two topics below.
**Ticket**: SCRUM-55 · implementation follows in SCRUM-56–59 (ingestor, HA, console), after
this draft is agreed.
**Author**: Ron Perelman (Data & HA) · **Reviewers**: Yair Cohen (Gateway & Security), Weaam
Mishleb (Mesh), Oshri Zalman (Edge Node)
**Examples**: `contracts/examples/v0.2/valid/` and `invalid/`, checked with the schema
`schemas/mqtt-v0.2.schema.json` by `validate_examples.py` (its own summary line; SCRUM-56)

## Decisions (closed 05.12, Yair's review)

The fields below are written for these decisions.

| # | Question | Decision | Fields it decides |
|---|---|---|---|
| OQ1 | Are RSSI/SNR measured at the node (when it receives the poll), at the Gateway (when it receives the answer), or both? | **Both sides measure.** The Gateway always measures the answer and sends it as `rssi` / `snr` (same meaning as v0.1 §5.5). The node's measurement of the poll it received is sent as `node_rssi` / `node_snr`, which **stay optional** | `rssi`, `snr`, `node_rssi`, `node_snr` |
| OQ2 | Where is each node's delay set (firmware constant, config), and what is the poll interval? | **Delay per node, set at flashing** (not a firmware constant). **`interval_s` = 20** for delays 2 / 10 / 15 s, so one poll's answers arrive before the next poll | `interval_s` (value), `response_delay_ms` (meaning) |
| OQ3 | Does the node echo `poll_id` in its answer? | **Yes, the node echoes `poll_id`** | `poll_id` on `poll_response` |
| OQ4 | Who sets the node `name` that appears on the node screen? | **One names file** (SCRUM-50), also used for flashing, so the node screen and HQ show the same name | `name` |

## 1. What v0.2 adds

The demo: the Gateway sends a poll every `interval_s` seconds; each node answers after its own
delay (e.g. node 1 after 2 s, node 2 after 10 s, node 3 after 15 s). The node's own screen shows
its name/id, RSSI, SNR and battery %, and HQ must show the same data.

| Type | Topic | Publisher | Purpose |
|---|---|---|---|
| `poll` | `solaris/gateway/<gateway_id>/poll` | Gateway | One message per poll the Gateway sends on the radio |
| `poll_response` | `solaris/nodes/<device_id>/poll_response` | Gateway | One message per node answer the Gateway receives |

Same rules as v0.1: **JSON object, UTF-8, QoS 1, retain = true** (the retained message is the
latest poll / the node's latest answer). Every message carries the v0.1 common fields
`device_id`, `type`, `timestamp` (§2). On the gateway topic, `device_id` is the Gateway's id and
must equal `<gateway_id>`; it follows the same format rule as a node's `device_id`. Messages
MAY state `"contract_version": "0.2"`.

Consumers that only know v0.1 are not affected: they ignore sub-topics they don't know
(v0.1 §5.2).

## 2. `poll`: `solaris/gateway/<gateway_id>/poll`

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | The Gateway's id. v0.1 §2 format. **Must equal `<gateway_id>`** |
| `type` | string | ✔ | `poll`. Must equal the last topic level |
| `timestamp` | string | ✔ | v0.1 §2 format. **Equal to `sent_ts`** (kept so every message has the common fields) |
| `poll_id` | integer 0 – 2³²−1 | ✔ | Set by the Gateway, +1 per poll, wraps to 0. Unique within one Gateway run; consumers MUST NOT assume it continues across a Gateway restart |
| `sent_ts` | string | ✔ | When the Gateway issued the poll (the HQ PC writes `poll <id>` to the board), not the radio TX time. v0.1 timestamp format, from a synced clock only (v0.1 §5.5 clock rule) |
| `interval_s` | number > 0 | ✔ | The poll interval in use. See OQ2 |

## 3. `poll_response`: `solaris/nodes/<device_id>/poll_response`

Fields reused from v0.1 keep their v0.1 name, type, unit and meaning. Only `poll_id`,
`response_delay_ms`, `name`, `node_rssi` and `node_snr` are new.

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | v0.1 §2. Must equal `<device_id>` |
| `type` | string | ✔ | `poll_response`. Must equal the last topic level |
| `timestamp` | string | ✔ | v0.1 §2: when the node measured the values it sends. `timestamp_source` (v0.1 §5.5) applies unchanged |
| `poll_id` | integer | ✔ | The `poll_id` of the poll this answers. See OQ3 |
| `gw_received_at` | string | ✔ | v0.1 §5.5 meaning (first device off the mesh that received the answer). Required here because `response_delay_ms` is computed from it |
| `response_delay_ms` | integer ≥ 0 | ✔ | `gw_received_at` − the poll's `sent_ts`, in ms, computed by the Gateway. Because `sent_ts` is when the poll was issued, it includes the time from the PC writing `poll <id>` to the board transmitting (serial + board scheduling), plus the node's configured delay, airtime and any mesh hops |
| `rssi` | integer, dBm | ✔ | v0.1 §5.5: last-hop RSSI **measured by the Gateway** on this answer. −200 – 0. See OQ1 |
| `snr` | number, dB | ✔ | v0.1 §5.5: last-hop SNR **measured by the Gateway** on this answer. −50 – 50. See OQ1 |
| `node_rssi` | integer, dBm | – | RSSI **measured by the node** on the poll it received. −200 – 0. Absent if the node does not report it. See OQ1 |
| `node_snr` | number, dB | – | SNR **measured by the node** on the poll it received. −50 – 50. Absent if the node does not report it. See OQ1 |
| `percentage` | number | – | Battery %, 0 – 100, same as v0.1 §3.1 `battery.percentage`. Absent if the node has no battery reading. It does not replace the `battery` message |
| `name` | string | – | The node's display name, as on its screen. 1–32 chars. See OQ4 |

Reserved v0.1 fields (`seq_num`, `fw_ver`, `timestamp_source`) MAY be sent with their v0.1
meaning.

**What HQ shows for a node** (SCRUM-57–59): `name` (or `device_id`), `rssi` / `snr` and, when
present, `node_rssi` / `node_snr`, `percentage`, and `response_delay_ms` from its latest
`poll_response`.

## 4. Example: one poll, 3 nodes answering at 2 s / 10 s / 15 s

Gateway `gw-01` sends poll 42 at 10:00:00.000Z. The nodes' configured delays are 2 s, 10 s and
15 s; the extra ~100–200 ms in `response_delay_ms` is serial, board scheduling, airtime and
processing.

```json
{"device_id": "gw-01", "type": "poll", "timestamp": "2026-12-10T10:00:00.000Z",
 "poll_id": 42, "sent_ts": "2026-12-10T10:00:00.000Z", "interval_s": 20}
```
Topic `solaris/gateway/gw-01/poll`.

```json
{"device_id": "631fb25d", "type": "poll_response", "timestamp": "2026-12-10T10:00:02.010Z",
 "poll_id": 42, "gw_received_at": "2026-12-10T10:00:02.143Z", "response_delay_ms": 2143,
 "rssi": -98, "snr": 4.25, "node_rssi": -96, "node_snr": 5.5,
 "percentage": 99, "name": "Node A"}
```
Topic `solaris/nodes/631fb25d/poll_response`: node A after 2 s, both sides measured.

```json
{"device_id": "c8f12a14", "type": "poll_response", "timestamp": "2026-12-10T10:00:10.020Z",
 "poll_id": 42, "gw_received_at": "2026-12-10T10:00:10.187Z", "response_delay_ms": 10187,
 "rssi": -85, "snr": 10.25, "percentage": 87, "name": "Node 2"}
```
Topic `solaris/nodes/c8f12a14/poll_response`: node 2 after 10 s, no node-side measurement.

```json
{"device_id": "e0c2a74b", "type": "poll_response", "timestamp": "2026-12-10T10:00:15.210Z",
 "timestamp_source": "gateway", "poll_id": 42, "gw_received_at": "2026-12-10T10:00:15.210Z",
 "response_delay_ms": 15210, "rssi": -104, "snr": -3.5, "node_rssi": -101, "node_snr": -2.0,
 "name": "Node 3"}
```
Topic `solaris/nodes/e0c2a74b/poll_response`: node 3 after 15 s, clock not synced (Gateway
time, v0.1 §5.5) and no battery reading.

## 5. Broker users (change to v0.1 §6, PROPOSAL)

| User | Adds publish | Adds subscribe |
|---|---|---|
| `publisher` | `solaris/gateway/+/poll`, `solaris/nodes/+/poll_response` | – |
| `homeassistant` | – | `solaris/gateway/+/poll` (`solaris/nodes/#` already covers responses) |
| `observer` | – | none (`solaris/#` already covers both) |

`solaris/gateway/…` is a reserved topic in v0.1 §5.6 and the default broker ACL blocks it. The
lines above are in the dev-only `docker/mosquitto/config/acl.proposed` (SCRUM-56) and move to
the default `acl` once this contract is approved. `solaris/gateway/<gateway_id>/status` stays
reserved.

## 6. Sign-off

Approve in the pull request (Yair, Weaam, Oshri). Before approving, check:

- [x] Open questions OQ1–OQ4 answered (05.12, Yair's review), and the fields they decide updated
- [ ] Topics and publisher (§1)
- [ ] `poll` fields (§2)
- [ ] `poll_response` fields; reused v0.1 fields keep their v0.1 meaning (§3)
- [ ] Examples (§4, `examples/v0.2/valid/`)
- [ ] Broker users (§5)
- [ ] v0.1 unchanged
