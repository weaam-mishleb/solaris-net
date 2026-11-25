"""One behaviour suite for every TelemetryRepository implementation (FR-027, SC-008).

Contract: specs/003-data-management-service/contracts/repository.md (rules 1-5 and methods).
"""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone

import pytest

from ingestor.storage.base import (
    AuditEntry,
    AuditEvent,
    IngestResult,
    MissingDataEvent,
    NodeState,
    ReplayKey,
    Severity,
    StorageError,
    TelemetryRepository,
    TelemetryRow,
)
from ingestor.tests.conftest import at


def row(device_id, sec=0.0, seq=None, msg_type="battery", **kw) -> TelemetryRow:
    defaults = {"voltage": 3.7, "percentage": 60.0} if msg_type == "battery" else {}
    defaults.update(kw)
    return TelemetryRow(device_id=device_id, msg_type=msg_type, timestamp=at(sec),
                        received_at=defaults.pop("received_at", at(sec + 1)), seq_num=seq, **defaults)


def audit(device_id, event=AuditEvent.NODE_ONBOARDED, sec=0.0, **details) -> AuditEntry:
    return AuditEntry(event, device_id, at(sec), Severity.INFO, details)


def state(device_id, sec=0.0, **kw) -> NodeState:
    return NodeState(device_id=device_id, updated_at=at(sec), **kw)


# --- Rule 1: atomic save -----------------------------------------------------------------------

def test_save_stores_everything(repo, device_id):
    repo.save(IngestResult(record=row(device_id, seq=1), audits=[audit(device_id)],
                           state=state(device_id, first_seen=at(1), last_seq=1, last_seq_at=at(1))))
    assert len(repo.records(device_id=device_id)) == 1
    assert [a.event_type for a in repo.audit_entries(device_id=device_id)] == [AuditEvent.NODE_ONBOARDED]
    st = repo.get_node_state(device_id)
    assert st.last_seq == 1 and st.first_seen == at(1)


def test_failed_save_stores_nothing(repo, device_id):
    bad_state = state(device_id, sec=0, last_seq=-1)  # violates the seq range: storage must refuse
    bad = IngestResult(record=row(device_id, seq=1), audits=[audit(device_id)], state=bad_state)
    with pytest.raises(StorageError):
        repo.save(bad)
    assert repo.records(device_id=device_id) == []
    assert repo.audit_entries(device_id=device_id) == []
    assert repo.get_node_state(device_id) is None


def test_save_rejects_naive_datetime(repo, device_id):
    naive = TelemetryRow(device_id=device_id, msg_type="heartbeat", timestamp=datetime(2026, 11, 23, 10),
                         received_at=at(1))
    with pytest.raises(StorageError):
        repo.save(IngestResult(record=naive))
    assert repo.records(device_id=device_id) == []


def test_audits_keep_their_order(repo, device_id):
    events = [AuditEvent.NODE_ONBOARDED, AuditEvent.CLOCK_UNSYNCHRONIZED, AuditEvent.ANOMALY]
    repo.save(IngestResult(audits=[AuditEntry(e, device_id, at(5), Severity.WARNING, {"i": i})
                                   for i, e in enumerate(events)]))
    got = repo.audit_entries(device_id=device_id)
    assert [a.event_type for a in got] == events
    assert [a.details["i"] for a in got] == [0, 1, 2]
    assert all(a.id is not None for a in got)


def test_audit_only_result(repo):
    """Service-wide events have no device."""
    repo.save(IngestResult(audits=[AuditEntry(AuditEvent.STORAGE_OUTAGE, None, at(9), Severity.CRITICAL,
                                              {"dropped": 0})]))
    got = [a for a in repo.audit_entries(event_type=AuditEvent.STORAGE_OUTAGE) if a.occurred_at == at(9)]
    assert got and got[-1].device_id is None and got[-1].severity is Severity.CRITICAL


# --- Rule 2: append-only ---------------------------------------------------------------------

def test_interface_has_no_update_or_delete():
    names = {n for n, _ in inspect.getmembers(TelemetryRepository, inspect.isfunction)}
    assert not {n for n in names if n.startswith(("update", "delete", "remove", "truncate"))}


# --- Rule 3: replay-safe -----------------------------------------------------------------------

def test_replay_key_stores_once(repo, device_id):
    r = row(device_id, seq=7)
    repo.save(IngestResult(record=r))
    assert repo.is_replay(ReplayKey(device_id, "battery", at(0), 7))
    repo.save(IngestResult(record=r, audits=[audit(device_id, AuditEvent.ANOMALY)]))
    assert len(repo.records(device_id=device_id)) == 1
    assert len(repo.audit_entries(device_id=device_id)) == 1  # the rest of the result is still stored


