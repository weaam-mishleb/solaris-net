# Edge Node energy budget and battery-life target (Phases A and F)

**Owner**: Oshri (Edge Node). **Participant**: Weaam (Mesh).
**Status**: proposal for team agreement. Closes open decision "battery lifetime and energy
budget" (spec OD-3) once agreed.
**KPI**: daily energy (mWh/day) and estimated battery life (constitution VIII).

All currents here are **estimates from datasheets**. They set the budget that Phase B has to
meet. The real numbers come from measuring a board (task T051), and then this document and
`../tools/energy_budget.py` are updated with them. How to measure, and how the KPI is computed
from a node's log: [measurement-plan.md](measurement-plan.md).

## Proposed target

| Item | Value |
|---|---|
| Battery life | **≥ 12 months** at a 15-minute reporting interval, no solar (spec SC-006 working target) |
| Battery | one 18650 Li-ion cell, 3000 mAh, 3.7 V nominal ([hardware.md](hardware.md)) |
| Usable energy | 3000 mAh × 3.7 V × 0.85 usable × 0.90 converter = **8.49 Wh** |
| **Energy budget** | **≤ 23 mWh/day** (8.49 Wh / 365 days) |

The model below shows this target is reachable **only if** both of these hold. They become
the Phase B acceptance criteria for the Edge firmware:

1. **Board deep-sleep current ≤ 150 µA**, measured at the battery. The ESP32-S3 alone sleeps
   at about 8 µA, but the T-Beam Supreme also has a PMU, GPS, OLED and sensors. Each one has to
   be switched off before sleeping.
2. **Awake time ≤ ~2.3 s per wake-up**, which means an RX window around 1.5 s (the
   `rx_window_ms` default in data-model.md).

## Model

Regenerate with `python edge/tools/energy_budget.py` (from `project/`).

Radio settings are the team's Phase B settings (433.875 MHz, SF8, BW 62.5 kHz, CR 4/5, 16
preamble symbols, CRC on). One routine wake-up sends one SENSOR_DATA with the 3 BME280 readings:
41-byte Solaris frame → 53 bytes on air as MeshCore `GRP_DATA` → **402 ms airtime**.

### One wake-up, RX window 1.5 s

| Phase | Time (s) | Current (mA) | Charge (mAs) | Source |
|---|---:|---:|---:|---|
| Boot + init (Arduino, radio, MeshCore) | 0.30 | 45 | 13.5 | estimate |
| Read BME280 (forced mode) | 0.05 | 45 | 2.2 | estimate |
| Transmit SENSOR_DATA | 0.40 | 90 | 36.2 | computed airtime |
| RX window (ACK / commands) | 1.50 | 51 | 76.5 | data-model default |
| **Total** | **2.25** | | **128.5** | = 0.118 mWh |

### mWh/day and battery life, RX window 1.5 s

| Interval | sleep 20 µA | sleep 150 µA | sleep 500 µA |
|---|---:|---:|---:|
| 5 min | 35.5 mWh/day · 7.9 mo | 45.7 mWh/day · 6.1 mo | 73.2 mWh/day · 3.8 mo |
| 15 min | 12.9 mWh/day · 21.7 mo ✅ | 23.2 mWh/day · 12.1 mo ✅ | 50.8 mWh/day · 5.5 mo |
| 30 min | 7.2 mWh/day · 38.6 mo ✅ | 17.5 mWh/day · 15.9 mo ✅ | 45.2 mWh/day · 6.2 mo |

### mWh/day and battery life, RX window 4 s

| Interval | sleep 20 µA | sleep 150 µA | sleep 500 µA |
|---|---:|---:|---:|
| 5 min | 69.1 mWh/day · 4.0 mo | 79.3 mWh/day · 3.5 mo | 106.5 mWh/day · 2.6 mo |
| 15 min | 24.1 mWh/day · 11.6 mo | 34.3 mWh/day · 8.1 mo | 61.9 mWh/day · 4.5 mo |
| 30 min | 12.8 mWh/day · 21.8 mo ✅ | 23.1 mWh/day · 12.1 mo ✅ | 50.8 mWh/day · 5.5 mo |

✅ = meets the 12-month target. Sleep scenarios: 20 µA is research R12's target, 150 µA is a
likely board with everything switched off, 500 µA is a board with something left on.

## What the model says

- **The RX window costs more than the transmission.** At 1.5 s it is 60 % of a wake-up's
  charge, because the ESP32-S3 stays awake while the radio listens. Ways to reduce it, to try
  in Phase B: put the MCU in light sleep while the radio listens and wake it on the radio's
  interrupt, or end the window early when the gateway's ACK arrives.
- **Sleep current decides the result at 15 minutes and longer.** Going from 150 µA to 500 µA
  more than halves battery life. Measuring the board's sleep current is the first Phase B
  measurement.
- **Research R12 underestimated the airtime.** It used 150 ms for one transmission. With SF8 and
  BW 62.5 kHz it is about 400 ms. R12's 5.5 mWh/day becomes about 13 mWh/day in the best case.
  R12 should be corrected after this proposal is agreed.
- **Low-battery mode works.** With `low_batt_interval_mult` = 4 (15 → 60 min), consumption at
  150 µA sleep drops from 23 to about 15 mWh/day, which stretches the last weeks of a cell.

