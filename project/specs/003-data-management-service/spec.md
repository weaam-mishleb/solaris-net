# Feature Specification: Phase B – Extensible Data Management Service

**Feature Branch**: `003-data-management-service`

**Created**: 2026-11-23

**Status**: Draft

**Input**: User description: "Phase B – Extensible Data Management Service (PostgreSQL,
SQLAlchemy, Pydantic & NumPy): a service that listens to live MQTT traffic as the read-only
`observer` user, validates and normalizes v0.1 messages, computes selective network latency and
rolling statistics, detects missing packets, keeps an immutable audit log, and stores all history
behind a replaceable storage interface. It also adds a continuous mode to the fixture publisher."
The full request, including the requested technologies and table layouts, is captured under
*Assumptions → Technology and design inputs*.

## Overview

Phase A delivered live data: nodes appear in Home Assistant, and alerts fire. Nothing is kept
long-term, though, and the project's two headline results, **Packet Delivery Ratio** and
**latency**, cannot be measured yet (constitution VIII). Phase B adds the Data Management layer
(SRS layer 4). It quietly records every message as history, notices missing messages and late
deliveries, and keeps a tamper-proof trail of important events. It does this without changing
anything the Gateway, the nodes or Home Assistant already do.

### Actors

- **Operator**: a team member who looks at node history and events after the fact. In Phase B
  this is mostly Ron, and the whole team during the Stage F field test.
- **KPI owner**: whoever reports Packet Delivery Ratio and latency for the field test.
- **Message publisher**: the Gateway (Yair), the fixture publisher, or a person using Home
  Assistant's `mqtt.publish`. It is unchanged by this feature.
- **Developer**: a future maintainer who may add new fields or replace the storage technology.

### KPI impact (constitution VIII)

This feature makes two SRS KPIs **measurable**: **Packet Delivery Ratio**, from sequence gaps,
and **end-to-end latency**, from the Gateway receive time compared with the node time. It does
not change them. The values are computed per node and per time window, from stored raw data, so
every reported figure can be traced back to individual messages.

## User Scenarios & Testing *(mandatory)*

### User Story 1 – Every message becomes permanent history (Priority: P1)

The Operator starts the team stack with the usual single command. From then on, every valid
message any node sends is stored with its node, type, time and values. Optional fields that are
new, or that no one has defined yet, are stored too, without anyone changing the service.

**Why this priority**: Without stored history, none of the other stories can work, and no KPI
can be reported. It is the MVP.

**Independent Test**: Start the stack. Publish the v0.1 example messages plus one battery
message carrying two extra fields (`temperature`, `rssi`). Query the stored history: every
message is there with its values and both extra fields.

**Acceptance Scenarios**:

1. **Given** a freshly started stack with empty storage, **When** the stack is started with the
   documented single command, **Then** the broker, Home Assistant, the storage service and the
   data service all become healthy, and the storage structure is created automatically with no
   manual step.
2. **Given** the stack is running, **When** a valid `battery`, `heartbeat` or `location` message
   is published, **Then** exactly one history record exists for it, holding the node id, the
   message type, the node timestamp in UTC, the time this service received it, and its typed
   values (voltage and percentage, or latitude and longitude).
3. **Given** the stack is running, **When** a valid message carries fields the contract does not
   define (e.g. `temperature: 24.5`, `rssi: -97`), **Then** the record also holds those fields
   with their values, and they can be searched by name and value, with no code or configuration
   change.
4. **Given** a message that breaks the contract (missing a required field, wrong type, topic and
   payload disagreeing, or not JSON), **When** it arrives, **Then** no history record is created.
   An audit entry "message rejected" names the topic and the reason, and the service keeps
   running.
5. **Given** a node publishes for the first time, **When** its first valid message is stored,
   **Then** one audit entry "node onboarded" is recorded for that node, and never again for the
   same node.

---

### User Story 2 – Missing messages are detected and counted (Priority: P1)

