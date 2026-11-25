# Feature Specification: Phase B – Extensible Data Management Service

**Feature Branch**: `003-data-management-service`

**Created**: 2026-11-23

**Status**: Draft, revised 2026-11-23 after Yair's review of Phase B (decisions D1–D3, see
*Revision 2026-11-23* at the end)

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
(SRS layer 4). It quietly records every message as history, notices `seq_num` gaps (kept for
analysis, not counted as losses since contract #29), duplicates and late deliveries, and keeps a tamper-proof trail of important events. It does this without changing
anything the Gateway, the nodes or Home Assistant already do.

### Actors

- **Operator**: a team member who looks at node history and events after the fact. In Phase B
  this is mostly Ron, and the whole team during the Stage F field test.
- **KPI owner**: whoever reports Packet Delivery Ratio and latency for the field test.
- **Message publisher**: the Gateway (Yair), the fixture publisher, or a person publishing as
  the `publisher` broker user. Home Assistant's `mqtt.publish` cannot write node topics (broker
  ACL). Publishers are unchanged by this feature.
- **Receiving device**: the device that first receives a frame from the mesh and stamps
  `gw_received_at`. In Phase B that is the Gateway; in the extended network it can be an
  Advanced Node that later forwards stored messages to HQ over cellular (store & forward).
- **Developer**: a future maintainer who may add new fields or replace the storage technology.

### KPI impact (constitution VIII)

