# Solaris Net

**A distributed, low-power IoT sensor network using ESP32-S3 and MeshCore.**

> **Project status:** Requirements and architecture planning (SRS v0.1 draft). The capabilities described below are **project goals**, not completed or verified features.

## Overview

Solaris Net aims to connect autonomous sensor nodes over a long-range, multi-hop wireless mesh without requiring Wi-Fi on every node. Battery-powered edge nodes collect measurements and health information, active relay nodes forward packets, and a dedicated ESP32-S3 gateway bridges the mesh to a central **Home Assistant** dashboard through **MQTT** (with HTTP/API integration where appropriate).

The design prioritizes:

- **Low power:** deep sleep, sensor power gating, battery-aware reporting, and optional solar energy harvesting.
- **Resilience:** multi-hop relaying, node rejoin, configurable retries, and gateway buffering during upstream outages.
- **Modularity:** separate sensor drivers, firmware services, mesh transport, gateway integration, and UI.
- **Security:** authenticated devices and commands, encrypted payloads where supported, replay protection, and secure credential storage.
- **Observability:** node health, power status, link quality, telemetry history, and alerts.

The detailed requirements and open decisions are maintained in [SRS.md](./SRS.md).

## Proposed system architecture

```text
  ESP32-S3 Edge Nodes (sensors, power monitoring, optional solar)
                 │
          MeshCore / LoRa RF
                 │
       Active Mesh Relay Nodes
                 │
          MeshCore / LoRa RF
                 │
        ESP32-S3 Gateway
      (packet validation + buffer)
                 │
                MQTT
                 │
      Data ingestion and storage
                 │
           Home Assistant
    (dashboard, alerts, commands)
```

The mesh is intended to support **node-to-node communication through relays**; the gateway is a bridge to management services, not a requirement for every mesh packet to travel between nodes. An edge node may sleep to save energy, while a relay must be available to forward traffic. Connectivity and routing behavior will be validated experimentally.

### Responsibilities by layer

| Layer | Planned responsibilities |
| --- | --- |
| **Edge nodes** | Acquire/validate sensor readings, monitor battery and faults, manage wake/sleep cycles, publish telemetry, receive queued commands. |
| **MeshCore network** | Node discovery, multi-hop forwarding, retries, duplicate suppression, traffic prioritization, RSSI/SNR monitoring. |
| **Gateway** | Bridge mesh packets to MQTT, validate and timestamp messages, buffer data through upstream outages, forward commands back to nodes. |
| **Data layer** | Normalize, store, and audit incoming data; identify missing or abnormal measurements. |
| **Home Assistant** | Display live/historical telemetry and node health, configure nodes, dispatch commands, and issue alerts. |

## Hardware concept

| Component | Purpose |
| --- | --- |
| ESP32-S3 microcontroller | Local processing, GPIO/I2C/SPI/UART connectivity, firmware and power management. |
| MeshCore-compatible LoRa radio and antenna | Long-range wireless communication between nodes and relays. |
| Application-specific sensors | Measurement inputs through a replaceable sensor interface. |
| Battery and protection circuitry | Autonomous operation, voltage measurement, and over-discharge protection. |
| Optional solar panel and charging/power-management circuitry | Energy harvesting for field deployment. |
| Weather-resistant enclosure | Outdoor mounting and protection against UV, moisture, and condensation. |

**Hardware choices are not finalized.** The SRS still requires confirmation of the transceiver, antenna, relay power source, node count, operating range, and battery-life targets. RF configuration must match the actual hardware and comply with local spectrum regulations. Battery charging and solar hardware must be designed and validated for the chosen battery chemistry.

## Firmware and communication

Planned edge-node modules:

`System` · `Power` · `Sensor` · `Mesh Comm` · `Data Processing` · `Device ID` · `Config` · `Diagnostics` · `OTA Update`

Sensor processing is layered as **Driver → Acquisition → Processing → Transmission** so new sensors can be integrated without rewriting the network layer.

Typical low-power operation:

1. Wake and check system/battery health.
2. Read, validate, and process sensor measurements.
3. Evaluate thresholds and reporting policy.
4. Transmit the payload over the mesh.
5. Check for queued commands during a defined receive window.
6. Enter deep sleep.

