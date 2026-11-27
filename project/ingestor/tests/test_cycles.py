"""LOCATION report cycles (spec 005 FR-071, FR-074; ingestor/analytics/cycles.py)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from ingestor.analytics.cycles import location_cycles, totals
from ingestor.storage.base import TelemetryRow
from ingestor.tests.conftest import at

SINCE, UNTIL = at(0), at(600)        # 10 cycles of 60 s


def row(dev, sec, received=None, msg_type="location"):
    return TelemetryRow(dev, msg_type, at(sec), at(received if received is not None else sec), lat=32.1, lon=35.17)


def by_dev(rows, interval=60):
    return {c.device_id: c for c in location_cycles(rows, SINCE, UNTIL, interval)}


def test_one_per_cycle_is_full_rate():
    c = by_dev([row("n1", 60 * i + 5) for i in range(10)])["n1"]
    assert (c.location_msgs, c.cycles_received, c.cycles_expected, c.rate) == (10, 10, 10, 1.0)


def test_repeats_in_one_cycle_count_once_and_gaps_lower_the_rate():
    c = by_dev([row("n1", 0), row("n1", 30), row("n1", 59), row("n1", 300)])["n1"]
    assert (c.location_msgs, c.cycles_received, c.cycles_expected) == (4, 2, 10) and c.rate == pytest.approx(0.2)


def test_expected_cycles_start_at_the_node_s_first_location():
    c = by_dev([row("late-starter", 420), row("late-starter", 480), row("late-starter", 540)])["late-starter"]
    assert (c.cycles_received, c.cycles_expected, c.rate) == (3, 3, 1.0)


def test_burst_after_an_outage_lands_in_its_own_cycles():
    # the Gateway's outage buffer: 5 frames sent once a minute, all published together at 10:09
    burst = [row("n1", 60 * i + 1, received=540) for i in range(5)] + [row("n1", 60 * i + 1) for i in range(5, 10)]
    c = by_dev(burst)["n1"]
    assert (c.cycles_received, c.cycles_expected, c.rate) == (10, 10, 1.0)


def test_held_frames_count_by_timestamp_even_when_they_arrive_after_the_window():
    c = by_dev([row("n1", 0), row("n1", 60, received=900)])["n1"]
    assert c.cycles_received == 2


def test_only_location_and_only_the_window():
    rows = [row("n1", 0, msg_type="battery"), row("n1", -30), row("n1", 600), row("n1", 120)]
    c = by_dev(rows)["n1"]
    assert (c.location_msgs, c.cycles_received, c.cycles_expected) == (1, 1, 8)


def test_partial_last_cycle_is_expected_and_totals():
    rows = [row("a", 0), row("b", 0)]
    cyc = location_cycles(rows, SINCE, SINCE + timedelta(seconds=90), 60)   # cycles 0 and 1 (half)
    assert [(c.device_id, c.cycles_expected) for c in cyc] == [("a", 2), ("b", 2)]
    t = totals(cyc)
    assert (t.device_id, t.cycles_received, t.cycles_expected, t.rate) == ("TOTAL", 2, 4, 0.5)


def test_bad_interval_and_empty():
    with pytest.raises(ValueError):
        location_cycles([], SINCE, UNTIL, 0)
    assert location_cycles([], SINCE, UNTIL, 60) == []
    assert totals([]).rate is None
