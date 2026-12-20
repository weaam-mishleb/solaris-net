# Data Model: Phase B – Extensible Data Management Service

**Feature**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)

Locations: **W** = on the wire (MQTT, contract v0.1), **P** = Python (Pydantic models and
dataclasses), **DB** = PostgreSQL tables, **M** = worker memory only.

## 1. Incoming message (W → P): `models/telemetry.py` (R4, R5)

Ranges and formats come from the shared contract validator, which runs first. The models declare
**only fields that have a column**. Everything else goes to `model_extra`, stored as `extra_data`.

| Model | Declared fields (type) | Typical `model_extra` |
|---|---|---|
| `TelemetryBase` (`extra="allow"`, frozen) | `device_id: str`, `type: str`, `timestamp: AwareDatetime→UTC`, `seq_num: int \| None`, `gw_received_at: AwareDatetime→UTC \| None` *(v0.1 §5.5)*, `timestamp_source: Literal["node","gateway"] \| None` *(v0.1 §5.5)* | `contract_version`, `rssi`, `snr`, `fw_ver`, any future field |
| `BatteryMessage(TelemetryBase)` | `voltage: float`, `percentage: float` | same |
| `HeartbeatMessage(TelemetryBase)` | none | `uptime_sec` |
| `LocationMessage(TelemetryBase)` | `lat: float`, `lon: float` | same |
| unknown `type` (future sub-topics, via the common-fields check, FR-031) | `TelemetryBase` only | all type-specific fields |

**Computed fields** (spec FR-010, FR-011):

| Field | Rule |
|---|---|
| `latency_sec` | `type ∈ {battery, heartbeat}` **and** `gw_received_at` present (absent, e.g. an unsynced Advanced Node, A3 → `None`) **and** `timestamp_source ∈ {None, "node"}` → `max(0.0, (gw_received_at − timestamp).total_seconds())`; otherwise `None` |
| `location_age_sec` | `type == location` **and** `gw_received_at` present → `max(0.0, (gw_received_at − timestamp).total_seconds())`; otherwise `None` |

**Not accepted**: numeric strings (`"3.7"`), missing required fields, topic/payload mismatch,
non-JSON or non-object payloads. These are rejected by the contract validator before a model is
built, which gives an audit entry `message_rejected`.

## 2. Online state (W): `solaris/ha/nodes/<device_id>/online`

| Payload | Meaning | Audit (only when it differs from `node_state.last_online_state`) |
|---|---|---|
| `online` | HA considers the node online | `node_online` (info) |
| `offline` | HA raised the offline alert | `node_offline` (warning) |
| empty | HA removed the node (`script.solaris_remove_node`) | `node_removed` (info); history is kept |
| anything else | not a contract value | `message_rejected` (warning) |

## 3. `telemetry_records` (DB): one row per accepted message, never updated

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `bigint identity` PK | no | |
| `device_id` | `text` | no | contract pattern, checked by the validator |
| `msg_type` | `text` | no | `battery`, `heartbeat`, `location`, or a future type (`CHECK msg_type ~ '^[a-z][a-z0-9_]{0,31}$'`) |
| `timestamp` | `timestamptz` | no | node time (or gateway time when `timestamp_source='gateway'`) |
| `received_at` | `timestamptz` | no | **ingestor** receive time (constitution VI) |
| `gw_received_at` | `timestamptz` | yes | v0.1 §5.5: receive time at the first device off the mesh, not at HQ (D2, R18) |
| `timestamp_source` | `text` | yes | `CHECK IN ('node','gateway')`; null means not stated (treated as `node`) |
| `seq_num` | `bigint` | yes | `CHECK 0 … 4294967295`; epoch × 65 536 + per-boot counter (D3, §11) |
| `latency_sec` | `double precision` | yes | §1 rule |
| `location_age_sec` | `double precision` | yes | §1 rule |
| `voltage` | `double precision` | yes | battery only |
| `percentage` | `double precision` | yes | battery only |
| `lat` | `double precision` | yes | location only |
| `lon` | `double precision` | yes | location only |
| `extra_data` | `jsonb` | no | default `{}`. `model_extra`, plus the service marker `_ingest` (below) |

**Indexes**:
- `UNIQUE NULLS NOT DISTINCT (device_id, msg_type, timestamp, seq_num)`, the replay key (R6);
- `(device_id, timestamp)`;
- `(device_id, received_at)`;
- `GIN (extra_data)` with the default `jsonb_ops`, for key-exists and containment search.

