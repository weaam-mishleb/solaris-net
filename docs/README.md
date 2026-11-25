<div align="center">

# ☀️ Solaris Net

### A LoRa mesh that tracks BLE tags and reports everything its sensor nodes can measure

ESP32-S3 sensor nodes hear BLE tags, read every on-board sensor and their own GPS position, and send it
all over a MeshCore LoRa mesh to a Gateway. The Gateway publishes it over MQTT to the HQ platform and
Home Assistant. Where LoRa cannot reach, a cellular or satellite link carries a node's position and tags
instead.

</div>

---

## 📌 Project Information

| Parameter | Description |
| :--- | :--- |
| **Project Name** | Solaris Net |
| **Project Type** | Tag tracking and sensing over a LoRa mesh, with cellular and satellite backup |
| **Board** | LilyGO T-Beam Supreme: ESP32-S3, SX1262 LoRa, L76K GPS, BME280, QMI8658 IMU, QMC6310 compass, AXP2101 PMU |
| **Mesh** | MeshCore over LoRa (flood with relays) |
| **Radio band** | 433 MHz for the field test; **917–920 MHz** (AS923, Israel) in the final system |
| **Tags** | BLE beacons (iBeacon / Eddystone-UID); phones in beacon mode for the tests |
| **HQ link** | MQTT (contract v0.1) → data service (PostgreSQL) → Home Assistant |
| **Backup links** | Cellular and satellite, for nodes LoRa cannot reach (planned) |
| **Current Version** | 0.1 |
| **Project Status** | Implemented end to end; field test 28–29.11.2026, results on 30.11.2026 |

---

## 👥 Project Team

| Member | Layer |
| :--- | :--- |
| **Oshri Zalman** | Edge Node: node firmware, sensors, GPS and BLE scan, power and energy |
| **Weaam Mishleb** | Mesh: binary protocol, MeshCore transport, relays, radio, simulation, range KPIs |
| **Yair Cohen** | Gateway: board over USB, translation to MQTT, clock, outage buffer |
| **Ron Perelman** | Data & HA: MQTT contract, broker, data service, Home Assistant, alerts |

The project is developed as part of an academic engineering project.

---

## 🎯 What the final system does

Requirements updated in the meeting with the advisor on 25.11.2026:

1. **Every node sends all the data it can collect**: its GPS position, the BLE tags it hears, and every
   on-board sensor (temperature, humidity, pressure and altitude, battery and USB voltage, chip
   temperatures, acceleration and rotation on 3 axes, tilt, magnetic field on 3 axes, compass heading).
2. **Tags are located by the node that hears them**: each tag is reported at the hearing node's position,
   with an accuracy taken from the BLE signal strength. A tag that moves to another node shows up there.
3. **More LoRa nodes, with relays** to reach nodes beyond one hop.
4. **Cellular and satellite extend coverage**: when a node cannot deliver over LoRa, a cellular or
   satellite component sends at least its position and tags instead (SCRUM-35, planned).
