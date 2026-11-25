"""Tag sightings (contract v0.1 section 3.5; spec 005 US0, FR-043 to FR-045).

Repository behaviour runs on both back ends (``repo``); the pipeline and the report on the
in-memory repository.
"""

from __future__ import annotations

import json
import uuid

import pytest

from ingestor import report
from ingestor.storage.base import AuditEvent, IngestResult, StorageError, TagReplayKey, TagSighting
from ingestor.tests.conftest import at
from ingestor.worker import Handler


def tag_id() -> str:
    return uuid.uuid4().hex[:8]


def sighting(tid, node, sec=0.0, seq=1, **kw) -> TagSighting:
    values = dict(tag_id=tid, timestamp=at(sec), received_at=at(sec + 2), heard_by=node, lat=32.1, lon=35.1,
                  accuracy_m=15.0, rssi=-70, via=(f"tag:{tid}", node, "gateway"), seq_num=seq, hops=1)
    values.update(kw)
    return TagSighting(**values)


# =================================================================================================
# Repository (both back ends)
# =================================================================================================

def test_tag_round_trip(repo, device_id):
    tid = tag_id()
    repo.save(IngestResult(tag=sighting(tid, device_id, gw_received_at=at(1), extra_data={"x": 1})))
    [got] = repo.tag_sightings(tag_id=tid)
    assert got.via == (f"tag:{tid}", device_id, "gateway")
    assert got.path == f"tag:{tid} › {device_id} › gateway"
    assert got.timestamp == at(0) and got.gw_received_at == at(1) and got.received_at == at(2)
    assert (got.rssi, got.hops, got.accuracy_m, got.seq_num, got.frame_repeat) == (-70, 1, 15.0, 1, False)
    assert got.extra_data == {"x": 1}


def test_tag_replay_stored_once(repo, device_id):
    tid = tag_id()
    s = sighting(tid, device_id)
    repo.save(IngestResult(tag=s))
    assert repo.is_tag_replay(TagReplayKey(tid, device_id, at(0), 1))
    repo.save(IngestResult(tag=s))
    assert len(repo.tag_sightings(tag_id=tid)) == 1
    # the same tag heard by another node, or in another frame, is a new sighting
    repo.save(IngestResult(tag=sighting(tid, device_id + "b")))
    repo.save(IngestResult(tag=sighting(tid, device_id, seq=2)))
    assert len(repo.tag_sightings(tag_id=tid)) == 3


def test_tag_filters_window_and_latest(repo, device_id):
    a, b = tag_id(), tag_id()
    other = device_id + "x"
    repo.save(IngestResult(tag=sighting(a, device_id, sec=0, seq=1)))
    repo.save(IngestResult(tag=sighting(b, device_id, sec=0, seq=1, frame_repeat=True)))
    repo.save(IngestResult(tag=sighting(a, other, sec=60, seq=7)))
    assert [t.heard_by for t in repo.tag_sightings(tag_id=a)] == [device_id, other]
    assert [t.tag_id for t in repo.tag_sightings(heard_by=device_id)] == [a, b]
    assert [t.tag_id for t in repo.tag_sightings(since=at(30), until=at(90), heard_by=other)] == [a]
    latest = {t.tag_id: t.heard_by for t in repo.tag_sightings(heard_by=None, latest=True) if t.tag_id in (a, b)}
    assert latest == {a: other, b: device_id}


def test_tag_frame_counts_once_for_delivery(repo, device_id):
    for i in range(5):  # one TAG_REPORT frame, 5 tags: the first counts, the rest are repeats
        repo.save(IngestResult(tag=sighting(tag_id(), device_id, seq=10, frame_repeat=i > 0)))
    [d] = repo.delivery_counts(at(-10), at(100), device_id=device_id)
    assert (d.received, d.missing) == (1, 0)


def test_tag_with_bad_id_refused(repo, device_id):
    with pytest.raises(StorageError):
        repo.save(IngestResult(tag=sighting("0000A1B2", device_id)))
    assert repo.tag_sightings(heard_by=device_id) == []


def test_tag_timestamp_source_and_bad_source(repo, device_id):
    a, b = tag_id(), tag_id()
    repo.save(IngestResult(tag=sighting(a, device_id, seq=1, timestamp_source="gateway")))
    repo.save(IngestResult(tag=sighting(b, device_id, seq=2, timestamp_source="node")))
    got = {t.tag_id: t.timestamp_source for t in repo.tag_sightings(heard_by=device_id)}
    assert got == {a: "gateway", b: "node"}
    with pytest.raises(StorageError):
        repo.save(IngestResult(tag=sighting(tag_id(), device_id, seq=3, timestamp_source="ntp")))


