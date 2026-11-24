"""Gateway translator vs the shared golden frames and the MQTT contract.

    cd project && python3 gateway/tests/test_translate.py      # or: python3 -m pytest gateway/tests

Inputs are the Mesh layer's golden vectors (firmware/test/vectors/frames.json).
Every message the translator produces must also pass the Data & HA layer's contract
check (contracts/validate_examples.py); translate() enforces that itself.
"""

import copy
import json
import pathlib
import sys
from datetime import datetime, timezone

GATEWAY = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GATEWAY))

from translate import (  # noqa: E402
    STATUS_CLOCK_UNSYNCED, V01_TYPE_FOR_FRAME, ProtocolError, translate, validate_message,
)
from solaris_proto import encode  # noqa: E402  (path set up by translate)

VECTORS = json.loads((GATEWAY.parent / "firmware" / "test" / "vectors" / "frames.json")
                     .read_text())["vectors"]
VALID = [v for v in VECTORS if "error" not in v]
INVALID = [v for v in VECTORS if "error" in v]

RX = datetime(2026, 11, 22, 20, 15, 2, 400000, tzinfo=timezone.utc)
RX_ISO = "2026-11-22T20:15:02.400Z"


def vector(name):
    return next(v for v in VECTORS if v["name"] == name)


def frame_bytes(name, **changes):
    """A golden frame with some header or body fields changed, re-encoded."""
    frame = copy.deepcopy(vector(name)["frame"])
    for key, value in changes.items():
        if key in frame["body"]:
            frame["body"][key] = value
        else:
            frame[key] = value
    return encode(frame)


# --- every golden frame ------------------------------------------------------------------------

def test_every_valid_frame_translates_or_is_skipped_with_a_reason():
    for v in VALID:
        result = translate(bytes.fromhex(v["hex"]), RX)
        mapped = v["frame"]["type"] in V01_TYPE_FOR_FRAME
        if mapped:
            assert len(result.messages) == 1, v["name"]
            assert not result.skipped, v["name"]
        else:
            assert result.messages == [], v["name"]
            assert "no topic in MQTT contract v0.1" in result.skipped, v["name"]


def test_every_message_passes_the_mqtt_contract():
    produced = 0
    for v in VALID:
        for msg in translate(bytes.fromhex(v["hex"]), RX).messages:
            assert validate_message(msg.topic, msg.payload, msg.retain) == [], v["name"]
            assert msg.qos == 1 and msg.retain is True, v["name"]
            produced += 1
    assert produced >= 2  # at least the heartbeat and the battery vector


def test_every_invalid_frame_is_rejected_before_anything_is_published():
    for v in INVALID:
        try:
            translate(bytes.fromhex(v["hex"]), RX)
        except ProtocolError as exc:
            assert str(exc) == v["error"], v["name"]
        else:
            raise AssertionError(f"{v['name']}: accepted, expected {v['error']}")


# --- timestamp_source and gw_received_at (contract v0.1 section 5.5) ---------------------------

def test_node_clock_kept_when_synced():
    msg = translate(bytes.fromhex(vector("battery_status_charging")["hex"]), RX).messages[0]
    assert msg.payload["timestamp"] == "2025-11-24T16:00:00.000Z"  # 1764000000 in the frame
    assert msg.payload["timestamp_source"] == "node"
    assert msg.payload["gw_received_at"] == RX_ISO


def test_clock_unsynced_bit_makes_the_gateway_time_the_timestamp():
    frame = vector("heartbeat_hand_checked")["frame"]
    assert frame["status"] & STATUS_CLOCK_UNSYNCED and frame["timestamp"] != 0  # the case
    msg = translate(bytes.fromhex(vector("heartbeat_hand_checked")["hex"]), RX).messages[0]
    assert msg.payload["timestamp_source"] == "gateway"
    assert msg.payload["timestamp"] == RX_ISO == msg.payload["gw_received_at"]


def test_zero_timestamp_makes_the_gateway_time_the_timestamp():
    msg = translate(frame_bytes("battery_status_charging", timestamp=0), RX).messages[0]
    assert msg.payload["timestamp_source"] == "gateway"
    assert msg.payload["timestamp"] == RX_ISO


def test_receive_time_must_say_its_timezone():
    try:
        translate(bytes.fromhex(vector("battery_status_charging")["hex"]), datetime(2026, 11, 22))
    except ValueError as exc:
        assert "timezone" in str(exc)
    else:
        raise AssertionError("a naive datetime was accepted")


# --- battery -----------------------------------------------------------------------------------

def test_battery_values_are_converted_to_contract_units():
    msg = translate(bytes.fromhex(vector("battery_status_charging")["hex"]), RX).messages[0]
    assert msg.topic == "solaris/nodes/a1b2c3d4/battery"
    assert msg.payload["voltage"] == 3.987  # 3987 mV in the header -> volts
    assert msg.payload["percentage"] == 85


def test_unmeasured_battery_is_not_published_as_zero_volts():
    result = translate(frame_bytes("battery_status_charging", battery_mv=0), RX)
    assert result.messages == []
    assert "battery_mv = 0" in result.skipped


# --- optional link fields ----------------------------------------------------------------------

def test_seq_num_joins_epoch_and_seq():
    # battery_status_charging: epoch 3, seq 42
    msg = translate(bytes.fromhex(vector("battery_status_charging")["hex"]), RX).messages[0]
    assert msg.payload["seq_num"] == 3 * 65536 + 42


def test_seq_num_rises_by_one_across_a_seq_wrap():
    # Firmware (MeshCommBase::takeSeq): after seq 0xFFFF comes epoch + 1, seq 0.
    last = translate(frame_bytes("heartbeat_hand_checked", epoch=5, seq=0xFFFF), RX).messages[0]
    first = translate(frame_bytes("heartbeat_hand_checked", epoch=6, seq=0), RX).messages[0]
    assert first.payload["seq_num"] == last.payload["seq_num"] + 1


def test_seq_num_fits_the_contract_at_its_maximum():
    msg = translate(frame_bytes("heartbeat_hand_checked", epoch=0xFFFF, seq=0xFFFF), RX).messages[0]
    assert msg.payload["seq_num"] == 2**32 - 1   # the contract's upper bound


def test_rssi_and_snr_are_added_when_known():
    msg = translate(bytes.fromhex(vector("battery_status_charging")["hex"]), RX,
                    rssi=-97, snr=6.25).messages[0]
    assert msg.payload["rssi"] == -97 and msg.payload["snr"] == 6.25
    assert validate_message(msg.topic, msg.payload, msg.retain) == []


def test_rssi_and_snr_are_left_out_when_unknown():
    msg = translate(bytes.fromhex(vector("battery_status_charging")["hex"]), RX).messages[0]
    assert "rssi" not in msg.payload and "snr" not in msg.payload


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as exc:  # noqa: BLE001 - report every failure, keep going
            failed += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
