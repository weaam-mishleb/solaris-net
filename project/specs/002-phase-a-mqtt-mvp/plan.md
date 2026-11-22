# Implementation Plan: Phase A MVP – Basic MQTT Contract, Extensibility Rules, Team Docker Setup & Core Alerts

**Branch**: `002-phase-a-mqtt-mvp` | **Date**: 2026-11-21 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `specs/002-phase-a-mqtt-mvp/spec.md`

## Summary

This feature delivers the smallest Data & HA foundation the rest of the team can build against:

- **Local stack**: a pinned Docker Compose stack, Mosquitto 2.1 on 1883 with password auth
  and persistence, plus Home Assistant Container 2026.11. One command starts it.
- **Contract**: a v0.1 MQTT contract with 3 uplink types (`battery`, `heartbeat`, `location`)
  on `solaris/nodes/<device_id>/<type>`. It includes a JSON Schema, valid and invalid
  example fixtures, and a validator script.
- **Extensibility rules**: tolerant reader, additive minor versions, a topic-root bump for
  major versions, and reserved `cmd` and gateway status topics.
- **HA package**: one package that registers every new node through MQTT Discovery. It
  evaluates low-battery (warning/critical with hysteresis) and offline (`missed_reports ×
  interval`) alerts generically, with no per-node YAML.

Nodes are registered by Home Assistant, not by the publisher (research D4). Any conforming
publisher, whether a hand-run `mosquitto_pub`, the fixture publisher, or the future Gateway,
makes a device appear.

## Technical Context

**Language/Version**: Home Assistant YAML (HA 2026.11 packages, Jinja2 templates); Python 3.12
(contract validator and fixture publisher); Mosquitto config; Docker Compose v2 YAML.

**Primary Dependencies**:
- `eclipse-mosquitto:2@sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4`. This is the `:2` tag (verified with `docker manifest inspect`,
  2026-11-21) pinned to the digest of Mosquitto 2.1.4, the version it resolved to. No exact
  `2.1.x` tag is published. Bump the digest deliberately to upgrade
- `ghcr.io/home-assistant/home-assistant:2026.11.2`
- Python `jsonschema==4.25.1` and `paho-mqtt==2.1.0`, both pinned in `requirements.txt`

Verify all exact tags when implementing (research D1).

**Storage**: Mosquitto persistence (`docker/mosquitto/data/`) for retained messages and
discovery configs. HA config volume (`docker/homeassistant/config/`) for the MQTT integration,
helpers and restored entity state.

**Testing**:
- `python contracts/validate_examples.py`: every valid fixture passes and every invalid fixture
  fails, naming the field.
- HA `check_config`.
- Scripted acceptance runs from [quickstart.md](quickstart.md): fixture publishes plus checks
  of the resulting HA state.

**Target Platform**: Developer laptops (Windows 11 / macOS / Linux) with Docker Desktop or
Docker Engine. Same stack on the pilot LAN host later.

**Project Type**: Infrastructure-as-config + interface contract + HA configuration (no
application server).

**Performance Goals**:
- Discovery to visible device in ≤ 10 s (SC-004).
- Offline alert ≤ timeout + 2 min (SC-006), cleared within 10 s of the next message.
- Fresh clone to a running stack in < 15 min (SC-001).

**Constraints**:
- No secrets committed (constitution V); no anonymous broker access.
- No per-node HA YAML (constitution VII).
- Tolerant reader: consumers ignore unknown fields and sub-topics (FR-016).
- Exact version pins.

**Scale/Scope**:
- Up to 50 nodes (SRS pilot); about 3 messages per node per 15 min.
- 4 developers.
- 3 message types, 2 alert types.

No item is left as NEEDS CLARIFICATION. All were resolved in [research.md](research.md).

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design.*
Constitution **v2.0.1**.

| # | Principle | Pre-research | Post-design | Evidence / action |
|---|---|---|---|---|
| I | Contracts First | PASS (action) | PASS (action) | v0.1 contract `contracts/mqtt-v0.1.md`, reviewers Yair, Oshri, Weaam and Ron (FR-014). This is a superset of the constitution's MQTT reviewers (Yair, Ron). **Action after sign-off**: amend the constitution's contract table to point at `contracts/mqtt-v0.1.md` (TODO(CONTRACT_FILES)) |
| II | Work Against Mocks | PASS | PASS | Valid fixtures plus `simulator/publish_fixture.py` act as the Gateway mock. Invalid fixtures MUST fail the validator. HA is tested only through fixtures, with no hardware |
| III | Single Source of Truth | PASS | PASS | Payload rules: `contracts/schemas/mqtt-v0.1.schema.json` only. Topic grammar and cross-field rules: the validator's one constants block. HA topic filters and entity names: one `variables` block per automation, generated from the same names (data-model *Discovery Entity*) |
| IV | Layer Ownership | PASS | PASS | `docker/`, `ha/`, `docs/` and `simulator/` are Ron's. `contracts/` is jointly owned. The team README `../docs/README.md` is team-wide, so its change goes through a reviewed PR |
| V | Reproducible Environments | PASS | PASS | Pinned image tags and pip pins, `docker/.env.example`. `passwd`, `.env` and HA runtime state are git-ignored. Every new top-level folder gets a README |
| VI | Observability & Integrity | **FAIL → justified** | **FAIL → justified** | v0.1 messages carry `device_id` and `timestamp` but **no sequence number**; the spec keeps `seq_num` optional (team decision). HA records its own receive time for each message (data-model `NodeRecord.last_rx`). See Complexity Tracking |
| VII | Simplicity | PASS | PASS | One package, no custom integration, no extra services. Two non-obvious mechanisms are justified below |
| VIII | Measurable Outcomes | **FAIL → fixed** | PASS | The spec did not name a KPI. Added in spec Assumptions: **node count** (auto-registration, SC-004) and **recovery time / offline detection latency** (SC-006). PDR is not measurable until `seq_num` is mandatory (v0.2) |

