"""Report CLI (contracts/cli.md section 1) on the in-memory repository."""

from __future__ import annotations

import pytest

from ingestor import report
from ingestor.storage.base import AuditEntry, AuditEvent, IngestResult, MissingDataEvent, Severity, TelemetryRow
from ingestor.tests.conftest import at


def loc(dev, sec, seq, received=None):
    return IngestResult(record=TelemetryRow(dev, "location", at(sec), at(received if received is not None else sec),
                                            seq_num=seq, lat=32.1, lon=35.17))


@pytest.fixture
def filled(memory_repo):
    """Window 10:00-10:05 at 60 s: 5 cycles. sim-01 reports in cycles 0, 1 and 3 (twice in 3) and skips
    two seq values (an INFO seq_gap, not a loss); sim-02 has no LOCATION; sim-03's only frame was held
    by the Gateway and arrives after the window, in cycle 4 by its own timestamp."""
    for sec, seq in ((0, 1), (60, 2)):
        memory_repo.save(loc("sim-01", sec, seq))
    memory_repo.save(IngestResult(
        record=TelemetryRow("sim-01", "location", at(180), at(180), seq_num=5, lat=32.1, lon=35.17),
        audits=[AuditEntry(AuditEvent.SEQ_GAP, "sim-01", at(180), Severity.INFO, {"skipped_count": 2})],
        missing=MissingDataEvent("sim-01", at(180), 3, 5, 2)))
    memory_repo.save(loc("sim-01", 181, 6))
    memory_repo.save(IngestResult(record=TelemetryRow("sim-02", "heartbeat", at(5), at(5))))
    memory_repo.save(loc("sim-03", 240, 1, received=1200))
    return memory_repo


def run(repo, capsys, *argv):
    code = report.main(list(argv), repo=repo)
    return code, capsys.readouterr().out


HEADER = ["device_id", "location_msgs", "cycles_received", "cycles_expected", "reporting_rate", "received",
          "seq_skipped", "uncountable"]


def test_delivery_is_the_reporting_rate_not_a_pdr(filled, capsys):
    code, out = run(filled, capsys, "delivery", "--since", "2026-11-23T10:00Z", "--until", "2026-11-23T10:05",
                    "--interval-s", "60")
    assert code == 0
    lines = out.strip().splitlines()
    assert lines[0].split() == HEADER
    assert lines[1].split() == ["sim-01", "4", "3", "5", "0.6000", "4", "2", "0"]
    assert lines[2].split() == ["sim-02", "0", "0", "0", "0", "0", "1"]          # no LOCATION: rate empty
    assert lines[3].split() == ["sim-03", "1", "1", "1", "1.0000", "0", "0", "0"]  # late frame, its own cycle
    assert lines[4].split() == ["TOTAL", "5", "4", "6", "0.6667", "4", "2", "1"]
    note = out.lower()
    assert "Interval 60 s" in out and "link_report.py" in out and "not the radio pdr" in note
    assert "missing" not in note and "lost messages" in note and "pdr " not in lines[0]   # no loss wording in data


def test_delivery_interval_and_csv(filled, capsys):
    code, out = run(filled, capsys, "delivery", "--since", "2026-11-23T10:00Z", "--until", "2026-11-23T10:05",
                    "--device", "sim-01", "--interval-s", "120", "--format", "csv")
    assert code == 0
    assert out.splitlines() == [",".join(HEADER), "sim-01,4,2,3,0.6667,4,2,0", "TOTAL,4,2,3,0.6667,4,2,0"]


def test_audit_command(filled, capsys):
    code, out = run(filled, capsys, "audit", "--since", "2026-11-23T09:00Z", "--type", "seq_gap",
                    "--format", "csv")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "occurred_at,event_type,severity,device_id,details"
    assert lines[1].startswith("2026-11-23T10:03:00Z,seq_gap,info,sim-01,")
    assert '""skipped_count"":2' in lines[1] and '""seq_gap_id""' in lines[1]


