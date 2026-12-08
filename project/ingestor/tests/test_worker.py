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


# --- US2: sequence numbers, seq_num = epoch * 65536 + seq (research R7, D3/A4) --------------------

def sn(epoch: int, seq: int) -> int:
    return epoch * 65536 + seq


def test_us2_gap_duplicate_restart(memory_repo, device_id):
    """Quickstart B4 + B7 (first part): gap within one boot, late duplicate, restart."""
    h = Handler(memory_repo)
    send(h, battery(device_id, 0, seq=sn(5, 10)), 0)
    send(h, battery(device_id, 10, seq=sn(5, 14)), 10)

    (ev,) = memory_repo.missing_events(device_id=device_id)
    assert (ev.expected_seq, ev.received_seq, ev.missing_count, ev.detected_at) == (sn(5, 11), sn(5, 14), 3, at(11))
    (gap,) = audits(memory_repo, device_id, AuditEvent.SEQ_GAP)
    assert gap.severity is Severity.INFO   # a gap is not a loss (contract §5.5, #29)
    assert gap.details == {"previous_seq": sn(5, 10), "expected_seq": sn(5, 11), "received_seq": sn(5, 14), "skipped_count": 3,
                           "epoch": 5, "seq_gap_id": ev.id}
    assert ev.audit_id == gap.id

    send(h, battery(device_id, 20, seq=sn(5, 12)), 20)  # late, same boot
    late = [r for r in memory_repo.records(device_id=device_id) if r.seq_num == sn(5, 12)][0]
    assert late.extra_data["_ingest"] == {"duplicate": True}
    assert len(memory_repo.missing_events(device_id=device_id)) == 1
    assert memory_repo.get_node_state(device_id).last_seq == sn(5, 14)  # unchanged by a duplicate

    restarted = Handler(memory_repo)  # service restart: state comes from storage
    send(restarted, battery(device_id, 30, seq=sn(5, 15)), 30)
    assert len(memory_repo.missing_events(device_id=device_id)) == 1
    assert memory_repo.get_node_state(device_id).last_seq == sn(5, 15)

    # retained replay of an earlier message after the restart: nothing new
    assert send(restarted, battery(device_id, 10, seq=sn(5, 14)), 50) is None
    assert len(memory_repo.records(device_id=device_id)) == 4


def test_wrap_into_next_epoch_is_next(handler, memory_repo, device_id):
    """A4: 5:65535 -> 6:0 is exactly +1, so no audit and no gap."""
    send(handler, battery(device_id, 0, seq=sn(5, 65535)), 0)
    send(handler, battery(device_id, 10, seq=sn(6, 0)), 10)
    assert [a.event_type for a in audits(memory_repo, device_id)] == [AuditEvent.NODE_ONBOARDED]
    assert memory_repo.missing_events(device_id=device_id) == []
    assert memory_repo.get_node_state(device_id).last_seq == sn(6, 0)


def test_reboot_is_info_reset_without_missing(handler, memory_repo, device_id):
    """A4: 3:65000 -> 4:0 is a reboot, not a gap of 535."""
    send(handler, battery(device_id, 0, seq=sn(3, 65000)), 0)
    send(handler, battery(device_id, 10, seq=sn(4, 0)), 10)
    (reset,) = audits(memory_repo, device_id, AuditEvent.SEQUENCE_RESET)
    assert reset.severity is Severity.INFO
    assert reset.details == {"previous_seq": sn(3, 65000), "received_seq": sn(4, 0), "reason": "reboot",
                             "previous_epoch": 3, "new_epoch": 4}
    assert audits(memory_repo, device_id, AuditEvent.SEQ_GAP) == []
    assert memory_repo.missing_events(device_id=device_id) == []
    assert memory_repo.get_node_state(device_id).last_seq == sn(4, 0)


