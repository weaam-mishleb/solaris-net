"""Node sensor readings (contract v0.1 section 3.6; specs/005 US11, FR-082, FR-083).

Repository behaviour runs on both back ends (``repo``). The pipeline tests need the contract
change (branch contract/mqtt-v0.1-sensors): they skip while the shared validator does not know the
``sensors`` type (FR-087), so this file is correct before and after the merge.
"""

from __future__ import annotations

import csv
import io
import json

import pytest

from ingestor import report
from ingestor.storage.base import IngestResult, SensorReading, StorageError, TelemetryRow
from ingestor.tests.conftest import at
from ingestor.worker import Handler   # also puts contracts/ on sys.path
from validate_examples import V01_TYPES   # noqa: E402  the shared contract validator

needs_contract = pytest.mark.skipif("sensors" not in V01_TYPES,
                                    reason="needs contract section 3.6 (branch contract/mqtt-v0.1-sensors)")


def reading(dev, sid, name, unit, value, sec=0.0, seq=1):
    return SensorReading(device_id=dev, timestamp=at(sec), received_at=at(sec + 1), sensor_id=sid, name=name,
                         unit=unit, value=value, seq_num=seq)


def message(dev, sec, seq, readings):
    rec = TelemetryRow(dev, "sensors", at(sec), at(sec + 1), seq_num=seq)
    return IngestResult(record=rec, readings=readings)


# =================================================================================================
# Repository (both back ends)
# =================================================================================================

def test_readings_round_trip_with_null(repo, device_id):
    repo.save(message(device_id, 0, 1, [reading(device_id, 1, "temperature", "°C", 23.41),
                                        reading(device_id, 26, "tilt", "deg", None)]))
    rows = repo.sensor_readings(device_id=device_id)
    assert [(r.sensor_id, r.name, r.unit, r.value) for r in rows] == [(1, "temperature", "°C", 23.41), (26, "tilt", "deg", None)]
    assert rows[0].timestamp == at(0) and rows[0].received_at == at(1) and rows[0].seq_num == 1 and rows[0].id


def test_latest_per_node_and_sensor(repo, device_id):
    other = device_id + "b"
    for sec, seq, t in ((0, 1, 20.0), (30, 2, 21.0), (60, 3, 22.0)):
        repo.save(message(device_id, sec, seq, [reading(device_id, 1, "temperature", "°C", t, sec, seq),
                                                reading(device_id, 2, "humidity", "%RH", 50 + sec / 30, sec, seq)]))
    repo.save(message(other, 10, 1, [reading(other, 1, "temperature", "°C", 30.0, 10)]))
    latest = repo.sensor_readings(latest=True, since=at(-1))
    mine = [(r.device_id, r.sensor_id, r.value) for r in latest if r.device_id in (device_id, other)]
    assert mine == [(device_id, 1, 22.0), (device_id, 2, 52.0), (other, 1, 30.0)]
    assert len(repo.sensor_readings(device_id=device_id, since=at(29), until=at(40))) == 2   # window on received_at


def test_a_replayed_message_stores_its_readings_once(repo, device_id):
    m = message(device_id, 0, 1, [reading(device_id, 1, "temperature", "°C", 23.4)])
    repo.save(m)
    repo.save(m)
    assert len(repo.sensor_readings(device_id=device_id)) == 1


def test_readings_need_their_record(repo, device_id):
    with pytest.raises(StorageError):
        repo.save(IngestResult(readings=[reading(device_id, 1, "temperature", "°C", 1.0)]))


# =================================================================================================
# Pipeline and report (in-memory repository; need the contract change)
# =================================================================================================

EDGE_DEMO = [(1, "temperature", "°C", 23.41), (2, "humidity", "%RH", 48.2), (3, "pressure", "hPa", 1009.87),
             (10, "voltage", "V", 3.912), (26, "tilt", "deg", None)]


def ts(sec):
    return at(sec).strftime("%Y-%m-%dT%H:%M:%SZ")


def send(handler, dev, sec, seq, rows=EDGE_DEMO, **extra):
    p = {"device_id": dev, "type": "sensors", "timestamp": ts(sec), "seq_num": seq,
         "readings": [{"sensor_id": s, "name": n, "unit": u, "value": v} for s, n, u, v in rows], **extra}
    return handler.process(f"solaris/nodes/{dev}/sensors", json.dumps(p).encode(), at(sec + 1))


