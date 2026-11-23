# Proposed amendment: Solaris Net MQTT contract v0.2

**Status**: PROPOSAL for sign-off. When approved, it becomes `contracts/mqtt-v0.2.md`.
**Base**: `contracts/mqtt-v0.1.md` (signed). **Type**: minor, additive (v0.1 §5.3).
**Author**: Ron Perelman (Data & HA) · **Date**: 2026-11-23 · **Needed by**: feature 003
(Phase B), latency measurement.

## 1. What changes

v0.2 = v0.1 **plus** two optional fields that any node message (`battery`, `heartbeat`,
`location`, and future types) MAY carry. Nothing else changes: no topics, no required fields,
no types, no ranges and no ACL.

| Field | Type | Set by | Meaning |
|---|---|---|---|
| `gw_received_at` | string, same format as `timestamp` (UTC ISO-8601, `Z`, optional ms) | **Gateway** | When the Gateway received the message from the mesh |
| `timestamp_source` | string enum `node` \| `gateway` | **Gateway** | Who produced `timestamp`. `node`: the node's own synchronized clock. `gateway`: the node's clock is not trusted, so the Gateway set `timestamp` (normally equal to `gw_received_at`). **Absent means `node`** |

A message MAY state `"contract_version": "0.2"`. Consumers MUST NOT require it (v0.1 §5.3).

### Example (battery, node clock synchronized)

```json
{"device_id": "node-01", "type": "battery", "timestamp": "2026-11-23T10:00:00.000Z",
 "voltage": 3.71, "percentage": 64, "seq_num": 42,
 "gw_received_at": "2026-11-23T10:00:01.850Z", "timestamp_source": "node",
 "contract_version": "0.2"}
```

### Example (heartbeat, node clock not synchronized)

```json
{"device_id": "node-02", "type": "heartbeat", "timestamp": "2026-11-23T10:05:00.120Z",
 "seq_num": 7, "gw_received_at": "2026-11-23T10:05:00.120Z", "timestamp_source": "gateway"}
```

## 2. How consumers use them (informative)

- **Data layer (Phase B)**: network latency = `gw_received_at − timestamp`, only for `battery`
  and `heartbeat` when `timestamp_source` is `node` or absent. For `location`, the same
  difference is the GPS **fix age**, which is not latency.
- **Home Assistant**: unchanged; it ignores both fields (tolerant reader).

## 3. Machine-checkable artefacts (added to `contracts/` on approval)

- `schemas/mqtt-v0.2.schema.json`: the v0.1 schema plus the 2 properties above.
- `examples/v0.2/valid/`:
  - `battery__with_gateway_time` (node source);
  - `heartbeat__gateway_clock` (gateway source);
  - `location__with_fix_age` (gateway receive time 40 s after the fix).
- `examples/v0.2/invalid/`:
  - `battery__bad_timestamp_source` (`"ntp"`);
  - `heartbeat__gw_received_at_epoch` (a number instead of a string);
  - `location__gw_received_at_no_z` (no `Z` suffix).
- `validate_examples.py`:
  - validates against the newest signed schema;
  - checks that **every v0.1 fixture still passes v0.2** (proof that v0.2 is additive);
  - adds a common-fields-only check, which consumers use for unknown future types (v0.1 §5.1).

## 4. Open question raised with this amendment (to be added to contract §7)

| # | Owner | Date | Question | Proposal |
|---|---|---|---|---|
| Q2 | Ron | 2026-11-23 | v0.1 §5 says `seq_num` is "planned to become required in v0.2", but §5.4 classes "making an optional field required" as a **major** change. Which applies? | Keep `seq_num` **optional** in v0.2. The data layer reports un-numbered messages as "not countable". Make it required only in v1 (`solaris/v1/…`), together with the binary format |

## 5. Sign-off

Before approving, check:
- [ ] The 2 fields, their types and the "absent = `node`" rule (§1)
- [ ] The Gateway can fill both (Yair)
- [ ] `python contracts/validate_examples.py` exits 0, including v0.1 fixtures against v0.2
- [ ] Q2 answered

| Reviewer | Layer | Decision | Date |
|---|---|---|---|
| Yair Cohen | Gateway & Security | | |
| Oshri Zalman | Edge Node | | |
| Weaam Mishleb | Mesh | | |
| Ron Perelman (author) | Data & HA | | |
