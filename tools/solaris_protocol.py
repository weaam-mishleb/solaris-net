"""Solaris Net protocol v1 codec for Python (gateway, tools, tests).

Mirrors lib/solaris_protocol. Spec: docs/mesh/protocol-v1.md.

    python3 tools/solaris_protocol.py            # run the self-test
    python3 tools/solaris_protocol.py 0103014433...   # decode a hex frame
"""

from __future__ import annotations

import json
import struct
import sys

VERSION = 1
HEADER = struct.Struct("<BBBIIHI")  # version, type, flags, src, dst, seq, timestamp
HEADER_SIZE = HEADER.size  # 17
MAX_FRAME_SIZE = 165
MESHCORE_DATA_TYPE = 0xFF53

DEST_GATEWAY = 0x00000000
DEST_BROADCAST = 0xFFFFFFFF

FLAG_ACK_REQUESTED = 0x01
FLAG_HIGH_PRIORITY = 0x02
ATTEMPT_SHIFT = 2
ATTEMPT_MASK = 0x0C

MSG_TYPES = {
    0x01: "sensor_data",
    0x02: "device_status",
    0x03: "battery_status",
    0x04: "heartbeat",
    0x05: "config_update",
    0x06: "command",
    0x07: "ack",
    0x08: "error",
    0x09: "network_status",
    0x0A: "location",
}
MSG_IDS = {name: code for code, name in MSG_TYPES.items()}

SENSOR_KINDS = {
    0: "unknown",
    1: "temperature_c",
    2: "humidity_pct",
    3: "pressure_hpa",
    4: "voltage_v",
    5: "current_ma",
    6: "light_lux",
    255: "generic",
}

MAX_READINGS = 24
MAX_CONFIG_ITEMS = 24
MAX_COMMAND_ARGS = 32
MAX_ERROR_DETAIL = 64

# Fixed-layout bodies: field names in order + struct format.
_FIXED = {
    "device_status": (("fw_major", "fw_minor", "fw_patch", "status_code", "uptime_s", "battery_mv"), "<BBBHIH"),
    "battery_status": (("battery_mv", "percent", "flags"), "<HBB"),
    "heartbeat": (("uptime_s", "battery_mv"), "<IH"),
    "ack": (("acked_seq", "result"), "<HB"),
    "network_status": (
        ("last_rssi_dbm", "last_snr_q4", "rx_count", "tx_count", "fail_count", "neighbor_count"),
        "<hbHHHB",
    ),
    "location": (("lat_e7", "lon_e7", "alt_m", "satellites"), "<iihB"),
}


class ProtocolError(ValueError):
    pass


def _take(buf: bytes, pos: int, fmt: str):
    size = struct.calcsize(fmt)
    if pos + size > len(buf):
        raise ProtocolError("truncated")
    return struct.unpack_from(fmt, buf, pos), pos + size


def decode(data: bytes) -> dict:
    """Decode one frame into a dict. Trailing bytes are ignored."""
    if len(data) < HEADER_SIZE:
        raise ProtocolError("truncated")
    version, mtype, flags, src, dst, seq, ts = HEADER.unpack_from(data, 0)
    if version != VERSION:
        raise ProtocolError("bad_version")
    if mtype not in MSG_TYPES:
        raise ProtocolError("unknown_type")
    name = MSG_TYPES[mtype]
    frame = {
        "type": name,
        "flags": flags,
        "ack_requested": bool(flags & FLAG_ACK_REQUESTED),
        "high_priority": bool(flags & FLAG_HIGH_PRIORITY),
        "attempt": (flags & ATTEMPT_MASK) >> ATTEMPT_SHIFT,
        "src": f"{src:08x}",
        "dst": f"{dst:08x}",
        "seq": seq,
        "timestamp": ts,
    }
    pos = HEADER_SIZE
    body: dict = {}

    if name in _FIXED:
        fields, fmt = _FIXED[name]
        values, pos = _take(data, pos, fmt)
        body = dict(zip(fields, values))
        if name == "battery_status" and body["percent"] > 100 and body["percent"] != 0xFF:
            raise ProtocolError("field_range")
    elif name == "sensor_data":
        (count,), pos = _take(data, pos, "<B")
        if count > MAX_READINGS:
            raise ProtocolError("field_range")
        readings = []
        for _ in range(count):
            (sid, kind, value), pos = _take(data, pos, "<BBf")
            readings.append({"sensor_id": sid, "kind": SENSOR_KINDS.get(kind, str(kind)), "value": value})
        body = {"readings": readings}
    elif name == "config_update":
        (count,), pos = _take(data, pos, "<B")
        if count > MAX_CONFIG_ITEMS:
            raise ProtocolError("field_range")
        items = []
        for _ in range(count):
            (key, value), pos = _take(data, pos, "<Bi")
            items.append({"key": key, "value": value})
        body = {"items": items}
    elif name == "command":
        (cid, arg_len), pos = _take(data, pos, "<BB")
        if arg_len > MAX_COMMAND_ARGS:
            raise ProtocolError("field_range")
        if pos + arg_len > len(data):
            raise ProtocolError("truncated")
        body = {"command_id": cid, "args": data[pos:pos + arg_len].hex()}
    elif name == "error":
        (code, dlen), pos = _take(data, pos, "<HB")
        if dlen > MAX_ERROR_DETAIL:
            raise ProtocolError("field_range")
        if pos + dlen > len(data):
            raise ProtocolError("truncated")
        body = {"error_code": code, "detail": data[pos:pos + dlen].decode("ascii", "replace")}

    frame["body"] = body
    return frame


