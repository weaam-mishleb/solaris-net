# Solaris Net MQTT Contract v0.3 — DRAFT (text messages and their route)

**Status**: **DRAFT, not approved yet.** Weaam and Yair answered every question on 2026-12-20 and the
fields below follow the answers. Needs every reviewer's approval (v0.1 §8) before it is merged.
**Change type**: additive minor version (v0.1 §5.3). **Every v0.1 and v0.2 topic, field and rule
stays exactly as it is.** v0.3 = v0.2 + the two topics below.
**Radio side**: PR #66 (Weaam, SCRUM-81): texts, paths and adverts as MeshCore's own packets. This
draft follows it; the Solaris binary contract does not change.
**Ticket**: continues SCRUM-48 (Gateway: mesh traffic to MQTT) · HQ side: branch
`feature/mesh-text-hq`, built on this draft.
**Author**: Ron Perelman (Data & HA) · **Reviewers**: Yair Cohen (Gateway & Security), Weaam
Mishleb (Mesh), Oshri Zalman (Edge Node)
**Examples**: `contracts/examples/v0.3/valid/` and `invalid/`, checked with the schema
`schemas/mqtt-v0.3.schema.json` by `validate_examples.py` (its own summary line)

## Questions and answers

All answered in the review of PR #68 (2026-12-20). No question is open.

**Radio (Weaam).** W1-W6 are answered by PR #66 and checked against it:

| # | Question | Answer |
|---|---|---|
| W1 | How does a text travel? | MeshCore channel text (`GRP_TXT`) on the Solaris channel, not a Solaris frame: sender's clock, then `"<sender>: <text>"`. There is no message id, so `from` + `sent_unix` + `text` identify a text (§2) |
| W2 | Path hash size | 1 byte (MeshCore's default). Two of 20 devices then share a hash about half the time, and HQ shows "unknown hop". The contract allows 1-4 bytes, so a later change needs no new version |
| W3 | Longest text | 160 UTF-8 bytes **including** `"<sender>: "` |
| W4 | How does HQ learn a device's key? | A signed MeshCore **advert** at boot and every 12 h, from relays and test nodes, named `SOL-<device_id> ...`. An Edge sends none: it never forwards, so it is never in a path |
| W5 | Direct-routed texts | None: every text is a flood to the channel. A text to one device is not supported yet, so there is no recipient field |
| W6 | Where are texts typed? | A phone with the MeshCore app, or `say` on the serial console. **So a sender may have no `device_id`** |
| W7 | Can the board's `path` be shorter than `hops`? | No longer: #66 keeps 64 bytes (MeshCore's `MAX_PATH_SIZE`), so `path` always has `hops` entries. "Absent = not known in full" stays as a safe fallback for any other source |

**Gateway (Yair, SCRUM-82):**

| # | Question | Answer |
|---|---|---|
| Y1 | Publish each `{"event":"text"}` line as `text`, mapped as in §5? | Yes. A text that is empty or over 160 bytes is counted and not published. A text waits while the Gateway's own clock is not synced (v0.1 §5.5) |
| Y2 | `retain = false` for `text`? | Yes: a text is an event, and a retained one would come back as new after every reconnect. Consequence for consumers: §1 |
| Y3 | Publish each `SOL-<device_id>` advert as a retained `node_info`? | Yes, only for names that start with `SOL-` and 8 lowercase hex digits. Other adverts (phones) are not published. A changed key: §3 |
| Y4 | Which clock sets a text's `timestamp`? | The sender's, only if `sent_unix` is within 10 minutes of the Gateway's synced clock; otherwise the receive time with `timestamp_source: "gateway"`. `sent_unix` is always published as heard |
| Y5 | Texts typed on the Gateway board itself (`say`: the `text_sent` and `text_error` lines)? | Not published in v0.3 |
| Y6 | Broker users? | As §6 |

## 1. What v0.3 adds

People send text messages over the mesh (MeshCore). HQ shows each message with the route it
took: sender → relays → Gateway, on the map and in the messages view. A flood packet carries a
path: one hash per relay that forwarded it, in order. A hash is the first 1–4 bytes of that
relay's MeshCore public key (`Identity::copyHashTo`: "hash is just prefix of pub_key"). The
sender and the receiving Gateway are not in the path. So HQ needs each device's public key to
turn hashes into devices: `node_info`.

| Type | Topic | Publisher | Retain | Purpose |
|---|---|---|---|---|
| `text` | `solaris/gateway/<gateway_id>/text` | Gateway | **false** | One message per text the Gateway hears on the mesh. `<gateway_id>` is the **receiving Gateway** (as v0.2 `poll`), not the sender: a phone has no `device_id` |
| `node_info` | `solaris/nodes/<device_id>/node_info` | Gateway | true | A device's MeshCore public key, from its advert: the latest one per device |

