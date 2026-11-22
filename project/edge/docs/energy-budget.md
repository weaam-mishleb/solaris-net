# Edge Node energy budget and battery-life target (Phase A)

**Owner**: Oshri (Edge Node). **Participant**: Weaam (Mesh).
**Status**: proposal for team agreement. Closes open decision "battery lifetime and energy
budget" (spec OD-3) once agreed.
**KPI**: daily energy (mWh/day) and estimated battery life (constitution VIII).

All currents here are **estimates from datasheets**. They set the budget that Phase B has to
meet. The real numbers come from measuring a board (task T051), and then this document and
`../tools/energy_budget.py` are updated with them.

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

## Open questions

Recorded under constitution I. The code follows the current contracts until each one is agreed.

| ID | Owner · date | Finding | Proposed change |
|---|---|---|---|
| E-1 | Oshri · 2026-11-23 | **RX window vs ACK round trip.** The default `rx_window_ms` of 1.5 s fits a direct link (uplink ~0.4 s + ACK ~0.35 s), but not a path through a relay: each hop adds about 0.4 s of airtime plus MeshCore's random retransmit delay, in each direction. A sleeping node then misses its ACK and any command attached to it (OD-5). | Keep 1.5 s as the default for direct links. Measure the round trip through one relay in Phase C, and set the default from that measurement. Also try ending the window as soon as the ACK arrives, so a longer maximum costs energy only when the gateway is slow. Reviewers: Oshri, Weaam, Yair. |
| E-2 | Oshri · 2026-11-23 | **R12 airtime** is 150 ms, while the team's radio settings give about 400 ms per frame. | Update R12 with this model's numbers. |
