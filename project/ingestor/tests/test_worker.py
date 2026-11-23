"""The message pipeline on the in-memory repository (data-model.md section 9)."""

from __future__ import annotations

import json
import queue

import pytest

from ingestor.storage.base import AuditEvent, Severity, StorageUnavailable
from ingestor.tests.conftest import at
from ingestor.worker import Delivery, Handler, Worker


def ts(sec: float) -> str:
    d = at(sec)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


def battery(device_id, sec=0.0, seq=None, voltage=3.70, **extra) -> dict:
    p = {"device_id": device_id, "type": "battery", "timestamp": ts(sec), "voltage": voltage, "percentage": 60}
    if seq is not None:
        p["seq_num"] = seq
    p.update(extra)
    return p


def topic(payload: dict) -> str:
    return f"solaris/nodes/{payload['device_id']}/{payload['type']}"


@pytest.fixture
def handler(memory_repo):
    return Handler(memory_repo)


def send(handler, payload, sec=None, raw: bytes | None = None, t: str | None = None):
    received = at((sec if sec is not None else 0) + 1)
    body = raw if raw is not None else json.dumps(payload).encode()
    return handler.process(t or topic(payload), body, received)


def audits(repo, device_id, event=None):
    return repo.audit_entries(device_id=device_id, event_type=event)


# --- US1: history -------------------------------------------------------------------------------

def test_valid_message_stored_with_extras(handler, memory_repo, device_id):
    send(handler, battery(device_id, seq=1, temperature=24.5, rssi=-97))
    (r,) = memory_repo.records(device_id=device_id)
    assert (r.msg_type, r.voltage, r.percentage, r.seq_num) == ("battery", 3.7, 60.0, 1)
    assert r.received_at == at(1) and r.timestamp == at(0)
    assert r.extra_data == {"temperature": 24.5, "rssi": -97}


def test_first_message_onboards_node_once(handler, memory_repo, device_id):
    send(handler, battery(device_id, 0, seq=1), 0)
    send(handler, battery(device_id, 10, seq=2), 10)
    (a,) = audits(memory_repo, device_id, AuditEvent.NODE_ONBOARDED)
    assert a.severity is Severity.INFO and a.details == {"msg_type": "battery", "seq_num": 1}
    assert memory_repo.get_node_state(device_id).first_seen == at(1)


@pytest.mark.parametrize("raw,field", [
    (b"{not json", "(root)"),
    (b"\xff\xfe", "(root)"),
    (b"[1, 2]", "(root)"),
])
def test_unparseable_payload_rejected(handler, memory_repo, device_id, raw, field):
    send(handler, None, raw=raw, t=f"solaris/nodes/{device_id}/battery")
    assert memory_repo.records(device_id=device_id) == []
    (a,) = audits(memory_repo, device_id, AuditEvent.MESSAGE_REJECTED)
    assert a.severity is Severity.WARNING
    assert a.details["topic"] == f"solaris/nodes/{device_id}/battery"
    assert a.details["errors"][0]["field"] == field
    assert len(a.details["payload_excerpt"]) <= 200


def test_contract_violation_rejected(handler, memory_repo, device_id):
    send(handler, battery(device_id, voltage="3.7"))  # numeric string: contract says invalid
    assert memory_repo.records(device_id=device_id) == []
    (a,) = audits(memory_repo, device_id, AuditEvent.MESSAGE_REJECTED)
    assert "voltage" in [e["field"] for e in a.details["errors"]]
    assert memory_repo.get_node_state(device_id) is None  # a rejected message onboards nobody


def test_topic_device_mismatch_rejected(handler, memory_repo, device_id):
    send(handler, battery(device_id), t="solaris/nodes/other-node/battery")
    assert memory_repo.records(device_id=device_id) == []
    (a,) = audits(memory_repo, "other-node", AuditEvent.MESSAGE_REJECTED)
    assert "device_id" in [e["field"] for e in a.details["errors"]]


def test_long_payload_excerpt_truncated(handler, memory_repo, device_id):
    send(handler, None, raw=b'{"x": "' + b"a" * 500, t=f"solaris/nodes/{device_id}/battery")
    (a,) = audits(memory_repo, device_id, AuditEvent.MESSAGE_REJECTED)
    assert len(a.details["payload_excerpt"]) == 200