### Proposed payload

The SRS calls for compact **binary** packets to minimize radio airtime:

```text
Device ID | Msg ID | Msg Type | Timestamp | Seq Num |
Sensor ID | Sensor Value | Battery V | FW Ver | Status Code
```

Message types: `SENSOR_DATA`, `DEVICE_STATUS`, `BATTERY_STATUS`, `HEARTBEAT`, `CONFIG_UPDATE`, `COMMAND`, `ACK`, `ERROR`, and `NETWORK_STATUS`.

Reliability features to define and test include acknowledgment policies, retry limits, message time-to-live, and higher priority for critical alerts. **The byte-level schema, routing configuration, and command-wake strategy are not yet finalized.**

## Gateway and dashboard

The planned gateway runs on an ESP32-S3 and connects the RF mesh to Home Assistant over MQTT. It should:

- Publish normalized telemetry and gateway diagnostics.
- Buffer incoming packets in non-volatile storage during upstream disconnections, then flush them when connectivity returns.
- Support authenticated, bidirectional commands to edge nodes.
- Report active-node count, packet receive/failure counters, uptime, memory usage, and mesh health.

The **Home Assistant dashboard** is intended to show node name/ID, sensor readings, battery voltage/charge state, RSSI/SNR, last-seen time, and firmware version. Planned controls include provisioning, grouping, reporting interval adjustments, and commands. Planned alerts cover low battery, missed check-ins, out-of-range readings, and hardware faults.

These features are **requirements**, not a claim that a working dashboard or gateway is already available.

## Security and reliability

The SRS specifies unique device identities, controlled onboarding, command authentication, payload encryption (subject to verification of MeshCore capabilities), replay protection using sequence numbers/timestamps, and secure key storage in ESP32-S3 NVS.

Validation will cover:
- Sensor accuracy, deep-sleep current, RF TX/RX, wake reliability, and fault recovery.
- Multi-hop relay forwarding, failed-node recovery, high-traffic behavior, deduplication, and node onboarding.
- MQTT publishing, offline buffering/replay, and reverse command delivery.
- Long-duration power consumption, weak-signal operation, environmental durability, and end-to-end data integrity.

### Planned performance metrics

- Maximum supported nodes and hop depth
- Point-to-point radio range
- Packet Delivery Ratio (PDR)
- End-to-end latency and recovery time
- Daily energy use (`mWh/day`) and battery lifetime

No benchmark results or target thresholds have been established yet.

## Roadmap

| Phase | Goal |
| --- | --- |
| **A — Specification** | Finalize radio hardware, power budget, topology, and binary packet format. |
| **B — Node prototype** | Bring up ESP32-S3, radio, and sensor; integrate MeshCore; measure sleep current. |
| **C — Mesh prototype** | Demonstrate multi-node routing, relays, failover, and range. |
| **D — Gateway** | Build the ESP32-S3 MQTT bridge, local buffer, and command forwarding. |
| **E — Home Assistant** | Integrate entities, historical views, link/battery monitoring, and alerts. |
| **F — Field pilot** | Validate the complete deployment and tune it for real-world conditions. |

## Getting started

**This repository currently contains the SRS and project documentation; it does not yet provide a complete firmware build, simulator, or dashboard deployment.**

1. Read [SRS.md](./SRS.md) for the requirements and design decisions.
2. Confirm the exact ESP32-S3/LoRa board revision, radio band, antenna, and power architecture.
3. Select and validate the MeshCore configuration for the chosen hardware.
4. Begin with basic board communication, then two-node RF tests, before developing relays and gateway services.
5. Add reproducible firmware build and Home Assistant setup instructions as those components are implemented.

## Open decisions

- Exact RF transceiver, antenna, and power arrangement for relay nodes
- Intended number of nodes, range, deployment environment, and battery lifetime
- Sleeping-node receive windows vs. always-listening commands
- Offline behavior and the final binary packet schema

These remain tracked in the [SRS open decisions and milestones](./SRS.md#7-open-decisions--project-roadmap).

## Documentation

- [System Requirements Specification (SRS)](./SRS.md) — source of truth for project scope, architecture, requirements, validation, and roadmap.

---

**Solaris Net** — planning a modular, resilient, energy-aware mesh sensor network.
