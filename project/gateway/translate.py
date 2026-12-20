"""
translate.py - turn one radio frame into the MQTT messages the Gateway publishes.

    radio bytes -> decode (Mesh layer) -> translate (this file) -> topic + JSON (Data & HA layer)

This is the core of the Gateway. It owns no format of its own:
  * the binary frame is decoded by tools/solaris_proto (Weaam, Mesh layer)
  * topics and payload rules come from contracts/validate_examples.py (Ron, Data & HA)
Every message is checked against the MQTT contract before it is returned, so the
Gateway cannot publish anything the contract forbids (constitution I and III).

Contract v0.1 has two uplink types this can produce:
    HEARTBEAT       -> solaris/nodes/<device_id>/heartbeat
    BATTERY_STATUS  -> solaris/nodes/<device_id>/battery
Every other frame type has no v0.1 topic yet, and produces no message.

Command line (from project/), for checking a frame by hand:
    python gateway/translate.py 13044433221102010100020000f15365100410000100
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "contracts"))
from solaris_proto import ProtocolError, decode  # noqa: E402
from validate_examples import (  # noqa: E402
    SENSOR_UNITS, TAG_TOPIC_TEMPLATE, TOPIC_TEMPLATE, load_schema, validate_message,
)

# seq_num = epoch * SEQ_PER_EPOCH + seq (contract v0.1 §5.5, Q2). The firmware moves to
# epoch + 1 when seq passes 0xFFFF, so the value rises by 1 per message, also across a wrap.
SEQ_PER_EPOCH = 65536

# Binary protocol status bit 4 (specs/001-sensor-mesh-network/contracts/binary-protocol.md).
STATUS_CLOCK_UNSYNCED = 0x10

# Binary frame type -> v0.1 MQTT type. Anything missing here is not published.
V01_TYPE_FOR_FRAME = {
    "HEARTBEAT": "heartbeat",
    "BATTERY_STATUS": "battery",
    "LOCATION": "location",
    "TAG_REPORT": "location",      # one solaris/tags/<tag_id>/location message per tag (section 3.5)
    "SENSOR_DATA": "sensors",      # one message with every record of the frame (section 3.6)
    "SENSOR_BATCH": "sensors",     # one message per sample, at its own time (SCRUM-37/81)
}

# SensorRecord value that means "the read failed" (binary-protocol.md); published as null.
SENSOR_READ_FAILURE = -(2**31)

# fix_age_s = 65535: the fix is that old or older, so the position is not usable
# (binary-protocol.md, Position fields). No position is published from it.
FIX_AGE_STALE = 0xFFFF

# BLE signal strength at the hearing node -> how far the tag may be from that node, in
# metres (contract section 3.5, accuracy_m): an upper bound, so the circle on the map holds
# the tag. First calibration, 2026-11-26: a phone in iBeacon mode (the field test's tags) and
# edge_demo node 631fb25d outdoors, distances estimated by eye (no tape measure): 1 m -62/-63, 2-3 m -72/-73, 5 m -68/-70, 10 m -78/-80,
# 20 m -93 dBm (docs/validation/2026-11-26-gateway-tags.md). BLE RSSI varies by about
# 10 dB at one distance (phone orientation, hand, body), so the bands overlap on purpose.
# A dedicated beacon transmits stronger: re-measure if the tags change.
TAG_ACCURACY_M = ((-65, 3), (-75, 8), (-85, 15), (-95, 25))
TAG_ACCURACY_FAR_M = 40


def tag_accuracy_m(rssi: int) -> int:
    for weakest, metres in TAG_ACCURACY_M:
        if rssi >= weakest:
            return metres
    return TAG_ACCURACY_FAR_M

_SCHEMA = load_schema()


@dataclass
class MqttMessage:
    """One message, ready to publish. v0.1: every message is QoS 1 with retain."""

    topic: str
    payload: dict
    qos: int = 1
    retain: bool = True

    def payload_bytes(self) -> bytes:
        return json.dumps(self.payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


@dataclass
class Translation:
    """What translate() did with one frame. `skipped` says why when nothing came out."""

    frame: dict
    messages: list[MqttMessage] = field(default_factory=list)
    skipped: str = ""


class ContractViolation(ValueError):
    """The Gateway built a message its own contract rejects. A bug here, never the node's fault."""


