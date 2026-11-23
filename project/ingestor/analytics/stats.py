"""Sliding-window statistics and z-score anomaly detection (data-model.md section 8, research R9).

Pure NumPy functions plus a small per-(device, metric) window holder. No MQTT, no storage
library: the window is rebuilt through any object with ``recent_values`` (the repository).
The report CLI uses the same functions, so live and reported numbers match.
"""

from __future__ import annotations

from collections import deque
from typing import Iterable, Protocol

import numpy as np

from ingestor import config

METRICS = ("voltage", "latency")
PERCENTILE_METRICS = ("latency",)


def _arr(values: Iterable[float]) -> np.ndarray:
    return np.asarray(list(values), dtype=float)


def window_stats(values: Iterable[float]) -> dict:
    a = _arr(values)
    if a.size == 0:
        return {"count": 0, "mean": None, "min": None, "max": None, "std": None}
    return {"count": int(a.size), "mean": float(a.mean()), "min": float(a.min()), "max": float(a.max()),
            "std": float(a.std(ddof=0))}


def percentiles(values: Iterable[float]) -> dict:
    a = _arr(values)
    if a.size == 0:
        return {"p50": None, "p95": None}
    p50, p95 = np.percentile(a, [50, 95], method="linear")
    return {"p50": float(p50), "p95": float(p95)}


def minmax_scale(value: float, values: Iterable[float]) -> float:
    a = _arr(values)
    if a.size == 0:
        return 0.0
    lo, hi = float(a.min()), float(a.max())
    return 0.0 if hi == lo else (value - lo) / (hi - lo)


def zscore(value: float, values: Iterable[float]) -> float | None:
    a = _arr(values)
    if a.size == 0:
        return None
    mean, std = float(a.mean()), float(a.std(ddof=0))
    # Identical readings give a rounding-error std (~1e-16), not 0: treat that as no spread.
    if std <= 1e-9 * max(1.0, abs(mean)):
        return None
    return (value - mean) / std


def is_anomaly(value: float, window: Iterable[float], min_samples: int = config.MIN_SAMPLES,
               threshold: float = config.Z_THRESHOLD) -> tuple[bool, float | None]:
    """Score ``value`` against the window *before* it is added (an outlier cannot hide itself)."""
    window = list(window)
    if len(window) < min_samples:
        return False, None
    z = zscore(value, window)
    if z is None:
        return False, None
    return abs(z) > threshold, z


class _Source(Protocol):
    def recent_values(self, device_id: str, metric: str, limit: int) -> list[float]: ...


class Windows:
    """The last ``size`` values per (device, metric), held in worker memory."""

    def __init__(self, size: int = config.WINDOW_SIZE):
        self.size = size
        self._data: dict[tuple[str, str], deque[float]] = {}
        self._loaded: set[str] = set()

    def _deque(self, device_id: str, metric: str) -> deque[float]:
        return self._data.setdefault((device_id, metric), deque(maxlen=self.size))

    def ensure_loaded(self, device_id: str, source: _Source) -> None:
        """Rebuild a device's windows from storage once after start (FR-024)."""
        if device_id in self._loaded:
            return
        for metric in METRICS:
            d = self._deque(device_id, metric)
            d.clear()
            d.extend(source.recent_values(device_id, metric, self.size))
        self._loaded.add(device_id)

    def values(self, device_id: str, metric: str) -> list[float]:
        return list(self._data.get((device_id, metric), ()))

    def append(self, device_id: str, metric: str, value: float) -> None:
        self._deque(device_id, metric).append(float(value))

    def score(self, device_id: str, metric: str, value: float) -> dict | None:
        """Anomaly audit details if ``value`` is anomalous, else ``None``."""
        window = self.values(device_id, metric)
        flagged, z = is_anomaly(value, window)
        if not flagged:
            return None
        s = window_stats(window)
        return {"metric": metric, "value": value, "mean": round(s["mean"], 6), "std": round(s["std"], 6),
                "z": round(z, 3), "window_size": s["count"],
                "scaled": round(minmax_scale(value, window + [value]), 6)}

    def snapshot(self, device_id: str, metric: str) -> dict:
        return summarize(self.values(device_id, metric), metric)


def summarize(values: list[float], metric: str) -> dict:
    """Report view of a window: stats, percentiles (latency only), latest and its scaled value."""
    out = window_stats(values)
    if metric in PERCENTILE_METRICS:
        out.update(percentiles(values))
    out["latest"] = values[-1] if values else None
    out["scaled"] = minmax_scale(values[-1], values) if values else None
    return out