def test_latency_command(memory_repo, capsys):
    for i, lat in enumerate([0.5, 1.0, 1.5, 2.0]):
        memory_repo.save(IngestResult(record=TelemetryRow("sim-01", "heartbeat", at(i), at(i), latency_sec=lat)))
    memory_repo.save(IngestResult(record=TelemetryRow("sim-02", "battery", at(9), at(9), voltage=3.7,
                                                      percentage=50.0, latency_sec=3.0)))
    code, out = run(memory_repo, capsys, "latency", "--since", "2026-11-23T10:00Z", "--format", "csv")
    assert code == 0
    assert out.splitlines() == [
        "device_id,count,mean_s,min_s,max_s,p50_s,p95_s",
        "sim-01,4,1.250,0.500,2.000,1.250,1.925",
        "sim-02,1,3.000,3.000,3.000,3.000,3.000",
        "ALL,5,1.600,0.500,3.000,1.500,2.800",
    ]


def test_stats_command(memory_repo, capsys):
    for i, v in enumerate([3.9, 3.8, 3.7]):
        memory_repo.save(IngestResult(record=TelemetryRow("sim-01", "battery", at(i), at(i), voltage=v,
                                                          percentage=50.0)))
    code, out = run(memory_repo, capsys, "stats", "--device", "sim-01", "--format", "csv")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "metric,count,mean,min,max,std,p50,p95,latest,scaled"
    assert lines[1] == "voltage,3,3.8000,3.7000,3.9000,0.0816,,,3.7000,0.0000"
    assert lines[2] == "latency,0,,,,,,,,"


@pytest.mark.parametrize("argv", [
    ["delivery"],                                   # --since missing
    ["delivery", "--since", "yesterday"],           # bad time
    ["audit", "--since", "2026-11-23T10:00Z", "--type", "nope"],
    ["stats"],                                      # --device missing
    ["unknown"],
])
def test_bad_arguments_exit_2(memory_repo, capsys, argv):
    assert report.main(argv, repo=memory_repo) == 2


def test_delivery_default_interval_is_the_field_test_s(filled, capsys):
    """Default --interval-s = LOCATION_INTERVAL_S (30 s, edge_demo): 10 cycles in 5 minutes."""
    from ingestor import config
    code, out = run(filled, capsys, "delivery", "--since", "2026-11-23T10:00Z", "--until", "2026-11-23T10:05",
                    "--device", "sim-01", "--format", "csv")
    assert config.LOCATION_INTERVAL_S == 30 and code == 0
    assert out.splitlines()[1].split(",")[:4] == ["sim-01", "4", "3", "10"]   # cycles 0, 2 and 6 of 10


def test_export_writes_all_csvs_and_per_node_summary(memory_repo, tmp_path, capsys):
    import json
    from ingestor.storage.base import SensorReading, TagSighting

    memory_repo.save(IngestResult(record=TelemetryRow("n1", "heartbeat", at(0), at(0), seq_num=1)))
    memory_repo.save(IngestResult(record=TelemetryRow("n1", "battery", at(10), at(10), seq_num=2, voltage=4.0, percentage=88.0)))
    memory_repo.save(IngestResult(record=TelemetryRow("n1", "location", at(20), at(20), seq_num=3, lat=32.1, lon=35.17)))
    memory_repo.save(IngestResult(
        record=TelemetryRow("n1", "sensors", at(30), at(30), seq_num=4),
        readings=[SensorReading("n1", at(30), at(30), sid, "temperature", "°C", 23.0, seq_num=4)
                  for sid in report.EDGE_DEMO_SENSOR_IDS],
    ))
    memory_repo.save(IngestResult(tag=TagSighting(
        tag_id="a1b20001", heard_by="n1", timestamp=at(35), received_at=at(35),
        lat=32.1, lon=35.17, accuracy_m=15.0, rssi=-62, via=["tag:a1b20001", "n1", "gateway"],
        seq_num=5, timestamp_source="node",
    )))
    memory_repo.save(IngestResult(audits=[
        AuditEntry(AuditEvent.NODE_OFFLINE, "n1", at(100), Severity.WARNING, {}),
        AuditEntry(AuditEvent.NODE_ONLINE, "n1", at(280), Severity.INFO, {}),
        AuditEntry(AuditEvent.MESSAGE_REJECTED, "n1", at(40), Severity.WARNING, {"reason": "bad"}),
    ]))

    code, out = run(memory_repo, capsys, "export", "--since", "2026-11-23T09:59Z",
                    "--until", "2026-11-23T10:10Z", "--out", str(tmp_path))
    assert code == 0 and "channels=20/20" in out
    for fname in ("positions.csv", "tag_sightings.csv", "sensor_readings.csv", "battery.csv",
                  "heartbeat.csv", "rejected.csv", "audit.csv", "summary.json", "summary.txt"):
        assert (tmp_path / fname).is_file(), fname
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    n1 = summary["nodes"]["n1"]
    assert n1["channels"] == "20/20"
    assert n1["unique_messages"] == 5
    assert len(n1["offline_periods"]) == 1 and n1["offline_periods"][0]["duration_s"] == 180.0
    assert summary["rejected_count"] == 1 and summary["unique_tags"] == ["a1b20001"]


