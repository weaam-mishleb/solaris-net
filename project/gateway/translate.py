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
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "tools"))
sys.path.insert(0, str(PROJECT / "contracts"))
from solaris_proto import ProtocolError, decode  # noqa: E402
from validate_examples import TOPIC_TEMPLATE, load_schema, validate_message  # noqa: E402

# seq_num = epoch * SEQ_PER_EPOCH + seq (contract v0.1 §5.5, Q2). The firmware moves to
# epoch + 1 when seq passes 0xFFFF, so the value rises by 1 per message, also across a wrap.
SEQ_PER_EPOCH = 65536

# Binary protocol status bit 4 (specs/001-sensor-mesh-network/contracts/binary-protocol.md).
STATUS_CLOCK_UNSYNCED = 0x10

# Binary frame type -> v0.1 MQTT type. Anything missing here is not published.
V01_TYPE_FOR_FRAME = {
    "HEARTBEAT": "heartbeat",
    "BATTERY_STATUS": "battery",
}

_SCHEMA = load_schema()


@dataclass
class MqttMessage:
    """One message, ready to publish. v0.1: every message is QoS 1 with retain."""

    topic: str
    payload: dict
    qos: int = 1
    retain: bool = True

    def payload_bytes(self) -> bytes:
        return json.dumps(self.payload, separators=(",", ":")).encode()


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
        timestamp = iso_utc(datetime.fromtimestamp(frame["timestamp"], timezone.utc))
        timestamp_source = "node"
    else:
        timestamp = iso_utc(received_at)
        timestamp_source = "gateway"

    payload = {
        "device_id": frame["device_id"],
        "type": mqtt_type,
        "timestamp": timestamp,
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

    message = MqttMessage(topic=TOPIC_TEMPLATE.format(device_id=frame["device_id"], type=mqtt_type),
                          payload=payload)

    errors = validate_message(message.topic, message.payload, message.retain, _SCHEMA)
    if errors:
        raise ContractViolation("; ".join(f"{f}: {m}" for f, m in errors))

    result.messages.append(message)
    return result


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
