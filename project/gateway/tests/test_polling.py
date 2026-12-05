"""Polling demo on the Gateway side (gateway/polling.py, SCRUM-65; contract v0.2 DRAFT, PR #53).

    cd project && python gateway/tests/test_polling.py      # or: python -m pytest gateway/tests

No board and no broker: a ManualClock moves time, and a list collects what would be sent.
"""

import pathlib
import random
import sys
from datetime import datetime, timezone

GATEWAY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))
sys.path.insert(0, str(GATEWAY / "tools"))

from clock import ManualClock  # noqa: E402
from polling import POLL_ID_MOD, PollError, Poller  # noqa: E402
from serial_source import serial_lines  # noqa: E402
import fake_nodes  # noqa: E402
import publish  # noqa: E402

T0 = datetime(2026, 12, 10, 10, 0, 0, tzinfo=timezone.utc)


def synced_poller(**kw):
    clock = ManualClock(T0)
    return Poller("gw-01", clock, **kw), clock


def test_a_poll_is_the_board_command_and_a_v02_message():
    poller, _clock = synced_poller(first_id=42)
    written = []
    issued = poller.issue(written.append)
    assert written == ["poll 42\n"]
    msg = poller.poll_message(issued)
    assert msg.topic == "solaris/gateway/gw-01/poll" and msg.qos == 1 and msg.retain
    assert msg.payload == {"device_id": "gw-01", "type": "poll",
                           "timestamp": "2026-12-10T10:00:00.000Z", "contract_version": "0.2",
                           "poll_id": 42, "sent_ts": "2026-12-10T10:00:00.000Z",
                           "interval_s": 20.0}


def test_polls_keep_the_interval_and_number_upwards():
    poller, clock = synced_poller()
    written = []
    assert poller.issue(written.append).poll_id == 0
    assert poller.issue(written.append) is None           # not due yet
    clock.advance(19.9)
    assert poller.issue(written.append) is None
    clock.advance(0.6)                                      # checked late, at 20.5 s
    assert poller.issue(written.append).poll_id == 1
    clock.advance(19.5)                                     # 40 s: the rhythm did not drift
    assert poller.issue(written.append).poll_id == 2
    assert written == ["poll 0\n", "poll 1\n", "poll 2\n"]


def test_after_a_long_gap_polling_restarts_from_now_without_a_burst():
    poller, clock = synced_poller()
    poller.issue(lambda _c: None)
    clock.advance(300)                                      # e.g. the USB cable was out
    assert poller.issue(lambda _c: None) is not None
    assert poller.issue(lambda _c: None) is None            # one poll, not 15 to catch up


def test_poll_id_wraps_to_zero():
    poller, _clock = synced_poller(first_id=POLL_ID_MOD - 1)
    assert poller.issue(lambda _c: None).poll_id == POLL_ID_MOD - 1
    assert poller.next_id == 0


def test_no_poll_while_the_clock_is_not_synced():
    clock = ManualClock()                                   # not synced
    poller = Poller("gw-01", clock)
    written = []
    assert poller.issue(written.append) is None and written == []
    clock.sync(T0)
    assert poller.issue(written.append) is not None


def test_an_answer_becomes_poll_response_with_both_sides_and_the_delay():
    poller, clock = synced_poller(first_id=42, names={"631fb25d": "Node A"})
    poller.issue(lambda _c: None)
    clock.advance(2.143)
    answer = {"device_id": "631fb25d", "poll_id": 42, "node_rssi": -96, "node_snr": 5.5,
              "battery_pct": 99}
    msg = poller.response_message(answer, clock.monotonic(), rssi=-98, snr=4.25)
    assert msg.topic == "solaris/nodes/631fb25d/poll_response"
    p = msg.payload
    assert p["poll_id"] == 42 and p["response_delay_ms"] == 2143
    assert p["gw_received_at"] == "2026-12-10T10:00:02.143Z"
    assert (p["rssi"], p["snr"], p["node_rssi"], p["node_snr"]) == (-98, 4.25, -96, 5.5)
    assert p["percentage"] == 99 and p["name"] == "Node A"
    # No node time given: the Gateway's time is used and says so (v0.1 §5.5).
    assert p["timestamp"] == p["gw_received_at"] and p["timestamp_source"] == "gateway"