def test_older_epoch_is_backward_reset(handler, memory_repo, device_id):
    """A4: 6:0 -> 5:9 resets the baseline (accepted limitation for late older-boot messages)."""
    send(handler, battery(device_id, 0, seq=sn(6, 0)), 0)
    send(handler, battery(device_id, 10, seq=sn(5, 9)), 10)
    (reset,) = audits(memory_repo, device_id, AuditEvent.SEQUENCE_RESET)
    assert reset.severity is Severity.INFO and reset.details["reason"] == "backward"
    assert "previous_epoch" not in reset.details
    assert memory_repo.get_node_state(device_id).last_seq == sn(5, 9)
    assert memory_repo.records(device_id=device_id)[-1].extra_data == {}  # no duplicate marker


def test_forward_jump_within_a_boot_is_warning_reset(handler, memory_repo, device_id):
    send(handler, battery(device_id, 0, seq=sn(5, 10)), 0)
    send(handler, battery(device_id, 10, seq=sn(5, 5000)), 10)
    (reset,) = audits(memory_repo, device_id, AuditEvent.SEQUENCE_RESET)
    assert reset.severity is Severity.WARNING and reset.details["reason"] == "forward_jump"
    assert memory_repo.missing_events(device_id=device_id) == []


def test_sequence_shared_across_message_types(handler, memory_repo, device_id):
    """seq_num is one counter per node (contract), not per type."""
    send(handler, battery(device_id, 0, seq=sn(2, 1)), 0)
    hb = {"device_id": device_id, "type": "heartbeat", "timestamp": ts(5), "seq_num": sn(2, 2)}
    send(handler, hb, 5)
    send(handler, battery(device_id, 10, seq=sn(2, 3)), 10)
    assert memory_repo.missing_events(device_id=device_id) == []


# --- US3: clock source (FR-012) and latency guards (answer A3) --------------------------------------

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


@pytest.mark.parametrize("msg_type,fields", [("battery", {"voltage": 3.7, "percentage": 60}), ("heartbeat", {})])
def test_no_gateway_time_means_no_latency(handler, memory_repo, device_id, msg_type, fields):
    """Answer A3: an unsynced receiving device fills no gw_received_at, so no latency is stored."""
    send(handler, {"device_id": device_id, "type": msg_type, "timestamp": ts(0), "seq_num": 1, **fields}, 0)
    (r,) = memory_repo.records(device_id=device_id)
    assert r.gw_received_at is None and r.latency_sec is None and r.location_age_sec is None


def test_gateway_clock_means_no_latency(handler, memory_repo, device_id):
    send(handler, {"device_id": device_id, "type": "heartbeat", "timestamp": ts(0), "seq_num": 1,
                   "gw_received_at": ts(0), "timestamp_source": "gateway"}, 0)
    (r,) = memory_repo.records(device_id=device_id)
    assert r.gw_received_at is not None and r.latency_sec is None


def test_replay_stored_once(handler, memory_repo, device_id):
    msg = battery(device_id, seq=5)
    send(handler, msg, 0)
    assert send(handler, msg, 30) is None  # dropped before any logic
    assert len(memory_repo.records(device_id=device_id)) == 1
    assert len(audits(memory_repo, device_id)) == 1  # only node_onboarded


def test_same_seq_and_time_on_two_nodes_both_stored(repo):
    """#47 review 2 (e2e 2026-11-26: f0000002 stored 17 heartbeats, not 21): fake nodes start at
    the same seq and share the round's timestamp, so A's and B's frames carry the same
    (type, timestamp, seq_num). The replay key includes device_id: B's frames are not replays,
    every heartbeat is stored and no seq_gap is raised. Both back ends."""
    h = Handler(repo)
    for rnd in range(4):
        for node in ("f0000001", "f0000002"):
            seq = 65566 + 5 * rnd
            for kind, extra, n in (("heartbeat", {}, 0), ("battery", {"voltage": 3.9, "percentage": 80}, 1)):
                p = {"device_id": node, "type": kind, "timestamp": ts(30 * rnd), "seq_num": seq + n, **extra}
                assert send(h, p, 30 * rnd) is not None, (node, kind, rnd)
    for node in ("f0000001", "f0000002"):
        beats = [r for r in repo.records(device_id=node) if r.msg_type == "heartbeat"]
        assert len(beats) == 4, node
        gaps = audits(repo, node, AuditEvent.SEQ_GAP)
        assert len(gaps) == 3, node   # seq 65568..65570 of each round are not sent here: 3 gaps, never a lost heartbeat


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


