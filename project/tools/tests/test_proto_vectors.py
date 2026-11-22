"""Python decoder vs the shared golden vectors (firmware/test/vectors/frames.json).

    cd project/tools && python3 -m pytest tests      # or, without pytest:
    cd project/tools && python3 tests/test_proto_vectors.py
"""

import json
import pathlib
import sys

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from solaris_proto.frame import MAX_FRAME_SIZE, ProtocolError, decode, encode  # noqa: E402

VECTORS = json.loads((TOOLS.parent / "firmware" / "test" / "vectors" / "frames.json").read_text())["vectors"]
VALID = [v for v in VECTORS if "error" not in v]
INVALID = [v for v in VECTORS if "error" in v]


def test_hand_checked_header_bytes():
    # Worked out by hand from the contract table, independent of the codec.
    hand = ("13" "04" "44332211" "0201" "0100" "0200" "00f15365" "10" "0410" "000100")
    vector = next(v for v in VALID if v["name"] == "heartbeat_hand_checked")
    assert vector["hex"] == hand


def test_valid_vectors_decode_to_recorded_fields():
    for v in VALID:
        assert decode(bytes.fromhex(v["hex"])) == v["frame"], v["name"]


def test_valid_vectors_round_trip():
    for v in VALID:
        assert encode(v["frame"]).hex() == v["hex"], v["name"]


def test_invalid_vectors_are_rejected_with_the_recorded_reason():
    for v in INVALID:
        try:
            decode(bytes.fromhex(v["hex"]))
        except ProtocolError as e:
            assert str(e) == v["error"], (v["name"], str(e))
        else:
            raise AssertionError(f"{v['name']} decoded")


def test_every_message_type_has_a_vector():
    assert {v["frame"]["type"] for v in VALID} == {
        "SENSOR_DATA", "DEVICE_STATUS", "BATTERY_STATUS", "HEARTBEAT", "CONFIG_UPDATE",
        "COMMAND", "ACK", "ERROR", "NETWORK_STATUS"}


def test_every_valid_vector_fits_meshcore():
    for v in VALID:
        assert len(v["hex"]) // 2 <= MAX_FRAME_SIZE, v["name"]


def test_scaled_sensor_values():
    v = next(v for v in VALID if v["name"] == "sensor_data_two_records")
    temp, hum = v["frame"]["body"]["records"]
    assert (temp["name"], temp["value"]) == ("temperature", 23.5)
    assert (hum["name"], hum["value"]) == ("humidity", 61.25)
    fail = next(v for v in VALID if v["name"] == "sensor_data_read_failure")
    assert fail["frame"]["body"]["records"][0]["value"] is None


if __name__ == "__main__":
    tests = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
