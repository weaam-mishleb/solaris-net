# Feature Specification: Phase A MVP – Basic MQTT Contract, Extensibility Rules, Team Docker Setup & Core Alerts

**Feature Branch**: `002-phase-a-mqtt-mvp`

**Created**: 2026-11-21

**Status**: Draft

**Input**: User description: "Phase A MVP – Basic MQTT Contract, Extensibility Rules, Team Docker
Setup & Core Alerts. Establish the minimal Phase A foundation for the Data & Home Assistant layer
of Solaris Net. For v0.1 the team agreed to keep MQTT messages simple and focus on 3 core message
types: battery, heartbeat and location, keeping the contract extensible. FR-1 local team dev
environment (broker on 1883 + Home Assistant, persistent volumes, one command to start). FR-2
minimal extensible uplink contract `solaris/nodes/<device_id>/<type>` with battery, heartbeat,
location payloads, HA MQTT Discovery templates (battery voltage/percentage, last seen, map
location), v0.2+ extensibility rules (new sub-topics, tolerant reader, reserved `cmd` and gateway
status topics). FR-3 low battery (warning < 20 % or < 3.4 V, critical < 10 % or < 3.2 V) and node
offline (timeout ≈ 3× expected reporting interval) alerts. FR-4 README team list = Oshri Zalman,
Weaam Mishleb, Yair Cohen, Ron Perelman. Out of scope: full 9-message catalog, downlink command
queues, HMAC, NVS backlog dedup, Python simulator (Phase B)."

**Source documents**: [`../../../docs/SRS.md`](../../../docs/SRS.md),
[`../../../docs/README.md`](../../../docs/README.md). Relationship to feature
`001-sensor-mesh-network`: this feature is the agreed **reduced v0.1 scope** for that feature's
Phase A. For v0.1 it replaces the richer Phase A contract in `001`'s plan rev. 2. That contract
used a gateway-scoped topic prefix and the full 9-message catalog, and it stays the reference
for v0.2+.

## Actors

- **Team developer**: any of the 4 team members who needs a local broker and dashboard to build
  and test their layer.
- **Contract reviewer**: Yair (Gateway & Security), Oshri (Edge Node), Weaam (Mesh), who sign
  off on the message contract together with Ron (Data & HA, contract author).
- **Operator**: the person watching the dashboard who must be told about low batteries and
  silent nodes.
- **Message publisher**: anything that publishes node messages, whether a real Gateway, a
  later simulator, or a developer publishing by hand.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Start the shared dev stack with one command (Priority: P1)

A team developer clones the repository and starts the message broker and the dashboard with a
single documented command. They do not need to install or configure either one by hand. After
a restart of their machine or the stack, earlier configuration and retained data are still
there.

**Why this priority**: Every other story, and every other layer's integration testing, needs a
running broker and dashboard. This unblocks the whole team.

**Independent Test**: On a clean machine with the container runtime installed, follow the
README, run the start command, and confirm both services are reachable. Then restart the stack
and confirm the configuration persists.

**Acceptance Scenarios**:

1. **Given** a fresh clone and the container runtime installed, **When** the developer runs the
   documented start command, **Then** the broker accepts connections on port 1883 and the
   dashboard is reachable in a browser, within 5 minutes of starting.
2. **Given** the stack was configured and messages were retained, **When** the stack is
   stopped and started again, **Then** the dashboard configuration and retained messages are
   still present.
3. **Given** a developer on any team member's OS, **When** they follow only the README, **Then**
   they reach the same running state without undocumented steps.

---

### User Story 2 - Agree on and validate the v0.1 message contract (Priority: P1)

Ron writes a short, readable contract describing the topic structure and the 3 v0.1 message
payloads (battery, heartbeat, location), with one example per message. Yair, Oshri and Weaam
review it and sign off. Any publisher, whether the Gateway now or the simulator later, can check
its messages against the contract.

**Why this priority**: The contract is what lets the Gateway and Data & HA layers be built in
parallel (constitution Principle I). It is a sign-off acceptance criterion.

**Independent Test**: Give the contract to a reviewer who has not seen the dashboard. They
produce a correct example for each of the 3 types from the document alone, and a
machine check confirms the published examples conform.

**Acceptance Scenarios**:

1. **Given** the contract document, **When** a reviewer reads it, **Then** it states for each
   of the 3 types the topic, every field with its type, unit and whether it is required, and
   one complete valid example.