## Phase F: GPS and BLE tags (spec 004)

The field test adds two consumers the Phase A budget did not have: a **BLE scan** on every wake-up
(the ESP32-S3's own radio, about 95 mA while it listens) and the **GPS** (about 25 mA while on).
Same model and estimates, sleep 150 µA, RX window 1.5 s. LOCATION is 402 ms on air; a TAG_REPORT
with 17 tags (50 tags over 3 nodes) 894 ms, with 22 tags 1 058 ms.

### One field-test wake-up (scan 3 s, 17 tags, LOCATION)

| Phase | Time (s) | Current (mA) | Charge (mAs) | Source |
|---|---:|---:|---:|---|
| Boot + init (Arduino, radio, MeshCore) | 0.30 | 45 | 13.5 | estimate |
| Read BME280 (forced mode) | 0.05 | 45 | 2.2 | estimate |
| BLE scan (GPS read at the same time) | 3.00 | 95 | 285.0 | estimate |
| Transmit SENSOR_DATA | 0.40 | 90 | 36.2 | computed airtime |
| Transmit LOCATION | 0.40 | 90 | 36.2 | computed airtime |
| Transmit TAG_REPORT (17 tags) | 0.89 | 90 | 80.5 | computed airtime |
| RX window (ACK / commands) | 1.50 | 51 | 76.5 | data-model default |
| **Total** | **6.55** | | **530.1** | = 0.486 mWh (4× a Phase B wake-up) |

### mWh/day and battery life

| Scenario | Wake-ups | GPS (avg mA) | mWh/day | Battery life | Budget (23 mWh/day) |
|---|---:|---:|---:|---:|---|
| Phase B node (no GPS, no BLE) | 96/day | 0.00 | 23.2 | 12.1 months | ✅ |
| **Field test** (spec 004): every 60 s, scan 3 s, GPS always on | 1440/day | 25.00 | 2690.4 | 3.2 days | × 115.6 |
| Field test, GPS refreshed hourly (nodes that do not move) | 1440/day | 0.21 | 726.9 | 11.7 days | × 31.2 |
| Deployment with tags: every 15 min, scan 3 s, GPS daily | 96/day | 0.01 | 59.1 | 4.7 months | × 2.5 |
| Deployment with tags: every 5 min, scan 3 s, GPS daily | 288/day | 0.01 | 152.3 | 55.8 days | × 6.5 |
| Deployment with tags: every 15 min, scan 1 s, GPS daily | 96/day | 0.01 | 42.4 | 6.6 months | × 1.8 |

"GPS daily" / "hourly": switched on until a warm fix (~30 s), then off (`EDGE_GPS_REFRESH_S`).

### What Phase F says

- **The field-test settings are for a test, not a deployment.** 2.7 Wh/day empties a full cell in
  about 3 days. That is fine for a field test of a few hours (spec 004), and the nodes can also run
  from a USB power bank.
- **The GPS always on costs 2 Wh/day**, 75 % of the field-test total. Nodes are installed and stay
  put, so in a deployment the GPS needs one fix a day at most (`EDGE_GPS_REFRESH_S=86400`).
- **Tracking tags and a 12-month battery do not fit together on one 18650** with the current
  design. Even at 15 minutes, a 3 s scan alone is 2.5× the budget. Options, to decide after the
  field test with measured currents:
  1. a shorter scan (1 s catches beacons that advertise every 100–300 ms): 1.8×;
  2. scanning on every Nth wake-up only;
  3. a bigger battery or a small solar panel (hardware.md: 5 V panel into USB-C), which removes the
     limit entirely for outdoor nodes;
  4. a lower target than 12 months for nodes that track tags.
- **The KPI is measured, not only modelled**: `energy_budget.py --log` computes mWh/day from each
  wake-up's real `awake_ms`, `radio_ms` and `ble.scan_ms` in the node's log, with the measured
  currents (measurement-plan.md).

## Open questions

Recorded under constitution I. The code follows the current contracts until each one is agreed.

| ID | Owner · date | Finding | Proposed change |
|---|---|---|---|
| E-1 | Oshri · 2026-11-23 | **RX window vs ACK round trip.** The default `rx_window_ms` of 1.5 s fits a direct link (uplink ~0.4 s + ACK ~0.35 s), but not a path through a relay: each hop adds about 0.4 s of airtime plus MeshCore's random retransmit delay, in each direction. A sleeping node then misses its ACK and any command attached to it (OD-5). | Keep 1.5 s as the default for direct links. Measure the round trip through one relay in Phase C, and set the default from that measurement. Also try ending the window as soon as the ACK arrives, so a longer maximum costs energy only when the gateway is slow. Reviewers: Oshri, Weaam, Yair. |
| E-2 | Oshri · 2026-11-23 | **R12 airtime** is 150 ms, while the team's radio settings give about 400 ms per frame. | Update R12 with this model's numbers. |
| E-7 | Oshri · 2026-11-25 | **Tags vs battery life.** With a BLE scan on every wake-up, no 15-minute scenario meets 23 mWh/day on one 18650 (Phase F table). | After the field test, with measured currents, pick one: shorter or less frequent scans, solar, or a separate battery target for tag-tracking nodes. Reviewers: Oshri, Weaam, Yair, Ron. |