def test_unnumbered_message_does_not_touch_sequence(handler, memory_repo, device_id):
    send(handler, battery(device_id, 0, seq=5), 0)
    send(handler, battery(device_id, 10), 10)
    assert memory_repo.get_node_state(device_id).last_seq == 5
    assert memory_repo.missing_events(device_id=device_id) == []


# --- US2: sequence gaps -------------------------------------------------------------------------

def test_us2_gap_duplicate_reset_restart(memory_repo, device_id):
    h = Handler(memory_repo)
    send(h, battery(device_id, 0, seq=1), 0)
    send(h, battery(device_id, 10, seq=4), 10)

    (ev,) = memory_repo.missing_events(device_id=device_id)
    assert (ev.expected_seq, ev.received_seq, ev.missing_count, ev.detected_at) == (2, 4, 2, at(11))
    (gap,) = audits(memory_repo, device_id, AuditEvent.SEQUENCE_GAP)
    assert gap.severity is Severity.WARNING
    assert gap.details == {"expected_seq": 2, "received_seq": 4, "missing_count": 2, "missing_event_id": ev.id}
    assert ev.audit_id == gap.id

    send(h, battery(device_id, 20, seq=3), 20)  # late/duplicate
    late = [r for r in memory_repo.records(device_id=device_id) if r.seq_num == 3][0]
    assert late.extra_data["_ingest"] == {"duplicate": True}
    assert len(memory_repo.missing_events(device_id=device_id)) == 1
    assert memory_repo.get_node_state(device_id).last_seq == 4  # unchanged by a duplicate

    send(h, battery(device_id, 30, seq=0), 30)  # reboot
    (reset,) = audits(memory_repo, device_id, AuditEvent.SEQUENCE_RESET)
    assert reset.severity is Severity.INFO
    assert reset.details == {"previous_seq": 4, "received_seq": 0, "reason": "zero"}

    restarted = Handler(memory_repo)  # service restart: state comes from storage
    send(restarted, battery(device_id, 40, seq=1), 40)
    assert len(memory_repo.missing_events(device_id=device_id)) == 1
    assert memory_repo.get_node_state(device_id).last_seq == 1

    # retained replay of an earlier message after the restart: nothing new
    assert send(restarted, battery(device_id, 10, seq=4), 50) is None
    assert len(memory_repo.records(device_id=device_id)) == 5


def test_forward_jump_is_warning_reset(handler, memory_repo, device_id):
    send(handler, battery(device_id, 0, seq=10), 0)
    send(handler, battery(device_id, 10, seq=5000), 10)
    (reset,) = audits(memory_repo, device_id, AuditEvent.SEQUENCE_RESET)
    assert reset.severity is Severity.WARNING and reset.details["reason"] == "forward_jump"
    assert memory_repo.missing_events(device_id=device_id) == []


def test_sequence_shared_across_message_types(handler, memory_repo, device_id):
    """seq_num is one counter per node (contract), not per type."""
    send(handler, battery(device_id, 0, seq=1), 0)
    hb = {"device_id": device_id, "type": "heartbeat", "timestamp": ts(5), "seq_num": 2}
    send(handler, hb, 5)
    send(handler, battery(device_id, 10, seq=3), 10)
    assert memory_repo.missing_events(device_id=device_id) == []


# --- US3: clock source (implementation T041 waits for the contract v0.2 sign-off) --------------

@pytest.mark.xfail(strict=True, reason="contract v0.2 not signed yet (tasks T041)")
def test_clock_source_audited_on_change_only(handler, memory_repo, device_id):
    def hb(sec, seq, source=None):
        p = {"device_id": device_id, "type": "heartbeat", "timestamp": ts(sec), "seq_num": seq,
             "gw_received_at": ts(sec)}
        if source:
            p["timestamp_source"] = source
        return p

    send(handler, hb(0, 1, "gateway"), 0)
    assert memory_repo.get_node_state(device_id).last_time_source == "gateway"
    send(handler, hb(10, 2, "gateway"), 10)
    send(handler, hb(20, 3, "node"), 20)
    assert memory_repo.get_node_state(device_id).last_time_source == "node"
    send(handler, hb(30, 4), 30)  # absent means node: no new audit
    events = [a.event_type for a in audits(memory_repo, device_id)
              if a.event_type in (AuditEvent.CLOCK_UNSYNCHRONIZED, AuditEvent.CLOCK_RESYNCHRONIZED)]
    assert events == [AuditEvent.CLOCK_UNSYNCHRONIZED, AuditEvent.CLOCK_RESYNCHRONIZED]
    (unsync,) = audits(memory_repo, device_id, AuditEvent.CLOCK_UNSYNCHRONIZED)
    assert unsync.severity is Severity.WARNING and unsync.details == {"previous": None, "seq_num": 1}
    (resync,) = audits(memory_repo, device_id, AuditEvent.CLOCK_RESYNCHRONIZED)
    assert resync.severity is Severity.INFO and resync.details == {"seq_num": 3}
    gw_rows = [r for r in memory_repo.records(device_id=device_id) if r.timestamp_source == "gateway"]
    assert len(gw_rows) == 2 and all(r.latency_sec is None for r in gw_rows)