**Service marker in `extra_data`**: `"_ingest": {"duplicate": true}` is set when
`classify_seq` returns `duplicate` (R7). Exception: a `sensors` message with the node's last `seq_num`
and another timestamp is a further sample of one SENSOR_BATCH frame (OQ-14) and gets
`"_ingest": {"frame_repeat": true}`; neither marker counts as received in `delivery_counts`. The `_` prefix is reserved for the service. Contract
field names never start with `_` (pattern `^[a-z]`), so node fields can never collide with it.

## 4. `audit_logs` (DB): append-only (FR-019, FR-020)

| Column | Type | Null | Notes |
|---|---|---|---|
| `id` | `bigint identity` PK | no | |
| `event_type` | `text` | no | `CHECK IN (catalogue below)` |
| `device_id` | `text` | yes | null for service-wide events (`storage_outage`) |
| `occurred_at` | `timestamptz` | no | when the event happened (message `received_at`, or the outage end) |
| `severity` | `text` | no | `CHECK IN ('info','warning','critical')` |
| `details` | `jsonb` | no | default `{}`, structured per type (below) |
| `recorded_at` | `timestamptz` | no | default `now()`, the DB insert time |

**Indexes**: `(device_id, occurred_at)` and `(event_type, occurred_at)`.

**Immutability**: the trigger `solaris_forbid_change` raises on `UPDATE`, `DELETE` and
`TRUNCATE` (R11).

### Audit catalogue (single list: the `AuditEvent` enum in `storage/base.py`, mirrored by the migration `CHECK`)

| `event_type` | Severity | Raised when | `details` keys |
|---|---|---|---|
| `node_onboarded` | info | first valid telemetry message of a node | `msg_type`, `seq_num` |
| `node_online` | info | HA online state → `online` (changed) | `previous` |
| `node_offline` | warning | HA online state → `offline` (changed) | `previous` |
| `node_removed` | info | HA online state → empty (changed) | `previous` |
| `clock_unsynchronized` | warning | time source becomes `gateway`, including on a node's first message | `previous`, `seq_num` |
| `clock_resynchronized` | info | time source goes from `gateway` back to `node`/absent | `seq_num` |
| `sequence_gap` | warning | `classify_seq` = `gap` (same boot counter) | `expected_seq`, `received_seq`, `missing_count`, `epoch`, `missing_event_id` |
| `sequence_reset` | info, warning for `forward_jump` | `classify_seq` = `reset` | `previous_seq`, `received_seq`, `reason` (`reboot`, `backward`, `zero`, `forward_jump`); for `reboot` also `previous_epoch`, `new_epoch` |
| `message_rejected` | warning | contract validation failed, bad JSON, or a bad online payload | `topic`, `errors` (list of `{field, message}`), `payload_excerpt` (≤ 200 chars) |
| `anomaly` | warning | \|z\| > 2.5 (R9) | `metric`, `value`, `mean`, `std`, `z`, `window_size`, `scaled` |
| `storage_outage` | critical | after storage recovers | `started_at`, `ended_at`, `dropped` |

## 5. `missing_data_events` (DB): one row per gap (FR-014), append-only

| Column | Type | Notes |
|---|---|---|
| `id` | `bigint identity` PK | |
| `device_id` | `text` not null | |
| `detected_at` | `timestamptz` not null | `received_at` of the message that revealed the gap |
| `expected_seq` | `bigint` not null | `last_seq + 1` |
| `received_seq` | `bigint` not null | |
| `missing_count` | `integer` not null | `CHECK > 0`, equal to `received_seq − expected_seq` |
| `audit_id` | `bigint` not null | FK → `audit_logs.id` (the matching `sequence_gap` entry) |

**Index**: `(device_id, detected_at)`. **Immutability**: the same trigger as `audit_logs`.

**Two-way link**: both rows are immutable, so neither can be updated with the other's id after
insert. The repository therefore **reserves** the event id first (`nextval` of its identity,
declared `GENERATED BY DEFAULT`), writes the `sequence_gap` audit with
`details.missing_event_id`, then the event with `audit_id`, all in one transaction.

## 6. `node_state` (DB): one row per node, updated in place (R8)

| Column | Type | Notes |
|---|---|---|
| `device_id` | `text` PK | |
| `first_seen` | `timestamptz` null | set once, on the first valid telemetry message, which triggers `node_onboarded` |
| `last_seq` | `bigint` null | full `seq_num` (boot counter and per-boot counter); null until the first numbered message |
| `last_seq_at` | `timestamptz` null | |
| `last_time_source` | `text` null | `node` \| `gateway` |
| `last_online_state` | `text` null | `online` \| `offline` \| `removed` |
| `updated_at` | `timestamptz` not null | |

