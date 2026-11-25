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

## Where to see it

- **On the Gateway laptop**: the `mesh_test_sink` board prints every frame it receives as a JSON
  line on USB: SENSOR_DATA with `"name"` and `"value"` of every record, LOCATION, TAG_REPORT,
  `rssi`, `snr`, `hops`. `gateway/publish.py --serial … --log demo.jsonl` keeps them in a file.
- **On the node** (USB, `pio device monitor`): the `wake` line has the same reading, plus GPS and BLE
  counters.
- **Home Assistant**: node positions and tags (spec 004). SENSOR_DATA has no MQTT topic yet (the
  Gateway skips it), so the extra sensors show on the laptop, not in HA, until Yair and Ron add it
  (SCRUM-19, spec 005).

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