def test_replay_key_without_seq_num(repo, device_id):
    r = row(device_id, seq=None, msg_type="heartbeat")
    repo.save(IngestResult(record=r))
    repo.save(IngestResult(record=r))
    assert len(repo.records(device_id=device_id)) == 1
    assert repo.is_replay(ReplayKey(device_id, "heartbeat", at(0), None))
    assert not repo.is_replay(ReplayKey(device_id, "heartbeat", at(0), 0))
    assert not repo.is_replay(ReplayKey(device_id, "battery", at(0), None))


# --- Rule 4: UTC in, UTC out -------------------------------------------------------------------

def test_datetimes_come_back_utc(repo, device_id):
    plus2 = timezone(timedelta(hours=2))
    ts = datetime(2026, 11, 23, 12, 0, 0, 123000, tzinfo=plus2)
    repo.save(IngestResult(record=TelemetryRow(device_id=device_id, msg_type="heartbeat", timestamp=ts,
                                               received_at=ts + timedelta(seconds=1))))
    got = repo.records(device_id=device_id)[0]
    assert got.timestamp == ts and got.timestamp.utcoffset() == timedelta(0)
    assert got.received_at.tzinfo is not None and got.received_at.utcoffset() == timedelta(0)


# --- Rule 5 and queries ------------------------------------------------------------------------

def test_record_round_trip(repo, device_id):
    r = TelemetryRow(device_id=device_id, msg_type="location", timestamp=at(0), received_at=at(2),
                     gw_received_at=at(1), timestamp_source="node", seq_num=4294967295,
                     location_age_sec=1.0, lat=32.1, lon=34.8,
                     extra_data={"rssi": -97, "nested": {"a": [1, 2]}})
    repo.save(IngestResult(record=r))
    assert repo.records(device_id=device_id) == [r]


def test_get_node_state_unknown(repo, device_id):
    assert repo.get_node_state(device_id) is None


def test_node_state_upsert(repo, device_id):
    repo.save(IngestResult(state=state(device_id, 0, last_online_state="online")))
    repo.save(IngestResult(state=state(device_id, 5, last_online_state="offline", last_seq=3,
                                       last_time_source="gateway")))
    st = repo.get_node_state(device_id)
    assert (st.last_online_state, st.last_seq, st.last_time_source, st.updated_at) == ("offline", 3, "gateway", at(5))


def test_records_window_and_filters(repo, device_id):
    for i in range(5):
        repo.save(IngestResult(record=row(device_id, sec=i * 10, seq=i, received_at=at(i * 10))))
    repo.save(IngestResult(record=row(device_id, sec=100, msg_type="heartbeat", received_at=at(100))))
    got = repo.records(device_id=device_id, since=at(10), until=at(40))
    assert [r.seq_num for r in got] == [1, 2, 3]  # half-open [since, until)
    assert len(repo.records(device_id=device_id, msg_type="heartbeat")) == 1
    assert [r.received_at for r in repo.records(device_id=device_id)] == sorted(
        r.received_at for r in repo.records(device_id=device_id))


def test_audit_entries_filters_and_order(repo, device_id):
    repo.save(IngestResult(audits=[audit(device_id, AuditEvent.ANOMALY, sec=20)]))
    repo.save(IngestResult(audits=[audit(device_id, AuditEvent.NODE_ONBOARDED, sec=10)]))
    assert [a.occurred_at for a in repo.audit_entries(device_id=device_id)] == [at(10), at(20)]
    assert len(repo.audit_entries(device_id=device_id, event_type=AuditEvent.ANOMALY)) == 1
    assert len(repo.audit_entries(device_id=device_id, since=at(15))) == 1
    assert len(repo.audit_entries(device_id=device_id, until=at(15))) == 1


def test_missing_events_order_and_window(repo, device_id):
    for sec, (exp, rec) in ((30, (5, 8)), (10, (2, 4))):
        repo.save(IngestResult(
            audits=[AuditEntry(AuditEvent.SEQ_GAP, device_id, at(sec), Severity.INFO,
                               {"expected_seq": exp, "received_seq": rec, "skipped_count": rec - exp})],
            missing=MissingDataEvent(device_id, at(sec), exp, rec, rec - exp)))
    got = repo.missing_events(device_id=device_id)
    assert [m.detected_at for m in got] == [at(10), at(30)]
    assert [m.missing_count for m in repo.missing_events(device_id=device_id, since=at(20))] == [3]


