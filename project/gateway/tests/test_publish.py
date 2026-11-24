"""Gateway publishing loop (gateway/publish.py), without a broker.

    cd project && python gateway/tests/test_publish.py      # or: python -m pytest gateway/tests

A fake `send` collects what would go to the broker, so no Mosquitto is needed.
"""

import json
import pathlib
import sys
from datetime import datetime, timezone

GATEWAY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))

from publish import parse_line, run, vector_lines  # noqa: E402

VECTORS = json.loads((GATEWAY.parent / "firmware" / "test" / "vectors" / "frames.json")
                     .read_text())["vectors"]
HEARTBEAT = next(v["hex"] for v in VECTORS if v.get("frame", {}).get("type") == "HEARTBEAT")
SENSOR = next(v["hex"] for v in VECTORS if v.get("frame", {}).get("type") == "SENSOR_DATA")
TRUNCATED = next(v["hex"] for v in VECTORS if v.get("error") == "truncated")

RX = datetime(2026, 11, 23, 21, 0, 0, tzinfo=timezone.utc)


def collect(lines):
    sent = []
    stats = run(lines, sent.append, clock=lambda: RX, log=lambda _msg: None)
    return sent, stats


def test_parse_line_reads_hex_rssi_snr():
    assert parse_line("0a0b -97 7.5") == (b"\x0a\x0b", -97.0, 7.5)
    assert parse_line("0a0b") == (b"\x0a\x0b", None, None)
    assert parse_line("   # only a comment") is None
    assert parse_line("") is None


def test_heartbeat_line_is_published_with_radio_fields():
    sent, stats = collect([f"{HEARTBEAT} -97 7.5"])
    assert stats.published == 1 and len(sent) == 1
    payload = json.loads(sent[0].payload_bytes())
    assert sent[0].topic.endswith("/heartbeat")
    assert sent[0].qos == 1 and sent[0].retain is True
    assert payload["rssi"] == -97 and payload["snr"] == 7.5
    assert payload["gw_received_at"] == "2026-11-23T21:00:00.000Z"


def test_frame_without_v01_topic_is_skipped_not_sent():
    sent, stats = collect([SENSOR])
    assert sent == [] and stats.skipped == 1 and stats.frames == 1


def test_bad_lines_are_counted_and_the_loop_goes_on():
    sent, stats = collect(["zz-not-hex", TRUNCATED, "# note", "", HEARTBEAT])
    assert stats.bad_frame == 2          # the non-hex line and the truncated frame
    assert stats.frames == 2             # TRUNCATED and HEARTBEAT held frames
    assert stats.published == 1 and len(sent) == 1   # the good frame after them still went out
    assert stats.contract == 0


def test_every_golden_frame_goes_through_without_a_contract_violation():
    sent, stats = collect(vector_lines())
    valid = [v for v in VECTORS if "error" not in v]
    invalid = [v for v in VECTORS if "error" in v]
    assert stats.contract == 0
    assert stats.bad_frame == len(invalid)
    assert stats.published + stats.skipped == len(valid)
    assert stats.published == len(sent) > 0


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