**A text is not kept by the broker.** A consumer that is offline when a text passes never gets it,
unless it has a persistent session: a fixed client id, `clean_session = false` and a QoS 1
subscription. The Gateway's outbox covers a broker outage, not a consumer's. So a consumer that
**stores** texts (the HQ ingestor) MUST read them over a persistent session; the broker then holds
them up to its queue limit (Mosquitto's default: 1000 messages per client). A live display
(Home Assistant) need not.

Same rules as v0.1 otherwise: **JSON object, UTF-8, QoS 1**. Every message carries the v0.1
common fields `device_id`, `type`, `timestamp` (§2). Messages MAY state
`"contract_version": "0.3"`. Consumers that only know v0.1/v0.2 ignore these topics
(v0.1 §5.2).

## 2. `text`: `solaris/gateway/<gateway_id>/text`

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | The Gateway that received the text, v0.1 §2 format. Must equal `<gateway_id>` |
| `type` | string | ✔ | `text`. Must equal the last topic level |
| `timestamp` | string | ✔ | v0.1 §2: when the text was sent. From the sender's clock, or the receive time with `timestamp_source: "gateway"` (v0.1 §5.5) when that clock is more than 10 minutes off the Gateway's (Y4) |
| `from` | string | ✔ | The sender's name as heard, 0–32 UTF-8 **bytes**; `""` when the text had no name. **A name is a claim**: anyone with the channel key can send any name |
| `from_device` | string | – | The sender's `device_id`, only when `from` is `SOL-<device_id>` (8 lowercase hex digits), alone or followed by a space and a name. Absent for phones |
| `sent_unix` | integer 0 – 2³²−1 | ✔ | The sender's clock as heard, unix seconds, right or wrong. A board whose clock was never set sends a date in May 2024 (MeshCore's fallback clock starts at 1715770351), not 0. The same `from`, `sent_unix` and `text` is the same message |
| `text` | string | ✔ | The text without the `"<sender>: "` prefix, UTF-8, 1–160 **bytes**. An empty text is not published |
| `path` | array of string | – | The relays that forwarded the packet, **in order** (first relay after the sender first). Each entry is the hop's hash as lowercase hex, 1–4 bytes (2–8 hex digits), all entries the same length; at most 64 bytes in all (MeshCore `MAX_PATH_SIZE`). `[]` = heard directly from the sender. **Absent = the Gateway does not know the whole path** (W7); never filled with a guess |
| `hops` | integer 0 – 63 | ✔ | Number of relays. Equals the length of `path` when `path` is present |
| `rssi` | integer, dBm | ✔ | v0.1 §5.5: last-hop RSSI measured by the Gateway on this packet. −200 – 0 |
| `snr` | number, dB | ✔ | v0.1 §5.5: last-hop SNR measured by the Gateway on this packet. −50 – 50 |

Reserved v0.1 fields (`gw_received_at`, `timestamp_source`) MAY be sent with their v0.1 meaning.
With two Gateways a text is published twice, once per Gateway; consumers keep the first.

## 3. `node_info`: `solaris/nodes/<device_id>/node_info`

| Field | Type | Required | Rule |
|---|---|---|---|
| `device_id` | string | ✔ | v0.1 §2. Must equal `<device_id>`: the 8 hex digits after `SOL-` in the advert's name |
| `type` | string | ✔ | `node_info`. Must equal the last topic level |
| `timestamp` | string | ✔ | When the **Gateway received** the advert, with `timestamp_source: "gateway"`. Not the advert's own clock: "the latest key wins" (§4) must not depend on a board that was never synced |
| `mesh_pubkey` | string | ✔ | The device's MeshCore public key (Ed25519, 32 bytes) as 64 lowercase hex digits. A public key: not a secret. The **full** key, so HQ can match a path hash of any size (W2) |
| `role` | string | – | `node`, `relay`, `edge` or `gateway`. From the advert's type: `repeater` → `relay`, `sensor` → `node` |
| `fw_ver` | string | – | v0.1 §5.5. Adverts do not carry it |
| `name` | string | – | Display name, 1–32 chars: what follows `SOL-<device_id> ` in the advert's name, if anything |

A zero-length retained payload on this topic clears it (the device was removed); consumers then
forget its key. An advert is signed with its own key, but its name is a claim, as in §2.

**A changed key.** Nothing binds a `device_id` to a key: anyone with the channel key can advertise
`SOL-<another device's id>` with their own key and take over that device's hops on the map, because
the latest key wins (§4). A changed key can also be harmless (a board that was erased or replaced).
v0.3 accepts it but does not hide it: the Gateway logs a warning, and HQ records an audit entry with
the old and the new key. Pinning the first key, or signing adverts with a Solaris key, is security
work for after the demo.