# --- SCRUM-50: display names in the export -------------------------------------------------------

def _names_file(tmp_path, history, entries):
    import json
    p = tmp_path / "names.json"
    p.write_text(json.dumps({"version": 1, "next": {"tag": 3, "node": 2}, "entries": entries, "history": history}),
                 encoding="utf-8")
    return p


def _entry(kind, ident, name, source="auto", ignored=False):
    return {f"{kind}:{ident}": {"id": ident, "kind": kind, "name": name, "owner": None, "number": 1,
                                "source": source, "ignored": ignored, "since": "2026-11-23T10:00:00.000Z"}}


def _csv(path):
    import csv
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def test_export_puts_the_name_valid_at_each_row_next_to_the_id(memory_repo, tmp_path, capsys, monkeypatch):
    from ingestor.storage.base import SensorReading, TagSighting
    monkeypatch.delenv("SOLARIS_NAMES_FILE", raising=False)
    for sec in (0, 120, 240):
        memory_repo.save(IngestResult(record=TelemetryRow("n1", "location", at(sec), at(sec), seq_num=sec, lat=32.1, lon=35.17)))
        memory_repo.save(IngestResult(tag=TagSighting(tag_id="a1b20001", heard_by="n1", timestamp=at(sec), received_at=at(sec),
                                                      lat=32.1, lon=35.17, accuracy_m=15.0, rssi=-60, via=["n1"], seq_num=sec,
                                                      timestamp_source="node")))
    memory_repo.save(IngestResult(record=TelemetryRow("n1", "sensors", at(10), at(10), seq_num=1),
                                  readings=[SensorReading("n1", at(10), at(10), 1, "temperature", "°C", 21.0, seq_num=1)]))
    memory_repo.save(IngestResult(tag=TagSighting(tag_id="ffff0001", heard_by="n1", timestamp=at(30), received_at=at(30),
                                                  lat=32.1, lon=35.17, accuracy_m=15.0, rssi=-80, via=["n1"], seq_num=9,
                                                  timestamp_source="node")))
    names = _names_file(tmp_path, history=[
        # first named a moment after its first message arrived (the ensure runs on that message)
        {"ts": "2026-11-23T10:00:00.050Z", "kind": "node", "id": "n1", "name": "Node 1"},
        {"ts": "2026-11-23T10:01:00.000Z", "kind": "node", "id": "n1", "name": "North post"},
        {"ts": "2026-11-23T10:00:00.060Z", "kind": "tag", "id": "a1b20001", "name": "Tag 1"},
        {"ts": "2026-11-23T10:03:00.000Z", "kind": "tag", "id": "a1b20001", "name": "Weaam phone"},
        {"ts": "2026-11-23T10:00:30.010Z", "kind": "tag", "id": "ffff0001", "name": "Tag 2"},
    ], entries={**_entry("node", "n1", "North post", "manual"), **_entry("tag", "a1b20001", "Weaam phone", "manual"),
                **_entry("tag", "ffff0001", "Tag 2", ignored=True)})
    out = tmp_path / "out"
    code, txt = run(memory_repo, capsys, "export", "--since", "2026-11-23T09:59Z", "--until", "2026-11-23T10:10Z",
                    "--out", str(out), "--names", str(names))
    assert code == 0 and "n1 (North post):" in txt
    pos = _csv(out / "positions.csv")
    assert list(pos[0])[:4] == ["received_at", "timestamp", "device_id", "device_name"]
    assert [r["device_name"] for r in pos] == ["Node 1", "North post", "North post"]
    tags = [r for r in _csv(out / "tag_sightings.csv") if r["tag_id"] == "a1b20001"]
    assert list(tags[0])[:6] == ["received_at", "timestamp", "tag_id", "tag_name", "heard_by", "heard_by_name"]
    assert [(r["tag_name"], r["heard_by_name"]) for r in tags] == [
        ("Tag 1", "Node 1"), ("Tag 1", "North post"), ("Weaam phone", "North post")]
    sens = _csv(out / "sensor_readings.csv")
    assert (sens[0]["device_id"], sens[0]["device_name"], sens[0]["name"]) == ("n1", "Node 1", "temperature")
    # the ignored id keeps its rows in the export (hidden in the console only)
    assert [r["tag_name"] for r in _csv(out / "tag_sightings.csv") if r["tag_id"] == "ffff0001"] == ["Tag 2"]
    import json
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["nodes"]["n1"]["name"] == "North post"
    assert summary["tag_names"] == {"a1b20001": "Weaam phone", "ffff0001": "Tag 2"}
    assert summary["ignored"] == {"tags": ["ffff0001"], "nodes": []}


