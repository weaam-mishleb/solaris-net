# 📄 System Requirements Specification (SRS)

## Distributed Low-Power Sensor Network (MeshCore & ESP32-S3)



![Version](https://img.shields.io/badge/Version-0.1_Draft-blue)

![Status](https://img.shields.io/badge/Status-Working_Document-orange)

![MCU](https://img.shields.io/badge/MCU-ESP32--S3-green)

![Network](https://img.shields.io/badge/Protocol-MeshCore-purple)

![Platform](https://img.shields.io/badge/UI-Home_Assistant-03a9f4)



| Parameter | Specification |

| :--- | :--- |

| **System Type** | Distributed Low-Power IoT Sensor Network |

| **Communication** | MeshCore (Multi-Hop Wireless Mesh) |

| **Edge & Gateway MCU** | ESP32-S3 |

| **Management & UI** | Home Assistant (via MQTT / HTTP API) |



---



## 1. Overview & Design Principles



A modular, battery-powered sensor network based on **ESP32-S3** nodes and **MeshCore** routing, operating across wide areas without per-node Wi-Fi connectivity.



* ⚡ **Ultra-Low Power:** Deep-sleep duty cycles, sensor power gating, and adaptive reporting based on battery level.

* 🕸️ **Distributed Mesh:** Multi-hop routing via active Relay nodes; no single point of failure or star-topology dependency.

* 🧩 **Modular & Scalable:** Strict decoupling across hardware drivers, mesh transport, gateway bridging, and UI.

* 🛡️ **Resilient & Secure:** Local gateway buffering during outages, auto-rejoin, node authentication, and encrypted payloads.



---



## 2. System Architecture



    [ 3.1 Sensor Layer: ESP32-S3 Edge Nodes ]

                       | (MeshCore RF)

                       v

    [ 3.2 Mesh Layer: Multi-Hop Routing & Relays ]

                       | (MeshCore RF)

                       v

    [ 3.3 Gateway Layer: ESP32-S3 Bridge + Local Buffer ]

                       | (MQTT / HTTP)

                       v

    [ 3.4 & 3.5 Data & UI Layer: Home Assistant ]



| Layer | Core Responsibilities |

| :--- | :--- |

| **1. Sensor Layer** | Autonomous sensing, local data validation, sleep/wake management, battery & fault monitoring. |

| **2. MeshCore Layer** | Node discovery, multi-hop forwarding, retries, deduplication, QoS prioritization, link monitoring (RSSI/SNR). |

| **3. Gateway Layer** | Dedicated ESP32-S3 bridging MeshCore to MQTT, packet validation, timestamping, store-and-forward buffering. |

| **4. Data Management** | Ingestion, normalization, historical storage, anomaly/missing-data detection, and audit logging. |

| **5. Dashboard (HA)** | Real-time/historical views, node health & battery tracking, remote config, command dispatch, and alerts. |



> [!IMPORTANT]

> **Node Roles:** The network distinguishes between battery-optimized **Sleeping Edge Nodes** (endpoints) and powered **Relay Nodes** (active routers).



---



## 3. Edge Node Specification



### 3.1 Hardware Stack

* **MCU:** ESP32-S3 (`GPIO`, `I2C`, `SPI`, `UART`, hardware interrupts, NVS flash, OTA support).

* **RF Module:** MeshCore-compatible transceiver (e.g., LoRa) compliant with local spectrum regulations.

* **Power System:** Li-Ion / LiPo / Primary Lithium / Solar harvesting, with voltage monitoring and over-discharge protection.

* **Enclosure:** Weatherproof (IP-rated), UV/condensation protected, accessible for battery service, wall/pole mountable.



### 3.2 Firmware Architecture & Duty Cycle

* **Modular Managers:** `System` | `Power` | `Sensor` | `Mesh Comm` | `Data Processing` | `Device ID` | `Config` | `Diagnostics` | `OTA Update`.

* **Layered Sensor Interface:** `Driver` -> `Acquisition` -> `Processing` -> `Transmission` (allows swapping sensors without altering comm logic).

* **Duty Cycle:** `Wake` -> `Health/Battery Check` -> `Read & Process Sensors` -> `Evaluate Thresholds` -> `TX Payload` -> `RX Queued Commands` -> `Deep Sleep`.



---



## 4. Network & Protocol Requirements



### 4.1 Binary Payload Structure

Compact binary framing to minimize airtime:

`Device ID` | `Msg ID` | `Msg Type` | `Timestamp` | `Seq Num` | `Sensor ID` | `Sensor Value` | `Battery V` | `FW Ver` | `Status Code`



### 4.2 Message Types & Traffic Management



| Type | Purpose | Type | Purpose |

| :--- | :--- | :--- | :--- |

| `SENSOR_DATA` | Telemetry payload | `CONFIG_UPDATE` | Remote parameter/interval update |

| `DEVICE_STATUS` | Node health state | `BATTERY_STATUS` | Voltage & charge level |

| `HEARTBEAT` | Keep-alive announcement | `COMMAND` | Control instruction to edge node |

| `ACK` / `ERROR` | Delivery receipt / Fault report | `NETWORK_STATUS`| Mesh routing & link quality metrics |



* **Reliability:** Configurable ACK policies, retry limits, message TTL (Time-To-Live), and QoS priority for critical alerts over routine telemetry.



---



## 5. Gateway & Home Assistant Integration



* **ESP32-S3 Gateway:** Translates MeshCore packets to MQTT topics; buffers messages locally in non-volatile storage if upstream connectivity drops, flushing upon reconnection.

* **Gateway Self-Diagnostics:** Reports mesh link state, active node count, RX/fail counters, uptime, and memory usage.

* **Home Assistant UI:**

  * **Entity Views:** Name, ID, sensor values, battery voltage, RSSI/SNR, last seen, and firmware version.

  * **Controls:** Node provisioning, grouping, interval tuning, and bidirectional command dispatch.

  * **Alerts:** Low battery, node offline / missed check-in, out-of-bounds sensor values, and hardware faults.



---



## 6. Security, QA & Operations



* **Security:** Unique hardware/crypto IDs, controlled onboarding, command authentication, payload encryption (verified against MeshCore capabilities), replay protection (sequence/timestamps), and secure NVS key storage.

* **Key Performance Indicators (KPIs):** Max nodes, hop depth, point-to-point range, Packet Delivery Ratio (PDR), latency, recovery time, and daily energy budget (mWh/day).

* **Maintenance:** OTA/serial firmware updates, fleet version tracking, remote config backup/restore, and plug-and-play node replacement.



### Validation Checklist

- [ ] **Edge Node:** Sensor accuracy, deep-sleep current profiling, RF TX/RX, wake reliability, and fault recovery.

- [ ] **Mesh Network:** Multi-hop relay routing, node-loss failover, high-traffic load, deduplication, and live onboarding.

- [ ] **Gateway:** MQTT publishing, offline local buffering & flush recovery, and reverse command dispatch.

- [ ] **Field Pilot:** Long-term battery drain, weak-signal resilience, environmental durability, and end-to-end data integrity.



---



## 7. Open Decisions & Project Roadmap



### Open Architectural Questions

- [ ] **RF & Hardware:** Confirm LoRa transceiver model, antenna type, and whether Relays require dedicated power.

- [ ] **Power & Scale:** Define target battery lifetime (months/years), sleep strategy, total node count, and required range (indoor/outdoor).

- [ ] **Bidirectional Comms:** Define whether commands use wake-window polling or real-time listening, and confirm offline-only operation requirements.



### Milestones



| Phase | Milestone | Key Deliverables |

| :--- | :--- | :--- |

| **Phase A** | **Specification** | Finalize RF hardware, power budget, network topology, and binary payload schema. |

| **Phase B** | **Node Prototype** | ESP32-S3 + RF + sensor bring-up, MeshCore integration, and sleep current profiling. |

| **Phase C** | **Mesh Prototype** | Multi-node routing, Relay forwarding, failover stability, and range testing. |

| **Phase D** | **Gateway** | ESP32-S3 Gateway firmware, MQTT bridge, local outage buffering, and command dispatch. |

| **Phase E** | **Home Assistant** | Dashboard entities, historical charts, battery/link monitoring, and alert automations. |

| **Phase F** | **Field Pilot** | Real-world deployment, long-term battery validation, and pre-production tuning. |