def test_replay_stored_once(handler, memory_repo, device_id):
    msg = battery(device_id, seq=5)
    send(handler, msg, 0)
    assert send(handler, msg, 30) is None  # dropped before any logic
    assert len(memory_repo.records(device_id=device_id)) == 1
    assert len(audits(memory_repo, device_id)) == 1  # only node_onboarded


# --- US4: Home Assistant online state (data-model.md section 2) ----------------------------------

def online(handler, device_id, payload: bytes, sec):
    return handler.process(f"solaris/ha/nodes/{device_id}/online", payload, at(sec))


def test_online_changes_audited_once(handler, memory_repo, device_id):
    online(handler, device_id, b"online", 0)
    online(handler, device_id, b"online", 5)       # same state: nothing
    online(handler, device_id, b"offline", 10)
    online(handler, device_id, b"online", 20)
    online(handler, device_id, b"", 30)            # HA removed the node
    got = [(a.event_type, a.severity, a.details) for a in audits(memory_repo, device_id)]
    assert got == [
        (AuditEvent.NODE_ONLINE, Severity.INFO, {"previous": None}),
        (AuditEvent.NODE_OFFLINE, Severity.WARNING, {"previous": "online"}),
        (AuditEvent.NODE_ONLINE, Severity.INFO, {"previous": "offline"}),
        (AuditEvent.NODE_REMOVED, Severity.INFO, {"previous": "online"}),
    ]
    assert memory_repo.get_node_state(device_id).last_online_state == "removed"


def test_online_for_unknown_node_creates_state_without_onboarding(handler, memory_repo, device_id):
    online(handler, device_id, b"offline", 0)
    st = memory_repo.get_node_state(device_id)
    assert st.last_online_state == "offline" and st.first_seen is None
    send(handler, battery(device_id, 10, seq=1), 10)  # first telemetry still onboards
    assert len(audits(memory_repo, device_id, AuditEvent.NODE_ONBOARDED)) == 1
    assert memory_repo.get_node_state(device_id).last_online_state == "offline"  # kept


def test_invalid_online_payload_rejected(handler, memory_repo, device_id):
    online(handler, device_id, b"maybe", 0)
    (a,) = audits(memory_repo, device_id, AuditEvent.MESSAGE_REJECTED)
    assert a.details["errors"][0]["field"] == "(root)"
    assert memory_repo.get_node_state(device_id) is None


def test_restart_replaying_retained_state_is_silent(memory_repo, device_id):
    online(Handler(memory_repo), device_id, b"offline", 0)
    online(Handler(memory_repo), device_id, b"offline", 60)  # retained re-delivery after restart
    assert len(audits(memory_repo, device_id)) == 1


# --- US4: storage outage (research R12) -----------------------------------------------------------

