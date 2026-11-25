# Edge Node enclosure (stages C–E)

**Owner**: Oshri (Edge Node). **Status**: design proposal, not built yet. **Task**: team work split,
stages C–E, "a waterproof enclosure for the node, with easy access to change the battery"; spec 001
T102 (deployment notes).

## Requirements

| # | Requirement | Why |
|---|---|---|
| R1 | Rain and dust proof: **IP65** or better, closed | Outdoors all year |
| R2 | Battery change in under 2 minutes with a screwdriver at most, no unsoldering | Battery life target is 12 months (energy-budget.md); someone will change it in the field |
| R3 | The 433 MHz antenna **outside** the box, on a bulkhead connector | A sealed box with the antenna inside loses range; the radio must never transmit without an antenna |
| R4 | The GPS antenna facing up, under plastic only (no metal above it) | GPS needs sky view (spec 004) |
| R5 | BLE through the wall: plastic, not metal | BLE tags are heard by the ESP32's own antenna (spec 004) |
| R6 | The BME280 measures outside air: a vent that lets air and humidity through but not water | Inside a closed box temperature reads high and humidity lags (hardware.md) |
| R7 | USB-C reachable for charging and flashing, sealed when not in use | Bench mode and firmware updates |
| R8 | No condensation on the board | Day/night temperature swings in a closed box |
| R9 | Mounts on a pole or wall, antenna vertical | Range |

## Design

```
            433 MHz antenna (vertical)
                    │
        ┌───────────┴──────────────┐  ← lid: clear or grey polycarbonate, 4 captive screws,
        │  [SMA bulkhead]           │    silicone gasket. GPS patch of the board faces the lid.
        │                           │
        │   T-Beam Supreme on       │
        │   standoffs, on a plate   │
        │   ┌─────────────────┐     │
        │   │ 18650 in holder │     │  ← battery stays in the board's own holder: open the lid,
        │   └─────────────────┘     │    swap the cell, close. No cables to unplug.
        │  [silica gel bag]         │
        │                           │
        └──[M12 vent]──[gland]──────┘  ← bottom: membrane vent (air + humidity, no water) and a
                          │               cable gland, blanked, for a solar cable later
                     (bottom side, away from rain)
```

- **Box**: an off-the-shelf polycarbonate or ABS junction box, IP65/IP67, around 120 × 80 × 60 mm
  inside, lid with a gasket and captive screws. Polycarbonate keeps its strength in the sun better
  than ABS. Measure our board with its battery before buying: it has to fit with the SMA pigtail.
- **Antenna (R3)**: a short u.FL/IPEX → SMA bulkhead pigtail on the top or side wall, with its O-ring
  outside. The board's stock antenna screws onto the bulkhead. **Fit the antenna before powering the
  board**: transmitting without one can damage the SX1262 (firmware README).
- **Battery (R2)**: the cell stays in the board's 18650 holder, so changing it is: 4 lid screws,
  swap the cell, close. A protected cell with a button top does not fit every holder: check ours.
- **Air for the BME280 (R6)**: a screw-in membrane vent (ePTFE, M12) in the bottom wall, next to the
  sensor. It also lets the box breathe, which reduces condensation (R8). For accurate outdoor
  temperature the better fix is the external SHT4x in a small radiation shield on a short cable
  (hardware.md E-4); the vent is enough for the field test.
- **USB-C (R7)**: no hole by default. Charging and flashing are done with the lid open. If the node
  gets a solar panel, its cable comes in through the cable gland (IP68 gland, PG7 or M12).
- **Condensation (R8)**: a silica gel bag inside, changed with the battery.
- **Mounting (R9)**: the box's own mounting holes, or a pole-mount bracket with hose clamps. Box
  vertical, antenna up, vent and gland on the bottom.
- **Colour**: light grey or white, out of direct sun if possible. A dark box in the sun gets hot,
  which hurts the Li-ion cell and the temperature reading.

## Parts list

| Part | Qty | Notes |
|---|---|---|
| Junction box, polycarbonate, IP65/67, ~120×80×60 mm inside, gasket, captive screws | 1 | Clear lid helps GPS check and lets you see the board's LED |
| u.FL/IPEX → SMA female bulkhead pigtail, 10–15 cm, with O-ring | 1 | Check the board's antenna connector type |
| Membrane vent, screw-in, M12, IP67/68 | 1 | |
| Cable gland PG7 or M12, IP68, with blank plug | 1 | For solar later |
| Nylon standoffs M3 + mounting plate | 1 set | Board off the box floor |
| Silica gel bag, 5–10 g | 1 | Change with the battery |
| 18650 Li-ion cell, protected, 3000 mAh class | 1 | The energy budget assumes 3000 mAh (energy-budget.md) |
| Pole bracket or hose clamps | 1 | |

## Checks before field use

| # | Check | How | Pass |
|---|---|---|---|
| E1 | Fit | Board, battery, pigtail inside, lid closes without pressing on anything | yes |
| E2 | Water | Lid closed, board replaced by a dry paper towel. Spray from a garden hose from all sides for 3 min, wait 10 min, open | towel dry |
| E3 | Radio through the box | Same place, node in and out of the box, 20 frames each, `mesh_test_sink` RSSI | in-box RSSI within 3 dB |
| E4 | GPS through the lid | Closed box outdoors, `wake` line | `fix_now` within 5 min of a cold start |
| E5 | BLE through the wall | A tag 5 m away, node in the closed box | the tag in `"ble":{"tags":1}` |
| E6 | Battery change | Time it, with the box mounted | < 2 min |
| E7 | Temperature in the sun | BME280 in the box vs a thermometer in the shade, sunny noon | difference recorded (expect several °C) |

Results go in `../../docs/validation/` with the field-test record.

## Open questions

| ID | Owner · date | Question | Proposal |
|---|---|---|---|
| E-5 | Oshri · 2026-11-25 | Clear lid or grey? | Clear for the field test (see the LED and GPS orientation), grey or white for a long deployment (sun, UV) |
| E-6 | Oshri · 2026-11-25 | External SHT4x now or later? | Later. The field test (spec 004) is about location; temperature is out of scope there |
