# Validation: field test User Story 0 on the simulator (2026-11-24)

> **Note 2026-11-26 (contract #29)**: the delivery figures below ("pdr", "missing") come from `seq_num`
> gaps, which the contract no longer treats as lost messages. They are kept as recorded. Since then
> `report delivery` shows LOCATION cycles received ÷ expected (the reporting rate at HQ) and seq gaps
> as INFO `seq_gap`; the field-test PDR is `tools/kpi/link_report.py` on the Gateway USB log.

**Feature**: `specs/005-ha-dashboard-telemetry`, User Story 0 (spec 004 FR-008, FR-009, FR-010) ·
**Scenarios**: quickstart F1–F8 · **Who**: Ron (Data & HA), run with Claude Code · **Hardware**:
none (simulator). The bench test with real nodes and tags is a separate record (task T019, Fri
2026-11-27).

## Setup

- Branch `005-ha-dashboard-telemetry` at `origin/main` 2382242, uncommitted work. The contract
  changes (`contracts/`) belong to the separate PR branch `contract/mqtt-v0.1-tags`, not merged yet.
- Docker stack: Mosquitto 2.1.4, Home Assistant 2026.11.2, PostgreSQL 18.7, data-ingestor rebuilt
  (migration `0002_tag_sightings` applied at start).
- Broker ACL: `MOSQUITTO_ACL=acl.proposed` in the local `docker/.env` (dev only, because the tag
  topic is not merged into the contract yet). The active ACL had the 2 tag grants (checked in the
  container).
- Simulator: `simulator/map_demo.py --nodes 3 --tags 20 --walk-tag 10 --interval 1`, start
  `2026-11-24T09:11:26Z`, centre Ariel (32.1054, 35.1742), spread 500 m. Tags `a1b20001`…`a1b20014`
  round-robin over map-01/02/03 (7/7/6), walker `a1b2ffff` from map-01 (steps 0–5) to map-02
  (steps 6–10).

## Results

| # | Scenario | Result | Evidence |
|---|---|---|---|
| F1 | Contract consistent | **PASS** | `python contracts/validate_examples.py`: 12 valid, 16 invalid (6 new tag cases fail on the named field), 4 doc examples incl. the §3.5 example, exit 0 |
| F2 | Ingestor tests | **PASS** | in the stack (both back ends): `170 passed`; on the host (memory only): `137 passed, 33 skipped` |
| F3 | Tags on the Map | **PASS** | HA REST: 21 `device_tracker.tag_*` (20 + walker), `sensor.solaris_tag_registry` = 21; `tag_a1b20001`: heard_by map-01, rssi −54, gps_accuracy 5, hops 1, icon `mdi:tag`, path `tag:a1b20001 › map-01 › gateway` |
| F4 | Walking tag | **PASS** | `device_tracker.tag_a1b2ffff`: heard_by map-02, at map-02's position (32.108336, 35.1742), one entity |
| F5 | No clash with nodes | **PASS** | node `tag_0000a1b2` → `device_tracker.solaris_tag_0000a1b2_location` (icon `mdi:access-point`); tag `0000a1b2` → `device_tracker.tag_0000a1b2` (icon `mdi:tag`, heard_by sm-1, accuracy 15) |
| F6 | Stored and counted | **PASS** | `report tags`: 32 rows = 20 + 11 walker steps + 1. Repeats: map-01 7 first / 6 repeat, map-02 6 / 6, map-03 1 / 5. `report delivery`: map-01 10, map-02 9, map-03 4 received, 0 missing, PDR 1.0000 |
| F7 | Newest per tag | **PASS** | `report tags --tag a1b2ffff --latest`: one row, heard_by map-02, seq_num 8 |
| F8 | Invalid tag message | **PASS** | tag_id `0000f00d` on topic `…/0000beef/…` → one `message_rejected` audit (device `f8-node`, field `tag_id`); no HA entity for either id |

Known, accepted: the 3 map nodes registered before this change keep no icon until they are
re-registered (`script.solaris_remove_node`, then the next message); new nodes get
`mdi:access-point` (F5).

## Raw output

`report tags --since 2026-11-24T09:11:26Z --format csv` (first rows):

```text
received_at,timestamp,tag_id,heard_by,lat,lon,accuracy_m,rssi,hops,path,seq_num,gw_received_at,frame_repeat
2026-11-24T09:11:27.257402Z,2026-11-24T09:11:15.255000Z,a1b20001,map-01,32.1054,35.1742,5.0,-54,1,tag:a1b20001 › map-01 › gateway,3,2026-11-24T09:11:27.255000Z,false
2026-11-24T09:11:27.258563Z,2026-11-24T09:11:14.255000Z,a1b20004,map-01,32.1054,35.1742,21.0,-71,1,tag:a1b20004 › map-01 › gateway,3,2026-11-24T09:11:27.255000Z,true
```

`report delivery --since 2026-11-24T09:11:26Z`:

```text
device_id     received  missing  uncountable     pdr
map-01              10        0            0  1.0000
map-02               9        0            0  1.0000
map-03               4        0            0  1.0000
sm-1                 1        0            0  1.0000
tag_0000a1b2         0        0            1
TOTAL               24        0            1  1.0000
```

`report audit --since 2026-11-24T09:11:26Z --type message_rejected`:

```text
occurred_at                  event_type        severity  device_id  details
2026-11-24T09:12:39.871437Z  message_rejected  warning   f8-node    {"errors":[{"field":"tag_id","message":"payload tag_id '0000f00d' != topic tag_id '0000beef'"}], …,"topic":"solaris/tags/0000beef/location"}
```

## Left for the bench test (Fri 2026-11-27)

Real nodes and tags through the Gateway (Yair's `publish.py`), the default ACL after the contract
PR is merged, and the tag detection and placement numbers (`report tags --latest` against the table
of placed tags).