def iso_utc(moment: datetime) -> str:
    """UTC ISO-8601 with milliseconds and Z, the format the contract uses for times."""
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def node_clock_known(frame: dict) -> bool:
    """False when the node's own timestamp cannot be trusted (contract v0.1 section 5.5)."""
    return frame["timestamp"] != 0 and not frame["status"] & STATUS_CLOCK_UNSYNCED


def seq_num(frame: dict) -> int:
    """Per-node message number for MQTT: epoch (cold-boot counter) and seq in one integer."""
    return frame["epoch"] * SEQ_PER_EPOCH + frame["seq"]


def translate(data: bytes, received_at: datetime,
              rssi: int | None = None, snr: float | None = None) -> Translation:
    """
    Translate one frame.

    data         the frame exactly as it came off the radio
    received_at  when the Gateway received it (Mesh Comm API RxInfo); must be timezone-aware
    rssi, snr    last-hop link quality from RxInfo, if known

    Raises ProtocolError for a malformed frame, and ContractViolation if the result
    would break the MQTT contract.
    """
    if received_at.tzinfo is None:
        raise ValueError("received_at must be timezone-aware, e.g. datetime.now(timezone.utc)")

    frame = decode(data)
    result = Translation(frame=frame)

    mqtt_type = V01_TYPE_FOR_FRAME.get(frame["type"])
    if mqtt_type is None:
        result.skipped = f"{frame['type']} has no topic in MQTT contract v0.1"
        return result

    # Which clock is the measurement time from? Never replace it silently.
    if node_clock_known(frame):
        base_time = datetime.fromtimestamp(frame["timestamp"], timezone.utc)
        timestamp_source = "node"
    else:
        base_time = received_at
        timestamp_source = "gateway"

    if frame["type"] == "TAG_REPORT":
        return _tag_messages(frame, result, base_time, timestamp_source, received_at)

    timestamp = base_time
    payload = {
        "device_id": frame["device_id"],
        "type": mqtt_type,
        "timestamp": "",
        "timestamp_source": timestamp_source,
        "gw_received_at": iso_utc(received_at),
        "fw_ver": frame["fw_ver"],
        "seq_num": seq_num(frame),
    }
    if rssi is not None:
        payload["rssi"] = int(rssi)
    if snr is not None:
        payload["snr"] = float(snr)

    if mqtt_type == "battery":
        # 0 mV means "not measured". Publishing 0 V would raise a false critical-battery alert.
        if frame["battery_mv"] == 0:
            result.skipped = "BATTERY_STATUS without a voltage (battery_mv = 0, not measured)"
            return result
        payload["voltage"] = frame["battery_mv"] / 1000
        payload["percentage"] = frame["body"]["pct"]

    if mqtt_type == "location":
        body = frame["body"]
        if body["fix_age_s"] >= FIX_AGE_STALE:
            result.skipped = "LOCATION with a stale fix (fix_age_s = 65535), position not usable"
            return result
        # The measurement time of a position is when the GPS fixed it, not when it was sent.
        timestamp = base_time - timedelta(seconds=body["fix_age_s"])
        payload["lat"] = round(body["lat_e7"] / 1e7, 7)
        payload["lon"] = round(body["lon_e7"] / 1e7, 7)

    if frame["type"] == "SENSOR_BATCH":
        # Each sample was measured age_s seconds before the frame's timestamp. Oldest first, so
        # HQ gets them in time order. They share the frame's seq_num (one frame on the air).
        for sample in sorted(frame["body"]["samples"], key=lambda s: -s["age_s"]):
            message = dict(payload, readings=[_reading(r) for r in sample["records"]],
                           timestamp=iso_utc(base_time - timedelta(seconds=sample["age_s"])))
            _add(result, MqttMessage(
                topic=TOPIC_TEMPLATE.format(device_id=frame["device_id"], type=mqtt_type), payload=message))
        return result

    if mqtt_type == "sensors":
        readings = [_reading(r) for r in frame["body"]["records"]]
        if not readings:
            result.skipped = "SENSOR_DATA with no records"
            return result
        payload["readings"] = readings

    payload["timestamp"] = iso_utc(timestamp)
    _add(result, MqttMessage(
        topic=TOPIC_TEMPLATE.format(device_id=frame["device_id"], type=mqtt_type), payload=payload))
    return result


