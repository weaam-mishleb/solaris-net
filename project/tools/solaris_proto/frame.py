"""Solaris Protocol v1 codec for Python: the mirror of firmware/lib/solaris_protocol.

Contract: specs/001-sensor-mesh-network/contracts/binary-protocol.md.
Golden vectors: firmware/test/vectors/frames.json (checked by tools/tests/test_proto_vectors.py).

    python3 -m solaris_proto <hex>     # decode one frame (run from project/tools)
"""

from __future__ import annotations

import struct

VERSION = 1
HEADER = struct.Struct("<BBIHHHIBH3s")  # ver_flags, msg_type, device_id, msg_id, epoch, seq, ts, status, batt, fw
HEADER_SIZE = HEADER.size  # 22
AUTH_TAG_SIZE = 8
MAX_FRAME_SIZE = 165  # measured MeshCore limit, see the contract's open questions
MAX_BODY_SIZE = MAX_FRAME_SIZE - HEADER_SIZE
MAX_SENSOR_RECORDS = (MAX_BODY_SIZE - 1) // 6  # 23
TAG_REPORT_FIXED_SIZE = 11  # lat_e7, lon_e7, fix_age_s, count
MAX_TAG_RECORDS = (MAX_BODY_SIZE - TAG_REPORT_FIXED_SIZE) // 6  # 22
# SENSOR_BATCH (0x0E): sample_count:u8, then per sample age_s:varint, count:u8 and
# count x (sensor_id:u8, sensor_type:u8, value:zigzag varint). See the contract.
MAX_BATCH_SAMPLES = 16
MAX_BATCH_RECORDS = (MAX_BODY_SIZE - 3) // 3  # 46
MAX_BATCH_AGE_S = 0xFFFF
MAX_LAT_E7 = 900_000_000  # degrees x 10^7
MAX_LON_E7 = 1_800_000_000
FIX_AGE_STALE = 0xFFFF  # fix_age_s: this old or older
MESHCORE_DATA_TYPE = 0xFF53

FLAG_ACK_REQ = 0x08
FLAG_AUTH = 0x04
PRIORITY_MASK = 0x03

MSG_TYPES = {
    0x01: "SENSOR_DATA",
    0x02: "DEVICE_STATUS",
    0x03: "BATTERY_STATUS",
    0x04: "HEARTBEAT",
    0x05: "CONFIG_UPDATE",
    0x06: "COMMAND",
    0x07: "ACK",
    0x08: "ERROR",
    0x09: "NETWORK_STATUS",
    0x0A: "LOCATION",
    0x0B: "TAG_REPORT",
    0x0C: "POLL",           # polling demo (SCRUM-62): Gateway -> every node
    0x0D: "POLL_RESPONSE",  # polling demo (SCRUM-62): node -> Gateway
    0x0E: "SENSOR_BATCH",   # SCRUM-37/81: compact SENSOR_DATA, several samples per frame
}
BROADCAST_DEVICE_ID = "ffffffff"  # header device_id of a POLL
BATTERY_PCT_UNKNOWN = 255         # POLL_RESPONSE with no battery reading
MSG_IDS = {name: code for code, name in MSG_TYPES.items()}
AUTH_REQUIRED = {"CONFIG_UPDATE", "COMMAND"}
DEFAULT_PRIORITY = {"ERROR": 0, "CONFIG_UPDATE": 1, "COMMAND": 1, "ACK": 1, "HEARTBEAT": 3, "NETWORK_STATUS": 3,
                    "LOCATION": 3, "POLL": 1, "POLL_RESPONSE": 1}
DEFAULT_ACK = {"CONFIG_UPDATE", "COMMAND", "ERROR"}

# code: (name, unit, scale exponent, valid min, valid max)
SENSOR_TYPES = {
    0x01: ("temperature", "\u00b0C", -2, -40.0, 85.0),     # °C, as binary-protocol.md and MQTT v0.1 §3.6
    0x02: ("humidity", "%RH", -2, 0.0, 100.0),
    0x03: ("pressure", "hPa", -2, 300.0, 1100.0),
    0x04: ("illuminance", "lx", 0, 0.0, 120000.0),
    0x05: ("soil_moisture", "%", -1, 0.0, 100.0),
    0x06: ("voltage", "V", -3, 0.0, 30.0),
    # Project types: the T-Beam Supreme's on-board sensors (Edge field demo)
    0x80: ("altitude", "m", -1, -500.0, 9000.0),
    0x81: ("acceleration", "g", -3, -16.0, 16.0),
    0x82: ("angular_rate", "deg/s", -1, -2048.0, 2048.0),
    0x83: ("magnetic_field", "\u00b5T", -1, -3000.0, 3000.0),  # µT (U+00B5, micro sign)
    0x84: ("heading", "deg", -1, 0.0, 360.0),
    0x85: ("tilt", "deg", -1, 0.0, 180.0),
}
SENSOR_READ_FAILURE = -(2**31)