Each node numbers its messages with a sequence counter (contract §5, `seq_num`). The service
remembers the last number it saw for each node. When numbers are skipped, it records how many
messages went missing, so the team can compute the Packet Delivery Ratio per node and per time
window.

**Why this priority**: Packet Delivery Ratio is the project's main result (constitution VI and
VIII), and the Data layer is where it is measured.

**Independent Test**: For one node, publish messages with sequence numbers 1 and then 4. One
missing-data event shows 2 missing messages (expected 2, received 4), with a matching audit
entry. Restart the service, then publish 5: no new gap appears.

**Acceptance Scenarios**:

1. **Given** the last sequence number stored for node-01 is 1, **When** a message with
   sequence number 4 arrives, **Then** one missing-data event is recorded with expected 2,
   received 4 and missing count 2, and one audit entry "sequence gap" with the same details.
2. **Given** the last sequence number for node-01 is 7, **When** a message with sequence number
   5 or 7 arrives (a late or repeated delivery), **Then** the message is still stored, marked as
   a duplicate or out-of-order delivery, and no gap is recorded. The last sequence number stays
   7.
3. **Given** the service has stored sequence numbers up to 10 for node-01, **When** the service
   restarts and the next message has sequence number 11, **Then** no gap is recorded. The last
   sequence number per node survives restarts.
4. **Given** a node reboots and its counter restarts (sequence number 0, or a number far below
   the last one, see *Assumptions*), **When** that message arrives, **Then** it is treated as a
   counter reset. An audit entry "sequence reset" is recorded, the new number becomes the
   baseline, and no gap or duplicate is reported.
5. **Given** a time window and a node, **When** the KPI owner asks for the delivery figures,
   **Then** the service reports messages received, messages missing and the delivery ratio,
   received ÷ (received + missing), for that node and window.

---

### User Story 3 – Network latency is measured without GPS noise (Priority: P2)

When the Gateway states when it received a message, the service computes how long the message
took to cross the network. It does this only for `battery` and `heartbeat` messages, whose
timestamp is the moment the node sent them. For `location` messages, the timestamp is when the
GPS fix was taken, which can be much older. That difference is stored separately as "location
age", so it never inflates latency figures.

**Why this priority**: Latency is the second headline KPI, but it depends on Gateway-supplied
information (see FR-009), so it comes after the P1 stories.

**Independent Test**: Publish a `battery` message whose node time is 2.5 s before its Gateway
receive time and whose time source is "node". Its latency is 2.5 s. Publish a `location`
message whose node time is 40 s before its Gateway receive time. Its latency is empty and its
location age is 40 s.

**Acceptance Scenarios**:

1. **Given** a `battery` or `heartbeat` message whose time source is "node" and which carries a
   Gateway receive time, **When** it is stored, **Then** its latency is the Gateway receive time
   minus the node timestamp, in seconds, and never below 0.
2. **Given** a `location` message with a Gateway receive time, **When** it is stored, **Then**
   its latency is empty and its location age holds that difference, never below 0.
3. **Given** a message without a Gateway receive time, or whose time source is "gateway",
   **When** it is stored, **Then** its latency is empty.
4. **Given** a message whose time source is "gateway" (the node's clock is not synchronized),
   **When** it is the first such message after the node's clock was trusted (or the node's first
   message ever), **Then** one audit entry "clock unsynchronized" is recorded. When the node later
   sends "node"-sourced time again, one audit entry "clock resynchronized" is recorded. Repeated
   messages in the same state add no entries.
5. **Given** a node and a time window, **When** the KPI owner asks for latency figures, **Then**
   the service reports count, mean, minimum, maximum, median (p50) and 95th percentile (p95),
   using only `battery` and `heartbeat` messages that have a latency.

---

### User Story 4 – A tamper-proof audit trail (Priority: P2)

Important events are written to an append-only audit trail with the node, the time, a severity
and the details: a node joining, a node going offline or coming back online (as decided by Home
Assistant), clock problems, sequence gaps and resets, rejected messages and detected anomalies.
Entries can be read but never changed or deleted by the service.

