# Feature Specification: Solaris Net End-to-End Sensor Mesh Network

**Feature Branch**: `001-sensor-mesh-network`

**Created**: 2026-11-21

**Status**: Draft

**Input**: User description: "Solaris Net end-to-end sensor network, as described in ../docs/SRS.md and ../docs/README.md. Battery-powered Sleeping Edge Nodes read sensors on a deep-sleep duty cycle and send compact telemetry over a multi-hop mesh. Powered Relay Nodes forward traffic with dedup, retries, TTL, QoS priority and failover. A Gateway validates and timestamps packets, bridges them to the monitoring platform, buffers during upstream outages and flushes on reconnect, dispatches commands back to nodes, and reports its own diagnostics. Home Assistant shows per-node entities, history, provisioning/grouping/interval tuning, command dispatch, and alerts. Security: unique IDs, controlled onboarding, authenticated commands, encryption, replay protection, secure key storage. Maintenance: OTA updates, fleet version tracking, config backup/restore, node replacement. KPIs: max nodes, hop depth, range, PDR, latency, recovery time, mWh/day. Open decisions: radio model/antenna, relay power, battery lifetime target, node count & range, command reception strategy, offline-only operation."

**Source documents**: [`../../../docs/SRS.md`](../../../docs/SRS.md) (SRS v0.1),
[`../../../docs/README.md`](../../../docs/README.md)

## Actors

- **Operator**: the person who installs, monitors, and manages the network through the
  monitoring dashboard (Home Assistant).
- **Field Technician**: the person who physically deploys, replaces, and services nodes.
- **Sleeping Edge Node**: battery-powered device that senses and reports.
- **Relay Node**: powered, always-listening device that forwards traffic.
- **Gateway**: device bridging the mesh to the monitoring platform.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See live sensor readings from a remote node (Priority: P1)

An Operator deploys one battery-powered Edge Node out of Wi-Fi range of the Gateway, with
one Relay Node in between. The Edge Node wakes on its reporting interval, measures, sends
its reading through the Relay to the Gateway, and goes back to sleep. Within moments the
Operator sees the reading, battery voltage, link quality, and "last seen" time for that
node on the dashboard.

**Why this priority**: This is the core value of the system — getting a measurement from
a place without infrastructure to a person who needs it. Every other story depends on it.

**Independent Test**: Place Edge → Relay → Gateway in a chain where the Edge cannot reach
the Gateway directly; confirm readings appear on the dashboard on every reporting interval
for 24 hours.

**Acceptance Scenarios**:

1. **Given** an onboarded Edge Node two hops from the Gateway, **When** its reporting
   interval elapses, **Then** its sensor value, battery voltage, signal quality, firmware
   version, and last-seen time appear on the dashboard.
2. **Given** a reading that is unchanged and within thresholds, **When** the node wakes,
   **Then** the node still reports at least a heartbeat so the Operator knows it is alive.
3. **Given** a reading that crosses a configured threshold, **When** the node wakes,
   **Then** the reading is sent with elevated priority and is delivered ahead of routine
   traffic.
4. **Given** the same message reaches the Gateway via two different paths, **When** both
   copies arrive, **Then** only one reading is recorded.

---

### User Story 2 - Get alerted when something is wrong (Priority: P1)

The Operator does not watch the dashboard all day. When a node's battery is low, a node
misses its check-ins, a reading goes out of bounds, or a node reports a hardware fault,
the Operator receives an alert identifying the node and the problem.

**Why this priority**: Unattended field networks are only useful if failures are noticed;
alerts are what make the network trustworthy without constant supervision.

**Independent Test**: With a working single-path deployment, (a) drop a node's supply
voltage below the low-battery threshold, (b) power a node off, (c) force an out-of-range
reading, (d) disconnect a sensor — confirm one alert per condition.

**Acceptance Scenarios**:

1. **Given** a node whose battery falls below the low-battery threshold, **When** it next
   reports, **Then** a low-battery alert is raised naming the node and voltage.
2. **Given** a node that misses the configured number of consecutive check-ins, **When**
   the check-in window expires, **Then** an "offline" alert is raised.
3. **Given** a sensor value outside the configured bounds, **When** it is received,
   **Then** an out-of-bounds alert is raised with the value and the bound it violated.
4. **Given** a node that detects a sensor or hardware fault, **When** it reports, **Then**
   a fault alert is raised with the fault code.
5. **Given** an alert condition clears, **When** the next normal report arrives, **Then**
   the alert is marked resolved.

---

### User Story 3 - Network keeps working when a relay fails (Priority: P2)

