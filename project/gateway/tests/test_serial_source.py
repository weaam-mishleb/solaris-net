"""The Gateway board's USB lines -> publish.py (gateway/serial_source.py). No board needed.

    cd project && python gateway/tests/test_serial_source.py      # or: python -m pytest gateway/tests

The sample lines copy the format printed by firmware/src/mesh_test/main.cpp (onFrame) and
firmware/lib/solaris_protocol/src/frame_json.cpp, with frames from the golden vectors.
"""

import io
import json
import pathlib
import sys

GATEWAY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))

from clock import ManualClock  # noqa: E402
from publish import run  # noqa: E402
from serial_source import serial_lines, set_board_time, sink_to_frame_lines  # noqa: E402
from translate import decode  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

VECTORS = json.loads((GATEWAY.parent / "firmware" / "test" / "vectors" / "frames.json")
                     .read_text())["vectors"]
HEARTBEAT = next(v for v in VECTORS if v.get("frame", {}).get("type") == "HEARTBEAT")
BATTERY = next(v for v in VECTORS if v.get("frame", {}).get("type") == "BATTERY_STATUS")
RX = datetime(2026, 11, 24, 8, 0, tzinfo=timezone.utc)


def rx_line(vector, rssi=-97.0, snr=7.25):
    """One line exactly as the board prints it for a received frame."""
    frame = json.dumps(vector["frame"], separators=(",", ":"))
    return (f'{{"event":"rx","rssi":{rssi:.1f},"snr":{snr:.2f},"hops":1,"rx_ms":123456,'
            f'"rx_unix":0,"frame":{frame}}}')


def quiet(_msg):
    pass


def test_rx_line_becomes_the_same_wire_bytes():
    out = list(sink_to_frame_lines([rx_line(HEARTBEAT)], log=quiet))
    assert out == [f"{HEARTBEAT['hex']} -97.0 7.25"]


def test_non_frame_lines_are_ignored():
    noise = [
        "ESP-ROM:esp32s3-20210327",                                   # boot text
        '{"event":"tx","type":"ACK","msg_id":7,"epoch":1,"seq":3,"ack_req":false}',
        '{"event":"delivery","device_id":"f0000001","msg_id":7,"ok":true}',
        '{"event":"time","unix":1795500000}',
        '{"event":"rx","rssi":-97.0,"snr"',                           # cut by a reset
        "",
    ]
    assert list(sink_to_frame_lines(noise, log=quiet)) == []


def test_board_errors_are_reported():
    seen = []
    lines = ['{"event":"rx_error","error":"json_overflow"}', '{"event":"fatal","reason":"radio"}']
    assert list(sink_to_frame_lines(lines, log=seen.append)) == []
    assert len(seen) == 2 and "json_overflow" in seen[0]


def test_raw_lines_are_kept_for_the_field_test_record():
    keep = io.StringIO()
    raw = ["boot text", rx_line(HEARTBEAT)]
    list(sink_to_frame_lines(raw, log=quiet, keep=keep))
    assert keep.getvalue().splitlines() == raw


def test_board_lines_go_all_the_way_to_mqtt_messages():
    raw = ["boot", rx_line(HEARTBEAT, -101.0, -2.5), '{"event":"tx","type":"ACK"}',
           rx_line(BATTERY, -88.0, 9.0)]
    sent = []
    stats = run(sink_to_frame_lines(raw, log=quiet), sent.append, clock=ManualClock(RX),
                log=quiet)
    assert stats.published == 2 and stats.bad_frame == 0 and stats.contract == 0
    first = json.loads(sent[0].payload_bytes())
    assert sent[0].topic.endswith("/heartbeat")
    assert first["rssi"] == -101 and first["snr"] == -2.5
    assert first["device_id"] == decode(bytes.fromhex(HEARTBEAT["hex"]))["device_id"]


def test_a_frame_that_does_not_encode_is_counted_not_fatal():
    broken = json.loads(rx_line(HEARTBEAT))
    broken["frame"]["type"] = "NOT_A_TYPE"
    sent = []
    stats = run(sink_to_frame_lines([json.dumps(broken), rx_line(BATTERY)], log=quiet),
                sent.append, clock=ManualClock(RX), log=quiet)
    assert stats.bad_frame == 1 and stats.published == 1



class FakeLink:
    def __init__(self):
        self.written = b""

    def write(self, data):
        self.written += data

    def flush(self):
        pass