**Why this priority**: The field-test report needs a trustworthy record of what happened and
when. It also replaces the v0.1 "audit via HA logbook" stop-gap (`docs/alert-policy.md` §5).

**Independent Test**: Make a node go offline in Home Assistant, then bring it back. Two audit
entries exist ("node offline", "node online"). Try to modify or delete an audit entry through
the storage layer: the attempt fails and the entry is unchanged.

**Acceptance Scenarios**:

1. **Given** Home Assistant publishes `offline` for node-01, **When** the service receives it,
   **Then** one audit entry "node offline" is recorded for node-01. A later `online` records
   "node online".
2. **Given** the service restarts and the broker replays the stored online/offline state of
   every node, **When** a replayed state equals the last state already recorded for that node,
   **Then** no new audit entry is created.
3. **Given** Home Assistant removes a node (an empty online state), **When** the service
   receives it, **Then** one audit entry "node removed" is recorded. The node's history is kept.
4. **Given** any audit entry, **When** anything tries to change or delete it through the
   service's storage interface or directly in storage, **Then** the attempt is refused.
5. **Given** an audit entry, **Then** it holds an event type, the node (if any), when the event
   happened, a severity (`info`, `warning` or `critical`) and structured details.

---

### User Story 5 – Rolling statistics and anomaly flags (Priority: P3)

For each node, the service keeps a short recent window of battery voltage and latency values. It
keeps summary figures for that window (mean, min, max, spread, p50 and p95 latency) and values
scaled to 0–1 within the window. It flags a value that stands out sharply from the node's recent
behaviour, such as a sudden voltage drop or a latency spike.

**Why this priority**: It is useful for early warning and for the report, but the core data (US1
to US4) must exist first.

**Independent Test**: Send 30 normal battery messages for one node (about 3.70 V), then one at
3.20 V. The last message produces one audit entry "anomaly" with the value, the window mean, the
spread and the score. The 30 normal messages produce none.

**Acceptance Scenarios**:

1. **Given** a node has at least the minimum number of recent values (see *Assumptions*), **When**
   a new voltage or latency value differs from the window mean by more than 2.5 standard
   deviations, **Then** one audit entry "anomaly" is recorded, with the metric, the value, the
   window mean, the standard deviation and the score.
2. **Given** a node has fewer values than the minimum, or all recent values are identical,
   **When** a new value arrives, **Then** no anomaly is flagged.
3. **Given** a node with recent data, **When** the Operator asks for its rolling statistics,
   **Then** mean, min, max and standard deviation (voltage and latency), p50 and p95 (latency),
   and the min-max-scaled latest values are returned.
4. **Given** `location` messages, **Then** they never take part in latency statistics or latency
   anomaly detection.

---

### User Story 6 – Continuous test traffic from the fixture publisher (Priority: P3)

A developer can make the existing fixture publisher run continuously. It simulates several
nodes, with batteries slowly draining, an optional share of deliberately skipped messages
(creating sequence gaps), and an optional share of messages with an unsynchronized clock. All of
it can be tested without hardware. Day-to-day manual testing stays in Home Assistant, using its
publish action.

**Why this priority**: It makes US2, US3 and US5 testable at scale without hardware (constitution
II), but each story can also be tested with single messages.

**Independent Test**: Run the publisher in continuous mode with 3 nodes and a 10 % skip rate for
a few minutes. Three nodes appear with history. The number of missing messages the service
records equals the number the publisher reports it skipped.

**Acceptance Scenarios**:

1. **Given** continuous mode with N nodes, **When** it runs, **Then** each node publishes
   `battery`, `heartbeat` and occasional `location` messages at a set interval, with an
   increasing sequence number and a battery level that slowly falls.
2. **Given** a skip rate of p, **When** it runs, **Then** about that share of messages is
   numbered but not sent, and when it stops the publisher prints how many it skipped per node.
3. **Given** an unsynchronized-clock option, **When** it runs, **Then** a share of messages
   carries time source "gateway".
