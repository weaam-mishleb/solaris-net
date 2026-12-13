"""simulator/tools/poll_feed.py: the live polling-demo feed (contract v0.2 DRAFT, SCRUM-58/59).

The broker rule always runs. The tests that need Yair's polling code (PR #54) skip until it is on
main, unless SOLARIS_GATEWAY_POLLING_DIR names the gateway/ folder of a checkout of
feature/gateway-polling. They run his real poll_demo() on his ManualClock (no waiting, no broker)
and check every message against our v0.2 rules.
"""

from __future__ import annotations

import os
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "contracts"))
sys.path.insert(0, str(PROJECT / "simulator" / "tools"))
from validate_examples import validate_v02_message  # noqa: E402  (ours first: his translate imports it too)
import poll_feed  # noqa: E402


def gateway_dir() -> Path | None:
    env = os.getenv("SOLARIS_GATEWAY_POLLING_DIR")
    for d in ([Path(env)] if env else []) + [PROJECT / "gateway"]:
        if (d / "polling.py").is_file() and (d / "tools" / "fake_nodes.py").is_file():
            return d
    return None


needs_yair = pytest.mark.skipif(gateway_dir() is None,
                                reason="needs PR #54 on main, or SOLARIS_GATEWAY_POLLING_DIR")


@pytest.mark.parametrize("host,local", [("localhost", True), ("LOCALHOST", True), ("127.0.0.1", True),
                                        ("::1", True), ("10.1.2.3", False), ("192.168.1.20", False),
                                        ("mqtt.example.org", False), ("", False)])
def test_only_a_broker_on_this_machine(host, local):
    assert poll_feed.is_local_broker(host) is local


def test_a_shared_broker_is_refused_before_anything_is_loaded(capsys):
    with pytest.raises(SystemExit) as exc:
        poll_feed.main(["--gateway-dir", "does-not-exist", "--host", "10.1.2.3"])
    assert exc.value.code == 2
    assert "this machine only" in capsys.readouterr().err


def run_demo(rounds: int, distance: float = 80.0, silence: dict | None = None) -> list:
    fake_nodes, polling, _publish, _ = poll_feed.load_yair(gateway_dir())
    from clock import ManualClock               # his, from the checkout
    clock = ManualClock()
    clock.sync(datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc))
    nodes = fake_nodes.make_poll_nodes(distance)
    poller = polling.Poller("gw-01", clock, names={n.device_id: n.name for n in nodes})
    sent: list = []
    polls_seen = [0]
    if silence:
        poll_feed.silence(nodes, set(silence["ids"]), silence["after"], polls_seen)

    def send(m):
        polls_seen[0] += m.payload["type"] == "poll"
        sent.append(m)
    fake_nodes.poll_demo(nodes, poller, rounds, clock.advance, send, random.Random(1), log=lambda _s: None)
    return sent


@needs_yair
def test_every_message_of_his_demo_passes_our_v02_rules():
    sent = run_demo(rounds=10)
    assert sum(m.payload["type"] == "poll" for m in sent) == 10
    for m in sent:
        assert validate_v02_message(m.topic, m.payload, m.retain) == [], m.payload


@needs_yair
def test_answers_come_at_2_10_15_s_and_a_silenced_node_stops_answering():
    sent = run_demo(rounds=4, distance=20.0, silence={"ids": ["f0000003"], "after": 2})
    answers = [m.payload for m in sent if m.payload["type"] == "poll_response"]
    first = {a["device_id"]: a["response_delay_ms"] // 1000 for a in answers if a["poll_id"] == 0}
    assert first == {"f0000001": 2, "f0000002": 10, "f0000003": 15}
    assert {a["poll_id"] for a in answers if a["device_id"] == "f0000003"} == {0}   # silent from the 2nd poll on
