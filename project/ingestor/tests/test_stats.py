"""NumPy statistics and anomaly rule (data-model.md section 8, research R9)."""

from __future__ import annotations

import numpy as np
import pytest

from ingestor.analytics.stats import (
    Windows,
    is_anomaly,
    minmax_scale,
    percentiles,
    window_stats,
    zscore,
)


def test_window_stats_population_std():
    s = window_stats([1.0, 2.0, 3.0, 4.0])
    assert s == {"count": 4, "mean": 2.5, "min": 1.0, "max": 4.0, "std": pytest.approx(np.sqrt(1.25))}


def test_window_stats_empty():
    assert window_stats([]) == {"count": 0, "mean": None, "min": None, "max": None, "std": None}


def test_percentiles_linear():
    assert percentiles(list(range(1, 11))) == {"p50": 5.5, "p95": pytest.approx(9.55)}
    assert percentiles([]) == {"p50": None, "p95": None}


def test_minmax_scale():
    assert minmax_scale(5.0, [0.0, 10.0]) == 0.5
    assert minmax_scale(3.0, [3.0, 3.0]) == 0.0  # max == min
    assert minmax_scale(1.0, []) == 0.0


def test_zscore():
    assert zscore(4.0, [1.0, 3.0]) == pytest.approx(2.0)  # mean 2, std 1
    assert zscore(5.0, [2.0, 2.0]) is None  # std 0
    assert zscore(5.0, [3.70] * 20) is None  # rounding-error std is not spread


def test_is_anomaly_needs_min_samples_and_spread():
    window = [3.70, 3.71] * 4  # 8 values: below MIN_SAMPLES
    assert is_anomaly(3.0, window) == (False, None)
    assert is_anomaly(3.0, [3.70] * 20) == (False, None)  # std 0: undefined, not anomalous


def test_us5_voltage_drop_flagged():
    """US5 AS1 / SC-007: 30 stable values, then 0.5 V lower."""
    rng = np.random.default_rng(1)
    window = list(3.70 + rng.uniform(-0.01, 0.01, 30))
    flagged, z = is_anomaly(3.20, window)
    assert flagged and z < -2.5


def test_us5_normal_value_not_flagged():
    """US5 AS2."""
    rng = np.random.default_rng(2)
    window = list(3.70 + rng.uniform(-0.01, 0.01, 30))
    assert is_anomaly(3.705, window)[0] is False


def test_scored_against_window_before_value_added():
    window = [10.0, 11.0] * 10  # mean 10.5, std 0.5
    flagged, z = is_anomaly(12.0, window)
    assert flagged and z == pytest.approx(3.0)  # with 12.0 inside the window z would be smaller


@pytest.mark.parametrize("seed", [0, 7, 42])
def test_bounded_uniform_noise_under_one_percent(seed):
    """SC-007 with the simulator's noise model: 1 000 normal values, sliding window of 50."""
    rng = np.random.default_rng(seed)
    values = 3.70 + rng.uniform(-0.01, 0.01, 1000)
    flagged = sum(is_anomaly(v, list(values[max(0, i - 50):i]))[0] for i, v in enumerate(values))
    assert flagged / len(values) < 0.01


def test_windows_size_score_append_and_rebuild(memory_repo):
    w = Windows(size=50)
    for v in range(60):
        w.append("n1", "voltage", float(v))
    assert w.values("n1", "voltage") == [float(v) for v in range(10, 60)]
    assert w.values("n1", "latency") == []

    class Repo:
        calls = []

        def recent_values(self, device_id, metric, limit):
            self.calls.append((device_id, metric, limit))
            return [1.0, 2.0] if metric == "voltage" else []

    r = Repo()
    w2 = Windows(size=50)
    w2.ensure_loaded("n2", r)
    w2.ensure_loaded("n2", r)  # only once per device
    assert r.calls == [("n2", "voltage", 50), ("n2", "latency", 50)]
    assert w2.values("n2", "voltage") == [1.0, 2.0]


def test_windows_score_details():
    w = Windows(size=50)
    for v in [10.0, 11.0] * 10:
        w.append("n1", "voltage", v)
    details = w.score("n1", "voltage", 12.0)
    assert details == {"metric": "voltage", "value": 12.0, "mean": 10.5, "std": 0.5, "z": 3.0,
                       "window_size": 20, "scaled": 1.0}
    assert w.score("n1", "voltage", 10.6) is None


def test_snapshot_for_report():
    w = Windows(size=50)
    for v in [1.0, 2.0, 3.0]:
        w.append("n1", "latency", v)
    snap = w.snapshot("n1", "latency")
    assert snap["count"] == 3 and snap["latest"] == 3.0 and snap["scaled"] == 1.0 and snap["p50"] == 2.0
    assert "p50" not in w.snapshot("n1", "voltage")