4. **Given** any message the publisher sends, **Then** it passes the shared contract check
   first. It never sends a message the contract would reject.
5. **Given** continuous mode is not requested, **Then** the publisher behaves exactly as in
   Phase A.

---

### User Story 7 – Storage can be replaced without touching the rest (Priority: P3)

All reading and writing of stored data goes through one defined storage interface. Message
handling, validation and statistics depend only on that interface. A second, simple storage
implementation (for example, in memory) passes the same behaviour tests as the production one.
That proves a later move (for example to a time-series or search store) would touch only the
storage part.

**Why this priority**: The request asks for it explicitly, as a hedge for v0.2+ (TimescaleDB,
Elasticsearch). It has no user-visible effect in Phase B.

**Independent Test**: Run one behaviour test suite against both storage implementations. Both
pass. The message-handling code imports no storage-specific code.

**Acceptance Scenarios**:

1. **Given** the storage behaviour test suite, **When** it runs against the production storage
   and against the in-memory storage, **Then** every test passes for both.
2. **Given** the message-handling, validation and statistics parts, **Then** none of them refers
   to a specific storage technology.

---

### Edge Cases

- **Replayed retained messages.** Every v0.1 message is retained (contract §2), so on every
  (re)connect the broker re-sends the last message of each topic. A message identical in node,
  type, timestamp and sequence number to one already stored is a replay. It is not stored again
  and causes no gap, duplicate flag or audit entry.
- **No sequence number.** `seq_num` is optional in v0.1. Such messages are stored normally, but
  take no part in gap detection, and the delivery figures report them as "not countable".
- **Huge forward jump** (e.g. 5 → 4 000 000). It is above the reset threshold, so it is treated
  as a counter reset (audit "sequence reset", severity `warning`), not as millions of missing
  messages.
- **Counter wrap-around** (2³²−1 → 0). It is treated as a counter reset.
- **Timestamp in the future** (node clock ahead). Latency is clamped to 0, the record keeps the
  raw values, and the audit trail does not flag it in Phase B.
- **Reserved topics** (`…/cmd`, `solaris/gateway/…`). The service ignores them. The ACL already
  blocks publishing to them in v0.1.
- **Unknown message types** on `solaris/nodes/<id>/<new_type>` (v0.2+, e.g. `sensor_data`). If
  the common fields are valid, the message is stored with its type and all its other fields kept
  as extra fields. Otherwise it is rejected (audit "message rejected").
- **Storage temporarily unavailable.** The service keeps running, buffers incoming messages in
  memory up to a limit (see *Assumptions*), writes them in arrival order when storage returns,
  and records an audit entry for the outage. If the buffer overflows, the dropped count is logged
  and audited.
- **Broker unavailable.** The service reconnects automatically. Missed live messages are
  recovered only as far as retained messages allow, and sequence-gap detection reports the rest
  as missing.
- **Very old message** (e.g. flushed from a Gateway buffer after an outage). It is stored with
  its original timestamp. Its latency reflects the real delay, and it may be flagged as an
  anomaly, which is correct.
- **Two messages from different nodes at the same instant.** They are independent. Per-node
  state is never shared.

## Requirements *(mandatory)*

### Functional Requirements

**Stack and connection**

- **FR-001**: The team stack MUST include a storage service and the data service, alongside the
  existing broker and Home Assistant. All four MUST start with the existing single start command,
  report health, and keep stored data across restarts.
- **FR-002**: The storage structure MUST be created or upgraded automatically when the data
  service starts, with no manual step. An upgrade MUST NOT lose existing data.
- **FR-003**: The data service MUST connect to the broker as the read-only `observer` user. All
  connection settings and secrets MUST come from local, git-ignored settings, with a committed
  example file.
- **FR-004**: The data service MUST receive all node messages (`solaris/nodes/<id>/<type>`) and
  Home Assistant's online state per node (`solaris/ha/nodes/<id>/online`). It MUST NOT publish
  anything.

**Validation and normalization**