def encode(msg_type: str, body: dict, *, src: int, dst: int = DEST_GATEWAY, seq: int = 0,
           timestamp: int = 0, flags: int = 0) -> bytes:
    """Encode a frame. `body` uses the same field names decode() returns."""
    if msg_type not in MSG_IDS:
        raise ProtocolError("unknown_type")
    out = bytearray(HEADER.pack(VERSION, MSG_IDS[msg_type], flags, src, dst, seq, timestamp))

    if msg_type in _FIXED:
        fields, fmt = _FIXED[msg_type]
        out += struct.pack(fmt, *(body[f] for f in fields))
    elif msg_type == "sensor_data":
        readings = body["readings"]
        if len(readings) > MAX_READINGS:
            raise ProtocolError("field_range")
        kinds = {v: k for k, v in SENSOR_KINDS.items()}
        out += struct.pack("<B", len(readings))
        for r in readings:
            kind = r["kind"] if isinstance(r["kind"], int) else kinds[r["kind"]]
            out += struct.pack("<BBf", r["sensor_id"], kind, r["value"])
    elif msg_type == "config_update":
        items = body["items"]
        out += struct.pack("<B", len(items))
        for it in items:
            out += struct.pack("<Bi", it["key"], it["value"])
    elif msg_type == "command":
        args = bytes.fromhex(body.get("args", ""))
        out += struct.pack("<BB", body["command_id"], len(args)) + args
    elif msg_type == "error":
        detail = body.get("detail", "").encode("ascii")
        out += struct.pack("<HB", body["error_code"], len(detail)) + detail

    if len(out) > MAX_FRAME_SIZE:
        raise ProtocolError("buffer_too_small")
    return bytes(out)


# Same vectors as test/test_protocol/test_protocol.cpp and the spec.
VECTORS = {
    "battery_status": "0103014433221100000000020100f15365930f5500",
    "sensor_data": "010100d4c3b2a1000000000700000000000201010000bc41020200007542",
}


def _self_test() -> None:
    bat = decode(bytes.fromhex(VECTORS["battery_status"]))
    assert bat["type"] == "battery_status" and bat["src"] == "11223344", bat
    assert bat["seq"] == 0x0102 and bat["timestamp"] == 1700000000 and bat["ack_requested"], bat
    assert bat["body"] == {"battery_mv": 3987, "percent": 85, "flags": 0}, bat
    again = encode("battery_status", bat["body"], src=0x11223344, seq=0x0102,
                   timestamp=1700000000, flags=FLAG_ACK_REQUESTED)
    assert again.hex() == VECTORS["battery_status"], again.hex()

    sen = decode(bytes.fromhex(VECTORS["sensor_data"]))
    assert sen["body"]["readings"][0] == {"sensor_id": 1, "kind": "temperature_c", "value": 23.5}, sen
    assert sen["body"]["readings"][1]["value"] == 61.25, sen
    again = encode("sensor_data", sen["body"], src=0xA1B2C3D4, seq=7)
    assert again.hex() == VECTORS["sensor_data"], again.hex()

    raw = bytes.fromhex(VECTORS["battery_status"])
    for cut in range(len(raw)):
        try:
            decode(raw[:cut])
        except ProtocolError as e:
            assert str(e) == "truncated", (cut, e)
        else:
            raise AssertionError(f"prefix of {cut} bytes decoded")
    assert decode(raw + b"\xee\xee")["body"]["battery_mv"] == 3987  # trailing bytes ignored
    print("solaris_protocol.py self-test: ok")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(json.dumps(decode(bytes.fromhex(sys.argv[1])), indent=2))
    else:
        _self_test()
