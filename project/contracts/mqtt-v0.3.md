# Solaris Net MQTT Contract v0.3 — DRAFT (text messages and their route)

**Status**: **DRAFT, not agreed.** Needs every reviewer (v0.1 §8). Do not merge before the open
questions below are answered and the fields updated.
**Change type**: additive minor version (v0.1 §5.3). **Every v0.1 and v0.2 topic, field and rule
stays exactly as it is.** v0.3 = v0.2 + the two node topics below.
**Ticket**: continues SCRUM-48 (Gateway: mesh traffic to MQTT) · HQ side: branch
`feature/mesh-text-hq`, built on this draft.
**Author**: Ron Perelman (Data & HA) · **Reviewers**: Yair Cohen (Gateway & Security), Weaam
Mishleb (Mesh), Oshri Zalman (Edge Node)
**Examples**: `contracts/examples/v0.3/valid/` and `invalid/`, checked with the schema
`schemas/mqtt-v0.3.schema.json` by `validate_examples.py` (its own summary line)

## Open questions

Answers change the fields below; each row names the fields it decides.

**For Weaam (firmware: sending text, keeping the path)**

| # | Question | Proposal | Fields it decides |
|---|---|---|---|
| W1 | How does a text travel: a Solaris frame (new frame type, flood `GRP_DATA` on our channel, like every other frame) or MeshCore's own `TXT_MSG` / `GRP_TXT`? | **A Solaris TEXT frame** in flood `GRP_DATA`: it gets our `epoch`/`seq`, our channel and our parser, and a flood packet carries its path (MeshCore `Packet::path`) | `msg_id`, `seq_num` |
| W2 | Path hash size. MeshCore puts the first **1 byte** of each relay's public key in the path (`PATH_HASH_SIZE`); a packet may say 1–4 bytes per hop (`path_len` bits 6–7). With 1 byte, two of 20 devices share a hash about half the time (birthday bound), and HQ must then show "unknown hop". Can our frames use 2 bytes per hop? | 1 byte now (MeshCore default); **2 bytes** if the airtime is acceptable (+1 byte per hop) | `path` entry length |
| W3 | Maximum text length on the radio | **160 UTF-8 bytes** (MeshCore's `MAX_TEXT_LEN`, 10 × 16) unless our frame allows less | `text` |
| W4 | Each node reports its MeshCore public key once (boot, and on request), so HQ can map path hashes to devices: a new NODE_INFO frame, or a field in DEVICE_STATUS? **Relays must report it too**: they are the devices in the paths | NODE_INFO frame at boot with the 32-byte public key, firmware version and role | `node_info` |
| W5 | A text to one device by **direct** route carries the planned route, not the hops it took. Does the Gateway see such a text at all, and with which path? | Texts are flood packets in the demo; a direct packet is published **without `path`** (unknown), never with the planned route | `path` (absent) |
| W6 | Where are texts typed: the node's buttons/screen, the Edge app, a phone over BLE? | Out of HQ's scope; affects `to` only | `to` |

**For Yair (Gateway: passing the text and path to MQTT, SCRUM-48)**

| # | Question | Proposal | Fields it decides |
|---|---|---|---|
| Y1 | The Gateway copies the packet's path bytes as received (`Packet::path`, `getPathHashSize()`, `getPathHashCount()`) into `path` as hex strings, and the count into `hops`. Also in the USB log line? | **Yes**, and the USB line carries the path too (delivery reports, `tools/kpi`) | `path`, `hops` |
| Y2 | Texts are events, not state: a retained text would come back as new after every reconnect | **`retain = false`** for `text` (the only v0.3 exception to "retain = true") | retain |
| Y3 | The Gateway publishes each NODE_INFO as a retained `node_info`, and its own `node_info` at start | **Yes** | `node_info` |
| Y4 | With more than one Gateway, which one received the text? | Optional `received_by` (the Gateway's id) now; HQ falls back to the configured Gateway when it is absent | `received_by` |
| Y5 | Broker users (§6) | As §6 | ACL |

## 1. What v0.3 adds

People send text messages over the mesh (MeshCore). HQ shows each message with the route it
took: sender → relays → Gateway, on the map and in the messages view. A flood packet carries a
path: one hash per relay that forwarded it, in order. A hash is the first 1–4 bytes of that
relay's MeshCore public key (`Identity::copyHashTo`: "hash is just prefix of pub_key"). The
sender and the receiving Gateway are not in the path. So HQ needs each device's public key to
turn hashes into devices: `node_info`.

| Type | Topic | Publisher | Retain | Purpose |
|---|---|---|---|---|
| `text` | `solaris/nodes/<device_id>/text` | Gateway | **false** | One message per text the Gateway receives from the mesh; `<device_id>` is the **sender** |
| `node_info` | `solaris/nodes/<device_id>/node_info` | Gateway | true | A device's MeshCore public key (and firmware, role): the latest one per device |

Same rules as v0.1 otherwise: **JSON object, UTF-8, QoS 1**. Every message carries the v0.1
common fields `device_id`, `type`, `timestamp` (§2). Messages MAY state
`"contract_version": "0.3"`. Consumers that only know v0.1/v0.2 ignore these sub-topics
(v0.1 §5.2).

## 2. `text`: `solaris/nodes/<device_id>/text`

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | The sender. v0.1 §2. Must equal `<device_id>` |
| `type` | string | ✔ | `text`. Must equal the last topic level |
| `timestamp` | string | ✔ | v0.1 §2: when the sender sent the text. `timestamp_source` (v0.1 §5.5) applies unchanged |
| `msg_id` | integer 0 – 2³²−1 | ✔ | Identifies the text for its sender. For a Solaris frame it is the frame's `seq_num` (v0.1 §5.5), so it is unique per sender across reboots. A repeat of the same text (same `device_id`, `msg_id`) is the same message. See W1 |
| `to` | object | ✔ | Exactly one of `{"device_id": "<id>"}` (one device, v0.1 §2 format) or `{"channel": "<name>"}` (everyone on a channel; 1–32 chars, same format). See W6 |
| `text` | string | ✔ | The text as sent, UTF-8, 1–160 **bytes**. See W3 |
| `path` | array of string | – | The relays that forwarded the packet, **in order** (first relay after the sender first). Each entry is the hop's hash as lowercase hex, 1–4 bytes (2–8 hex digits), all entries the same length; at most 64 bytes in all (MeshCore `MAX_PATH_SIZE`). `[]` = heard directly from the sender. **Absent = the Gateway does not know the path** (e.g. a direct-routed packet, W5); never filled with a guess |
| `hops` | integer 0 – 63 | ✔ | Number of relays. Equals the length of `path` when `path` is present |
| `rssi` | integer, dBm | ✔ | v0.1 §5.5: last-hop RSSI measured by the Gateway on this packet. −200 – 0 |
| `snr` | number, dB | ✔ | v0.1 §5.5: last-hop SNR measured by the Gateway on this packet. −50 – 50 |
| `received_by` | string | – | The receiving Gateway's id (v0.1 §2 format). See Y4 |

Reserved v0.1 fields (`seq_num`, `fw_ver`, `gw_received_at`, `timestamp_source`) MAY be sent
with their v0.1 meaning.

## 3. `node_info`: `solaris/nodes/<device_id>/node_info`

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | v0.1 §2. Must equal `<device_id>`. Nodes, relays and the Gateway itself |
| `type` | string | ✔ | `node_info`. Must equal the last topic level |
| `timestamp` | string | ✔ | v0.1 §2: when the device reported it |
| `mesh_pubkey` | string | ✔ | The device's MeshCore public key (Ed25519, 32 bytes) as 64 lowercase hex digits. A public key: not a secret. The **full** key, so HQ can match a path hash of any size (W2) |
| `role` | string | – | `node`, `relay`, `edge` or `gateway` |
| `fw_ver` | string | – | v0.1 §5.5 |
| `name` | string | – | Display name, 1–32 chars (as v0.2 `poll_response.name`) |

A zero-length retained payload on this topic clears it (the device was removed); consumers then
forget its key.

## 4. From path hashes to devices (rule for consumers)

1. A hop hash `h` (k bytes) **matches** device D when D's latest `mesh_pubkey` starts with `h`.
2. Exactly **one** device matches → that device is the hop.
3. **No** device matches, or **more than one** matches → the hop is an **unknown hop**. It is
   shown as unknown (with its hash and, when more than one matches, the number of candidates).
   Consumers **MUST NOT guess**: no nearest device, no last-known match, no choice by signal.
4. A hop matched to a device with no known position is shown in the route text but cannot be
   drawn; the line skips it, and the skipped part is marked.
5. The route as shown: `device_id` (sender) → `path[0]` → … → `path[n−1]` → the receiving
   Gateway (`received_by`, else the Gateway HQ knows). Hop numbers count relays from 1.

Keys change only when a device is re-flashed with a new identity; the latest `node_info` wins.
With 1-byte hashes, collisions are expected in a network of tens of devices (W2), so rule 3 is
the normal case for some hops, not an error.

## 5. Example: a text from node A through two relays, one of them unknown

Node A (`631fb25d`, key `5c41…`) sends "need water at point 3" to the `solaris` channel. Relay
`relay-1` (key `a3…`) forwards it, then a device with hash `7e` that HQ has no key for.

```json
{"device_id": "631fb25d", "type": "node_info", "timestamp": "2026-12-16T08:00:00.000Z",
 "mesh_pubkey": "5c41d2e0a97b3f6c18e5d4a2b0c9f7e6a5b4c3d2e1f0a9b8c7d6e5f4a3b2c1d0",
 "role": "node", "fw_ver": "0.4.0", "name": "Node A"}
```
Topic `solaris/nodes/631fb25d/node_info` (retained).

```json
{"device_id": "relay-1", "type": "node_info", "timestamp": "2026-12-16T08:00:05.000Z",
 "mesh_pubkey": "a3f09e8d7c6b5a49382716f5e4d3c2b1a09f8e7d6c5b4a392817f6e5d4c3b2a1",
 "role": "relay"}
```
Topic `solaris/nodes/relay-1/node_info` (retained).

```json
{"device_id": "631fb25d", "type": "text", "timestamp": "2026-12-16T09:15:02.000Z",
 "msg_id": 131085, "to": {"channel": "solaris"}, "text": "need water at point 3",
 "path": ["a3", "7e"], "hops": 2, "rssi": -101, "snr": -4.5,
 "gw_received_at": "2026-12-16T09:15:03.214Z", "received_by": "gw-01"}
```
Topic `solaris/nodes/631fb25d/text` (not retained). HQ shows: Node A → relay-1 (hop 1) →
unknown hop `7e` (hop 2) → gw-01.

## 6. Broker users (change to v0.1 §6, PROPOSAL)

| User | Adds publish | Adds subscribe |
|---|---|---|
| `publisher` | `solaris/nodes/+/text`, `solaris/nodes/+/node_info` | – |
| `homeassistant` | – | none (`solaris/nodes/#` already covers both) |
| `observer` | – | none (`solaris/#` already covers both) |

Until approved, the lines live in the dev-only `docker/mosquitto/config/acl.proposed`, as for
v0.2.

## 7. Sign-off

Approve in the pull request (Yair, Weaam, Oshri). Before approving, check:

- [ ] Open questions W1–W6 and Y1–Y5 answered, and the fields they decide updated
- [ ] Topics, publisher and retain (§1)
- [ ] `text` fields; reused v0.1 fields keep their v0.1 meaning (§2)
- [ ] `node_info` fields (§3)
- [ ] The hash-to-device rule, and "unknown hop, never guessed" (§4)
- [ ] Examples (§5, `examples/v0.3/`)
- [ ] Broker users (§6)
- [ ] v0.1 and v0.2 unchanged
