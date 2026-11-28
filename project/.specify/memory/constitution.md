# Solaris Net Constitution

Governing principles for Solaris Net, a LoRa/MeshCore mesh sensor network built by a student
team in four layers: Edge Node → Mesh → Gateway & Security → Data & Home Assistant.
Requirements come from `../docs/SRS.md` and `../docs/README.md`. Where this document and the
SRS disagree, the disagreement is raised and one of them is amended (see Governance).

## Core Principles

### I. Contracts First

- Layers MUST interact only through the agreed contracts listed in "Team Layers & Contracts":
  the binary message format, the Mesh Comm API, MQTT topics and payloads, and the command
  channel. No layer may depend on another layer's internals.
- A contract MUST change only with the agreement of every reviewer listed for it, recorded in
  the pull request that changes it.
- Code MUST NOT silently diverge from a contract. When an implementer finds a contract wrong or
  incomplete, they MUST propose the change and record it as an open question in the contract
  file (owner, date, proposed change), then keep coding to the current contract until it is
  agreed.

Rationale: four people build four layers in parallel; the contracts are what makes the parts
fit at integration time.

### II. Work Against Mocks

- Every layer MUST be developable and testable without the other layers' hardware or code.
- Each layer MUST provide or use mocks or simulators for its neighbouring layers, for example a
  simulated gateway that publishes MQTT, or a fake Mesh Comm API for edge firmware.
- Mocks MUST follow the contracts exactly: the same message types, fields, topics and error
  cases. A mock that accepts input the contract forbids is a bug.
- When a contract changes, the mocks for it MUST be updated in the same change.

Rationale: hardware arrives late and breaks often; no one should be blocked by another layer.

### III. Single Source of Truth

- Each layer MUST define its contract details (topic names, payload fields, message type codes,
  field sizes) in exactly one place in its code, such as one constants or schema module.
- All other code in that layer, including mocks and tests, MUST import those definitions
  rather than repeat literal values.
- Changing a contract detail MUST be a one-place change per layer.

Rationale: copied topic strings and magic numbers are the most common cause of silent contract
drift.

### IV. Layer Ownership

- Each team member MUST work only inside the folders owned by their layer. Changes outside
  those folders go through the owning layer's member as a reviewed pull request.
- Folder ownership:
  - Data & Home Assistant (Ron): `ha/`, `ingestor/`, `simulator/`, `docker/`, `docs/`.
  - Gateway & Security (Yair): `gateway/`.
  - Edge Node (Oshri), Mesh (Weaam Mishleb): TODO(LAYER_FOLDERS).
- Shared contract files are owned jointly by their reviewers (Principle I).

Rationale: clear ownership avoids merge conflicts and makes every layer someone's
responsibility.

### V. Reproducible Environments

- Anyone on the team MUST be able to start any layer's dev environment using only the commands
  documented in that layer's README.
- Container images, toolchains, firmware frameworks and library dependencies MUST be pinned to
  exact versions. `latest` and unpinned ranges MUST NOT be used.
- Secrets and machine-specific settings MUST come from an example file (for example
  `.env.example`) and MUST NOT be committed.

Rationale: "works on my machine" costs the most time near a deadline.

### VI. Observability & Integrity

- Every message MUST carry the sending node's ID, a per-node monotonically increasing sequence
  number and a timestamp, as defined in the binary message format.
- Each layer that receives messages MUST be able to detect and count missing, duplicate and
  late messages from those fields, and MUST log or expose these counts.
- Each layer MUST add its own timestamp on receipt (for example the gateway receive time and the
  data-layer ingest time), so that end-to-end latency can be measured.

Rationale: delivery ratio and latency are the project's main results; they cannot be measured
unless they are built in from the start.

### VII. Simplicity

- Code MUST be simple and readable by any team member. Choose the straightforward solution
  over a clever or general one, and add abstractions only when a second real use appears.
- Every top-level folder MUST have a short README: what it is, how to run it, how to test it.
- Any added complexity (new framework, service or abstraction layer) MUST be justified in the
  plan's Complexity Tracking table.

Rationale: this is a student team project with limited time and frequent hand-overs.

### VIII. Measurable Outcomes

- Each layer MUST own at least one KPI that is measured in the Stage F field test, chosen from
  the SRS KPIs (node count, hop depth, range, Packet Delivery Ratio, latency, recovery time,
  daily energy mWh/day).
- Every feature spec MUST state which KPI it affects and how the feature makes it measurable.
- Performance claims MUST be backed by recorded measurements (method, setup, raw data), not by
  estimates alone.

Rationale: the README says capabilities are not yet verified; measured results are the
deliverable.

## Team Layers & Contracts

