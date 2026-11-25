"""tools/kpi/link_report.py: delivery, signal and range from the Gateway board's USB log.

    cd project/tools && python3 tests/test_link_report.py      # or python3 -m pytest tests
"""

import json
import pathlib
import sys
from datetime import timedelta

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from kpi.link_report import Point, link_stats, parse_rx, parse_time, range_kpi  # noqa: E402

T0 = 1795600000  # 2026-11-29, a field-test morning


def rx_line(seq, node="e190d5d7", epoch=5, rssi=-80.0, snr=7.5, hops=0, rx_unix=T0, ts=None, kind="HEARTBEAT"):
    frame = {"type": kind, "device_id": node, "msg_id": 1, "epoch": epoch, "seq": seq,
             "timestamp": rx_unix - 1 if ts is None else ts, "body": {}}
    return json.dumps({"event": "rx", "rssi": rssi, "snr": snr, "hops": hops, "rx_ms": 1000 * seq,
                       "rx_unix": rx_unix, "frame": frame})


def frames(lines):
    return [r for r in (parse_rx(l) for l in lines) if r is not None]


def test_only_sink_rx_lines_are_read():
    lines = ["ESP-ROM:esp32s3-20210327", '{"event":"boot","role":"sink"}', '{"event":"rx", broken',
             rx_line(1), json.dumps({"t": 1.5, "board": "sink", "line": rx_line(2)})]
    got = frames(lines)
    assert [r.seq for r in got] == [1, 2]


def test_seq_gap_counts_as_missing():
    rows, _ = link_stats(frames([rx_line(s) for s in (1, 2, 4, 5)]), None)
    assert len(rows) == 1
    assert (rows[0].received, rows[0].missing) == (4, 1)
    assert rows[0].delivery == 80.0


def test_new_epoch_is_a_reboot_not_a_loss():
    lines = [rx_line(9, epoch=5), rx_line(10, epoch=5), rx_line(0, epoch=6), rx_line(1, epoch=6)]
    rows, _ = link_stats(frames(lines), None)
    assert rows[0].missing == 0 and rows[0].delivery == 100.0


def test_nodes_are_counted_apart():
    lines = [rx_line(1, node="aaaa0001"), rx_line(1, node="bbbb0002"), rx_line(3, node="aaaa0001"),
             rx_line(2, node="bbbb0002")]
    rows, _ = link_stats(frames(lines), None)
    by_node = {r.device_id: r for r in rows}
    assert by_node["aaaa0001"].missing == 1
    assert by_node["bbbb0002"].missing == 0


def test_points_split_by_receive_time_and_skip_the_walk_between():
    points = [Point("P1", 100, T0, T0 + 600), Point("P2", 300, T0 + 900, T0 + 1500)]
    lines = [rx_line(1, rx_unix=T0 + 10), rx_line(2, rx_unix=T0 + 40), rx_line(4, rx_unix=T0 + 100),
             rx_line(6, rx_unix=T0 + 700),                     # walking: in no point
             rx_line(9, rx_unix=T0 + 910), rx_line(10, rx_unix=T0 + 940)]
    rows, warnings = link_stats(frames(lines), points)
    assert not warnings
    p1, p2 = rows
    assert (p1.point, p1.received, p1.missing) == ("P1", 3, 1)  # seq 3 lost inside P1
    assert (p2.point, p2.received, p2.missing) == ("P2", 2, 0)  # 7, 8 lost while walking: not P2's
    assert p1.distance_m == 100


def test_range_kpi_is_the_farthest_point_at_or_above_the_threshold():
    points = [Point("P1", 100, T0, T0 + 100), Point("P2", 400, T0 + 200, T0 + 300),
              Point("P3", 800, T0 + 400, T0 + 500)]
    lines = [rx_line(s, rx_unix=T0 + s) for s in range(1, 21)]                 # P1: 20 of 20
    lines += [rx_line(s, rx_unix=T0 + 200 + (s - 100)) for s in range(100, 120) if s != 105]  # P2: 19 of 20
    lines += [rx_line(s, rx_unix=T0 + 400 + s - 200) for s in (200, 203, 206)]  # P3: 3 of 7
    rows, _ = link_stats(frames(lines), points)
    best = range_kpi(rows, 90.0)
    assert best.point == "P2" and best.distance_m == 400
    assert range_kpi(rows, 99.0).point == "P1"


def test_unset_board_clock_falls_back_to_one_window_with_a_warning():
    points = [Point("P1", 100, T0, T0 + 600)]
    rows, warnings = link_stats(frames([rx_line(1, rx_unix=0), rx_line(2, rx_unix=0)]), points)
    assert warnings and rows[0].point == "all" and rows[0].received == 2


def test_signal_hops_and_latency_are_collected():
    lines = [rx_line(1, rssi=-70, snr=9, hops=0, rx_unix=T0 + 3, ts=T0),
             rx_line(2, rssi=-90, snr=5, hops=None, rx_unix=T0 + 5, ts=T0 + 4)]
    row = link_stats(frames(lines), None)[0][0]
    assert row.rssi == [-70.0, -90.0] and row.snr == [9.0, 5.0]
    assert row.hops == {0}                 # unknown hops (direct-routed) is not a hop count
    assert row.latency_s == [3, 1]


def test_points_file_times():
    israel_winter = timedelta(hours=2)
    assert parse_time("1795600000", israel_winter) == 1795600000
    assert parse_time("2026-11-29 10:00", israel_winter) == parse_time("2026-11-29 08:00", timedelta(0))


if __name__ == "__main__":
    tests = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
