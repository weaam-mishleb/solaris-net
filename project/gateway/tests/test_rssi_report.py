"""RSSI test report (gateway/tools/rssi_report.py), on a whole fake test run.

    cd project && python gateway/tests/test_rssi_report.py      # or: python -m pytest gateway/tests

The fake nodes of the polling demo stand at 5, 40, 140 and 400 m, two minutes each, with a
minute of walking between stops. The report must put every answer at its stop.
"""

import csv
import io
import json
import pathlib
import random
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

GATEWAY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))
sys.path.insert(0, str(GATEWAY / "tools"))

from clock import ManualClock  # noqa: E402
from polling import Poller  # noqa: E402
import fake_nodes  # noqa: E402
import rssi_report  # noqa: E402

IL = ZoneInfo("Asia/Jerusalem")
T0 = datetime(2026, 12, 10, 10, 0, 0, tzinfo=IL).astimezone(timezone.utc)
DISTANCES = (5, 40, 140, 400)


def fake_run(seed=4):
    """(lines as the MQTT recording writes them, points CSV text)."""
    clock = ManualClock(T0)
    nodes = fake_nodes.make_poll_nodes()
    poller = Poller("gw-01", clock, names={n.device_id: n.name for n in nodes})
    lines, points = [], ["distance_m,start,end,note"]
    rng = random.Random(seed)

    def record(msg):
        lines.append(f"{msg.topic} {json.dumps(msg.payload)}")

    for d in DISTANCES:
        for n in nodes:
            n.distance_m = d
        start = clock.wall_at(clock.monotonic())
        fake_nodes.poll_demo(nodes, poller, 6, clock.advance, record, rng, log=lambda _m: None)
        clock.advance(20 - 15.2)                 # the last answer of the 6th poll is in
        end = clock.wall_at(clock.monotonic())
        points.append(f"{d},{start.astimezone(IL):%H:%M:%S},{end.astimezone(IL):%H:%M:%S},")
        clock.advance(60)                        # walking to the next stop
        lines.append("not a message")            # noise the reader must skip
    return lines, "\n".join(points) + "\n"


def report(lines, points_text, day=(2026, 12, 10)):
    polls, answers = rssi_report.read_messages(lines)
    stops = rssi_report.read_points(csv.DictReader(io.StringIO(points_text)),
                                    datetime(*day).date(), IL)
    return polls, answers, rssi_report.build(polls, answers, stops)


def test_every_answer_lands_at_its_stop_and_rssi_falls_with_distance():
    lines, points = fake_run()
    polls, answers, (nodes, table, outside, _by_rx) = report(lines, points)
    assert len(polls) == 24 and nodes == ["f0000001", "f0000002", "f0000003"]
    assert outside == 0
    by_distance = {stop.distance_m: (sent, cells) for stop, sent, cells in table}
    assert all(by_distance[d][0] == 6 for d in DISTANCES)       # 6 polls at every stop
    for d in (5, 40):
        assert all(by_distance[d][1][n].answers == 6 for n in nodes), d
    gw_rssi = [rssi_report.mean(by_distance[d][1]["f0000001"].rssi) for d in (5, 40, 140)]
    node_rssi = [rssi_report.mean(by_distance[d][1]["f0000001"].node_rssi) for d in (5, 40, 140)]
    assert gw_rssi[0] > gw_rssi[1] > gw_rssi[2] and node_rssi[0] > node_rssi[1] > node_rssi[2]
    # Past about 140 m the fake link is at its edge (as on 30.11): answers start to go missing,
    # and the table counts them instead of hiding them.
    answered = {d: sum(c.answers for c in by_distance[d][1].values()) for d in (140, 400)}
    assert answered[400] < answered[140] <= 18 and answered[400] < 18


def test_the_tables_name_the_nodes_and_count_answered_polls():
    lines, points = fake_run()
    _polls, answers, (nodes, table, _outside, _by_rx) = report(lines, points)
    names = {a["device_id"]: a["name"] for a in answers}
    text = rssi_report.markdown(nodes, table, names)
    assert "| Distance (m) | Node 1 | Node 2 | Node 3 |" in text
    assert "| 5 | 6 | 6/6 (100%) | 6/6 (100%) | 6/6 (100%) |" in text
    assert "RSSI at the node (dBm)" in text and "SNR at the Gateway (dB)" in text


def test_csv_and_cli():
    lines, points = fake_run()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = pathlib.Path(tmp)
        (tmp / "mqtt.log").write_text("\n".join(lines), encoding="utf-8")
        (tmp / "points.csv").write_text(points, encoding="utf-8")
        out = io.StringIO()
        stdout, sys.stdout = sys.stdout, out
        try:
            rssi_report.main([str(tmp / "mqtt.log"), "--points", str(tmp / "points.csv"),
                              "--date", "2026-12-10", "--csv", str(tmp / "r.csv")])
        finally:
            sys.stdout = stdout
        assert "24 polls" in out.getvalue()
        rows = list(csv.DictReader((tmp / "r.csv").open(encoding="utf-8")))
        assert len(rows) == 12 and rows[0]["distance_m"] == "5.0"
        assert rows[0]["answers"] == "6" and rows[0]["rssi_mean"] != ""


