# Mesh simulation: the field test before the field (Jira SCRUM-29, Mesh part), 2026-11-25

**Owner**: Weaam (Mesh). **Tool**: [`tools/mesh_sim/`](../../tools/mesh_sim/) (18 tests in
[`tools/tests/test_mesh_sim.py`](../../tools/tests/test_mesh_sim.py), run in CI). How to run it:
[`tools/README.md`](../../tools/README.md#mesh-simulation-mesh_sim).

**Question**: the course asks for a simulation of the system. What does the radio side (BLE tags,
sensor nodes, LoRa mesh, relays, the Gateway board) deliver in the field test's layout, how far does it
reach at 433 and at 917–920 MHz, and does its output run through the rest of the system unchanged?

## What is simulated

| Part | Model |
|---|---|
| BLE tags | 50 tags, spread evenly over the sensor nodes, wandering within 40 m of their node at walking pace. Now and then (0.3 times an hour each) a tag walks over to another node and stays there (spec 004 US2) |
| BLE scan | Log-distance path loss (−59 dBm at 1 m, exponent 2, 4 dB shadowing). A node hears a tag at −95 dBm or more |
| Sensor node | Wakes up every 60 s and sends DEVICE_STATUS (at boot), LOCATION, TAG_REPORT (split at the frame limit) and BATTERY_STATUS (every 4th), built and checked with the real codec, with its own epoch and seq |
| LoRa link | Log-distance path loss (exponent 3.6, 7 dB shadowing per transmission), the receiver's noise floor (kTB + 6 dB) and the SNR the spreading factor needs (−10 dB at SF8) |
| Mesh | MeshCore flood: every relay that hears a frame repeats it once, up to 6 hops. The Gateway keeps the first copy and its hop count |
| Gateway board | One `rx` JSON line per frame it accepts, the same line `mesh_test_sink` prints over USB |

Not simulated: collisions between frames (the data-volume analysis puts the channel at 0.1–0.3 % busy
per node), ACK retries, and the Gateway → HQ links. The radio numbers are first guesses, to be fitted to
the field test (see Calibration).

## End to end

The simulated USB log goes through the team's real software unchanged:

| Step | Result on the field-test scenario (1 hour, 408 frames) |
|---|---|
| Our codec (`encode` / `decode`) | every frame encodes and decodes back to itself, none above 165 B |
| Yair's Gateway, `publish.py --sink-log … --dry-run` (feature/gateway-serial) | 408 frames read, **0 bad frames, 0 contract violations**. 45 BATTERY_STATUS published as MQTT v0.1 `battery`. LOCATION and TAG_REPORT are skipped: the Gateway does not translate them yet |
| Our `link_report.py` (feature/kpi-link-report) | delivery, RSSI, SNR, hops and latency per node, as it will report the field test |

## Results

### Field-test layout (scenario.example.json)

Gateway at the origin; nodes at 155 m, 383 m and 966 m; one relay at 550 m, between the Gateway and the
far node.

| | 433 MHz, SF8, BW 62.5, 10 dBm | 918.5 MHz, SF8, BW 125, 16 dBm, 12 tags per frame |
|---|---:|---:|
| node-1, 155 m | 100 % | 100 % |
| node-2, 383 m | 100 % | 100 % |
| node-3, 966 m, with the relay | **100 %** (25 of 136 frames through the relay) | **96 %** (47 of 171 through the relay) |
| node-3, 966 m, no relay | 88 % | 69 % |

Tags, 433 MHz:

- A node hears 15 tags per scan on average. TAG_REPORT carries at most 20, so it never needs a second
  frame at 433 MHz. At 918 MHz the 12-tag limit (400 ms dwell time) splits most of them in two
  (150 of 180 wake-ups).
- 94 % of the tags parked near a node are heard on every scan. A real 5 s scan hears several
  advertisements per tag, so the field figure should be higher.
- The system places a tag at the position of the node that heard it. The error is 28 m (median) and
  39 m (95th percentile), set by the BLE range, not by GPS.
- 12 tags were reported by a second node during the hour, the "tag moved" case HQ has to show.

### Range (scenario.range.json, one node every 250 m)

Frames delivered, 226 per distance:

| Distance | 433 MHz, 10 dBm | 918.5 MHz, 16 dBm | 918.5 MHz, 10 dBm |
|---:|---:|---:|---:|
| 250 m | 100 % | 100 % | 99 % |
| 500 m | 100 % | 97 % | 88 % |
| 750 m | 96 % | 85 % | 62 % |
| 1000 m | 82 % | 70 % | 34 % |
| 1250 m | 67 % | 57 % | 14 % |
| 1500 m | 54 % | 36 % | 8 % |
| 2000 m | 22 % | 13 % | 3 % |
| **Range KPI (≥ 90 %)** | **about 850 m** | **about 650 m** | **about 450 m** |

At 918.5 MHz the path loss is 6.5 dB higher and BW 125 adds 3 dB of noise. 16 dBm (the AS923 limit per
TTN) wins back 6 of those 9.5 dB, so one hop reaches about 80 % as far as at 433 MHz.

## Findings

1. **The simulated output runs through the real Gateway with no change.** The USB line format, the codec
   and the MQTT v0.1 battery translation all agree. The simulator is a test input for the Gateway and
   for HQ before any board is in the field.
2. **LOCATION and TAG_REPORT stop at the Gateway.** The Gateway has no translation for them yet. Ron's
   contract for tag locations (PR #24, `solaris/tags/<tag_id>/location`) and our LOCATION/TAG_REPORT
   frames (SCRUM-24) are both waiting for review. Once they are merged, the Gateway needs its
   translation (Yair), and this simulator can feed it 50 moving tags.
3. **The relay makes the far node pass the 90 % KPI.** Without it, node-3 at 966 m gets 88 % at
   433 MHz and 69 % at 918 MHz. Place the relay between the Gateway and the farthest node, in the open.
4. **917–920 MHz costs about 20 % of the range per hop, even at 16 dBm.** The final system (SCRUM-32)
   should plan one more relay, or the Gateway antenna higher, rather than a slower spreading factor,
   which the 400 ms dwell time does not allow for full TAG_REPORTs.
5. **The radio numbers are guesses until the field test.** The path-loss exponent moves the range a lot
   (3.3 gives about 3 km, 3.6 about 1.5 km at the mean). The relative results (relay, 433 vs 918) hold
   better than the absolute metres.

## Calibration after the field test

The field test's range walk gives the RSSI per distance. Fit the model to it and rerun:

```bash
python3 tools/kpi/link_report.py usb.jsonl --points points.csv --csv link.csv
python3 tools/mesh_sim/calibrate.py link.csv
python3 tools/mesh_sim/sim.py tools/mesh_sim/scenario.range.json --set radio.path_loss_exponent=… --set radio.shadowing_db=…
```

`calibrate.py` fits only the exponent (tx power and the 1 m loss come from the settings) and gives the
points' spread as `shadowing_db`.

## Next

| # | What | Owner |
|---|---|---|
| N1 | Calibrate with the field-test log (28–29.11) and update the range table for the presentation | Weaam |
| N2 | Gateway translation of LOCATION and TAG_REPORT, tested on `sim-sink.jsonl` | Yair, after PR #24 and SCRUM-24 |
| N3 | Ron's ingestor and Home Assistant on the simulated tags, through the Gateway (full chain without boards) | Ron, Yair |
