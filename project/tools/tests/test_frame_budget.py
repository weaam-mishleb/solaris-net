"""tools/kpi/frame_budget.py: frame sizes, airtime and a day of traffic (SCRUM-30).

    cd project/tools && python3 tests/test_frame_budget.py      # or python3 -m pytest tests
"""

import pathlib
import sys

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from kpi.frame_budget import (MSG, airtime_ms, body, day_of_frames, frame_size, header,  # noqa: E402
                              mqtt_publish_size, on_air_bytes)
from solaris_proto.frame import MSG_IDS, decode  # noqa: E402

SAMPLES = {
    "HEARTBEAT": {},
    "BATTERY_STATUS": {"pct": 64},
    "SENSOR_DATA": {"records": [(1, 1, 2350), (2, 2, 6125), (3, 3, 101300)]},
    "DEVICE_STATUS": {"uptime": 3},
    "NETWORK_STATUS": {},
    "LOCATION": {"lat_e7": 321054000, "lon_e7": 351742000, "alt_m": 640, "fix_age_s": 2},
    "TAG_REPORT": {"lat_e7": 321054000, "lon_e7": 351742000, "fix_age_s": 2,
                   "tags": [(0x7E570000 + i, -60, i) for i in range(5)]},
}


def frame(kind):
    return header(kind, 0xE190D5D7, 9, 1, 50, 1795600000, 3987) + body(kind, **SAMPLES[kind])


def test_frames_follow_the_contract_layout():
    assert frame_size("HEARTBEAT") == 22
    assert frame_size("LOCATION") == 35
    assert frame_size("TAG_REPORT", tags=22) == 165  # the largest frame
    for kind in SAMPLES:
        tags = len(SAMPLES[kind].get("tags", []))
        records = len(SAMPLES[kind].get("records", []))
        assert len(frame(kind)) == frame_size(kind, records=records, tags=tags), kind


def test_frames_decode_with_the_real_codec():
    # Every type the Python codec knows (LOCATION and TAG_REPORT once their PR is merged).
    checked = 0
    for kind in SAMPLES:
        if kind not in MSG_IDS:
            continue
        f = decode(frame(kind))
        assert f["type"] == kind and f["seq"] == 50 and f["device_id"] == "e190d5d7"
        checked += 1
    assert checked >= 5


def test_on_air_size_and_airtime_match_meshcore():
    assert on_air_bytes(22) == 37 and on_air_bytes(41) == 53 and on_air_bytes(165) == 181
    assert round(airtime_ms(on_air_bytes(41), 8, 62.5)) == 468       # LOCATION-sized, today's settings
    assert round(airtime_ms(on_air_bytes(29), 8, 62.5)) == 386       # Gateway ACK
    assert round(airtime_ms(on_air_bytes(22 + 11 + 72, 1), 8, 125)) == 398  # 12 tags at 918 MHz, 1 hop


def test_a_day_follows_the_edge_schedule():
    frames = day_of_frames(nodes=2, interval_s=900, heartbeat_every_n=4, records=3, tags=30,
                           max_tags_per_frame=22, location=True)
    per_node = [f for f in frames if f.node == 0]
    count = {k: sum(1 for f in per_node if f.kind == k) for k in MSG}
    assert count["SENSOR_DATA"] == 96 and count["LOCATION"] == 96
    assert count["BATTERY_STATUS"] == 24 and count["DEVICE_STATUS"] == 1
    assert count["TAG_REPORT"] >= 96                       # about 27 of 30 heard: split into 2 frames
    assert all(len(f.data) <= 165 for f in frames)
    assert all(f.tags <= 22 for f in frames)


def test_json_costs_more_than_the_binary_frame():
    assert mqtt_publish_size("LOCATION") > 4 * frame_size("LOCATION")
    assert mqtt_publish_size("TAG") > 40 * 6  # one JSON message per tag vs 6 bytes in TAG_REPORT


if __name__ == "__main__":
    tests = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
