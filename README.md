<div align="center">

# ☀️ Solaris Net

### Distributed Low-Power IoT Sensor Network

A modular, energy-efficient, and resilient wireless IoT sensor network based on ESP32-S3 microcontrollers and MeshCore communication.

Solaris Net aims to provide long-range, multi-hop wireless connectivity between autonomous sensor nodes, enabling distributed environmental monitoring without requiring Wi-Fi connectivity at every node.

The system is designed to collect sensor data, transmit it through a wireless mesh network, and deliver it to a centralized monitoring platform using an ESP32-S3 gateway and Home Assistant.

</div>

---

## 📌 Project Information

| Parameter | Description |
| :--- | :--- |
| **Project Name** | Solaris Net |
| **Project Type** | Distributed IoT Sensor Network |
| **Main Controller** | ESP32-S3 |
| **Wireless Communication** | MeshCore / LoRa |
| **Gateway** | ESP32-S3 |
| **Data Communication** | MQTT / HTTP API |
| **Monitoring Platform** | Home Assistant |
| **Current Version** | 0.1 |
| **Project Status** | Requirements & Architecture Planning |

> **Development Status:** Solaris Net is currently in the requirements and system architecture planning stage. The features and capabilities described in this document represent project objectives and have not yet been fully implemented or experimentally verified.

---

## 👥 Project Team

**Developed by:** Oshri Zalman, Weaam Mishleb, Yair Cohen, Ron Perelman, Ariel Swissa.

The project is developed as part of an academic engineering project.

---

## 🎯 Project Overview

Solaris Net is designed to address the need for autonomous, low-power sensor networks capable of operating across large areas where conventional Wi-Fi infrastructure may be unavailable, unreliable, or unsuitable.

The network consists of three primary node types:

- **Edge Nodes:** Battery-powered devices responsible for collecting sensor measurements and transmitting telemetry.
- **Relay Nodes:** Continuously active devices that forward messages between nodes, extending network coverage through multi-hop communication.
- **Gateway Node:** An ESP32-S3-based device that connects the wireless mesh network to external monitoring and management services.

Collected data is forwarded to Home Assistant, where users can monitor sensor readings, track device health, manage network nodes, and receive alerts.

### Main Design Goals

- ⚡ **Low Power Consumption:** Deep-sleep operation, optimized wake-up cycles, battery monitoring, and optional solar energy harvesting.
- 🌐 **Extended Connectivity:** Multi-hop wireless communication through MeshCore-compatible relay nodes.
- 🧩 **Modular Architecture:** Independent hardware, firmware, communication, and application layers.
- 🛡️ **Reliability & Security:** Device authentication, secure communication, message validation, and recovery mechanisms.
- 📊 **Centralized Monitoring:** Integration with Home Assistant for telemetry visualization, device management, and alerts.
- 🔧 **Scalability:** Support for additional sensor types and network nodes without redesigning the entire system.

---

## 🏗️ System Architecture

The system is organized into five logical layers:

### System Architecture Diagram

```text
       ┌──────────────────────────────┐
       │       EDGE SENSOR NODES      │
       │                              │
       │  ESP32-S3 + Sensors + Battery│
       └──────────────┬───────────────┘
                      │
                 MeshCore / LoRa
                      │
       ┌──────────────▼───────────────┐
       │        MESH NETWORK          │
       │                              │
       │    Active Relay Nodes        │
       │    Multi-Hop Communication   │
       └──────────────┬───────────────┘
                      │
                 MeshCore / LoRa
                      │
       ┌──────────────▼───────────────┐
       │         GATEWAY NODE         │
       │                              │
       │  ESP32-S3 + Packet Buffer    │
       │  Mesh-to-MQTT Bridge         │
       └──────────────┬───────────────┘
                      │
                  MQTT / HTTP
                      │
       ┌──────────────▼───────────────┐
       │      DATA MANAGEMENT         │
       │                              │
       │  Data Ingestion & Storage    │
       │  Validation & Processing     │
       └──────────────┬───────────────┘
                      │
       ┌──────────────▼───────────────┐
       │       HOME ASSISTANT         │
       │                              │
       │  Dashboard / History / Alerts│
       │  Device & Network Management │
       └──────────────────────────────┘
```

### System Layers

