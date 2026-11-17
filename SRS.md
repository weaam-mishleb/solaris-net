# 📄 System Requirements Specification (SRS)

## Distributed Low-Power Sensor Network Based on MeshCore and ESP32-S3



![Version](https://img.shields.io/badge/Version-0.1_Draft-blue)

![Status](https://img.shields.io/badge/Status-Working_Document-orange)

![Platform](https://img.shields.io/badge/MCU-ESP32--S3-green)

![Protocol](https://img.shields.io/badge/Network-MeshCore-purple)



---



## 📋 Document Metadata



| Parameter | Specification |

| :--- | :--- |

| **Document Version** | `0.1` – Initial Draft |

| **Status** | Working Document |

| **System Type** | Distributed Low-Power IoT Sensor Network |

| **Communication Technology** | MeshCore |

| **Edge Node Main Controller** | ESP32-S3 |

| **Gateway System** | ESP32-S3 |

| **Visualization & Management** | Home Assistant |



---



## 📑 Table of Contents

1. [Project Purpose](#1-project-purpose)

2. [Core Design Principles](#2-core-design-principles)

3. [System Architecture](#3-system-architecture)

4. [Hardware Requirements – Edge Nodes](#4-hardware-requirements--edge-nodes)

5. [Software Requirements – Edge Node](#5-software-requirements--edge-node)

6. [Communication and Network Requirements](#6-communication-and-network-requirements)

7. [Gateway Requirements](#7-gateway-requirements)

8. [Dashboard and System Management](#8-dashboard-and-system-management)

9. [Information Security](#9-information-security)

10. [Performance Requirements](#10-performance-requirements)

11. [Testing and Validation](#11-testing-and-validation)

12. [Maintenance and Upgrade Requirements](#12-maintenance-and-upgrade-requirements)

13. [Future Extensions](#13-future-extensions)

14. [Open Issues for Decision](#14-open-issues-for-decision)

15. [Proposed Milestones](#15-proposed-milestones)

16. [Summary](#16-summary)



---



## 1. Project Purpose



The goal of this project is to design, develop, and implement a distributed, low-power sensor network system based on **MeshCore** communication and **ESP32-S3** family microcontrollers.



The system will enable the deployment of numerous autonomous sensing nodes across a geographical area or physical facility, without relying on Wi-Fi or permanent network connectivity for each individual sensing node.



### Key Capabilities

* 📊 **Data Collection:** Acquire telemetry from various sensor types.

* 🕸️ **Mesh Routing:** Transmit data between network nodes via Mesh communication.

* 🌉 **Gateway Aggregation:** Forward data from the distributed network to a central Gateway.

* 🖥️ **Visualization:** Display real-time and historical data on a Dashboard system.

* 📡 **Remote Control:** Dispatch commands from the central system to edge nodes.

* 🔋 **Health Monitoring:** Track node status, link quality, and power state.

* ⚡ **Power Autonomy:** Support continuous long-term battery-powered operation.

* 📈 **Scalability:** Enable gradual network expansion without modifying the core architecture.



> [!NOTE]

> The system will be designed modularly, allowing the future addition of new sensor types, edge nodes, communication gateways, and services.



---



## 2. Core Design Principles



| Principle | Description |

| :--- | :--- |

| **2.1 Minimal Power Consumption** | Power consumption is a primary design parameter. Edge nodes will enter deep sleep modes, wake up to perform measurements at defined intervals, transmit data according to communication policies, and immediately return to a low-power state. |

| **2.2 Distributed Communication** | The system does not rely on a star topology where every edge node must connect directly to the Gateway. Nodes relay data over a Mesh infrastructure, subject to MeshCore implementation capabilities and network configuration. |

| **2.3 Modularity** | Strict decoupling between the hardware layer, communication layer, data management layer, and visualization layer. |

| **2.4 Resilience** | A failure in a single edge node must not cause a full network outage. The system will handle temporary communication loss, Gateway disconnection, power loss, and nodes rejoining the network. |

| **2.5 Information Security** | The system incorporates mechanisms for node identification, authorization, encrypted communication, and secure command execution. |

| **2.6 Scalability** | The architecture supports adding sensing nodes seamlessly without requiring fundamental changes to the core infrastructure. |



---



## 3. System Architecture



The system is divided into **five logical layers**:



    +-------------------------------------------------------------------+

    | 3.5 Visualization & Management Layer (Home Assistant) |

    +-------------------------------------------------------------------+

                                     ^

                                     | (MQTT / HTTP API)

                                     v

    +-------------------------------------------------------------------+

    | 3.4 Data Management Layer (Ingestion, Validation, Storage, Alerts)|

    +-------------------------------------------------------------------+

                                     ^

                                     |

                                     v

    +-------------------------------------------------------------------+

    | 3.3 Gateway Layer (ESP32-S3) |

    +-------------------------------------------------------------------+

                                     ^

                                     | (MeshCore Wireless Protocol)

                                     v

    +-------------------------------------------------------------------+

    | 3.2 Communication Layer – MeshCore (Multi-Hop Routing & Relays)   |

    +-------------------------------------------------------------------+

                                     ^

                                     |

                                     v

    +-------------------------------------------------------------------+

    | 3.1 Sensor Layer (Distributed ESP32-S3 Edge Nodes & Sensors)      |

    +-------------------------------------------------------------------+



### 3.1 Sensor Layer

Comprises the distributed edge nodes. Each edge node is identified by a **Unique ID** and includes:



* **Hardware Components:**

  * ESP32-S3 microcontroller

  * MeshCore-compatible communication module & suitable antenna

  * One or more sensors

  * Power supply system, battery, and power management circuitry

  * Electrical protection components

  * Weatherproof enclosure suitable for environmental conditions

* **Core Responsibilities:**

  * Performing measurements and initial local processing

  * Data validation

  * Managing sleep and active duty cycles

  * Transmitting data to the network & receiving commands

  * Monitoring battery status and detecting local faults



### 3.2 Communication Layer – MeshCore Layer

Responsible for transferring data between edge nodes and the Gateway.



* **Requirements:**

  * Mesh networking and multi-hop forwarding via intermediate nodes

  * Node identification and message routing

  * Packet loss handling, retry mechanisms, and duplicate message filtering

  * Support for telemetry, status, and command messages

  * Link quality monitoring (RSSI / SNR)



> [!IMPORTANT]

> A distinction must be made between low-power sensing nodes (sleeping endpoints) and active **Relay** nodes that forward messages. Not every sensing node will act as a router.



### 3.3 Gateway Layer

Serves as the bridge between the MeshCore network and external management systems.



* **Hardware Options:**

  1. Dedicated ESP32-S3 Gateway

* **Responsibilities:**

  * Receiving, decoding, and validating messages from the Mesh network

  * Associating messages with edge nodes and adding timestamps

  * Forwarding data to the management system (with **MQTT** as a primary candidate)

  * Dispatching commands in the reverse direction

  * Temporary local data buffering during upstream disconnections

  * Monitoring network health and exposing diagnostic metrics



### 3.4 Data Management Layer

Manages incoming sensor data (residing within the Gateway, Home Assistant, or an independent service).



* **Requirements:** Data ingestion, validation, normalization, node association, historical storage, missing data detection, anomaly detection, alert management, and system audit logging.



### 3.5 Visualization & Management Layer – Dashboard Layer

Supports **Home Assistant** or a standalone Dashboard interface providing:



* Real-time and historical data visualization for all sensor nodes

* Communication status, battery voltage, last measurement, and last seen timestamps

* Offline/unavailable node indicators

* Remote configuration of measurement intervals and alert thresholds

* Direct command dispatch to edge nodes and system event log viewing



---



## 4. Hardware Requirements – Edge Nodes



### 4.1 Main Controller (`ESP32-S3`)

* Ultra-low-power sleep modes

* Interfaces: `GPIO`, `I2C`, `SPI`, `UART`, and hardware interrupts

* Non-volatile configuration storage (NVS / Flash)

* OTA / Serial firmware upgrade support

* Interfacing with the MeshCore radio module



### 4.2 Communication Module

Compatible with the selected MeshCore implementation. If **LoRa** is used, the following parameters must be defined:

* Transceiver model, frequency band, bandwidth, and spreading/transmission parameters

* Transmit power and receiver sensitivity

* Antenna type and ESP32-S3 interface (`SPI` / `UART`)

* Power consumption profiles (TX, RX, Standby/Sleep)

* Compliance with local spectrum regulations



### 4.3 Sensor Interfaces

Standardized interfaces with strict architectural separation between:

1. **Driver Layer**

2. **Data Acquisition Layer**

3. **Data Processing Layer**

4. **Data Transmission Layer**



### 4.4 Power Supply System

* **Evaluated Sources:** Li-Ion, LiPo, AA, primary Lithium batteries, or Solar harvesting with rechargeable storage.

* **Defined Metrics:** Operating voltage, capacity (mAh), sleep/measurement/TX/RX currents, voltage monitoring, over-discharge protection, and replacement/charging ergonomics.



### 4.5 Enclosure and Environmental Conditions

Defined according to deployment environment: IP rating (water/dust resistance), operating temperature range, UV protection, condensation protection, mechanical durability, battery access, and mounting provisions (wall, pole, surface).



---



## 5. Software Requirements – Edge Node



### 5.1 Modular Firmware Architecture



    +---------------------------------------------------------------+

    |                        System Manager                         |

    +---------------+---------------+---------------+---------------+

    | Power Manager | Sensor Mgr    | Mesh Comm Mgr | Data Proc Mgr |

    +---------------+---------------+---------------+---------------+

    | Device ID Mgr | Config Mgr    | Diagnostics   | FW Update Mgr |

    +---------------+---------------+---------------+---------------+



### 5.2 Operational Duty Cycle

1. **Wake up** from sleep mode

2. **Health check** (system & battery verification)

3. **Acquire** sensor readings

4. **Process** measurements & evaluate event thresholds

5. **Construct** data payload

6. **Transmit** according to communication policy

7. **Receive** incoming queued commands (if applicable)

8. **Update** internal status metrics

9. **Return** to deep sleep mode



### 5.3 Power Management Strategies

* Deep sleep utilization between cycles

* Selective sensor power gating (powering sensors only during acquisition)

* Disabling unused MCU peripherals

* Minimizing active MCU time, transmission frequency, and payload size

* Adaptive reporting frequency based on battery voltage state



---



## 6. Communication and Network Requirements



### 6.1 Network Topology

Combines sleeping edge nodes, always-on Relay nodes, and Gateways.



### 6.2 Message Types



| Message Type | Description |

| :--- | :--- |

| `SENSOR_DATA` | Periodic or event-driven sensor telemetry |

| `DEVICE_STATUS` | General node health and operational state |

| `BATTERY_STATUS` | Battery voltage and charge level report |

| `HEARTBEAT` | Keep-alive / network presence announcement |

| `CONFIG_UPDATE` | Remote parameter and duty-cycle update |

| `COMMAND` | Direct control instruction to an edge node |

| `ACK` | Message receipt acknowledgment (where supported) |

| `ERROR` | Local hardware or software fault report |

| `NETWORK_STATUS` | Routing, link quality, and mesh health metrics |



### 6.3 Payload Data Structure

A compact binary format will be evaluated to minimize airtime. Proposed fields:

* `Device ID` | `Message ID` | `Message Type` | `Timestamp` | `Sequence Number`

* `Sensor ID` | `Sensor Value` | `Battery Voltage` | `Firmware Version` | `Status Code`



### 6.4 Reliability & Traffic Management

* Handling packet loss, duplicates, delayed packets, temporary disconnections, and network congestion.

* Policies for ACKs, retry counts, message TTL (Time-To-Live), and QoS prioritization (e.g., emergency alerts vs. routine periodic telemetry).



---



## 7. Gateway Requirements



* **7.1 Core Role:** Protocol bridge between the MeshCore wireless network and the upstream IoT infrastructure.

* **7.2 Interfaces:** MeshCore (wireless side), MQTT (IoT broker side), optional HTTP API, local management interface, and local storage.

* **7.3 Store-and-Forward Buffering:** Local message retention during upstream network/server outages, flushing automatically upon reconnection.

* **7.4 Self-Monitoring:** Reports MeshCore link status, active node count, RX/failed packet counters, uptime, memory/storage usage, and broker connection state.



---



## 8. Dashboard and System Management



* **8.1 Node Entity View:** Displays Node Name, ID, Type, attached sensors, current readings, battery voltage, link status, last seen timestamp, and firmware version.

* **8.2 Administration:** Provisioning/adding nodes, naming, grouping, parameter tuning, offline node detection, decommissioning, and historical charting.

* **8.3 Alerting Engine:** Configurable triggers for:

  * 🪫 Low battery warning

  * 🔌 Communication loss / missed reporting window

  * ⚠️ Out-of-bounds sensor values

  * 🛠️ Node or Gateway hardware/software faults



---



## 9. Information Security



> [!CAUTION]

> Built-in security capabilities of the chosen MeshCore implementation must be verified rather than assuming they automatically cover all system requirements.



* Unique cryptographic or hardware ID per node

* Node authentication and controlled onboarding/provisioning workflow

* Command verification and protection against unauthorized dispatch

* Payload encryption (aligned with MeshCore capabilities)

* Replay attack protection (sequence numbers / timestamps)

* Secure key storage in non-volatile memory

* Administrative audit logging



---



## 10. Performance Requirements



Target thresholds will be quantified during detailed engineering design across the following KPIs:

* Maximum supported edge nodes per network

* Point-to-point range and maximum multi-hop depth

* End-to-end message delivery latency and Packet Delivery Ratio (PDR)

* Network recovery time post-outage

* Battery operational lifetime and average daily energy consumption (mWh/day)

* Command response latency

* Hourly message throughput and daily data volume



---



## 11. Testing and Validation



### 11.1 Edge Node Testing

- [ ] Sensor reading accuracy and validation

- [ ] Sleep mode current draw and power profiling

- [ ] RF transmission and reception verification

- [ ] Wake-from-sleep reliability and fault recovery



### 11.2 Network Testing

- [ ] Point-to-point and multi-node communication

- [ ] Multi-hop Relay forwarding and node-loss failover

- [ ] High-traffic load testing and packet loss handling

- [ ] New node onboarding under live conditions



### 11.3 Gateway Testing

- [ ] Packet ingestion and MQTT publishing

- [ ] Upstream disconnection local buffering and recovery flush

- [ ] Bidirectional command dispatch to edge nodes



### 11.4 Full System Field Testing

- [ ] Continuous long-term operation and battery drain validation

- [ ] Weak-signal and varying environmental condition resilience

- [ ] High node-count scalability and end-to-end data integrity



---



## 12. Maintenance and Upgrade Requirements



* OTA / Field firmware upgrade capability and version tracking

* Outdated firmware detection across the fleet

* Remote configuration updates, backup, and restore

* Fault logging and plug-and-play replacement of defective nodes without network redesign



---



## 13. Future Extensions



* Additional sensor types and microcontroller families

* Multi-Gateway and multi-zone deployments

* Solar energy harvesting integration and predictive power management

* Automated anomaly detection and advanced analytics

* Third-party integrations and centralized fleet management portal



---



## 14. Open Issues for Decision



The following architectural questions must be resolved prior to finalizing the detailed engineering specification:



- [ ] **1.** Will communication strictly use LoRa via MeshCore?

- [ ] **2.** Which specific RF transceiver module will interface with the ESP32-S3?

- [ ] **3.** Will all edge nodes be based exclusively on the ESP32-S3?

- [ ] **4.** Can any edge node act as a Relay, or will Relay nodes use dedicated hardware/power?

- [ ] **5.** Will all battery-powered sensing nodes utilize Deep Sleep?

- [ ] **6.** What is the exact target battery operational lifetime (e.g., months/years)?

- [ ] **7.** How many total edge nodes are expected in the initial and final network?

- [ ] **8.** What is the required line-of-sight and obstructed communication range?

- [ ] **9.** Will the deployment be indoor, outdoor, or mixed?

- [ ] **10.** Will the Gateway be an ESP32-S3, a Raspberry Pi, or a combined architecture?

- [ ] **11.** Will Home Assistant serve as the primary management platform?

- [ ] **12.** Is a custom standalone Dashboard required instead of (or alongside) Home Assistant?

- [ ] **13.** Is bidirectional command dispatch from the Dashboard to sleeping sensors required?

- [ ] **14.** Is real-time bidirectional communication required, or is polling/wake-window reception sufficient?

- [ ] **15.** Must the system operate and retain data locally without an active internet connection?



---



## 15. Proposed Milestones



| Phase | Milestone | Key Deliverables |

| :--- | :--- | :--- |

| **Phase A** | **Specification** | Use cases, network topology, hardware selection, power budget, and interface protocols. |

| **Phase B** | **Single Node Prototype** | ESP32-S3 bring-up, sensor & RF module integration, MeshCore implementation, and power profiling. |

| **Phase C** | **Network Prototype** | Multi-node mesh connectivity, Relay forwarding, stability testing, and link-loss recovery. |

| **Phase D** | **Gateway** | Gateway bridge firmware/software, MQTT integration, local buffering, and bidirectional comms. |

| **Phase E** | **Dashboard** | Home Assistant / standalone UI integration, telemetry views, battery monitoring, and alerting. |

| **Phase F** | **Pilot Deployment** | Field installation, range validation, long-term battery testing, and pre-production refinement. |



---



## 16. Summary



The system is designed as a distributed, modular, and ultra-low-power sensor network in which autonomous **ESP32-S3** edge nodes perform local measurements and route telemetry via **MeshCore** to a central **Gateway**, which bridges the data to a management and visualization platform.



This document serves as the baseline specification for detailed engineering design, quantification, implementation, and system validation.