## 7. Boundary dataclasses (P): `storage/base.py` (R10)

| Dataclass | Fields |
|---|---|
| `TelemetryRow` | all `telemetry_records` columns except `id`; `extra_data: dict` |
| `AuditEntry` | `event_type: AuditEvent`, `device_id: str \| None`, `occurred_at`, `severity: Severity`, `details: dict`, `id: int \| None` (set on read) |
| `MissingDataEvent` | `device_id`, `detected_at`, `expected_seq`, `received_seq`, `missing_count`, `id`, `audit_id` (both set on read) |
| `NodeState` | `node_state` columns |
| `ReplayKey` | `device_id`, `msg_type`, `timestamp`, `seq_num` |
| `IngestResult` | `record: TelemetryRow \| None`, `audits: list[AuditEntry]`, `missing: MissingDataEvent \| None`, `state: NodeState \| None` |
| `DeliveryCounts` | `device_id`, `received`, `missing`, `uncountable`, `ratio: float \| None` |

## 8. Rolling window (M): `analytics/stats.py` (R9)

| Item | Rule |
|---|---|
| Key | `(device_id, metric)`, with metric ∈ {`voltage`, `latency`} |
| Size | last 50 values (`WINDOW_SIZE`, `config.py`) |
| Fill | `voltage` from battery messages; `latency` from rows with `latency_sec` (never `location`) |
| Rebuild | on a node's first message after start, from `repo.recent_values(device, metric, 50)` |
| Anomaly | score the new value against the window **before** appending it. Requires `len ≥ 10` (`MIN_SAMPLES`) and `std > 0`; flag when `|z| > 2.5` (`Z_THRESHOLD`) |
| Outputs | `count`, `mean`, `min`, `max`, `std` (ddof 0); latency also `p50`, `p95`; `scaled` = min-max of the latest value within the window (0 when max = min) |

## 9. Processing of one node message (state machine of the worker, R4–R9)

```text
raw ──empty?──yes─► ignore (a retained topic being cleared) ─► done
 │no
raw ──parse JSON──► invalid? ─yes─► audit message_rejected ─► save ─► done
                       │no
                validate (contract) ─fail─► audit message_rejected ─► save ─► done
                       │ok
                is_replay(key)? ─yes─► drop (debug log) ─► done
                       │no
            model = parse_message(payload)            (Pydantic; timing computed)
            state = get_node_state(device)            (or new)
            first_seen null ─► audit node_onboarded
            classify_seq(state.last_seq, model.seq_num) ─► gap/reset audits, missing event, dup marker
            time source changed ─► clock audit
            anomaly check (voltage, latency) ─► anomaly audits
            save(IngestResult(record, audits, missing, new state))   (one transaction)
            append values to windows ─► touch health file
```

## 10. Relationships

```text
node_state 1 ── * telemetry_records          (by device_id; no FK, history outlives removal)
node_state 1 ── * audit_logs                 (by device_id, nullable)
audit_logs 1 ── 0..1 missing_data_events     (missing_data_events.audit_id FK)
telemetry_records * ── window (M)            (last 50 per metric, rebuilt on start)
```

## 11. Sequence numbers (W → M): decoding and classification (D3, A4, research R7)

| Item | Rule |
|---|---|
| Encoding | `seq_num` = epoch × 65 536 + seq. epoch = boot counter, seq = per-boot counter (16 bit each). The firmware raises epoch at every reboot and when seq passes 65 535, so the value rises by 1 per message, also across that wrap |
| Decoding | `E(s) = s >> 16`, `seq(s) = s & 0xFFFF`; `d = s − last` (plain integers) |
| Order of checks | `uncounted` → `baseline` → `d == 1` = `next` → newer epoch = reset `reboot` → older epoch = reset `backward` → same epoch: `zero`, `gap` (1 < d ≤ 1 000), `forward_jump` (d > 1 000), `duplicate` (−1 000 ≤ d ≤ 0), `backward` (d < −1 000) |
| State | `node_state.last_seq` changes on `baseline`, `next`, `gap` and every reset; not on `duplicate` |
| Reasons | `reboot` is added to `zero`, `backward`, `forward_jump`; no `wrap` reason. `details.reason` has no DB CHECK, so no migration |
| Accepted limitations | loss exactly across a wrap looks like a reboot (not counted); a late older-boot message resets the baseline (`backward`) |