2. **Given** a message that conforms to the contract, **When** it is checked, **Then** it
   passes. **Given** a message missing a required field or with a wrong type or unit, **Then**
   it fails with a message naming the field.
3. **Given** the contract is ready, **When** the reviewers approve it, **Then** their approval
   (name, date) is recorded with the contract.

---

### User Story 3 - Nodes appear on the dashboard automatically (Priority: P1)

When a node's messages are published for the first time, the dashboard creates a device for it
automatically. The device shows battery voltage, battery percentage, a last-seen time, and the
node's position on a map. Nobody edits dashboard configuration per node.

**Why this priority**: This is the first visible end-to-end value of the Data & HA layer and
proves the contract works in practice.

**Independent Test**: With the stack running and no nodes known, publish the contract's
example messages for one new device ID. The device appears with all 4 entities populated,
without any manual configuration.

**Acceptance Scenarios**:

1. **Given** a device ID the dashboard has never seen, **When** its registration and a battery
   message are published, **Then** a device named after that ID appears with battery voltage
   (V) and battery percentage (%) entities showing the published values.
2. **Given** a registered device, **When** a heartbeat arrives, **Then** its last-seen time
   updates to the message timestamp.
3. **Given** a registered device, **When** a location message arrives, **Then** the device is
   shown on the dashboard map at the published latitude/longitude.
4. **Given** a second, different device ID, **When** its messages are published, **Then** a
   second independent device appears, and the first device's values are unaffected.

---

### User Story 4 - Be alerted about low batteries and silent nodes (Priority: P2)

The Operator is notified when a node's battery is low (warning) or very low (critical), and
when a node has stopped reporting for longer than its timeout. Alerts clear on their own when
the condition goes away. Thresholds and the timeout are documented and can be changed without
editing per-node configuration.

**Why this priority**: Alerts make an unattended network trustworthy (SRS dashboard layer), but
they depend on Stories 1–3.

**Independent Test**: Publish battery messages at 25 %, 15 % and 5 % and confirm none, warning,
then critical. Stop publishing for a node and confirm the offline alert after the timeout. Then
publish again and confirm it clears.

**Acceptance Scenarios**:

1. **Given** a node reporting 15 % or 3.3 V, **When** the battery message arrives, **Then** a
   low-battery **warning** is raised naming the node and the value.
2. **Given** a node reporting 8 % or 3.1 V, **When** the battery message arrives, **Then** a
   low-battery **critical** alert is raised. A warning for the same node is replaced, not
   duplicated.
3. **Given** a node in a low-battery alert, **When** it reports a battery level above the
   warning threshold plus a small recovery margin, **Then** the alert clears.
4. **Given** a node whose last heartbeat or telemetry message is older than its offline
   timeout, **When** the timeout passes, **Then** the node is marked offline and an offline
   alert is raised.
5. **Given** an offline node, **When** any message from it arrives, **Then** it is marked online
   and the offline alert clears.
6. **Given** a changed threshold or timeout value, **When** the next evaluation happens,
   **Then** the new value is used for all nodes without per-node edits.

---

### User Story 5 - Know how to extend the contract later (Priority: P2)

A developer adding a v0.2 message type (for example `sensor_data` from the SRS) or a new
optional field (for example `rssi`) can do it by following documented rules. Existing v0.1
publishers and dashboard entities keep working unchanged.

**Why this priority**: v0.1 is intentionally small. The rules protect the team from a breaking
redesign when the full SRS catalog arrives.

**Independent Test**: Publish a v0.1 battery message that has an extra optional field
(`rssi`), and a message on a new sub-topic (`sensor_data`). Confirm the existing entities
still update correctly and nothing errors.

**Acceptance Scenarios**:

1. **Given** the extensibility rules, **When** a reader looks up how to add `sensor_data`,
   `device_status`, `error`, `network_status` or `ack`, **Then** the rules say each becomes a
   new sub-topic under `solaris/nodes/<device_id>/<new_type>`.
2. **Given** a v0.1 message with an additional unknown field, **When** v0.1 consumers process
   it, **Then** they ignore the unknown field and process the known fields normally
   (tolerant reader).