@needs_contract
def test_message_stores_one_row_per_reading(memory_repo, device_id):
    h = Handler(memory_repo)
    send(h, device_id, 0, 10)
    rows = memory_repo.sensor_readings(device_id=device_id)
    assert [(r.sensor_id, r.name, r.value) for r in rows] == [(s, n, v) for s, n, _, v in EDGE_DEMO]
    assert rows[-1].value is None                                         # failed read stays null
    [rec] = memory_repo.records(device_id=device_id)
    assert rec.msg_type == "sensors" and "readings" not in rec.extra_data   # readings live in their own table
    assert memory_repo.get_node_state(device_id).last_seq == 10           # the frame's seq_num feeds the sequence


@needs_contract
@needs_contract
def test_the_samples_of_one_frame_are_readings_not_duplicates(repo, device_id):
    """SENSOR_BATCH (PR #67, OQ-14): one message per sample, oldest first, all with the frame's seq_num."""
    def one(handler, sec, seq, value):
        return send(handler, device_id, sec, seq, rows=[(1, "temperature", "°C", value)])

    h = Handler(repo)
    for sec, value in ((0, 25.1), (60, 25.2), (120, 25.3)):
        assert one(h, sec, 7, value) is not None
    assert one(h, 120, 7, 25.3) is None             # the retained one, re-delivered: skipped
    one(Handler(repo), 180, 8, 25.4)                # the next frame, after a restart
    one(h, 90, 7, 25.0)                             # frame 7 again, after frame 8: late
    rows = {r.timestamp: r for r in repo.records(device_id=device_id)}
    marks = [rows[at(sec)].extra_data.get("_ingest") for sec in (0, 60, 120, 180, 90)]
    assert marks == [None, {"frame_repeat": True}, {"frame_repeat": True}, None, {"duplicate": True}]
    assert [rows[at(s)].is_duplicate for s in (60, 90)] == [False, True]
    assert [r.value for r in repo.sensor_readings(device_id=device_id)].count(25.2) == 1
    (d,) = repo.delivery_counts(at(0), at(1000), device_id=device_id)
    assert (d.received, d.missing) == (2, 0)                     # frames, not samples
    assert repo.missing_events(device_id=device_id) == []


@needs_contract
def test_only_sensors_messages_share_a_frame(memory_repo, device_id):
    h = Handler(memory_repo)
    for sec in (0, 10):
        p = {"device_id": device_id, "type": "heartbeat", "timestamp": ts(sec), "seq_num": 7}
        h.process(f"solaris/nodes/{device_id}/heartbeat", json.dumps(p).encode(), at(sec + 1))
    assert memory_repo.records(device_id=device_id)[-1].extra_data["_ingest"] == {"duplicate": True}


def test_invalid_sensors_message_is_rejected(memory_repo, device_id):
    h = Handler(memory_repo)
    send(h, device_id, 0, 1, rows=[(1, "temperature", "°F", 74.0)])        # not the registry unit
    assert memory_repo.sensor_readings(device_id=device_id) == []
    [a] = [a for a in memory_repo.audit_entries(device_id=device_id) if a.event_type.value == "message_rejected"]
    assert "unit" in json.dumps(a.details)


@needs_contract
def test_report_sensors_latest_csv(memory_repo, device_id, capsys):
    h = Handler(memory_repo)
    send(h, device_id, 0, 1)
    send(h, device_id, 30, 2, rows=[(1, "temperature", "°C", 24.0)])      # a frame may carry a subset
    assert report.main(["sensors", "--since", "2026-11-23T09:00Z", "--device", device_id, "--latest",
                        "--format", "csv"], repo=memory_repo) == 0
    rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
    assert [(r["sensor_id"], r["name"], r["value"], r["unit"]) for r in rows] == [
        ("1", "temperature", "24", "°C"), ("2", "humidity", "48.2", "%RH"), ("3", "pressure", "1009.87", "hPa"),
        ("10", "voltage", "3.912", "V"), ("26", "tilt", "", "deg")]