# =================================================================================================
# Pipeline
# =================================================================================================

def ts(sec: float) -> str:
    return at(sec).strftime("%Y-%m-%dT%H:%M:%SZ")


def tag_msg(tid, node, sec=0, seq=1, **extra) -> dict:
    p = {"tag_id": tid, "type": "location", "timestamp": ts(sec), "lat": 32.1, "lon": 35.1, "accuracy_m": 15,
         "heard_by": node, "rssi": -70, "via": [f"tag:{tid}", node, "gateway"], "hops": 1, "seq_num": seq}
    p.update(extra)
    return p


def send(handler, payload, sec=0.0, topic=None):
    t = topic or f"solaris/tags/{payload['tag_id']}/location"
    return handler.process(t, json.dumps(payload).encode(), at(sec + 1))


@pytest.fixture
def handler(memory_repo):
    return Handler(memory_repo)


def test_frame_of_17_tags_counts_once(handler, memory_repo, device_id):
    tags = [tag_id() for _ in range(17)]
    for t in tags:
        send(handler, tag_msg(t, device_id, seq=100))
    rows = memory_repo.tag_sightings(heard_by=device_id)
    assert len(rows) == 17
    assert [r.frame_repeat for r in rows] == [False] + [True] * 16
    events = [a.event_type for a in memory_repo.audit_entries(device_id=device_id)]
    assert events == [AuditEvent.NODE_ONBOARDED]  # no gap, reset or other warning from the repeats
    assert memory_repo.get_node_state(device_id).last_seq == 100
    [d] = memory_repo.delivery_counts(at(-10), at(100), device_id=device_id)
    assert (d.received, d.missing) == (1, 0)


def test_tag_frame_after_gap_gives_one_gap(handler, memory_repo, device_id):
    send(handler, tag_msg(tag_id(), device_id, sec=0, seq=100))
    for _ in range(3):
        send(handler, tag_msg(tag_id(), device_id, sec=60, seq=103))
    gaps = memory_repo.audit_entries(device_id=device_id, event_type=AuditEvent.SEQ_GAP)
    assert len(gaps) == 1 and gaps[0].details["skipped_count"] == 2
    [d] = memory_repo.delivery_counts(at(-10), at(200), device_id=device_id)
    assert (d.received, d.missing) == (2, 2)


def test_tag_frames_and_node_messages_share_one_sequence(handler, memory_repo, device_id):
    battery = {"device_id": device_id, "type": "battery", "timestamp": ts(0), "voltage": 3.7, "percentage": 60,
               "seq_num": 1}
    handler.process(f"solaris/nodes/{device_id}/battery", json.dumps(battery).encode(), at(1))
    send(handler, tag_msg(tag_id(), device_id, sec=10, seq=2))
    send(handler, tag_msg(tag_id(), device_id, sec=10, seq=2))
    battery.update(timestamp=ts(20), seq_num=3)
    handler.process(f"solaris/nodes/{device_id}/battery", json.dumps(battery).encode(), at(21))
    assert memory_repo.audit_entries(device_id=device_id, event_type=AuditEvent.SEQ_GAP) == []
    [d] = memory_repo.delivery_counts(at(-10), at(100), device_id=device_id)
    assert (d.received, d.missing) == (3, 0)


def test_one_frame_counts_once_per_heard_by(handler, memory_repo, device_id):
    """Contract §3.5: a TAG_REPORT's seq_num counts once for each node that heard the tags."""
    other = device_id + "b"
    tags = [tag_id() for _ in range(3)]
    for t in tags:                       # both nodes heard the same three tags in their own frame
        send(handler, tag_msg(t, device_id, seq=7))
        send(handler, tag_msg(t, other, seq=7))
    counts = {d.device_id: (d.received, d.missing) for d in memory_repo.delivery_counts(at(-10), at(100))
              if d.device_id in (device_id, other)}
    assert counts == {device_id: (1, 0), other: (1, 0)}
    assert memory_repo.audit_entries(event_type=AuditEvent.SEQ_GAP, device_id=device_id) == []