def test_the_board_gets_the_pc_time_as_its_time_command():
    link = FakeLink()
    set_board_time(link, now=lambda: 1795642800.7)
    assert link.written == b"time 1795642800\n"     # the sink's command: time <unix seconds>


def test_the_board_confirming_its_clock_is_reported_not_published():
    seen = []
    out = list(sink_to_frame_lines(['{"event":"time","unix":1795642800}'], log=seen.append))
    assert out == [] and "1795642800" in seen[0]


class ScriptedPort:
    """A fake serial port: gives its lines, then fails as if the cable were pulled."""

    def __init__(self, lines):
        self.lines = [line.encode() + b"\n" for line in lines]
        self.written = b""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def readline(self):
        if not self.lines:
            raise OSError("device disconnected")
        return self.lines.pop(0)

    def write(self, data):
        self.written += data

    def flush(self):
        pass


def test_a_pulled_cable_reconnects_and_the_lines_continue():
    first, second = ScriptedPort(["one", "two"]), ScriptedPort(["three"])
    attempts = [first, OSError("not yet"), OSError("not yet"), second]

    def opener():
        item = attempts.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    seen = []
    lines = serial_lines("COM7", opener=opener, sleep=lambda _s: None, log=seen.append)
    got = [next(lines).strip() for _ in range(3)]
    assert got == ["one", "two", "three"]
    assert any("lost" in m for m in seen) and any("back" in m for m in seen)
    # The board gets the PC's time again after every reconnect (it may have restarted).
    assert first.written.startswith(b"time ") and second.written.startswith(b"time ")


class RawPort(ScriptedPort):
    """Gives raw reads exactly as given: a read without b"\\n" is what pyserial's readline()
    returns when its 1 s timeout runs out mid-line."""

    def __init__(self, reads):
        super().__init__([])
        self.lines = list(reads)


# SCRUM-47: on 30.11 node e0c2a74b's LOCATION (epoch 20, seq 147) reached the PC in two reads,
# cut after "lat_e7":321048650, — both halves were dropped as bad JSON and the frame was lost.
# (Coordinates here are made up; the cut is at the same place.)
CUT_HEAD = ('{"event":"rx","rssi":-102.0,"snr":-7.50,"hops":0,"rx_ms":1563960,'
            '"rx_unix":1796051405,"frame":{"type":"LOCATION","device_id":"e0c2a74b",'
            '"msg_id":54830,"epoch":20,"seq":147,"timestamp":1796051404,"ack_req":false,'
            '"auth":false,"priority":2,"status":0,"battery_mv":4116,"fw_ver":"0.6.0",'
            '"body":{"lat_e7":321000000,')
CUT_TAIL = '"lon_e7":351000000,"alt_m":666,"satellites":17,"fix_age_s":0}}}'


def test_a_line_cut_by_the_read_timeout_is_joined_not_lost():
    port = RawPort([b"", CUT_HEAD.encode(), b"", CUT_TAIL.encode() + b"\n", b"next\n"])
    lines = serial_lines("COM7", set_time=False, opener=lambda: port, sleep=lambda _s: None)
    first = next(lines)
    assert first == CUT_HEAD + CUT_TAIL + "\n"
    assert next(lines) == "next\n"
    frames = list(sink_to_frame_lines([first], log=lambda _m: None))
    assert len(frames) == 1 and decode(bytes.fromhex(frames[0].split()[0]))["seq"] == 147


def test_a_half_line_is_dropped_when_the_cable_is_pulled_mid_line():
    first, second = RawPort([b'{"event":"rx","rssi":']), RawPort([b"three\n"])
    attempts = [first, second]
    seen = []
    lines = serial_lines("COM7", set_time=False, opener=lambda: attempts.pop(0),
                         sleep=lambda _s: None, log=seen.append)
    assert next(lines) == "three\n"            # the half from before the reset is not glued on
    assert any("half line is dropped" in m for m in seen)


def test_endless_bytes_with_no_end_of_line_are_dropped():
    port = RawPort([b"x" * 9000, b"y" * 9000, b"ok\n"])
    seen = []
    lines = serial_lines("COM7", set_time=False, opener=lambda: port, sleep=lambda _s: None,
                         log=seen.append)
    assert next(lines) == "ok\n" and any("no end of line" in m for m in seen)


def test_a_port_that_cannot_open_at_the_start_is_an_error():
    def opener():
        raise OSError("no such port")
    try:
        next(serial_lines("COM9", opener=opener, sleep=lambda _s: None))
    except SystemExit as exc:
        assert "cannot open COM9" in str(exc)
    else:
        raise AssertionError("expected SystemExit")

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