def test_optional_fields_are_left_out_when_the_node_has_none():
    poller, clock = synced_poller()
    poller.issue(lambda _c: None)
    clock.advance(10.2)
    p = poller.response_message({"device_id": "c8f12a14", "poll_id": 0}, clock.monotonic(),
                                rssi=-85, snr=10.25).payload
    assert not {"node_rssi", "node_snr", "percentage", "name"} & set(p)


def test_an_answer_to_an_unknown_poll_is_rejected():
    poller, clock = synced_poller()
    poller.issue(lambda _c: None)
    try:
        poller.response_message({"device_id": "c8f12a14", "poll_id": 7}, clock.monotonic(),
                                rssi=-85, snr=10.0)
    except PollError as exc:
        assert "poll 7" in str(exc)
    else:
        raise AssertionError("expected PollError")


def test_out_of_range_values_are_rejected_not_published():
    poller, clock = synced_poller()
    poller.issue(lambda _c: None)
    for bad in ({"node_rssi": 5}, {"battery_pct": 140}, {"device_id": "Bad ID"}):
        answer = {"device_id": "c8f12a14", "poll_id": 0, **bad}
        try:
            poller.response_message(answer, clock.monotonic(), rssi=-85, snr=10.0)
        except PollError:
            continue
        raise AssertionError(f"expected PollError for {bad}")


def test_a_bad_gateway_id_is_refused_at_start():
    try:
        Poller("GW 01", ManualClock(T0))
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def test_the_serial_loop_lets_the_poller_write_to_the_board():
    class Port:
        def __init__(self):
            self.lines, self.written = [b"", b"x\n"], b""

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def readline(self):
            return self.lines.pop(0) if self.lines else b"y\n"

        def write(self, data):
            self.written += data

        def flush(self):
            pass

    port = Port()
    poller, _clock = synced_poller(first_id=3)

    def tick(link):
        poller.issue(lambda text: link.write(text.encode("ascii")))

    lines = serial_lines("COM7", set_time=False, opener=lambda: port, sleep=lambda _s: None,
                         on_tick=tick)
    assert next(lines).strip() == "x"          # the empty read (timeout) still ticked
    assert port.written == b"poll 3\n"


def test_fake_nodes_answer_in_order_at_2_10_and_15_s():
    nodes = fake_nodes.make_poll_nodes(distance_m=10)
    poller, clock = synced_poller(names={n.device_id: n.name for n in nodes})
    sent, board = [], []
    counts = fake_nodes.poll_demo(nodes, poller, 2, clock.advance, sent.append,
                                  random.Random(1), board=board.append, log=lambda _m: None)
    assert counts == {"polls": 2, "answers": 6, "lost": 0, "rejected": 0}
    assert board == ["poll 0\n", "poll 1\n"]
    first_round = [m.payload for m in sent[:4]]
    assert first_round[0]["type"] == "poll"
    assert [p["name"] for p in first_round[1:]] == ["Node 1", "Node 2", "Node 3"]
    delays = [p["response_delay_ms"] for p in first_round[1:]]
    for delay, expected in zip(delays, (2000, 10000, 15000)):
        assert expected < delay < expected + 250, delays
    assert sent[4].payload["type"] == "poll" and sent[4].payload["poll_id"] == 1


def test_fake_rssi_falls_with_distance_and_far_nodes_go_quiet():
    rng = random.Random(7)
    near = sum(fake_nodes.fake_rssi(5, rng) for _ in range(200)) / 200
    mid = sum(fake_nodes.fake_rssi(140, rng) for _ in range(200)) / 200
    assert near > mid and abs(mid - fake_nodes.RSSI_AT_140_M) < 1
    far = fake_nodes.FakePollNode("f0000009", "far", 2.0, distance_m=5000)
    assert all(far.answer(0, rng) is None for _ in range(50))


def test_publish_refuses_polling_without_dry_run_while_v02_is_a_draft():
    for argv, why in ((["--serial", "COM7", "--poll-interval", "20"], "draft"),
                      (["--vectors", "--poll-interval", "20", "--dry-run"], "--serial")):
        try:
            publish.main(argv)
        except SystemExit as exc:
            assert exc.code == 2, why           # argparse error
            continue
        raise AssertionError(f"expected a refusal for {argv}")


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