- **FR-005**: The data service MUST validate every node message against the v0.1 contract rules
  (§3) using the shared contract definitions (constitution III), turn numbers sent as numeric
  text into numbers where the contract allows, and convert every timestamp to UTC.
- **FR-006**: Fields the contract does not define MUST NOT cause rejection (tolerant reader,
  contract §5). They MUST be stored with the record and MUST be searchable by name and value.
- **FR-007**: Invalid messages MUST NOT create history records. Each MUST create an audit entry
  "message rejected" with the topic and the validation reason.
- **FR-008**: Every stored record MUST carry this service's own receive time (constitution VI),
  in addition to the node timestamp and, when present, the Gateway receive time.

**Latency**

- **FR-009**: The Gateway receive time and the time source MUST be defined in a **contract v0.2
  amendment** (`contracts/mqtt-v0.2.md`, an additive minor version, contract §5.3) as two
  **optional** fields on all node messages:
  - `gw_received_at`: when the Gateway received the message from the mesh, UTC, in the same
    format as `timestamp`.
  - `timestamp_source`: `node` (the node's clock set `timestamp`) or `gateway` (the node's clock
    is not synchronized, so the Gateway set `timestamp`). When the field is absent, the value is
    `node`.

  The amendment, with its schema and example fixtures, MUST be signed off by the MQTT contract's
  reviewers before FR-010 to FR-012 are implemented (constitution I). The data service MUST read
  both fields through the shared contract definitions. v0.1 messages without them stay valid and
  are handled as in FR-010.
- **FR-010**: Latency MUST be computed only for `battery` and `heartbeat` messages that have a
  Gateway receive time and time source "node". It is the Gateway receive time minus the node
  timestamp, in seconds, and never below 0. In every other case latency MUST be empty.
- **FR-011**: For `location` messages with a Gateway receive time, the same difference MUST be
  stored as **location age** (never below 0), and latency MUST be empty.
- **FR-012**: For each node, the data service MUST record an audit entry when its time source
  changes, "clock unsynchronized" (to "gateway") or "clock resynchronized" (back to "node"), and
  for a node whose first message has time source "gateway". It MUST NOT record one per message.

**Missing data**

- **FR-013**: For each node, the data service MUST keep the last accepted sequence number and
  restore it after any restart.
- **FR-014**: When a message's sequence number is greater than the last + 1, the service MUST
  record one missing-data event (node, detection time, expected number, received number, missing
  count) and one audit entry "sequence gap" with the same details.
- **FR-015**: A sequence number equal to or below the last, but within the reset threshold, MUST
  be stored with a duplicate/out-of-order marker in its record. It MUST NOT change the last
  sequence number or produce a gap.
- **FR-016**: A sequence number of 0, or one that differs from the last (in either direction) by
  more than the reset threshold, MUST be treated as a counter reset. That means an audit entry
  "sequence reset" and a new baseline, with no gap and no duplicate marker.
- **FR-017**: Replayed retained messages (identical node, type, timestamp and sequence number to
  a stored record) MUST NOT be stored again, and MUST NOT affect gap, duplicate, clock or anomaly
  logic.
- **FR-018**: The data service MUST provide, for a chosen node (or all nodes) and time window, the
  messages received, messages missing and the delivery ratio. Messages without a sequence number
  MUST be reported separately as not countable.

**Audit trail**

- **FR-019**: The data service MUST keep an append-only audit trail. Each entry has an event type,
  the node (optional), when it happened, a severity (`info`, `warning` or `critical`) and
  structured details. Event types in Phase B are: node onboarded, node online, node offline, node
  removed, clock unsynchronized, clock resynchronized, sequence gap, sequence reset, message
  rejected, anomaly, and storage outage.
- **FR-020**: Audit entries MUST NOT be changeable or deletable through the storage interface, and
  the storage itself MUST refuse changes and deletions.
- **FR-021**: An online/offline state from Home Assistant MUST create an audit entry only when it
  differs from the last state recorded for that node. An empty state MUST be recorded as "node
  removed".

**Statistics and anomalies**

