"""Python decoder vs the shared golden vectors (firmware/test/vectors/frames.json).

    cd project/tools && python3 -m pytest tests      # or, without pytest:
    cd project/tools && python3 tests/test_proto_vectors.py
"""

import json
import pathlib
import re
import sys

TOOLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from solaris_proto.frame import MAX_FRAME_SIZE, SENSOR_TYPES, ProtocolError, decode, encode  # noqa: E402

VECTORS = json.loads((TOOLS.parent / "firmware" / "test" / "vectors" / "frames.json").read_text())["vectors"]
VALID = [v for v in VECTORS if "error" not in v]
INVALID = [v for v in VECTORS if "error" in v]


def test_hand_checked_header_bytes():
    # Worked out by hand from the contract table, independent of the codec.
    hand = ("13" "04" "44332211" "0201" "0100" "0200" "00f15365" "10" "0410" "000100")
    vector = next(v for v in VALID if v["name"] == "heartbeat_hand_checked")
    assert vector["hex"] == hand


def test_hand_checked_location_body():
    # Body bytes worked out by hand from the contract (OQ-3), little-endian:
    # lat 31.5590000 -> 315590000 = 0x12CF8570, lon 35.4732000 -> 354732000 = 0x1524C7E0,
    # alt -430 m = 0xFE52, 9 satellites, fix 2 s old.
    hand = "7085cf12" "e0c72415" "52fe" "09" "0200"
    vector = next(v for v in VALID if v["name"] == "location_dead_sea_below_sea_level")
    assert vector["hex"][2:4] == "0a" and vector["hex"][44:] == hand


def test_encoder_refuses_what_the_decoder_rejects():
    location = dict(next(v for v in VALID if v["frame"]["type"] == "LOCATION")["frame"])
    location["body"] = dict(location["body"], satellites=0)  # no fix: never sent
    tags = dict(next(v for v in VALID if v["name"] == "tag_report_three_tags")["frame"])
    tags["body"] = dict(tags["body"], tags=[{"tag_id": "0000a1b2", "rssi": 5, "age_s": 0}])
    for frame in (location, tags):
        try:
            encode(frame)
        except ProtocolError as e:
            assert str(e) == "field_range"
        else:
            raise AssertionError(f"{frame['type']} encoded")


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
        "COMMAND", "ACK", "ERROR", "NETWORK_STATUS", "LOCATION", "TAG_REPORT", "POLL", "POLL_RESPONSE",
        "SENSOR_BATCH"}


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


def _contract_registry():
    """code -> (name, unit) from the sensor type registry table in binary-protocol.md."""
    doc = (TOOLS.parent / "specs" / "001-sensor-mesh-network" / "contracts" / "binary-protocol.md").read_text(
        encoding="utf-8")
    table = doc[doc.index("### Sensor type registry"):]
    rows = re.findall(r"^\| (0x[0-9A-F]{2}) \| (\w+)[^|]*\| ([^|]*?) \|", table, re.M)
    return {int(code, 16): (name, unit) for code, name, unit in rows}


def _cpp_registry():
    """code name -> (name, unit) from kSensorTypes in the C++ codec, with its C string escapes decoded."""
    src = (TOOLS.parent / "firmware" / "lib" / "solaris_protocol" / "src" / "frame.cpp").read_text(encoding="utf-8")
    out = {}
    for const, name, unit in re.findall(r'\{(SENSOR_\w+), "(\w+)", ((?:"[^"]*"\s*)+),', src):
        text = "".join(re.findall(r'"([^"]*)"', unit))
        out[const] = (name, text.encode("latin-1").decode("unicode_escape").encode("latin-1").decode("utf-8"))
    return out


def test_sensor_registry_matches_the_contract():
    # The Gateway publishes these names and units in MQTT v0.1 §3.6, whose validator checks them
    # against the same table, so a codec that drifts from binary-protocol.md breaks the sensor topic.
    contract = _contract_registry()
    assert contract[0x01] == ("temperature", "°C") and contract[0x83] == ("magnetic_field", "µT")
    python = {code: info[:2] for code, info in SENSOR_TYPES.items()}
    assert python == contract
    cpp = _cpp_registry()
    assert sorted(cpp.values()) == sorted(contract.values())


if __name__ == "__main__":
    tests = [obj for name, obj in sorted(globals().items()) if name.startswith("test_")]
    for t in tests:
        t()
    print(f"{len(tests)} tests passed")
