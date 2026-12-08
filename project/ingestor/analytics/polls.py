"""Per-node poll results from stored polls and answers (contract v0.2 DRAFT, SCRUM-57).

Pure functions over repository rows, used by ``report polls`` and ``report export``. The
per-distance radio analysis stays in the Gateway's rssi_report.py; this is the HQ view only.

Counting rules:
  * A node is counted, per Gateway, from the first poll of that Gateway it answered (a poll
    names no targets, as in HA's SCRUM-58 rule), and only against Gateways it answered.
  * A poll counts once its match window has closed: ``sent_ts + 2 * interval_s <= until``, the
    same window ``match_poll`` uses. A poll still open at ``until`` is neither answered nor missed.
  * An answer counts for the poll it was matched to (``poll_ref``). Unmatched answers
    (``poll_ref`` None) and answers whose poll lies outside the given polls (the window's start)
    are counted apart, never as answered. Delay and radio medians use every answer of the node.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median

from ingestor.storage.base import Poll, PollResponse


def _med(values: list[float]):
    return round(median(values), 2) if values else None


def poll_summary(polls: list[Poll], answers: list[PollResponse], until: datetime) -> dict[str, dict]:
    """Per node: polls, answered, missed, answer_rate, delay and radio medians, unmatched."""
    by_id = {p.id: p for p in polls}
    closed = [p for p in polls if p.sent_ts + timedelta(seconds=2 * p.interval_s) <= until]
    out: dict[str, dict] = {}
    for dev in sorted({a.device_id for a in answers}):
        mine = [a for a in answers if a.device_id == dev]
        matched = [a for a in mine if a.poll_ref in by_id]
        answered_ids = {a.poll_ref for a in matched}
        first: dict[str, datetime] = {}                     # per Gateway: the first poll answered
        for i in answered_ids:
            p = by_id[i]
            first[p.gateway_id] = min(first.get(p.gateway_id, p.sent_ts), p.sent_ts)
        counted = [p for p in closed if p.gateway_id in first and p.sent_ts >= first[p.gateway_id]]
        answered = sum(1 for p in counted if p.id in answered_ids)
        delays = [a.response_delay_ms for a in mine]
        out[dev] = {
            "name": next((a.name for a in reversed(mine) if a.name), None),
            "polls": len(counted),
            "answered": answered,
            "missed": len(counted) - answered,
            "answer_rate": round(answered / len(counted), 4) if counted else None,
            "delay_ms_median": _med(delays),
            "delay_ms_max": max(delays) if delays else None,
            "rssi_median": _med([a.rssi for a in mine]),
            "snr_median": _med([a.snr for a in mine]),
            "node_rssi_median": _med([a.node_rssi for a in mine if a.node_rssi is not None]),
            "node_snr_median": _med([a.node_snr for a in mine if a.node_snr is not None]),
            "unmatched_answers": sum(1 for a in mine if a.poll_ref is None),
            "answers_poll_outside_window": sum(1 for a in mine if a.poll_ref is not None and a.poll_ref not in by_id),
        }
    return out


SUMMARY_COLUMNS = ["name", "polls", "answered", "missed", "answer_rate", "delay_ms_median", "delay_ms_max",
                   "rssi_median", "snr_median", "node_rssi_median", "node_snr_median", "unmatched_answers",
                   "answers_poll_outside_window"]