- **FR-022**: For each node, the data service MUST keep a sliding window of recent battery voltage
  values and of recent latency values (`battery`/`heartbeat` only). Over each window it computes
  mean, minimum, maximum and standard deviation, and for latency also p50 and p95. It also
  computes min-max-scaled values (0–1) of the latest value within its window.
- **FR-023**: When a new value is more than 2.5 standard deviations from its window mean (|z| >
  2.5), the service MUST record an audit entry "anomaly" with the metric, value, mean, standard
  deviation and score. It MUST NOT flag anything while the window has fewer values than the
  minimum or a standard deviation of 0.
- **FR-024**: Windows MUST be rebuilt from stored history after a restart, so anomaly detection
  continues without a warm-up gap.
- **FR-025**: The Operator MUST be able to get a node's current rolling statistics and, for a
  chosen window, its latency summary (count, mean, min, max, p50, p95).

**Storage independence**

- **FR-026**: All reading and writing of history, audit entries, missing-data events and
  per-node sequence state MUST go through one storage interface. Message handling, validation
  and statistics MUST NOT depend on a specific storage technology.
- **FR-027**: A second, in-memory implementation of the storage interface MUST exist, and one
  shared behaviour test suite MUST pass against both implementations.

**Continuous test mode**

- **FR-028**: The fixture publisher MUST offer an optional continuous mode. Its settings are the
  number of nodes, the publish interval, a skip rate (0–1) for deliberately skipped sequence
  numbers, and a share of messages with time source "gateway". Battery levels MUST fall gradually
  over time.
- **FR-029**: In continuous mode, every message MUST pass the shared contract check before it is
  sent. That is the v0.2 check when it sends `gw_received_at` or `timestamp_source`, so the mock
  follows the contract exactly (constitution II). On exit, the publisher MUST print per-node counts of sent and skipped messages.
- **FR-030**: Without the continuous option, the publisher MUST behave exactly as in Phase A.

### Key Entities

- **Telemetry Record**: one accepted message. It holds the node id, message type, node
  timestamp (UTC), this service's receive time, the Gateway receive time (optional), time source
  (optional), sequence number (optional), latency (optional), location age (optional), voltage
  and percentage (battery), latitude and longitude (location), a duplicate/out-of-order marker,
  and all extra fields as searchable key-value data. It is never changed after it is stored.
- **Audit Entry**: one significant event: event type, node (optional), occurred-at time,
  severity, and structured details. It is append-only.
- **Missing-Data Event**: one detected gap: node, detection time, expected sequence number,
  received sequence number, missing count. Linked to the matching audit entry.
- **Node Sequence State**: per node, the last accepted sequence number, when it was last updated,
  the last time source, and the last online state recorded. It survives restarts.
- **Rolling Window** (derived, not stored): per node and metric (voltage, latency), the recent
  values and the statistics computed from them. It is rebuilt from history on start.
- **Delivery Summary** (derived): per node and time window, received, missing, not countable and
  the delivery ratio.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: From a stopped stack, one documented command brings all four services to healthy,
  with the storage structure in place, in under 2 minutes on a team laptop (images already
  downloaded).
- **SC-002**: In a test run of 1 000 valid messages from 10 simulated nodes, 100 % are stored
  exactly once, each within 2 seconds of arrival.
- **SC-003**: In a continuous run with a 10 % skip rate, the total missing count the service
  reports equals the number of messages the publisher reports as skipped, exactly, for every
  node.
- **SC-004**: For messages with known times, every stored latency and location age equals the
  expected value within 1 ms. Zero `location` records have a latency value.
- **SC-005**: After 3 restarts of the data service during a continuous run, there are zero
  duplicate history records from replayed messages, zero false gaps, and zero repeated
  online/offline audit entries.
- **SC-006**: A battery message with 3 previously unseen fields is stored, and can be found by
  each field's name and value, with no change to code or configuration.
- **SC-007**: An injected sudden voltage drop (≥ 0.5 V below a stable 30-message window) is
  flagged as an anomaly in 100 % of trials. Over 1 000 normal messages (small random variation),
  fewer than 1 % are flagged.
