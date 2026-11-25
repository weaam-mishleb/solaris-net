"""Live KPI publisher (ingestor/kpi.py; spec 005 US1, FR-005, FR-036, SC-002, contracts/kpi-topic.md).

The delivery KPI is the reporting rate at HQ (LOCATION cycles received / expected), never a ratio
from seq_num gaps (contract #29); the official field-test PDR is tools/kpi/link_report.py.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from datetime import timedelta
from pathlib import Path

import pytest
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode

from ingestor import config, kpi, report
from ingestor.storage.base import AuditEntry, AuditEvent, IngestResult, MissingDataEvent, Severity, TelemetryRow
from ingestor.tests.conftest import at

KPI_TOPIC_MD = Path(__file__).resolve().parents[2] / "specs" / "005-ha-dashboard-telemetry" / "contracts" / "kpi-topic.md"
NOW = at(3600)                     # window 10:00-11:00, 60 cycles of 60 s


def loc(dev, sec, seq, latency=None, gw_delay=None):
    """gw_delay: the Gateway heard the frame 1 s after it was sent and held it gw_delay s before HQ got it."""
    gw = at(sec + 1) if gw_delay is not None else None
    received = at(sec + 1 + (gw_delay or 0) + (1 if gw_delay else 0))
    return IngestResult(record=TelemetryRow(dev, "location", at(sec), received, seq_num=seq, lat=32.1, lon=35.17,
                                            latency_sec=latency, gw_received_at=gw))


def csv_row(text: str, first: str) -> dict:
    rows = list(csv.DictReader(io.StringIO(text)))
    return next(r for r in rows if r[next(iter(r))] == first)


def run_report(repo, capsys, *argv) -> str:
    assert report.main(list(argv), repo=repo) == 0
    return capsys.readouterr().out


@pytest.fixture
def seeded(memory_repo):
    # n1: a LOCATION every cycle, but seq_num skips values twice (gaps are not losses)
    seq = 1
    for i in range(60):
        memory_repo.save(loc("n1", 60 * i + 5, seq, latency=1.0 + i % 5))
        seq += 3 if i in (10, 20) else 1
    memory_repo.save(IngestResult(audits=[AuditEntry(AuditEvent.SEQ_GAP, "n1", at(605), Severity.INFO, {})],
                                  missing=MissingDataEvent("n1", at(605), 12, 14, 2)))
    memory_repo.save(IngestResult(audits=[AuditEntry(AuditEvent.SEQ_GAP, "n1", at(1205), Severity.INFO, {})],
                                  missing=MissingDataEvent("n1", at(1205), 24, 26, 2)))
    # n2: starts at 10:30, reports every other cycle; two frames held 2 min by the Gateway
    for k, i in enumerate(range(30, 60, 2)):
        memory_repo.save(loc("n2", 60 * i + 7, k + 1, latency=3.0, gw_delay=120 if k < 2 else None))
    return memory_repo


def test_payload_equals_the_reports_for_the_same_window(seeded, capsys):
    p = kpi.build_payload(seeded, NOW, window_min=60, interval_s=60, late_threshold_s=90)
    since, until = "2026-11-23T10:00:00Z", "2026-11-23T11:00:00Z"
    tot = csv_row(run_report(seeded, capsys, "delivery", "--since", since, "--until", until, "--interval-s", "60",
                             "--format", "csv"), "TOTAL")
    assert (p["cycles_received"], p["cycles_expected"]) == (int(tot["cycles_received"]), int(tot["cycles_expected"]))
    assert p["reporting_rate_pct"] == round(float(tot["reporting_rate"]) * 100, 2)
    assert p["seq_gap_skipped"] == int(tot["seq_skipped"]) == 4
    lat = csv_row(run_report(seeded, capsys, "latency", "--since", since, "--until", until, "--format", "csv"), "ALL")
    assert (p["latency_p50_s"], p["latency_p95_s"]) == (float(lat["p50_s"]), float(lat["p95_s"]))
    assert p["latency_samples"] == int(lat["count"])
    # n1 60/60 (gaps are not losses), n2 15/30: 75/90
    assert (p["cycles_received"], p["cycles_expected"], p["reporting_rate_pct"]) == (75, 90, 83.33)
    assert p["store_forward_count"] == 2          # the two held frames arrived 121 s after gw_received_at
    assert (p["window_start"], p["window_end"], p["published_at"]) == (since, until, until)


def test_seq_gaps_alone_never_lower_the_rate(memory_repo):
    for i in range(60):
        memory_repo.save(loc("n1", 60 * i + 5, 1 + 10 * i))       # every cycle, seq jumps by 10 each time
    p = kpi.build_payload(memory_repo, NOW, window_min=60, interval_s=60)
    assert p["reporting_rate_pct"] == 100.0 and (p["cycles_received"], p["cycles_expected"]) == (60, 60)


def test_empty_window_gives_nulls(memory_repo):
    p = kpi.build_payload(memory_repo, NOW + timedelta(days=30))
    assert p["reporting_rate_pct"] is None and p["latency_p50_s"] is None and p["latency_p95_s"] is None
    assert (p["cycles_received"], p["cycles_expected"], p["seq_gap_skipped"], p["latency_samples"],
            p["store_forward_count"]) == (0, 0, 0, 0, 0)


def test_payload_follows_the_contract_field_table(seeded):
    if not KPI_TOPIC_MD.is_file():   # the container image ships ingestor/ only; the host run checks it
        pytest.skip("specs/ not available (container image)")
    text = KPI_TOPIC_MD.read_text(encoding="utf-8")
    table = text[text.index("| Field | Type | Required | Meaning |"):]
    fields = set()
    for cell in re.findall(r"^\| ([^|]+) \|", table, re.M)[1:]:
        fields |= set(re.findall(r"`([a-z0-9_]+)`", cell))
    p = kpi.build_payload(seeded, NOW)
    assert set(p) == fields, set(p) ^ fields
    assert p["kpi_version"] == "1"
    for k in ("cycles_received", "cycles_expected", "seq_gap_skipped", "latency_samples", "store_forward_count"):
        assert isinstance(p[k], int) and p[k] >= 0
    assert 0 <= p["reporting_rate_pct"] <= 100
    assert "delivery_ratio_pct" not in p and "missing" not in p


@pytest.mark.parametrize("period, ok", [(60, True), (61, False), (0, False)])
def test_period_above_60_is_refused(period, ok):
    assert (kpi.check_period(period) is None) is ok


class FakeClient:
    def __init__(self, code):
        self.code, self.on_publish, self.sent = code, None, []

    def publish(self, topic, payload, qos, retain):
        self.sent.append((topic, payload, qos, retain))
        info = type("Info", (), {"mid": len(self.sent)})()
        self.on_publish(self, None, info.mid, ReasonCode(PacketTypes.PUBACK, identifier=self.code), None)
        return info


def test_heartbeat_only_after_a_successful_puback(tmp_path, caplog):
    beat = tmp_path / "kpi-alive"
    denied = kpi.Publisher(FakeClient(0x87), heartbeat=beat, timeout_s=1)
    with caplog.at_level(logging.ERROR, logger="solaris.kpi"):
        assert denied.publish({"reporting_rate_pct": 1}) is False
    assert not beat.exists() and "refused by the broker" in caplog.text
    ok_client = FakeClient(0x00)
    ok = kpi.Publisher(ok_client, heartbeat=beat, timeout_s=1)
    payload = {"reporting_rate_pct": 99.0, "cycles_received": 1, "cycles_expected": 1, "latency_p50_s": None,
               "latency_p95_s": None, "store_forward_count": 0}
    assert ok.publish(payload) is True and beat.exists()
    topic, _, qos, retain = ok_client.sent[0]
    assert (topic, qos, retain) == (config.KPI_TOPIC, 1, True) and config.KPI_TOPIC == "solaris/data/network/stats"


def test_no_puback_within_the_timeout_is_a_failure(tmp_path):
    class Silent(FakeClient):
        def publish(self, topic, payload, qos, retain):
            return type("Info", (), {"mid": 1})()
    beat = tmp_path / "kpi-alive"
    assert kpi.Publisher(Silent(0), heartbeat=beat, timeout_s=0.05).publish({}) is False and not beat.exists()