3. **Given** the contract, **When** a reader looks for downlink commands or gateway status,
   **Then** the reserved topics `solaris/nodes/<device_id>/cmd` and
   `solaris/gateway/<gateway_id>/status` are listed as reserved for v0.2+ and not to be used
   for anything else.

---

### User Story 6 - README shows the current team (Priority: P3)

Anyone reading the project README sees exactly the 4 active members: Oshri Zalman, Weaam
Mishleb, Yair Cohen, Ron Perelman.

**Why this priority**: Housekeeping. It is a sign-off criterion, but it has no functional
impact.

**Independent Test**: Open the README and compare the team list to the 4 names.

**Acceptance Scenarios**:

1. **Given** the README, **When** the team section is read, **Then** it lists exactly those 4
   names and no former members.

---

### Edge Cases

- **Message for an unknown type sub-topic** (e.g., `sensor_data` before v0.2): v0.1 consumers
  ignore it without errors, and it creates no entity.
- **Missing required field or wrong value type** (e.g., `voltage: "3.7"` as text): the
  validation check rejects it. The dashboard keeps the previous value and does not show a
  wrong one.
- **Out-of-range values** (percentage > 100 or < 0, latitude outside ±90, longitude outside
  ±180, negative voltage): invalid per the contract, not displayed, and they do not trigger
  battery alerts.
- **`device_id` in the payload differs from the one in the topic**: the message is invalid. The
  topic wins for routing and the mismatch is flagged.
- **Percentage and voltage disagree** (e.g., 50 % but 3.25 V): the more severe condition wins,
  which here is a warning from the voltage.
- **Battery message with only voltage or only percentage**: invalid for v0.1, because both are
  required.
- **Timestamps in the future or far in the past** (e.g., unsynchronized node clock): accepted as
  sent and shown as the node's time. The offline timeout uses the time the dashboard *received*
  the message, so a wrong node clock cannot hide or fake an offline condition.
- **A node sends only battery or location messages and no heartbeat**: any accepted message
  counts as "seen" for the offline rule.
- **Broker or dashboard restarts**: retained registration and last values are restored. Offline
  timers restart from the restored last-seen time, so a long restart does not raise a burst of
  false offline alerts for nodes that report again within one timeout.
- **Port 1883 or the dashboard port is already in use** on a developer machine: the start
  command fails with a clear message, and the README documents how to change the port.

## Requirements *(mandatory)*

### Functional Requirements

**Local team dev environment (FR-1)**

- **FR-001**: The project MUST provide a single, documented command that starts the message
  broker (MQTT, port 1883) and the Home Assistant dashboard together on a developer machine.
- **FR-002**: Broker configuration, broker data (retained messages), and dashboard
  configuration MUST persist across restarts of the stack in local folders inside the project.
- **FR-003**: The setup MUST use exact, pinned versions of every service. It MUST NOT commit
  secrets or machine-specific settings, and MUST provide an example settings file instead
  (constitution V).
- **FR-004**: A README for the environment MUST describe start, stop, reset, the changing of
  ports, and how to connect the dashboard to the broker.

**v0.1 uplink contract (FR-2)**

- **FR-005**: Node messages MUST be published on `solaris/nodes/<device_id>/<type>`, where
  `<type>` ∈ {`battery`, `heartbeat`, `location`} for v0.1.
- **FR-006**: Every v0.1 message MUST be a JSON object containing `device_id` (string, same as
  in the topic), `type` (same as the topic's last level), and `timestamp` (UTC, ISO-8601, the
  time the measurement was taken).
- **FR-007**: `battery` messages MUST also contain `voltage` (number, volts, ≥ 0) and
  `percentage` (number, 0–100).