- **SC-008**: The storage behaviour test suite passes 100 % against both the production storage
  and the in-memory storage.
- **SC-009**: 100 % of attempts to change or delete an audit entry are refused, and the entry is
  unchanged afterwards.
- **SC-010**: The KPI owner can produce a per-node Packet Delivery Ratio and latency (p50/p95)
  report for any time window in under 5 minutes, following the README.

## Assumptions

### Scope and dependencies

- **Contract**: `contracts/mqtt-v0.1.md` (signed off, task T045 of feature 002) is the source of
  truth for topics and payloads. Phase B only adds a consumer. The only contract change is the
  v0.2 minor amendment in FR-009, which adds 2 optional fields. It is additive, so existing v0.1
  publishers, Home Assistant and the Phase A fixtures keep working unchanged.
- **Sign-off dependency**: US3 (latency) and the clock audit entries (FR-012) are blocked until
  the v0.2 amendment is signed. US1, US2, US4, US5 and US7 do not depend on it and can proceed
  in parallel. The Gateway (Yair) adopts the fields in its own layer's work; until then,
  latency is measured with the continuous test mode (US6).
- **Read-only**: the data service only listens. Home Assistant remains the only writer of
  `solaris/ha/#` and the only decider of online/offline (feature 002). The service records HA's
  decisions; it does not repeat them.
- **Layer ownership**: the data service is in the Data & HA layer (Ron). Its code needs a new
  top-level folder (for example `ingestor/`). That folder must be added to Ron's list in
  constitution IV, which is a PATCH amendment proposed during planning.
- **Out of scope**: dashboard redesign and node grouping (Phase E); downlink commands, command
  queuing and command authentication (Phases D/E); data export and visualization beyond the
  delivery and latency summaries; data retention or purge rules.

### Defaults chosen (adjustable in planning)

- **Reset threshold** for sequence numbers: 1 000. At the default 15-minute reporting interval
  this is more than 10 days of messages, so a real outage still shows as a gap.
- **Rolling window**: the last 50 values per node and metric. **Minimum** before anomaly
  detection: 10 values.
- **Storage outage buffer**: up to 10 000 messages held in memory.
- **Retention**: keep all data for the whole project. Field-test volumes (tens of nodes, about 4
  messages per hour each) are small.
- **Time source**: a message without `timestamp_source` counts as "node" for clock-state
  tracking. Latency still needs a Gateway receive time (FR-010).
- **Duplicate marker**: stored with the record as a service-added marker, kept clearly separate
  from fields that came from the node.

### Technology and design inputs (from the request; decided in `/speckit-plan`)

The request names these, and they are recorded here so planning does not lose them. They are not
requirements on behaviour:

- **Storage and migrations**: PostgreSQL 16+ in the Compose stack (persistent volume,
  healthcheck), with SQLAlchemy 2.0 and Alembic migrations applied on start.
- **Validation**: Pydantic v2 models with `extra="allow"`, keeping `model_extra`.
- **Statistics**: NumPy.
- **Storage interface**: `TelemetryRepository` in `storage/base.py`, with
  `PostgresTelemetryRepository` in `storage/postgres.py`.
- **Tables**: `telemetry_records` (normalized columns plus a GIN-indexed `extra_data` JSONB),
  `audit_logs` (`event_type`, `device_id`, `occurred_at`, `severity`, `details` JSONB) and
  `missing_data_events` (`device_id`, `detected_at`, `expected_seq`, `received_seq`,
  `missing_count`).
- **Service settings**: environment variables `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER=observer`,
  `MQTT_PASS` and `DATABASE_URL`.
- **Publisher options**: `--loop`, `--nodes <N>` and `--drop-rate <float>` on
  `simulator/publish_fixture.py`.
- **Complexity tracking**: the storage abstraction with two implementations, and a second
  database service, are added complexity under constitution VII. They are justified by the
  request's explicit v0.2+ storage-swap goal and by FR-027.
