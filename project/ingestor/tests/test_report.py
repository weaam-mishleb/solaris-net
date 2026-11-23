"""Report CLI (contracts/cli.md section 1) on the in-memory repository."""

from __future__ import annotations

import pytest

from ingestor import report
from ingestor.storage.base import AuditEntry, AuditEvent, IngestResult, MissingDataEvent, Severity, TelemetryRow
from ingestor.tests.conftest import at


@pytest.fixture
def filled(memory_repo):
    for sec, seq in ((0, 1), (10, 2), (20, 5)):
        memory_repo.save(IngestResult(record=TelemetryRow("sim-01", "battery", at(sec), at(sec), seq_num=seq,
                                                          voltage=3.7, percentage=60.0)))
    memory_repo.save(IngestResult(
        audits=[AuditEntry(AuditEvent.SEQUENCE_GAP, "sim-01", at(20), Severity.WARNING, {"missing_count": 2})],
        missing=MissingDataEvent("sim-01", at(20), 3, 5, 2)))
    memory_repo.save(IngestResult(record=TelemetryRow("sim-02", "heartbeat", at(5), at(5))))
    return memory_repo


def run(repo, capsys, *argv):
    code = report.main(list(argv), repo=repo)
    return code, capsys.readouterr().out


def test_delivery_table(filled, capsys):
    code, out = run(filled, capsys, "delivery", "--since", "2026-11-23T10:00Z", "--until", "2026-11-23T11:00")
    assert code == 0
    lines = out.strip().splitlines()
    assert lines[0].split() == ["device_id", "received", "missing", "uncountable", "pdr"]
    assert lines[1].split() == ["sim-01", "3", "2", "0", "0.6000"]
    assert lines[2].split() == ["sim-02", "0", "0", "1"]  # pdr undefined -> empty
    assert lines[3].split() == ["TOTAL", "3", "2", "1", "0.6000"]


def test_delivery_csv_and_device(filled, capsys):
    code, out = run(filled, capsys, "delivery", "--since", "2026-11-23T10:00:00Z", "--device", "sim-02",
                    "--format", "csv")
    assert code == 0
    assert out.splitlines() == ["device_id,received,missing,uncountable,pdr", "sim-02,0,0,1,", "TOTAL,0,0,1,"]


def test_audit_command(filled, capsys):
    code, out = run(filled, capsys, "audit", "--since", "2026-11-23T09:00Z", "--type", "sequence_gap",
                    "--format", "csv")
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "occurred_at,event_type,severity,device_id,details"
    assert lines[1].startswith("2026-11-23T10:00:20Z,sequence_gap,warning,sim-01,")
    assert '{""missing_count"":2' in lines[1]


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
