# Feature Specification: Field test – node and tag locations on the map

**Feature Branch**: `spec/004-field-test`

**Created**: 2026-11-24

**Status**: Draft, a PROPOSAL for team sign-off (author: Yair, from the 2026-11-23 team meeting)

**Deadline**: the field test (SRS Stage F) is **done before Monday 2026-11-30**. Monday: results
and recorded measurements are presented.

## Overview

Location is the project's main output. By Monday the team shows, from a real field test, a map
with the position of every sensor node and every tag, and for each tag **which node heard it**
and the path its report took, as in the team's Mesh Field Console simulator. Temperature and
humidity are out of scope for this test.

```
50 BLE tags  ─BLE─►  3 sensor nodes  ─LoRa 433─►  1 Gateway (T-Beam)  ─USB─►  HQ laptop
                     (GPS + BLE scan)                                     Gateway software,
                                                                          Mosquitto, Home
                                                                          Assistant, ingestor
```

## Scope decisions

| # | Decision | Why |
|---|---|---|
| D1 | **No relays** in this test. Nodes reach the Gateway directly (1 hop). | Time; relays stay in the design |
| D2 | **One Gateway**: a T-Beam running the Gateway firmware, first built from Weaam's `mesh_test_sink` (it already ACKs uplinks and prints every received frame as a JSON line on USB). | Hardware we have; the sink is the radio half of a PC-side Gateway |
| D3 | **HQ is one laptop**: `gateway/publish.py` reads the Gateway's USB lines; Mosquitto, Home Assistant and the ingestor run on the same laptop. No cellular. A phone hotspot is optional, only to view HA remotely. | No LoRa + cellular board exists; none is needed with one Gateway |
| D4 | **3 sensor nodes** (Edge firmware) send their GPS position and the tags they hear. | Hardware we have |
| D5 | **Tags are BLE beacons with a fixed ID** (iBeacon or Eddystone), not AirTags: AirTags are encrypted and change their address, so they cannot be identified. Goal: 50 tags; the test uses as many as we have (Q1). | |
| D6 | **433 MHz** only. The simulator's 915 MHz sensor links are out of scope. | Our boards are 433 MHz |
| D7 | **Out of scope**: relays, Advanced Nodes, cellular and satellite links, commands and authentication, sensor data, tag position finer than "near the node that heard it". | Time |

## User stories

### US1 – Node positions on the map (P1)

The operator opens Home Assistant and sees each of the 3 sensor nodes at its GPS position,
updated within one report cycle after it moves.

**Acceptance**:
1. **Given** a node with a GPS fix, **when** it reports, **then** HA shows its pin within 2 m of
   the position the node reported, with the report time.
2. **Given** a node with no GPS fix yet (`satellites = 0`) or a stale fix (`fix_age_s = 65535`),
   **then** no position is published for that report (the pin keeps its last position).
3. **Given** a node moved 100 m, **then** its pin moves at the next report.

### US2 – Tag positions, and who heard them (P1)

The operator sees every tag that any node heard, placed at the position of the node that heard
it, drawn as a circle (BLE range), and can see **which node heard it, how strongly, when, and the
path** (`tag › node › Gateway › HQ`).

**Acceptance**:
1. **Given** a tag within BLE range of a node, **when** that node reports, **then** the tag appears
   on the map at the node's position, with `heard_by`, `rssi` and the path.
2. **Given** a tag moved from node A's area to node B's, **then** within two report cycles the
   map shows it at B, heard by B.
3. **Given** 50 tags spread over 3 nodes, **then** every node's tag list fits in its reports and
   no tag is lost for lack of frame space (FR-006).

### US3 – A recorded field test (P1)

The team runs the field test, keeps the raw data, and presents measured KPIs on Monday
(constitution VIII).

**Acceptance**: `docs/validation/2026-11-2x-field-test.md` exists with the setup, the true
positions, the raw data location and the KPI table below, filled from measurements.

## Functional requirements

| ID | Requirement | Owner |
|---|---|---|
| FR-001 | OQ-3 is recorded in `binary-protocol.md`: `0x0A LOCATION`, body `lat_e7:i32, lon_e7:i32, alt_m:i16, satellites:u8, fix_age_s:u16` (13 B); `satellites = 0` is rejected by the codec; `fix_age_s = 65535` means stale. Codec (C++ and Python) and golden vectors updated. | Weaam (review: Oshri, Yair) |
| FR-002 | The Edge sends LOCATION every report cycle while it has a fix. | Oshri |
| FR-003 | The Edge scans BLE for a few seconds per wake-up and keeps, per tag, the strongest RSSI and when it was last heard. The energy cost is stated in mWh/day (constitution, Power). | Oshri |
| FR-004 | A new frame type carries the tags a node heard, **with the node's own position inside it**, so every report stands on its own (proposal in *Contracts*). | Weaam (review: Oshri, Yair) |
| FR-005 | The Gateway firmware (from `mesh_test_sink`) prints every received frame on USB with `rssi`, `snr`, `hops` and receive time; the Gateway software reads those lines instead of hex. | Yair |
| FR-006 | A node with more tags than fit in one frame sends more than one frame in the same cycle. | Oshri |
| FR-007 | The Gateway software publishes LOCATION as the v0.1 `location` message, and each heard tag as one tag message (FR-008), position = node position at the fix time, `via` = path. | Yair |
| FR-008 | MQTT contract: a topic and payload for tags (proposal in *Contracts*). | Ron (review: Yair) |
| FR-009 | Home Assistant shows node pins and tag circles on one map; selecting a tag shows `heard_by`, `rssi`, time and path. | Ron |
| FR-010 | The ingestor stores node and tag positions with their receive times, so tag tracks and the KPIs can be computed afterwards. | Ron |

