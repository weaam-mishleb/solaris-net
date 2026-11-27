"""In-memory ``TelemetryRepository``: unit tests and the decoupling proof (FR-027).

Same rules as PostgreSQL (contracts/repository.md), including the table CHECKs of
data-model.md, so the one contract suite passes on both.
"""

from __future__ import annotations

import copy
import re
import threading
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from ingestor.storage.base import (
    MISSING,
    AuditEntry,
    AuditEvent,
    DeliveryCounts,
    IngestResult,
    MissingDataEvent,
    NodeState,
    SensorReading,
    ReplayKey,
    Severity,
    StorageError,
    TagReplayKey,
    TagSighting,
    TelemetryRepository,
    TelemetryRow,
    delivery_ratio,
)

SEQ_MAX = 2**32 - 1
MSG_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
TAG_ID_RE = re.compile(r"^[0-9a-f]{8}$")
TIME_SOURCES = (None, "node", "gateway")
ONLINE_STATES = (None, "online", "offline", "removed")


def _aware(value: datetime | None, what: str) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise StorageError(f"{what} must be timezone-aware (UTC)")


def _seq_ok(value: int | None, what: str) -> None:
    if value is not None and not 0 <= value <= SEQ_MAX:
        raise StorageError(f"{what} {value} outside 0..{SEQ_MAX}")


def _utc(obj, *names):
    """Copy of a dataclass with the named datetime fields converted to UTC (rule 4)."""
    changes = {n: getattr(obj, n).astimezone(timezone.utc) for n in names if getattr(obj, n) is not None}
    return replace(obj, **changes)


def _in(since: datetime | None, until: datetime | None, t: datetime) -> bool:
    return (since is None or t >= since) and (until is None or t < until)


SENSOR_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")   # contract v0.1 section 3.6


def _check_record(r: TelemetryRow) -> None:
    if not MSG_TYPE_RE.match(r.msg_type or ""):
        raise StorageError(f"bad msg_type {r.msg_type!r}")
    if r.timestamp_source not in TIME_SOURCES:
        raise StorageError(f"bad timestamp_source {r.timestamp_source!r}")
    _seq_ok(r.seq_num, "seq_num")
    for name in ("timestamp", "received_at", "gw_received_at"):
        _aware(getattr(r, name), name)
    if not isinstance(r.extra_data, dict):
        raise StorageError("extra_data must be a dict")


def _check_tag(t: TagSighting) -> None:
    if not TAG_ID_RE.match(t.tag_id or ""):
        raise StorageError(f"bad tag_id {t.tag_id!r}")
    if t.timestamp_source not in TIME_SOURCES:
        raise StorageError(f"bad timestamp_source {t.timestamp_source!r}")
    _seq_ok(t.seq_num, "seq_num")
    if t.seq_num is None:
        raise StorageError("tag seq_num is required")
    for name in ("timestamp", "received_at", "gw_received_at"):
        _aware(getattr(t, name), name)
    if not t.via or not all(isinstance(v, str) for v in t.via):
        raise StorageError("via must be a non-empty list of strings")
    if not isinstance(t.extra_data, dict):
        raise StorageError("extra_data must be a dict")


def _check_reading(r: SensorReading) -> None:
    if not isinstance(r.sensor_id, int) or not 0 <= r.sensor_id <= 255:
        raise StorageError(f"bad sensor_id {r.sensor_id!r}")
    if not SENSOR_NAME_RE.match(r.name or "") or not isinstance(r.unit, str) or len(r.unit) > 16:
        raise StorageError(f"bad sensor name/unit {r.name!r}/{r.unit!r}")
    _seq_ok(r.seq_num, "seq_num")
    for name in ("timestamp", "received_at", "gw_received_at"):
        _aware(getattr(r, name), name)


def _check_state(s: NodeState) -> None:
    _seq_ok(s.last_seq, "last_seq")
    if s.last_time_source not in TIME_SOURCES:
        raise StorageError(f"bad last_time_source {s.last_time_source!r}")
    if s.last_online_state not in ONLINE_STATES:
        raise StorageError(f"bad last_online_state {s.last_online_state!r}")
    for name in ("updated_at", "first_seen", "last_seq_at"):
        _aware(getattr(s, name), name)


def _check_audit(a: AuditEntry) -> None:
    if not isinstance(a.event_type, AuditEvent) or not isinstance(a.severity, Severity):
        raise StorageError("audit event_type/severity must be AuditEvent/Severity")
    _aware(a.occurred_at, "occurred_at")