The Operator deploys several Relay Nodes so that Edge Nodes have more than one path to the
Gateway. When one Relay loses power or is removed, traffic reroutes automatically and the
Operator sees no gap in readings, only a notice that the Relay is offline.

**Why this priority**: Resilience is a core design goal; without it a single failure
silences a whole region of the network.

**Independent Test**: Build a topology where an Edge Node has two Relay paths; power off
the active Relay and confirm readings continue and the Relay is flagged offline.

**Acceptance Scenarios**:

1. **Given** an Edge Node with two possible relay paths, **When** the active Relay is
   powered off, **Then** the Edge Node's subsequent readings are delivered via the other
   path within the recovery time target.
2. **Given** a Relay that is restored, **When** it powers back on, **Then** it rejoins the
   mesh without manual action and resumes forwarding.
3. **Given** a message that cannot reach the Gateway, **When** its time-to-live expires or
   retries are exhausted, **Then** it is dropped and the drop is counted in network
   statistics rather than circulating indefinitely.

---

### User Story 4 - No data lost during an internet/server outage (Priority: P2)

The link between the Gateway and the monitoring platform goes down (network outage,
server restart). The mesh keeps collecting readings. When the link returns, all readings
collected during the outage appear on the dashboard with their original timestamps.

**Why this priority**: Historical data must be complete for analysis; outages at the
upstream side are common and must not cause gaps.

**Independent Test**: Disconnect the Gateway's upstream link for 1 hour with nodes
reporting, reconnect, and verify every reading from the outage appears with correct
timestamps and in order.

**Acceptance Scenarios**:

1. **Given** the upstream link is down, **When** readings arrive at the Gateway, **Then**
   they are stored persistently on the Gateway, including across a Gateway power cycle.
2. **Given** buffered readings exist, **When** the upstream link returns, **Then** they are
   delivered in original order with original timestamps and the buffer empties.
3. **Given** the buffer is full, **When** more readings arrive, **Then** the oldest routine
   readings are discarded first, alerts are kept, and the loss is counted and reported.

---

### User Story 5 - Securely add, replace, and identify nodes (Priority: P2)

A Field Technician powers up a new node. The Operator approves it from the dashboard,
assigns a name and group, and it begins reporting. Unknown devices that were not approved
are ignored. When a node breaks, the Technician installs a replacement, and the Operator
transfers the old node's name, group, and configuration to it.

**Why this priority**: Controlled onboarding is the foundation of the security model and
is needed for any deployment larger than a test bench.

**Independent Test**: Power on one approved and one unapproved node; confirm only the
approved node's data appears. Replace the approved node and confirm the replacement
inherits its identity settings.

**Acceptance Scenarios**:

1. **Given** a new node powered on, **When** it announces itself, **Then** it appears as
   "pending approval" on the dashboard and its readings are not recorded.
2. **Given** a pending node, **When** the Operator approves it, **Then** it receives its
   credentials and its readings start appearing.
3. **Given** a device that is not approved, **When** it sends messages, **Then** they are
   rejected and logged as unauthorized.
4. **Given** a captured message, **When** it is re-sent later (replay), **Then** it is
   rejected.
5. **Given** a failed node, **When** the Operator chooses "replace" and selects a new
   pending node, **Then** the new node inherits name, group, thresholds, and interval.

---

### User Story 6 - Remotely configure and command nodes (Priority: P3)

The Operator changes a node's (or group's) reporting interval or thresholds, or sends a
command (e.g., "report now", "reboot"), from the dashboard. The change reaches the node at
its next wake window, and the Operator sees whether it was applied.

**Why this priority**: Remote tuning avoids site visits, but the network delivers value
without it using default settings.

**Independent Test**: Change one node's reporting interval from the dashboard and confirm
the next reports arrive at the new interval and the dashboard shows "applied".

**Acceptance Scenarios**:

1. **Given** a sleeping node, **When** the Operator issues a configuration change, **Then**
   the change is queued and shown as "pending" until the node wakes.
2. **Given** a queued change, **When** the node wakes and receives it, **Then** the node
   applies it, acknowledges it, and the dashboard shows "applied".
3. **Given** a command that is not acknowledged within its expiry period, **When** it
   expires, **Then** the dashboard shows "failed" with the reason.
4. **Given** a group of nodes, **When** the Operator changes the group's interval,
   **Then** every node in the group receives the change.

---

### User Story 7 - Monitor network and gateway health (Priority: P3)

The Operator views network-wide health: per-node link quality and hop count, the number
of active nodes, Gateway uptime, received/failed message counts, and Gateway memory use.

**Why this priority**: Needed for troubleshooting and for measuring KPIs, but not for
basic operation.

