# Data volume and compression for the cellular and satellite links (Jira SCRUM-30), 2026-11-25

**Owner**: Weaam (Mesh). **Tool**: [`tools/kpi/frame_budget.py`](../../tools/kpi/frame_budget.py) (5 tests). Rerun it
with other numbers of nodes, tags or radio settings; every figure below comes from it.

**Question**: the new system sends data to HQ over cellular and satellite links, where bytes and messages
cost money and satellite messages are small. How much does the system send, and where does compression pay?

## Method

- One simulated day of the Edge's default schedule (data-model.md): a wake-up every 900 s,
  SENSOR_DATA with 3 BME280 values every wake-up, BATTERY_STATUS every 4th. The field test adds LOCATION and
  TAG_REPORT every wake-up (spec 004), with 17 tags per node (50 tags over 3 nodes).
- Frames are built with the exact binary-protocol layout and realistic, slowly changing values. The test
  checks that they decode with the real codec. On-air size is MeshCore's `GRP_DATA` packet (AES-128 blocks,
  MAC, channel hash, path), and airtime is the LoRa formula with MeshCore's 32-symbol preamble.
- Gateway → HQ is compared three ways:
  - the MQTT v0.1 JSON messages the Gateway publishes (one PUBLISH per message, one per tag);
  - the binary frames plus 7 B of receive data (RSSI, SNR, hops, receive time);
  - the same frames batched per 15 min, raw and zlib-compressed. The compression is measured, not estimated.

## Results

### LoRa, per node per day

| Scenario | Bytes | Airtime | Duty cycle |
|---|---:|---:|---:|
| Field test, 433 MHz (SF8, BW 62.5), 17 tags | 19.5 KiB | 187 s | **0.22 %** |
| Same at 918 MHz (SF8, BW 125, at most 12 tags per frame) | 22.5 KiB | 113 s | **0.13 %** |
| 10 nodes × 40 tags, 433 MHz | 34.2 KiB | 291 s | 0.34 % |
| Sensors only (no location, no tags), 433 MHz | 4.5 KiB | 55 s | 0.06 % |

TAG_REPORT is about half of a node's airtime (88 of 187 s in the field test).

### Gateway → HQ, per day

| Scenario | MQTT JSON | Binary frames | Binary, batched + zlib |
|---|---:|---:|---:|
| Field test: 3 nodes × 17 tags | 1,379 KiB (4,762 messages) | 65 KiB (**5 %**) | 39 KiB (**3 %**, 96 messages) |
| 10 nodes × 40 tags | 10,407 KiB (35,707 messages) | 370 KiB (**4 %**) | 193 KiB (**2 %**, 96 messages) |

The JSON row leaves out SENSOR_DATA, which has no MQTT topic in v0.1, so a full JSON uplink would cost even
more. zlib saves 40–48 % of a batch of binary frames. One compressed 15-minute batch is 380–473 B for the
field test, and about 2 KB for 10 nodes × 40 tags.

## Findings

1. **LoRa needs no compression.** Even 10 nodes × 40 tags use 0.34 % of each node's airtime, well under the
   1 % that 917–920 MHz allows (per TTN). On a shared channel the total is what counts: 10 nodes keep it
   busy about 3.4 % of the time, so collisions stay rare but grow with more nodes.
2. **Where the data is translated matters most.** Each heard tag becomes one MQTT JSON message of about
   300 B, against 6 B in a TAG_REPORT. Carrying binary frames over cellular or satellite and translating to
   JSON at HQ costs 20–25 times less than sending JSON from the field.
3. **Batching and zlib save another 40–50 %**, and cut the number of messages from thousands to one per
   window. That matters where the link charges per message.
4. **Satellite message size.** A compressed 15-minute batch is 380–473 B for the field test. If the chosen
   satellite service caps a message lower (Iridium SBD, for example, is commonly cited at 340 B per uplink
   message), use a shorter window or split batches.
5. **Tags are the biggest lever left.** In a deployment where most tags stay put, reporting a tag only when
   it appears, disappears or moves to another node would remove most of TAG_REPORT's volume. That is a
   contract change. The simulation varies every RSSI, so it cannot measure the gain.

## Recommendations

| # | What | Owner | When |
|---|---|---|---|
| R1 | Cellular and satellite carry **binary frames** (+ receive data). HQ translates them to MQTT JSON. This matches Yair's plan of translating once at HQ | Yair, Weaam (SCRUM-31) | with the extended network |
| R2 | **Batch per window and zlib-compress** (raw deflate) where the link charges per message or per byte. Pick the window from the link's message size limit | Yair | with the link choice |
| R3 | **Tag changes only** (appeared / gone / moved): a new TAG_REPORT mode in the binary contract | Oshri, Weaam, Yair | after 30.11 |
| R4 | **No LoRa-side compression**, and keep the frame unchanged end to end. A shorter "HQ header" would save about 5 B per frame, but zlib already removes most of that redundancy, and an unchanged frame keeps a future auth tag valid | – | – |

**Security** is set aside for now. When the 8-byte auth tag comes back, each frame grows by 8 B (about 20 %
of a typical frame), and zlib cannot compress it, because the tag looks random.