## 4. From path hashes to devices (rule for consumers)

1. A hop hash `h` (k bytes) **matches** device D when D's latest `mesh_pubkey` starts with `h`.
2. Exactly **one** device matches → that device is the hop.
3. **No** device matches, or **more than one** matches → the hop is an **unknown hop**. It is
   shown as unknown (with its hash and, when more than one matches, the number of candidates).
   Consumers **MUST NOT guess**: no nearest device, no last-known match, no choice by signal.
4. A hop matched to a device with no known position is shown in the route text but cannot be
   drawn; the line skips it, and the skipped part is marked.
5. The route as shown: the sender (`from_device`, else the name in `from`) → `path[0]` → … →
   `path[n−1]` → the receiving Gateway (`device_id`). Hop numbers count relays from 1. A name in
   `from` is shown as a claimed name (HQ: in quotes) and MUST NOT be looked up as a device id.

Keys change only when a device gets a new identity; the latest `node_info` wins. With 1-byte
hashes, collisions are expected in a network of tens of devices (W2), so rule 3 is the normal
case for some hops, not an error. A hash can only be compared with the keys HQ knows: a relay
that never sent an advert can share its hash with one that did.

## 5. Example: a text from a phone through two relays, one of them unknown

The Gateway board prints the relay's advert, then Dana's text ("need water at point 3"), which
passed relay `1a2b3c4d` (key `3f…`) and a device with hash `7e` that HQ has no key for. The relay's
clock was never set, so its advert carries a date in May 2024; `node_info` uses the receive time:

```text
{"event":"advert","hash":"3f","pub_key":"3f9a8d7c6b5a49382716f5e4d3c2b1a09f8e7d6c5b4a392817f6e5d4c3b2a190","type":"repeater","name":"SOL-1a2b3c4d relay","sent_unix":1715770369,"rssi":-88.0,"snr":9.5,"hops":0,"path":[],"rx_ms":4567}
{"event":"text","from":"Dana","text":"need water at point 3","sent_unix":1797412502,"rssi":-101.0,"snr":-4.5,"hops":2,"path":["3f","7e"],"rx_ms":7890,"rx_unix":1797412503}
```

The Gateway publishes:

```json
{"device_id": "1a2b3c4d", "type": "node_info", "timestamp": "2026-12-16T08:00:05.000Z",
 "timestamp_source": "gateway", "role": "relay", "name": "relay",
 "mesh_pubkey": "3f9a8d7c6b5a49382716f5e4d3c2b1a09f8e7d6c5b4a392817f6e5d4c3b2a190"}
```
Topic `solaris/nodes/1a2b3c4d/node_info` (retained).

```json
{"device_id": "gw-01", "type": "text", "timestamp": "2026-12-16T09:15:02.000Z",
 "from": "Dana", "sent_unix": 1797412502, "text": "need water at point 3",
 "path": ["3f", "7e"], "hops": 2, "rssi": -101, "snr": -4.5,
 "gw_received_at": "2026-12-16T09:15:03.214Z"}
```
Topic `solaris/gateway/gw-01/text` (not retained). HQ shows: “Dana” → relay (hop 1) → unknown hop
`7e` (hop 2) → gw-01. The same text from a test node has
`"from": "SOL-631fb25d Node A", "from_device": "631fb25d"`, and HQ shows Node A.

## 6. Broker users (change to v0.1 §6, PROPOSAL)

| User | Adds publish | Adds subscribe |
|---|---|---|
| `publisher` | `solaris/gateway/+/text`, `solaris/nodes/+/node_info` | – |
| `homeassistant` | – | `solaris/gateway/+/text` (`solaris/nodes/#` already covers `node_info`) |
| `observer` | – | none (`solaris/#` already covers both) |

Until approved, the lines live in the dev-only `docker/mosquitto/config/acl.proposed`, as for
v0.2.

## 7. Sign-off

Approve in the pull request (Yair, Weaam, Oshri). Before approving, check:

- [x] W7 and Y1–Y6 answered (2026-12-20), and the fields they decide updated
- [ ] Topics, publisher, retain, and the persistent session for texts (§1)
- [ ] `text` fields; reused v0.1 fields keep their v0.1 meaning (§2)
- [ ] `node_info` fields, and what happens when a key changes (§3)
- [ ] The hash-to-device rule, and "unknown hop, never guessed" (§4)
- [ ] The mapping from the board's lines (§5), and `examples/v0.3/`
- [ ] Broker users (§6)
- [ ] v0.1 and v0.2 unchanged
