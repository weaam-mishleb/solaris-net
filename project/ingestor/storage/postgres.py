"""PostgreSQL ``TelemetryRepository``: SQLAlchemy 2.0 Core + psycopg 3 (research R10, R11).

The schema is created by Alembic (``ingestor/migrations``); the ``Table`` objects below only
describe it for queries. Only dataclasses from ``storage.base`` leave this module.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, insert as pg_insert

from ingestor.storage.base import (
    MISSING,
    AuditEntry,
    AuditEvent,
    DeliveryCounts,
    IngestResult,
    MissingDataEvent,
    NodeState,
    Poll,
    PollKey,
    PollResponse,
    PollResponseKey,
    SensorReading,
    ReplayKey,
    Severity,
    StorageError,
    StorageUnavailable,
    TagReplayKey,
    TagSighting,
    TelemetryRepository,
    TelemetryRow,
    delivery_ratio,
)

TZ = sa.TIMESTAMP(timezone=True)
metadata = sa.MetaData()

telemetry_records = sa.Table(
    "telemetry_records", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("device_id", sa.Text, nullable=False),
    sa.Column("msg_type", sa.Text, nullable=False),
    sa.Column("timestamp", TZ, nullable=False),
    sa.Column("received_at", TZ, nullable=False),
    sa.Column("gw_received_at", TZ),
    sa.Column("timestamp_source", sa.Text),
    sa.Column("seq_num", sa.BigInteger),
    sa.Column("latency_sec", sa.Double),
    sa.Column("location_age_sec", sa.Double),
    sa.Column("voltage", sa.Double),
    sa.Column("percentage", sa.Double),
    sa.Column("lat", sa.Double),
    sa.Column("lon", sa.Double),
    sa.Column("extra_data", JSONB, nullable=False),
)

audit_logs = sa.Table(
    "audit_logs", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("event_type", sa.Text, nullable=False),
    sa.Column("device_id", sa.Text),
    sa.Column("occurred_at", TZ, nullable=False),
    sa.Column("severity", sa.Text, nullable=False),
    sa.Column("details", JSONB, nullable=False),
    sa.Column("recorded_at", TZ),
)

missing_data_events = sa.Table(
    "missing_data_events", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("device_id", sa.Text, nullable=False),
    sa.Column("detected_at", TZ, nullable=False),
    sa.Column("expected_seq", sa.BigInteger, nullable=False),
    sa.Column("received_seq", sa.BigInteger, nullable=False),
    sa.Column("missing_count", sa.Integer, nullable=False),
    sa.Column("audit_id", sa.BigInteger, nullable=False),
)

node_state = sa.Table(
    "node_state", metadata,
    sa.Column("device_id", sa.Text, primary_key=True),
    sa.Column("first_seen", TZ),
    sa.Column("last_seq", sa.BigInteger),
    sa.Column("last_seq_at", TZ),
    sa.Column("last_time_source", sa.Text),
    sa.Column("last_online_state", sa.Text),
    sa.Column("updated_at", TZ, nullable=False),
)

sensor_readings = sa.Table(   # specs/005 data-model section 12, migration 0004
    "sensor_readings", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("device_id", sa.Text, nullable=False),
    sa.Column("timestamp", TZ, nullable=False),
    sa.Column("received_at", TZ, nullable=False),
    sa.Column("gw_received_at", TZ),
    sa.Column("seq_num", sa.BigInteger),
    sa.Column("sensor_id", sa.SmallInteger, nullable=False),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("unit", sa.Text, nullable=False),
    sa.Column("value", sa.Double),
)
READING_COLUMNS = ("device_id", "timestamp", "received_at", "gw_received_at", "seq_num", "sensor_id", "name", "unit", "value")

tag_sightings = sa.Table(
    "tag_sightings", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("tag_id", sa.Text, nullable=False),
    sa.Column("timestamp", TZ, nullable=False),
    sa.Column("received_at", TZ, nullable=False),
    sa.Column("gw_received_at", TZ),
    sa.Column("timestamp_source", sa.Text),
    sa.Column("heard_by", sa.Text, nullable=False),
    sa.Column("lat", sa.Double, nullable=False),
    sa.Column("lon", sa.Double, nullable=False),
    sa.Column("accuracy_m", sa.Double, nullable=False),
    sa.Column("rssi", sa.Integer, nullable=False),
    sa.Column("hops", sa.Integer),
    sa.Column("via", JSONB, nullable=False),
    sa.Column("seq_num", sa.BigInteger, nullable=False),
    sa.Column("frame_repeat", sa.Boolean, nullable=False),
    sa.Column("extra_data", JSONB, nullable=False),
)

polls = sa.Table(   # contract v0.2 DRAFT, migration 0006
    "polls", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("gateway_id", sa.Text, nullable=False),
    sa.Column("poll_id", sa.BigInteger, nullable=False),
    sa.Column("sent_ts", TZ, nullable=False),
    sa.Column("interval_s", sa.Double, nullable=False),
    sa.Column("received_at", TZ, nullable=False),
    sa.Column("timestamp_source", sa.Text),
    sa.Column("extra_data", JSONB, nullable=False),
)

poll_responses = sa.Table(
    "poll_responses", metadata,
    sa.Column("id", sa.BigInteger, primary_key=True),
    sa.Column("device_id", sa.Text, nullable=False),
    sa.Column("poll_id", sa.BigInteger, nullable=False),
    sa.Column("timestamp", TZ, nullable=False),
    sa.Column("received_at", TZ, nullable=False),
    sa.Column("gw_received_at", TZ, nullable=False),
    sa.Column("timestamp_source", sa.Text),
    sa.Column("seq_num", sa.BigInteger),
    sa.Column("response_delay_ms", sa.BigInteger, nullable=False),
    sa.Column("rssi", sa.Integer, nullable=False),
    sa.Column("snr", sa.Double, nullable=False),
    sa.Column("node_rssi", sa.Integer),
    sa.Column("node_snr", sa.Double),
    sa.Column("percentage", sa.Double),
    sa.Column("name", sa.Text),
    sa.Column("poll_ref", sa.BigInteger),
    sa.Column("extra_data", JSONB, nullable=False),
)

RECORD_COLUMNS = [c.name for c in telemetry_records.columns if c.name != "id"]
TAG_COLUMNS = [c.name for c in tag_sightings.columns if c.name != "id"]
POLL_COLUMNS = [c.name for c in polls.columns if c.name != "id"]
POLL_RESPONSE_COLUMNS = [c.name for c in poll_responses.columns if c.name != "id"]
STATE_COLUMNS = [c.name for c in node_state.columns]
DUPLICATE_MARKER = {"_ingest": {"duplicate": True}}
FRAME_REPEAT_MARKER = {"_ingest": {"frame_repeat": True}}   # a later sample of a frame already counted
METRIC_COLUMNS = {"voltage": telemetry_records.c.voltage, "latency": telemetry_records.c.latency_sec}


def _aware(value: datetime | None, what: str) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise StorageError(f"{what} must be timezone-aware (UTC)")


def _utc(value: datetime | None) -> datetime | None:
    return value.astimezone(timezone.utc) if value is not None else None


def _window(query, column, since, until):
    if since is not None:
        query = query.where(column >= since)
    if until is not None:
        query = query.where(column < until)
    return query


def _row_to_record(m) -> TelemetryRow:
    return TelemetryRow(
        device_id=m["device_id"], msg_type=m["msg_type"], timestamp=_utc(m["timestamp"]),
        received_at=_utc(m["received_at"]), gw_received_at=_utc(m["gw_received_at"]),
        timestamp_source=m["timestamp_source"], seq_num=m["seq_num"], latency_sec=m["latency_sec"],
        location_age_sec=m["location_age_sec"], voltage=m["voltage"], percentage=m["percentage"],
        lat=m["lat"], lon=m["lon"], extra_data=m["extra_data"] or {})


def _row_to_tag(m) -> TagSighting:
    return TagSighting(
        tag_id=m["tag_id"], timestamp=_utc(m["timestamp"]), received_at=_utc(m["received_at"]),
        heard_by=m["heard_by"], lat=m["lat"], lon=m["lon"], accuracy_m=m["accuracy_m"], rssi=m["rssi"],
        via=tuple(m["via"] or ()), seq_num=m["seq_num"], hops=m["hops"],
        gw_received_at=_utc(m["gw_received_at"]), timestamp_source=m["timestamp_source"],
        frame_repeat=m["frame_repeat"], extra_data=m["extra_data"] or {})


def _row_to_poll(m) -> Poll:
    return Poll(gateway_id=m["gateway_id"], poll_id=m["poll_id"], sent_ts=_utc(m["sent_ts"]),
                interval_s=m["interval_s"], received_at=_utc(m["received_at"]),
                timestamp_source=m["timestamp_source"], extra_data=m["extra_data"] or {}, id=m["id"])


def _row_to_poll_response(m) -> PollResponse:
    return PollResponse(
        device_id=m["device_id"], poll_id=m["poll_id"], timestamp=_utc(m["timestamp"]),
        received_at=_utc(m["received_at"]), gw_received_at=_utc(m["gw_received_at"]),
        response_delay_ms=m["response_delay_ms"], rssi=m["rssi"], snr=m["snr"], node_rssi=m["node_rssi"],
        node_snr=m["node_snr"], percentage=m["percentage"], name=m["name"],
        timestamp_source=m["timestamp_source"], seq_num=m["seq_num"], poll_ref=m["poll_ref"],
        extra_data=m["extra_data"] or {}, id=m["id"])


def _row_to_audit(m) -> AuditEntry:
    return AuditEntry(event_type=AuditEvent(m["event_type"]), device_id=m["device_id"],
                      occurred_at=_utc(m["occurred_at"]), severity=Severity(m["severity"]),
                      details=m["details"] or {}, id=m["id"])


def _row_to_missing(m) -> MissingDataEvent:
    return MissingDataEvent(device_id=m["device_id"], detected_at=_utc(m["detected_at"]),
                            expected_seq=m["expected_seq"], received_seq=m["received_seq"],
                            missing_count=m["missing_count"], id=m["id"], audit_id=m["audit_id"])


def _row_to_state(m) -> NodeState:
    return NodeState(device_id=m["device_id"], updated_at=_utc(m["updated_at"]),
                     first_seen=_utc(m["first_seen"]), last_seq=m["last_seq"],
                     last_seq_at=_utc(m["last_seq_at"]), last_time_source=m["last_time_source"],
                     last_online_state=m["last_online_state"])


class PostgresTelemetryRepository(TelemetryRepository):
    def __init__(self, url: str) -> None:
        self._engine = sa.create_engine(
            url, pool_pre_ping=True, pool_size=2, max_overflow=2,
            connect_args={"options": "-c timezone=UTC", "connect_timeout": 5})

    # --- error mapping -------------------------------------------------------------------------
    def _run(self, fn, write: bool = False):
        try:
            if write:
                with self._engine.begin() as conn:
                    return fn(conn)
            with self._engine.connect() as conn:
                return fn(conn)
        except StorageError:
            raise
        except (sa.exc.OperationalError, sa.exc.InterfaceError) as exc:
            if getattr(exc, "connection_invalidated", False) or isinstance(exc, sa.exc.InterfaceError) \
                    or "connect" in str(exc.orig).lower() or "terminat" in str(exc.orig).lower():
                raise StorageUnavailable(str(exc.orig).strip()) from exc
            raise StorageError(str(exc.orig).strip()) from exc
        except sa.exc.DBAPIError as exc:
            raise StorageError(str(exc.orig).strip()) from exc

    # --- write ---------------------------------------------------------------------------------
    def save(self, result: IngestResult) -> None:
        rec = result.record
        if rec is not None:
            for name in ("timestamp", "received_at", "gw_received_at"):
                _aware(getattr(rec, name), name)
        tag = result.tag
        if tag is not None:
            for name in ("timestamp", "received_at", "gw_received_at"):
                _aware(getattr(tag, name), name)
        if result.readings and rec is None:
            raise StorageError("readings need their message record in the same result")
        for r in result.readings:
            for name in ("timestamp", "received_at", "gw_received_at"):
                _aware(getattr(r, name), name)
        if result.poll is not None:
            for name in ("sent_ts", "received_at"):
                _aware(getattr(result.poll, name), name)
        if result.poll_response is not None:
            for name in ("timestamp", "received_at", "gw_received_at"):
                _aware(getattr(result.poll_response, name), name)
        if result.state is not None:
            for name in ("updated_at", "first_seen", "last_seq_at"):
                _aware(getattr(result.state, name), name)
        for a in result.audits:
            _aware(a.occurred_at, "occurred_at")
        gap_index = None
        if result.missing is not None:
            _aware(result.missing.detected_at, "detected_at")
            gaps = [i for i, a in enumerate(result.audits) if a.event_type is AuditEvent.SEQ_GAP]
            if len(gaps) != 1:
                raise StorageError("a seq-gap event needs exactly one seq_gap audit in the result")
            gap_index = gaps[0]

        def tx(conn):
            missing_id = None
            if result.missing is not None:
                missing_id = conn.execute(sa.text(
                    "SELECT nextval(pg_get_serial_sequence('missing_data_events', 'id'))")).scalar_one()
            audit_ids = []
            for i, a in enumerate(result.audits):
                details = dict(a.details)
                if i == gap_index:
                    details["seq_gap_id"] = missing_id
                audit_ids.append(conn.execute(
                    audit_logs.insert().returning(audit_logs.c.id),
                    {"event_type": a.event_type.value, "device_id": a.device_id,
                     "occurred_at": a.occurred_at, "severity": a.severity.value, "details": details},
                ).scalar_one())
            if result.missing is not None:
                m = result.missing
                conn.execute(missing_data_events.insert(), {
                    "id": missing_id, "device_id": m.device_id, "detected_at": m.detected_at,
                    "expected_seq": m.expected_seq, "received_seq": m.received_seq,
                    "missing_count": m.missing_count, "audit_id": audit_ids[gap_index]})
            if rec is not None:
                values = {c: getattr(rec, c) for c in RECORD_COLUMNS}
                new = conn.execute(pg_insert(telemetry_records).values(values).on_conflict_do_nothing()
                                   .returning(telemetry_records.c.id)).first()
                if new is not None and result.readings:   # a replay stores no reading twice
                    conn.execute(sensor_readings.insert(),
                                 [{c: getattr(r, c) for c in READING_COLUMNS} for r in result.readings])
            if tag is not None:
                values = {c: getattr(tag, c) for c in TAG_COLUMNS}
                values["via"] = list(tag.via)
                conn.execute(pg_insert(tag_sightings).values(values).on_conflict_do_nothing())
            if result.poll is not None:   # a retained poll re-delivered after a restart: skipped
                values = {c: getattr(result.poll, c) for c in POLL_COLUMNS}
                conn.execute(pg_insert(polls).values(values).on_conflict_do_nothing())
            if result.poll_response is not None:
                values = {c: getattr(result.poll_response, c) for c in POLL_RESPONSE_COLUMNS}
                conn.execute(pg_insert(poll_responses).values(values).on_conflict_do_nothing())
            if result.state is not None:
                values = {c: getattr(result.state, c) for c in STATE_COLUMNS}
                stmt = pg_insert(node_state).values(values)
                conn.execute(stmt.on_conflict_do_update(
                    index_elements=[node_state.c.device_id],
                    set_={c: stmt.excluded[c] for c in STATE_COLUMNS if c != "device_id"}))

        self._run(tx, write=True)

    # --- read ----------------------------------------------------------------------------------
    def is_replay(self, key: ReplayKey) -> bool:
        t = telemetry_records
        seq_cond = t.c.seq_num.is_(None) if key.seq_num is None else t.c.seq_num == key.seq_num
        q = sa.select(sa.literal(1)).where(
            t.c.device_id == key.device_id, t.c.msg_type == key.msg_type,
            t.c.timestamp == key.timestamp, seq_cond).limit(1)
        return self._run(lambda c: c.execute(q).first() is not None)

    def sensor_readings(self, since=None, until=None, device_id=None, latest=False) -> list[SensorReading]:
        s = sensor_readings
        q = sa.select(s)
        if device_id is not None:
            q = q.where(s.c.device_id == device_id)
        q = _window(q, s.c.received_at, since, until)
        if latest:
            q = (q.order_by(s.c.device_id, s.c.sensor_id, s.c.timestamp.desc(), s.c.received_at.desc(), s.c.id.desc())
                  .distinct(s.c.device_id, s.c.sensor_id))
        else:
            q = q.order_by(s.c.received_at, s.c.sensor_id, s.c.id)
        rows = self._run(lambda c: c.execute(q).mappings().all())
        return [SensorReading(device_id=m["device_id"], timestamp=_utc(m["timestamp"]), received_at=_utc(m["received_at"]),
                              sensor_id=m["sensor_id"], name=m["name"], unit=m["unit"], value=m["value"],
                              gw_received_at=_utc(m["gw_received_at"]), seq_num=m["seq_num"], id=m["id"])
                for m in rows]

    def is_tag_replay(self, key: TagReplayKey) -> bool:
        t = tag_sightings
        q = sa.select(sa.literal(1)).where(
            t.c.tag_id == key.tag_id, t.c.heard_by == key.heard_by, t.c.timestamp == key.timestamp,
            t.c.seq_num == key.seq_num).limit(1)
        return self._run(lambda c: c.execute(q).first() is not None)

    def tag_sightings(self, since=None, until=None, tag_id=None, heard_by=None, latest=False) -> list[TagSighting]:
        t = tag_sightings
        q = sa.select(t)
        if tag_id is not None:
            q = q.where(t.c.tag_id == tag_id)
        if heard_by is not None:
            q = q.where(t.c.heard_by == heard_by)
        q = _window(q, t.c.received_at, since, until)
        if latest:
            q = (q.distinct(t.c.tag_id)
                 .order_by(t.c.tag_id, t.c.timestamp.desc(), t.c.received_at.desc(), t.c.id.desc()))
        else:
            q = q.order_by(t.c.received_at, t.c.id)
        return [_row_to_tag(m) for m in self._run(lambda c: c.execute(q).mappings().all())]

    # --- v0.2 DRAFT polls -------------------------------------------------------------------------
    def is_poll_replay(self, key: PollKey) -> bool:
        p = polls
        q = sa.select(sa.literal(1)).where(p.c.gateway_id == key.gateway_id, p.c.poll_id == key.poll_id,
                                           p.c.sent_ts == key.sent_ts).limit(1)
        return self._run(lambda c: c.execute(q).first() is not None)

    def is_poll_response_replay(self, key: PollResponseKey) -> bool:
        r = poll_responses
        q = sa.select(sa.literal(1)).where(r.c.device_id == key.device_id, r.c.poll_id == key.poll_id,
                                           r.c.gw_received_at == key.gw_received_at).limit(1)
        return self._run(lambda c: c.execute(q).first() is not None)

    def match_poll(self, poll_id: int, at: datetime) -> Poll | None:
        p = polls
        q = (sa.select(p).where(
                p.c.poll_id == poll_id, p.c.sent_ts <= at,
                p.c.sent_ts + sa.func.make_interval(0, 0, 0, 0, 0, 0, p.c.interval_s * 2) > at)
             .order_by(p.c.sent_ts.desc(), p.c.id.desc()).limit(1))
        m = self._run(lambda c: c.execute(q).mappings().first())
        return _row_to_poll(m) if m else None

    def polls(self, since=None, until=None, gateway_id=None) -> list[Poll]:
        p = polls
        q = sa.select(p)
        if gateway_id is not None:
            q = q.where(p.c.gateway_id == gateway_id)
        q = _window(q, p.c.received_at, since, until).order_by(p.c.received_at, p.c.id)
        return [_row_to_poll(m) for m in self._run(lambda c: c.execute(q).mappings().all())]

    def poll_responses(self, since=None, until=None, device_id=None) -> list[PollResponse]:
        r = poll_responses
        q = sa.select(r)
        if device_id is not None:
            q = q.where(r.c.device_id == device_id)
        q = _window(q, r.c.received_at, since, until).order_by(r.c.received_at, r.c.id)
        return [_row_to_poll_response(m) for m in self._run(lambda c: c.execute(q).mappings().all())]

    def get_node_state(self, device_id: str) -> NodeState | None:
        q = sa.select(node_state).where(node_state.c.device_id == device_id)
        m = self._run(lambda c: c.execute(q).mappings().first())
        return _row_to_state(m) if m else None

    def recent_values(self, device_id: str, metric: str, limit: int) -> list[float]:
        col = METRIC_COLUMNS[metric]
        t = telemetry_records
        q = (sa.select(col).where(t.c.device_id == device_id, col.is_not(None))
             .order_by(t.c.received_at.desc(), t.c.id.desc()).limit(limit))
        values = self._run(lambda c: c.execute(q).scalars().all())
        return [float(v) for v in reversed(values)]

    def _records(self, q) -> list[TelemetryRow]:
        q = q.order_by(telemetry_records.c.received_at, telemetry_records.c.id)
        return [_row_to_record(m) for m in self._run(lambda c: c.execute(q).mappings().all())]

    def records(self, device_id=None, since=None, until=None, msg_type=None) -> list[TelemetryRow]:
        t = telemetry_records
        q = sa.select(t)
        if device_id is not None:
            q = q.where(t.c.device_id == device_id)
        if msg_type is not None:
            q = q.where(t.c.msg_type == msg_type)
        return self._records(_window(q, t.c.received_at, since, until))

    def find_by_extra(self, key: str, value: Any = MISSING) -> list[TelemetryRow]:
        t = telemetry_records
        if value is MISSING:
            return self._records(sa.select(t).where(t.c.extra_data.has_key(key)))
        # GIN containment narrows; exact equality (not containment) is checked here.
        rows = self._records(sa.select(t).where(t.c.extra_data.contains({key: value})))
        return [r for r in rows if r.extra_data.get(key) == value]

    def audit_entries(self, device_id=None, event_type=None, since=None, until=None) -> list[AuditEntry]:
        a = audit_logs
        q = sa.select(a)
        if device_id is not None:
            q = q.where(a.c.device_id == device_id)
        if event_type is not None:
            q = q.where(a.c.event_type == AuditEvent(event_type).value)
        q = _window(q, a.c.occurred_at, since, until).order_by(a.c.occurred_at, a.c.id)
        return [_row_to_audit(m) for m in self._run(lambda c: c.execute(q).mappings().all())]

    def missing_events(self, device_id=None, since=None, until=None) -> list[MissingDataEvent]:
        m = missing_data_events
        q = sa.select(m)
        if device_id is not None:
            q = q.where(m.c.device_id == device_id)
        q = _window(q, m.c.detected_at, since, until).order_by(m.c.detected_at, m.c.id)
        return [_row_to_missing(r) for r in self._run(lambda c: c.execute(q).mappings().all())]

    def delivery_counts(self, since, until, device_id=None) -> list[DeliveryCounts]:
        t, m = telemetry_records, missing_data_events
        counted = sa.not_(sa.or_(t.c.extra_data.contains(DUPLICATE_MARKER),
                                 t.c.extra_data.contains(FRAME_REPEAT_MARKER)))
        rq = sa.select(
            t.c.device_id,
            sa.func.count().filter(t.c.seq_num.is_not(None), counted).label("received"),
            sa.func.count().filter(t.c.seq_num.is_(None)).label("uncountable"),
        ).group_by(t.c.device_id)
        mq = sa.select(m.c.device_id, sa.func.sum(m.c.missing_count).label("missing")).group_by(m.c.device_id)
        g = tag_sightings  # one TAG_REPORT frame counts once for the node that heard it
        tq = (sa.select(g.c.heard_by, sa.func.count().label("received"))
              .where(sa.not_(g.c.frame_repeat)).group_by(g.c.heard_by))
        if device_id is not None:
            rq = rq.where(t.c.device_id == device_id)
            mq = mq.where(m.c.device_id == device_id)
            tq = tq.where(g.c.heard_by == device_id)
        rq = _window(rq, t.c.received_at, since, until)
        mq = _window(mq, m.c.detected_at, since, until)
        tq = _window(tq, g.c.received_at, since, until)

        def run(conn):
            return conn.execute(rq).all(), conn.execute(mq).all(), conn.execute(tq).all()

        rec_rows, miss_rows, tag_rows = self._run(run)
        received = {r.device_id: (r.received, r.uncountable) for r in rec_rows}
        for r in tag_rows:
            rcv, unc = received.get(r.heard_by, (0, 0))
            received[r.heard_by] = (rcv + r.received, unc)
        missing = {r.device_id: int(r.missing) for r in miss_rows}
        out = []
        for d in sorted(set(received) | set(missing)):
            rcv, unc = received.get(d, (0, 0))
            out.append(DeliveryCounts(d, rcv, missing.get(d, 0), unc, delivery_ratio(rcv, missing.get(d, 0))))
        return out

    def latency_values(self, since, until, device_id=None) -> dict[str, list[float]]:
        t = telemetry_records
        q = sa.select(t.c.device_id, t.c.latency_sec).where(t.c.latency_sec.is_not(None))
        if device_id is not None:
            q = q.where(t.c.device_id == device_id)
        q = _window(q, t.c.received_at, since, until).order_by(t.c.received_at, t.c.id)
        out: dict[str, list[float]] = {}
        for d, v in self._run(lambda c: c.execute(q).all()):
            out.setdefault(d, []).append(float(v))
        return out

    def late_count(self, since, until, threshold_s) -> int:
        t = telemetry_records
        q = sa.select(sa.func.count()).select_from(t).where(
            t.c.gw_received_at.is_not(None),
            (sa.extract("epoch", t.c.received_at) - sa.extract("epoch", t.c.gw_received_at)) > float(threshold_s))
        q = _window(q, t.c.received_at, since, until)
        return int(self._run(lambda c: c.execute(q).scalar_one()))

    def health(self) -> bool:
        try:
            return self._run(lambda c: c.execute(sa.text("SELECT 1")).scalar_one() == 1)
        except StorageError:
            return False

    def close(self) -> None:
        self._engine.dispose()
