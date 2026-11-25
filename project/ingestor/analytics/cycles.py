"""LOCATION report cycles: the reporting rate at HQ (spec 005 FR-071, FR-074, data-model section 7).

After contract #29 (v0.1 section 5.5, Q2) a `seq_num` gap is not a lost message, so delivery
cannot come from gaps; the official field-test PDR is `tools/kpi/link_report.py` on the Gateway
board's USB log. What HQ can say is whether each node's position arrived once per report cycle:

- slots are ``interval_s`` wide, counted from ``since``;
- a node's expected slots run from the slot of its first LOCATION ``timestamp`` in
  ``[since, until)`` to the last slot that starts before ``until``;
- a slot with at least one LOCATION (by the node's own ``timestamp``) counts once, so frames the
  Gateway held until its clock synced, or sent in a burst after an outage, land in their own slot,
  and repeats count once;
- rate = cycles received / cycles expected (None when nothing is expected).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from ingestor.storage.base import TelemetryRow


@dataclass(frozen=True)
class LocationCycles:
    device_id: str
    location_msgs: int     # LOCATION messages with a timestamp in the window (repeats included)
    cycles_received: int   # slots with at least one LOCATION
    cycles_expected: int   # slots from the node's first LOCATION to the end of the window
    rate: float | None


def location_cycles(rows: Iterable[TelemetryRow], since: datetime, until: datetime,
                    interval_s: float) -> list[LocationCycles]:
    if interval_s <= 0:
        raise ValueError("interval_s must be > 0")
    span = (until - since).total_seconds()
    last_slot = max(0, math.ceil(span / interval_s) - 1)     # the last slot starting before `until`
    slots: dict[str, set[int]] = {}
    msgs: dict[str, int] = {}
    for r in rows:
        if r.msg_type != "location" or not (since <= r.timestamp < until):
            continue
        slot = int((r.timestamp - since).total_seconds() // interval_s)
        slots.setdefault(r.device_id, set()).add(slot)
        msgs[r.device_id] = msgs.get(r.device_id, 0) + 1
    out = []
    for dev in sorted(slots):
        got = slots[dev]
        expected = last_slot - min(got) + 1 if span > 0 else 0
        out.append(LocationCycles(dev, msgs[dev], len(got), expected, len(got) / expected if expected else None))
    return out


def totals(rows: list[LocationCycles]) -> LocationCycles:
    rec = sum(r.cycles_received for r in rows)
    exp = sum(r.cycles_expected for r in rows)
    return LocationCycles("TOTAL", sum(r.location_msgs for r in rows), rec, exp, rec / exp if exp else None)