def test_missing_event_links_to_gap_audit(repo, device_id):
    gap = AuditEntry(AuditEvent.SEQ_GAP, device_id, at(1), Severity.INFO,
                     {"expected_seq": 2, "received_seq": 4, "skipped_count": 2})
    repo.save(IngestResult(record=row(device_id, seq=4), audits=[audit(device_id), gap],
                           missing=MissingDataEvent(device_id, at(1), 2, 4, 2)))
    (ev,) = repo.missing_events(device_id=device_id)
    (stored_gap,) = repo.audit_entries(device_id=device_id, event_type=AuditEvent.SEQ_GAP)
    assert ev.audit_id == stored_gap.id
    assert stored_gap.details["seq_gap_id"] == ev.id
    assert (ev.expected_seq, ev.received_seq, ev.missing_count) == (2, 4, 2)


def test_missing_without_gap_audit_is_refused(repo, device_id):
    with pytest.raises(StorageError):
        repo.save(IngestResult(missing=MissingDataEvent(device_id, at(1), 2, 4, 2)))
    assert repo.missing_events(device_id=device_id) == []


def test_find_by_extra_key_and_value(repo, device_id):
    repo.save(IngestResult(record=row(device_id, sec=0, seq=1, extra_data={"rssi": -97, "fw_ver": "1.2.3"})))
    repo.save(IngestResult(record=row(device_id, sec=10, seq=2, extra_data={"rssi": -80})))
    repo.save(IngestResult(record=row(device_id, sec=20, seq=3,
                                      extra_data={"cfg": {"mode": "eco", "levels": [1, 2]}})))
    mine = lambda rows: [r.seq_num for r in rows if r.device_id == device_id]  # noqa: E731
    assert mine(repo.find_by_extra("rssi")) == [1, 2]
    assert mine(repo.find_by_extra("rssi", -97)) == [1]
    assert mine(repo.find_by_extra("fw_ver", "1.2.3")) == [1]
    assert mine(repo.find_by_extra("cfg", {"mode": "eco", "levels": [1, 2]})) == [3]
    assert mine(repo.find_by_extra("cfg", {"mode": "eco"})) == []  # equality, not containment


def test_three_unseen_fields_stored_and_found(repo, device_id):
    """SC-006: new fields need no schema change."""
    extra = {"soil_ph": 6.8, "wind_dir": "NE", "tamper": False}
    repo.save(IngestResult(record=row(device_id, seq=1, extra_data=extra)))
    assert repo.records(device_id=device_id)[0].extra_data == extra
    assert [r.device_id for r in repo.find_by_extra("tamper", False) if r.device_id == device_id] == [device_id]


def test_delivery_counts(repo, device_id):
    other = device_id + "-b"
    dup = {"_ingest": {"duplicate": True}}
    for sec, seq, extra in ((0, 1, {}), (10, 4, {}), (20, 3, dup), (30, None, {}), (40, 5, {})):
        repo.save(IngestResult(record=row(device_id, sec=sec, seq=seq, extra_data=extra, received_at=at(sec))))
    repo.save(IngestResult(
        audits=[AuditEntry(AuditEvent.SEQ_GAP, device_id, at(10), Severity.INFO, {})],
        missing=MissingDataEvent(device_id, at(10), 2, 4, 2)))
    repo.save(IngestResult(record=row(other, sec=0, seq=None, received_at=at(0))))

    got = {d.device_id: d for d in repo.delivery_counts(at(0), at(100)) if d.device_id in (device_id, other)}
    d = got[device_id]
    assert (d.received, d.missing, d.uncountable) == (3, 2, 1)  # duplicate and unnumbered not received
    assert d.ratio == pytest.approx(3 / 5)
    assert (got[other].received, got[other].missing, got[other].ratio) == (0, 0, None)

    (w,) = repo.delivery_counts(at(15), at(100), device_id=device_id)  # gap detected before window
    assert (w.received, w.missing, w.ratio) == (1, 0, 1.0)


def test_late_count(repo, device_id):
    """Store and forward (spec 005 data-model §7): HQ arrival more than threshold after gw_received_at.
    late_count covers all nodes, so this test uses a window of its own (the test database is shared)."""
    base = datetime(2031, 1, 1, tzinfo=timezone.utc) + timedelta(minutes=sum(map(ord, device_id)) * 7 % 400000)

    def t(s):
        return base + timedelta(seconds=s)

    def rec(seq, received, gw):
        return IngestResult(record=TelemetryRow(device_id, "battery", t(received - 200), t(received), seq_num=seq,
                                                gw_received_at=t(gw) if gw is not None else None,
                                                voltage=3.7, percentage=60.0))
    repo.save(rec(1, 100, None))        # no gw_received_at: never late
    repo.save(rec(2, 200, 110))         # exactly 90 s: not late (strictly above)
    repo.save(rec(3, 300, 209))         # 91 s: late
    repo.save(rec(4, 900, 100))         # late, but outside the window below
    assert repo.late_count(t(0), t(600), 90) == 1
    assert repo.late_count(t(0), t(1000), 90) == 2
    assert repo.late_count(t(0), t(1000), 1000) == 0
    assert repo.late_count(t(301), t(800), 90) == 0