**Independent Test**: With a running network, open the network health view and confirm
all listed metrics are present and update at least every reporting interval.

**Acceptance Scenarios**:

1. **Given** a running network, **When** the Operator opens network health, **Then** active
   node count, Gateway uptime, received/failed counts, and memory use are shown.
2. **Given** each node, **When** viewed, **Then** its signal strength, signal-to-noise
   ratio, and hop count are shown with history.

---

### User Story 8 - Update firmware and back up configuration fleet-wide (Priority: P3)

The Operator sees the firmware version of every node, updates nodes to a new version, and
can back up and restore the network's configuration.

**Why this priority**: Important for long-lived deployments; early phases can update via
cable.

**Independent Test**: Update one node's firmware remotely or by cable, confirm the new
version appears on the dashboard; export configuration, wipe a node's settings, restore.

**Acceptance Scenarios**:

1. **Given** the fleet, **When** the Operator views it, **Then** every node's firmware
   version is listed and nodes on older versions are highlighted.
2. **Given** a firmware update that fails or is interrupted, **When** the node restarts,
   **Then** it runs the previous working version.
3. **Given** a configuration backup, **When** restored, **Then** names, groups, intervals,
   and thresholds return to their backed-up values.

---

### Edge Cases

- Edge Node battery is critically low: node reports a final low-battery status and extends
  its interval rather than failing silently; brown-out must not corrupt stored settings.
- Gateway restarts with buffered data: buffer survives and is delivered after restart.
- Clock drift on sleeping nodes: Gateway timestamps on receipt; node timestamps are used
  only for ordering within a node's sequence.
- Sequence number wraps or node reboots and resets counters: must not be misread as replay
  of legitimate traffic, and must not open a replay window.
- Two Gateways in range of the same mesh: out of scope for this feature (single Gateway).
- Sensor returns an impossible value (e.g., disconnected sensor): flagged as fault, not
  recorded as a valid reading.
- Network saturation (many nodes report at once after outage or simultaneous wake):
  priority traffic still delivered; reporting times are spread to avoid collisions.
- Config command arrives with invalid values (e.g., interval of 0): rejected by node with
  an error report; node keeps previous configuration.
- Node moved out of range of all relays: flagged offline after missed check-ins; rejoins
  automatically when back in range.
- Radio duty-cycle regulatory limit reached: node defers non-critical transmissions.

## Requirements *(mandatory)*

### Functional Requirements

**Sensing & Edge Node behavior**

- **FR-001**: Edge Nodes MUST operate on a periodic cycle: wake, check own health and
  battery, read sensors, validate readings, evaluate thresholds, transmit, listen briefly
  for queued commands, return to low-power sleep.
- **FR-002**: Edge Nodes MUST validate sensor readings and mark readings that are out of the
  sensor's physical range or fail to read as faults.
- **FR-003**: Edge Nodes MUST send an immediate, elevated-priority report when a reading
  crosses a configured threshold, independent of the routine interval at the next wake.
- **FR-004**: Edge Nodes MUST lengthen their reporting interval automatically when battery
  level falls below a configured level, while continuing to send health reports.
- **FR-005**: Edge Nodes MUST power down sensors and peripherals whenever they are not
  being read.
- **FR-006**: Adding a new sensor type MUST NOT require changes to how messages are relayed,
  received by the Gateway, or displayed generically on the dashboard.

**Mesh communication**

- **FR-007**: The network MUST deliver messages across multiple hops through Relay Nodes so
  that Edge Nodes do not need to be in direct range of the Gateway.
- **FR-008**: Relay Nodes MUST stay available to forward traffic continuously; Edge Nodes
  MUST NOT be required to forward traffic.
- **FR-009**: The network MUST suppress duplicate copies of the same message.
- **FR-010**: Each message MUST carry a time-to-live (hop or time limit) after which it is
  discarded.
- **FR-011**: Senders MUST retry unacknowledged messages up to a configurable retry limit,
  with acknowledgment required or optional per message type.
- **FR-012**: Alerts and fault reports MUST be prioritized over routine telemetry.
- **FR-013**: When a Relay becomes unavailable, traffic MUST reroute through alternate
  paths where they exist, without manual action.
- **FR-014**: Nodes MUST rejoin the network automatically after reset, power loss, or loss
  of link.
- **FR-015**: Messages MUST use a compact, versioned binary format containing device ID,
  message ID, message type, timestamp, sequence number, sensor ID, sensor value, battery
  voltage, firmware version, and status code (fields omitted where not applicable to the
  message type).
