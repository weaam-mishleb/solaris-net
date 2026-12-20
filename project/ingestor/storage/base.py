"""Storage boundary: the abstract ``TelemetryRepository`` and the dataclasses that cross it.

Contract: specs/003-data-management-service/contracts/repository.md. Field definitions:
data-model.md sections 3-7; tag sightings: specs/005-ha-dashboard-telemetry/data-model.md section 10.
Nothing here imports a storage library (spec FR-026).
"""

from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


class AuditEvent(str, enum.Enum):
    """The audit catalogue (data-model.md section 4). The migration's CHECK is built from this."""

    NODE_ONBOARDED = "node_onboarded"
    NODE_ONLINE = "node_online"
    NODE_OFFLINE = "node_offline"
    NODE_REMOVED = "node_removed"
    CLOCK_UNSYNCHRONIZED = "clock_unsynchronized"
    CLOCK_RESYNCHRONIZED = "clock_resynchronized"
    SEQUENCE_GAP = "sequence_gap"   # history only (before contract #29); never written again
    SEQ_GAP = "seq_gap"             # INFO: seq_num values skipped; not lost messages (contract §5.5, #29)
    SEQUENCE_RESET = "sequence_reset"
    MESSAGE_REJECTED = "message_rejected"
    ANOMALY = "anomaly"
    STORAGE_OUTAGE = "storage_outage"
    POLL_UNMATCHED = "poll_unmatched"   # INFO: a poll_response with no stored poll to match (v0.2 DRAFT)