- **FR-008**: `heartbeat` messages MAY also contain `uptime_sec` (non-negative integer, seconds
  since the node's last boot).
- **FR-009**: `location` messages MUST also contain `lat` (−90…90) and `lon` (−180…180) in
  decimal degrees (WGS-84).
- **FR-010**: The contract MUST define for each message type whether it is retained by the
  broker and its delivery guarantee level, so that the dashboard shows the last known values
  after a restart.
- **FR-011**: The contract MUST include one complete valid example and at least one invalid
  example for each of the 3 types, plus a repeatable check that confirms the valid examples
  pass and the invalid ones fail.
- **FR-012**: The contract MUST define the Home Assistant MQTT Discovery registration
  (`homeassistant/<component>/<device_id>/<object>/config`). The registration MUST make each
  node automatically appear as one device with these entities: battery voltage, battery
  percentage, last-seen timestamp, and a map location (device tracker).
- **FR-013**: The contract MUST state who publishes the discovery registration and when (for
  example on a node's first message, and again after a broker restart). It MUST also state how
  a node's registration is removed.
- **FR-014**: The contract MUST be a single readable document (`contracts/mqtt-v0.1.md`) and
  MUST have a section that records reviewer sign-off (Yair, Oshri, Weaam, with Ron as author)
  with name and date.

**Extensibility rules (FR-2, v0.2+)**

- **FR-015**: The contract MUST state that new message types (`sensor_data`, `device_status`,
  `error`, `network_status`, `ack` from the SRS) are added as new sub-topics
  `solaris/nodes/<device_id>/<new_type>`, without changing existing topics.
- **FR-016**: The contract MUST define a tolerant-reader rule: consumers MUST ignore unknown
  fields and unknown sub-topics. Producers MAY add optional fields (e.g., `rssi`, `snr`,
  `seq_num`, `fw_ver`) in a minor version, but MUST NOT remove, rename, or change the type or
  unit of an existing field without a major version.
- **FR-017**: The contract MUST carry a version identifier and MUST define what counts as a
  minor change (additive) and a major change (breaking). It MUST also define how a consumer
  can tell which version a message follows.
- **FR-018**: The contract MUST reserve `solaris/nodes/<device_id>/cmd` (downlink commands) and
  `solaris/gateway/<gateway_id>/status` (gateway status) for v0.2+. Nothing in v0.1 may publish
  on them.

**Alert policy (FR-3)**

- **FR-019**: The system MUST raise a low-battery **warning** for a node when its latest
  battery message has `percentage` < 20 **or** `voltage` < 3.4 V. It MUST raise a **critical**
  alert when `percentage` < 10 **or** `voltage` < 3.2 V. The highest applicable severity wins,
  and a node has at most one active battery alert at a time.
- **FR-020**: A low-battery alert MUST clear when the node reports values at or above the
  warning thresholds plus a recovery margin (default +2 percentage points and +0.05 V). This
  avoids flapping. A critical alert MUST step down to a warning when only the warning
  condition still holds.
- **FR-021**: The system MUST mark a node offline and raise an offline alert when no accepted
  message (heartbeat or any other v0.1 type) has been received from it for longer than its
  offline timeout. The timeout is `missed_reports × expected_reporting_interval`, with default
  `missed_reports` = 3 and default `expected_reporting_interval` = 15 minutes (45 minutes in
  total).
- **FR-022**: The offline alert MUST clear, and the node MUST be shown online, as soon as any
  accepted message from it is received.
- **FR-023**: All thresholds, the recovery margin, `missed_reports` and the default
  `expected_reporting_interval` MUST be changeable by the Operator from the dashboard, without
  editing files or per-node configuration. The changed values MUST apply to all nodes at their
  next evaluation.
- **FR-024**: Each alert MUST identify the node (`device_id`), the alert type and severity, the
  triggering value (battery value, or last-seen time for offline), and the raise time. Raising
  the same alert again for a node whose alert is already active MUST NOT create a duplicate.
- **FR-025**: The rules in FR-019–FR-024, with their defaults, MUST be documented in
  `docs/alert-policy.md`.

**Documentation cleanup (FR-4)**

- **FR-026**: The project README's team section MUST list exactly Oshri Zalman, Weaam Mishleb,
  Yair Cohen and Ron Perelman.

### Key Entities

- **Node (device)**: a physical or simulated sensor node identified by `device_id`. On the
  dashboard it has battery voltage, battery percentage, last seen, location, online/offline
  state, and active alerts.
- **Message**: one JSON publication on `solaris/nodes/<device_id>/<type>`. Attributes:
  `device_id`, `type`, `timestamp`, plus type-specific fields. Types in v0.1: battery,
  heartbeat, location.
- **Discovery registration**: the per-node, per-entity registration that makes the dashboard
  create entities automatically.
- **Alert**: a condition requiring attention. Attributes: node, type (`low_battery`,
  `offline`), severity (`warning`, `critical`), triggering value, raised time, cleared time,
  state (active/cleared).
- **Alert settings**: global thresholds, recovery margin, `missed_reports`, expected
  reporting interval.
- **Contract version**: identifier of the contract revision (v0.1 now). It tells additive
  (minor) changes apart from breaking (major) ones.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Each of the 4 team members can go from a fresh clone to a running broker and
  dashboard in under 15 minutes, following only the README, on their own machine.
- **SC-002**: After stopping and restarting the stack, 100% of previously registered devices
  and their last known values are still shown.
- **SC-003**: 100% of the contract's valid examples pass the conformance check and 100% of its
  invalid examples fail it, with the failing field named.
- **SC-004**: A previously unknown node appears on the dashboard with all 4 entities (voltage,
  percentage, last seen, map location) within 10 seconds of its first messages, with zero
  manual configuration steps.
- **SC-005**: In a scripted test, 100% of injected low-battery conditions (warning and
  critical, by percentage and by voltage) produce exactly one alert of the right severity. 100%
  of them clear after recovery.
- **SC-006**: An offline alert is raised no earlier than the configured timeout and no later
  than 2 minutes after it. It clears within 10 seconds of the node's next message.
- **SC-007**: Adding an unknown optional field or an unknown sub-topic in a test causes 0
  errors and 0 changed values in existing v0.1 entities.
- **SC-008**: The v0.1 contract has recorded approval from all 3 reviewers (Yair, Oshri,
  Weaam) before any other layer codes against it.
- **SC-009**: The README team section lists exactly 4 names, matching FR-026.

## Assumptions

- **Scope reduction**: v0.1 covers only `battery`, `heartbeat` and `location`. The richer Phase
  A design in `specs/001-sensor-mesh-network` (gateway-scoped topics, 9 message types, command
  lifecycle, buffer flush) is deferred to v0.2+. When v0.2 is specified, its topics MUST follow
  this feature's extensibility rules (FR-015–FR-018), or the v0.1 contract gets a major
  version bump.
- **`location` is a v0.1 addition, not an SRS message type**: it carries a node's position
  (fixed install position or reported). Its relation to the SRS catalog is recorded in the
  contract, and it may later be folded into `device_status`.
- **Timestamps** are ISO-8601 UTC strings with a `Z` suffix (e.g., `2026-11-21T15:04:05Z`,
  milliseconds optional), consistent with `001` research R15. "Last seen" on the dashboard
  uses the message `timestamp`. The offline rule uses the time the dashboard received the
  message (edge case: node clock not synchronized).
- **No authentication of node messages in v0.1**: the broker still requires usernames and
  passwords for clients (no anonymous access). Message-level authentication (HMAC) is v0.2+.
- **Single gateway, single network**: the v0.1 topic has no gateway level. Gateway identity
  enters only through the reserved v0.2+ gateway status topic.
- **Default reporting interval** is 15 minutes (SRS working assumption, `001` SC-006). A
  per-node interval is not supported in v0.1. All nodes use the global
  `expected_reporting_interval`.
- **Folder placement** follows constitution v2.0.0 ownership: the contract is in `contracts/`
  (jointly owned by its reviewers), the alert policy in `docs/`, the Docker setup in
  `docker/`, and dashboard configuration in `ha/`. All paths are under `project/`, except the
  team README.
- **README**: the team README is `docs/README.md` at the repository root. In the working tree
  it already lists the 4 names, and the old root `README.md` (5 names incl. Ariel Swissa) is
  deleted. FR-026 is satisfied once that change is committed.
- **Team naming**: "Weaam Mishleb" is the Mesh layer owner whom the constitution v2.0.0 calls
  "Viam" (TODO(TEAM)). The constitution's spelling should be corrected in a separate
  amendment.
- **KPI impact (constitution VIII)**: this feature makes two SRS KPIs measurable on the
  platform side. **Node count**: every publishing node registers automatically (SC-004).
  **Recovery time**: offline detection latency and the time to clear once a node returns
  (SC-006). Packet Delivery Ratio is *not* measurable in v0.1, because the sequence number is
  optional. It becomes measurable when `seq_num` is required in v0.2.
- **Notifications** in v0.1 are dashboard notifications only. Mobile and email notification
  is out of scope.
- **Out of scope**: full 9-message catalog, downlink command queue and delivery, HMAC/message
  authentication, gateway outage buffer and NVS backlog deduplication, Python node simulator
  (Phase B), history database/ingest service, KPI measurement scripts.