class FlakyRepo:
    """Delegates to a real repository; the first ``failures`` saves raise StorageUnavailable."""

    def __init__(self, inner, failures, on_fail=None):
        self.inner, self.failures, self.on_fail = inner, failures, on_fail

    def save(self, result):
        if self.failures > 0:
            self.failures -= 1
            if self.on_fail:
                self.on_fail()
            raise StorageUnavailable("db down")
        return self.inner.save(result)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_outage_retries_and_audits(memory_repo, device_id, tmp_path, monkeypatch):
    monkeypatch.setattr("ingestor.worker.time.sleep", lambda _s: None)
    worker = None

    def overflow():  # arrivals while the queue is full are dropped and counted
        worker.enqueue(Delivery("solaris/nodes/x/battery", b"{}", at(0)))

    flaky = FlakyRepo(memory_repo, failures=2, on_fail=overflow)
    worker = Worker(Handler(flaky), health_file=str(tmp_path / "alive"))
    worker.queue = queue.Queue(maxsize=1)
    worker.queue.put_nowait(Delivery("filler", b"", at(0)))

    msg = battery(device_id, 0, seq=1)
    worker._process_with_retry(Delivery(topic(msg), json.dumps(msg).encode(), at(1)))

    assert len(memory_repo.records(device_id=device_id)) == 1  # the same message, stored after retries
    (outage,) = memory_repo.audit_entries(event_type=AuditEvent.STORAGE_OUTAGE)
    assert outage.severity is Severity.CRITICAL and outage.device_id is None
    assert outage.details["dropped"] == 2
    assert outage.details["started_at"] <= outage.details["ended_at"]
    assert worker.db_ok


def test_storage_error_skips_message(memory_repo, device_id, tmp_path):
    from ingestor.storage.base import StorageError

    class Broken(FlakyRepo):
        def save(self, result):
            raise StorageError("bug")

    worker = Worker(Handler(Broken(memory_repo, 0)), health_file=str(tmp_path / "alive"))
    msg = battery(device_id, 0, seq=1)
    worker._process_with_retry(Delivery(topic(msg), json.dumps(msg).encode(), at(1)))  # must not raise
    assert memory_repo.records(device_id=device_id) == []


def test_health_file_touched_only_when_healthy(memory_repo, tmp_path):
    worker = Worker(Handler(memory_repo), health_file=str(tmp_path / "alive"))
    worker._touch()
    assert not (tmp_path / "alive").exists()  # MQTT not connected yet
    worker.mqtt_connected.set()
    worker._touch()
    assert (tmp_path / "alive").exists()


# --- US5: anomaly detection (data-model.md section 8) ---------------------------------------------

def test_voltage_drop_raises_one_anomaly(handler, memory_repo, device_id):
    import numpy as np

    rng = np.random.default_rng(3)
    for i, v in enumerate(3.70 + rng.uniform(-0.01, 0.01, 40)):
        send(handler, battery(device_id, i * 10, seq=i + 1, voltage=round(float(v), 3)), i * 10)
    assert audits(memory_repo, device_id, AuditEvent.ANOMALY) == []
    send(handler, battery(device_id, 400, seq=41, voltage=3.20), 400)
    (a,) = audits(memory_repo, device_id, AuditEvent.ANOMALY)
    assert a.severity is Severity.WARNING
    assert a.details["metric"] == "voltage" and a.details["value"] == 3.20
    assert a.details["z"] < -2.5 and a.details["window_size"] == 40 and a.details["scaled"] == 0.0
    assert set(a.details) == {"metric", "value", "mean", "std", "z", "window_size", "scaled"}


def test_windows_rebuilt_after_restart(memory_repo, device_id):
    import numpy as np

    rng = np.random.default_rng(4)
    first = Handler(memory_repo)
    for i, v in enumerate(3.70 + rng.uniform(-0.01, 0.01, 30)):
        send(first, battery(device_id, i * 10, seq=i + 1, voltage=round(float(v), 3)), i * 10)
    restarted = Handler(memory_repo)  # empty memory: the window must come from storage (FR-024)
    send(restarted, battery(device_id, 400, seq=31, voltage=3.20), 400)
    assert len(audits(memory_repo, device_id, AuditEvent.ANOMALY)) == 1


def test_rejected_and_replayed_values_do_not_enter_window(handler, memory_repo, device_id):
    for i in range(12):
        send(handler, battery(device_id, i * 10, seq=i + 1, voltage=3.70 + (i % 2) * 0.01), i * 10)
    msg = battery(device_id, 50, seq=6, voltage=3.71)
    send(handler, msg, 500)  # replay of seq 6: dropped
    assert handler.windows.values(device_id, "voltage") == memory_repo.recent_values(device_id, "voltage", 50)


def test_empty_payload_is_retained_clear_not_rejection(handler, memory_repo, device_id):
    """Clearing a retained topic publishes an empty payload: an operator action, not a bad message."""
    assert send(handler, None, raw=b"", t=f"solaris/nodes/{device_id}/battery") is None
    assert audits(memory_repo, device_id) == [] and memory_repo.records(device_id=device_id) == []