def test_invalid_tag_message_rejected(handler, memory_repo, device_id):
    tid = tag_id()
    msg = tag_msg(tid, device_id)
    send(handler, msg, topic=f"solaris/tags/{tag_id()}/location")  # tag_id differs from the topic
    rejected = memory_repo.audit_entries(event_type=AuditEvent.MESSAGE_REJECTED, device_id=device_id)
    assert len(rejected) == 1 and rejected[0].details["errors"][0]["field"] == "tag_id"
    assert memory_repo.tag_sightings(heard_by=device_id) == []
    assert memory_repo.get_node_state(device_id) is None


def test_retained_redelivery_stored_once(handler, memory_repo, device_id):
    msg = tag_msg(tag_id(), device_id, seq=5)
    send(handler, msg)
    assert send(handler, msg, sec=30) is None  # reconnect: the broker re-sends the retained message
    assert len(memory_repo.tag_sightings(heard_by=device_id)) == 1


def test_unknown_tag_fields_kept(handler, memory_repo, device_id):
    send(handler, tag_msg(tag_id(), device_id, battery_pct=80))
    [row] = memory_repo.tag_sightings(heard_by=device_id)
    assert row.extra_data == {"battery_pct": 80}


def test_tag_timestamp_source_audits_hearing_node_clock(handler, memory_repo, device_id):
    """Contract #24 review: timestamp_source on tags tracks the hearing node's clock state."""
    send(handler, tag_msg(tag_id(), device_id, sec=0, seq=1, timestamp_source="gateway"))
    send(handler, tag_msg(tag_id(), device_id, sec=30, seq=2, timestamp_source="gateway"))
    send(handler, tag_msg(tag_id(), device_id, sec=60, seq=3))  # absent means "node"
    rows = memory_repo.tag_sightings(heard_by=device_id)
    assert [r.timestamp_source for r in rows] == ["gateway", "gateway", None]
    assert all("timestamp_source" not in r.extra_data for r in rows)
    events = [a.event_type for a in memory_repo.audit_entries(device_id=device_id)]
    assert events == [AuditEvent.NODE_ONBOARDED, AuditEvent.CLOCK_UNSYNCHRONIZED, AuditEvent.CLOCK_RESYNCHRONIZED]


def test_older_sighting_arriving_later_stored_but_latest_keeps_newest(handler, memory_repo, device_id, capsys):
    """Older sighting arriving later (published with retain=false): stored in history, --latest keeps newest."""
    tid = "00000001"  # iBeacon major 0 << 16 | minor 1
    other = device_id + "b"
    send(handler, tag_msg(tid, device_id, sec=30, seq=10), sec=31)      # newer sighting arrives first
    send(handler, tag_msg(tid, other, sec=10, seq=20), sec=35)          # older sighting arrives later (retain=false)
    all_rows = memory_repo.tag_sightings(tag_id=tid)
    assert [r.heard_by for r in all_rows] == [device_id, other]
    [latest] = memory_repo.tag_sightings(tag_id=tid, latest=True)
    assert latest.heard_by == device_id and latest.timestamp == at(30)
    code = report.main(["tags", "--since", "2026-11-23T09:00Z", "--until", "2026-11-23T11:00Z",
                        "--tag", tid, "--latest", "--format", "csv"], repo=memory_repo)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0 and len(lines) == 2 and lines[1].split(",")[3] == device_id


# =================================================================================================
# Report
# =================================================================================================

def test_report_tags_csv_and_latest(handler, memory_repo, device_id, capsys):
    a = "0000a1b2"
    send(handler, tag_msg(a, device_id, sec=0, seq=1))
    send(handler, tag_msg(a, device_id + "b", sec=30, seq=1, rssi=-60))
    code = report.main(["tags", "--since", "2026-11-23T09:00Z", "--until", "2026-11-23T11:00Z", "--tag", a,
                        "--format", "csv"], repo=memory_repo)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines[0] == ",".join(report.TAG_HEADER)
    assert len(lines) == 3
    assert lines[1].split(",")[2:4] == [a, device_id]
    assert f"tag:{a} › {device_id} › gateway" in lines[1]

    code = report.main(["tags", "--since", "2026-11-23T09:00Z", "--until", "2026-11-23T11:00Z", "--tag", a,
                        "--latest", "--format", "csv"], repo=memory_repo)
    lines = capsys.readouterr().out.splitlines()
    assert code == 0 and len(lines) == 2
    assert lines[1].split(",")[3] == device_id + "b"
