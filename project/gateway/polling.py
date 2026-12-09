"""
polling.py - the polling demo on the Gateway side (SCRUM-65; contract v0.2, approved in #53).

For the demo the Gateway asks and the nodes answer: every `interval_s` seconds the Gateway
sends a poll on the radio, and each node answers after its own delay (e.g. 2, 10 and 15 s).
Every answer is measured on both sides: the Gateway measures the answer (`rssi`, `snr`) and
the node reports what it measured on the poll (`node_rssi`, `node_snr`).

This file is the part that does not depend on the radio frames, which are still being
defined (SCRUM-62):

    Poller.due() / Poller.issue(write)    when to poll, and the board command `poll <id>`
    Poller.poll_message(issued)           solaris/gateway/<gateway_id>/poll
    Poller.response_message(answer, ...)  solaris/nodes/<device_id>/poll_response

`answer` is a plain dict with the POLL_RESPONSE fields. Once the codec decodes that frame,
publish.py hands its body here; until then tools/fake_nodes.py makes such dicts.

Contract v0.2 was approved by every reviewer and merged on 09.12 (#53), so publish.py
publishes these topics. The broker's ACL lets the Gateway's publisher user write them (#63).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from translate import MqttMessage, iso_utc

CONTRACT = "0.2"
POLL_INTERVAL_S = 20.0       # PR #53 OQ2: longer than the longest node delay (15 s)
POLL_ID_MOD = 2 ** 32        # poll_id is u32 and wraps to 0 (v0.2 §2)
REMEMBERED_POLLS = 16        # an answer can name any of the last 16 polls (OQ3: node echoes it)

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")   # v0.1 §2 device_id rule


class PollError(ValueError):
    """An answer that cannot be published (unknown poll, bad field). Counted, not fatal."""


@dataclass
class IssuedPoll:
    poll_id: int
    sent_mono: float          # monotonic time the command went to the board
    sent_at: datetime         # the same moment on the synced wall clock


class Poller:
    """Decides when to poll and turns polls and answers into v0.2 messages.

    `clock` is the same kind of clock publish.py uses (gateway/clock.py). Polls go out only
    while it is synced, so `sent_ts` never comes from an unsynced clock (v0.1 §5.5)."""

    def __init__(self, gateway_id: str, clock, interval_s: float = POLL_INTERVAL_S,
                 first_id: int = 0, names: dict[str, str] | None = None):
        if not ID_RE.match(gateway_id):
            raise ValueError(f"gateway_id {gateway_id!r} breaks the device_id rule (v0.1 §2)")
        if interval_s <= 0:
            raise ValueError("interval_s must be > 0")
        self.gateway_id = gateway_id
        self.clock = clock
        self.interval_s = float(interval_s)
        self.next_id = first_id % POLL_ID_MOD
        self.names = dict(names or {})
        self._next_at: float | None = None      # None = poll as soon as the clock is synced
        self._recent: dict[int, IssuedPoll] = {}
        self._pending: list[MqttMessage] = []   # poll messages for publish.run() to send

    def issue_and_queue(self, write: Callable[[str], None]) -> IssuedPoll | None:
        """issue(), and keep its v0.2 message for take_pending(). For publish.py: the board
        command goes out from the serial loop, the message through run()'s outbox, in order."""
        issued = self.issue(write)
        if issued is not None:
            self._pending.append(self.poll_message(issued))
        return issued

    def take_pending(self) -> list[MqttMessage]:
        pending, self._pending = self._pending, []
        return pending

    def due(self) -> bool:
        if not self.clock.synced():
            return False
        return self._next_at is None or self.clock.monotonic() >= self._next_at

    def issue(self, write: Callable[[str], None]) -> IssuedPoll | None:
        """If a poll is due, send the board `poll <id>` and remember it. None if not due."""
        if not self.due():
            return None
        now = self.clock.monotonic()
        issued = IssuedPoll(self.next_id, now, self.clock.wall_at(now))
        write(f"poll {issued.poll_id}\n")
        self._recent[issued.poll_id] = issued
        while len(self._recent) > REMEMBERED_POLLS:
            del self._recent[next(iter(self._recent))]          # oldest first (insertion order)
        self.next_id = (self.next_id + 1) % POLL_ID_MOD
        # Keep the rhythm: the next poll is one interval after this one was due, not after it
        # happened to be checked. After a long gap (clock lost, cable out) start again from now.
        base = self._next_at if self._next_at is not None else now
        self._next_at = base + self.interval_s
        if self._next_at <= now:
            self._next_at = now + self.interval_s
        return issued

    def poll_message(self, issued: IssuedPoll) -> MqttMessage:
        sent_ts = iso_utc(issued.sent_at)
        payload = {
            "device_id": self.gateway_id,
            "type": "poll",
            "timestamp": sent_ts,               # v0.2 §2: equal to sent_ts
            "contract_version": CONTRACT,
            "poll_id": issued.poll_id,
            "sent_ts": sent_ts,
            "interval_s": self.interval_s,
        }
        return MqttMessage(f"solaris/gateway/{self.gateway_id}/poll", payload)

    def response_message(self, answer: dict, rx_mono: float, rssi: float, snr: float,
                         node_time: datetime | None = None) -> MqttMessage:
        """One node's answer -> solaris/nodes/<device_id>/poll_response.

        answer: device_id, poll_id, and optionally node_rssi, node_snr, battery_pct.
        rx_mono: monotonic time the Gateway received it. rssi/snr: measured by the Gateway.
        node_time: when the node measured, from its own synced clock; None = the node's clock
        is not synced, so the Gateway's receive time is used (v0.1 §5.5, timestamp_source)."""
        device_id = answer.get("device_id")
        if not isinstance(device_id, str) or not ID_RE.match(device_id):
            raise PollError(f"bad device_id {device_id!r}")
        poll_id = answer.get("poll_id")
        issued = self._recent.get(poll_id) if isinstance(poll_id, int) else None
        if issued is None:
            raise PollError(f"answer to poll {poll_id!r}, which this Gateway did not send "
                            f"(or it is older than the last {REMEMBERED_POLLS})")
        if not self.clock.synced():
            raise PollError("clock not synced")      # cannot happen: polls need a synced clock
        received_at = self.clock.wall_at(rx_mono)
        delay_ms = round((received_at - issued.sent_at).total_seconds() * 1000)
        if delay_ms < 0:
            raise PollError(f"answer received {-delay_ms} ms before its poll was sent")
        payload = {
            "device_id": device_id,
            "type": "poll_response",
            "timestamp": iso_utc(node_time if node_time is not None else received_at),
            "contract_version": CONTRACT,
            "poll_id": poll_id,
            "gw_received_at": iso_utc(received_at),
            "response_delay_ms": delay_ms,
            "rssi": _in_range("rssi", round(rssi), -200, 0),
            "snr": _in_range("snr", snr, -50, 50),
        }
        if node_time is None:
            payload["timestamp_source"] = "gateway"
        if answer.get("node_rssi") is not None:
            payload["node_rssi"] = _in_range("node_rssi", round(answer["node_rssi"]), -200, 0)
        if answer.get("node_snr") is not None:
            payload["node_snr"] = _in_range("node_snr", answer["node_snr"], -50, 50)
        if answer.get("battery_pct") is not None:
            payload["percentage"] = _in_range("battery_pct", answer["battery_pct"], 0, 100)
        name = self.names.get(device_id)
        if name:
            payload["name"] = name[:32]
        return MqttMessage(f"solaris/nodes/{device_id}/poll_response", payload)


NO_BATTERY = 255             # battery_pct value meaning "no reading" (SCRUM-62)


def answer_from_frame(frame: dict) -> dict:
    """A decoded POLL_RESPONSE frame (0x0D, SCRUM-62) -> the answer dict response_message()
    takes. Body: poll_id u32, node_rssi i8 dBm, node_snr_q4 i8 (quarter dB), battery_pct u8
    (255 = no reading). The node's name does not travel on the radio: it comes from `names`."""
    body = frame.get("body") or {}
    answer = {"device_id": frame.get("device_id"), "poll_id": body.get("poll_id"),
              "node_rssi": body.get("node_rssi")}
    q4 = body.get("node_snr_q4")
    answer["node_snr"] = q4 / 4 if isinstance(q4, (int, float)) else None
    pct = body.get("battery_pct")
    answer["battery_pct"] = None if pct in (None, NO_BATTERY) else pct
    return answer


def _in_range(field: str, value, low: float, high: float):
    if not isinstance(value, (int, float)) or not low <= value <= high:
        raise PollError(f"{field}={value!r} is outside {low}..{high}")
    return value