| Layer | Owner | Responsibility |
| :--- | :--- | :--- |
| Edge Node | Oshri | ESP32-S3 sensing, power and sleep, message encoding |
| Mesh | Weaam Mishleb | MeshCore/LoRa multi-hop routing, relays, Mesh Comm API |
| Gateway & Security | Yair | Mesh-to-MQTT bridge, buffering, authentication, keys |
| Data & Home Assistant | Ron | Ingestion, storage, HA entities, dashboards, alerts |

The SRS's five layers map onto these four: SRS layers 4 (Data Management) and 5 (Dashboard)
together form the Data & Home Assistant layer.

| Contract | Between | Reviewers | File |
| :--- | :--- | :--- | :--- |
| Binary message format | Edge ↔ Gateway (carried by Mesh) | Oshri, Weaam, Yair (every listed reviewer approves) | `specs/001-sensor-mesh-network/contracts/binary-protocol.md` |
| Mesh Comm API | Edge ↔ Mesh, Mesh ↔ Gateway | Oshri, Weaam, Yair (every listed reviewer approves) | TODO(CONTRACT_FILES) |
| MQTT topics & payload | Edge / Mesh / Gateway ↔ Data & HA | Yair, Oshri, Weaam, Ron (every listed contract reviewer approves) | `contracts/mqtt-v0.1.md` |
| Command channel | Data & HA → Gateway → Mesh → Edge | Oshri, Weaam, Yair, Ron (every listed reviewer approves) | TODO(CONTRACT_FILES) |

Every reviewer listed in a contract file (excluding the pull request's author) MUST approve any
pull request that modifies that contract before it is merged (Principle I).

`specs/001-sensor-mesh-network/contracts/home-assistant.md` is internal to the Data & HA layer
and needs only Ron's approval.

## System Design Constraints

These constraints come from the SRS and bind every layer's design.

- **Power**: edge nodes MUST spend all non-essential time in deep sleep, following the SRS duty
  cycle. Any feature adding awake time or RF airtime MUST state its energy cost (mWh/day).
- **Mesh**: delivery MUST use MeshCore multi-hop routing. Edge nodes MUST NOT be relied on for
  forwarding. The gateway MUST NOT be a required hop between mesh nodes.
- **Protocol**: over-the-air messages MUST use the compact, versioned binary format. Text
  formats (JSON) are allowed only upstream of the gateway. Reliability (ACK, retries, TTL,
  priority) MUST be configurable per message class, and duplicates MUST be suppressed.
- **Resilience**: the gateway MUST buffer messages in non-volatile storage during upstream
  outages and flush them in order on reconnection. Nodes MUST rejoin automatically after reset.
- **Security**: every node MUST have a unique identity. Onboarding MUST be controlled and
  commands MUST be authenticated. Replay protection MUST use sequence numbers and timestamps.
  Keys MUST be stored in secure NVS, and secrets MUST NOT appear in source control, logs or
  MQTT payloads.
- **Hardware**: ESP32-S3 for edge, relay and gateway nodes. A LoRa transceiver within local
  spectrum regulations. MQTT (primary) and HTTP to Home Assistant.

## Development Workflow & Quality Gates

- Features follow Spec Kit: `/speckit-specify` → `/speckit-clarify` (as needed) →
  `/speckit-plan` → `/speckit-tasks` → `/speckit-analyze` → `/speckit-implement`.
- Every plan MUST pass the Constitution Check:
  - only contracts are used between layers, and contract changes are recorded (I);
  - mocks exist for the neighbouring layers (II);
  - contract details are defined in one place (III);
  - the work stays inside the owner's folders (IV);
  - versions are pinned and run commands documented (V);
  - sequence numbers and timestamps are handled (VI);
  - added complexity is justified (VII);
  - the affected KPI is named (VIII).
- Changes merge via pull requests reviewed by at least one other team member. Contract changes
  need all of that contract's reviewers.
- Tests against mocks MUST pass before merge. Changes affecting power, RF or timing MUST attach
  hardware test results.
- Work progresses through SRS phases A → F. A phase is complete when its SRS Validation
  Checklist items pass on real hardware.
- Open decisions (SRS §7) MUST be recorded with an owner and target phase. Specs MUST mark
  dependent assumptions as `[NEEDS CLARIFICATION]` and MUST NOT silently resolve them.

## Governance

- This constitution overrides other project practices. Conflicts with the SRS MUST be raised and
  one of the two amended.
- Amendments require a pull request stating the change, the rationale and the impact on
  existing specs and plans, approved by a majority of the team.
- Versioning: MAJOR for removed or redefined principles, MINOR for added principles or
  materially expanded guidance, PATCH for clarifications and wording.
- Compliance is checked in every plan (Constitution Check) and at each phase milestone.
  Justified deviations MUST be recorded in the plan's Complexity Tracking table.

**Version**: 2.0.4 | **Ratified**: 2026-11-21 | **Last Amended**: 2026-11-27