# Fixed-size bodies: field names + struct format.
_FIXED = {
    "DEVICE_STATUS": (("reset_reason", "uptime_s", "free_heap", "state"), "<BIIB"),
    "BATTERY_STATUS": (("pct", "charging", "solar_mv"), "<BBH"),
    "HEARTBEAT": ((), "<"),
    "ERROR": (("ref_msg_id", "code", "detail"), "<HHH"),
    "NETWORK_STATUS": (("hops", "rssi", "snr_q4", "neighbor_count", "tx_retries", "tx_drops"), "<BbbBHH"),
    "LOCATION": (("lat_e7", "lon_e7", "alt_m", "satellites", "fix_age_s"), "<iihBH"),
    "POLL": (("poll_id",), "<I"),
    "POLL_RESPONSE": (("poll_id", "node_rssi", "node_snr_q4", "battery_pct"), "<IbbB"),
}


class ProtocolError(ValueError):
    """`str(err)` is the reason, matching the C++ resultName()."""


def _tlv_items(tlv: bytes) -> list[dict]:
    items, i = [], 0
    while i < len(tlv):
        if i + 2 > len(tlv) or i + 2 + tlv[i + 1] > len(tlv):
            raise ProtocolError("bad_length")
        items.append({"tag": tlv[i], "value": tlv[i + 2:i + 2 + tlv[i + 1]].hex()})
        i += 2 + tlv[i + 1]
    return items


def _valid_position(b: dict) -> bool:
    return -MAX_LAT_E7 <= b["lat_e7"] <= MAX_LAT_E7 and -MAX_LON_E7 <= b["lon_e7"] <= MAX_LON_E7


def _check_fields(name: str, b: dict) -> None:
    """Field rules shared by decode() and encode(), as in the C++ codec."""
    if name == "BATTERY_STATUS" and b["pct"] > 100:
        raise ProtocolError("field_range")
    if name == "POLL_RESPONSE" and 100 < b["battery_pct"] != BATTERY_PCT_UNKNOWN:
        raise ProtocolError("field_range")
    if name == "LOCATION" and (b["satellites"] < 1 or not _valid_position(b)):
        raise ProtocolError("field_range")  # satellites = 0 means "no fix": never sent
    if name == "TAG_REPORT":
        if len(b["tags"]) > MAX_TAG_RECORDS or not _valid_position(b):
            raise ProtocolError("field_range")
        if any(not -127 <= t["rssi"] <= 0 for t in b["tags"]):
            raise ProtocolError("field_range")


def _zigzag(v: int) -> int:
    return ((v << 1) ^ (v >> 31)) & 0xFFFFFFFF


def _unzigzag(z: int) -> int:
    return (z >> 1) ^ -(z & 1)


def _varint(v: int) -> bytes:
    out = bytearray()
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)
    return bytes(out)


def _read_varint(body: bytes, pos: int) -> tuple[int, int]:
    """Shortest-form unsigned LEB128, at most 5 bytes / 32 bits, as the C++ Reader::varint()."""
    v = 0
    for i in range(5):
        if pos >= len(body):
            raise ProtocolError("bad_length")
        b = body[pos]
        pos += 1
        if i == 4 and b & 0xF0:
            raise ProtocolError("bad_length")
        v |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            if i > 0 and b == 0:
                raise ProtocolError("bad_length")  # not the shortest form
            return v, pos
    raise ProtocolError("bad_length")


def _record(sid: int, stype: int, raw: int) -> dict:
    info = SENSOR_TYPES.get(stype)
    return {"sensor_id": sid, "sensor_type": stype, "name": info[0] if info else "custom",
            "raw": raw, "value": _sensor_value(stype, raw)}


