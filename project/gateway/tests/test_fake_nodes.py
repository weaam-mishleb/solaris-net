"""Fake nodes (gateway/tools/fake_nodes.py): every frame they make must pass the Gateway.

    cd project && python gateway/tests/test_fake_nodes.py      # or: python -m pytest gateway/tests
"""

import pathlib
import random
import sys
from datetime import datetime, timezone

GATEWAY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))
sys.path.insert(0, str(GATEWAY / "tools"))

from fake_nodes import frame_lines, make_nodes  # noqa: E402
from clock import ManualClock  # noqa: E402
from publish import parse_line, run  # noqa: E402
from solaris_proto import decode  # noqa: E402

NOW = 1795470000  # 2026-11-23 local evening, as Unix seconds


def lines(rounds=3, loss=0.0, nodes=3, seed=7):
    return list(frame_lines(make_nodes(nodes), rounds, interval=0, battery_every=3, loss=loss,
                            rng=random.Random(seed), clock=lambda: NOW, sleep=lambda _s: None))


def test_every_fake_frame_is_published_without_errors():
    sent = []
    stats = run(lines(), sent.append, clock=ManualClock(datetime.now(timezone.utc)),
                log=lambda _m: None)
    # 3 nodes x 3 rounds of heartbeats, plus a battery from each node in round 0
    assert stats.frames == 12 and stats.published == 12
    assert stats.bad_frame == 0 and stats.contract == 0 and stats.skipped == 0


def test_seq_grows_by_one_per_node():
    seqs = {}
    for line in lines():
        frame = decode(parse_line(line)[0])
        seqs.setdefault(frame["device_id"], []).append(frame["seq"])
    for device, got in seqs.items():
        assert got == list(range(len(got))), (device, got)


def test_seq_wrap_starts_a_new_epoch_like_the_firmware():
    from fake_nodes import FakeNode
    node = FakeNode("f0000009", epoch=5, seq=0xFFFF)
    a, b = node.heartbeat(NOW), node.heartbeat(NOW)
    assert (a["epoch"], a["seq"]) == (5, 0xFFFF) and (b["epoch"], b["seq"]) == (6, 0)
    # the proposed seq_num = epoch*65536 + seq stays contiguous across the wrap
    assert b["epoch"] * 65536 + b["seq"] == a["epoch"] * 65536 + a["seq"] + 1


def test_last_node_has_no_synced_clock():
    frames = [decode(parse_line(line)[0]) for line in lines(rounds=1)]
    last = [f for f in frames if f["device_id"] == "f0000003"]
    assert last and all(f["timestamp"] == 0 and f["status"] & 0x10 for f in last)
    assert all(f["timestamp"] == NOW for f in frames if f["device_id"] != "f0000003")


def test_lost_frames_leave_a_gap_in_seq():
    kept = lines(rounds=20, loss=0.3)
    assert len(kept) < len(lines(rounds=20))
    seqs = [decode(parse_line(line)[0])["seq"] for line in kept
            if decode(parse_line(line)[0])["device_id"] == "f0000001"]
    assert any(b - a > 1 for a, b in zip(seqs, seqs[1:])), "expected at least one gap"



def test_map_mode_sends_positions_and_tags_that_all_pass_the_gateway():
    times = iter(range(NOW, NOW + 10_000, 30))          # a round every 30 s
    raw = frame_lines(make_nodes(3), 6, interval=0, battery_every=3, loss=0.0,
                      rng=random.Random(1), clock=lambda: next(times), sleep=lambda _s: None, tags=12)
    gateway_clock = ManualClock(datetime.now(timezone.utc))

    def ticking(lines):                                 # the Gateway's clock moves on too
        for line in lines:
            gateway_clock.advance(1)
            yield line

    sent = []
    stats = run(ticking(raw), sent.append, clock=gateway_clock, log=lambda _m: None)
    assert stats.bad_frame == 0 and stats.contract == 0
    topics = [m.topic for m in sent]
    assert sum(t.endswith("/location") and t.startswith("solaris/nodes/") for t in topics) == 18
    walker = [m.payload["heard_by"] for m in sent if m.payload.get("tag_id") == "7e57ff00"]
    assert len(set(walker)) >= 2          # the walking tag is heard by more than one node

if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
