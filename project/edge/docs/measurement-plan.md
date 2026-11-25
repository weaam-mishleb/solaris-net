# Edge Node energy measurement and validation plan (stages B and F)

**Owner**: Oshri (Edge Node). **Tasks**: team work split, stage B "measure deep-sleep and transmit
current", stage F "measure daily energy and estimate battery life"; spec 001 T051; spec 004 KPI
"node energy with BLE scan".
**KPI**: daily energy (mWh/day) and estimated battery life (constitution VIII).
**Status**: plan. The results go in a validation report in `../../docs/validation/` (name below),
with the raw logs, and the measured currents go into `../tools/energy_budget.py`.

## What we measure

| # | What | Pass (energy-budget.md) | How |
|---|---|---|---|
| M1 | Deep-sleep current of the whole board, at the battery | ≤ 150 µA | multimeter, µA range |
| M2 | Awake current: boot, sensor read, RX window | recorded (model: 45–51 mA) | multimeter, mA range, or USB power meter |
| M3 | Current during TX (10 dBm) | recorded (model: 90 mA) | same, during `radio_ms` |
| M4 | Current during the BLE scan | recorded (model: 95 mA) | same, during `ble.scan_ms` |
| M5 | GPS current (rail on, tracking) | recorded (model: 25 mA) | difference GPS on / off while asleep |
| M6 | Time awake per wake-up | ≤ 2.3 s without GPS/BLE | the firmware's own `awake_ms`, from the log |
| M7 | **mWh/day and battery life** (the KPI) | ≥ 12 months for the 15-min node | `energy_budget.py --log`, with M1–M5 |
| M8 | Battery voltage over a long run | drop consistent with M7 | `battery.mv` in the log, ≥ 24 h |

M6 and M7 come from the node's log, so they can be done on any run. M1–M5 need a meter in series
with the battery.

## Equipment

- A multimeter with a µA range (the 150 µA target needs 1 µA resolution) and a mA range. A meter's
  µA range has a high burden voltage: the board can brown out when it wakes. **Measure sleep on
  the µA range, then switch to mA before the next wake-up**, or short the meter during wake-ups.
- Better if available: a USB/DC power profiler (Nordic PPK2, Joulescope, or an INA219 board on a
  second microcontroller) that logs current over time; then M1–M5 come from one trace.
- A battery-holder adapter or a cut lead, so the meter goes between the 18650 and the board's
  holder. USB must be **unplugged**: with USB in, the node stays awake (bench mode) and the PMU charges.
- Laptop with `pio device monitor` for the log, a phone for timing.

## Procedure

1. **Firmware and settings.** Flash `edge` (firmware README). For the 15-minute node, keep the
   defaults. For the field-test node, use the spec 004 settings: GPS on, BLE scan 3 s, interval
   60 s (`edge/docs/field-test.md`). Write down the firmware version from the `boot` line.
2. **Two passes.** The times and the currents are measured separately, because with USB plugged in
   the board runs from USB and charges the battery, so the meter at the battery reads nothing useful.
   - *Log pass* (USB in): build with `-D EDGE_SLEEP_ON_USB=1`, so the node really deep sleeps and
     the log still shows each wake-up (`awake_ms`, `radio_ms`, `ble.scan_ms`). The times do not
     depend on where the power comes from. Save the log (`pio device monitor > edge-usb.log`).
   - *Current pass* (USB out, battery through the meter): steps 3 and 4.
3. **M1 sleep.** Battery through the meter, USB out. After the `sleep` line, wait 10 s, read the
   µA value for 30 s, write down min / typical / max. Repeat with GPS on and GPS off
   (`EDGE_GPS=0`): the difference is M5.
4. **M2–M4 awake.** mA range. Watch a full wake-up; with a plain meter, film the display with a
   phone and read the steady values in each part (boot, scan, TX, RX window). With a profiler, save
   the trace.
5. **M6 awake time.** From the log: `awake_ms`, `radio_ms`, `ble.scan_ms` of each wake-up. At least
   20 wake-ups.
6. **M7 the KPI.** From `project/`:

   ```bash
   python edge/tools/energy_budget.py --log edge-usb.log --interval-s 900 \
       --sleep-ua <M1> --active-ma <M2> --scan-ma <M4> --gps-ma <M5>
   ```

   It prints mWh/day (wake-ups, sleep, GPS) and battery life. Do it for both configurations: the
   15-minute node and the field-test node.
7. **M8 long run.** Full battery, the node on its own for ≥ 24 h (ideally a few days), log
   `battery.mv`. The voltage drop should fit the computed mWh/day (a 3000 mAh cell drops roughly
   linearly between 4.0 and 3.6 V).

## Report

`../../docs/validation/2026-11-2x-edge-energy.md`, in the format of the other validation reports:

- Setup: board, firmware version, battery, meter, settings.
- Table M1–M8: measured value, target, pass / fail.
- The `energy_budget.py --log` output for each configuration.
- The model's estimates replaced by the measured currents (update the constants at the top of
  `energy_budget.py` and the tables in energy-budget.md), and what changed.
- Raw data: the USB logs (`raw/…jsonl`), meter photos or profiler traces.

## What to do if a target is missed

| Finding | First thing to try |
|---|---|
| Sleep current > 150 µA | Check each rail is off (GPS, OLED on ALDO1, SD); the SX1262 in sleep; GPS rail on only if `EDGE_GPS_REFRESH_S` asks for it |
| Awake time > 2.3 s without BLE | Look at `radio_ms`: the RX window ends 1.5 s after the last frame left. End it early when the ACK arrives (energy-budget.md E-1) |
| BLE scan dominates | Shorter scan (1 s), or scan every N wake-ups (energy-budget.md, Phase F table) |
| GPS dominates | `EDGE_GPS_REFRESH_S` > 0 for nodes that do not move |