This feature makes two SRS KPIs **measurable**: **mesh latency** (below) and the data side of
**Packet Delivery Ratio**. *Amended 2026-11-26 (contract #29, §5.5 and Q2)*: a `seq_num` gap is not a
lost message, because a node's seq also advances on frames with no MQTT topic, on retries and on
ACKs; the official field-test PDR comes from the Gateway board's USB log
(`tools/kpi/link_report.py`). The data service reports the **reporting rate at HQ** instead
(LOCATION report cycles received ÷ expected, specs/005 FR-071). And **mesh latency**, from the time the receiving device got the message
off the mesh compared with the node time. Mesh latency deliberately excludes any later
store-and-forward or cellular delay on the way to HQ. It does not change either KPI. The values are computed per node and per time window, from stored raw data, so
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

### User Story 2 – Sequence gaps, duplicates and reboots are detected and kept (Priority: P1)

Each node numbers its messages (contract §5.5, `seq_num`). The number has two parts: the
node's **boot counter** (epoch) and a **per-boot counter** (seq), and `seq_num` = epoch × 65 536 +
seq (decision D3). The firmware raises the epoch by one at every reboot **and** when seq passes
65 535 (then seq restarts at 0), so `seq_num` simply goes up by one per message, also across that
wrap; only a reboot makes it jump (answer A4). The service remembers the last number per node. When
numbers are skipped within a boot, it records the gap (how many values were skipped) as an INFO
`seq_gap` for analysis; a reboot is logged as a reset. *Since contract #29 a skipped value is not a
lost message* (the node's seq also advances on frames with no topic, retries and ACKs): the
field-test PDR is measured on the Gateway's USB log (`tools/kpi/link_report.py`), and the service's
delivery report gives the reporting rate at HQ (specs/005 FR-071).

**Why this priority**: order, duplicates, reboots and gaps are what the Data layer can see of the
radio link (constitution VI); the PDR itself is measured where every frame is seen (contract §5.5).

**Independent Test**: For one node in boot 5, publish per-boot numbers 10 and then 14. One
seq gap row shows 3 values skipped (expected 5:11, received 5:14), with a matching INFO `seq_gap`
audit entry. Restart the service, then publish 5:15: no new gap appears. For a second node, publish 5:65 535
and then 6:0: it is simply the next message. Publish 7:0 (the node rebooted): one "sequence reset" entry with reason
"reboot", and no gap.

In the scenarios below, `e:n` means boot counter *e* and per-boot counter *n*, i.e. `seq_num`
= e × 65 536 + n.

**Acceptance Scenarios**:

1. **Given** the last number stored for node-01 is 3:1, **When** a message numbered 3:4 arrives,
   **Then** one seq gap row is recorded with expected 3:2, received 3:4 and 2 values skipped, and
   one INFO audit entry `seq_gap` with the same details (not a loss, contract #29).
2. **Given** the last number for node-01 is 3:7, **When** a message numbered 3:5 or 3:7 arrives
   (a late or repeated delivery), **Then** the message is still stored, marked as a
   duplicate or out-of-order delivery, and no gap is recorded. The last number stays 3:7.
3. **Given** the service has stored numbers up to 3:10 for node-01, **When** the service
   restarts and the next message is 3:11, **Then** no gap is recorded. The last number per node
   survives restarts.
4. **Given** the last number for node-01 is 3:65 000, **When** a message from a newer boot
   arrives that is not the next number (e.g. 4:0), **Then** it is a reboot: one audit entry
   "sequence reset" with reason "reboot" (info) and both boot counters, the new number becomes the
   baseline, and nothing is counted as missing (not a gap of 535).
5. **Given** the last number for node-01 is 5:65 535, **When** 6:0 arrives, **Then** it is the next
   message (the per-boot counter wrapped): no reset, no gap.
6. **Given** the last number for node-01 is 6:0, **When** a message from an older boot arrives
   (e.g. 5:9), **Then** it is a counter reset with reason "backward": an audit entry, a new
   baseline, no gap and no duplicate marker.
7. **Given** a time window and a node, **When** the KPI owner asks for the delivery figures,
   **Then** the service reports LOCATION report cycles received ÷ expected (the reporting rate at
   HQ, specs/005 FR-071), messages received, `seq_num` values skipped (not losses, contract #29) and
   not-countable messages; the official field-test PDR comes from `tools/kpi/link_report.py`.

---

### User Story 3 – Network latency is measured without GPS noise (Priority: P2)

When the receiving device states when it took a message off the mesh (`gw_received_at`), the
service computes how long the message took to cross the **mesh**. Any later store-and-forward
or cellular delay to HQ is not part of it. It does this only for `battery` and `heartbeat`
messages, whose timestamp is the moment the node sent them. For `location` messages, the timestamp is when the
GPS fix was taken, which can be much older. That difference is stored separately as "location
age", so it never inflates latency figures.

**Why this priority**: Latency is the second headline KPI. It depends on the receiving device's
fields (FR-009), which contract v0.1 already defines and the Gateway already sends, so it has no
external gate; it comes after the P1 stories only by value.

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
a few minutes. Three nodes appear with history. The number of seq values the service records as
skipped equals the number the publisher reports it skipped.

**Acceptance Scenarios**:

1. **Given** continuous mode with N nodes, **When** it runs, **Then** each node publishes
   `battery`, `heartbeat` and occasional `location` messages at a set interval, numbered like a
   real node (boot counter × 65 536 + per-boot counter, each run being a new boot), with a
   battery level that slowly falls.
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

**Why this priority**: The request asks for it explicitly, as a hedge for later phases (TimescaleDB,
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
- **Several reboots while unheard** (e.g. 3:57 → 6:4). One "sequence reset", reason "reboot";
  nothing is counted as missing.
- **Messages lost exactly across a per-boot wrap** (e.g. 5:65 530 → 6:3). Accepted limitation: this
  looks the same as a reboot and is not counted as missing. It can only happen once per 65 536
  messages of a node (about 680 days at 15-minute reports).
- **Late message from an older boot** (e.g. a store-and-forward batch interleaved with live
  traffic). It is a reset with reason "backward" and becomes the baseline, so the next live message
  is logged as a reboot. Accepted limitation: forwarding devices send a node's messages in order
  (research R18), so this needs two delivery paths at once.
- **Store & forward delay** (extended network). A message received from the mesh by an Advanced
  Node may reach HQ minutes later, in a batch. Such a message is stored as a normal record: it
  is not a replay (its content is new) and not a duplicate (its number is in order). Its latency
  is unaffected, because it uses the receiving device's time, not the arrival at HQ; the arrival
  delay stays visible as the difference between this service's receive time and
  `gw_received_at`. A delay shorter than Home Assistant's offline window (missed reports ×
  interval, default 3 × 15 min) MUST NOT produce an offline alert or "node offline" entry. A
  longer delay may, and that is correct: HQ really heard nothing from the node for that long.
- **Timestamp in the future** (node clock ahead). Latency is clamped to 0, the record keeps the
  raw values, and the audit trail does not flag it in Phase B.
- **Reserved topics** (`…/cmd`, `solaris/gateway/…`). The service ignores them. The ACL already
  blocks publishing to them in v0.1.
- **Unknown message types** on `solaris/nodes/<id>/<new_type>` (future types, e.g.
  `sensor_data`). If the common fields are valid, the message is stored with its type and all its
  other fields kept as extra fields. Otherwise it is rejected (audit "message rejected"). This
  needs the common-fields check in the shared contract tooling (FR-031).
- **Storage temporarily unavailable.** The service keeps running, buffers incoming messages in
  memory up to a limit (see *Assumptions*), writes them in arrival order when storage returns,
  and records an audit entry for the outage. If the buffer overflows, the dropped count is logged
  and audited.
- **Broker unavailable.** The service reconnects automatically. Missed live messages are
  recovered only as far as retained messages allow, and sequence-gap detection reports the rest
  as missing.
- **Very old message** (e.g. flushed from a receiving device's buffer after an outage). It is
  stored with its original timestamp. Its latency covers only the mesh part (see *Store & forward
  delay*); only a real mesh delay can make it a latency anomaly.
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

- **FR-009**: The data service MUST use the two optional fields that contract **v0.1 §5.5**
  already defines (amended 2026-11-22), read through the shared contract definitions. There is
  no separate contract version and no sign-off gate for them (decision D1):
  - `gw_received_at`: when the **receiving device** (the first device that received the frame
    from the mesh: the Gateway, or an Advanced Node in the extended network) received it, UTC, in
    the same format as `timestamp`. It is **not** the arrival time at HQ after store & forward
    (decision D2). An arrival time at HQ may become a separate field later; that is out of scope.
  - `timestamp_source`: `node` (the node's clock set `timestamp`) or `gateway` (the node's clock
    was unknown, so the receiving device set `timestamp`). When absent, the value is `node`.

  Messages without these fields stay valid and are handled as in FR-010.
- **FR-010**: Latency MUST be computed only for `battery` and `heartbeat` messages that have a
  `gw_received_at` and time source "node". It is `gw_received_at` minus the node timestamp, in
  seconds, never below 0, and it measures **mesh latency only**. In every other case latency MUST
  be empty, in particular when `gw_received_at` is missing (e.g. from an Advanced Node whose clock
  is not synced yet, contract §5.5, answer A3).
- **FR-011**: For `location` messages with a `gw_received_at`, the same difference MUST be
  stored as **location age** (never below 0), and latency MUST be empty.
- **FR-012**: For each node, the data service MUST record an audit entry when its time source
  changes, "clock unsynchronized" (to "gateway") or "clock resynchronized" (back to "node"), and
  for a node whose first message has time source "gateway". It MUST NOT record one per message.

**Missing data**

- **FR-013**: The data service MUST read `seq_num` as boot counter = ⌊seq_num ÷ 65 536⌋ and
  per-boot counter = seq_num mod 65 536 (decision D3). For each node it MUST keep the last
  accepted number and restore it after any restart. With d = new − last:
- **FR-014**: If d = 1, the message is the next one, also when the per-boot counter wrapped into the
  next boot counter (A4). Otherwise, within the **same** boot counter, when d is above 1 and at most
  the reset threshold, the service MUST record one seq gap row (node, detection time, expected
  number, received number, number of values skipped) and one INFO audit entry `seq_gap` with the
  same details. A gap MUST NOT be reported as lost or missing messages (contract #29; formerly a
  WARNING "sequence gap").
- **FR-015**: Within the same boot counter, a number equal to or below the last, but within the
  reset threshold, MUST be stored with a duplicate/out-of-order marker in its record. It MUST NOT
  change the last number or produce a gap.
- **FR-016**: Otherwise the message MUST be treated as a counter reset: an audit entry "sequence
  reset" and a new baseline, with no gap and no duplicate marker. The reason is `reboot` (info) for
  a newer boot counter, `backward` (info) for an older boot counter, and within the same boot
  counter `zero` (number 0 after a higher one, info), `forward_jump` (above the threshold,
  warning) or `backward` (below minus the threshold, info). A reboot is never counted as missing
  messages.
- **FR-017**: Replayed retained messages (identical node, type, timestamp and sequence number to
  a stored record) MUST NOT be stored again, and MUST NOT affect gap, duplicate, clock or anomaly
  logic.
- **FR-018**: The data service MUST provide, for a chosen node (or all nodes) and time window,
  LOCATION report cycles received ÷ expected (reporting rate at HQ, specs/005 FR-071), messages
  received and `seq_num` values skipped (not lost messages, contract #29). Messages without a
  sequence number MUST be reported separately as not countable.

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

- **FR-026**: All reading and writing of history, audit entries, seq gap rows and
  per-node sequence state MUST go through one storage interface. Message handling, validation
  and statistics MUST NOT depend on a specific storage technology.
- **FR-027**: A second, in-memory implementation of the storage interface MUST exist, and one
  shared behaviour test suite MUST pass against both implementations.

**Continuous test mode**

- **FR-028**: The fixture publisher MUST offer an optional continuous mode. Its settings are the
  number of nodes, the publish interval, a skip rate (0–1) for deliberately skipped sequence
  numbers, and a share of messages with time source "gateway". Battery levels MUST fall gradually
  over time. Its `seq_num` MUST follow FR-013 like the firmware: each run is a new boot, and a
  per-boot counter past 65 535 raises the boot counter (A4). It MUST also offer simulated reboots
  (a share of ticks on which a node reboots) and simulated store & forward (some nodes' messages
  held and released later in order, with their original `gw_received_at`), and it SHOULD fill
  `gw_received_at` as the Gateway does.
- **FR-029**: In continuous mode, every message MUST pass the shared contract check before it is
  sent, so the mock follows the contract exactly (constitution II). On exit, the publisher MUST
  print per-node counts of sent and skipped messages.
- **FR-030**: Without the continuous option, the publisher MUST behave exactly as in Phase A.

**Contract changes this feature needs** (jointly owned `contracts/`: each MUST be agreed by the
reviewers named in the contract header, constitution I)

- **FR-031**: The shared contract tooling MUST offer a common-fields-only check for message types
  it does not know (contract §5.1), so consumers can accept future types (see *Edge Cases*). Any
  new example messages go under `contracts/examples/v0.1/` and MUST NOT duplicate the existing
  `battery__gateway_fields` and `heartbeat__clock_unsynced`.
- **FR-032**: Contract §5.5 MUST be reworded so that `gw_received_at` means the time the first
  device that received the frame from the mesh got it, not arrival at HQ (decision D2), and MUST
  state the receiving-device clock rule (answer A3): an Advanced Node that is not yet synced sends
  no time to nodes and does not fill `gw_received_at`.
- **FR-033**: Contract §5.5 MUST redefine `seq_num` as boot counter × 65 536 + per-boot counter,
  including the wrap rule (A4), replacing "+1 per message" and "planned to become required in
  v0.2". The decisions D2/D3 and Yair's answers A1, A3 and A4 MUST be recorded in contract §7 as
  answered questions (owner, date); A2 is not a contract question. The contract has only Q1 so far; these become new entries (task T085).

### Key Entities

- **Telemetry Record**: one accepted message. It holds the node id, message type, node
  timestamp (UTC), this service's receive time, the Gateway receive time (optional), time source
  (optional), sequence number (optional), latency (optional), location age (optional), voltage
  and percentage (battery), latitude and longitude (location), a duplicate/out-of-order marker,
  and all extra fields as searchable key-value data. It is never changed after it is stored.
- **Audit Entry**: one significant event: event type, node (optional), occurred-at time,
  severity, and structured details. It is append-only.
- **Seq Gap** (table `missing_data_events`, formerly "Missing-Data Event"): one detected gap:
  node, detection time, expected sequence number, received sequence number, number of values
  skipped (`missing_count`). Linked to the matching `seq_gap` audit entry. Not a loss (contract #29).
- **Node Sequence State**: per node, the last accepted number (boot counter and per-boot
  counter), when it was last updated, the last time source, and the last online state recorded.
  It survives restarts.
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
- **SC-003**: In a continuous run with a 10 % skip rate, the total skipped `seq_num` count the
  service records (`seq_skipped` / `missing_data_events`) equals the number of messages the publisher
  reports as skipped, exactly, for every node.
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
- **SC-010**: The KPI owner can produce a per-node reporting rate at HQ (LOCATION cycles received ÷
  expected) and latency (p50/p95) report for any time window in under 5 minutes, following the
  README; the PDR comes from `tools/kpi/link_report.py` (contract #29).
- **SC-011**: In a run where a share of messages reaches HQ up to 10 minutes late in batches
  (simulated store & forward), 100 % are stored exactly once, none is marked duplicate or causes a
  gap, every latency equals its mesh latency (within 1 ms), and no offline alert or "node offline"
  entry is produced.
- **SC-012**: In a run with simulated reboots, every reboot produces exactly one "sequence reset"
  (reason "reboot") and the skipped `seq_num` count equals the messages the publisher skipped within
  boots.

## Assumptions

### Scope and dependencies

- **Contract**: `contracts/mqtt-v0.1.md` (signed off, amended 2026-11-22 with §5.5's
  `gw_received_at` and `timestamp_source`) is the source of truth for topics and payloads. There
  is no contract v0.2 in this feature (D1). The contract changes this feature still needs are
  FR-031 to FR-033: wording and redefinitions inside v0.1 plus tooling, each agreed by the
  contract's reviewers. Existing publishers, Home Assistant and the Phase A fixtures keep working.
- **Gateway readiness**: the Gateway fills `gw_received_at` and `timestamp_source`, with tests,
  on branch `feature/gateway-publish` (not merged into `main` yet; Yair's sign-off for the Gateway
  side). The v0.1 examples for both fields are already on `main` (PR #6: 2 valid, 2 invalid). US3
  and the clock audit entries (FR-012) therefore have no external gate.
- **Receiving-device clock** (answer A3): the Gateway and Advanced Nodes sync their clocks from GPS
  (T-Beam L76K) and from NTP over cellular when available. A device that is not synced yet does not
  fill `gw_received_at`, so those messages simply have no latency (FR-010).
- **Read-only**: the data service only listens. Home Assistant remains the only writer of
  `solaris/ha/#` and the only decider of online/offline (feature 002). The service records HA's
  decisions; it does not repeat them.
- **Layer ownership**: the data service is in the Data & HA layer (Ron), in `ingestor/`
  (constitution v2.0.2, done).
- **Out of scope**: dashboard redesign and node grouping (Phase E); downlink commands, command
  queuing and command authentication (Phases D/E); data export and visualization beyond the
  delivery and latency summaries; data retention or purge rules.
- **Constraints recorded for the later downlink feature** (answer A1, not built in 003): the
  protocol has no execution report. A node sends ERROR when a command fails; success shows in its
  next report (e.g. REPORT_NOW reports at once). Command states in HA are therefore queued →
  delivered (ACK) → failed (ERROR), never "executed". A separate "executed" state only if the Edge
  layer (Oshri) adds an execution report later.

### Defaults chosen (adjustable in planning)

- **Sequence numbering** (D3, A4, #29): the per-boot counter starts at 0 at every cold boot and wraps
  into the next boot counter after 65 535 (`MeshCommBase::takeSeq`, tested in the firmware). **Reset
  threshold** within one boot counter: 1 000, as before. Answered 2026-11-25 (Weaam, PR #29, OQ-3):
  a node's `seq` advances on every radio transmission (including frames without an MQTT topic,
  retries and ACKs), so a `seq_num` gap is **not** a lost message.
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
  `missing_data_events` (seq gaps: `device_id`, `detected_at`, `expected_seq`, `received_seq`,
  `missing_count` = values skipped).
- **Service settings**: environment variables `MQTT_HOST`, `MQTT_PORT`, `MQTT_USER=observer`,
  `MQTT_PASS` and `DATABASE_URL`.
- **Publisher options**: `--loop`, `--nodes <N>` and `--drop-rate <float>` on
  `simulator/publish_fixture.py`.
- **Complexity tracking**: the storage abstraction with two implementations, and a second
  database service, are added complexity under constitution VII. They are justified by the
  request's explicit storage-swap goal for later phases and by FR-027.

### Open questions (answered)

| # | Question | Answer | Who & when |
|---|---|---|---|
| OQ-1 | How is the receiving device's clock synchronized, and what happens before sync? | GPS (T-Beam L76K) and NTP over cellular when available. An unsynced receiving device sends no time to nodes and publishes no unsynced times: it **holds** frames with monotonic `rx_millis` and publishes them with computed `gw_received_at` once synced (frames held across a restart are dropped and counted). | Yair, 2026-11-23 / revised 2026-11-24 (PR #21) |
| OQ-2 | How is `seq_num` encoded from `epoch` and `seq`? | `seq_num = epoch × 65 536 + seq`, where `epoch` is the cold-boot counter (power-on or reset, continuing from RTC memory across deep-sleep wake-ups). | Weaam & Yair, 2026-11-23 (PR #21) |
| OQ-3 | Does `seq` start at 0, how does it wrap at 65 535, and is a `seq_num` gap a lost message? | `seq` starts at 0 on cold boot and wraps past 65 535 into `epoch + 1`, `seq = 0`. A `seq_num` gap is **not** a lost message: `seq` advances on every radio transmission (retries, ACKs, and frame types with no MQTT topic). Kept as INFO `seq_gap` only. | Weaam, 2026-11-23 (PR #21) & 2026-11-25 (PR #29) |
| OQ-4 | How is Packet Delivery Ratio (PDR) measured for the field test? | Official PDR comes from `tools/kpi/link_report.py` on the Gateway USB log (`gateway/publish.py --log`), never from `seq_num` gaps. `ingestor.report delivery` reports LOCATION cycles received ÷ expected (reporting rate at HQ). | Ron / team, 2026-11-25 (SCRUM-33) |
| OQ-5 | What format, names and units carry `SENSOR_DATA` readings? | Names and units come directly from the binary sensor type registry (`temperature`, `humidity`, `pressure`, `illuminance`, `soil_moisture`, `voltage`, plus `0x80`–`0x85`: `altitude`, `acceleration`, `angular_rate`, `magnetic_field`, `heading`, `tilt`), `INT32_MIN` → `null` (failed read), published on `solaris/nodes/<device_id>/sensors` (§3.6). | Weaam, 2026-11-25 (SCRUM-19); Oshri, 2026-11-25 (PR #36) |
| OQ-6 | How is `tag_id` derived from BLE beacons? | 32-bit unsigned value (8 lowercase hex digits): iBeacon `major << 16 \| minor`; Eddystone-UID = last 4 bytes of the 6-byte instance id. | Oshri, 2026-11-25 (SCRUM-21) |
| OQ-7 | What is the node report interval for the demo and field test? | **30 s** (`edge_demo`, `EDGE_INTERVAL_S=30`, `LOCATION_INTERVAL_S=30`, stale = 2.5 intervals = 75 s; 60 s is the alternative with 4 nodes). | Oshri, 2026-11-25 (PR #36) |
| A1 | (downlink, out of scope) How is command execution reported? | No execution report: node sends ERROR on failure; states are queued → delivered (ACK) → failed (ERROR), never "executed". | Yair, 2026-11-23 (PR #21) |
| A2 | Are v0.1 examples for the gateway fields missing? | On `main` since PR #6; only `location__fix_age.json` remained (T036). | Yair, 2026-11-23 |

## Revision 2026-11-23 (Yair's review of Phase B)

| Decision | Change to this spec |
|---|---|
| **D1** No contract v0.2: `gw_received_at` and `timestamp_source` are already in v0.1 §5.5 with the meaning this spec assumed | FR-009 rewritten; the v0.2 amendment and every sign-off gate removed (US3, Assumptions); the remaining contract work is FR-031 (common-fields check, examples without duplicates) |
| **D2** `gw_received_at` = receive time at the first device off the mesh, not arrival at HQ; latency = mesh latency | Actors, KPI impact, US3, FR-009/010, FR-032, *Store & forward delay* edge case, SC-011, receiving-device clock assumption, OQ-1 |
| **D3** `seq_num` = epoch × 65 536 + seq (rule refined by A4 below) | US2 rewritten; FR-013 to FR-016 (gaps within a boot, reboot from the boot counter, no reset threshold), FR-028, FR-033, edge cases, SC-012, OQ-2/OQ-3. The request text was cut off at "classify_seq … must"; the rule used here follows Gateway open question G2 and the mesh replay window (`firmware/lib/solaris_protocol/replay_window.h`): gaps counted within an epoch, a newer epoch is a reboot, serial-number comparison |
| **A1–A4** Yair's answers (2026-11-23) | A1: downlink constraints note (out of scope). A2: examples exist, T036 shrunk. A3: receiving-device clock rule, FR-010/FR-032, OQ-1 answered. A4: per-boot wrap goes into epoch + 1, so `seq_num` is continuous: US2 AS4–AS6, FR-013–FR-016 (d = 1 first; `reboot` added beside `zero`/`backward`/`forward_jump`; reset threshold back within a boot; no missing count at a reboot), edge cases, OQ-2/OQ-3 |