def _check_missing(m: MissingDataEvent) -> None:
    _aware(m.detected_at, "detected_at")
    _seq_ok(m.expected_seq, "expected_seq")
    _seq_ok(m.received_seq, "received_seq")
    if m.missing_count <= 0:
        raise StorageError("missing_count must be > 0")


class InMemoryTelemetryRepository(TelemetryRepository):
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._records: list[TelemetryRow] = []
        self._keys: set[ReplayKey] = set()
        self._audits: list[AuditEntry] = []
        self._missing: list[MissingDataEvent] = []
        self._states: dict[str, NodeState] = {}
        self._tags: list[TagSighting] = []
        self._tag_keys: set[TagReplayKey] = set()
        self._readings: list[SensorReading] = []

    # --- write ---------------------------------------------------------------------------------
    def save(self, result: IngestResult) -> None:
        # Validate everything first, then apply: a failed save stores nothing (rule 1).
        if result.record is not None:
            _check_record(result.record)
        if result.tag is not None:
            _check_tag(result.tag)
        if result.state is not None:
            _check_state(result.state)
        for r in result.readings:
            _check_reading(r)
        if result.readings and result.record is None:
            raise StorageError("readings need their message record in the same result")
        for a in result.audits:
            _check_audit(a)
        gap_index = None
        if result.missing is not None:
            _check_missing(result.missing)
            gaps = [i for i, a in enumerate(result.audits) if a.event_type is AuditEvent.SEQ_GAP]
            if len(gaps) != 1:
                raise StorageError("a seq-gap event needs exactly one seq_gap audit in the result")
            gap_index = gaps[0]

        with self._lock:
            missing_id = len(self._missing) + 1 if result.missing is not None else None
            audit_ids = []
            for i, a in enumerate(result.audits):
                details = copy.deepcopy(a.details)
                if i == gap_index:
                    details["seq_gap_id"] = missing_id
                aid = len(self._audits) + 1
                self._audits.append(replace(_utc(a, "occurred_at"), details=details, id=aid))
                audit_ids.append(aid)
            if result.missing is not None:
                self._missing.append(replace(_utc(result.missing, "detected_at"), id=missing_id,
                                             audit_id=audit_ids[gap_index]))
            if result.record is not None:
                rec = _utc(result.record, "timestamp", "received_at", "gw_received_at")
                if rec.replay_key not in self._keys:
                    self._keys.add(rec.replay_key)
                    self._records.append(replace(rec, extra_data=copy.deepcopy(rec.extra_data)))
                    for r in result.readings:   # only with a new message: a replay stores no reading twice
                        self._readings.append(replace(_utc(r, "timestamp", "received_at", "gw_received_at"),
                                                      id=len(self._readings) + 1))
            if result.tag is not None:
                tag = _utc(result.tag, "timestamp", "received_at", "gw_received_at")
                if tag.replay_key not in self._tag_keys:
                    self._tag_keys.add(tag.replay_key)
                    self._tags.append(replace(tag, via=tuple(tag.via), extra_data=copy.deepcopy(tag.extra_data)))
            if result.state is not None:
                self._states[result.state.device_id] = _utc(result.state, "updated_at", "first_seen",
                                                            "last_seq_at")

    # --- read ----------------------------------------------------------------------------------
    def is_replay(self, key: ReplayKey) -> bool:
        with self._lock:
            return key in self._keys

    def is_tag_replay(self, key: TagReplayKey) -> bool:
        with self._lock:
            return key in self._tag_keys

    def tag_sightings(self, since=None, until=None, tag_id=None, heard_by=None, latest=False) -> list[TagSighting]:
        with self._lock:
            rows = [copy.deepcopy(t) for t in self._tags
                    if (tag_id is None or t.tag_id == tag_id) and (heard_by is None or t.heard_by == heard_by)
                    and _in(since, until, t.received_at)]
        rows.sort(key=lambda t: t.received_at)
        if not latest:
            return rows
        newest: dict[str, TagSighting] = {}
        for t in rows:
            cur = newest.get(t.tag_id)
            if cur is None or (t.timestamp, t.received_at) >= (cur.timestamp, cur.received_at):
                newest[t.tag_id] = t
        return [newest[k] for k in sorted(newest)]

    def sensor_readings(self, since=None, until=None, device_id=None, latest=False) -> list[SensorReading]:
        with self._lock:
            rows = [r for r in self._readings if (device_id is None or r.device_id == device_id)
                    and _in(since, until, r.received_at)]
        rows.sort(key=lambda r: (r.received_at, r.sensor_id))
        if not latest:
            return rows
        newest: dict[tuple, SensorReading] = {}
        for r in rows:
            k = (r.device_id, r.sensor_id)
            if k not in newest or (r.timestamp, r.received_at) >= (newest[k].timestamp, newest[k].received_at):
                newest[k] = r
        return [newest[k] for k in sorted(newest)]

    def get_node_state(self, device_id: str) -> NodeState | None:
        with self._lock:
            return self._states.get(device_id)

    def recent_values(self, device_id: str, metric: str, limit: int) -> list[float]:
        col = {"voltage": "voltage", "latency": "latency_sec"}[metric]
        with self._lock:
            rows = sorted((r for r in self._records if r.device_id == device_id
                           and getattr(r, col) is not None), key=lambda r: r.received_at)
        return [float(getattr(r, col)) for r in rows[-limit:]] if limit > 0 else []

    def records(self, device_id=None, since=None, until=None, msg_type=None) -> list[TelemetryRow]:
        with self._lock:
            rows = [copy.deepcopy(r) for r in self._records
                    if (device_id is None or r.device_id == device_id)
                    and (msg_type is None or r.msg_type == msg_type)
                    and _in(since, until, r.received_at)]
        return sorted(rows, key=lambda r: r.received_at)

    def find_by_extra(self, key: str, value: Any = MISSING) -> list[TelemetryRow]:
        with self._lock:
            rows = [copy.deepcopy(r) for r in self._records
                    if key in r.extra_data and (value is MISSING or r.extra_data[key] == value)]
        return sorted(rows, key=lambda r: r.received_at)

    def audit_entries(self, device_id=None, event_type=None, since=None, until=None) -> list[AuditEntry]:
        with self._lock:
            rows = [copy.deepcopy(a) for a in self._audits
                    if (device_id is None or a.device_id == device_id)
                    and (event_type is None or a.event_type == event_type)
                    and _in(since, until, a.occurred_at)]
        return sorted(rows, key=lambda a: (a.occurred_at, a.id))

    def missing_events(self, device_id=None, since=None, until=None) -> list[MissingDataEvent]:
        with self._lock:
            rows = [m for m in self._missing
                    if (device_id is None or m.device_id == device_id) and _in(since, until, m.detected_at)]
        return sorted(rows, key=lambda m: (m.detected_at, m.id))

    def delivery_counts(self, since, until, device_id=None) -> list[DeliveryCounts]:
        received: dict[str, int] = {}
        uncountable: dict[str, int] = {}
        missing: dict[str, int] = {}
        with self._lock:
            for r in self._records:
                if (device_id is not None and r.device_id != device_id) or not _in(since, until, r.received_at):
                    continue
                if r.seq_num is None:
                    uncountable[r.device_id] = uncountable.get(r.device_id, 0) + 1
                elif not r.is_duplicate:
                    received[r.device_id] = received.get(r.device_id, 0) + 1
            for t in self._tags:  # one TAG_REPORT frame counts once for the node that heard it
                if (device_id is None or t.heard_by == device_id) and _in(since, until, t.received_at) \
                        and not t.frame_repeat:
                    received[t.heard_by] = received.get(t.heard_by, 0) + 1
            for m in self._missing:
                if (device_id is None or m.device_id == device_id) and _in(since, until, m.detected_at):
                    missing[m.device_id] = missing.get(m.device_id, 0) + m.missing_count
        devices = sorted(set(received) | set(uncountable) | set(missing))
        return [DeliveryCounts(d, received.get(d, 0), missing.get(d, 0), uncountable.get(d, 0),
                               delivery_ratio(received.get(d, 0), missing.get(d, 0))) for d in devices]

    def latency_values(self, since, until, device_id=None) -> dict[str, list[float]]:
        out: dict[str, list[float]] = {}
        for r in self.records(device_id=device_id, since=since, until=until):
            if r.latency_sec is not None:
                out.setdefault(r.device_id, []).append(float(r.latency_sec))
        return out

    def late_count(self, since, until, threshold_s) -> int:
        return sum(1 for r in self.records(since=since, until=until)
                   if r.gw_received_at is not None and (r.received_at - r.gw_received_at).total_seconds() > threshold_s)

    def health(self) -> bool:
        return True


__all__ = ["InMemoryTelemetryRepository"]