def test_export_names_after_a_reset_and_without_a_names_file(memory_repo, tmp_path, capsys, monkeypatch):
    for sec in (0, 300):
        memory_repo.save(IngestResult(record=TelemetryRow("n1", "heartbeat", at(sec), at(sec), seq_num=sec)))
    names = _names_file(tmp_path, history=[
        {"ts": "2026-11-23T10:00:00.010Z", "kind": "node", "id": "n1", "name": "Node 4"},
        {"ts": "2026-11-23T10:04:00.000Z", "kind": "node", "id": "n1", "name": None},          # reset numbering
        {"ts": "2026-11-23T10:05:00.020Z", "kind": "node", "id": "n1", "name": "Node 1"},      # renumbered
    ], entries=_entry("node", "n1", "Node 1"))
    monkeypatch.setenv("SOLARIS_NAMES_FILE", str(names))      # the default, as in the container
    code, _ = run(memory_repo, capsys, "export", "--since", "2026-11-23T09:59Z", "--until", "2026-11-23T10:10Z",
                  "--out", str(tmp_path / "a"))
    assert code == 0
    assert [r["device_name"] for r in _csv(tmp_path / "a" / "heartbeat.csv")] == ["Node 4", "Node 1"]
    # no file: empty name columns, the export itself is unchanged
    monkeypatch.setenv("SOLARIS_NAMES_FILE", str(tmp_path / "missing.json"))
    code, _ = run(memory_repo, capsys, "export", "--since", "2026-11-23T09:59Z", "--until", "2026-11-23T10:10Z",
                  "--out", str(tmp_path / "b"))
    assert code == 0 and [r["device_name"] for r in _csv(tmp_path / "b" / "heartbeat.csv")] == ["", ""]


def test_a_damaged_names_file_is_a_warning_not_a_failed_export(memory_repo, tmp_path, capsys):
    memory_repo.save(IngestResult(record=TelemetryRow("n1", "heartbeat", at(0), at(0), seq_num=1)))
    bad = tmp_path / "names.json"
    bad.write_text("{not json", encoding="utf-8")
    code = report.main(["export", "--since", "2026-11-23T09:59Z", "--until", "2026-11-23T10:10Z",
                        "--out", str(tmp_path / "o"), "--names", str(bad)], repo=memory_repo)
    assert code == 0 and "names file" in capsys.readouterr().err


def test_the_tags_and_sensors_commands_keep_their_columns():
    assert report.TAG_HEADER[:4] == ["received_at", "timestamp", "tag_id", "heard_by"]
    assert report.SENSOR_HEADER[:4] == ["received_at", "timestamp", "device_id", "sensor_id"]
