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
        # Exactly one of: messages, or a reason for none.
        assert bool(result.messages) != bool(result.skipped), v["name"]
        if not mapped:
            assert "no topic in MQTT contract v0.1" in result.skipped, v["name"]
        elif v["frame"]["type"] == "SENSOR_BATCH":
            assert len(result.messages) == len(v["frame"]["body"]["samples"]), v["name"]
        elif v["frame"]["type"] != "TAG_REPORT":
            assert len(result.messages) <= 1, v["name"]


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



# --- LOCATION and TAG_REPORT (spec 004 FR-007, contract sections 3.3 and 3.5) ----------------

def test_location_becomes_a_map_position_at_the_fix_time():
    msg = translate(bytes.fromhex(vector("location_dead_sea_below_sea_level")["hex"]), RX).messages[0]
    assert msg.topic == "solaris/nodes/a1b2c3d4/location"
    assert msg.payload["lat"] == 31.559 and msg.payload["lon"] == 35.4732   # lat_e7 / 10^7
    # Sent at 1764000000 (16:00:00) with fix_age_s = 2: the position is from 15:59:58.
    assert msg.payload["timestamp"] == "2025-11-24T15:59:58.000Z"
    assert msg.payload["timestamp_source"] == "node"


def test_location_with_a_stale_fix_is_not_published():
    result = translate(bytes.fromhex(vector("location_stale_southern_western")["hex"]), RX)
    assert result.messages == [] and "stale fix" in result.skipped


def test_location_fix_time_uses_the_gateway_clock_when_the_node_has_none():
    msg = translate(frame_bytes("location_dead_sea_below_sea_level", timestamp=0), RX).messages[0]
    assert msg.payload["timestamp_source"] == "gateway"
    assert msg.payload["timestamp"] == "2026-11-22T20:15:00.400Z"     # RX minus fix_age_s = 2


def test_every_tag_becomes_its_own_message_placed_at_the_hearing_node():
    result = translate(bytes.fromhex(vector("tag_report_three_tags")["hex"]), RX)
    tags = {m.payload["tag_id"]: m for m in result.messages}
    assert set(tags) == {"0000a1b2", "0000a1b3", "deadbeef"}
    first = tags["0000a1b2"]
    assert first.topic == "solaris/tags/0000a1b2/location"
    assert first.payload["heard_by"] == "a1b2c3d4"
    assert first.payload["via"] == ["tag:0000a1b2", "a1b2c3d4", "gateway"]
    assert (first.payload["lat"], first.payload["lon"]) == (31.559, 35.4732)
    assert first.payload["rssi"] == -48                      # BLE at the node, not the LoRa link
    assert first.payload["seq_num"] == 3 * 65536 + 50         # all tags share the frame's seq_num
    assert first.qos == 1 and first.retain is True


def test_tag_time_is_when_the_node_heard_it():
    tags = {m.payload["tag_id"]: m for m in
            translate(bytes.fromhex(vector("tag_report_three_tags")["hex"]), RX).messages}
    assert tags["0000a1b2"].payload["timestamp"] == "2025-11-24T16:00:00.000Z"   # age_s 0
    assert tags["0000a1b3"].payload["timestamp"] == "2025-11-24T15:59:57.000Z"   # age_s 3


def test_tag_accuracy_grows_as_the_ble_signal_weakens():
    tags = {m.payload["tag_id"]: m.payload["accuracy_m"] for m in
            translate(bytes.fromhex(vector("tag_report_three_tags")["hex"]), RX).messages}
    assert tags["0000a1b2"] < tags["0000a1b3"] < tags["deadbeef"]   # -48 < -71 < -90 dBm


def test_tags_without_a_position_or_none_heard_are_not_published():
    for name, why in (("tag_report_no_position", "usable position"), ("tag_report_none_heard", "no tags")):
        result = translate(bytes.fromhex(vector(name)["hex"]), RX)
        assert result.messages == [] and why in result.skipped, name


def test_a_full_tag_report_gives_22_messages():
    assert len(translate(bytes.fromhex(vector("tag_report_max_22_tags")["hex"]), RX).messages) == 22


# --- SENSOR_DATA -> sensors (contract section 3.6, Jira SCRUM-34) -----------------------------

def _readings(name, **changes):
    msg = translate(frame_bytes(name, **changes) if changes else bytes.fromhex(vector(name)["hex"]),
                    RX).messages[0]
    assert msg.topic.endswith("/sensors") and msg.payload["type"] == "sensors"
    return {r["sensor_id"]: r for r in msg.payload["readings"]}