class Severity(str, enum.Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"


MISSING: Any = _Missing()
"""Sentinel for ``find_by_extra``: match on the key only."""

INGEST_MARKER = "_ingest"
"""Reserved ``extra_data`` key for service markers (data-model.md section 3)."""


class StorageError(Exception):
    """A storage bug or a rejected write. Retrying will not help."""


class StorageUnavailable(StorageError):
    """Storage cannot be reached right now. Retry later."""


@dataclass(frozen=True)
class TelemetryRow:
    device_id: str
    msg_type: str
    timestamp: datetime
    received_at: datetime
    gw_received_at: datetime | None = None
    timestamp_source: str | None = None
    seq_num: int | None = None
    latency_sec: float | None = None
    location_age_sec: float | None = None
    voltage: float | None = None
    percentage: float | None = None
    lat: float | None = None
    lon: float | None = None
    extra_data: dict = field(default_factory=dict)

    @property
    def replay_key(self) -> "ReplayKey":
        return ReplayKey(self.device_id, self.msg_type, self.timestamp, self.seq_num)

    @property
    def is_duplicate(self) -> bool:
        marker = self.extra_data.get(INGEST_MARKER)
        return isinstance(marker, dict) and marker.get("duplicate") is True

    @property
    def counts_frame(self) -> bool:
        """True for one row per radio frame: not a duplicate, nor a later sample of a frame already
        counted (``frame_repeat``, as ``TagSighting.frame_repeat``)."""
        marker = self.extra_data.get(INGEST_MARKER)
        return not self.is_duplicate and not (isinstance(marker, dict) and marker.get("frame_repeat") is True)


@dataclass(frozen=True)
class TagSighting:
    """One tag message (contract section 3.5), stored as one row of ``tag_sightings``."""

    tag_id: str
    timestamp: datetime
    received_at: datetime
    heard_by: str
    lat: float
    lon: float
    accuracy_m: float
    rssi: int
    via: tuple[str, ...]
    seq_num: int
    hops: int | None = None
    gw_received_at: datetime | None = None
    timestamp_source: str | None = None
    frame_repeat: bool = False
    """True when the frame's seq_num was already counted for ``heard_by`` (another tag of it)."""
    extra_data: dict = field(default_factory=dict)

    @property
    def replay_key(self) -> "TagReplayKey":
        return TagReplayKey(self.tag_id, self.heard_by, self.timestamp, self.seq_num)

    @property
    def path(self) -> str:
        return " › ".join(self.via)


@dataclass(frozen=True)
class TagReplayKey:
    tag_id: str
    heard_by: str
    timestamp: datetime
    seq_num: int


@dataclass(frozen=True)
class AuditEntry:
    event_type: AuditEvent
    device_id: str | None
    occurred_at: datetime
    severity: Severity
    details: dict = field(default_factory=dict)
    id: int | None = None
    """Set by the repository on read; ignored on save."""


@dataclass(frozen=True)
class MissingDataEvent:
    """One `seq_num` gap (table missing_data_events): `missing_count` = values skipped, not lost
    messages (contract v0.1 §5.5 after #29). Also called ``SeqGapEvent``."""

    device_id: str
    detected_at: datetime
    expected_seq: int
    received_seq: int
    missing_count: int
    id: int | None = None
    audit_id: int | None = None
    """Both set by the repository (on read); ignored on save."""


SeqGapEvent = MissingDataEvent   # the name data-model §7 uses


@dataclass(frozen=True)
class SensorReading:
    """One reading of a `sensors` message (contract v0.1 section 3.6; specs/005 data-model section 12).
    ``value`` None = failed read, never 0 in its place."""

    device_id: str
    timestamp: datetime
    received_at: datetime
    sensor_id: int
    name: str
    unit: str
    value: float | None
    gw_received_at: datetime | None = None
    seq_num: int | None = None
    id: int | None = None
    """Set by the repository on read; ignored on save."""


@dataclass(frozen=True)
class Poll:
    """One `poll` from a Gateway (contract v0.2 DRAFT, PR #53), one row of ``polls``.
    ``poll_id`` is unique within one Gateway run only, so the key also has ``sent_ts``."""

    gateway_id: str
    poll_id: int
    sent_ts: datetime
    interval_s: float
    received_at: datetime
    timestamp_source: str | None = None
    extra_data: dict = field(default_factory=dict)
    id: int | None = None
    """Set by the repository on read; ignored on save."""

    @property
    def key(self) -> "PollKey":
        return PollKey(self.gateway_id, self.poll_id, self.sent_ts)


@dataclass(frozen=True)
class PollKey:
    gateway_id: str
    poll_id: int
    sent_ts: datetime


@dataclass(frozen=True)
class PollResponse:
    """One `poll_response` of a node (contract v0.2 DRAFT), one row of ``poll_responses``.

    ``poll_ref`` is the id of the matched ``polls`` row, None when no stored poll matched
    (the answer is kept all the same, with a ``poll_unmatched`` INFO audit)."""

    device_id: str
    poll_id: int
    timestamp: datetime
    received_at: datetime
    gw_received_at: datetime
    response_delay_ms: int
    rssi: int
    snr: float
    node_rssi: int | None = None
    node_snr: float | None = None
    percentage: float | None = None
    name: str | None = None
    timestamp_source: str | None = None
    seq_num: int | None = None
    poll_ref: int | None = None
    extra_data: dict = field(default_factory=dict)
    id: int | None = None
    """Set by the repository on read; ignored on save."""

    @property
    def key(self) -> "PollResponseKey":
        return PollResponseKey(self.device_id, self.poll_id, self.gw_received_at)


@dataclass(frozen=True)
class PollResponseKey:
    device_id: str
    poll_id: int
    gw_received_at: datetime


@dataclass(frozen=True)
class NodeState:
    device_id: str
    updated_at: datetime
    first_seen: datetime | None = None
    last_seq: int | None = None
    last_seq_at: datetime | None = None
    last_time_source: str | None = None
    last_online_state: str | None = None


@dataclass(frozen=True)
class ReplayKey:
    device_id: str
    msg_type: str
    timestamp: datetime
    seq_num: int | None


@dataclass(frozen=True)
class IngestResult:
    """Everything one incoming message produces, saved atomically by ``save``."""

    record: TelemetryRow | None = None
    audits: list[AuditEntry] = field(default_factory=list)
    missing: MissingDataEvent | None = None
    state: NodeState | None = None
    tag: TagSighting | None = None
    readings: list[SensorReading] = field(default_factory=list)
    """Readings of a `sensors` message; saved only when ``record`` is new (a replay stores nothing)."""
    poll: Poll | None = None
    """A v0.2 `poll` (skipped if its key exists)."""
    poll_response: PollResponse | None = None
    """A v0.2 `poll_response` (skipped if its key exists). At most one of record, tag, poll and
    poll_response is set."""


@dataclass(frozen=True)
class DeliveryCounts:
    device_id: str
    received: int
    missing: int
    uncountable: int
    ratio: float | None


def delivery_ratio(received: int, missing: int) -> float | None:
    total = received + missing
    return received / total if total else None


class TelemetryRepository(ABC):
    """The only way the ingestor and the report CLI read or write stored data.

    Rules (contracts/repository.md): atomic ``save``; append-only (no update or delete methods);
    replay-safe; timezone-aware UTC datetimes in and out; only these dataclasses cross the boundary.
    """

    @abstractmethod
    def save(self, result: IngestResult) -> None:
        """Store audits (in order), the missing event, the record (skipped if its replay key
        exists) and the node state, all or nothing.

        When ``result.missing`` (a seq gap) is set, the repository links it to the ``seq_gap`` audit
        in the same result both ways: the event's ``audit_id`` and the audit's
        ``details["seq_gap_id"]`` (both rows are immutable, so the ids are reserved first).
        """

    @abstractmethod
    def is_replay(self, key: ReplayKey) -> bool: ...

    @abstractmethod
    def is_tag_replay(self, key: TagReplayKey) -> bool: ...

    @abstractmethod
    def tag_sightings(self, since: datetime | None = None, until: datetime | None = None,
                      tag_id: str | None = None, heard_by: str | None = None,
                      latest: bool = False) -> list[TagSighting]:
        """Window ``[since, until)`` on ``received_at``, ordered by ``received_at``. ``latest``: only
        the newest sighting (by ``timestamp``, then ``received_at``) of each tag, ordered by tag."""

    @abstractmethod
    def sensor_readings(self, since: datetime | None = None, until: datetime | None = None,
                        device_id: str | None = None, latest: bool = False) -> list[SensorReading]:
        """Window ``[since, until)`` on ``received_at``, ordered by ``received_at`` then ``sensor_id``.
        ``latest``: only the newest reading (by ``timestamp``, then ``received_at``) per (node,
        ``sensor_id``), ordered by node and ``sensor_id``."""

    # --- v0.2 DRAFT polls (contracts/mqtt-v0.2.md, SCRUM-57) ---------------------------------
    @abstractmethod
    def is_poll_replay(self, key: PollKey) -> bool: ...

    @abstractmethod
    def is_poll_response_replay(self, key: PollResponseKey) -> bool: ...

    @abstractmethod
    def match_poll(self, poll_id: int, at: datetime) -> Poll | None:
        """The poll an answer with this ``poll_id``, received by the Gateway at ``at``, answers:
        the latest stored poll with that ``poll_id`` and ``sent_ts <= at < sent_ts + 2 * interval_s``
        (by ``sent_ts``, then id). None if there is none. Polls of every Gateway are searched:
        a poll_response names no Gateway."""

    @abstractmethod
    def polls(self, since: datetime | None = None, until: datetime | None = None,
              gateway_id: str | None = None) -> list[Poll]:
        """Window ``[since, until)`` on ``received_at``, ordered by ``received_at``, then id."""

    @abstractmethod
    def poll_responses(self, since: datetime | None = None, until: datetime | None = None,
                       device_id: str | None = None) -> list[PollResponse]:
        """Window ``[since, until)`` on ``received_at``, ordered by ``received_at``, then id."""

    @abstractmethod
    def get_node_state(self, device_id: str) -> NodeState | None: ...

    @abstractmethod
    def recent_values(self, device_id: str, metric: str, limit: int) -> list[float]:
        """Last ``limit`` values, oldest first. ``metric``: ``voltage`` or ``latency``."""

    @abstractmethod
    def records(self, device_id: str | None = None, since: datetime | None = None,
                until: datetime | None = None, msg_type: str | None = None) -> list[TelemetryRow]:
        """Ordered by ``received_at``; window ``[since, until)`` on ``received_at``."""

    @abstractmethod
    def find_by_extra(self, key: str, value: Any = MISSING) -> list[TelemetryRow]: ...

    @abstractmethod
    def audit_entries(self, device_id: str | None = None, event_type: AuditEvent | None = None,
                      since: datetime | None = None, until: datetime | None = None) -> list[AuditEntry]:
        """Ordered by ``occurred_at``."""

    @abstractmethod
    def missing_events(self, device_id: str | None = None, since: datetime | None = None,
                       until: datetime | None = None) -> list[MissingDataEvent]:
        """Ordered by ``detected_at``."""

    @abstractmethod
    def delivery_counts(self, since: datetime, until: datetime,
                        device_id: str | None = None) -> list[DeliveryCounts]:
        """Per node. ``received`` also counts the node's tag sightings that are not
        ``frame_repeat``, so each TAG_REPORT frame counts once for its ``heard_by``."""

    @abstractmethod
    def latency_values(self, since: datetime, until: datetime,
                       device_id: str | None = None) -> dict[str, list[float]]: ...

    @abstractmethod
    def late_count(self, since: datetime, until: datetime, threshold_s: float) -> int:
        """Records in ``[since, until)`` on ``received_at`` with ``gw_received_at`` set and
        ``received_at - gw_received_at > threshold_s`` (store and forward; spec 005 data-model §7)."""

    @abstractmethod
    def health(self) -> bool: ...

    def close(self) -> None:  # optional resource cleanup
        return None