def test_latency_values(repo, device_id):
    repo.save(IngestResult(record=row(device_id, sec=0, seq=1, latency_sec=1.5, received_at=at(0))))
    repo.save(IngestResult(record=row(device_id, sec=10, seq=2, msg_type="heartbeat", latency_sec=0.5,
                                      received_at=at(10))))
    repo.save(IngestResult(record=row(device_id, sec=20, seq=3, received_at=at(20))))  # no latency
    repo.save(IngestResult(record=row(device_id, sec=30, seq=4, msg_type="location", lat=1.0, lon=2.0,
                                      location_age_sec=40.0, received_at=at(30))))
    repo.save(IngestResult(record=row(device_id, sec=50, seq=5, latency_sec=9.0, received_at=at(50))))
    assert repo.latency_values(at(0), at(40), device_id=device_id) == {device_id: [1.5, 0.5]}
    assert repo.latency_values(at(0), at(100))[device_id] == [1.5, 0.5, 9.0]
    assert repo.latency_values(at(60), at(100), device_id=device_id) == {}


@pytest.mark.parametrize("statement", [
    "UPDATE audit_logs SET severity = 'info'",
    "DELETE FROM audit_logs",
    "TRUNCATE audit_logs CASCADE",
    "UPDATE missing_data_events SET missing_count = 99",
    "DELETE FROM missing_data_events",
    "TRUNCATE missing_data_events",
])
def test_postgres_refuses_audit_changes(postgres_url, statement):
    """SC-009: the database itself refuses, even for direct SQL as the table owner."""
    import sqlalchemy as sa

    from ingestor.storage.postgres import PostgresTelemetryRepository

    repo = PostgresTelemetryRepository(postgres_url)
    dev = "imm-" + statement.split()[0].lower()
    repo.save(IngestResult(
        audits=[AuditEntry(AuditEvent.SEQ_GAP, dev, at(1), Severity.INFO, {})],
        missing=MissingDataEvent(dev, at(1), 2, 4, 2)))
    engine = sa.create_engine(postgres_url)
    count = "SELECT (SELECT count(*) FROM audit_logs), (SELECT count(*) FROM missing_data_events)"
    with engine.connect() as conn:
        before = conn.execute(sa.text(count)).one()
    with pytest.raises(sa.exc.DBAPIError, match="solaris_forbid_change"):
        with engine.begin() as conn:
            conn.execute(sa.text(statement))
    with engine.connect() as conn:
        assert conn.execute(sa.text(count)).one() == before
    engine.dispose()
    repo.close()


def test_recent_values(repo, device_id):
    for i, v in enumerate([3.9, 3.8, 3.7, 3.6]):
        repo.save(IngestResult(record=row(device_id, sec=i, seq=i, voltage=v, received_at=at(i))))
    repo.save(IngestResult(record=row(device_id, sec=9, msg_type="heartbeat", latency_sec=1.25, received_at=at(9))))
    repo.save(IngestResult(record=row(device_id, sec=10, msg_type="heartbeat", received_at=at(10))))
    assert repo.recent_values(device_id, "voltage", 3) == [3.8, 3.7, 3.6]  # oldest -> newest
    assert repo.recent_values(device_id, "voltage", 50) == [3.9, 3.8, 3.7, 3.6]
    assert repo.recent_values(device_id, "latency", 50) == [1.25]
    assert repo.recent_values(device_id + "-none", "voltage", 50) == []


def test_health(repo):
    assert repo.health() is True


# --- US7: only the storage package knows the storage technology (research R2, FR-026) ----------

def test_core_modules_do_not_import_storage_libraries():
    import subprocess
    import sys

    from ingestor.tests.conftest import PROJECT_DIR

    code = (
        "import sys\n"
        "import ingestor.worker, ingestor.models.telemetry, ingestor.analytics.stats, ingestor.storage.base\n"
        "import ingestor.storage.memory, ingestor.config, ingestor.report\n"
        "leaked = sorted(m for m in sys.modules if m.split('.')[0] in ('sqlalchemy', 'psycopg', 'alembic'))\n"
        "print(','.join(leaked))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_DIR, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""