| Layer | Responsibilities |
| :--- | :--- |
| **Sensor Layer** | Sensor acquisition, data validation, power management, and device health monitoring. |
| **Mesh Network Layer** | Multi-hop forwarding, node communication, message delivery, and link monitoring. |
| **Gateway Layer** | Mesh-to-MQTT communication, packet validation, timestamping, and offline buffering. |
| **Data Management Layer** | Data ingestion, normalization, storage, and monitoring. |
| **Application Layer** | Home Assistant dashboards, alerts, telemetry visualization, and remote management. |

> **Important architectural distinction:** Edge nodes are optimized for low-power operation and may spend most of their time in deep sleep. Relay nodes are intended to remain available for message forwarding. The gateway provides connectivity to external services but is not intended to be a mandatory intermediary for all communication between mesh nodes.

---

## 🔌 Hardware & Technologies

### Core Hardware

| Component | Purpose |
| :--- | :--- |
| **ESP32-S3** | Main processing and control unit |
| **LoRa Transceiver** | Long-range wireless communication |
| **Sensors** | Environmental and application-specific measurements |
| **Battery System** | Autonomous power supply |
| **Power Management Circuit** | Voltage monitoring and power regulation |
| **Optional Solar Panel** | Renewable energy harvesting |
| **Antenna** | Wireless communication and coverage |
| **Protective Enclosure** | Environmental protection for outdoor deployment |

*Final hardware selections and specifications are subject to validation.*

### Software & Communication Technologies

| Technology | Application |
| :--- | :--- |
| **ESP32-S3** | Embedded processing |
| **MeshCore** | Wireless mesh communication |
| **LoRa** | Long-range RF communication |
| **MQTT** | Telemetry and command communication |
| **HTTP / API** | External service integration where required |
| **Home Assistant** | Monitoring and device management |
| **ESP-IDF / Arduino Framework** | Firmware development (to be finalized) |

---

## 💻 Firmware Architecture

The firmware is planned as a modular system composed of independent services:

- **System Manager:** Initialization and system-level control.
- **Power Manager:** Battery monitoring and sleep management.
- **Sensor Manager:** Sensor configuration and data acquisition.
- **Mesh Communication:** Wireless communication and message handling.
- **Data Processing:** Validation and processing of sensor measurements.
- **Device Identity:** Unique device identification.
- **Configuration Manager:** Local and remote configuration.
- **Diagnostics:** Error reporting and device health monitoring.
- **OTA Update:** Firmware update management.

### Sensor Data Flow

The sensor processing pipeline follows a layered architecture:

```text
Sensor Driver
     |
     v
Data Acquisition
     |
     v
Data Processing
     |
     v
Data Validation
     |
     v
Mesh Transmission
```

This separation allows additional sensor types to be integrated without modifying the communication infrastructure.

### Typical Edge Node Operation

1. Wake up from deep sleep.
2. Check system health and battery status.
3. Acquire sensor measurements.
4. Validate and process the collected data.
5. Evaluate reporting conditions and thresholds.
6. Transmit telemetry through the mesh network.
7. Check for pending commands during the configured receive window.
8. Return to deep sleep.

---

## 📡 Communication & Data Management

The system is designed to use compact binary messages to minimize wireless transmission time and energy consumption.

### Planned Message Types

| Message Type | Description |
| :--- | :--- |
| `SENSOR_DATA` | Sensor measurements |
| `DEVICE_STATUS` | General device health |
| `BATTERY_STATUS` | Battery voltage and status |
| `HEARTBEAT` | Periodic node availability |
| `CONFIG_UPDATE` | Configuration updates |
| `COMMAND` | Remote control instructions |
| `ACK` | Message acknowledgment |
| `ERROR` | Error and fault reporting |
| `NETWORK_STATUS` | Network and connection information |

Additional communication requirements include message acknowledgment policies, retry mechanisms, duplicate suppression, message prioritization, and time-to-live management.

The final packet structure and communication policies will be defined in the SRS.

---

## 🖥️ Gateway & Home Assistant Integration

The gateway is responsible for connecting the wireless mesh network to the central monitoring platform.

### Gateway Responsibilities

- Receive and validate incoming mesh messages.
- Translate mesh messages into MQTT-compatible data.
- Forward telemetry to the central platform.
- Temporarily store messages during upstream connectivity failures.
- Forward queued messages after connectivity is restored.
- Support bidirectional communication and remote commands.
- Monitor gateway health and network statistics.

### Home Assistant Dashboard

Home Assistant will provide a centralized interface for monitoring and managing the network.

Planned dashboard capabilities include:

