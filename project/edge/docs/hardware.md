# Edge Node hardware, first sensor and firmware framework (Phase A)

**Owner**: Oshri (Edge Node). **Status**: proposal for team agreement.

Phase A items from the team work split that this document answers:
first sensors, battery type, power-management circuit, and the firmware framework decision.

## Reference board

**LilyGO T-Beam Supreme, 433 MHz version**, the board the team already has and that the Mesh
layer's bench test ran on (`../../docs/validation/2026-11-22-phase-b-two-board-bench.md`).

| Part | On the board | Edge use |
|---|---|---|
| MCU | ESP32-S3, 8 MB flash | firmware, deep sleep, RTC timer wake-up |
| Radio | SX1262 LoRa | MeshCore, through the Mesh Comm API only |
| PMU | AXP2101 | battery voltage and charge, switching rails off before sleep |
| Battery | 18650 holder | one Li-ion cell |
| Sensor | BME280 (I²C 0x77) | first sensor, see below |
| GPS | L76K/u-blox module | **off** on edge nodes (power), later maybe for a one-off position (contract OQ-3) |
| Display | SH1106 OLED | **off** in normal operation, on only for bench debugging |

Using this board for the edge node means the "ESP32-S3 + sensor + battery on a breadboard"
step needs no breadboard for the first sensor: all three are on the board. A breadboard is
still needed for an external sensor and for inserting a current meter at the battery.

## First sensor: BME280 (on the board)

- Gives **temperature, humidity and pressure**, sensor types `0x01`, `0x02`, `0x03`, which are
  already in the protocol registry. No contract change is needed.
- Already supported by MeshCore's board variant (`ENV_INCLUDE_BME280`, address 0x77 in
  `firmware/platformio.ini`), with the Adafruit BME280 library already pinned there.
- Read in **forced mode**: one measurement, then the sensor sleeps (about 0.1 µA).
- Limitation: inside the enclosure, next to the board, temperature reads high and humidity is
  slow to follow the outside air. For outdoor accuracy, add an external SHT4x on a cable in a
  later phase (task T038 already names it). The sensor pipeline is written so a second driver
  plugs in without changing the rest.

**To confirm**: that the BME280 is fitted on our boards (an I²C scan should show 0x77).

## Battery and power circuit

- **Battery**: one protected 18650 Li-ion cell, 3000 mAh class. The energy budget assumes
  3000 mAh, of which 85 % is usable ([energy-budget.md](energy-budget.md)).
- **Power management**: the board's **AXP2101** does charging (USB-C), measures battery
  voltage, and switches the supply rails of the GPS, display and sensors. No extra circuit is
  needed for Phase B.
- **Battery voltage** comes from the AXP2101, not from an ADC divider. It fills the frame's
  `battery_mv` and BATTERY_STATUS.
- **Low-battery thresholds** follow the MQTT v0.1 contract and data-model.md: warning below
  3.4 V (`low_batt_mv` = 3400), critical below 3.2 V. Below the warning the node multiplies its
  interval by `low_batt_interval_mult` (FR-004).
- **Solar** (optional, later): a small 5 V panel through a charger into USB-C. Not in the Phase B
  budget.
- **Before deep sleep** the firmware turns off the GPS, the display and any sensor rail through
  the AXP2101, and puts the SX1262 into sleep. Each part left on adds tens of µA to tens of mA
  of sleep current, which decides battery life (energy-budget.md).

## Firmware framework

**Proposal**: **Arduino-ESP32 2.0.x through PlatformIO `espressif32 @ 6.11.0`**, calling
ESP-IDF APIs directly where Arduino has no equivalent (`esp_sleep_*`, `nvs_*`, RTC memory,
`esp_reset_reason`).

- It is what the Mesh layer already builds with (contract OQ-8), because MeshCore builds its
  ESP32-S3 boards on that version. One framework for all roles keeps MeshCore unmodified and
  lets every role share `solaris_protocol` and `solaris_mesh`.
- Pure ESP-IDF would give finer power control but needs MeshCore ported off Arduino. That is
  too much work for the schedule, the same conclusion as research R1.
- Difference from research R1: R1 says Arduino-ESP32 **3.x**. That is not possible while
  MeshCore pins 2.0.x. This proposal agrees with OQ-8, and R1 should be corrected.
- Logic that does not need hardware (sensor pipeline, duty-cycle decisions, config validation)
  is written without Arduino, behind small interfaces, so it runs in the `native` test env on a
  PC (constitution II).

## Open questions

| ID | Owner · date | Finding | Proposed change |
|---|---|---|---|
| E-3 | Oshri · 2026-11-23 | Research R1 picks Arduino-ESP32 3.x, but the project builds with 2.0.x (OQ-8). | Agree on 2.0.x for the Edge role too, and correct R1. |
| E-4 | Oshri · 2026-11-23 | The first sensor is not in any spec. T038 suggests SHT4x as an example. | BME280 on the board for Phase B; SHT4x external sensor later for outdoor accuracy. |