def test_points_that_overlap_or_lack_a_date_are_refused():
    bad = ("distance_m,start,end\n5,10:00,10:05\n10,10:04,10:08\n", "overlap")
    nodate = ("distance_m,start,end\n5,10:00,10:05\n", "--date")
    for text, why in (bad, nodate):
        day = datetime(2026, 12, 10).date() if why == "overlap" else None
        try:
            rssi_report.read_points(csv.DictReader(io.StringIO(text)), day, IL)
        except SystemExit as exc:
            assert why in str(exc)
            continue
        raise AssertionError(f"expected a refusal: {why}")


def test_full_iso_times_need_no_date():
    text = "distance_m,start,end\n5,2026-12-10T10:00:00+02:00,2026-12-10T10:02:00+02:00\n"
    stops = rssi_report.read_points(csv.DictReader(io.StringIO(text)), None, IL)
    assert stops[0].end - stops[0].start == timedelta(minutes=2)


def test_the_usb_log_alone_is_enough():
    """publish.py --log writes poll_issued; the board writes rx lines with POLL_RESPONSE."""
    sent = "2026-12-10T08:00:00.000Z"                   # 10:00 in Israel
    lines = [
        json.dumps({"event": "poll_issued", "poll_id": 7, "sent_ts": sent, "interval_s": 20}),
        json.dumps({"event": "poll_sent", "poll_id": 7, "ms": 1234}),
        json.dumps({"event": "rx", "rssi": -98.0, "snr": 4.25, "hops": 0,
                    "rx_unix": 1796889602, "frame": {"type": "POLL_RESPONSE",
                    "device_id": "631fb25d", "body": {"poll_id": 7, "node_rssi": -96,
                                                      "node_snr_q4": 22, "battery_pct": 255}}}),
        json.dumps({"event": "rx", "rssi": -70.0, "snr": 9.0, "rx_unix": 1796889603,
                    "frame": {"type": "LOCATION", "device_id": "631fb25d", "body": {}}}),
    ]
    points = "distance_m,start,end\n5,09:59:50,10:01:00\n"
    polls, answers, (nodes, table, outside, _by_rx) = report(lines, points)
    assert len(polls) == 1 and len(answers) == 1 and outside == 0
    a = answers[0]
    assert (a["rssi"], a["node_rssi"], a["node_snr"], a["percentage"]) == (-98.0, -96, 5.5, None)
    stop, sent_count, cells = table[0]
    assert sent_count == 1 and cells["631fb25d"].answers == 1


def test_an_answer_that_arrives_after_the_move_counts_where_it_was_measured():
    """SCRUM-74, as on 13.12: a poll at the end of a stop, its 15 s answer after the stop ends."""
    sent = "2026-12-13T16:01:50.000Z"           # 18:01:50 in Israel: 10 s before the stop ends
    lines = [
        json.dumps({"event": "poll_issued", "poll_id": 3, "sent_ts": sent, "interval_s": 20}),
        json.dumps({"event": "rx", "rssi": -90.0, "snr": 5.0, "rx_unix": 1797177725,   # +15 s
                    "frame": {"type": "POLL_RESPONSE", "device_id": "a1be79d8",
                              "body": {"poll_id": 3, "node_rssi": -92, "node_snr_q4": 20,
                                       "battery_pct": 80}}}),
    ]
    points = "distance_m,start,end\n0,18:00:00,18:02:00\n50,18:02:00,18:05:00\n"
    _polls, _answers, (_nodes, table, outside, by_rx) = report(lines, points, day=(2026, 12, 13))
    by_distance = {stop.distance_m: (sent, cells) for stop, sent, cells in table}
    assert by_distance[0][0] == 1 and by_distance[0][1]["a1be79d8"].answers == 1
    assert by_distance[50][1] == {} and outside == 0 and by_rx == 0


def test_v02_messages_use_response_delay_ms():
    lines = [json.dumps({"device_id": "a1be79d8", "type": "poll_response", "poll_id": 3,
                         "gw_received_at": "2026-12-13T16:02:05.000Z", "response_delay_ms": 15000,
                         "rssi": -90, "snr": 5.0})]
    points = "distance_m,start,end\n0,18:00:00,18:02:00\n50,18:02:00,18:05:00\n"
    _polls, _answers, (_nodes, table, _outside, by_rx) = report(lines, points, day=(2026, 12, 13))
    assert table[0][2]["a1be79d8"].answers == 1 and table[1][2] == {} and by_rx == 0


def test_without_its_poll_an_answer_falls_back_to_its_receive_time():
    lines = [json.dumps({"event": "rx", "rssi": -90.0, "snr": 5.0, "rx_unix": 1797177725,
                         "frame": {"type": "POLL_RESPONSE", "device_id": "a1be79d8",
                                   "body": {"poll_id": 3, "node_rssi": -92, "node_snr_q4": 20,
                                            "battery_pct": 80}}})]
    points = "distance_m,start,end\n0,18:00:00,18:02:00\n50,18:02:00,18:05:00\n"
    _polls, _answers, (_nodes, table, _outside, by_rx) = report(lines, points, day=(2026, 12, 13))
    assert table[1][2]["a1be79d8"].answers == 1 and by_rx == 1


def test_plot_without_matplotlib_keeps_the_report():
    import builtins
    real_import = builtins.__import__

    def no_matplotlib(name, *a, **kw):
        if name.startswith("matplotlib"):
            raise ImportError(name)
        return real_import(name, *a, **kw)
    builtins.__import__ = no_matplotlib
    try:
        assert rssi_report.plot("x.png", [], [], {}) is False
    finally:
        builtins.__import__ = real_import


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