- **FR-016**: The system MUST support these message types: SENSOR_DATA, DEVICE_STATUS,
  BATTERY_STATUS, HEARTBEAT, CONFIG_UPDATE, COMMAND, ACK, ERROR, NETWORK_STATUS.
- **FR-017**: Nodes MUST report link quality (signal strength, signal-to-noise ratio) and
  hop information in NETWORK_STATUS messages.

**Gateway**

- **FR-018**: The Gateway MUST validate each received message (format, integrity,
  authenticity, known sender) and discard invalid messages, counting them by reason.
- **FR-019**: The Gateway MUST attach a receive timestamp to every accepted message.
- **FR-020**: The Gateway MUST publish accepted messages to the monitoring platform in a
  documented, per-node topic/entity structure.
- **FR-021**: The Gateway MUST store messages persistently when the monitoring platform is
  unreachable and deliver them in order, with original timestamps, after reconnection.
- **FR-022**: When the persistent buffer is full, the Gateway MUST discard oldest routine
  telemetry first, retain alerts/faults, and report the number of discarded messages.
- **FR-023**: The Gateway MUST queue commands and configuration changes for sleeping nodes
  and deliver them during the node's next listen window.
- **FR-024**: The Gateway MUST report its own diagnostics: mesh link state, active node
  count, received and failed message counters, uptime, and memory usage.
- **FR-025**: Loss of the Gateway MUST NOT prevent the mesh from continuing to route between
  nodes; it only stops delivery to the monitoring platform.

**Monitoring dashboard (Home Assistant)**

- **FR-026**: The dashboard MUST show, per node: name, ID, latest sensor values, battery
  voltage, signal quality (signal strength and signal-to-noise ratio), last-seen time, and
  firmware version.
- **FR-027**: The dashboard MUST show history of sensor values, battery voltage, and link
  quality for each node.
- **FR-028**: Operators MUST be able to approve pending nodes, name them, and assign them
  to groups.
- **FR-029**: Operators MUST be able to change reporting interval and alert thresholds per
  node or per group.
- **FR-030**: Operators MUST be able to send commands to nodes and see each command's
  status (pending, applied, failed/expired).
- **FR-031**: The system MUST raise alerts for: low battery, node offline (configurable
  number of missed check-ins), out-of-bounds sensor values, and hardware faults; alerts
  MUST clear when the condition resolves.
- **FR-032**: The data management layer MUST normalize readings into consistent units,
  store history, detect missing data (gaps in sequence numbers / missed check-ins), and keep
  an audit log of configuration changes, commands, onboarding, and security rejections.

**Security**

- **FR-033**: Every node MUST have a unique, non-forgeable identity.
- **FR-034**: Nodes MUST NOT be accepted into the network until explicitly approved by an
  Operator.
- **FR-035**: Commands and configuration changes MUST be authenticated; nodes MUST reject
  unauthenticated ones and report the rejection.
- **FR-036**: Message payloads MUST be encrypted in transit over the mesh to the extent
  supported by the mesh stack; any limitation found MUST be documented.
- **FR-037**: Replayed messages MUST be rejected using sequence numbers and/or timestamps.
- **FR-038**: Credentials and keys MUST be stored in protected storage on each device and
  MUST NOT appear in logs, dashboards, or upstream messages.

**Maintenance**

- **FR-039**: Nodes MUST support firmware updates by cable and over the air; a failed or
  interrupted update MUST leave the node running its previous working firmware.
- **FR-040**: The dashboard MUST list firmware versions across the fleet and highlight
  nodes not on the current version.
- **FR-041**: Operators MUST be able to back up and restore node configuration (names,
  groups, intervals, thresholds).
- **FR-042**: Operators MUST be able to replace a failed node with a new one, transferring
  its name, group, and configuration.

### Key Entities

- **Node**: a physical device in the network. Attributes: unique ID, role (Edge / Relay /
  Gateway), name, group, approval state (pending / approved / revoked), firmware version,
  configuration, last-seen time, battery voltage, link quality, hop count.
- **Sensor**: a measurement channel on a node. Attributes: sensor ID, type, unit, valid
  physical range, alert bounds.
- **Reading**: one measurement. Attributes: node, sensor, value, node sequence number, node
  timestamp, gateway receive timestamp, validity/fault flag.
- **Message**: a unit of transmission. Attributes: message ID, type, priority, TTL,
  acknowledgment policy, sender, sequence number, payload, protocol version.
- **Node Configuration**: reporting interval, thresholds, low-battery level, adaptive
  reporting policy, ACK/retry policy; versioned so the applied version is known.