- Real-time sensor measurements.
- Historical sensor data and trends.
- Device identification and status.
- Battery voltage and power monitoring.
- RSSI / SNR and communication quality.
- Last-seen timestamps.
- Firmware version tracking.
- Node configuration and management.
- Alerts for low battery, communication failures, abnormal measurements, and hardware faults.

---

## 🔐 Security & Reliability

Security and reliability are important design considerations throughout the system.

Planned mechanisms include:

- Unique device identification.
- Controlled device onboarding.
- Authentication of remote commands.
- Encrypted communication where supported by the selected MeshCore implementation.
- Replay protection using sequence numbers and timestamps.
- Secure storage of device credentials.
- Message validation and duplicate detection.
- Recovery and node rejoining mechanisms.

The exact security implementation will be determined after evaluating the capabilities and limitations of the selected communication stack.

---

## 🧪 Testing & Validation

The system will undergo several validation stages to verify its functionality and performance.

### Test Categories

| Test Category | Validation Objectives |
| :--- | :--- |
| **Hardware** | Sensor operation, RF communication, power consumption, and hardware stability |
| **Power Management** | Deep-sleep current, wake-up reliability, and battery lifetime |
| **Mesh Network** | Multi-hop forwarding, packet delivery, relay behavior, and node recovery |
| **Communication** | Message integrity, acknowledgments, retries, and duplicate suppression |
| **Gateway** | MQTT publishing, offline buffering, and command forwarding |
| **Home Assistant** | Telemetry visualization, device management, and alert functionality |
| **Field Testing** | Long-term stability, RF coverage, and environmental durability |

### Planned Performance Metrics

- Maximum supported number of nodes.
- Maximum practical hop depth.
- Wireless communication range.
- Packet Delivery Ratio (PDR).
- End-to-end message latency.
- Network recovery time.
- Daily energy consumption (mWh/day).
- Estimated battery lifetime.

Performance targets will be established after the initial hardware and network experiments.

---

## 🗺️ Development Roadmap

| Phase | Description | Main Deliverables |
| :--- | :--- | :--- |
| **A** | Requirements & Specification | Finalized SRS, hardware selection, architecture, and communication design |
| **B** | Edge Node Prototype | ESP32-S3, LoRa, sensor integration, and power measurements |
| **C** | Mesh Network Prototype | Multi-node communication, relay forwarding, and range testing |
| **D** | Gateway Development | MQTT bridge, local buffering, and command handling |
| **E** | Home Assistant Integration | Dashboard, telemetry, device management, and alerts |
| **F** | Field Testing | Complete system integration, long-term validation, and optimization |

---

## 📚 Documentation

The project documentation is maintained separately from the main README.

| Document | Description |
| :--- | :--- |
| `SRS.md` | System Requirements Specification, including system requirements, architecture, communication specifications, validation, and open decisions. |
| `README.md` | Project overview, technologies, architecture, and development roadmap. |

The SRS is the primary reference for detailed system requirements and technical design decisions.

---

## 🚀 Getting Started

The repository currently focuses on system requirements, architecture, and project documentation.

A complete firmware implementation, simulator, and Home Assistant deployment are not yet available.

To begin development:

1. Review the System Requirements Specification.
2. Finalize the ESP32-S3 and LoRa hardware configuration.
3. Verify MeshCore compatibility with the selected hardware.
4. Establish basic communication between two nodes.
5. Develop and test the edge-node firmware.
6. Extend the system with relay nodes and multi-hop communication.
7. Implement the gateway and MQTT integration.
8. Integrate the system with Home Assistant.

---

## 📌 Current Open Decisions

The following design decisions remain under investigation:

- Exact LoRa transceiver and antenna selection.
- Relay node power architecture.
- Target network size and communication range.
- Required battery lifetime and power budget.
- Sleeping-node communication and command reception strategy.
- Final binary message format.
- Offline operation and message recovery policies.
- Security implementation and key management.

These decisions are tracked and will be finalized throughout the specification and prototyping phases.

---

## 📄 Project Summary

Solaris Net aims to demonstrate a distributed, energy-efficient IoT sensor network combining ESP32-S3 embedded systems, MeshCore wireless mesh communication, and Home Assistant integration.

The project focuses on developing a modular and resilient infrastructure for autonomous sensing, long-range communication, centralized monitoring, and intelligent device management.

---

<p align="center">
  <strong>Solaris Net — Connecting Sensors, Extending Possibilities.</strong>
</p>
