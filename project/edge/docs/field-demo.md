# Edge field demo build (`edge_demo`)

**Owner**: Oshri (Edge Node). **For**: the field demonstration to the lecturer: range, tags, and every
on-board sensor sending data.

The **same Edge firmware** with two build flags, not a separate program. Everything else (duty
cycle, GPS, BLE tags, alerts, faults, commands) works as in `edge`. To go back to the normal node,
flash `edge`.

| | `edge` (deployment) | `edge_demo` |
|---|---|---|
| Wake-up | every `report_interval_s` (15 min) | **every 30 s** (`EDGE_INTERVAL_S=30`), whatever the stored configuration says |
| Sensors | BME280 | **every on-board sensor** (`EDGE_ALL_SENSORS=1`, table below) |
| SENSOR_DATA | 3 records, 0.40 s on air | 20 records, 0.98 s on air |

## Flash

From `project/firmware`, one board at a time, **antenna on first**:

```bash
pio run -e edge_demo -t upload
pio device monitor -e edge_demo
```

The `boot` line shows `"all_sensors":true,"interval_s":30`. Another interval:
`-D EDGE_INTERVAL_S=60` in `platformio.local.ini` (see below for why).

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
- While sensors are read, the PMU powers the magnetometer/IMU rail (ALDO2) and the SD slot (BLDO1),
  about 50 ms per wake-up; both are off the rest of the time.

## Where to see it

- **On the Gateway laptop**: the `mesh_test_sink` board prints every frame it receives as a JSON
  line on USB: SENSOR_DATA with `"name"` and `"value"` of every record, LOCATION, TAG_REPORT,
  `rssi`, `snr`, `hops`. `gateway/publish.py --serial … --log demo.jsonl` keeps them in a file.
- **On the node** (USB, `pio device monitor`): the `wake` line has the same reading, plus GPS and BLE
  counters.
- **Home Assistant**: node positions and tags (spec 004), and every sensor reading on
  `solaris/nodes/<device_id>/sensors` (contract #37, Gateway #41, SCRUM-34).

## Demo script (suggested)

1. Gateway board and laptop at a fixed point. Nodes switched on outdoors 10 minutes early (GPS fix).
2. **Sensors**: hold a node and tilt it. On the next wake-up `tilt` and the acceleration change. Turn
   it: `heading` changes. Lift it a few metres up stairs: `altitude` moves (barometric, ±1 m noise).
3. **Tags**: phones with a beacon app in iBeacon mode, each with a different minor (`tag_id` =
   minor, `field-test.md`). Walk a phone from one node to another: within a minute or two it shows
   up in the other node's TAG_REPORT.
4. **Range**: walk a node away from the Gateway. Watch `rssi`/`snr` on the sink drop and the node's
   `delivered`/`delivery_failed` counters. Note the distance where frames stop arriving.

## Channel load: why not shorter than 30 s

One demo wake-up is ~1.9 s on air (SENSOR_DATA 0.98 s, LOCATION 0.40 s, TAG_REPORT with 5 tags
0.57 s). **3 nodes every 30 s keep the channel busy ~19 % of the time**, and frames that overlap
are lost (each node's sleep timer drifts, so they rarely stay aligned). That is acceptable for a
demo. With 4 nodes, or if `delivery_failed` grows, use `EDGE_INTERVAL_S=60`.

## Energy

A demo wake-up every 30 s with all sensors, the BLE scan and the GPS on uses about 3 Wh/day
(energy-budget.md, Phase F), so a full 18650 lasts 2–3 days. Plenty for the demo; a USB power bank
also works (the node then stays awake between wake-ups, as in bench mode, which changes nothing
in what it sends).