# --- Gateway hold and outage buffer (Yair's feature/gateway-hold, gateway-outbox; spec 005 FR-074) ---

def test_held_frames_arrive_late_in_order_without_alarm(memory_repo, device_id):
    """The Gateway holds frames until its clock is synced, then publishes them with their real
    receive time: they are stored, in order, latency from gw_received_at, no seq_gap."""
    handler = Handler(memory_repo)
    for i in range(5):                   # sent once a minute, all published at once 10 min later
        p = battery(device_id, sec=60 * i, seq=i + 1, gw_received_at=ts(60 * i + 2))
        handler.process(topic(p), json.dumps(p).encode(), at(600 + i))
    rows = memory_repo.records(device_id=device_id)
    assert [r.seq_num for r in rows] == [1, 2, 3, 4, 5]
    assert [r.latency_sec for r in rows] == [2.0] * 5          # mesh latency, not the hold time
    assert audits(memory_repo, device_id, AuditEvent.SEQ_GAP) == []
    assert audits(memory_repo, device_id, AuditEvent.SEQUENCE_RESET) == []


def test_burst_after_an_outage_and_a_lost_hold_is_only_info(memory_repo, device_id):
    """A burst after a broker outage arrives in order; a Gateway restart that lost held frames shows
    as one INFO seq_gap (skipped values), never as lost messages."""
    handler = Handler(memory_repo)
    for i, seq in enumerate([1, 2, 3, 7, 8]):              # 4-6 were lost with the Gateway's hold buffer
        p = battery(device_id, sec=60 * i, seq=seq)
        handler.process(topic(p), json.dumps(p).encode(), at(400))
    (gap,) = audits(memory_repo, device_id, AuditEvent.SEQ_GAP)
    assert gap.severity is Severity.INFO and gap.details["skipped_count"] == 3
    assert len(memory_repo.records(device_id=device_id)) == 5


# --- v0.2 DRAFT poll topics (SCRUM-56/57): stored in their own tables (more in test_polls.py) -----

def poll(gateway_id, poll_id=1, sec=0.0) -> dict:
    return {"device_id": gateway_id, "type": "poll", "timestamp": ts(sec), "poll_id": poll_id,
            "sent_ts": ts(sec), "interval_s": 20}


def poll_response(device_id, poll_id=1, sec=2.0, **extra) -> dict:
    p = {"device_id": device_id, "type": "poll_response", "timestamp": ts(sec), "poll_id": poll_id,
         "gw_received_at": ts(sec), "response_delay_ms": int(sec * 1000), "rssi": -98, "snr": 4.25}
    p.update(extra)
    return p


def test_v02_poll_and_answer_are_stored_but_neither_is_a_node(handler, memory_repo, device_id):
    gateway_id = f"gw-{device_id}"[:32]
    p = poll(gateway_id)
    assert send(handler, p, t=f"solaris/gateway/{gateway_id}/poll").poll.poll_id == 1
    assert send(handler, poll_response(device_id)).poll_response.poll_ref == memory_repo.polls()[0].id
    for d in (gateway_id, device_id):
        assert memory_repo.records(device_id=d) == []
        assert memory_repo.get_node_state(d) is None      # the Gateway's poll never onboards gw-...
        assert memory_repo.audit_entries(device_id=d) == []


def test_invalid_v02_answer_is_rejected_with_its_field(handler, memory_repo, device_id):
    send(handler, poll_response(device_id, response_delay_ms=-1))
    (rej,) = audits(memory_repo, device_id, AuditEvent.MESSAGE_REJECTED)
    assert [e["field"] for e in rej.details["errors"]] == ["response_delay_ms"]
    assert memory_repo.get_node_state(device_id) is None


def test_reserved_gateway_status_is_still_ignored(handler, memory_repo):
    assert handler.process("solaris/gateway/gw-01/status", b'{"x": 1}', at(1)) is None
    assert memory_repo.audit_entries() == []

