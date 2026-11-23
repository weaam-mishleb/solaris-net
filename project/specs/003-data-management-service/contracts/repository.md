# Contract: `TelemetryRepository` (ingestor/storage/base.py)

The only way the ingestor and the report CLI read or write stored data (spec FR-026). Every
implementation MUST pass `ingestor/tests/test_repository_contract.py` (FR-027, SC-008). The
types are the dataclasses in [data-model.md §7](../data-model.md).

## Rules for every implementation

1. **Atomic write**: `save()` stores everything in an `IngestResult`, or nothing. On failure it
   raises `StorageUnavailable` (outage, retry later) or `StorageError` (a bug, do not retry).
2. **Append-only**: records, audit entries and missing-data events are never updated or deleted.
   The interface has no such methods, and the PostgreSQL implementation also refuses them at
   database level.
3. **Replay-safe**: saving a record whose `ReplayKey` already exists stores nothing for that
   record. The rest of the result is still stored, and nothing is raised.
4. **UTC in, UTC out**: every datetime passed in or returned is timezone-aware UTC.
5. **No storage types leak**: arguments and results are only the dataclasses, built-in types
   and `datetime`.

## Methods

| Method | Returns | Behaviour |
|---|---|---|
| `save(result: IngestResult) -> None` | | Insert the audits (in order), then the missing event, then the record, then upsert the state, all as one atomic step. A result with a missing event must contain exactly one `sequence_gap` audit (else `StorageError`). The repository links them both ways: the event's `audit_id` and the audit's `details["missing_event_id"]` (data-model §5) |
| `is_replay(key: ReplayKey) -> bool` | | True if a record with the same key exists (`seq_num` None matches None) |
| `get_node_state(device_id) -> NodeState \| None` | | |
| `recent_values(device_id, metric, limit) -> list[float]` | oldest → newest | `metric="voltage"`: `voltage` of battery rows; `"latency"`: non-null `latency_sec`. Ordered by `received_at`; the last `limit` values |
| `records(device_id=None, since=None, until=None, msg_type=None) -> list[TelemetryRow]` | by `received_at` | the window is on `received_at`, half-open `[since, until)` |
| `find_by_extra(key, value=MISSING) -> list[TelemetryRow]` | | rows whose `extra_data` has `key` (and equals `value` if given) |
| `audit_entries(device_id=None, event_type=None, since=None, until=None) -> list[AuditEntry]` | by `occurred_at` | |
| `missing_events(device_id=None, since=None, until=None) -> list[MissingDataEvent]` | by `detected_at` | |
| `delivery_counts(since, until, device_id=None) -> list[DeliveryCounts]` | one per node | `received`: rows with `seq_num` not null and no duplicate marker; `missing`: sum of `missing_count` with `detected_at` in the window; `uncountable`: rows without `seq_num`; `ratio` = received ÷ (received + missing), None when the denominator is 0 |
| `latency_values(since, until, device_id=None) -> dict[str, list[float]]` | per node | non-null `latency_sec` (battery/heartbeat only, by construction) |
| `health() -> bool` | | a cheap liveness check |

## Implementations

| Class | Module | Use |
|---|---|---|
| `PostgresTelemetryRepository(url)` | `storage/postgres.py` | production; SQLAlchemy 2.0 Core, `psycopg` |
| `InMemoryTelemetryRepository()` | `storage/memory.py` | unit tests and the decoupling proof; lists and dicts, with the same rules 1–5 |

A future back end (TimescaleDB, Elasticsearch) adds one class and one `params` entry in the
contract test fixture. Nothing else changes.