- **Command**: an instruction to a node or group. Attributes: target, type, parameters,
  issuer, issue time, expiry, status (pending / delivered / applied / failed / expired).
- **Alert**: a condition requiring attention. Attributes: type, node, value, raised time,
  resolved time, state.
- **Group**: a named set of nodes sharing configuration.
- **Gateway Buffer Entry**: a message awaiting upstream delivery, with arrival order and
  priority.
- **Audit Event**: who/what/when for configuration changes, commands, onboarding,
  replacements, and security rejections.

## Success Criteria *(mandatory)*

### Measurable Outcomes

*Targets below are working targets for the pilot (see Assumptions); they MUST be
re-confirmed when the corresponding open decision in SRS §7 is closed.*

- **SC-001 (PDR)**: At least 95% of routine readings and 99% of alerts sent by Edge Nodes
  reach the dashboard over a 7-day test with a 3-hop path.
- **SC-002 (Latency)**: 95% of readings appear on the dashboard within 30 seconds of being
  sent, for paths of up to 4 hops.
- **SC-003 (Scale)**: The network operates with at least 50 nodes and a hop depth of at
  least 4 while meeting SC-001 and SC-002.
- **SC-004 (Range)**: Each hop achieves reliable communication (≥ 95% delivery) over at
  least 1 km line-of-sight outdoors and at least 100 m indoors/obstructed.
- **SC-005 (Recovery)**: After a Relay failure with an alternate path available, delivery
  resumes within 5 minutes; a rebooted node rejoins within 2 reporting intervals.
- **SC-006 (Energy)**: An Edge Node reporting every 15 minutes consumes a daily energy
  budget that yields at least 12 months of operation on the reference battery, verified
  by measured mWh/day.
- **SC-007 (Outage resilience)**: 100% of readings collected during a 24-hour upstream
  outage are delivered with original timestamps after reconnection, as long as buffer
  capacity is not exceeded.
- **SC-008 (Alerting)**: 100% of injected fault conditions (low battery, offline, out of
  bounds, hardware fault) produce an alert, and offline alerts are raised no later than 3
  missed check-ins after the last report.
- **SC-009 (Security)**: 100% of messages from unapproved devices, unauthenticated
  commands, and replayed messages are rejected in security testing.
- **SC-010 (Operations)**: An Operator can onboard a new node, from power-on to first
  reading on the dashboard, in under 5 minutes; a configuration change reaches a sleeping
  node within 2 of its reporting intervals.
- **SC-011 (Field pilot)**: The pilot deployment runs for at least 30 days outdoors with no
  manual intervention other than planned maintenance and end-to-end data integrity of
  ≥ 99% of delivered readings (no corrupted or misattributed values).

## Assumptions

The SRS (§7) lists open decisions. Per the project constitution (Principle VIII), they are
not resolved here; the following **working assumptions** let the spec be complete and
testable and MUST be revisited when each decision closes.

- **OD-1 Radio & antenna**: a long-range sub-GHz radio compatible with the mesh stack, used
  within the deployment region's regulatory limits. Specific model/antenna: open.
- **OD-2 Relay power**: Relay Nodes have continuous power (mains or solar with storage
  sufficient for 24/7 listening). Battery-only relays are out of scope.
- **OD-3 Battery lifetime target**: working target 12 months at a 15-minute interval
  (SC-006). Final target: open.
- **OD-4 Scale & range**: working targets 50 nodes, 4 hops, 1 km/hop outdoors (SC-003,
  SC-004). Final targets: open.
- **OD-5 Command reception**: Edge Nodes receive commands only during a short listen window
  after each transmission (wake-window polling); real-time command reception for Edge Nodes
  is out of scope. Relays and Gateway receive in real time.
- **OD-6 Offline operation**: the mesh and Gateway operate without internet; the
  monitoring platform runs on the local network. Cloud access is not required.
- **OD-7 Security/key management**: encryption and authentication capabilities of the mesh
  stack are to be verified in Phase A; where insufficient, application-level protection is
  added. Exact scheme: open.
- A single Gateway per network is in scope; multi-gateway deployments are out of scope.
- Edge Node sensors are environmental (e.g., temperature, humidity) for the pilot; other
  sensor types are supported through the generic sensor model (FR-006).
- Data retention for history follows the monitoring platform's default unless configured;
  long-term archiving is out of scope.
- One Operator role is assumed; multi-user permission levels are out of scope.
- The project follows SRS phases A–F; this specification spans all phases, and user stories
  map to phases as: US1 → B/C/D/E, US2 → E, US3 → C, US4 → D, US5 → B/D/E, US6 → D/E,
  US7 → D/E, US8 → B/E/F.