## Contracts (proposals, each changed by its own PR with all of that contract's reviewers)

**Binary, new type `0x0B TAG_REPORT`** (FR-004). Body:

| Field | Type | Notes |
|---|---|---|
| `lat_e7`, `lon_e7` | i32, i32 | the node's position, same as LOCATION |
| `fix_age_s` | u16 | as LOCATION; 65535 = no usable fix, tags are then not placed |
| `count` | u8 | number of tag records |
| per tag: `tag_id` | u32 | from the beacon's fixed ID (rule in Q2) |
| per tag: `rssi` | i8 | dBm, strongest in this scan |
| per tag: `age_s` | u8 | seconds since last heard in this scan |

Size: 11 + 6 × count bytes. With the 143 B body limit (OQ-1), **up to 22 tags per frame**;
50 tags over 3 nodes is about 17 per node, one frame each.

**MQTT, new topic `solaris/tags/<tag_id>/location`**, retained, QoS 1 (FR-008). Fields: `tag_id`,
`type: "tag_location"`, `timestamp` (when the node heard it), `lat`, `lon`, `accuracy_m`
(BLE range estimate), `heard_by` (node `device_id`), `rssi`, `via` (e.g.
`["tag:0000a1b2", "f0000001", "gateway"]`), `hops`, `gw_received_at`. Ron decides the final shape.

## KPIs for the field test (constitution VIII)

| KPI | How it is measured | Owner |
|---|---|---|
| Node position delivery | LOCATION frames received ÷ sent, from the Gateway's USB log (`gateway/publish.py --log`) with `tools/kpi/link_report.py`. **Not** from `seq_num` gaps: seq advances on every transmission (contract v0.1 §5.5, PR #29) | Weaam, Yair |
| Node position error | distance between the reported position and the true position (phone GPS) | Oshri |
| Latency | `gw_received_at − timestamp` on heartbeat and battery | Ron, Yair |
| Tag detection rate | tags shown on the map ÷ tags placed | Yair |
| Tag placement | tags shown at the node they were placed next to ÷ tags placed | Yair |
| Range | longest node–Gateway distance with ≥ 90 % delivery | Weaam |
| Node energy with BLE scan | mWh/day, measured or computed from the awake time | Oshri |

## Timeline (backwards from Monday 2026-11-30)

| Day | Done by end of day |
|---|---|
| Tue 24 | This spec agreed. Tag hardware decided (Q1). Test site and day chosen (Q4). |
| Wed 25 | Contracts merged: FR-001 (OQ-3), FR-004 (TAG_REPORT), FR-008 (MQTT tags), with golden vectors. |
| Thu 26 | Every layer done against mocks: Edge GPS + BLE; codec; Gateway USB reader, location and tags; HA map and tags; ingestor. |
| Fri 27 | **Bench test** indoors: 3 nodes, Gateway and HQ laptop on one table, tags nearby, end to end. Go / no-go for the field. |
| Sat 28 or Sun 29 | **Field test** (protocol below). Raw data kept. |
| Mon 30 | `docs/validation/` record and KPI table; presentation. |

## Field test protocol (draft)

1. Gateway and HQ laptop at a fixed point; record its position.
2. Nodes outdoors 10 minutes before the start (GPS cold start). Place them at known points
   50–300 m from the Gateway; record each true position with a phone.
3. Tags: some next to each node, a few between nodes, one carried by a person walking a known
   route. Record each tag's true position.
4. Run at least 60 minutes. Move one node once (US1 step 3) and one tag across areas (US2 step 2).
5. Keep: Gateway USB log, `publish.py` summary, ingestor database export, HA map screenshots,
   the table of true positions.

## Risks

| Risk | Mitigation |
|---|---|
| No BLE beacons in time | Phones (an advertising app) or spare T-Beams as tags (Q1) |
| BLE scan does not fit the wake-up window or costs too much energy | Short scan; measure on the bench Friday |
| GPS takes minutes to get a first fix | Nodes outdoors early; `fix_age_s` makes stale positions visible |
| 433 MHz range shorter than the site | Pick node distances on the bench day; range is a KPI anyway |
| Integration bugs | The Friday bench test exists for this |

## Open questions

| # | Question | Owner | Needed by |
|---|---|---|---|
| Q1 | Which tags: buy BLE beacons (delivery time?), or use phones / spare boards for this test? How many? | Team | Tue 24 |
| Q2 | How is `tag_id` (u32) taken from a beacon: iBeacon major+minor, or the last 4 bytes of the MAC? | Oshri | Wed 25 |
| Q3 | Two nodes hear the same tag: publish both, or only the strongest within one cycle? Proposal: the Gateway publishes each sighting; the map shows the newest. | Yair, Ron | Wed 25 |
| Q4 | Test site, day and who brings what. | Team | Tue 24 |
| Q5 | Does the Edge's wake-up interval give enough tag updates for a walking person? | Oshri | Thu 26 |
