"""Unit tests for simulator/publish_fixture.py --loop (specs/003 T057, T074, T075)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SIM_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SIM_DIR))
sys.path.insert(0, str(SIM_DIR.parent))

import publish_fixture as pf  # noqa: E402
from ingestor.storage.base import AuditEvent  # noqa: E402
from ingestor.storage.memory import InMemoryTelemetryRepository  # noqa: E402
from ingestor.worker import Handler  # noqa: E402


def _args(*cli: str):
    return pf.build_parser().parse_args(["--loop", "--user", "u", "--password", "p", *cli])


def test_boot_epochs_persist_and_increment_across_runs(tmp_path, capsys):
    state = tmp_path / ".sim-state.json"
    sent: list[tuple[str, str, dict]] = []
    schema = pf.load_schema()

    rc = pf.run_loop(_args("--nodes", "2", "--count", "2", "--interval", "0", "--seed", "1"),
                     schema, send_fn=lambda d, t, p: sent.append((d, t, p)),
                     state_file=state, sleep_fn=lambda _: None)
    assert rc == 0
    out1 = capsys.readouterr().out
    assert "reboots" in out1 and "delayed" in out1
    # First run starts at epoch 0 -> seq_num 0..4 (tick 0: hb+bat+loc, tick 1: hb+bat)
    sim1 = [p["seq_num"] for d, _, p in sent if d == "sim-01"]
    assert sim1 == [0, 1, 2, 3, 4]

    sent.clear()
    pf.run_loop(_args("--nodes", "2", "--count", "2", "--interval", "0", "--seed", "1"),
                schema, send_fn=lambda d, t, p: sent.append((d, t, p)),
                state_file=state, sleep_fn=lambda _: None)
    capsys.readouterr()
    # Second run starts at epoch 1 (65536)
    sim1_run2 = [p["seq_num"] for d, _, p in sent if d == "sim-01"]
    assert sim1_run2[0] == 65536


def test_wrap_across_65535_advances_epoch_seamlessly():
    n = pf.SimNode("sim-01", 32.0, 35.0, epoch=5, seq=65534)
    s1, p1 = n.take_seq()
    s2, p2 = n.take_seq()
    s3, p3 = n.take_seq()
    s4, p4 = n.take_seq()
    assert (s1, p1) == (5 * 65536 + 65534, False)
    assert (s2, p2) == (5 * 65536 + 65535, True)   # protected before wrap
    assert (s3, p3) == (6 * 65536 + 0, True)       # protected after wrap (d == 1!)
    assert (s4, p4) == (6 * 65536 + 1, False)
    assert s3 - s2 == 1


def test_reboots_and_skips_match_ingestor_counts_exactly(tmp_path, capsys):
    state = tmp_path / ".sim-state.json"
    repo = InMemoryTelemetryRepository()
    handler = Handler(repo)
    schema = pf.load_schema()
    t0 = datetime(2026, 11, 25, 20, 0, tzinfo=timezone.utc)
    step = [0]

    def now_fn():
        step[0] += 1
        return t0 + timedelta(seconds=step[0])

    def deliver(_dev, topic, payload):
        handler.process(topic, json.dumps(payload).encode(), now_fn())

    rc = pf.run_loop(
        _args("--nodes", "5", "--count", "100", "--interval", "0", "--reboot-rate", "0.05",
              "--drop-rate", "0.1", "--gateway-clock-rate", "0.05", "--seed", "11"),
        schema, send_fn=deliver, state_file=state, sleep_fn=lambda _: None, now_fn=now_fn,
    )
    assert rc == 0
    lines = capsys.readouterr().out.strip().splitlines()[1:]
    for line in lines:
        dev, sent_s, skipped_s, reboots_s, delayed_s, *_ = line.split()
        reboots = repo.audit_entries(device_id=dev, event_type=AuditEvent.SEQUENCE_RESET)
        assert all(a.details["reason"] == "reboot" for a in reboots)
        assert len(reboots) == int(reboots_s)
        gaps = repo.missing_events(device_id=dev)
        assert sum(g.missing_count for g in gaps) == int(skipped_s)
        assert len(repo.records(device_id=dev)) == int(sent_s)
        assert int(delayed_s) == 0


def test_store_and_forward_holds_batches_in_order_and_preserves_gw_time(tmp_path, capsys):
    state = tmp_path / ".sim-state.json"
    schema = pf.load_schema()
    mono = [0.0]
    t0 = datetime(2026, 11, 25, 20, 0, tzinfo=timezone.utc)
    arrivals: list[tuple[float, str, dict]] = []

    def mono_fn():
        return mono[0]

    def sleep_fn(dt: float):
        mono[0] += max(dt, 10.0)

    def now_fn():
        return t0 + timedelta(seconds=mono[0])

    def deliver(dev, _topic, payload):
        arrivals.append((mono[0], dev, payload))

    rc = pf.run_loop(
        _args("--nodes", "2", "--forward-nodes", "1", "--forward-delay", "35",
              "--interval", "10", "--count", "6", "--seed", "5"),
        schema, send_fn=deliver, state_file=state, sleep_fn=sleep_fn, mono_fn=mono_fn, now_fn=now_fn,
    )
    assert rc == 0
    lines = {l.split()[0]: l.split() for l in capsys.readouterr().out.strip().splitlines()[1:]}
    assert int(lines["sim-01"][4]) == int(lines["sim-01"][1]) > 0   # delayed == sent for forwarded node
    assert int(lines["sim-02"][4]) == 0                             # non-forwarded node has delayed == 0
    sim1_times = [a[0] for a in arrivals if a[1] == "sim-01"]
    assert min(sim1_times) >= 30.0  # held until batch flush, not sent at t=0
    # Preserved original gw_received_at from t=0 on first held message
    first_gw = next(a[2]["gw_received_at"] for a in arrivals if a[1] == "sim-01")
    assert first_gw == "2026-11-25T20:00:00.000Z"