def _decode_batch(body: bytes) -> dict:
    if len(body) < 1:
        raise ProtocolError("bad_length")
    sample_count, pos, total = body[0], 1, 0
    if not 1 <= sample_count <= MAX_BATCH_SAMPLES:
        raise ProtocolError("field_range")
    samples = []
    for _ in range(sample_count):
        age, pos = _read_varint(body, pos)
        if pos >= len(body):
            raise ProtocolError("bad_length")
        if age > MAX_BATCH_AGE_S:
            raise ProtocolError("field_range")
        count = body[pos]
        pos += 1
        if count < 1 or total + count > MAX_BATCH_RECORDS:
            raise ProtocolError("field_range")
        total += count
        records = []
        for _ in range(count):
            if len(body) - pos < 3:
                raise ProtocolError("bad_length")
            sid, stype = body[pos], body[pos + 1]
            z, pos = _read_varint(body, pos + 2)
            records.append(_record(sid, stype, _unzigzag(z)))
        samples.append({"age_s": age, "records": records})
    if pos != len(body):
        raise ProtocolError("bad_length")
    return {"samples": samples}


def _encode_batch(b: dict) -> bytes:
    samples = b["samples"]
    if not 1 <= len(samples) <= MAX_BATCH_SAMPLES:
        raise ProtocolError("field_range")
    if sum(len(s["records"]) for s in samples) > MAX_BATCH_RECORDS:
        raise ProtocolError("field_range")
    out = bytearray([len(samples)])
    for s in samples:
        if not s["records"] or not 0 <= s["age_s"] <= MAX_BATCH_AGE_S:
            raise ProtocolError("field_range")
        out += _varint(s["age_s"]) + bytes([len(s["records"])])
        for r in s["records"]:
            if not -(2**31) <= r["raw"] < 2**31:
                raise ProtocolError("field_range")
            out += bytes([r["sensor_id"], r["sensor_type"]]) + _varint(_zigzag(r["raw"]))
    return bytes(out)


def _sensor_value(sensor_type: int, raw: int):
    info = SENSOR_TYPES.get(sensor_type)
    if info is None or raw == SENSOR_READ_FAILURE:
        return None
    return float(f"{raw * 10 ** info[2]:.6g}")


def decode(data: bytes) -> dict:
    """Structural decode (validation rules 1 and 5), same checks and order as C++ decode()."""
    if len(data) < HEADER_SIZE:
        raise ProtocolError("truncated")
    if len(data) > MAX_FRAME_SIZE:
        raise ProtocolError("too_large")
    vf, mtype, device_id, msg_id, epoch, seq, ts, status, batt, fw = HEADER.unpack_from(data, 0)
    if vf >> 4 != VERSION:
        raise ProtocolError("bad_version")
    if mtype not in MSG_TYPES:
        raise ProtocolError("unknown_type")
    name = MSG_TYPES[mtype]
    auth = bool(vf & FLAG_AUTH)
    tag_len = AUTH_TAG_SIZE if auth else 0
    if len(data) < HEADER_SIZE + tag_len:
        raise ProtocolError("truncated")
    if name in AUTH_REQUIRED and not auth:
        raise ProtocolError("auth_required")
    body = data[HEADER_SIZE:len(data) - tag_len]

    frame = {
        "type": name,
        "device_id": f"{device_id:08x}",
        "msg_id": msg_id,
        "epoch": epoch,
        "seq": seq,
        "timestamp": ts,
        "ack_req": bool(vf & FLAG_ACK_REQ),
        "auth": auth,
        "priority": vf & PRIORITY_MASK,
        "status": status,
        "battery_mv": batt,
        "fw_ver": ".".join(str(b) for b in fw),
    }

    if name in _FIXED:
        fields, fmt = _FIXED[name]
        if len(body) != struct.calcsize(fmt):
            raise ProtocolError("bad_length")
        b = dict(zip(fields, struct.unpack(fmt, body)))
        _check_fields(name, b)
    elif name == "TAG_REPORT":
        if len(body) < TAG_REPORT_FIXED_SIZE:
            raise ProtocolError("bad_length")
        lat_e7, lon_e7, fix_age_s, count = struct.unpack_from("<iiHB", body)
        if count > MAX_TAG_RECORDS:
            raise ProtocolError("field_range")
        if len(body) != TAG_REPORT_FIXED_SIZE + 6 * count:
            raise ProtocolError("bad_length")
        tags = []
        for i in range(count):
            tag_id, rssi, age_s = struct.unpack_from("<IbB", body, TAG_REPORT_FIXED_SIZE + 6 * i)
            tags.append({"tag_id": f"{tag_id:08x}", "rssi": rssi, "age_s": age_s})
        b = {"lat_e7": lat_e7, "lon_e7": lon_e7, "fix_age_s": fix_age_s, "tags": tags}
        _check_fields(name, b)
    elif name == "SENSOR_DATA":
        if len(body) < 1:
            raise ProtocolError("bad_length")
        count = body[0]
        if count > MAX_SENSOR_RECORDS:
            raise ProtocolError("field_range")
        if len(body) != 1 + 6 * count:
            raise ProtocolError("bad_length")
        records = []
        for i in range(count):
            sid, stype, raw = struct.unpack_from("<BBi", body, 1 + 6 * i)
            records.append(_record(sid, stype, raw))
        b = {"records": records}
    elif name == "SENSOR_BATCH":
        b = _decode_batch(body)
    elif name == "CONFIG_UPDATE":
        if len(body) < 2:
            raise ProtocolError("bad_length")
        b = {"config_version": struct.unpack_from("<H", body)[0], "items": _tlv_items(body[2:])}
    elif name == "COMMAND":
        if len(body) < 7:
            raise ProtocolError("bad_length")
        cmd_id, gw_seq, cmd = struct.unpack_from("<HIB", body)
        b = {"cmd_id": cmd_id, "gw_seq": gw_seq, "cmd": cmd, "params": body[7:].hex()}
    else:  # ACK
        if len(body) != 3 and len(body) < 7:
            raise ProtocolError("bad_length")
        acked, result = struct.unpack_from("<HB", body)
        b = {"acked_msg_id": acked, "result": result}
        if len(body) >= 7:
            embedded = body[7:]
            if 0 < len(embedded) < HEADER_SIZE:
                raise ProtocolError("bad_length")
            b["gw_time"] = struct.unpack_from("<I", body, 3)[0]
            b["embedded"] = embedded.hex()

    frame["body"] = b
    if auth:
        frame["auth_tag"] = data[len(data) - AUTH_TAG_SIZE:].hex()
    return frame


