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

from clock import ManualClock  # noqa: E402
from publish import SendFailed, parse_line, run, vector_lines  # noqa: E402
import publish  # noqa: E402
from translate import translate  # noqa: E402
from solaris_proto import encode  # noqa: E402

VECTORS = json.loads((GATEWAY.parent / "firmware" / "test" / "vectors" / "frames.json")
                     .read_text())["vectors"]
HEARTBEAT = next(v["hex"] for v in VECTORS if v.get("frame", {}).get("type") == "HEARTBEAT")
SENSOR = next(v["hex"] for v in VECTORS if v.get("frame", {}).get("type") == "NETWORK_STATUS")  # no v0.1 topic
TRUNCATED = next(v["hex"] for v in VECTORS if v.get("error") == "truncated")

RX = datetime(2026, 11, 23, 21, 0, 0, tzinfo=timezone.utc)


def collect(lines):
    sent = []
    stats = run(lines, sent.append, clock=ManualClock(RX), log=lambda _msg: None)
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
    with_messages = sum(1 for v in valid if translate(bytes.fromhex(v["hex"]), RX).messages)
    assert with_messages + stats.skipped == len(valid)   # every valid frame: messages or a reason
    assert stats.published == len(sent) > with_messages  # a TAG_REPORT gives several messages



# --- clock rule: hold frames until the receiving device's clock is synced (§5.5) --------------

BATTERY = next(v["hex"] for v in VECTORS if v.get("frame", {}).get("type") == "BATTERY_STATUS")
SYNC = datetime(2026, 11, 24, 7, 0, 30, tzinfo=timezone.utc)


def timed(clock, steps):
    """Yield lines while moving the clock: steps are (seconds to wait first, line or callable)."""
    for wait, item in steps:
        clock.advance(wait)
        if callable(item):
            item()
        else:
            yield item


def test_unsynced_frames_wait_then_go_out_in_order_with_their_real_receive_time():
    clock = ManualClock()                     # not synced
    sent = []
    steps = [(0, HEARTBEAT), (10, BATTERY),   # received at mono 0 and 10, while unsynced
             (20, lambda: clock.sync(SYNC)),  # mono 30: GPS fix, wall time is SYNC
             (5, SENSOR)]                     # the next frame triggers the flush
    stats = run(timed(clock, steps), sent.append, clock=clock, log=lambda _m: None)
    assert [m.topic.rsplit("/", 1)[1] for m in sent] == ["heartbeat", "battery"]
    got = [json.loads(m.payload_bytes())["gw_received_at"] for m in sent]
    assert got == ["2026-11-24T07:00:00.000Z", "2026-11-24T07:00:10.000Z"]   # SYNC - 30 s, - 20 s
    assert stats.held == 2 and stats.held_at_exit == 0


def test_nothing_is_published_with_an_unsynced_clock():
    clock = ManualClock()
    sent = []
    stats = run([HEARTBEAT, BATTERY], sent.append, clock=clock, log=lambda _m: None)
    assert sent == [] and stats.held == 2 and stats.held_at_exit == 2   # counted as lost


def test_full_hold_buffer_drops_the_oldest_and_counts_it():
    clock = ManualClock()
    sent = []
    steps = [(1, HEARTBEAT), (1, BATTERY), (1, HEARTBEAT), (1, lambda: clock.sync(SYNC)),
             (1, SENSOR)]
    stats = run(timed(clock, steps), sent.append, clock=clock, log=lambda _m: None, capacity=2)
    assert stats.dropped_full == 1
    assert [m.topic.rsplit("/", 1)[1] for m in sent] == ["battery", "heartbeat"]   # oldest gone


def test_bad_frame_is_dropped_at_once_even_while_unsynced():
    clock = ManualClock()
    stats = run([TRUNCATED], [].append, clock=clock, log=lambda _m: None)
    assert stats.bad_frame == 1 and stats.held == 0 and stats.held_at_exit == 0


# --- outage buffer: the broker goes away and comes back ---------------------------------------

class Broker:
    """A fake broker that can be switched off. Records what it accepted."""

    def __init__(self):
        self.up = True
        self.got = []

    def send(self, message):
        if not self.up:
            raise SendFailed("broker down")
        self.got.append(json.loads(message.payload_bytes())["gw_received_at"])


def switch(broker, up):
    def flip():
        broker.up = up
    return flip


def test_messages_wait_during_an_outage_and_go_out_in_order():
    clock, broker = ManualClock(RX), Broker()
    steps = [(0, HEARTBEAT), (1, switch(broker, False)), (1, BATTERY), (1, HEARTBEAT),
             (1, switch(broker, True)), (1, HEARTBEAT)]
    stats = run(timed(clock, steps), broker.send, clock=clock, log=lambda _m: None)
    assert broker.got == ["2026-11-23T21:00:00.000Z", "2026-11-23T21:00:02.000Z",
                          "2026-11-23T21:00:03.000Z", "2026-11-23T21:00:05.000Z"]   # all, in order
    assert stats.published == 4 and stats.queued == 2 and stats.unsent_at_exit == 0