def _tag_messages(frame: dict, result: Translation, base_time: datetime, timestamp_source: str,
                  received_at: datetime) -> Translation:
    """TAG_REPORT -> one solaris/tags/<tag_id>/location message per tag (contract section 3.5).
    Each tag is placed at the hearing node's position: "near the node that heard it"."""
    body = frame["body"]
    if body["fix_age_s"] >= FIX_AGE_STALE:
        result.skipped = "TAG_REPORT without a usable position (fix_age_s = 65535), tags not placed"
        return result
    if not body["tags"]:
        result.skipped = "TAG_REPORT with no tags heard"
        return result
    node = frame["device_id"]
    for tag in body["tags"]:
        payload = {
            "tag_id": tag["tag_id"],
            "type": "location",
            # When the node heard the tag: its time minus the record's age_s.
            "timestamp": iso_utc(base_time - timedelta(seconds=tag["age_s"])),
            "timestamp_source": timestamp_source,
            "lat": round(body["lat_e7"] / 1e7, 7),
            "lon": round(body["lon_e7"] / 1e7, 7),
            "accuracy_m": tag_accuracy_m(tag["rssi"]),
            "heard_by": node,
            "rssi": tag["rssi"],               # the tag's BLE signal at the node, not the LoRa link
            "via": [f"tag:{tag['tag_id']}", node, "gateway"],
            "seq_num": seq_num(frame),
            "gw_received_at": iso_utc(received_at),
        }
        _add(result, MqttMessage(
            topic=TAG_TOPIC_TEMPLATE.format(tag_id=tag["tag_id"], type="location"), payload=payload))
    return result


def _reading(record: dict) -> dict:
    """One SensorRecord -> one readings[] entry (contract section 3.6). The name and unit come
    from the contract's registry table (SENSOR_UNITS), so the units are the MQTT ones (e.g. °C)."""
    name = record["name"]
    if name in SENSOR_UNITS:
        value = record["value"]                 # already scaled by the codec; None = failed read
        unit = SENSOR_UNITS[name]
    else:                                       # a type this Gateway does not know: raw value
        name = f"type_{record['sensor_type']:02x}"
        unit = ""
        value = None if record["raw"] == SENSOR_READ_FAILURE else record["raw"]
    return {"sensor_id": record["sensor_id"], "name": name, "unit": unit, "value": value}


def _add(result: Translation, message: MqttMessage) -> None:
    """Check one message against the MQTT contract, then keep it."""
    errors = validate_message(message.topic, message.payload, message.retain, _SCHEMA)
    if errors:
        raise ContractViolation(f"{message.topic}: " + "; ".join(f"{f}: {m}" for f, m in errors))
    result.messages.append(message)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        result = translate(bytes.fromhex(argv[0]), datetime.now(timezone.utc))
    except (ValueError, ProtocolError) as exc:
        print(f"rejected: {exc}")
        return 1

    print(f"frame: {result.frame['type']} from {result.frame['device_id']}")
    if result.skipped:
        print(f"not published: {result.skipped}")
    for msg in result.messages:
        print(f"topic: {msg.topic}  (qos {msg.qos}, retain {msg.retain})")
        print(json.dumps(msg.payload, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