**Gate: PASS** with one justified deviation (VI) and one spec fix (VIII).

## Project Structure

### Documentation (this feature)

```text
specs/002-phase-a-mqtt-mvp/
├── plan.md              # This file
├── research.md          # Phase 0: decisions D1–D10
├── data-model.md        # Phase 1: messages, node record, alerts, settings, discovery entities
├── quickstart.md        # Phase 1: validation scenarios Q1–Q11
├── contracts/
│   └── README.md        # pointer: the contract lives at project/contracts/mqtt-v0.1.md
├── checklists/requirements.md
└── tasks.md             # /speckit-tasks
```

### Source Code (repository root = `project/`)

```text
contracts/                              # jointly owned: Yair, Oshri, Weaam, Ron
├── README.md                           # what is here, how to validate
├── mqtt-v0.1.md                        # THE contract (sign-off section inside)
├── schemas/
│   └── mqtt-v0.1.schema.json           # JSON Schema 2020-12, $defs battery/heartbeat/location
├── examples/v0.1/
│   ├── valid/<type>__<case>.json       # {"topic","retain","payload"}
│   └── invalid/<type>__<rule>.json     # + "expect_error": "<field>"
├── requirements.txt                    # jsonschema==4.25.1
└── validate_examples.py                # schema + topic/cross-field checks, exit code

docker/                                 # Ron
├── README.md                           # start/stop/reset/ports/users/connect HA
├── docker-compose.yml                  # mosquitto + homeassistant, bridge net `solaris-net`
├── .env.example                        # TZ, MQTT_PORT, HA_PORT
├── .gitignore                          # .env, mosquitto/config/passwd, mosquitto/data/*, homeassistant/config/* except configuration.yaml
├── mosquitto/
│   ├── config/mosquitto.conf           # 1883, persistence, password_file, acl_file
│   ├── config/acl                      # users: homeassistant, publisher, observer (no secrets)
│   └── data/.gitkeep
└── homeassistant/config/
    └── configuration.yaml              # default_config + packages: !include_dir_named packages

ha/                                     # Ron; mounted read-only at /config/packages
├── README.md
└── packages/
    └── solaris.yaml                    # helpers, node registry, discovery, battery + offline alerts

simulator/                              # Ron; Phase A holds only the fixture publisher
├── README.md
├── requirements.txt                    # paho-mqtt==2.1.0
└── publish_fixture.py                  # publish one/all valid fixtures, optional ts=now

docs/                                   # Ron (project-level)
├── README.md
└── alert-policy.md                     # FR-019..FR-025 rules, defaults, examples

../docs/README.md                       # team README: 4 members (FR-026)
```

**Structure Decision**: The contract and its machine checks are kept together under
`contracts/` so all four reviewers sign one folder. Runtime config sits in Ron's `docker/`
and `ha/`. The HA package is bind-mounted, so the git-tracked YAML is what HA runs, and HA
runtime state never mixes with source. The package is named `solaris.yaml`, not
`solaris_alerts.yaml`, because it also holds discovery and the registry (research D9).

## Complexity Tracking

| Item | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| **VI deviation**: no mandatory sequence number in v0.1 | The team agreed a minimal v0.1 (spec input). `seq_num` is defined now as a reserved optional field with exact semantics and becomes mandatory in v0.2 (research D3). Until then, missing-message detection is time-based only (offline alert) | Making `seq_num` required now overrides the team decision recorded in the spec |
| HA-side discovery (HA publishes discovery configs when it first sees a `device_id`) | Lets any publisher, including hand-typed `mosquitto_pub`, register a node. Keeps the Gateway's v0.1 job to 3 topics (research D4) | Publisher-side discovery: every publisher (Gateway, simulator, dev scripts) would repeat the same 5 config templates, which breaks III |
| Node registry as one trigger-based template sensor with per-node attributes | Alerts need per-node memory (last receive time, current severity) without per-node YAML. Trigger-based template entities restore their attributes on restart (research D6) | `input_text` per node (per-node YAML); external DB/service (VII) |