def encode(frame: dict) -> bytes:
    """Inverse of decode(): takes the same dict shape and returns the wire bytes."""
    name = frame["type"]
    if name not in MSG_IDS:
        raise ProtocolError("unknown_type")
    auth = frame.get("auth", name in AUTH_REQUIRED)
    if name in AUTH_REQUIRED and not auth:
        raise ProtocolError("auth_required")
    vf = (VERSION << 4) | (FLAG_ACK_REQ if frame.get("ack_req", name in DEFAULT_ACK) else 0) \
        | (FLAG_AUTH if auth else 0) | (frame.get("priority", DEFAULT_PRIORITY.get(name, 2)) & PRIORITY_MASK)
    fw = bytes(int(x) for x in frame.get("fw_ver", "0.0.0").split("."))
    out = bytearray(HEADER.pack(vf, MSG_IDS[name], int(frame["device_id"], 16), frame.get("msg_id", 0),
                                frame.get("epoch", 0), frame.get("seq", 0), frame.get("timestamp", 0),
                                frame.get("status", 0), frame.get("battery_mv", 0), fw))
    b = frame.get("body", {})
    if name in _FIXED:
        fields, fmt = _FIXED[name]
        _check_fields(name, b)
        out += struct.pack(fmt, *(b[f] for f in fields))
    elif name == "TAG_REPORT":
        _check_fields(name, b)
        out += struct.pack("<iiHB", b["lat_e7"], b["lon_e7"], b["fix_age_s"], len(b["tags"]))
        for t in b["tags"]:
            out += struct.pack("<IbB", int(t["tag_id"], 16), t["rssi"], t["age_s"])
    elif name == "SENSOR_DATA":
        records = b["records"]
        if len(records) > MAX_SENSOR_RECORDS:
            raise ProtocolError("field_range")
        out.append(len(records))
        for r in records:
            out += struct.pack("<BBi", r["sensor_id"], r["sensor_type"], r["raw"])
    elif name == "SENSOR_BATCH":
        out += _encode_batch(b)
    elif name == "CONFIG_UPDATE":
        out += struct.pack("<H", b["config_version"])
        for item in b["items"]:
            value = bytes.fromhex(item["value"])
            out += bytes([item["tag"], len(value)]) + value
    elif name == "COMMAND":
        out += struct.pack("<HIB", b["cmd_id"], b["gw_seq"], b["cmd"]) + bytes.fromhex(b.get("params", ""))
    else:  # ACK
        out += struct.pack("<HB", b["acked_msg_id"], b["result"])
        if "gw_time" in b:
            out += struct.pack("<I", b["gw_time"]) + bytes.fromhex(b.get("embedded", ""))
    if auth:
        out += bytes.fromhex(frame.get("auth_tag", "00" * AUTH_TAG_SIZE))
    if len(out) > MAX_FRAME_SIZE:
        raise ProtocolError("too_large")
    return bytes(out)