def test_sensor_records_become_readings_with_contract_names_and_units():
    r = _readings("sensor_data_two_records")
    assert r[1] == {"sensor_id": 1, "name": "temperature", "unit": "°C", "value": 23.5}
    assert r[2] == {"sensor_id": 2, "name": "humidity", "unit": "%RH", "value": 61.25}


def test_a_failed_sensor_read_is_null_not_a_number():
    assert _readings("sensor_data_read_failure")[3]["value"] is None


def test_edge_demo_sensor_types_and_an_unknown_type():
    records = [
        {"sensor_id": 4, "sensor_type": 0x80, "raw": 1234},     # altitude 123.4 m
        {"sensor_id": 26, "sensor_type": 0x85, "raw": 125},     # tilt 12.5 deg
        {"sensor_id": 33, "sensor_type": 0x84, "raw": 2705},    # heading 270.5 deg
        {"sensor_id": 30, "sensor_type": 0x83, "raw": -312},    # magnetic field -31.2 uT
        {"sensor_id": 40, "sensor_type": 0x86, "raw": 17},      # not in the registry
    ]
    r = _readings("sensor_data_two_records", records=records)
    assert r[4] == {"sensor_id": 4, "name": "altitude", "unit": "m", "value": 123.4}
    assert r[26]["name"] == "tilt" and r[26]["value"] == 12.5
    assert r[33]["name"] == "heading" and r[33]["value"] == 270.5
    assert r[30]["unit"] == "µT" and r[30]["value"] == -31.2
    assert r[40] == {"sensor_id": 40, "name": "type_86", "unit": "", "value": 17}


def test_a_sensor_message_is_utf8_json():
    msg = translate(bytes.fromhex(vector("sensor_data_two_records")["hex"]), RX).messages[0]
    assert "°C".encode("utf-8") in msg.payload_bytes()


def test_tag_accuracy_bands_hold_the_measured_distances():
    # 2026-11-26 phone-as-tag measurements: each distance must fit inside its accuracy circle.
    from translate import tag_accuracy_m
    measured = [(1, -63), (1, -62), (3, -73), (3, -72), (5, -68), (5, -70),
                (10, -80), (10, -78), (20, -93)]
    for metres, rssi in measured:
        assert tag_accuracy_m(rssi) >= metres, (metres, rssi, tag_accuracy_m(rssi))
    assert tag_accuracy_m(-62) <= 5          # close by: a small circle, not 30 m


# ---- SENSOR_BATCH (SCRUM-37/81): one sensors message per sample, at the sample's time ----

def test_a_batch_becomes_one_sensors_message_per_sample_oldest_first():
    v = vector("sensor_batch_three_samples_changed_only")
    msgs = translate(bytes.fromhex(v["hex"]), RX).messages
    assert [m.topic for m in msgs] == ["solaris/nodes/a1b2c3d4/sensors"] * 3
    sent = datetime.fromtimestamp(v["frame"]["timestamp"], timezone.utc)
    times = [m.payload["timestamp"] for m in msgs]
    from translate import iso_utc
    from datetime import timedelta
    assert times == [iso_utc(sent - timedelta(seconds=a)) for a in (120, 60, 0)]
    assert [len(m.payload["readings"]) for m in msgs] == [3, 1, 2]
    assert msgs[1].payload["readings"] == [{"sensor_id": 1, "name": "temperature", "unit": "°C", "value": 25.41}]
    assert len({m.payload["seq_num"] for m in msgs}) == 1


def test_a_batch_read_failure_is_null_and_ages_count_from_the_gateway_clock_when_unsynced():
    data = frame_bytes("sensor_batch_negative_and_read_failure", status=STATUS_CLOCK_UNSYNCED)
    msgs = translate(data, RX).messages
    assert len(msgs) == 1
    assert msgs[0].payload["timestamp_source"] == "gateway"
    assert msgs[0].payload["timestamp"] == "2026-11-22T20:14:57.400Z"   # RX - 5 s
    readings = msgs[0].payload["readings"]
    assert readings[0]["value"] == -1.012 and readings[2]["value"] is None


def test_the_largest_batch_passes_the_contract():
    msgs = translate(bytes.fromhex(vector("sensor_batch_max_46_records")["hex"]), RX).messages
    assert len(msgs) == 1 and len(msgs[0].payload["readings"]) == 46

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