5. **917–920 MHz** in the final system (the advisor's preferred band); 433 MHz stays for the field test.
6. Security (authentication, encryption) is set aside for now; data compression is used where the link
   charges per byte.

---

## 🏗️ System Architecture

```text
   BLE tags (beacons, phones)
        │  BLE advertisements
        ▼
 ┌───────────────────────────┐        ┌───────────────────────────┐
 │       EDGE SENSOR NODE    │        │        RELAY NODE         │
 │  T-Beam Supreme           │ LoRa   │  always on, repeats each  │
 │  GPS + BLE scan + sensors ├───────►│  flood once (MeshCore)    │
 │  deep sleep between wakes │        └─────────────┬─────────────┘
 └─────────────┬─────────────┘                      │ LoRa
               │ LoRa (direct or through relays)    │
               ▼                                    ▼
 ┌───────────────────────────────────────────────────────────────┐
 │                           GATEWAY                             │
 │  T-Beam board (mesh_test_sink) ── USB ── PC: gateway/publish.py│
 │  ACKs with the network time · translates to MQTT · outbox     │
 └───────────────────────────────┬───────────────────────────────┘
                                 │ MQTT v0.1 (JSON)
                                 ▼
 ┌───────────────────────────────────────────────────────────────┐
 │  HQ: Mosquitto ─► data service (PostgreSQL) ─► Home Assistant │
 │      map of nodes and tags · sensors · history · alerts       │
 └───────────────────────────────────────────────────────────────┘
               ▲
               │ binary frames, batched and compressed (planned)
 ┌─────────────┴─────────────┐
 │  CELLULAR / SATELLITE     │  for nodes LoRa cannot reach:
 │  backup component         │  position and tags (SCRUM-35)
 └───────────────────────────┘
```

### Layers

| Layer | Owner | Responsibilities | Code |
| :--- | :--- | :--- | :--- |
| **Edge Node** | Oshri | Wake-up cycle, sensors, GPS fix, BLE tag scan, battery, faults, commands | [`project/firmware/src/edge`](../project/firmware/src/edge), [`project/edge`](../project/edge) |
| **Mesh** | Weaam | Binary protocol v1, MeshCore transport, ACKs and retries, relays, radio settings | [`project/firmware/lib`](../project/firmware/lib), [`project/firmware/src/mesh_test`](../project/firmware/src/mesh_test), [`project/firmware/src/relay`](../project/firmware/src/relay) |
| **Gateway** | Yair | Board over USB, network clock, translation to MQTT, hold until synced, outage buffer | [`project/gateway`](../project/gateway) |
| **Data & HA** | Ron | MQTT contract, broker, data service, Home Assistant, alerts | [`project/contracts`](../project/contracts), [`project/ingestor`](../project/ingestor), [`project/ha`](../project/ha), [`project/docker`](../project/docker) |

---

## 📡 Messages

**Over LoRa**: compact binary frames (protocol v1), a 22-byte header and a body, at most 165 bytes
([contract](../project/specs/001-sensor-mesh-network/contracts/binary-protocol.md)).

| Type | Code | What |
| :--- | :--- | :--- |
| `SENSOR_DATA` | 0x01 | Sensor readings, up to 23 per frame (sensor type registry, incl. the on-board sensors 0x80–0x85) |
| `DEVICE_STATUS` | 0x02 | Reset reason, uptime, free memory |
| `BATTERY_STATUS` | 0x03 | Battery charge, charging, solar |
| `HEARTBEAT` | 0x04 | Node alive |
| `CONFIG_UPDATE` / `COMMAND` | 0x05 / 0x06 | Downlink configuration and commands |
| `ACK` | 0x07 | Acknowledgement; from the Gateway it carries the network time |
| `ERROR` | 0x08 | Faults, e.g. a sensor that does not answer |
| `NETWORK_STATUS` | 0x09 | Link quality, neighbours, retries |
| `LOCATION` | 0x0A | The node's GPS position and fix age |
| `TAG_REPORT` | 0x0B | Up to 22 tags heard: tag id, BLE RSSI, age, at the node's position |

**To HQ**: JSON over MQTT, QoS 1, retained ([contract v0.1](../project/contracts/mqtt-v0.1.md)).

| Topic | What |
| :--- | :--- |
| `solaris/nodes/<id>/location` | Node position on the map |
| `solaris/nodes/<id>/sensors` | All readings of a SENSOR_DATA frame, with names and units |
| `solaris/nodes/<id>/battery` | Battery voltage and charge |
| `solaris/nodes/<id>/heartbeat` | Node alive, uptime |
| `solaris/tags/<tag_id>/location` | Where a tag was heard, by which node, how accurately |

---

## 📊 Results so far

| What | Result | Where |
| :--- | :--- | :--- |
| Two-board bench, 433 MHz | LOCATION, TAG_REPORT (3 and 22 tags) and sensors delivered, 0 missing, ACKs OK | [`2026-11-25-bench-location-tags.md`](../project/docs/validation/2026-11-25-bench-location-tags.md) |
| Bench at 918.5 MHz | Delivered, TAG_REPORT capped at 12 tags (400 ms dwell time) | same |
| Gateway on real radio frames | Board → USB → MQTT, translated and checked against the contract | [`2026-11-25-gateway-bench.md`](../project/docs/validation/2026-11-25-gateway-bench.md) |
| End-to-end bench, 25.11 | Node (all sensors) → Gateway → MQTT; phone tag heard on every wake-up | bench log |
| Mesh simulation | Range with ≥ 90 % delivery about 850 m at 433 MHz and 650 m at 918 MHz (before calibration); a relay takes a 966 m node from 88 % to 100 % | [`mesh-simulation.md`](../project/docs/analysis/2026-11-25-mesh-simulation.md) |
| Data volume | LoRa duty cycle 0.1–0.3 % per node at 15 min; binary frames to HQ cost 4–5 % of MQTT JSON, batched and compressed 2–3 % | [`data-volume.md`](../project/docs/analysis/2026-11-25-data-volume.md) |

**Key performance indicators** for the field test (spec 004): range (farthest point with ≥ 90 %
delivery), delivery measured from the Gateway's USB log, node position error, latency and tag detection
rate.

---

## 🚀 Getting Started

Everything runs from `project/`. Details are in each folder's README.

**1. Flash two boards** (antenna on first), from `project/firmware`:

```bash
pio run -e mesh_test_sink -t upload     # board 1: the Gateway board
pio run -e edge_demo -t upload          # board 2: a node with every sensor, a wake-up every 30 s
```

**2. Run the Gateway** with the Gateway board on USB (it sets the board's clock from the PC):

```bash
python gateway/publish.py --serial /dev/cu.usbmodem101 --log bench.jsonl --dry-run
```

Drop `--dry-run` to publish to the broker of the HQ stack ([`project/docker`](../project/docker)).

**3. Measure delivery** from the Gateway's log, and the range with a points file:

```bash
python tools/kpi/link_report.py bench.jsonl --points points.csv
```

**4. Without boards**: simulate the whole radio side and feed the real Gateway with it:

```bash
python tools/mesh_sim/sim.py tools/mesh_sim/scenario.example.json --out sim-sink.jsonl
python gateway/publish.py --sink-log sim-sink.jsonl --dry-run
```

| Board environment | Use |
| :--- | :--- |
| `edge` | Sensor node for deployment (wake-up every 15 min) |
| `edge_demo` | Same node, every on-board sensor, wake-up every 30 s (field demo) |
| `relay` | Relay node, always on |
| `mesh_test_sink` / `mesh_test_node` | Gateway board / test node, 433 MHz |
| `mesh_test_sink_918` / `mesh_test_node_918` | The same at 918.5 MHz |

---

## 🗺️ Roadmap

| Phase | What | Status |
| :--- | :--- | :--- |
| **A** | Requirements, SRS, MQTT contract, HQ stack (broker, Home Assistant, alerts) | ✅ Done |
| **B** | Edge node, binary protocol, MeshCore transport, two-board bench, data service | ✅ Done |
| **C** | Relays, GPS position, BLE tags, Gateway on real frames, simulation | ✅ Done |
| **D** | Field test: range, delivery, positions, tags on the map | 🔄 28–29.11.2026, results 30.11.2026 |
| **E** | Final system: 917–920 MHz boards, cellular and satellite backup, all data within the band's limits | ⏳ After 30.11.2026 |

---

## 📌 Open Decisions and Next Work

| # | What | Owner |
| :--- | :--- | :--- |
| SCRUM-35 | Cellular/satellite backup: when a node switches to it, what it sends, and whether the modem sits on the node or nearby | Weaam, Yair |
| SCRUM-36 | HQ drops duplicates when a message arrives through both LoRa and the backup (`device_id` + `msg_id`) | Yair, Ron |
| SCRUM-37 | "All data" within 917–920 MHz rules: split SENSOR_DATA (400 ms dwell), a wake-up every 1–2 min (1 % duty cycle) | Oshri, Weaam |
| SCRUM-31 | How binary frames reach HQ over cellular and satellite (batched and compressed) | Weaam, Yair |
| SCRUM-32 | Move to 917–920 MHz boards; calibrate the range model from the field test | Weaam |
| – | Security: authentication and encryption, set aside for now | All |

---

## 📚 Documentation

| Document | What |
| :--- | :--- |
| [`SRS.md`](SRS.md) | System Requirements Specification |
| [`project/specs`](../project/specs) | Feature specs: mesh network (001), MQTT MVP (002), data service (003), field test (004) |
| [`binary-protocol.md`](../project/specs/001-sensor-mesh-network/contracts/binary-protocol.md) | The LoRa frame format |
| [`mqtt-v0.1.md`](../project/contracts/mqtt-v0.1.md) | The MQTT contract between the Gateway and HQ |
| [`project/docs/validation`](../project/docs/validation) | Bench and test results |
| [`project/docs/analysis`](../project/docs/analysis) | Simulation and data-volume analyses |
| [`CONTRIBUTING.md`](../CONTRIBUTING.md) | How we work: branches, pull requests, reviews |

---

<p align="center">
  <strong>Solaris Net: connecting sensors and tags, wherever the mesh reaches.</strong>
</p>
