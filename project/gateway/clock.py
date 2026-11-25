"""
clock.py - the receiving device's clock, as the Gateway sees it.

Contract v0.1 §5.5 (clock rule): a receiving device (the Gateway, or an Advanced Node in the
field) must not publish times from an unsynced clock. So every frame is stamped on arrival
with a **monotonic** time, a counter that always runs forward but says nothing about the
date (on a board this is `RxInfo.rx_millis`). Once the wall clock is synced (GPS, or NTP over
cellular), the real receive time is worked out from it:

    receive time = wall time now - (monotonic now - monotonic at receive)

Every clock here has the same three methods:
    monotonic()     seconds on the monotonic counter, now
    synced()        is the wall clock trustworthy yet?
    wall_at(mono)   the UTC time that monotonic value happened at (only when synced)
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone


class SystemClock:
    """A PC Gateway: the operating system keeps the clock synced (NTP), so always synced."""

    def monotonic(self) -> float:
        return time.monotonic()

    def synced(self) -> bool:
        return True

    def wall_at(self, mono: float) -> datetime:
        return datetime.now(timezone.utc) - timedelta(seconds=self.monotonic() - mono)


class SyncAfterClock(SystemClock):
    """Demo: a device that needs `seconds` to get its first GPS fix after starting."""

    def __init__(self, seconds: float):
        self._ready_at = time.monotonic() + seconds

    def synced(self) -> bool:
        return self.monotonic() >= self._ready_at


class ManualClock:
    """For tests: time moves only when you call advance(); sync() sets the wall clock."""

    def __init__(self, wall: datetime | None = None):
        self.mono = 0.0
        self._wall_at_zero = wall            # wall time at mono = 0, None = not synced

    def monotonic(self) -> float:
        return self.mono

    def advance(self, seconds: float) -> None:
        self.mono += seconds

    def sync(self, wall_now: datetime) -> None:
        self._wall_at_zero = wall_now - timedelta(seconds=self.mono)

    def synced(self) -> bool:
        return self._wall_at_zero is not None

    def wall_at(self, mono: float) -> datetime:
        if self._wall_at_zero is None:
            raise RuntimeError("clock not synced")
        return self._wall_at_zero + timedelta(seconds=mono)
