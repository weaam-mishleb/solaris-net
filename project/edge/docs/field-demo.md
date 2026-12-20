# Edge field demo build (`edge_demo`)

**Owner**: Oshri (Edge Node). **For**: the field demonstration to the lecturer: range, tags, and every
on-board sensor sending data.

The **same Edge firmware** with two build flags, not a separate program. Everything else (duty
cycle, GPS, BLE tags, alerts, faults, commands) works as in `edge`. To go back to the normal node,
flash `edge`.

| | `edge` (deployment) | `edge_demo` |
|---|---|---|
| Wake-up | every `report_interval_s` (15 min) | **every 120 s** (`EDGE_INTERVAL_S=120`; 30 s with `edge_demo_sf8`), whatever the stored configuration says |
| Sensors | BME280 | **every on-board sensor** (`EDGE_ALL_SENSORS=1`, table below) |
| SENSOR_DATA | 3 records, 0.40 s on air | 20 records, 0.98 s on air |

## Flash

From `project/firmware`, one board at a time, **antenna on first**:

```bash
pio run -e edge_demo -t upload
pio device monitor -e edge_demo
```

The `boot` line shows `"all_sensors":true,"interval_s":120`. Another interval:
`-D EDGE_INTERVAL_S=180` in `platformio.local.ini` (see below for why).

## What changed after the field tests of 29.11 and 30.11 (firmware 0.7.0)

The tests showed four Edge problems (results: `docs/field-test/findings-2026-11-30/`, Jira label
`field-test-30-11`). What the logs say, and what this firmware does about each:

| Jira | Seen in the field | What the logs show | Fix |
|---|---|---|---|
| SCRUM-40 | Nodes restarted and went silent | ERROR 33 = `E_HW_FAULT`. **Detail 4 = the node came back from a crash or watchdog reset** (c8f12a14 on 29.11, 631fb25d on 30.11). Detail 2 = the IMU missing (SCRUM-41). Other restarts were power-on resets (`reset_reason` 1, no crash): the cell lost contact while a node was carried | Loop-task stack 8 → 16 KB: MeshCore's packet handling and crypto run deep inside the wake-up, and an overflow is the most likely crash. The `wake` line now shows `stack_free` and `heap_min`. After a crash the `boot` line says where it happened: `"crash_in":"rx"` (or `sensors`, `locate`, `tx`, `sleep`, `bench`). DEVICE_STATUS, which carries the reset reason, now asks for an ACK so it is not lost |
| SCRUM-41 | IMU (ids 20–27) always null | WHO_AM_I never answered, on every board; the magnetometer (ALDO2) did | MeshCore and LilyGO keep every PMU rail on, BLDO2 included, and this firmware switched BLDO2 off. The demo build now keeps ALDO1, ALDO2, BLDO1 and BLDO2 on for the whole wake-up. The driver also tries SPI mode 0, SPI mode 3, and I2C 0x6B/0x6A, and `sensors` prints what each attempt read |
| SCRUM-42 | 17–23 min to the first GPS fix | A cold start on every power-up | (1) The GPS was switched off by every reboot; now it is switched on first thing at boot and never off by a reboot. (2) The PMU's backup charging for the GPS (VBACKUP), which MeshCore turns off, is on again: with a charged backup the receiver keeps its orbit data through a power cut. (3) GPS + BeiDou + GLONASS (`$PCAS04,7`). The `wake` line shows `ttff_s`, seconds from switch-on to the first fix |
| SCRUM-43 | Tag 1 not heard at the start of stage 4 | Heard later at −47…−60 dBm, so not range. The firmware has no UUID filter by default (it even reported other people's beacons), so not the filter either: the phone was not advertising | Phone settings below. The BLE scan is 5 s in the demo build (was 3 s), and the `wake` line lists the tags heard: `"heard":["00000001:-51",...]` |
| SCRUM-37 | (917–920 MHz plan) | SENSOR_DATA with 20 readings is 521 ms at SF8/125, over the 400 ms dwell limit | `EDGE_MAX_SENSORS_PER_FRAME=10` sends the readings in frames of 10 |

### Before the next field test (per board, 10 minutes)

1. Flash `edge_demo` from main. Leave the board **on battery for a few hours before the test** (or
   overnight on USB): this charges the GPS backup cell, after which first fixes take seconds to a
   couple of minutes instead of 20.
2. With USB, type `sensors`:
   - `"found":4` and `"imu":{"bus":"spi0"}` (or `spi3`, `i2c_6b`, `i2c_6a`): the IMU answers. Check
     acceleration Z ≈ +1 g (table below).
   - `"bus":"none"`: it still does not answer. The `who_am_i` values say why: `0x00` or `0xff` on
     every attempt = nothing drives the line (no supply, or no chip on this board revision);
     `0xee` = no I2C ACK. Send that line to Oshri. The other 12 readings are not affected.
3. Outdoors, switched on 20 minutes before the start: wait for `"fix_now":true` and note `ttff_s`.
4. Check the cell sits firmly in its holder: a cell that moves when the board is carried causes
   power-on resets (SCRUM-40). Tape it in place, or run the node from a power bank.

### Phones as tags (SCRUM-43)

- Use **Android** with a beacon app (for example *Beacon Simulator*) in iBeacon mode, major 0, minor =
  the tag number. Keep the app **in the foreground, screen on**, and battery saver **off**: Android
  slows or stops advertising for apps in the background.
- **iPhone** advertises iBeacon only while the app is in the foreground with the screen on. A phone
  that locks stops being a tag, which is the likely story of tag 1 on 30.11.
- Before stage 4, check each phone on a node's `wake` line: its `"0000000N:…"` must be in `"heard"`.
- To hide other people's beacons, build with `-D EDGE_TAG_UUID='"<the UUID set in the phones>"'`
  (`field-test.md`). Without it every iBeacon is reported, which shows up as unknown tags on the map.

## What each node sends

| sensor_id | What | Type (code) | Unit | Chip |
|---:|---|---|---|---|
| 1 | Temperature | temperature (0x01) | °C | BME280 |
| 2 | Humidity | humidity (0x02) | %RH | BME280 |
| 3 | Pressure | pressure (0x03) | hPa | BME280 |
| 4 | **Altitude** from pressure | altitude (0x80) | m | BME280 (standard atmosphere, `EDGE_SEA_LEVEL_HPA`, default 1013.25) |
| 10 | Battery voltage (0 = no battery) | voltage (0x06) | V | AXP2101 |
| 11 | USB voltage (0 = no USB) | voltage (0x06) | V | AXP2101 |
| 12 | PMU temperature | temperature (0x01) | °C | AXP2101 |
| 13 | Processor temperature | temperature (0x01) | °C | ESP32-S3 |
| 20, 21, 22 | Acceleration X, Y, Z | acceleration (0x81) | g | QMI8658 (±8 g) |
| 23, 24, 25 | Rotation X, Y, Z | angular_rate (0x82) | deg/s | QMI8658 (±512 deg/s) |
| 26 | Tilt from level (0 = flat, face up) | tilt (0x85) | deg | QMI8658 |
| 27 | IMU temperature | temperature (0x01) | °C | QMI8658 |
| 30, 31, 32 | Magnetic field X, Y, Z | magnetic_field (0x83) | µT | QMC6310 (8 G range) |
| 33 | Compass heading | heading (0x84) | deg | QMC6310 (not calibrated, board flat) |

Every wake-up also has, as in `edge`:
- LOCATION from the GPS: lat, lon, **GPS altitude**, satellites, fix age;
- TAG_REPORT: the BLE tags heard, with RSSI;
- the hourly BATTERY_STATUS and NETWORK_STATUS (here every `heartbeat_every_n` = 4 wake-ups = 2 min);
- an ERROR if a sensor chip does not answer: `E_HW_FAULT` detail 2.

Codes 0x80–0x85 are new in the sensor type registry (binary-protocol.md). The C++ and Python
codecs print their names and values.

## Check every board before the demo (5 minutes per board)

With USB plugged in (bench mode), type `sensors` in the serial monitor. The node reads every chip
now and prints it without sending:

```
{"event":"sensors","drivers":4,"found":4,"records":20,"failed":0,"out_of_range":0,...}
```

- **`"found":4` and `"failed":0`**: all four drivers answered (BME280, board/PMU, IMU, magnetometer).
  `"found":3` with null values for ids 20–27 (or 30–33) means the IMU (or the magnetometer) did not
  answer: reflash, power-cycle (unplug USB **and** battery), try again. If it persists, that board
  shows only the other sensors; the rest of the demo is not affected.
- Sanity values, board lying flat on a table:

| Check | Expect |
|---|---|
| Acceleration Z (id 22) | about +1.0 g, X and Y near 0 |
| Tilt (26) | near 0; on its side ~90 |
| Rotation (23–25) | near 0 while still; jumps when you turn it during the reading |
| Heading (33) | changes as you rotate the board flat (not calibrated, keep it away from laptops and metal) |
| Temperature (1) | room temperature, a few °C high inside a box |
| Pressure (3), altitude (4) | ~1000–1020 hPa; altitude within tens of metres (set `EDGE_SEA_LEVEL_HPA` to the day's value for better) |
| Battery (10) / USB (11) | ~3.6–4.2 V with a cell / ~5 V on USB |

- The BME280 is tried at 0x77 and 0x76, and the magnetometer at 0x1C and 0x3C (QMC6310U / N), so
  either version of the board works.
- In the demo build the sensor rails (ALDO1, ALDO2, BLDO1, BLDO2) stay on for the whole wake-up. In
  the plain `edge` build they are on only around the read.

## Where to see it

- **On the Gateway laptop**: the `mesh_test_sink` board prints every frame it receives as a JSON
  line on USB: SENSOR_DATA with `"name"` and `"value"` of every record, LOCATION, TAG_REPORT,
  `rssi`, `snr`, `hops`. `gateway/publish.py --serial … --log demo.jsonl` keeps them in a file.
- **On the node** (USB, `pio device monitor`): the `wake` line has the same reading, plus GPS and BLE
  counters.
- **Home Assistant**: node positions and tags (spec 004), and every sensor reading on
  `solaris/nodes/<device_id>/sensors` (contract #37, Gateway #41, SCRUM-34).

## Demo script (suggested)

1. Gateway board and laptop at a fixed point. Nodes switched on outdoors 20 minutes early (GPS fix).
2. **Sensors**: hold a node and tilt it. On the next wake-up `tilt` and the acceleration change. Turn
   it: `heading` changes. Lift it a few metres up stairs: `altitude` moves (barometric, ±1 m noise).
3. **Tags**: phones with a beacon app in iBeacon mode, each with a different minor (`tag_id` =
   minor, `field-test.md`). Walk a phone from one node to another: within a minute or two it shows
   up in the other node's TAG_REPORT.
4. **Range**: walk a node away from the Gateway. Watch `rssi`/`snr` on the sink drop and the node's
   `delivered`/`delivery_failed` counters. Note the distance where frames stop arriving.

## Channel load: why not shorter than 120 s (30 s at SF8)

Since 20.12 the radio runs SF10 / CR 4/6 (firmware README, Range settings). One demo wake-up is
~10.5 s on air there (2 SENSOR_DATA of 10 readings 3.0 s each, LOCATION 1.8 s, TAG_REPORT with 5
tags 2.6 s), against ~2.5 s at SF8. **3 nodes every 120 s keep the channel busy ~26 % of the time**,
and frames that overlap are lost (each node's sleep timer drifts, so they rarely stay aligned). That
is acceptable for a demo. With 4 nodes, or if `delivery_failed` grows, use `EDGE_INTERVAL_S=180`.
With `edge_demo_sf8` (every board on SF8) the same holds for 30 s and 60 s.

## Energy

A demo wake-up every 30 s with all sensors, the BLE scan and the GPS on uses about 3 Wh/day
(energy-budget.md, Phase F), so a full 18650 lasts 2–3 days. Plenty for the demo; a USB power bank
also works (the node then stays awake between wake-ups, as in bench mode, which changes nothing
in what it sends).
