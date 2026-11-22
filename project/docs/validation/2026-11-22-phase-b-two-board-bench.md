# Validation report: Mesh Phase B two-board bench test, 2026-11-22

**Procedure**: "Two-board test (Phase B)" in `../../firmware/README.md`.
**Owner**: Weaam (Mesh).
**Firmware**: `mesh_test_node` and `mesh_test_sink`, version 0.2.0, built from commit `a6dacd8`
(branch `feature/mesh-phase-b`).
**Status**: ✅ The link works. Every frame the node sent after the sink booted arrived with no gaps,
and every battery report got its ACK on the first try. Bench only: no range or relay results yet.

## Setup

| Item | Value |
|---|---|
| Boards | 2 × LilyGO T-Beam Supreme, 433 MHz version (module label `433/470MHz`, SX1262) |
| Antennas | Stock LilyGO antennas on the LoRa connector |
| Placement | Same desk, under 1 m apart, indoors |
| Radio | 433.875 MHz, BW 62.5 kHz, SF8, CR 4/5, TX 10 dBm |
| Transport | MeshCore `GRP_DATA` (data-type `0xFF53`) on the Phase B test channel, flood, no repeater |
| Node | `e190d5d7`: HEARTBEAT every 30 s, BATTERY_STATUS every 60 s with ACK, NETWORK_STATUS every 300 s, intervals +0–10 % |
| Sink | `a1be79d8`: Gateway role, ACKs every frame that asks for one |

## Result

Counters as shown on the OLEDs. They count from each board's own boot. Photo:
[`img/2026-11-22-phase-b-bench-oled.jpg`](img/2026-11-22-phase-b-bench-oled.jpg).

| Counter | Node `e190d5d7` | Sink `a1be79d8` | Meaning |
|---|---|---|---|
| `tx` | 190 | 36 | Frames sent, not counting retries. The sink's 36 are its ACKs |
| `ok` | 36 | 0 | Sends confirmed by an ACK |
| `fail` | 23 | 0 | Sends with no ACK after 1 try + 3 retries |
| `rx` | 0 | 113 | Frames delivered to the application (ACKs are not counted) |
| `miss` | 0 | 0 | Gaps in `seq` (Gateway side only) |
| `dup` | 0 | 0 | Duplicates and retries of frames already received |
| RSSI / SNR | −12 dBm / 11.8 dB | −8 dBm / 14.0 dB | Last frame received |
| hops | 0 | 0 | Direct link, as expected without a repeater |

What this shows:
- **No loss on the bench.** The sink received 113 frames with no `seq` gap (`miss 0`).
- **The ACK path works.** The sink sent 36 ACKs and the node counted 36 confirmed sends. The sink saw no
  retry (`dup 0`), so every battery report arrived on the first try.
- **Contract frames go over the air.** The 22-byte header, the bodies, the replay window and ACK
  matching work between two boards, not only in the native tests.
- **The radio settings work on the 433 MHz boards** with MeshCore built as a library.

## Open item: the node's 23 failed sends

These are most likely from the time the node ran before the sink was on. The timing is consistent with
that:
- the node made 36 + 23 = 59 battery reports, about 62 minutes at one report every ~63 s;
- the sink ACKed 36 of them, about 38 minutes;
- the gap is about 24 minutes, which is 23 reports;
- the sink's serial monitor had been open for about 36 minutes when the photo was taken.

**Not yet confirmed.** To confirm, reset the node while the sink is running, leave both for at least
10 minutes, and check that `fail` stays 0. Then save the `status` JSON line from both boards.

## Not covered

- Range. The boards were side by side, and −8 dBm is far stronger than a real link.
- Multi-hop through a relay (quickstart V3, needs a third board).
- Long runs. The 24 h PDR target (SC-001) is measured in V3.
- Raw logs. Only the OLED counters were recorded. Constitution VI asks for raw data on HIL runs,
  so the next run keeps the serial output.
