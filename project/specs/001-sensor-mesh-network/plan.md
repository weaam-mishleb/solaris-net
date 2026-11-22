# Implementation Plan: Solaris Net End-to-End Sensor Mesh Network

**Branch**: `001-sensor-mesh-network` | **Date**: 2026-11-21 (rev. 2: Phase A detail, constitution v2.0.0) | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/001-sensor-mesh-network/spec.md`, plus the Phase A
technical plan input for the Data & Home Assistant layer (contracts, local stack, alert policy).

## Summary

Build a three-role ESP32-S3 firmware family (Sleeping Edge, Relay, Gateway) on MeshCore/LoRa,
a shared compact binary protocol ("Solaris Protocol v1"), a Gateway that bridges to MQTT with
a persistent outage buffer and command queue, a small ingest service for timestamp-correct
history, and a Home Assistant package (MQTT Discovery entities, dashboards, alerts, controls).
See [research.md](research.md).

**This revision details SRS Phase A (Specification) for the Gateway ↔ Data & HA boundary.**
Phase A freezes the upstream contract before any firmware exists, so that the Gateway (Yair)
and the Data & HA layer (Ron) can build in parallel against the same fixtures:

1. A reproducible local stack: Mosquitto 2.1 (MQTT 1883 + WebSockets 9001) and Home Assistant
   Container 2026.11 on a dedicated Docker bridge network, with persistent volumes.
2. Machine-checkable MQTT contracts: JSON Schemas (Draft 2020-12) for all 9 message types,
   Gateway diagnostics, and the command channel (request + lifecycle), with valid and invalid
   example payloads and a validation script. The same fixtures feed the Phase B simulator.
3. The HA MQTT Discovery contract and a human-readable contract summary for sign-off.
4. A formal alert policy (types, default thresholds, offline-timeout formula, audit event
   schema) and a base HA package implementing it.

## Technical Context

**Language/Version**: C++17 (firmware, Arduino-ESP32 3.x on ESP-IDF 5.x); Python 3.12
(contract validation, tools, ingest service); Home Assistant YAML (2026.11).

**Primary Dependencies**: MeshCore, RadioLib, PlatformIO, ESP-IDF APIs (`esp_sleep`, NVS w/
encryption, `esp_ota_ops`, `esp-mqtt`), LittleFS. Phase A stack: `eclipse-mosquitto:2.1.2`,
`ghcr.io/home-assistant/home-assistant:2026.11.2`, Docker Compose v2, Python `jsonschema==4.25.1`
(exact tags re-checked at implementation, see R19). Later: `paho-mqtt`, `influxdb-client`, `pytest`.

**Storage**: Node — NVS + RTC memory. Gateway — NVS (allowlist, configs, command queue) +
LittleFS ring buffer (1 MB). Platform — Mosquitto persistence (`docker/mosquitto/data`), HA
config/recorder (`docker/homeassistant/config`); InfluxDB from Phase E.

**Testing**: Phase A — `contracts/validate_examples.py` (every valid example passes, every
invalid example fails, topic ↔ payload consistency), `hass --script check_config` on the HA
package, fixture replay through Mosquitto to trigger each alert. Later phases: PlatformIO
`native` + Unity, pytest, golden vectors, HIL, SMU power profiling.

**Target Platform**: ESP32-S3 + SX126x-class LoRa (OD-1); Phase A stack runs on any Docker host
(Windows/macOS/Linux) on the LAN.

**Project Type**: Embedded firmware (multi-target) + host tools/service + HA configuration.

**Performance Goals**: PDR ≥ 95% routine / 99% alerts; p95 latency ≤ 30 s up to 4 hops;
recovery ≤ 5 min; 50 nodes; ≤ ~5.5 mWh/day edge @ 15 min (SC-001..006). Phase A adds the
fields that make these measurable upstream (`gw_rx_ts`, `pub_ts`, `epoch`/`seq`, `buffered`).

**Constraints**: Offline-capable (no cloud, OD-6); single Gateway; no secrets in MQTT payloads
(FR-038); JSON only upstream of the Gateway; all MQTT timestamps ISO-8601 UTC with ms (R15).

**Scale/Scope**: Pilot 50 nodes, ≤ 4 hops, ~4,800 frames/day (≈ 10k MQTT messages/day incl.
presence). Phase A scope: contracts + local stack + alert policy; no firmware.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*
Evaluated against constitution **v2.0.0** (the rev. 1 check used v1.0.0 and is replaced).

| # | Principle | Pre-research | Post-design | Evidence |
|---|---|---|---|---|
| I | Contracts First | PASS (action) | PASS (pending sign-off) | MQTT contract rewritten for the `nodes/` topic layout (R14) → needs **Yair + Ron** approval in the PR. Command channel contract gets its first file (`contracts/mqtt-downlink.schema.json` + `contracts/README.md`) → needs **Oshri, Viam, Yair, Ron**. Open questions recorded in the contract (ACK result codes, R17) |
| II | Work Against Mocks | PASS | PASS | `contracts/examples/valid/*` are the Gateway mock's outputs; `examples/invalid/*` MUST be rejected; Phase B simulator publishes the same files (R20) |
| III | Single Source of Truth | PASS | PASS | Payload shapes and topic templates live only in the two schemas (`x-solaris-topic` per message def, R18); the validator and simulator read them; the HA package keeps topic filters in one YAML anchor block |
| IV | Layer Ownership | **FAIL → fixed** | PASS | Input asked for `homeassistant/packages/`; Ron's owned folder is `ha/`. Plan uses `ha/packages/solaris_alerts.yaml` (R21). `contracts/` is jointly owned by the reviewers; `docker/`, `docs/`, `ha/` are Ron's |
| V | Reproducible Environments | PASS | PASS | Exact image tags, `jsonschema` pinned in `contracts/requirements.txt`, `docker/.env.example`, Mosquitto `passwd`/`acl` generated from documented commands and git-ignored, README in each new top-level folder |
| VI | Observability & Integrity | PASS | PASS | Every node message carries `device_id`, `epoch`, `seq`, `node_ts`, `gw_rx_ts`, `pub_ts`; `buffered` flag; Gateway counters in `status` (R15, R16) |
| VII | Simplicity | PASS | PASS | No custom HA integration, no ingest service in Phase A; alerts are generic automations over MQTT triggers, no per-node YAML (R22) |
| VIII | Measurable Outcomes | PASS | PASS | Data & HA layer KPI: **end-to-end latency** (`pub_ts − node_ts`, `gw_rx_ts − node_ts`) and **PDR** from `seq` gaps; alert latency for SC-008 |

**Open items carried (not blocking Phase A)**: TODO(TEAM) — input names "Weaam" as a
reviewer; the constitution names the Mesh owner "Viam". Confirm they are the same person
before collecting sign-off. TODO(CONTRACT_FILES) — after sign-off, amend the constitution's
contract table to point at `contracts/` (constitution amendment, majority vote).

**Gate: PASS** (IV resolved by folder mapping; I requires the sign-offs above before merge).

## Project Structure

### Documentation (this feature)

```text
specs/001-sensor-mesh-network/
├── plan.md              # This file
├── research.md          # Phase 0 (R1–R13 system, R14–R22 Phase A upstream)
├── data-model.md        # Phase 1 (+ MQTT envelope, alert & audit entities)
├── quickstart.md        # Phase 1 (+ Phase A stack validation)
├── contracts/
│   ├── binary-protocol.md   # over-the-air (unchanged)
│   ├── mqtt-topics.md       # upstream design, v1 `nodes/` layout (rewritten)
│   └── home-assistant.md    # UI/alerts/controls (paths updated)
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks — STALE, regenerate after this plan
```

### Source Code (repository root = `project/`)

```text
contracts/                        # jointly owned (Yair, Ron; command channel: + Oshri, Viam)
├── README.md                     # human-readable summary for sign-off
├── mqtt-uplink.schema.json       # 7 node→platform types + Gateway status
├── mqtt-downlink.schema.json     # COMMAND / CONFIG_UPDATE requests + cmd_status lifecycle
├── mqtt-discovery.md             # HA discovery topic templates and entity map
├── requirements.txt              # jsonschema==4.25.1
├── validate_examples.py          # validates examples/ against schemas + topic templates
└── examples/
    ├── valid/                    # ≥ 1 per message type, incl. buffered + offline-LWT cases
    └── invalid/                  # each violates exactly one rule (named in the file)

docker/                           # Ron
├── README.md
├── docker-compose.yml            # mosquitto + homeassistant on bridge net `solaris-net`
├── .env.example                  # TZ, HA port, MQTT usernames (no passwords)
├── mosquitto/
│   ├── config/mosquitto.conf     # committed; passwd + acl generated, git-ignored (acl.example committed)
│   └── data/                     # persistence volume, git-ignored
└── homeassistant/
    └── config/                   # volume; only configuration.yaml committed
        └── configuration.yaml    # `packages: !include_dir_named packages`

ha/                               # Ron — mounted read-only at /config/packages
├── README.md
└── packages/
    └── solaris_alerts.yaml       # helpers (defaults), template sensors, alert automations

docs/                             # Ron (project-level docs, not ../docs SRS)
└── alert-policy.md               # alert types, thresholds, offline formula, audit schema

firmware/  tools/                 # later phases, unchanged from rev. 1 (see research R1–R13)
```

**Structure Decision**: Contracts sit at `project/contracts/` as executable artifacts (schemas +
fixtures) shared by Gateway firmware tests, the simulator and HA. The design rationale stays in
`specs/.../contracts/`. Once the schemas are merged they are normative, and `mqtt-topics.md`
links to them rather than repeating fields. HA YAML lives in Ron's `ha/` folder and is
bind-mounted into the container, so the Docker volume holds only runtime state.

## Phase A Deliverables → Requirements

| Deliverable | Covers | Reviewers |
|---|---|---|
| `docker/docker-compose.yml` + Mosquitto/HA config | OD-6, V (reproducible), quickstart P-A1 | Ron |
| `contracts/mqtt-uplink.schema.json` | FR-015/016/017/019/020/024, VI | Yair, Ron |
| `contracts/mqtt-downlink.schema.json` | FR-023/029/030/035, OD-5 | Oshri, Viam, Yair, Ron |
| `contracts/mqtt-discovery.md` | FR-006, FR-026, SC-010 | Yair, Ron |
| `contracts/README.md` | I (sign-off record) | all reviewers above |
| `contracts/validate_examples.py` + examples | II, III; reused by Phase B simulator | Yair, Ron |
| `docs/alert-policy.md` | FR-031, FR-032 (audit), SC-008 | Ron |
| `ha/packages/solaris_alerts.yaml` | FR-031, US2 | Ron |

**Phase A exit criteria**: (1) `python contracts/validate_examples.py` exits 0; (2) `docker
compose up` gives a healthy broker and HA with the package loaded; (3) publishing the example
fixtures raises and clears each alert in `docs/alert-policy.md` (quickstart P-A3); (4) the
contract PR has the approvals listed above.

## Phase Mapping (SRS phases → user stories)

| SRS Phase | Deliverables in this plan | Stories |
|---|---|---|
| A Specification | **MQTT/command/discovery contracts + fixtures, local stack, alert policy** (this revision); research verifications (radio, payload size, MeshCore crypto, flash encryption), protocol v1 frozen, energy model | all |
| B Node Prototype | HAL, sensors pipeline, edge duty cycle, power profiling, provisioning; **MQTT simulator replaying `contracts/examples`** | US1, US5 |
| C Mesh Prototype | relay build, direct/flood routing, failover, range tests | US1, US3 |
| D Gateway | MQTT bridge (to the Phase A schemas), buffer, allowlist, command queue, diagnostics | US1, US4–US7 |
| E Home Assistant | dashboards, full controls, ingest + InfluxDB, extend `ha/packages` | US1, US2, US6–US8 |
| F Field Pilot | 30-day deployment, KPI report, OTA, backup/restore | US8, SC-011 |

## Complexity Tracking

| Item | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Separate `solaris-ingest` service + InfluxDB (Phase E) | HA recorder stores receive-time; backfilled data would be mis-timestamped (SC-007, FR-027) | HA-only: statistics import is hourly; loses resolution |
| App-level HMAC on commands on top of MeshCore crypto | MeshCore MAC is 2 bytes (R3) | MeshCore-only auth: forgeable with feasible effort |
| Gateway-derived `presence` and `cmd_status` topics (not a 1:1 frame mirror) | HA needs one retained per-node summary for last_seen/offline and one lifecycle stream for command status; discovery cannot subscribe to wildcards (R14, R17) | Deriving them in HA would need per-node template YAML (violates VII) |
| JSON Schema + validator script | Lets Gateway, simulator and HA prove conformance without each other (II, III) | Prose-only contract: drift goes undetected until integration |