def test_messages_still_waiting_when_stopped_are_counted():
    clock, broker = ManualClock(RX), Broker()
    broker.up = False
    stats = run([HEARTBEAT, BATTERY], broker.send, clock=clock, log=lambda _m: None)
    assert broker.got == [] and stats.unsent_at_exit == 2 and stats.published == 0
    assert stats.queued == 2


def test_full_outage_buffer_drops_the_oldest_and_counts_it():
    clock, broker = ManualClock(RX), Broker()
    steps = [(0, switch(broker, False)), (1, HEARTBEAT), (1, BATTERY), (1, HEARTBEAT),
             (1, switch(broker, True)), (1, SENSOR)]          # SENSOR: no message, just a flush
    stats = run(timed(clock, steps), broker.send, clock=clock, log=lambda _m: None,
                outbox_capacity=2)
    assert stats.dropped_outbox == 1
    assert broker.got == ["2026-11-23T21:00:02.000Z", "2026-11-23T21:00:03.000Z"]  # oldest gone


# --- tag publisher rule (contract section 3.5): only a newer sighting is published -------------

def _tag_frame(age_s):
    frame = next(v["frame"] for v in VECTORS if v.get("name") == "tag_report_three_tags")
    frame = json.loads(json.dumps(frame))
    frame["body"]["tags"] = [{"tag_id": "0000a1b2", "rssi": -50, "age_s": age_s}]
    return encode(frame).hex()


def test_an_older_tag_sighting_is_not_published_over_a_newer_one():
    sent = []
    # Same node time; the second report heard the tag 5 s earlier than the first one did.
    stats = run([_tag_frame(0), _tag_frame(5), _tag_frame(0)], sent.append,
                clock=ManualClock(RX), log=lambda _m: None)
    assert len(sent) == 1 and stats.older_tags == 2

# ---- --credentials FILE (SCRUM-74) -----------------------------------------------------

def _creds(tmp, text):
    path = pathlib.Path(tmp) / "hq-mqtt.env"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _args(**kw):
    import argparse
    base = {"host": "env-host", "port": 1999, "user": "env-user", "password": "env-secret"}
    base.update(kw)
    return argparse.Namespace(**base)


def test_credentials_file_replaces_the_environment_and_never_prints_the_password():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = _creds(tmp, "# server\nexport SOLARIS_MQTT_HOST=solaris-hq\nSOLARIS_MQTT_PORT=1883\n"
                           "SOLARIS_MQTT_USER=publisher\nSOLARIS_MQTT_PASSWORD='s3cr=t'\n")
        args = _args()
        notes = publish.apply_credentials(args, path, ["--credentials", path])
    assert (args.host, args.port, args.user, args.password) == (
        "solaris-hq", 1883, "publisher", "s3cr=t")
    assert notes[0].startswith("broker solaris-hq:1883 as publisher") and "s3cr" not in notes[0]


def test_a_flag_typed_on_the_command_line_still_wins():
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        path = _creds(tmp, "SOLARIS_MQTT_HOST=solaris-hq\nSOLARIS_MQTT_USER=publisher\n"
                           "SOLARIS_MQTT_PASSWORD=x\n")
        args = _args(host="localhost")
        publish.apply_credentials(args, path, ["--host", "localhost", "--credentials", path])
    assert args.host == "localhost" and args.user == "publisher" and args.port == 1883


def test_user_and_password_must_both_come_from_the_file():
    import tempfile
    for text, why in (("SOLARIS_MQTT_USER=publisher\n", "PASSWORD"),
                      ("SOLARIS_MQTT_USR=publisher\nSOLARIS_MQTT_PASSWORD=x\n", "expected one of"),
                      ("SOLARIS_MQTT_USER=p\nSOLARIS_MQTT_PASSWORD=x\nSOLARIS_MQTT_PORT=abc\n",
                       "number")):
        with tempfile.TemporaryDirectory() as tmp:
            try:
                publish.read_credentials(_creds(tmp, text))
            except ValueError as exc:
                assert why in str(exc), (why, exc)
                continue
        raise AssertionError(f"expected a refusal: {why}")


def test_a_credentials_file_inside_the_repository_gets_a_warning():
    path = publish.PROJECT / "gateway" / "tests" / "_tmp_creds.env"
    path.write_text("SOLARIS_MQTT_USER=p\nSOLARIS_MQTT_PASSWORD=x\n", encoding="utf-8")
    try:
        notes = publish.apply_credentials(_args(), str(path), [])
    finally:
        path.unlink()
    assert any("inside the repository" in n for n in notes)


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
