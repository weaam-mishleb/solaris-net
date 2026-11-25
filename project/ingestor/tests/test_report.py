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
